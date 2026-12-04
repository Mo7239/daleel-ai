"""The team dashboard's "العملاء" and "تذكيراتي" over HTTP: the list (search, views, stage), one customer's page and
timeline, the stage (won/lost need a reason), the owner (set by the first claim, changed by anyone), notes,
booking a viewing for a customer, and reminders postponed as often as needed. Real MySQL + Redis."""
from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import select, update

from daleel.db.models import AuditLog, Customer, Lead
from daleel.domain.enums import ActorType, HandoffReason, StaffRole
from tests.integration.api.test_bookings_api import Api, free_slots

CUSTOMERS = "/api/v1/staff/customers"
REMINDERS = "/api/v1/staff/reminders"


async def rep(api: Api, name: str, phone: str, *, admin: bool = False) -> tuple[str, dict[str, str]]:
    role = StaffRole.ADMIN if admin else StaffRole.STAFF
    staff_id, _ = await api.container.staff.create(name, phone, role, created_by=None, password="Team2026x")
    r = await api.http.post("/api/v1/staff/auth/login", json={"phone": phone, "password": "Team2026x"})
    return str(staff_id), {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_the_list_a_customer_stage_owner_notes_and_booking(api: Api) -> None:
    salma_id, salma = await api.customer(1)
    omar_id, _ = await api.customer(2)
    async with api.db.session() as s:
        await s.execute(update(Customer).where(Customer.id == salma_id)
                        .values(full_name="سلمى فؤاد", phone_e164="+201012345678"))
        await s.execute(update(Customer).where(Customer.id == omar_id).values(is_synthetic=True))   # never shown
        await s.commit()
    nour_id, nour = await rep(api, "نور حسن", "01011111111")
    _, hiba = await rep(api, "هبة علي", "01022222222")
    crm = api.container.my_requests._crm
    hot = await crm.request_handoff(salma_id, HandoffReason.HOT_LEAD, "حجزت وسألت عن الخطة", key=f"t:{uuid.uuid4()}",
                                    actor=ActorType.AGENT)

    page = (await api.http.get(CUSTOMERS, headers=nour)).json()
    assert [r["full_name"] for r in page["rows"]] == ["سلمى فؤاد"] and page["rows"][0]["hot"] is True
    assert page["rows"][0]["hot_why"] == "حجزت وسألت عن الخطة"                       # why Daleel flagged them
    for q in ("سلمى", "0101 234", "u1@"):
        assert (await api.http.get(CUSTOMERS, params={"q": q}, headers=nour)).json()["total"] == 1, q
    assert (await api.http.get(CUSTOMERS, params={"q": "مش موجود"}, headers=nour)).json()["total"] == 0
    assert (await api.http.get(CUSTOMERS, params={"view": "hot"}, headers=nour)).json()["total"] == 1
    assert (await api.http.get(CUSTOMERS, params={"view": "mine"}, headers=nour)).json()["total"] == 0

    await api.http.post(f"/api/v1/staff/requests/{hot.ticket.code}/claim", headers=nour)   # first claim → owner
    assert (await api.http.get(CUSTOMERS, params={"view": "mine"}, headers=nour)).json()["total"] == 1
    one = (await api.http.get(f"{CUSTOMERS}/{salma_id}", headers=nour)).json()
    assert one["owner"]["full_name"] == "نور حسن" and one["phone"] == "01012345678"
    texts = [t["text"] for t in one["timeline"]]
    assert "نور حسن استلم الطلب " + hot.ticket.code in texts
    assert any(t.startswith("دليل حوّل للفريق: عميل مهتم جدًا") for t in texts)
    assert (await api.http.get(f"{CUSTOMERS}/{omar_id}", headers=nour)).status_code == 404     # synthetic

    r = await api.http.post(f"{CUSTOMERS}/{salma_id}/stage", headers=hiba, json={"stage": "won"})
    assert r.status_code == 422                                                    # won needs a reason
    r = await api.http.post(f"{CUSTOMERS}/{salma_id}/stage", headers=hiba,
                            json={"stage": "won", "reason": "اشترت A-019 كاش"})
    assert r.json()["stage_ar"] == "اشترى"
    assert "هبة علي غيّر المرحلة لـ اشترى — اشترت A-019 كاش" in [t["text"] for t in r.json()["timeline"]]
    r = await api.http.post(f"{CUSTOMERS}/{salma_id}/owner", headers=hiba, json={"staff_id": None})
    assert r.json()["owner"] is None
    r = await api.http.post(f"{CUSTOMERS}/{salma_id}/notes", headers=hiba, json={"body": "بتقارن بمشروع تاني"})
    assert [(n["author"], n["body"]) for n in r.json()["notes"]] == [("هبة علي", "بتقارن بمشروع تاني")]

    cal = (await api.http.get(f"{CUSTOMERS}/{salma_id}/availability/A-019", headers=nour)).json()
    slot = free_slots(cal)[0]
    r = await api.http.post(f"{CUSTOMERS}/{salma_id}/bookings", headers=nour,
                            json={"unit_code": "A-019", "starts_at": slot["starts_at"], "idempotency_key": "k" * 16})
    assert r.status_code == 200 and r.json()["booked"] is True
    mine = (await api.http.get("/api/v1/me/viewings", headers=salma)).json()
    assert any(v["unit_code"] == "A-019" for v in mine["upcoming"])
    assert any(kind == "booking_confirmed" for _, _, kind in api.mail.sent)
    timeline = (await api.http.get(f"{CUSTOMERS}/{salma_id}", headers=nour)).json()["timeline"]
    assert any("نور حسن حجزهاله" in t["text"] for t in timeline)
    async with api.db.session() as s:
        assert "customer.view" in set((await s.scalars(select(AuditLog.action))).all())
        assert await s.scalar(select(Lead.owner_id).where(Lead.customer_id == salma_id)) is None
    assert nour_id


async def test_reminders_postponed_again_and_again(api: Api) -> None:
    salma_id, _ = await api.customer(1)
    _, nour = await rep(api, "نور حسن", "01011111111")
    _, hiba = await rep(api, "هبة علي", "01022222222")
    now = api.container.clock.now_local()
    r = await api.http.post(REMINDERS, headers=nour, json={"due_at": (now + timedelta(hours=1)).isoformat(),
                                                            "note": "كلمها تأكد الميعاد", "customer_id": str(salma_id)})
    assert r.status_code == 201
    rid = r.json()["id"]
    agenda = (await api.http.get(f"{REMINDERS}/agenda", headers=nour)).json()
    assert [x["note"] for x in agenda["today"] + agenda["soon"]] == ["كلمها تأكد الميعاد"]
    assert (await api.http.get(f"{REMINDERS}/agenda", headers=hiba)).json()["due_now"] == 0    # personal

    for days in (1, 2, 7):                                     # "كلمني بكرة" … "لا، بعد يومين" … "الأسبوع الجاي"
        r = await api.http.post(f"{REMINDERS}/{rid}/postpone", headers=nour,
                                json={"due_at": (now + timedelta(days=days)).isoformat()})
        assert r.status_code == 200
    assert r.json()["postponed"] == 3
    assert (await api.http.post(f"{REMINDERS}/{rid}/postpone", headers=hiba,             # not hers
                                json={"due_at": (now + timedelta(days=8)).isoformat()})).status_code == 404
    past = await api.http.post(REMINDERS, headers=nour, json={"due_at": (now - timedelta(days=1)).isoformat(),
                                                              "note": "فات"})
    assert past.status_code == 422

    page = (await api.http.get(f"/api/v1/staff/customers/{salma_id}", headers=hiba)).json()
    assert [(x["owner"], x["postponed"], x["mine"]) for x in page["reminders"]] == [("نور حسن", 3, False)]
    month = (now + timedelta(days=7)).date().replace(day=1)
    cal = (await api.http.get(REMINDERS, params={"month": month.isoformat()}, headers=nour)).json()
    assert [x["id"] for x in cal["reminders"]] == [rid]
    assert (await api.http.post(f"{REMINDERS}/{rid}/done", headers=nour)).json()["status"] == "done"
    assert (await api.http.post(f"{REMINDERS}/{rid}/done", headers=nour)).status_code == 409
