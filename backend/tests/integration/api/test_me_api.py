"""The customer's own pages (batch 5-a) over HTTP: حجوزاتي (list, move, cancel, the 2-hour rule, the emails),
المفضلة (the heart, Daleel learning it, sold units staying) and طلباتي — real MySQL + Redis."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update

from daleel.db.models import Activity, Booking, HandoffTicket, InteractionEvent, Lead, LeadUnit, Unit, ViewingSlot
from daleel.domain.enums import (
    ActivityKind,
    ActorType,
    HandoffReason,
    InteractionKind,
    TicketStatus,
    UnitFeedback,
    UnitStatus,
)
from tests.integration.api.test_bookings_api import Api, free_slots


async def my_viewings(api: Api, headers: dict[str, str]) -> dict[str, Any]:
    r = await api.http.get("/api/v1/me/viewings", headers=headers)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


# ------------------------------------------------------------------------------------------------ viewings
async def test_my_viewings_move_then_cancel_with_emails(api: Api) -> None:
    _, salma = await api.customer(1)
    cal = await api.calendar("A-019", salma)
    first, later = free_slots(cal)[0], free_slots(cal)[5]
    a = (await api.book("A-019", first["starts_at"], salma)).json()["viewing"]["code"]
    b = (await api.book("A-025", later["starts_at"], salma)).json()["viewing"]["code"]

    page = await my_viewings(api, salma)
    assert [v["code"] for v in page["upcoming"]] == [a, b] and page["past"] == []
    assert page["cutoff_ar"] == "بساعتين"
    one = page["upcoming"][0]
    assert one["unit"]["code"] == "A-019" and one["unit"]["url"] == "/units/A-019"
    assert one["status_ar"] == "متأكدة" and one["can_change"] is True and one["can_cancel"] is True
    assert one["change_note_ar"] is None
    assert one["place_ar"].startswith("مركز مبيعات") and one["when_ar"].endswith(first["label_ar"])

    moving = await api.http.get(f"/api/v1/units/A-019/availability?replacing={a}", headers=salma)
    assert moving.json()["can_book"] is True and moving.json()["my_viewing"] is None       # as if not booked yet
    new_time = free_slots(moving.json())[2]["starts_at"]
    r = await api.http.post(f"/api/v1/me/viewings/{a}/reschedule", headers=salma,
                            json={"starts_at": new_time, "idempotency_key": uuid.uuid4().hex})
    assert r.status_code == 200 and r.json()["booked"] is True
    moved = r.json()["viewing"]
    assert moved["code"] != a and r.json()["message_ar"].startswith("تمام، ميعادك الجديد")
    _, email, kind = api.mail.sent[-1]
    assert kind == "viewing_moved" and "ميعاد معاينتك اتغير" in email.subject and moved["code"] in email.text

    r = await api.http.post(f"/api/v1/me/viewings/{b}/cancel", headers=salma)
    assert r.status_code == 200 and r.json()["message_ar"].startswith("تمام، لغينا معاينة")
    assert api.mail.sent[-1][2] == "viewing_cancelled" and b in api.mail.sent[-1][1].text

    page = await my_viewings(api, salma)
    assert [v["code"] for v in page["upcoming"]] == [moved["code"]]
    assert [(v["code"], v["status_ar"]) for v in page["past"]] == [(b, "اتلغت")]        # the moved one is history

    r = await api.http.post(f"/api/v1/me/viewings/{b}/cancel", headers=salma)            # twice: same answer
    assert r.status_code == 200


async def test_the_last_two_hours_cancel_yes_move_no_and_not_someone_elses(api: Api) -> None:
    _, salma = await api.customer(1)
    _, omar = await api.customer(2)
    slot = free_slots(await api.calendar("A-019", salma))[0]
    code = (await api.book("A-019", slot["starts_at"], salma)).json()["viewing"]["code"]

    assert (await api.http.post(f"/api/v1/me/viewings/{code}/cancel", headers=omar)).status_code == 404
    r = await api.http.post(f"/api/v1/me/viewings/{code}/reschedule", headers=omar,
                            json={"starts_at": slot["starts_at"], "idempotency_key": uuid.uuid4().hex})
    assert r.status_code == 404

    async with api.db.session() as s:                                                   # it is in 90 minutes now
        slot_id = await s.scalar(select(Booking.slot_id).where(Booking.code == code))
        await s.execute(update(ViewingSlot).where(ViewingSlot.id == slot_id)
                        .values(starts_at=datetime.now(UTC) + timedelta(minutes=90)))
        await s.commit()
    [card] = (await my_viewings(api, salma))["upcoming"]
    assert card["can_cancel"] is True and card["can_change"] is False
    assert card["change_note_ar"].startswith("تغيير الميعاد لازم يكون قبل المعاينة بساعتين")
    later = free_slots(await api.calendar("A-025", salma))[3]["starts_at"]
    r = await api.http.post(f"/api/v1/me/viewings/{code}/reschedule", headers=salma,
                            json={"starts_at": later, "idempotency_key": uuid.uuid4().hex})
    assert r.status_code == 409                                                          # too late to move...

    r = await api.http.post(f"/api/v1/me/viewings/{code}/cancel", headers=salma)
    assert r.status_code == 200                                                          # ...never too late to cancel
    async with api.db.session() as s:                                    # the sales team sees it was late
        payload = await s.scalar(select(Activity.payload).where(Activity.kind == ActivityKind.BOOKING)
                                 .order_by(Activity.id.desc()).limit(1))
    assert payload is not None and payload["event"] == "cancelled" and payload["late"] is True


# ------------------------------------------------------------------------------------------------ favorites
async def test_the_heart_saves_and_daleel_learns_it(api: Api) -> None:
    salma_id, salma = await api.customer(1)
    assert (await api.http.put("/api/v1/me/favorites/A-019")).status_code == 401
    r = await api.http.put("/api/v1/me/favorites/a-019", headers=salma)
    assert r.status_code == 200 and r.json() == {"codes": ["A-019"]}
    await api.http.put("/api/v1/me/favorites/A-019", headers=salma)                     # twice: still one
    r = await api.http.put("/api/v1/me/favorites/B-418", headers=salma)
    assert set(r.json()["codes"]) == {"A-019", "B-418"}
    assert (await api.http.put("/api/v1/me/favorites/Z-999", headers=salma)).status_code == 404

    async with api.db.session() as s:                                                   # Daleel knows she likes it
        feedback = await s.scalar(select(LeadUnit.feedback).join(Lead, LeadUnit.lead_id == Lead.id)
                                  .join(Unit, LeadUnit.unit_id == Unit.id)
                                  .where(Lead.customer_id == salma_id, Unit.code == "A-019"))
        await s.execute(update(Unit).where(Unit.code == "B-418").values(status=UnitStatus.SOLD))
        await s.commit()
    assert feedback is UnitFeedback.LIKED
    try:
        cards = (await api.http.get("/api/v1/me/favorites", headers=salma)).json()["cards"]
        assert {c["code"]: c["status"] for c in cards} == {"A-019": "available", "B-418": "sold"}  # sold stays

        r = await api.http.delete("/api/v1/me/favorites/A-019", headers=salma)
        assert r.json() == {"codes": ["B-418"]}
        assert (await api.http.delete("/api/v1/me/favorites/A-019", headers=salma)).status_code == 200
        r = await api.http.get("/api/v1/me/favorites/codes", headers=salma)
        assert r.json() == {"codes": ["B-418"]}
        async with api.db.session() as s:
            feedback = await s.scalar(select(LeadUnit.feedback).join(Lead, LeadUnit.lead_id == Lead.id)
                                      .join(Unit, LeadUnit.unit_id == Unit.id)
                                      .where(Lead.customer_id == salma_id, Unit.code == "A-019"))
            kinds = (await s.scalars(select(InteractionEvent.kind).where(InteractionEvent.customer_id == salma_id)
                                     .order_by(InteractionEvent.id))).all()
        assert feedback is UnitFeedback.SHOWN                                            # back to "shown"
        assert kinds == [InteractionKind.FAVORITE, InteractionKind.FAVORITE, InteractionKind.UNFAVORITE]
    finally:
        async with api.db.session() as s:
            await s.execute(update(Unit).where(Unit.code == "B-418").values(status=UnitStatus.AVAILABLE))
            await s.commit()


# ------------------------------------------------------------------------------------------------ requests
async def test_my_requests_and_withdrawing_one(api: Api) -> None:
    salma_id, salma = await api.customer(1)
    _, omar = await api.customer(2)
    crm = api.container.my_requests._crm
    call = await crm.request_handoff(salma_id, HandoffReason.HUMAN_REQUESTED, "عايزة حد يكلمني عن A-019",
                                     key=f"t:{uuid.uuid4()}", actor=ActorType.AGENT)
    discount = await crm.request_handoff(salma_id, HandoffReason.DISCOUNT_REQUEST, "بتسأل عن خصم على A-019",
                                         key=f"t:{uuid.uuid4()}", actor=ActorType.AGENT)
    async with api.db.session() as s:
        await s.execute(update(HandoffTicket).where(HandoffTicket.code == discount.ticket.code)
                        .values(status=TicketStatus.ASSIGNED))
        await s.commit()

    r = await api.http.get("/api/v1/me/requests", headers=salma)
    rows = {q["code"]: q for q in r.json()["requests"]}
    one, two = rows[call.ticket.code], rows[discount.ticket.code]
    assert one["reason_ar"] == "طلبت تكلم حد من المبيعات" and one["status_ar"] == "مستني حد يستلمه"
    assert one["can_cancel"] is True and one["due_ar"].startswith("هيتواصل معاك حد من فريق المبيعات قبل")
    assert "يكلمني" not in r.text                                          # the rep's summary stays internal
    assert two["status_ar"] == "مع موظف المبيعات" and two["can_cancel"] is False

    assert (await api.http.post(f"/api/v1/me/requests/{call.ticket.code}/cancel", headers=omar)).status_code == 404
    r = await api.http.post(f"/api/v1/me/requests/{call.ticket.code}/cancel", headers=salma)
    assert r.status_code == 200 and "ومحدش هيكلمك" in r.json()["message_ar"]
    r = await api.http.post(f"/api/v1/me/requests/{discount.ticket.code}/cancel", headers=salma)
    assert r.status_code == 409
    rows = {q["code"]: q for q in (await api.http.get("/api/v1/me/requests", headers=salma)).json()["requests"]}
    assert rows[call.ticket.code]["status_ar"] == "اتلغى" and rows[call.ticket.code]["due_ar"] is None
    async with api.db.session() as s:
        assert await s.scalar(select(func.count()).select_from(HandoffTicket)) == 2
