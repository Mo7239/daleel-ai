"""The customer's own viewings ("حجوزاتي"): the coming ones and the past ones, cancelling, and moving to another time.

    list        upcoming (soonest first) + past (newest first: done, missed, cancelled) with the unit's card;
                cancel any time until it starts, move until 2 hours before it (BookingSettings)
    cancel      BookingService.cancel (the same rules as the chat) + the "اتلغت" email
    reschedule  BookingService.reschedule (cancel-old + book-new in one transaction) + the "اتغير الميعاد" email

The emails go out after the answer (the route's background tasks), only to a VERIFIED email, and contain only our
own data (codes, times, the project's address).
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import datetime

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from daleel.auth.contacts import Contact
from daleel.auth.email_templates import BookingFacts, Email, viewing_cancelled_email, viewing_moved_email
from daleel.auth.ratelimit import FixedWindowLimiter
from daleel.auth.senders import MailTransport
from daleel.core.clock import Clock
from daleel.core.logging import get_logger
from daleel.db.models import Booking, Customer, Lead, Project, ViewingSlot
from daleel.db.session import Database
from daleel.domain.arabic_time import when_label
from daleel.domain.enums import ActorType, BookingStatus, ContactKind
from daleel.repositories.catalog import UnitRepository
from daleel.services.booking import CUTOFF_AR, BookingService, hours_ar
from daleel.services.cards import CardBuilder, UnitCard
from daleel.services.viewings import BOOK_LIMIT, BookingReply, MyViewing, ViewingDesk, place_of

log = get_logger(__name__)

PAST_SHOWN = 20                  # the past list stops here (the CRM keeps everything)

STATUS_AR = {
    BookingStatus.BOOKED: "متأكدة",
    BookingStatus.CANCELLED: "اتلغت",
    BookingStatus.COMPLETED: "حضرتها",
    BookingStatus.NO_SHOW: "ماحضرتهاش",
}
PASSED_AR = "خلص ميعادها"       # booked, and its time has passed (staff haven't marked it yet)


class ViewingCard(BaseModel):
    """Output: one viewing on the bookings page."""
    code: str                            # "B-4K9Q2M"
    unit: UnitCard | None                # the unit's card (cover, title, price) — None if the unit was removed
    unit_code: str
    starts_at: datetime                  # Cairo local
    when_ar: str                         # "السبت 5 ديسمبر الساعة 1 الضهر"
    minutes: int
    place_ar: str
    status: BookingStatus
    status_ar: str
    can_cancel: bool                     # an upcoming viewing: cancel any time until it starts
    can_change: bool                     # move allowed right now (until 2 hours before it)
    change_note_ar: str | None           # why it can't be moved any more (less than 2 hours away)


class MyViewingsOut(BaseModel):
    """Output: GET /me/viewings."""
    upcoming: list[ViewingCard]
    past: list[ViewingCard]
    cutoff_ar: str                       # "بساعتين": shown under the title ("وتغيّر الميعاد قبلها بساعتين")


class ChangeReply(BaseModel):
    """Output: POST /me/viewings/{code}/cancel."""
    message_ar: str
    viewing: MyViewing


class MyViewings:
    def __init__(self, db: Database, clock: Clock, bookings: BookingService, cards: CardBuilder, desk: ViewingDesk,
                 mail: MailTransport, site_url: str, limits: FixedWindowLimiter) -> None:
        self._db = db
        self._clock = clock
        self._bookings = bookings
        self._cards = cards
        self._desk = desk
        self._mail = mail
        self._site_url = site_url
        self._limits = limits

    async def page(self, customer_id: uuid.UUID) -> MyViewingsOut:
        stmt = (select(Booking, Project).join(Lead, Booking.lead_id == Lead.id)
                .join(ViewingSlot, Booking.slot_id == ViewingSlot.id)
                .join(Project, ViewingSlot.project_id == Project.id)
                .where(Lead.customer_id == customer_id, Booking.status != BookingStatus.RESCHEDULED)
                .options(selectinload(Booking.slot), selectinload(Booking.unit))
                .order_by(ViewingSlot.starts_at))
        async with self._db.session() as s:
            rows = (await s.execute(stmt)).all()
        codes = list(dict.fromkeys(b.unit.code for b, _ in rows if b.unit is not None))
        cards = {c.code: c for c in await self._cards.build(codes)}
        now = self._clock.now_utc()
        upcoming: list[ViewingCard] = []
        past: list[ViewingCard] = []
        for booking, project in rows:
            coming = booking.status is BookingStatus.BOOKED and booking.slot.starts_at > now
            card = self._card(booking, project, cards, coming)
            (upcoming if coming else past).append(card)
        past.sort(key=lambda v: v.starts_at, reverse=True)
        return MyViewingsOut(upcoming=upcoming, past=past[:PAST_SHOWN],
                             cutoff_ar=hours_ar(self._bookings.rules.change_cutoff_hours))

    def _card(self, b: Booking, project: Project, cards: dict[str, UnitCard], coming: bool) -> ViewingCard:
        local = b.slot.starts_at.astimezone(self._clock.tz)
        can_change = coming and self._bookings.can_change(b.slot.starts_at)
        note = (CUTOFF_AR.format(hours=hours_ar(self._bookings.rules.change_cutoff_hours))
                if coming and not can_change else None)
        unit_code = b.unit.code if b.unit else ""
        passed = not coming and b.status is BookingStatus.BOOKED
        return ViewingCard(code=b.code, unit=cards.get(unit_code), unit_code=unit_code, starts_at=local,
                           when_ar=when_label(local), minutes=b.slot.duration_minutes, place_ar=place_of(project),
                           status=b.status, status_ar=PASSED_AR if passed else STATUS_AR.get(b.status, ""),
                           can_cancel=coming, can_change=can_change, change_note_ar=note)

    async def cancel(self, customer_id: uuid.UUID, code: str) -> ChangeReply:
        """NotFound for someone else's code; Conflict when it already started or passed."""
        await self._limits.hit(f"customer:{customer_id}", *BOOK_LIMIT)
        view = await self._bookings.cancel(customer_id, code, actor=ActorType.CUSTOMER)
        viewing = MyViewing.of(view, self._bookings.rules.slot_minutes)
        return ChangeReply(message_ar=f"تمام، لغينا معاينة {viewing.when_ar}.", viewing=viewing)

    async def reschedule(self, customer_id: uuid.UUID, code: str, starts_at: datetime,
                         idempotency_key: str) -> BookingReply:
        """The same answer as booking from the unit page: the new viewing, or why not and the nearest times."""
        await self._limits.hit(f"customer:{customer_id}", *BOOK_LIMIT)
        outcome = await self._bookings.reschedule(customer_id, code, starts_at,
                                                  idempotency_key=f"web:{customer_id}:{idempotency_key}",
                                                  actor=ActorType.CUSTOMER)
        reply = self._desk.reply(outcome)
        if reply.booked and reply.viewing is not None:
            reply.message_ar = f"تمام، ميعادك الجديد {reply.viewing.when_ar}."
        return reply

    async def when_of(self, customer_id: uuid.UUID, code: str) -> str | None:
        """The current time of one of the customer's viewings ("السبت ..."), for the "moved" email."""
        upcoming = await self._bookings.upcoming(customer_id)
        found = next((v for v in upcoming if v.code == code.strip().upper()), None)
        return when_label(found.starts_at) if found else None

    # ------------------------------------------------------------------------------------------------ emails
    async def send_cancelled(self, customer_id: uuid.UUID, viewing: MyViewing) -> None:
        await self._send(customer_id, viewing, "viewing_cancelled",
                         lambda f: viewing_cancelled_email(f, self._site_url))

    async def send_moved(self, customer_id: uuid.UUID, viewing: MyViewing, old_when_ar: str) -> None:
        await self._send(customer_id, viewing, "viewing_moved",
                         lambda f: viewing_moved_email(f, old_when_ar, self._site_url))

    async def _send(self, customer_id: uuid.UUID, viewing: MyViewing, purpose: str,
                    build: Callable[[BookingFacts], Email]) -> None:
        """Never raises: the change is already made; a failed email is logged, not shown as a failed change."""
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
            await self._mail.deliver(Contact(ContactKind.EMAIL, customer.email), build(facts), purpose)
        except Exception:
            log.exception("viewing_email_failed", booking=viewing.code, purpose=purpose)
