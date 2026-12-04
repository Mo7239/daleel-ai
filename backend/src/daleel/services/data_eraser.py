"""The admin's "امسح بيانات العميل" (batch A2): a customer's personal data deleted for good, on their request.

    deleted      name, mobile, email, password; every chat with Daleel (MySQL, its memory in Redis, its voice
                 files); favorites, what the site recorded about their browsing, what Daleel learned (preferences,
                 units shown), the lead's timeline and scores, scheduled follow-ups, the team's notes on them and
                 on their requests, the open reminders about them; every signed-in device
    kept         the row itself, named "عميل محذوف" with no contact, so the team's numbers stay true: their requests
                 (outcome, times — the summary and the reply are wiped), their past viewings (attended / no-show),
                 offers sent; and the audit line saying who erased it and when (no personal data in it)
    before       upcoming viewings are cancelled; open requests are closed (the deletion request itself as done)
    after        one fixed email to their verified address ("اتمسحت بياناتك") — nothing typed by anyone in it
    who / how    admins only; they type the customer's mobile (or email, for an account without one) to confirm.
                 Guests and simulator customers aren't real people: never offered here
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from daleel.auth.contacts import Contact
from daleel.auth.email_templates import data_erased_email
from daleel.auth.senders import MailTransport
from daleel.auth.sessions import Principal, Sessions
from daleel.core.clock import Clock
from daleel.core.errors import NotFound, ValidationFailed
from daleel.core.logging import get_logger
from daleel.db.models import (
    Activity,
    AuditLog,
    Booking,
    Conversation,
    Customer,
    Favorite,
    FollowupJob,
    HandoffTicket,
    InteractionEvent,
    Lead,
    LeadPreference,
    LeadScore,
    LeadUnit,
    Reminder,
    TicketNote,
    ViewingSlot,
)
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.arabic_time import when_label
from daleel.domain.enums import (
    ActorType,
    BookingStatus,
    ContactKind,
    HandoffReason,
    ReminderStatus,
    RevokeReason,
    SessionSubject,
    StaffCancelReason,
    TicketOutcome,
    TicketStatus,
)
from daleel.services.support import erase_support
from daleel.services.team import local_phone

log = get_logger(__name__)

ERASED_NAME = "عميل محذوف"
ERASED_TICKET_SUMMARY = "اتمسحت تفاصيل الطلب بناءً على طلب العميل."
_LIVE_TICKET = (TicketStatus.OPEN, TicketStatus.ASSIGNED)


# ------------------------------------------------------------------------------------------------------- output
class EraseViewing(BaseModel):
    unit_code: str | None
    when_ar: str                                   # "الخميس 3 ديسمبر · 11 الصبح"


class ErasePreview(BaseModel):
    """Output of GET /staff/customers/{id}/erase: what the admin is about to delete, before typing to confirm."""
    full_name: str
    phone: str | None                              # "01012345678": what to type
    email: str | None
    confirm_with: str                              # "phone" | "email" — what the admin types
    request_code: str | None                       # their open "مسح البيانات" request, if any
    viewings: list[EraseViewing]                   # upcoming: will be cancelled
    open_requests: int                             # will be closed (the deletion request included)
    chats: int
    favorites: int
    email_goes: bool                               # a verified email → the fixed confirmation goes there


class EraseIn(BaseModel):
    """Input: the customer's mobile (or email) typed by the admin, exactly as shown."""
    confirm: str = Field(min_length=3, max_length=254)


@dataclass(frozen=True, slots=True)
class Erased:
    """What the route still has to do after the commit: forget the chats' memory, send the confirmation."""
    threads: tuple[str, ...]
    conversations: tuple[uuid.UUID, ...]          # their voice files ("اسمعه تاني") go too
    email: str | None


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


class DataEraser:
    def __init__(self, db: Database, clock: Clock, sessions: Sessions, mail: MailTransport, site_url: str) -> None:
        self._db, self._clock, self._sessions, self._mail, self._site_url = db, clock, sessions, mail, site_url

    async def preview(self, customer_id: uuid.UUID) -> ErasePreview:
        async with self._db.session() as s:
            c = await self._customer(s, customer_id)
            lead_ids = list(await s.scalars(select(Lead.id).where(Lead.customer_id == c.id)))
            bookings = await self._upcoming(s, lead_ids)
            tickets = list(await s.scalars(select(HandoffTicket).where(HandoffTicket.lead_id.in_(lead_ids),
                                                                       HandoffTicket.status.in_(_LIVE_TICKET))
                                           .order_by(HandoffTicket.created_at))) if lead_ids else []
            chats = await s.scalar(select(func.count()).select_from(Conversation)
                                   .where(Conversation.lead_id.in_(lead_ids))) if lead_ids else 0
            favorites = await s.scalar(select(func.count()).select_from(Favorite).where(Favorite.customer_id == c.id))
        request = next((t.code for t in tickets if t.reason is HandoffReason.DATA_DELETION), None)
        tz = self._clock.tz
        return ErasePreview(
            full_name=c.full_name, phone=local_phone(c.phone_e164), email=c.email,
            confirm_with="phone" if c.phone_e164 else "email", request_code=request,
            viewings=[EraseViewing(unit_code=b.unit.code if b.unit else None,
                                   when_ar=when_label(b.slot.starts_at.astimezone(tz))) for b in bookings],
            open_requests=len(tickets), chats=int(chats or 0), favorites=int(favorites or 0),
            email_goes=c.verified_email is not None)

    async def erase(self, me: Principal, customer_id: uuid.UUID, confirm: str) -> Erased:
        """Everything in ONE transaction; the sessions, the chats' memory and the email follow the commit."""
        now = self._clock.now_utc()
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            c = await self._customer(s, customer_id, lock=True)
            self._check(c, confirm)
            email_to = c.verified_email
            lead_ids = list(await s.scalars(select(Lead.id).where(Lead.customer_id == c.id)))
            chats = (await s.execute(select(Conversation.id, Conversation.thread_id)
                                     .where(Conversation.lead_id.in_(lead_ids)))).all()
            threads = tuple(t for _, t in chats)
            counts: dict[str, int] = {"chats": len(threads)}

            # the viewings ahead are cancelled (the past ones stay: attended / no-show are the team's numbers)
            upcoming = await self._upcoming(s, lead_ids)
            for b in upcoming:
                b.status, b.cancelled_at = BookingStatus.CANCELLED, now
                b.cancel_reason, b.cancelled_by_id = StaffCancelReason.CUSTOMER_ASKED, me.subject_id
            counts["viewings_cancelled"] = len(upcoming)

            # requests: kept for the numbers, emptied of anything personal; the open ones are closed
            tickets = list(await s.scalars(select(HandoffTicket).where(HandoffTicket.lead_id.in_(lead_ids))))
            for t in tickets:
                if t.status in _LIVE_TICKET:
                    if t.reason is HandoffReason.DATA_DELETION:
                        t.status, t.outcome = TicketStatus.RESOLVED, TicketOutcome.AGREED
                        t.resolved_by_id = me.subject_id
                        t.claimed_at = t.claimed_at or now
                        t.assigned_to_id = t.assigned_to_id or me.subject_id
                    else:
                        t.status = TicketStatus.CANCELLED
                    t.resolved_at = now
                t.summary_ar, t.reply_ar = ERASED_TICKET_SUMMARY, None
            if tickets:
                await s.execute(delete(TicketNote).where(TicketNote.ticket_id.in_([t.id for t in tickets])))
            counts["requests"] = len(tickets)

            if lead_ids:
                for model in (Conversation, Activity, LeadPreference, LeadUnit, LeadScore, FollowupJob):
                    await s.execute(delete(model).where(model.lead_id.in_(lead_ids)))
                await s.execute(delete(Reminder).where(Reminder.lead_id.in_(lead_ids),
                                                       Reminder.status == ReminderStatus.OPEN))
                await s.execute(update(Reminder).where(Reminder.lead_id.in_(lead_ids))
                                .values(note="عن عميل اتمسحت بياناته"))
            await s.execute(delete(Favorite).where(Favorite.customer_id == c.id))
            await s.execute(delete(InteractionEvent).where(InteractionEvent.customer_id == c.id))
            counts["support"] = await erase_support(s, c.id)          # the support chat (الدعم الفني)

            # the row stays (requests, viewings and offers point at it) with nothing that says who they were
            c.full_name, c.first_name = ERASED_NAME, "عميل"
            c.phone_e164, c.phone_verified_at = None, None
            c.email, c.email_verified_at = f"deleted-{c.id.hex}@deleted.invalid", None   # never sent to, never signs in
            c.password_hash = "!erased"                                                  # matches no password
            c.marketing_email = c.marketing_whatsapp = False
            c.failed_login_count, c.locked_until, c.last_login_at, c.guest_key_hash = 0, None, None, None
            c.deleted_at = now
            s.add(AuditLog(occurred_at=now, actor_type=ActorType.STAFF, actor_id=str(me.subject_id),
                           action="customer.erase", entity_type="customer", entity_id=str(c.id), before=None,
                           after=counts))
            await uow.commit()
        # every device signed out (DISABLED: an admin ended the account — the closest reason on the devices page)
        await self._sessions.revoke_all(SessionSubject.CUSTOMER, customer_id, RevokeReason.DISABLED)
        log.info("customer_erased", customer_id=str(customer_id), **counts)
        return Erased(threads=threads, conversations=tuple(cid for cid, _ in chats), email=email_to)

    async def confirm_by_email(self, to: str | None) -> None:
        """The fixed "اتمسحت بياناتك" email (a background task; a failure is logged, never retried with stored data)."""
        if not to:
            return
        try:
            await self._mail.deliver(Contact(ContactKind.EMAIL, to), data_erased_email(self._site_url), "data_erased")
        except Exception as exc:
            log.warning("erase_email_failed", error=type(exc).__name__)

    # ---------------------------------------------------------------- internals
    @staticmethod
    async def _customer(s: AsyncSession, customer_id: uuid.UUID, *, lock: bool = False) -> Customer:
        stmt = select(Customer).where(Customer.id == customer_id, Customer.is_guest.is_(False),
                                      Customer.is_synthetic.is_(False), Customer.deleted_at.is_(None))
        c = await s.scalar(stmt.with_for_update() if lock else stmt)
        if c is None:
            raise NotFound("العميل ده مش موجود أو بياناته اتمسحت قبل كده.")
        return c

    @staticmethod
    def _check(c: Customer, confirm: str) -> None:
        if c.phone_e164:
            if _digits(confirm) != _digits(local_phone(c.phone_e164) or ""):
                raise ValidationFailed("رقم الموبايل اللي كتبته مش هو رقم العميل.")
        elif (c.email or "").lower() != confirm.strip().lower():
            raise ValidationFailed("الإيميل اللي كتبته مش هو إيميل العميل.")

    async def _upcoming(self, s: AsyncSession, lead_ids: list[uuid.UUID]) -> list[Booking]:
        if not lead_ids:
            return []
        rows = await s.scalars(select(Booking).join(ViewingSlot).where(
            Booking.lead_id.in_(lead_ids), Booking.status == BookingStatus.BOOKED,
            ViewingSlot.starts_at > self._clock.now_utc())
            .options(selectinload(Booking.slot), selectinload(Booking.unit)).order_by(ViewingSlot.starts_at))
        return list(rows)
