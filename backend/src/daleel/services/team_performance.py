"""The admin's "أداء الفريق" (batch A3): what each team member actually did, only from what the dashboard recorded.

    period          آخر 7 أيام · آخر 30 يوم · الشهر ده (Cairo days)
    requests        استلم: requests they took in the period · قفل: requests they closed (with how) · وقت الاستلام:
                    the MEDIAN time from the request opening to them taking it (a request opened at night and taken
                    in the morning would make an average lie) · في الميعاد: taken before the time promised to the
                    customer · اتفقنا: closed as agreed · late ones: how many, and the longest wait with its code
    viewings        attended / no-show that they recorded on the viewings board
    reminders       their reminders past due and still open, right now
    prices, offers  what they prepared in the period, and how much of it went live
Nothing here is estimated or scored: every number is a count or a time taken from a row.
"""
from __future__ import annotations

import statistics
import uuid
from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import or_, select

from daleel.core.clock import Clock
from daleel.db.models import Booking, HandoffTicket, Offer, PriceRequest, Reminder, Staff
from daleel.db.session import Database
from daleel.domain.enums import (
    BookingStatus,
    OfferStatus,
    PriceRequestStatus,
    ReminderStatus,
    StaffRole,
    TicketOutcome,
    TicketStatus,
)
from daleel.services.price_desk import MONTHS
from daleel.services.request_desk import OUTCOME_AR

Period = Literal["7d", "30d", "month"]
PERIOD_AR: dict[str, str] = {"7d": "آخر 7 أيام", "30d": "آخر 30 يوم", "month": "الشهر ده"}
ROLE_AR = {StaffRole.ADMIN: "أدمن", StaffRole.STAFF: "مبيعات"}
_LIVE_OFFER = (OfferStatus.LIVE, OfferStatus.STOPPED)


def duration_ar(minutes: float) -> str:
    """Egyptian counting words: 0.4 → "أقل من دقيقة" · 12 → "12 دقيقة" · 130 → "ساعتين و10 دقايق" ·
    1500 → "يوم وساعة"."""
    m = max(0, round(minutes))
    if m < 1:
        return "أقل من دقيقة"
    if m < 60:
        return _count(m, "دقيقة", "دقيقتين", "دقايق")
    h, rest = divmod(m, 60)
    if h < 24:
        return _count(h, "ساعة", "ساعتين", "ساعات") + (f" و{_count(rest, 'دقيقة', 'دقيقتين', 'دقايق')}" if rest else "")
    d, h = divmod(h, 24)
    return _count(d, "يوم", "يومين", "أيام") + (f" و{_count(h, 'ساعة', 'ساعتين', 'ساعات')}" if h else "")


def _count(n: int, one: str, two: str, few: str) -> str:
    if n == 1:
        return one
    if n == 2:
        return two
    return f"{n} {few}" if 3 <= n <= 10 else f"{n} {one}"


# ------------------------------------------------------------------------------------------------------- output
class LateRequest(BaseModel):
    code: str                                     # "T-7KD2QA"
    late_ar: str                                  # "2 ساعة و10 دقايق" after the promised time


class MemberPerf(BaseModel):
    """Output: one team member in the period."""
    id: uuid.UUID
    full_name: str
    role_ar: str
    active: bool                                  # False = disabled (their history still counts)
    claimed: int
    closed: int
    pickup_ar: str | None                         # median time to take a request (None = took none)
    on_time_pct: int | None
    agreed: int
    outcomes: dict[str, int]                      # "اتفقنا / اتحل" → 6, ... (only outcomes that happened)
    late: int                                     # taken after the promised time
    longest_late: LateRequest | None
    attended: int
    no_show: int
    late_reminders: int                           # right now, not in the period
    prices_sent: int
    prices_live: int
    offers_sent: int
    offers_live: int


class TeamTotals(BaseModel):
    closed: int
    pickup_ar: str | None
    on_time_pct: int | None
    attended: int


class PerformanceOut(BaseModel):
    """Output of GET /staff/team/performance."""
    period: Period
    period_ar: str
    range_ar: str                                 # "من 30 أكتوبر لحد النهارده"
    totals: TeamTotals
    members: list[MemberPerf]                     # most requests closed first


class TeamPerformance:
    def __init__(self, db: Database, clock: Clock) -> None:
        self._db, self._clock = db, clock

    async def report(self, period: Period) -> PerformanceOut:
        start_day = self._start(period)
        tz = self._clock.tz
        since = datetime.combine(start_day, time.min, tz)
        now = self._clock.now_utc()
        async with self._db.session() as s:
            staff = list(await s.scalars(select(Staff).where(Staff.deleted_at.is_(None))))
            tickets = list(await s.scalars(select(HandoffTicket).where(or_(
                HandoffTicket.claimed_at >= since, HandoffTicket.resolved_at >= since))))
            marked = list(await s.scalars(select(Booking).where(
                Booking.marked_at >= since, Booking.status.in_((BookingStatus.COMPLETED, BookingStatus.NO_SHOW)))))
            overdue = list(await s.scalars(select(Reminder.staff_id).where(
                Reminder.status == ReminderStatus.OPEN, Reminder.due_at < now)))
            prices = list(await s.scalars(select(PriceRequest).where(PriceRequest.created_at >= since)))
            offers = list(await s.scalars(select(Offer).where(Offer.created_at >= since)))

        late_reminders = Counter(overdue)
        members = [self._member(m, since, tickets, marked, late_reminders, prices, offers) for m in staff]
        members = [m for m in members if m.active or m.claimed or m.closed or m.attended or m.no_show]
        members.sort(key=lambda m: (-m.closed, -m.claimed, m.full_name))

        taken = [t for t in tickets if t.claimed_at and t.claimed_at >= since]
        waits = [(t.claimed_at - t.created_at).total_seconds() / 60 for t in taken if t.claimed_at]
        on_time = [t.claimed_at <= t.sla_due_at for t in taken if t.claimed_at]
        totals = TeamTotals(
            closed=sum(m.closed for m in members),
            pickup_ar=duration_ar(statistics.median(waits)) if waits else None,
            on_time_pct=round(100 * sum(on_time) / len(on_time)) if on_time else None,
            attended=sum(m.attended for m in members))
        today = self._clock.today_local()
        return PerformanceOut(period=period, period_ar=PERIOD_AR[period],
                              range_ar=f"من {start_day.day} {MONTHS[start_day.month - 1]} لحد النهارده"
                              if start_day != today else "النهارده", totals=totals, members=members)

    def _start(self, period: Period) -> date:
        today = self._clock.today_local()
        if period == "month":
            return today.replace(day=1)
        return today - timedelta(days=6 if period == "7d" else 29)

    @staticmethod
    def _member(m: Staff, since: datetime, tickets: list[HandoffTicket], marked: list[Booking],
                late_reminders: Counter[uuid.UUID], prices: list[PriceRequest], offers: list[Offer]) -> MemberPerf:
        taken = [t for t in tickets if t.assigned_to_id == m.id and t.claimed_at and t.claimed_at >= since]
        closed = [t for t in tickets if t.resolved_by_id == m.id and t.status is TicketStatus.RESOLVED
                  and t.resolved_at and t.resolved_at >= since]
        waits = [(t.claimed_at - t.created_at).total_seconds() / 60 for t in taken if t.claimed_at]
        late = [(t, (t.claimed_at - t.sla_due_at).total_seconds() / 60) for t in taken
                if t.claimed_at and t.claimed_at > t.sla_due_at]
        worst = max(late, key=lambda x: x[1], default=None)
        outcomes = Counter(OUTCOME_AR[t.outcome] for t in closed if t.outcome is not None)
        mine_marked = [b for b in marked if b.marked_by_id == m.id]
        my_prices = [p for p in prices if p.requested_by_id == m.id]
        my_offers = [o for o in offers if o.requested_by_id == m.id]
        return MemberPerf(
            id=m.id, full_name=m.full_name, role_ar=ROLE_AR.get(m.role, ""), active=m.disabled_at is None,
            claimed=len(taken), closed=len(closed),
            pickup_ar=duration_ar(statistics.median(waits)) if waits else None,
            on_time_pct=round(100 * (len(taken) - len(late)) / len(taken)) if taken else None,
            agreed=sum(1 for t in closed if t.outcome is TicketOutcome.AGREED),
            outcomes=dict(outcomes.most_common()), late=len(late),
            longest_late=LateRequest(code=worst[0].code, late_ar=duration_ar(worst[1])) if worst else None,
            attended=sum(1 for b in mine_marked if b.status is BookingStatus.COMPLETED),
            no_show=sum(1 for b in mine_marked if b.status is BookingStatus.NO_SHOW),
            late_reminders=late_reminders.get(m.id, 0),
            prices_sent=len(my_prices),
            prices_live=sum(1 for p in my_prices if p.status is PriceRequestStatus.APPROVED),
            offers_sent=len(my_offers), offers_live=sum(1 for o in my_offers if o.status in _LIVE_OFFER))
