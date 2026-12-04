"""The admin's "أداء الفريق" over HTTP: requests taken and closed in the period (median time to take one, on time or
late with the longest wait, how they were closed), viewings marked, reminders past due, prices and offers prepared;
anything older than the period left out; admins only. Real MySQL + Redis."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from daleel.db.models import Booking, HandoffTicket, Reminder
from daleel.domain.enums import BookingStatus, HandoffReason, TicketOutcome, TicketStatus
from daleel.services.leads import ProjectDirectory, ensure_lead
from daleel.services.team_performance import duration_ar
from tests.integration.api.test_bookings_api import Api, free_slots
from tests.integration.api.test_customers_desk_api import rep

PERF = "/api/v1/staff/team/performance"


def test_durations_read_like_people_say_them() -> None:
    assert [duration_ar(x) for x in (0.3, 1, 2, 7, 23, 60, 125, 180, 1500)] == [
        "أقل من دقيقة", "دقيقة", "دقيقتين", "7 دقايق", "23 دقيقة", "ساعة", "ساعتين و5 دقايق", "3 ساعات", "يوم وساعة"]


async def test_the_numbers_come_from_what_was_recorded(api: Api) -> None:
    salma_id, salma = await api.customer(1)
    nour, nour_headers = await rep(api, "نور حسن", "01011111111")
    ahmed, _ = await rep(api, "أحمد سمير", "01022222222")
    nour_id, ahmed_id = uuid.UUID(nour), uuid.UUID(ahmed)
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    lead_id = await ensure_lead(api.db, salma_id,
                                await ProjectDirectory(api.db, api.container.settings.app.project_code).project_id())
    now = datetime.now(UTC)

    def ticket(code: str, staff: uuid.UUID, opened_h: float, taken_h: float, promised_h: float,
               outcome: TicketOutcome) -> HandoffTicket:
        return HandoffTicket(code=code, lead_id=lead_id, reason=HandoffReason.HUMAN_REQUESTED, summary_ar="x",
                             sla_due_at=now - timedelta(hours=promised_h), idempotency_key=code,
                             created_at=now - timedelta(hours=opened_h), claimed_at=now - timedelta(hours=taken_h),
                             assigned_to_id=staff, resolved_by_id=staff, resolved_at=now - timedelta(hours=taken_h),
                             status=TicketStatus.RESOLVED, outcome=outcome)

    async with api.db.session() as s:
        s.add_all([ticket("T-ONTIME1", nour_id, 3, 3 - 10 / 60, 2, TicketOutcome.AGREED),      # 10 min, on time
                   ticket("T-LATE001", nour_id, 5, 1, 4, TicketOutcome.FOLLOW_UP),             # 4 h, 3 h late
                   ticket("T-OLD0001", ahmed_id, 40 * 24, 35 * 24, 39 * 24, TicketOutcome.AGREED)])   # outside
        s.add(Reminder(staff_id=nour_id, lead_id=lead_id, due_at=now - timedelta(hours=2), note="كلمها",
                       created_at=now - timedelta(days=1)))
        await s.commit()
    slot = free_slots(await api.calendar("A-019", salma))[0]
    assert (await api.book("A-019", slot["starts_at"], salma)).status_code == 201
    async with api.db.session() as s:
        await s.execute(update(Booking).where(Booking.lead_id == lead_id)
                        .values(status=BookingStatus.COMPLETED, marked_at=now, marked_by_id=nour_id))
        await s.commit()

    assert (await api.http.get(PERF, headers=nour_headers)).status_code == 403                  # admins only
    out = (await api.http.get(PERF, params={"period": "30d"}, headers=admin)).json()
    assert out["period_ar"] == "آخر 30 يوم" and out["range_ar"].startswith("من ")
    first = out["members"][0]
    assert first["full_name"] == "نور حسن"
    assert (first["claimed"], first["closed"], first["agreed"], first["on_time_pct"]) == (2, 2, 1, 50)
    assert first["pickup_ar"] == "ساعتين و5 دقايق"                                     # the median of 10 min and 4 h
    assert first["longest_late"] == {"code": "T-LATE001", "late_ar": "3 ساعات"}
    assert first["outcomes"] == {"اتفقنا / اتحل": 1, "محتاج متابعة": 1}
    assert (first["attended"], first["no_show"], first["late_reminders"]) == (1, 0, 1)
    ahmed = next(m for m in out["members"] if m["full_name"] == "أحمد سمير")
    assert (ahmed["claimed"], ahmed["closed"], ahmed["pickup_ar"]) == (0, 0, None)          # 35 days ago: not in it
    assert out["totals"] == {"closed": 2, "pickup_ar": "ساعتين و5 دقايق", "on_time_pct": 50, "attended": 1}
    week = (await api.http.get(PERF, params={"period": "7d"}, headers=admin)).json()
    assert week["totals"]["closed"] == 2
    assert (await api.http.get(PERF, params={"period": "year"}, headers=admin)).status_code == 422
