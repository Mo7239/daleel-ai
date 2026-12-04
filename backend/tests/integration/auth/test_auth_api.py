"""The auth API over HTTP (httpx → ASGI, real MySQL + Redis): cookies, Origin, error shape, both sites kept apart."""
from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from redis.asyncio import Redis

from daleel.api.app import create_app
from daleel.api.container import build_container
from daleel.auth.captcha import CaptchaFailed
from daleel.auth.keys import Keys
from daleel.auth.passwords import Passwords
from daleel.auth.senders import CodePurpose
from daleel.core.clock import FixedClock
from daleel.core.config import ApiSettings, AuthSettings, get_settings
from daleel.db.models import Staff
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.enums import ContactKind, StaffRole
from scripts.create_admin import create_admin
from tests.integration.auth.conftest import SECRET, RecordingSender

ORIGIN = "http://localhost:5173"
PASSWORDS = Passwords(PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))
SARA = {"full_name": "سارة مصطفى", "email": "sara.mostafa@gmail.com", "phone": "01012345678",
        "password": "Daleel2026"}


class Api:
    def __init__(self, client: AsyncClient, inbox: RecordingSender) -> None:
        self.http = client
        self.inbox = inbox

    def last_code(self, purpose: CodePurpose) -> str:
        return next(c for _, p, c in reversed(self.inbox.codes) if p is purpose)

    async def signed_up(self) -> str:
        assert (await self.http.post("/api/v1/auth/register", json=SARA)).status_code == 202
        r = await self.http.post("/api/v1/auth/verify", json={"contact": SARA["email"],
                                                              "code": self.last_code(CodePurpose.SIGNUP)})
        assert r.status_code == 200, r.text
        return str(r.json()["access_token"])


class OnlyGoodToken:
    """A stand-in for Turnstile: the widget's token "human-ok" passes, anything else (or nothing) fails."""

    async def verify(self, token: str | None, ip: str | None) -> None:
        if token != "human-ok":
            raise CaptchaFailed()


@pytest.fixture
async def api(seeded_db: Database, redis: Redis, keys: Keys, clock: FixedClock, namespace: str) -> AsyncIterator[Api]:
    settings = get_settings().model_copy(update={
        "auth": AuthSettings(jwt_secret=SecretStr(SECRET)),
        "api": ApiSettings(allowed_origins=[ORIGIN], cookie_secure=False)})
    inbox = RecordingSender()
    container = build_container(settings, db=seeded_db, redis=redis, clock=clock, passwords=PASSWORDS,
                                senders={ContactKind.EMAIL: inbox}, captcha=OnlyGoodToken(), namespace=namespace)
    app = create_app(settings, container)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test",
                           headers={"X-Captcha-Token": "human-ok"}) as client:
        yield Api(client, inbox)
        await container.http.aclose()


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_the_whole_customer_journey(api: Api) -> None:
    r = await api.http.post("/api/v1/auth/register", json=SARA)
    assert r.status_code == 202 and r.json() == {"to": "s***@gmail.com", "expires_in_s": 600, "resend_after_s": 60}
    r = await api.http.post("/api/v1/auth/verify", json={"kind": "email", "contact": "Sara.Mostafa@gmail.com",
                                                         "code": api.last_code(CodePurpose.SIGNUP)})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "daleel_rt=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    assert "path=/api/v1/auth" in cookie                               # sent to the auth endpoints only
    assert "refresh" not in r.text.lower()                             # the refresh token never in the body
    token = r.json()["access_token"]
    me = await api.http.get("/api/v1/me", headers=bearer(token))
    assert me.status_code == 200 and me.json()["first_name"] == "سارة" and me.json()["phone_verified"] is False

    r = await api.http.post("/api/v1/auth/refresh", headers={"Origin": ORIGIN})
    assert r.status_code == 200
    fresh = r.json()["access_token"]
    assert (await api.http.get("/api/v1/me", headers=bearer(fresh))).status_code == 200

    assert (await api.http.post("/api/v1/auth/logout", headers={"Origin": ORIGIN})).status_code == 204
    assert (await api.http.get("/api/v1/me", headers=bearer(fresh))).status_code == 401
    r = await api.http.post("/api/v1/auth/refresh", headers={"Origin": ORIGIN})
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"


async def test_the_cookie_endpoints_need_our_origin(api: Api) -> None:
    await api.signed_up()
    for headers in ({}, {"Origin": "https://evil.example"}):
        r = await api.http.post("/api/v1/auth/refresh", headers=headers)
        assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"


async def test_one_error_shape(api: Api) -> None:
    await api.signed_up()
    r = await api.http.post("/api/v1/auth/login", json={"identifier": SARA["email"], "password": "wrong-1234"})
    assert r.status_code == 401
    assert r.json() == {"error": {"code": "bad_credentials", "message_ar": "بيانات الدخول غلط."}}
    r = await api.http.post("/api/v1/auth/login", json={"identifier": SARA["email"]})
    assert r.status_code == 422 and r.json()["error"]["fields"] == ["password"]
    r = await api.http.post("/api/v1/auth/login", json={"identifier": "x", "password": "y", "is_admin": True})
    assert r.status_code == 422 and r.json()["error"]["fields"] == ["is_admin"]   # unknown fields are refused


async def test_too_fast_gets_429_with_retry_after(api: Api) -> None:
    assert (await api.http.post("/api/v1/auth/register", json=SARA)).status_code == 202
    r = await api.http.post("/api/v1/auth/otp/resend", json={"contact": SARA["email"]})
    assert r.status_code == 429 and r.headers["retry-after"] == "60"
    assert r.json()["error"]["retry_after_s"] == 60


async def test_staff_and_customers_never_cross(api: Api, seeded_db: Database) -> None:
    async with UnitOfWork(seeded_db) as uow:
        uow.session.add(Staff(full_name="نور الدين حسن", phone="+201012345678", role=StaffRole.STAFF,
                              password_hash=PASSWORDS.hash("Temp1234"), must_change_password=True))
        await uow.commit()
    r = await api.http.post("/api/v1/staff/auth/login", json={"phone": "01012345678", "password": "Temp1234"})
    assert r.status_code == 200 and r.json()["must_change_password"] is True
    staff_cookie = r.headers["set-cookie"].lower()
    assert "daleel_staff_rt=" in staff_cookie and "path=/api/v1/staff/auth" in staff_cookie
    staff_token = r.json()["access_token"]
    customer_token = await api.signed_up()
    assert (await api.http.get("/api/v1/me", headers=bearer(staff_token))).status_code == 401
    assert (await api.http.get("/api/v1/staff/me", headers=bearer(customer_token))).status_code == 401

    r = await api.http.post("/api/v1/staff/auth/password", headers=bearer(staff_token),
                            json={"current_password": "Temp1234", "new_password": "Nour2026x"})
    assert r.status_code == 204
    r = await api.http.get("/api/v1/staff/me", headers=bearer(staff_token))
    assert r.json() == {"id": r.json()["id"], "full_name": "نور الدين حسن", "phone": "01012345678", "role": "staff",
                        "must_change_password": False}


async def test_health_request_id_and_cors(api: Api) -> None:
    r = await api.http.get("/api/v1/health", headers={"X-Request-ID": "req-12345678"})
    assert r.json() == {"status": "ok"} and r.headers["x-request-id"] == "req-12345678"
    assert (await api.http.get("/api/v1/ready")).json() == {"status": "ready"}
    preflight = {"Origin": ORIGIN, "Access-Control-Request-Method": "POST"}
    ok = await api.http.options("/api/v1/auth/login", headers=preflight)
    assert ok.headers["access-control-allow-origin"] == ORIGIN
    assert ok.headers["access-control-allow-credentials"] == "true"
    bad = await api.http.options("/api/v1/auth/login", headers={"Origin": "https://evil.example",
                                                                "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in bad.headers


async def test_bots_are_stopped_before_anything_is_sent(api: Api) -> None:
    for token in ({"X-Captcha-Token": "forged"}, {"X-Captcha-Token": ""}):
        r = await api.http.post("/api/v1/auth/register", json=SARA, headers=token)
        assert r.status_code == 403 and r.json()["error"]["code"] == "captcha_failed"
    r = await api.http.post("/api/v1/auth/login", json={"identifier": "x@example.com", "password": "Daleel2026"},
                            headers={"X-Captcha-Token": "forged"})
    assert r.status_code == 403
    assert api.inbox.codes == []                                        # no code ever left the building


async def test_the_first_admin_comes_from_the_terminal(api: Api, seeded_db: Database, redis: Redis,
                                                       clock: FixedClock, namespace: str) -> None:
    settings = get_settings().model_copy(update={"auth": AuthSettings(jwt_secret=SecretStr(SECRET))})
    container = build_container(settings, db=seeded_db, redis=redis, clock=clock, passwords=PASSWORDS,
                                senders={ContactKind.EMAIL: RecordingSender()}, namespace=namespace)
    await create_admin(container, "محمد واصف", "01000000001", "Admin2026x")
    await container.http.aclose()
    r = await api.http.post("/api/v1/staff/auth/login", json={"phone": "01000000001",
                                                              "password": "Admin2026x"})
    assert r.status_code == 200
    assert (r.json()["role"], r.json()["must_change_password"]) == ("admin", False)
