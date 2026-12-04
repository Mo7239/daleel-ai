"""Booking a viewing from the unit page (batch 3-c) over HTTP: the calendar, booking, replays, refusals with
alternatives, the per-minute limit, the confirmation email — real MySQL + Redis, the real BookingService."""
from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient, Response
from pydantic import SecretStr
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import select, update

import daleel.services.viewings as viewings_module
from daleel.api.app import create_app
from daleel.api.container import Container, build_container
from daleel.auth.contacts import Contact
from daleel.auth.email_templates import Email
from daleel.core.config import ApiSettings, AuthSettings, MediaSettings, get_settings
from daleel.db.models import Customer, Unit
from daleel.db.session import Database
from daleel.domain.enums import SessionSubject, UnitStatus
from tests.integration.agent.support import make_customer


@dataclass
class Mailbox:
    """Records the emails instead of sending them."""
    sent: list[tuple[Contact, Email, str]] = field(default_factory=list)

    async def deliver(self, to: Contact, email: Email, kind: str) -> None:
        self.sent.append((to, email, kind))


@dataclass
class Api:
    http: AsyncClient
    container: Container
    db: Database
    mail: Mailbox

    async def customer(self, n: int, *, verified: bool = True) -> tuple[uuid.UUID, dict[str, str]]:
        customer_id = await make_customer(self.db, "سلمى", n)
        if verified:
            async with self.db.session() as s:
                await s.execute(update(Customer).where(Customer.id == customer_id)
                                .values(email_verified_at=datetime.now(UTC)))
                await s.commit()
        issued = await self.container.sessions.open(SessionSubject.CUSTOMER, customer_id, None, "pytest", None)
        return customer_id, {"Authorization": f"Bearer {issued.access.token}"}

    async def calendar(self, code: str, headers: dict[str, str]) -> dict[str, Any]:
        r = await self.http.get(f"/api/v1/units/{code}/availability", headers=headers)
        assert r.status_code == 200, r.text
        body: dict[str, Any] = r.json()
        return body

    async def book(self, code: str, starts_at: str, headers: dict[str, str], key: str | None = None) -> Response:
        return await self.http.post("/api/v1/bookings", headers=headers, json={
            "unit_code": code, "starts_at": starts_at, "idempotency_key": key or uuid.uuid4().hex})


def free_slots(calendar: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for d in calendar["days"] for s in d["slots"] if s["state"] == "free"]


@pytest.fixture
async def api(seeded_db: Database, tmp_path: Path) -> AsyncIterator[Api]:
    settings = get_settings().model_copy(update={
        "auth": AuthSettings(jwt_secret=SecretStr("t" * 48)),
        "api": ApiSettings(allowed_origins=["http://localhost:5173"], cookie_secure=False),
        "media": MediaSettings(local_dir=tmp_path / "media")})
    redis = Redis.from_url(settings.redis.url(settings.redis.cache_db))
    try:
        await redis.ping()
    except (RedisConnectionError, OSError):
        await redis.aclose()
        pytest.skip("Redis is not running")
    ns = f"test-book-{uuid.uuid4().hex[:8]}"
    mail = Mailbox()
    container = build_container(settings, db=seeded_db, redis=redis, mail=mail, namespace=ns)
    async with AsyncClient(transport=ASGITransport(app=create_app(settings, container)),
                           base_url="http://test") as client:
        yield Api(client, container, seeded_db, mail)
    async for key in redis.scan_iter(f"{ns}:*"):
        await redis.delete(key)
    await container.http.aclose()
    await redis.aclose()


async def test_a_guest_must_sign_in(api: Api) -> None:
    assert (await api.http.get("/api/v1/units/A-019/availability")).status_code == 401
    assert (await api.book("A-019", "2026-12-05T13:00:00+02:00", {})).status_code == 401


async def test_the_calendar_covers_the_window_with_every_slot(api: Api) -> None:
    _, salma = await api.customer(1)
    cal = await api.calendar("A-019", salma)
    rules = api.container.settings.booking
    assert cal["unit_code"] == "A-019" and cal["minutes"] == 60 and cal["can_book"] is True
    assert cal["place_ar"] == "مركز مبيعات دليل، التجمع الخامس، القاهرة الجديدة"
    assert cal["my_viewing"] is None and cal["refusal_ar"] is None
    days = cal["days"]
    assert len(days) == rules.horizon_days + 1
    fridays = [d for d in days if d["label_ar"].startswith("الجمعة")]
    assert fridays and all(d["state"] == "closed" and d["slots"] == [] for d in fridays)
    open_day = next(d for d in days if d["state"] == "open")
    assert [s["label_ar"] for s in open_day["slots"]] == [
        "10 الصبح", "11 الصبح", "12 الضهر", "1 الضهر", "2 الضهر", "3 العصر", "4 العصر", "5 العصر"]
    assert open_day["free_count"] == 8 and all(s["reason_ar"] is None for s in open_day["slots"])
    assert free_slots(cal)[0]["starts_at"].endswith("+02:00")                      # Cairo time, with its offset


async def test_book_then_replay_then_the_calendar_knows(api: Api) -> None:
    salma_id, salma = await api.customer(1)
    slot = free_slots(await api.calendar("A-019", salma))[0]
    r = await api.book("A-019", slot["starts_at"], salma, key="key-salma-001")
    assert r.status_code == 201, r.text
    reply = r.json()
    assert reply["booked"] is True and reply["replayed"] is False and reply["result"] == "booked"
    viewing = reply["viewing"]
    assert viewing["code"].startswith("B-") and viewing["unit_code"] == "A-019" and viewing["minutes"] == 60
    assert reply["message_ar"] == f"تمام، معاينتك {viewing['when_ar']}."

    [(to, email, kind)] = api.mail.sent                                            # sent after the answer
    assert to.value == "u1@example.com" and kind == "booking_confirmed"
    assert viewing["code"] in email.subject and viewing["when_ar"] in email.text and "A-019" in email.text

    again = await api.book("A-019", slot["starts_at"], salma, key="key-salma-001")    # a double click / retry
    assert again.status_code == 200 and again.json()["replayed"] is True
    assert again.json()["viewing"]["code"] == viewing["code"] and len(api.mail.sent) == 1

    cal = await api.calendar("A-019", salma)
    assert cal["can_book"] is False and cal["refusal_ar"] == "عندك معاينة للوحدة دي بالفعل."
    assert cal["my_viewing"]["code"] == viewing["code"]
    mine = next(s for d in cal["days"] for s in d["slots"] if s["starts_at"] == slot["starts_at"])
    assert mine["state"] == "yours" and mine["reason_ar"] == "عندك معاينة تانية في نفس الميعاد"

    page = (await api.http.get("/api/v1/units/A-019", headers=salma)).json()
    assert page["my_viewing"]["code"] == viewing["code"]                           # the unit page shows it too
    assert salma_id is not None


async def test_the_same_unit_at_the_same_hour_offers_alternatives(api: Api) -> None:
    _, salma = await api.customer(1)
    _, omar = await api.customer(2)
    slot = free_slots(await api.calendar("A-019", salma))[0]
    assert (await api.book("A-019", slot["starts_at"], salma)).status_code == 201

    taken = next(s for d in (await api.calendar("A-019", omar))["days"] for s in d["slots"]
                 if s["starts_at"] == slot["starts_at"])
    assert taken["state"] == "unit_taken"
    r = await api.book("A-019", slot["starts_at"], omar)                           # he had the page open
    assert r.status_code == 200
    reply = r.json()
    assert reply["booked"] is False and reply["result"] == "unit_taken" and reply["viewing"] is None
    assert reply["message_ar"].startswith("فيه عميل تاني لسه حاجز معاينة للوحدة دي")
    assert 1 <= len(reply["alternatives"]) <= 3 and all("الساعة" in a["label_ar"] for a in reply["alternatives"])
    ok = await api.book("A-019", reply["alternatives"][0]["starts_at"], omar)          # one tap on a suggestion
    assert ok.status_code == 201


async def test_no_email_without_a_verified_address(api: Api) -> None:
    _, salma = await api.customer(1, verified=False)
    slot = free_slots(await api.calendar("A-019", salma))[0]
    assert (await api.book("A-019", slot["starts_at"], salma)).status_code == 201
    assert api.mail.sent == []


async def test_a_sold_unit_cannot_be_booked(api: Api) -> None:
    _, salma = await api.customer(1)
    async with api.db.session() as s:
        sold = await s.scalar(select(Unit.code).where(Unit.status == UnitStatus.SOLD).order_by(Unit.code).limit(1))
    assert sold is not None
    cal = await api.calendar(sold, salma)
    assert cal["can_book"] is False and cal["refusal_ar"] == "الوحدة دي مبقتش متاحة للمعاينة."
    slot = free_slots(await api.calendar("A-019", salma))[0]
    reply = (await api.book(sold, slot["starts_at"], salma)).json()
    assert reply["booked"] is False and reply["result"] == "unit_unavailable"


async def test_too_many_tries_in_a_minute(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(viewings_module, "BOOK_LIMIT", (1, 60))
    _, salma = await api.customer(1)
    slot = free_slots(await api.calendar("A-019", salma))[0]
    assert (await api.book("A-019", slot["starts_at"], salma)).status_code == 201
    r = await api.book("A-025", slot["starts_at"], salma)
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1


async def test_bad_input_and_unknown_units(api: Api) -> None:
    _, salma = await api.customer(1)
    assert (await api.http.get("/api/v1/units/Z-999/availability", headers=salma)).status_code == 404
    r = await api.http.post("/api/v1/bookings", headers=salma,
                            json={"unit_code": "A-019", "starts_at": "soon", "idempotency_key": "short"})
    assert r.status_code == 422
