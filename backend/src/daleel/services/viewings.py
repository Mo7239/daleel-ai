"""Booking a viewing from the unit page: the calendar to choose from, the booking itself, and its email.

The rules and the locking live in BookingService (the chat books through it too); this adds what a WEBSITE needs:

    calendar   every day of the booking window with every slot — the full ones too, crossed out with the reason
               (the agent only ever needs the free ones)
    book       BookingService.book + the answer written for a person ("السبت 5 ديسمبر الساعة 1 الضهر"),
               the nearest free times when the chosen one was just taken, and the confirmation email
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from enum import StrEnum

from pydantic import BaseModel

from daleel.auth.contacts import Contact
from daleel.auth.email_templates import BookingFacts, booking_email
from daleel.auth.ratelimit import FixedWindowLimiter
from daleel.auth.senders import MailTransport
from daleel.core.clock import Clock
from daleel.core.errors import NotFound
from daleel.core.logging import get_logger
from daleel.db.models import Customer, Project
from daleel.db.session import Database
from daleel.domain.arabic_time import day_label, hour_label, when_label
from daleel.domain.booking import BookingOutcome, BookingResult, BookingView, SlotView
from daleel.domain.enums import ActorType, ContactKind, UnitStatus
from daleel.repositories.booking import BookingRepository
from daleel.repositories.catalog import UnitRepository
from daleel.services.booking import BookingService
from daleel.services.slots import SlotPlanner

log = get_logger(__name__)

FEW_LEFT = 2                     # a day with this many free times or fewer gets the yellow "قربت تخلص" dot
BOOK_LIMIT = (10, 60)            # booking requests per customer per minute (a person needs one or two)


class SlotState(StrEnum):
    FREE = "free"
    FULL = "full"                # every sales rep is busy at that hour
    UNIT_TAKEN = "unit_taken"    # another customer views THIS unit at that hour
    YOURS = "yours"              # this customer already has a viewing at that hour
    TOO_SOON = "too_soon"        # starts in less than the minimum notice (or already passed)


class DayState(StrEnum):
    OPEN = "open"                # green dot
    FEW = "few"                  # yellow dot
    FULL = "full"                # faded and crossed out
    CLOSED = "closed"            # no viewings that day (Friday)
    PAST = "past"                # today, after the last bookable time


SLOT_REASON_AR = {
    SlotState.FULL: "الميعاد ده اتملى",
    SlotState.UNIT_TAKEN: "فيه عميل تاني بيعاين الوحدة دي في الميعاد ده",
    SlotState.YOURS: "عندك معاينة تانية في نفس الميعاد",
    SlotState.TOO_SOON: "الميعاد قريب أوي، لازم تحجز قبلها بساعتين على الأقل",
}


class CalendarSlot(BaseModel):
    starts_at: datetime          # Cairo local, with its offset (send it back as is to book it)
    label_ar: str                # "1 الضهر"
    state: SlotState
    reason_ar: str | None        # why it can't be chosen (None when free)


class CalendarDay(BaseModel):
    day: date
    label_ar: str                # "السبت 5 ديسمبر"
    state: DayState
    free_count: int
    slots: list[CalendarSlot]


class MyViewing(BaseModel):
    """A viewing the customer already holds (shown instead of the booking button)."""
    code: str                    # "B-4K9Q2M"
    unit_code: str
    starts_at: datetime          # Cairo local
    when_ar: str                 # "السبت 5 ديسمبر الساعة 1 الضهر"
    minutes: int

    @classmethod
    def of(cls, view: BookingView, minutes: int) -> MyViewing:
        return cls(code=view.code, unit_code=view.unit_code, starts_at=view.starts_at,
                   when_ar=when_label(view.starts_at), minutes=minutes)


class Availability(BaseModel):
    """Output: GET /units/{code}/availability."""
    unit_code: str
    minutes: int                          # how long a viewing takes
    place_ar: str                         # where it happens
    can_book: bool
    refusal_ar: str | None                # why not (sold, already booked this unit, too many viewings)
    my_viewing: MyViewing | None          # this customer's upcoming viewing of THIS unit
    days: list[CalendarDay]               # today … the end of the booking window


class Alternative(BaseModel):
    starts_at: datetime
    label_ar: str                         # "الأحد 6 ديسمبر الساعة 11 الصبح"


class BookingReply(BaseModel):
    """Output: POST /bookings. `booked` false = a refusal the person can act on (message + alternatives)."""
    booked: bool
    result: BookingResult
    message_ar: str
    viewing: MyViewing | None             # the new booking — or, for duplicate_unit / customer_busy, the existing one
    alternatives: list[Alternative]       # the nearest free times for this unit (when the chosen one failed)
    replayed: bool                        # the same request was sent twice: nothing new was booked


REFUSAL_AR = {
    BookingResult.SLOT_NOT_OFFERED: "مفيش معاينات في الميعاد ده.",
    BookingResult.OUTSIDE_WINDOW: "الميعاد ده برا الفترة المسموحة للحجز (من بعد ساعتين لحد أسبوعين).",
    BookingResult.SLOT_FULL: "الميعاد ده لسه متملي. اختار ميعاد من دول:",
    BookingResult.UNIT_TAKEN: "فيه عميل تاني لسه حاجز معاينة للوحدة دي في نفس الميعاد. اختار ميعاد من دول:",
    BookingResult.CUSTOMER_BUSY: "عندك معاينة تانية في نفس الميعاد.",
    BookingResult.DUPLICATE_UNIT: "عندك معاينة للوحدة دي بالفعل.",
    BookingResult.TOO_MANY_ACTIVE: "عندك أقصى عدد معاينات جاية. لما واحدة تخلص أو تلغيها تقدر تحجز تاني.",
    BookingResult.UNIT_UNAVAILABLE: "الوحدة دي مبقتش متاحة للمعاينة.",
}


class ViewingDesk:
    def __init__(self, db: Database, clock: Clock, bookings: BookingService, planner: SlotPlanner,
                 mail: MailTransport, site_url: str, limits: FixedWindowLimiter) -> None:
        self._db = db
        self._limits = limits
        self._clock = clock
        self._bookings = bookings
        self._planner = planner
        self._mail = mail
        self._site_url = site_url
        self._planned_on: dict[uuid.UUID, date] = {}        # project → the day its slots were last made sure of

    # -------------------------------------------------------------------------------------------- calendar
    async def availability(self, unit_code: str, customer_id: uuid.UUID,
                           replacing: str | None = None) -> Availability:
        """`replacing` = the code of the customer's viewing being moved: the calendar is drawn as if it weren't
        booked (its own hour is free to pick again, and it doesn't count as "already booked this unit")."""
        rules = self._bookings.rules
        async with self._db.session() as s:
            unit = await UnitRepository(s).get_by_code(unit_code)
            if unit is None:
                raise NotFound("الوحدة دي مش موجودة.", unit_code=unit_code)
            project = unit.building.phase.project
        await self._ensure_slots(project.id)

        tz = self._clock.tz
        today = self._clock.today_local()
        start = datetime.combine(today, datetime.min.time(), tzinfo=tz)
        end = start + timedelta(days=rules.horizon_days + 1)
        async with self._db.session() as s:
            rows = await BookingRepository(s).slots_with_use(project.id, start, end, unit.id)
        mine = [b for b in await self._bookings.upcoming(customer_id)
                if replacing is None or b.code != replacing.strip().upper()]
        my_hours = {b.starts_at for b in mine}
        my_unit = next((b for b in mine if b.unit_code == unit.code), None)

        now = self._clock.now_utc()
        earliest, latest = now + timedelta(hours=rules.min_notice_hours), now + timedelta(days=rules.horizon_days)
        by_day: dict[date, list[CalendarSlot]] = {}
        for slot, used, unit_taken in rows:
            if slot.starts_at >= latest:
                continue
            local = slot.starts_at.astimezone(tz)
            if slot.starts_at < earliest:
                state = SlotState.TOO_SOON
            elif local in my_hours:
                state = SlotState.YOURS
            elif unit_taken:
                state = SlotState.UNIT_TAKEN
            elif used >= slot.capacity or slot.closed_at is not None:    # closed by the team: shown as full
                state = SlotState.FULL
            else:
                state = SlotState.FREE
            by_day.setdefault(local.date(), []).append(
                CalendarSlot(starts_at=local, label_ar=hour_label(local), state=state,
                             reason_ar=SLOT_REASON_AR.get(state)))

        days = []
        for offset in range(rules.horizon_days + 1):
            day = today + timedelta(days=offset)
            slots = by_day.get(day, [])
            free = sum(s.state is SlotState.FREE for s in slots)
            days.append(CalendarDay(day=day, label_ar=day_label(day), state=_day_state(slots, free), free_count=free,
                                    slots=slots))

        refusal = None
        if unit.status is not UnitStatus.AVAILABLE:
            refusal = REFUSAL_AR[BookingResult.UNIT_UNAVAILABLE]
        elif my_unit is not None:
            refusal = REFUSAL_AR[BookingResult.DUPLICATE_UNIT]
        elif len(mine) >= rules.max_active_per_customer:
            refusal = REFUSAL_AR[BookingResult.TOO_MANY_ACTIVE]
        return Availability(unit_code=unit.code, minutes=rules.slot_minutes, place_ar=place_of(project),
                            can_book=refusal is None, refusal_ar=refusal,
                            my_viewing=MyViewing.of(my_unit, rules.slot_minutes) if my_unit else None, days=days)

    async def _ensure_slots(self, project_id: uuid.UUID) -> None:
        """Viewing slots are rows (a booking locks its row). Make sure today's window exists — once a day per
        project and process (the planner only adds what's missing, so a second process doing it too is harmless)."""
        today = self._clock.today_local()
        if self._planned_on.get(project_id) != today:
            await self._planner.ensure(project_id)
            self._planned_on[project_id] = today

    # -------------------------------------------------------------------------------------------- booking
    async def book(self, customer_id: uuid.UUID, unit_code: str, starts_at: datetime,
                   idempotency_key: str) -> BookingReply:
        """Input: who (from the token), which unit and time (Cairo; as the calendar sent it), the request's
        one-time key. Output: the booking, or why not and what else to pick. The email is sent separately
        (`send_confirmation`) so the person never waits for it."""
        await self._limits.hit(f"customer:{customer_id}", *BOOK_LIMIT)            # RateLimited (429)
        outcome = await self._bookings.book(customer_id, unit_code, starts_at,
                                            idempotency_key=f"web:{customer_id}:{idempotency_key}",
                                            actor=ActorType.CUSTOMER)
        return self.reply(outcome)

    async def book_for(self, customer_id: uuid.UUID, unit_code: str, starts_at: datetime,
                       idempotency_key: str, staff_id: uuid.UUID) -> BookingReply:
        """A sales rep books for the customer (on the phone): the same rules as the customer's own booking, recorded
        as done by the team. The caller sends the confirmation email."""
        outcome = await self._bookings.book(customer_id, unit_code, starts_at, idempotency_key=idempotency_key,
                                            actor=ActorType.STAFF, staff_id=staff_id)
        return self.reply(outcome)

    def reply(self, outcome: BookingOutcome) -> BookingReply:
        """The answer a person reads, for a booking or a move (my_viewings uses it too)."""
        minutes = self._bookings.rules.slot_minutes
        viewing = MyViewing.of(outcome.booking, minutes) if outcome.booking else None
        if outcome.ok:
            message = f"تمام، معاينتك {viewing.when_ar if viewing else ''}."
        else:
            message = REFUSAL_AR[outcome.result]
            if viewing is not None:
                message += f" ({viewing.when_ar}، كود الحجز {viewing.code})"
        return BookingReply(booked=outcome.ok, result=outcome.result, message_ar=message, viewing=viewing,
                            alternatives=[_alternative(a) for a in outcome.alternatives], replayed=outcome.replayed)

    async def send_confirmation(self, customer_id: uuid.UUID, viewing: MyViewing) -> None:
        """The confirmation email — to the customer's VERIFIED email only. Never raises: the booking is already
        made, and a failed email must not look like a failed booking (it is logged)."""
        try:
            async with self._db.session() as s:
                customer = await s.get(Customer, customer_id)
                unit = await UnitRepository(s).get_by_code(viewing.unit_code)
            if customer is None or unit is None or not customer.email or customer.email_verified_at is None:
                return
            title = unit.unit_type.name_ar + (" بجنينة" if unit.garden_m2 > 0 else "")
            facts = BookingFacts(booking_code=viewing.code, unit_code=viewing.unit_code, unit_title=title,
                                 when_ar=viewing.when_ar, place_ar=place_of(unit.building.phase.project),
                                 minutes=viewing.minutes)
            await self._mail.deliver(Contact(ContactKind.EMAIL, customer.email), booking_email(facts, self._site_url),
                                     "booking_confirmed")
        except Exception:
            log.exception("booking_email_failed", booking=viewing.code)


def _day_state(slots: list[CalendarSlot], free: int) -> DayState:
    if not slots:
        return DayState.CLOSED
    if all(s.state is SlotState.TOO_SOON for s in slots):
        return DayState.PAST
    if free == 0:
        return DayState.FULL
    return DayState.FEW if free <= FEW_LEFT else DayState.OPEN


def _alternative(slot: SlotView) -> Alternative:
    return Alternative(starts_at=slot.starts_at, label_ar=when_label(slot.starts_at))


def place_of(project: Project) -> str:
    """"مركز مبيعات دليل، التجمع الخامس، القاهرة الجديدة" (viewings start at the project's sales center)."""
    return f"مركز مبيعات {project.name_ar}، {project.district_ar}، {project.city_ar}"
