"""The team dashboard's "الطلبات" (batch S1): what Daleel handed over to the team, and working it.

    the queue      four tabs — مستنية حد (nobody took it), معايا (mine), مع الفريق (a colleague's), اتقفلت —
                   urgent first, then oldest. A request open for 2 hours with nobody on it is "stale" (a warning bar).
    a request      the customer (name, number, email: to call them), what they want, the units they saved or turned
                   down, their viewings, Daleel's summary, the whole conversation, and the team's notes.
                   Opening one is written to the audit log (who looked at whose data, when).
    claiming       the first rep wins, decided by the database (an UPDATE ... WHERE status = 'open'); the others see
                   who has it. The rep can hand it back; an admin can give it to anyone.
    closing        an outcome and a reply the customer reads in "طلباتي"; they get an email that there IS a reply
                   (never its text: it was typed by a person).

Data-deletion requests are for admins only: a sales rep never sees them (they end in erasing an account).
Claiming a request of a customer nobody owns makes the rep their owner ("المسؤول" on the customer's page).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import Select, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from daleel.auth.contacts import Contact
from daleel.auth.email_templates import request_answered_email
from daleel.auth.senders import MailTransport
from daleel.auth.sessions import Principal
from daleel.core.clock import Clock
from daleel.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from daleel.core.logging import get_logger
from daleel.db.models import (
    Activity,
    AuditLog,
    Customer,
    HandoffTicket,
    Lead,
    Staff,
    TicketNote,
)
from daleel.db.session import Database
from daleel.domain.arabic_time import when_label
from daleel.domain.enums import (
    ActivityKind,
    ActorType,
    ContactKind,
    HandoffReason,
    LeadStage,
    Priority,
    StaffRole,
    TicketOutcome,
    TicketStatus,
)
from daleel.services import customer_facts as facts
from daleel.services.customer_facts import STAGE_AR, ChatLine, RejectedUnit, ViewingLine
from daleel.services.my_requests import REASON_AR as CUSTOMER_REASON_AR
from daleel.services.team import local_phone

log = get_logger(__name__)

Tab = Literal["waiting", "mine", "team", "closed"]

STALE_AFTER = timedelta(hours=2)          # nobody took it for this long: the warning bar
CLOSED_SHOWN = 50

REASON_AR = {                             # how the team reads the reason (the customer's wording is in my_requests)
    HandoffReason.HOT_LEAD: "عميل مهتم جدًا",
    HandoffReason.HUMAN_REQUESTED: "عاوز يكلم حد من المبيعات",
    HandoffReason.COMPLAINT: "شكوى",
    HandoffReason.DISCOUNT_REQUEST: "طلب خصم",
    HandoffReason.LEGAL_QUESTION: "سؤال قانوني",
    HandoffReason.PRICE_CONFLICT: "اختلاف في السعر",
    HandoffReason.NO_SOURCE: "سؤال دليل ملقاش إجابته",
    HandoffReason.DATA_DELETION: "طلب مسح البيانات",
}
OUTCOME_AR = {
    TicketOutcome.AGREED: "اتفقنا / اتحل",
    TicketOutcome.FOLLOW_UP: "محتاج متابعة",
    TicketOutcome.NOT_INTERESTED: "العميل مش مهتم",
    TicketOutcome.UNREACHABLE: "مقدرناش نوصله",
}


# ------------------------------------------------------------------------------------------------ shapes
class Counts(BaseModel):
    """Output: the numbers on the tabs and the menu badge."""
    waiting: int
    mine: int
    team: int
    stale: int                            # waiting longer than 2 hours


class QueueItem(BaseModel):
    """Output: one row of a tab."""
    code: str
    reason: HandoffReason
    reason_ar: str
    priority: Priority
    status: TicketStatus
    customer_name: str
    created_at: datetime                  # UTC
    created_ar: str                       # "النهارده 9:12 الصبح"
    overdue: bool                         # past the time the customer was promised (still open)
    stale: bool                           # nobody took it for 2 hours
    assigned_to: str | None               # the rep's name
    is_mine: bool
    outcome_ar: str | None                # closed ones


class QueueOut(BaseModel):
    tab: Tab
    items: list[QueueItem]
    counts: Counts


class CustomerCard(BaseModel):
    id: uuid.UUID
    full_name: str
    phone: str | None                     # "01012345678" — to call them
    email: str | None
    stage: LeadStage
    stage_ar: str
    marketing_ar: str                     # "موافق على الإيميل" / "مش موافق"
    joined_ar: str


class NoteOut(BaseModel):
    id: int
    author: str
    body: str
    at_ar: str
    is_mine: bool


class Assignee(BaseModel):
    id: uuid.UUID
    full_name: str
    role: StaffRole


class RequestDetail(BaseModel):
    """Output: GET /staff/requests/{code} — everything a rep needs before calling the customer."""
    code: str
    reason: HandoffReason
    reason_ar: str
    customer_reason_ar: str               # what the customer sees in "طلباتي"
    priority: Priority
    status: TicketStatus
    summary_ar: str                       # Daleel's summary for the rep
    created_ar: str
    due_ar: str                           # "المفروض حد يكلمه قبل ..."
    overdue: bool
    assigned_to: str | None
    is_mine: bool
    outcome: TicketOutcome | None
    outcome_ar: str | None
    reply_ar: str | None
    resolved_ar: str | None
    resolved_by: str | None
    can_claim: bool
    can_release: bool
    can_resolve: bool
    can_assign: bool                      # admins
    customer: CustomerCard
    wants: list[str]                      # "الميزانية: 5.5 مليون", "النوع: شقة غرفتين"
    liked: list[str]                      # unit codes
    rejected: list[RejectedUnit]
    viewings: list[ViewingLine]
    conversation: list[ChatLine]
    notes: list[NoteOut]


class NoteIn(BaseModel):
    """Input: a team note."""
    body: str = Field(min_length=2, max_length=2000)


class ResolveIn(BaseModel):
    """Input: "اقفل الطلب" — the outcome, and the reply the customer reads."""
    outcome: TicketOutcome
    reply_ar: str = Field(min_length=10, max_length=1500)


class AssignIn(BaseModel):
    staff_id: uuid.UUID


class AssigneesOut(BaseModel):
    staff: list[Assignee]


class AlreadyTaken(Conflict):
    code = "already_claimed"
    default_message_ar = "الطلب ده حد تاني استلمه."


class NotYours(Forbidden):
    code = "not_yours"
    default_message_ar = "الطلب ده مش معاك."


# ------------------------------------------------------------------------------------------------ the desk
class RequestDesk:
    def __init__(self, db: Database, clock: Clock, mail: MailTransport, site_url: str) -> None:
        self._db = db
        self._clock = clock
        self._mail = mail
        self._site_url = site_url

    # -------------------------------------------------------------------------------------------- reading
    async def queue(self, me: Principal, tab: Tab) -> QueueOut:
        now = self._clock.now_utc()
        stmt = self._visible(me, select(HandoffTicket, Customer.full_name, Staff.full_name)
                             .join(Lead, HandoffTicket.lead_id == Lead.id)
                             .join(Customer, Lead.customer_id == Customer.id)
                             .outerjoin(Staff, HandoffTicket.assigned_to_id == Staff.id))
        if tab == "waiting":
            stmt = stmt.where(HandoffTicket.status == TicketStatus.OPEN)
        elif tab == "mine":
            stmt = stmt.where(HandoffTicket.status == TicketStatus.ASSIGNED,
                              HandoffTicket.assigned_to_id == me.subject_id)
        elif tab == "team":
            stmt = stmt.where(HandoffTicket.status == TicketStatus.ASSIGNED,
                              HandoffTicket.assigned_to_id != me.subject_id)
        else:
            stmt = stmt.where(HandoffTicket.status.in_([TicketStatus.RESOLVED, TicketStatus.CANCELLED]))
        if tab == "closed":
            stmt = stmt.order_by(func.coalesce(HandoffTicket.resolved_at, HandoffTicket.updated_at).desc())
            stmt = stmt.limit(CLOSED_SHOWN)
        else:                                       # urgent first, then the oldest
            urgent = (HandoffTicket.priority == Priority.HIGH).desc()
            stmt = stmt.order_by(urgent, HandoffTicket.created_at)
        async with self._db.session() as s:
            rows = (await s.execute(stmt)).all()
        items = [self._item(t, name, rep, me, now) for t, name, rep in rows]
        return QueueOut(tab=tab, items=items, counts=await self.counts(me))

    async def counts(self, me: Principal) -> Counts:
        now = self._clock.now_utc()
        base = self._visible(me, select(func.count()).select_from(HandoffTicket)
                             .join(Lead, HandoffTicket.lead_id == Lead.id)
                             .join(Customer, Lead.customer_id == Customer.id))
        open_ = HandoffTicket.status == TicketStatus.OPEN
        assigned = HandoffTicket.status == TicketStatus.ASSIGNED
        async with self._db.session() as s:
            waiting = await s.scalar(base.where(open_))
            mine = await s.scalar(base.where(assigned, HandoffTicket.assigned_to_id == me.subject_id))
            team = await s.scalar(base.where(assigned, HandoffTicket.assigned_to_id != me.subject_id))
            stale = await s.scalar(base.where(open_, HandoffTicket.created_at <= now - STALE_AFTER))
        return Counts(waiting=waiting or 0, mine=mine or 0, team=team or 0, stale=stale or 0)

    async def detail(self, me: Principal, code: str) -> RequestDetail:
        now = self._clock.now_utc()
        async with self._db.session() as s:
            t = await self._ticket(s, me, code)
            lead = await s.get(Lead, t.lead_id)
            assert lead is not None
            customer = await s.get(Customer, lead.customer_id)
            assert customer is not None
            names = await self._names(s, [t.assigned_to_id, t.resolved_by_id])
            wants = await facts.wants(s, lead.id)
            liked, rejected = await facts.units(s, lead.id)
            viewings = await facts.viewings(s, lead.id, self._clock.tz)
            conversation = await facts.conversation(s, lead.id)
            notes = await self._notes(s, me, t.id)
            s.add(AuditLog(occurred_at=now, actor_type=ActorType.STAFF, actor_id=str(me.subject_id),
                           action="ticket.view", entity_type="handoff_ticket", entity_id=str(t.id),
                           after={"customer": str(customer.id)}))
            await s.commit()
        tz = self._clock.tz
        live = t.status in (TicketStatus.OPEN, TicketStatus.ASSIGNED)
        mine = t.assigned_to_id == me.subject_id
        admin = me.role is StaffRole.ADMIN
        return RequestDetail(
            code=t.code, reason=t.reason, reason_ar=REASON_AR[t.reason],
            customer_reason_ar=CUSTOMER_REASON_AR[t.reason],
            priority=t.priority, status=t.status, summary_ar=t.summary_ar,
            created_ar=when_label(t.created_at.astimezone(tz)),
            due_ar=f"المفروض حد يكلمه قبل {when_label(t.sla_due_at.astimezone(tz))}",
            overdue=live and t.sla_due_at < now, assigned_to=names.get(t.assigned_to_id), is_mine=mine,
            outcome=t.outcome, outcome_ar=OUTCOME_AR[t.outcome] if t.outcome else None, reply_ar=t.reply_ar,
            resolved_ar=when_label(t.resolved_at.astimezone(tz)) if t.resolved_at else None,
            resolved_by=names.get(t.resolved_by_id),
            can_claim=t.status is TicketStatus.OPEN,
            can_release=t.status is TicketStatus.ASSIGNED and (mine or admin),
            can_resolve=t.status is TicketStatus.ASSIGNED and mine,
            can_assign=admin and live,
            customer=CustomerCard(
                id=customer.id, full_name=customer.full_name, phone=local_phone(customer.phone_e164),
                email=None if customer.deleted_at else customer.email,      # erased: never the placeholder
                stage=lead.stage, stage_ar=STAGE_AR[lead.stage],
                marketing_ar="موافق على الإيميل" if customer.marketing_email else "مش موافق",
                joined_ar=when_label(customer.created_at.astimezone(tz))),
            wants=wants, liked=liked, rejected=rejected, viewings=viewings, conversation=conversation, notes=notes)

    async def assignees(self, me: Principal) -> AssigneesOut:
        """Who an admin can give a request to: everyone active (their temporary password already changed)."""
        self._admin(me)
        return await self.team_members()

    async def team_members(self) -> AssigneesOut:
        """Everyone active on the team (also who can own a customer)."""
        async with self._db.session() as s:
            rows = (await s.scalars(select(Staff).where(Staff.deleted_at.is_(None), Staff.disabled_at.is_(None),
                                                        Staff.must_change_password.is_(False))
                                    .order_by(Staff.full_name))).all()
        return AssigneesOut(staff=[Assignee(id=r.id, full_name=r.full_name, role=r.role) for r in rows])

    # -------------------------------------------------------------------------------------------- working
    async def claim(self, me: Principal, code: str) -> RequestDetail:
        """The first rep wins: the database decides (status must still be open)."""
        now = self._clock.now_utc()
        async with self._db.session() as s:
            t = await self._ticket(s, me, code)
            done = await s.execute(update(HandoffTicket)
                                   .where(HandoffTicket.id == t.id, HandoffTicket.status == TicketStatus.OPEN)
                                   .values(status=TicketStatus.ASSIGNED, assigned_to_id=me.subject_id, claimed_at=now,
                                           updated_at=now))
            if getattr(done, "rowcount", 0) != 1:
                await s.rollback()
                raise await self._taken(code)
            self._activity(s, t.lead_id, me, "claimed", t.code, now)
            await s.execute(update(Lead).where(Lead.id == t.lead_id, Lead.owner_id.is_(None))   # nobody owns them yet
                            .values(owner_id=me.subject_id))
            await s.commit()
        return await self.detail(me, code)

    async def release(self, me: Principal, code: str) -> RequestDetail:
        """Back to "مستنية حد" (the rep who has it, or an admin)."""
        now = self._clock.now_utc()
        async with self._db.session() as s:
            t = await self._ticket(s, me, code, lock=True)
            if t.status is not TicketStatus.ASSIGNED:
                raise Conflict("الطلب ده مش مع حد.")
            if t.assigned_to_id != me.subject_id and me.role is not StaffRole.ADMIN:
                raise NotYours()
            t.status, t.assigned_to_id, t.claimed_at = TicketStatus.OPEN, None, None
            self._activity(s, t.lead_id, me, "released", t.code, now)
            await s.commit()
        return await self.detail(me, code)

    async def assign(self, me: Principal, code: str, staff_id: uuid.UUID) -> RequestDetail:
        """An admin gives an open (or taken) request to someone."""
        self._admin(me)
        now = self._clock.now_utc()
        async with self._db.session() as s:
            t = await self._ticket(s, me, code, lock=True)
            if t.status not in (TicketStatus.OPEN, TicketStatus.ASSIGNED):
                raise Conflict("الطلب ده اتقفل.")
            rep = await s.get(Staff, staff_id)
            if rep is None or rep.deleted_at is not None or rep.disabled_at is not None or rep.must_change_password:
                raise ValidationFailed("الموظف ده مش متاح.")
            if t.reason is HandoffReason.DATA_DELETION and rep.role is not StaffRole.ADMIN:
                raise ValidationFailed("طلبات مسح البيانات للأدمن بس.")
            t.status, t.assigned_to_id, t.claimed_at = TicketStatus.ASSIGNED, rep.id, now
            self._activity(s, t.lead_id, me, "assigned", t.code, now, to=str(rep.id))
            await s.commit()
        return await self.detail(me, code)

    async def note(self, me: Principal, code: str, body: NoteIn) -> RequestDetail:
        now = self._clock.now_utc()
        async with self._db.session() as s:
            t = await self._ticket(s, me, code)
            erased = await s.scalar(select(Customer.deleted_at).join(Lead, Lead.customer_id == Customer.id)
                                    .where(Lead.id == t.lead_id))
            if erased is not None:
                raise Conflict("بيانات العميل ده اتمسحت، فمفيش ملاحظات جديدة عليه.")
            s.add(TicketNote(ticket_id=t.id, staff_id=me.subject_id, body=body.body.strip(), created_at=now))
            await s.commit()
        return await self.detail(me, code)

    async def resolve(self, me: Principal, code: str, body: ResolveIn) -> RequestDetail:
        """Close it: the outcome, and the reply the customer reads. Only the rep who has it."""
        now = self._clock.now_utc()
        async with self._db.session() as s:
            t = await self._ticket(s, me, code, lock=True)
            if t.status is not TicketStatus.ASSIGNED:
                raise Conflict("استلم الطلب الأول." if t.status is TicketStatus.OPEN else "الطلب ده اتقفل.")
            if t.assigned_to_id != me.subject_id:
                raise NotYours()
            t.status, t.outcome, t.reply_ar = TicketStatus.RESOLVED, body.outcome, body.reply_ar.strip()
            t.resolved_at, t.resolved_by_id = now, me.subject_id
            self._activity(s, t.lead_id, me, "resolved", t.code, now, outcome=body.outcome.value)
            lead = await s.get(Lead, t.lead_id)
            customer = await s.get(Customer, lead.customer_id) if lead else None
            to = customer.verified_email if customer and customer.deleted_at is None else None
            reason_ar = CUSTOMER_REASON_AR[t.reason]
            await s.commit()
        if to:
            try:
                await self._mail.deliver(Contact(ContactKind.EMAIL, to),
                                         request_answered_email(code, reason_ar, self._site_url), "request_answered")
            except Exception:                       # closed already: a failed email is logged, never undone
                log.exception("request_email_failed", ticket=code)
        return await self.detail(me, code)

    # -------------------------------------------------------------------------------------------- helpers
    @staticmethod
    def _visible[S: Select[*tuple[Any, ...]]](me: Principal, stmt: S) -> S:
        """Real customers only; data-deletion requests for admins only."""
        stmt = stmt.where(Customer.is_synthetic.is_(False))
        if me.role is not StaffRole.ADMIN:
            stmt = stmt.where(HandoffTicket.reason != HandoffReason.DATA_DELETION)
        return stmt

    async def _ticket(self, s: AsyncSession, me: Principal, code: str, *, lock: bool = False) -> HandoffTicket:
        stmt = self._visible(me, select(HandoffTicket).join(Lead, HandoffTicket.lead_id == Lead.id)
                             .join(Customer, Lead.customer_id == Customer.id)
                             .where(HandoffTicket.code == code.strip().upper()))
        if lock:
            stmt = stmt.with_for_update(of=HandoffTicket)
        t: HandoffTicket | None = await s.scalar(stmt)
        if t is None:
            raise NotFound("الطلب ده مش موجود.")
        return t

    async def _taken(self, code: str) -> Conflict:
        async with self._db.session() as s:
            who = await s.scalar(select(Staff.full_name).join(HandoffTicket, HandoffTicket.assigned_to_id == Staff.id)
                                 .where(HandoffTicket.code == code.strip().upper()))
        return AlreadyTaken(f"الطلب ده استلمه {who} قبلك." if who else "الطلب ده مبقاش مستني حد.")

    @staticmethod
    def _admin(me: Principal) -> None:
        if me.role is not StaffRole.ADMIN:
            raise Forbidden("ده للأدمن بس.")

    @staticmethod
    def _activity(s: AsyncSession, lead_id: uuid.UUID, me: Principal, event: str, code: str, now: datetime,
                  **extra: str) -> None:
        s.add(Activity(lead_id=lead_id, kind=ActivityKind.HANDOFF, actor_type=ActorType.STAFF, occurred_at=now,
                       payload={"event": event, "ticket": code, "staff": str(me.subject_id), **extra}))

    def _item(self, t: HandoffTicket, name: str, rep: str | None, me: Principal, now: datetime) -> QueueItem:
        live = t.status in (TicketStatus.OPEN, TicketStatus.ASSIGNED)
        return QueueItem(code=t.code, reason=t.reason, reason_ar=REASON_AR[t.reason], priority=t.priority,
                         status=t.status, customer_name=name, created_at=t.created_at,
                         created_ar=when_label(t.created_at.astimezone(self._clock.tz)),
                         overdue=live and t.sla_due_at < now,
                         stale=t.status is TicketStatus.OPEN and t.created_at <= now - STALE_AFTER,
                         assigned_to=rep, is_mine=t.assigned_to_id == me.subject_id,
                         outcome_ar=OUTCOME_AR[t.outcome] if t.outcome else
                         ("العميل لغاه" if t.status is TicketStatus.CANCELLED else None))

    @staticmethod
    async def _names(s: AsyncSession, ids: list[uuid.UUID | None]) -> dict[uuid.UUID | None, str]:
        wanted = [i for i in ids if i is not None]
        if not wanted:
            return {}
        rows = (await s.execute(select(Staff.id, Staff.full_name).where(Staff.id.in_(wanted)))).all()
        return dict(rows)

    async def _notes(self, s: AsyncSession, me: Principal, ticket_id: uuid.UUID) -> list[NoteOut]:
        rows = (await s.execute(select(TicketNote, Staff.full_name).outerjoin(Staff, TicketNote.staff_id == Staff.id)
                                .where(TicketNote.ticket_id == ticket_id).order_by(TicketNote.id))).all()
        tz = self._clock.tz
        return [NoteOut(id=n.id, author=name or "موظف محذوف", body=n.body,
                        at_ar=when_label(n.created_at.astimezone(tz)), is_mine=n.staff_id == me.subject_id)
                for n, name in rows]
