"""The account page (batch 5-b) over HTTP: the name and the mobile number, changing the password (the other devices
are signed out), the marketing-email switch, and asking for the data to be deleted — real MySQL + Redis."""
from __future__ import annotations

from datetime import UTC, datetime

from argon2 import PasswordHasher
from sqlalchemy import update

from daleel.auth.passwords import Passwords
from daleel.db.models import Customer
from daleel.domain.enums import SessionSubject
from tests.integration.api.test_bookings_api import Api

PASSWORD = "Daleel2026"


async def with_password(api: Api, n: int) -> tuple[dict[str, str], dict[str, str]]:
    """A customer with a real password, signed in on TWO devices. Output: both devices' headers."""
    customer_id, first = await api.customer(n)
    hashed = Passwords(PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)).hash(PASSWORD)
    async with api.db.session() as s:
        await s.execute(update(Customer).where(Customer.id == customer_id).values(password_hash=hashed))
        await s.commit()
    other = await api.container.sessions.open(SessionSubject.CUSTOMER, customer_id, None, "phone", None)
    return first, {"Authorization": f"Bearer {other.access.token}"}


async def test_the_account_page_and_its_name_and_number(api: Api) -> None:
    _, salma = await api.customer(1)
    other_id, _ = await api.customer(2)
    r = await api.http.get("/api/v1/me/account", headers=salma)
    assert r.status_code == 200 and r.json()["deletion"] is None
    assert r.json()["customer"]["first_name"] == "سلمى"

    r = await api.http.patch("/api/v1/me/profile", headers=salma, json={"full_name": "  سلمى   أحمد  "})
    assert r.status_code == 200 and r.json()["full_name"] == "سلمى أحمد" and r.json()["first_name"] == "سلمى"
    r = await api.http.patch("/api/v1/me/profile", headers=salma, json={"phone": "010 9875 8454"})
    assert r.json()["phone"] == "+201098758454" and r.json()["phone_verified"] is False   # saved, not verified

    assert (await api.http.patch("/api/v1/me/profile", headers=salma, json={"phone": "0123"})).status_code == 422
    assert (await api.http.patch("/api/v1/me/profile", headers=salma, json={"full_name": "س"})).status_code == 422
    async with api.db.session() as s:                                   # a number another account has VERIFIED
        await s.execute(update(Customer).where(Customer.id == other_id)
                        .values(phone_e164="+201155556666", phone_verified_at=datetime.now(UTC)))
        await s.commit()
    r = await api.http.patch("/api/v1/me/profile", headers=salma, json={"phone": "01155556666"})
    assert r.status_code == 409 and r.json()["error"]["message_ar"] == "الرقم ده متسجل ومتأكد على حساب تاني."


async def test_changing_the_password_signs_the_other_devices_out(api: Api) -> None:
    laptop, phone = await with_password(api, 1)
    r = await api.http.post("/api/v1/me/password", headers=laptop,
                            json={"current_password": "Wrong2026", "new_password": "Better2027"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "wrong_password"     # 422: the session is fine
    r = await api.http.post("/api/v1/me/password", headers=laptop,
                            json={"current_password": PASSWORD, "new_password": PASSWORD})
    assert r.status_code == 422 and "يختلف" in r.json()["error"]["message_ar"]
    r = await api.http.post("/api/v1/me/password", headers=laptop,
                            json={"current_password": PASSWORD, "new_password": "short"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "weak_password"

    r = await api.http.post("/api/v1/me/password", headers=laptop,
                            json={"current_password": PASSWORD, "new_password": "Better2027"})
    assert r.status_code == 200 and r.json() == {"ended": 1}
    assert (await api.http.get("/api/v1/me", headers=laptop)).status_code == 200      # this device stays in
    assert (await api.http.get("/api/v1/me", headers=phone)).status_code == 401       # the other one is out


async def test_marketing_email_switch_and_asking_to_delete_the_data(api: Api) -> None:
    _, salma = await api.customer(1)
    r = await api.http.patch("/api/v1/me/marketing", headers=salma, json={"email": True})
    assert r.json() == {"marketing_email": True, "marketing_whatsapp": False}          # WhatsApp untouched
    r = await api.http.patch("/api/v1/me/marketing", headers=salma, json={"email": False})
    assert r.json()["marketing_email"] is False

    r = await api.http.post("/api/v1/me/deletion", headers=salma)
    first = r.json()
    assert r.status_code == 200 and first["already_open"] is False and first["days"] > 0
    assert first["due_ar"].startswith("القسم المختص هيتواصل معاك قبل")
    again = (await api.http.post("/api/v1/me/deletion", headers=salma)).json()
    assert again["already_open"] is True and again["code"] == first["code"]           # one request, not two

    page = (await api.http.get("/api/v1/me/account", headers=salma)).json()
    assert page["deletion"]["code"] == first["code"]
    requests = (await api.http.get("/api/v1/me/requests", headers=salma)).json()["requests"]
    assert [(q["code"], q["reason_ar"]) for q in requests] == [(first["code"], "طلب مسح بياناتك")]
