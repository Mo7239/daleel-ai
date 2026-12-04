"""The team dashboard's "المعاينات" (batch S2): the sales center's viewings day by day.

    the days       yesterday + the next 13 days, each with how many viewings it has (Friday: closed)
    a day          its hours (10 الصبح … 5 العصر) with who booked each one, and the day's numbers
    attended       "حضر" / "محضرش" once the viewing has started (and up to 3 days after; a mistake can be flipped)
    cancelling     before it starts, with a reason kept internal; the customer gets an email that the team had to
                   cancel it and a link to book again (never the reason: the team's notes stay inside)
    closing        an hour the team can't cover takes no NEW bookings (customers see it as full); the ones already
                   booked stay — each is cancelled on its own, on purpose

Everyone on the team can do all of it (it is the center's daily work); every action goes to the audit log.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from daleel.auth.contacts import Contact
from daleel.auth.email_templates import (
    BookingFacts,
    Email,
    viewing_cancelled_by_team_email,
    viewing_cancelled_unit_gone_email,
)
from daleel.auth.senders import MailTransport
from daleel.auth.sessions import Principal
from daleel.core.clock import Clock
from daleel.core.config import BookingSettings
from daleel.core.errors import Conflict, NotFound
from daleel.core.logging import get_logger
from daleel.db.models import (
    Activity,
    AuditLog,
    Booking,
    Building,
    Customer,
    Lead,
    Phase,
    Project,
    Unit,
    ViewingSlot,
)
from daleel.db.session import Database
from daleel.domain.arabic_time import day_label, hour_label, when_label
from daleel.domain.enums import ActivityKind, ActorType, BookingStatus, ContactKind, StaffCancelReason
from daleel.services.leads import ProjectDirectory
from daleel.services.slots import SlotPlanner
from daleel.services.team import local_phone
from daleel.services.viewings import place_of

log = get_logger(__name__)

DAYS_BACK = 1                         # the strip starts yesterday (late "حضر" / "محضرش")
DAYS_SHOWN = 14
MARK_WINDOW = timedelta(days=3)       # attendance can be recorded (or corrected) this long after the start

SHOWN = (BookingStatus.BOOKED, BookingStatus.COMPLETED, BookingStatus.NO_SHOW)
CANCEL_AR = {
    StaffCancelReason.NO_STAFF: "مفيش حد فاضي",
    StaffCancelReason.UNIT_GONE: "الوحدة اتباعت أو اتحجزت",
    StaffCancelReason.CUSTOMER_ASKED: "العميل طلب يلغي",
    StaffCancelReason.DUPLICATE: "حجز مكرر",
    StaffCancelReason.OTHER: "سبب تاني",
}

State = Literal["booked", "attended", "no_show"]


# ------------------------------------------------------------------------------------------------ shapes
class DayChip(BaseModel):
    """Output: one day of the strip."""
    day: date
    label_ar: str                     # "الخميس 26 نوفمبر"
    hint_ar: str | None               # "النهارده" / "بكرة" / "امبارح"
    closed: bool                      # the center is closed that day (Friday)
    viewings: int


class DaysOut(BaseModel):
    today: date
    days: list[DayChip]


class ViewingRow(BaseModel):
    """Output: one booked viewing in an hour."""
    code: str
    customer_name: str
    phone: str | None
    unit_code: str | None
    state: State
    cancel_reason_ar: str | None = None
    can_mark: bool                    # started, and not more than 3 days ago
    can_cancel: bool                  # not started yet


class HourOut(BaseModel):
    id: uuid.UUID
    starts_at: datetime               # Cairo local
    label_ar: str                     # "12 الضهر"
    capacity: int
    booked: int
    closed: bool
    started: bool
    viewings: list[ViewingRow]


class Numbers(BaseModel):
    total: int
    attended: int
    no_show: int
    pending: int


class DayOut(BaseModel):
    """Output: GET /staff/viewings/{day}."""
    day: date
    label_ar: str
    closed: bool
    numbers: Numbers
    hours: list[HourOut]


class CancelIn(BaseModel):
    reason: StaffCancelReason


class MarkIn(BaseModel):
    attended: bool


class ViewingsBoard:
    def __init__(self, db: Database, clock: Clock, planner: SlotPlanner, projects: ProjectDirectory,
                 rules: BookingSettings, mail: MailTransport, site_url: str) -> None:
        self._db = db
        self._clock = clock
        self._planner = planner
        self._projects = projects
        self._rules = rules
        self._mail = mail
        self._site_url = site_url

    # -------------------------------------------------------------------------------------------- reading
    async def days(self, project: str | None = None) -> DaysOut:
        """`project`: whose sales center (its code; none → the main project) — batch P1."""
        today = self._clock.today_local()
        first = today - timedelta(days=DAYS_BACK)
        counts = await self._counts(first, first + timedelta(days=DAYS_SHOWN), await self._projects.project_id(project))
        hints = {today - timedelta(days=1): "امبارح", today: "النهارده", today + timedelta(days=1): "بكرة"}
        chips = []
        for i in range(DAYS_SHOWN):
            day = first + timedelta(days=i)
            chips.append(DayChip(day=day, label_ar=day_label(day), hint_ar=hints.get(day),
                                 closed=day.weekday() in self._rules.closed_weekdays, viewings=counts.get(day, 0)))
        return DaysOut(today=today, days=chips)

    async def day(self, day: date, project: str | None = None) -> DayOut:
        project_id = await self._projects.project_id(project)
        if day >= self._clock.today_local():
            await self._planner.ensure(project_id)            # the hours exist before anyone books them
        start, end = self._bounds(day)
        now = self._clock.now_utc()
        async with self._db.session() as s:
            slots = (await s.scalars(select(ViewingSlot).where(ViewingSlot.project_id == project_id,
                                                               ViewingSlot.starts_at >= start,
                                                               ViewingSlot.starts_at < end)
                                     .order_by(ViewingSlot.starts_at))).all()
            rows = (await s.execute(
                select(Booking, Customer.full_name, Customer.phone_e164, Unit.code)
                .join(Lead, Booking.lead_id == Lead.id).join(Customer, Lead.customer_id == Customer.id)
                .outerjoin(Unit, Booking.unit_id == Unit.id)
                .where(Booking.slot_id.in_([sl.id for sl in slots]), Booking.status.in_(SHOWN),
                       Customer.is_synthetic.is_(False))
                .order_by(Booking.created_at))).all() if slots else []
        by_slot: dict[uuid.UUID, list[ViewingRow]] = {}
        tz = self._clock.tz
        for b, name, phone, unit in rows:
            slot = next(sl for sl in slots if sl.id == b.slot_id)
            started = slot.starts_at <= now
            by_slot.setdefault(b.slot_id, []).append(ViewingRow(
                code=b.code, customer_name=name, phone=local_phone(phone), unit_code=unit,
                state=_state(b.status), can_mark=started and now - slot.starts_at <= MARK_WINDOW,
                can_cancel=not started and b.status is BookingStatus.BOOKED))
        hours = [HourOut(id=sl.id, starts_at=sl.starts_at.astimezone(tz),
                         label_ar=hour_label(sl.starts_at.astimezone(tz)), capacity=sl.capacity,
                         booked=len(by_slot.get(sl.id, [])), closed=sl.closed_at is not None,
                         started=sl.starts_at <= now, viewings=by_slot.get(sl.id, [])) for sl in slots]
        every = [v for h in hours for v in h.viewings]
        numbers = Numbers(total=len(every), attended=sum(v.state == "attended" for v in every),
                          no_show=sum(v.state == "no_show" for v in every),
                          pending=sum(v.state == "booked" for v in every))
        return DayOut(day=day, label_ar=day_label(day), closed=day.weekday() in self._rules.closed_weekdays,
                      numbers=numbers, hours=hours)

    # -------------------------------------------------------------------------------------------- working
    async def mark(self, me: Principal, code: str, attended: bool) -> ViewingRow:
        """حضر / محضرش: once it started, up to 3 days after; a mistake can be flipped."""
        now = self._clock.now_utc()
        async with self._db.session() as s:
            b = await self._booking(s, code)
            if b.status not in SHOWN or b.slot.starts_at > now:
                raise Conflict("المعاينة لسه مبدأتش." if b.slot.starts_at > now else "المعاينة دي اتلغت.")
            if now - b.slot.starts_at > MARK_WINDOW:
                raise Conflict("فات أكتر من 3 أيام على المعاينة دي.")
            b.status = BookingStatus.COMPLETED if attended else BookingStatus.NO_SHOW
            b.marked_at, b.marked_by_id = now, me.subject_id
            self._log(s, me, b, "attended" if attended else "no_show", now)
            await s.commit()
        return await self._row(code)

    async def cancel(self, me: Principal, code: str, reason: StaffCancelReason) -> ViewingRow:
        """Before it starts. The customer is emailed (that it was cancelled — never why)."""
        return await self._cancel(me, code, reason, viewing_cancelled_by_team_email, "viewing_cancelled_team")

    async def cancel_unit_gone(self, me: Principal, code: str) -> ViewingRow:
        """The unit was reserved or sold to someone else (الوحدات: "اتحجزت" / "اتباعت"). The email says the unit is no
        longer available and points to the others."""
        return await self._cancel(me, code, StaffCancelReason.UNIT_GONE, viewing_cancelled_unit_gone_email,
                                  "viewing_cancelled_unit_gone")

    async def _cancel(self, me: Principal, code: str, reason: StaffCancelReason,
                      template: Callable[[BookingFacts, str], Email], purpose: str) -> ViewingRow:
        now = self._clock.now_utc()
        async with self._db.session() as s:
            b = await self._booking(s, code)
            if b.status is not BookingStatus.BOOKED:
                raise Conflict("المعاينة دي مش محجوزة دلوقتي.")
            if b.slot.starts_at <= now:
                raise Conflict("المعاينة بدأت خلاص: سجّل حضر أو محضرش.")
            b.status, b.cancelled_at = BookingStatus.CANCELLED, now
            b.cancel_reason, b.cancelled_by_id = reason, me.subject_id
            self._log(s, me, b, "cancelled_by_team", now, reason=reason.value)
            facts, to = await self._facts(s, b)
            await s.commit()
        if to and facts:
            try:
                await self._mail.deliver(Contact(ContactKind.EMAIL, to), template(facts, self._site_url), purpose)
            except Exception:                              # cancelled already: a failed email is logged, never undone
                log.exception("viewing_email_failed", booking=code, purpose=purpose)
        row = await self._row(code)
        return row.model_copy(update={"cancel_reason_ar": CANCEL_AR[reason]})

    async def close_hour(self, me: Principal, slot_id: uuid.UUID, closed: bool) -> HourOut:
        """Close an hour (no NEW bookings; the booked ones stay) or open it again. Only hours still to come."""
        now = self._clock.now_utc()
        async with self._db.session() as s:
            slot = await s.scalar(select(ViewingSlot).where(ViewingSlot.id == slot_id).with_for_update())
            if slot is None:
                raise NotFound("الميعاد ده مش موجود.")
            if slot.starts_at <= now:
                raise Conflict("الميعاد ده عدّى.")
            slot.closed_at, slot.closed_by_id = (now, me.subject_id) if closed else (None, None)
            s.add(AuditLog(occurred_at=now, actor_type=ActorType.STAFF, actor_id=str(me.subject_id),
                           action="slot.close" if closed else "slot.open", entity_type="viewing_slot",
                           entity_id=str(slot.id), after={"starts_at": slot.starts_at.isoformat()}))
            await s.commit()
            local = slot.starts_at.astimezone(self._clock.tz)
        day = await self.day(local.date())
        return next(h for h in day.hours if h.id == slot_id)

    # -------------------------------------------------------------------------------------------- helpers
    def _bounds(self, day: date) -> tuple[datetime, datetime]:
        tz = self._clock.tz
        start = datetime.combine(day, time(0), tzinfo=tz)
        return start, start + timedelta(days=1)

    async def _counts(self, first: date, last: date, project_id: uuid.UUID) -> dict[date, int]:
        start, _ = self._bounds(first)
        end, _ = self._bounds(last)
        async with self._db.session() as s:
            starts = (await s.scalars(
                select(ViewingSlot.starts_at).join(Booking, Booking.slot_id == ViewingSlot.id)
                .join(Lead, Booking.lead_id == Lead.id).join(Customer, Lead.customer_id == Customer.id)
                .where(ViewingSlot.project_id == project_id, ViewingSlot.starts_at >= start,
                       ViewingSlot.starts_at < end, Booking.status.in_(SHOWN),
                       Customer.is_synthetic.is_(False)))).all()
        out: dict[date, int] = {}
        for at in starts:
            d = at.astimezone(self._clock.tz).date()
            out[d] = out.get(d, 0) + 1
        return out

    @staticmethod
    async def _booking(s: AsyncSession, code: str) -> Booking:
        b = await s.scalar(select(Booking).where(Booking.code == code.strip().upper())
                           .options(selectinload(Booking.slot)).with_for_update())
        if b is None:
            raise NotFound("الحجز ده مش موجود.")
        return b

    async def _row(self, code: str) -> ViewingRow:
        async with self._db.session() as s:
            b = await self._booking(s, code)
            day = b.slot.starts_at.astimezone(self._clock.tz).date()
        found = next((v for h in (await self.day(day)).hours for v in h.viewings if v.code == b.code), None)
        if found is not None:
            return found
        return ViewingRow(code=b.code, customer_name="", phone=None, unit_code=None, state="booked",
                          can_mark=False, can_cancel=False)           # cancelled: no longer on the day

    async def _facts(self, s: AsyncSession, b: Booking) -> tuple[BookingFacts | None, str | None]:
        lead = await s.get(Lead, b.lead_id)
        customer = await s.get(Customer, lead.customer_id) if lead else None
        to = customer.verified_email if customer and customer.deleted_at is None else None
        if b.unit_id is None:
            return None, to
        unit = await s.scalar(select(Unit).where(Unit.id == b.unit_id)
                              .options(selectinload(Unit.unit_type),
                                       selectinload(Unit.building).selectinload(Building.phase)
                                       .selectinload(Phase.project)))
        if unit is None:
            return None, to
        project: Project = unit.building.phase.project
        title = unit.unit_type.name_ar + (" بجنينة" if unit.garden_m2 > 0 else "")
        return BookingFacts(booking_code=b.code, unit_code=unit.code, unit_title=title,
                            when_ar=when_label(b.slot.starts_at.astimezone(self._clock.tz)),
                            place_ar=place_of(project), minutes=b.slot.duration_minutes), to

    @staticmethod
    def _log(s: AsyncSession, me: Principal, b: Booking, event: str, now: datetime, **extra: str) -> None:
        s.add(Activity(lead_id=b.lead_id, kind=ActivityKind.BOOKING, actor_type=ActorType.STAFF, occurred_at=now,
                       payload={"event": event, "booking": b.code, "staff": str(me.subject_id), **extra}))
        s.add(AuditLog(occurred_at=now, actor_type=ActorType.STAFF, actor_id=str(me.subject_id),
                       action=f"booking.{event}", entity_type="booking", entity_id=str(b.id), after=extra or None))


def _state(status: BookingStatus) -> State:
    return "attended" if status is BookingStatus.COMPLETED else "no_show" if status is BookingStatus.NO_SHOW \
        else "booked"
