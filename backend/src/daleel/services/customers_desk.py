"""The team dashboard's "العملاء" (batch S3): every real customer, and one customer's whole story.

    the list       search (name, mobile number, email), views — الكل · عملائي (I own them) · مهتمين جدًا (an open
                   hot-lead request) · عندهم متابعة النهارده — and a stage filter; 25 a page, the latest activity first
    a customer     who they are and how to reach them, their stage and owner, what they want, the units they saved
                   or turned down, viewings, requests, their chats with Daleel, the team's notes, the open reminders
                   about them, and a timeline of everything that happened (Daleel, the customer, the team)
    the stage      the automatic moves stay (booked a viewing → حاجز معاينة); a rep can set any stage, and
                   اشترى / مش مهتم need a short reason (what lead scoring will learn from later)
    the owner      set when a rep first claims one of their requests; anyone on the team can change it
    booking        a rep books a viewing for them (a phone call): the same calendar and rules as the customer's own
                   page, and the customer gets the usual confirmation email

Everyone on the team sees every real customer (a colleague's customer may call while they're away). Guests,
synthetic and deleted customers never appear. Opening a customer is written to the audit log.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import Select, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from daleel.auth.sessions import Principal
from daleel.core.clock import Clock
from daleel.core.errors import NotFound, ValidationFailed
from daleel.db.models import (
    Activity,
    AuditLog,
    Booking,
    Conversation,
    Customer,
    Favorite,
    HandoffTicket,
    Lead,
    LeadScore,
    Message,
    Reminder,
    Staff,
    Unit,
    UnitType,
)
from daleel.db.session import Database
from daleel.domain.arabic_time import when_label
from daleel.domain.enums import (
    ActivityKind,
    ActorType,
    BookingStatus,
    HandoffReason,
    LeadBand,
    LeadStage,
    MessageRole,
    PreferenceField,
    ReminderStatus,
    TicketOutcome,
    TicketStatus,
)
from daleel.services import customer_facts as facts
from daleel.services.customer_facts import STAGE_AR, ChatLine, RejectedUnit, ViewingLine, preference_ar
from daleel.services.leads import ProjectDirectory, ensure_lead
from daleel.services.reminders import ReminderOut, Reminders
from daleel.services.request_desk import OUTCOME_AR, REASON_AR
from daleel.services.team import local_phone
from daleel.services.viewings import Availability, BookingReply, ViewingDesk

PAGE_SIZE = 25
TIMELINE_SHOWN = 60
View = Literal["all", "mine", "hot", "due_today"]
NEEDS_REASON = (LeadStage.WON, LeadStage.LOST)
OPEN = (TicketStatus.OPEN, TicketStatus.ASSIGNED)


# ------------------------------------------------------------------------------------------------ shapes
class CustomerRow(BaseModel):
    """Output: one row of the list."""
    id: uuid.UUID
    full_name: str
    phone: str | None
    stage: LeadStage | None
    stage_ar: str
    hot: bool
    hot_why: str | None = None            # why Daleel flagged them: "حدد الميزانية، سأل عن خطط السداد، …"
    owner: str | None
    last_ar: str                          # "النهارده 11:20" — their latest activity
    viewings: int
    attended: int
    no_show: int
    open_requests: int
    next_reminder_ar: str | None          # the earliest open reminder about them (anyone's)
    score: float | None = None            # the ML lead score's latest probability (batch L3), and its band
    band: LeadBand | None = None


class CustomersOut(BaseModel):
    rows: list[CustomerRow]
    total: int
    page: int
    pages: int


class RequestLine(BaseModel):
    code: str
    reason_ar: str
    status: TicketStatus
    outcome_ar: str | None
    created_ar: str


class ChatSummary(BaseModel):
    id: uuid.UUID
    started_ar: str
    last_ar: str
    messages: int
    preview: str                          # the customer's first message


class TimelineLine(BaseModel):
    at_ar: str
    text: str
    who: Literal["customer", "daleel", "team", "system"]


class CustomerNote(BaseModel):
    author: str
    body: str
    at_ar: str


class Owner(BaseModel):
    id: uuid.UUID
    full_name: str


class CustomerOut(BaseModel):
    """Output: GET /staff/customers/{id}."""
    id: uuid.UUID
    full_name: str
    phone: str | None
    email: str | None
    joined_ar: str
    marketing_ar: str
    stage: LeadStage
    stage_ar: str
    hot: bool
    hot_why: str | None = None
    owner: Owner | None
    wants: list[str]
    liked: list[str]
    rejected: list[RejectedUnit]
    viewings: list[ViewingLine]
    no_shows: int
    requests: list[RequestLine]
    chats: list[ChatSummary]
    notes: list[CustomerNote]
    reminders: list[ReminderOut]
    timeline: list[TimelineLine]


class ChatOut(BaseModel):
    id: uuid.UUID
    lines: list[ChatLine]


class StageIn(BaseModel):
    stage: LeadStage
    reason: str | None = Field(None, max_length=300)


class OwnerIn(BaseModel):
    staff_id: uuid.UUID | None


class NoteIn(BaseModel):
    body: str = Field(min_length=2, max_length=2000)


class BookIn(BaseModel):
    unit_code: str = Field(min_length=1, max_length=20)
    starts_at: datetime
    idempotency_key: str = Field(min_length=8, max_length=64)


class CustomersDesk:
    def __init__(self, db: Database, clock: Clock, projects: ProjectDirectory, reminders: Reminders,
                 viewings: ViewingDesk) -> None:
        self._db = db
        self._clock = clock
        self._projects = projects
        self._reminders = reminders
        self._viewings = viewings

    # -------------------------------------------------------------------------------------------- the list
    async def search(self, me: Principal, *, q: str = "", view: View = "all", stage: LeadStage | None = None,
                     page: int = 1) -> CustomersOut:
        now = self._clock.now_utc()
        last = func.coalesce(func.max(Activity.occurred_at), Lead.last_contact_at, Customer.created_at)
        stmt: Select[*tuple[Any, ...]] = (
            select(Customer, Lead, Staff.full_name, last.label("last"))
            .outerjoin(Lead, Lead.customer_id == Customer.id)
            .outerjoin(Staff, Lead.owner_id == Staff.id)
            .outerjoin(Activity, Activity.lead_id == Lead.id)
            .where(*_real()).group_by(Customer.id, Lead.id, Staff.full_name))
        stmt = self._filter(stmt, me, q, view, stage, now)
        async with self._db.session() as s:
            total = await s.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
            rows = (await s.execute(stmt.order_by(last.desc()).offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE))).all()
            lead_ids = [lead.id for _, lead, _, _ in rows if lead is not None]
            seen = await self._viewing_counts(s, lead_ids)
            open_requests = await self._open_requests(s, lead_ids)
            hot = await self._hot(s, lead_ids)
            next_due = await self._next_reminders(s, lead_ids)
            scores = await self._scores(s, lead_ids)
        tz = self._clock.tz
        out = []
        for c, lead, owner, at in rows:
            lid = lead.id if lead else None
            total_v, attended, no_show = seen.get(lid, (0, 0, 0))
            out.append(CustomerRow(
                id=c.id, full_name=c.full_name, phone=local_phone(c.phone_e164), stage=lead.stage if lead else None,
                stage_ar=STAGE_AR[lead.stage] if lead else "لسه مكلمش دليل", hot=lid in hot, hot_why=hot.get(lid),
                owner=owner,
                last_ar=when_label(at.astimezone(tz)), viewings=total_v, attended=attended, no_show=no_show,
                open_requests=open_requests.get(lid, 0),
                next_reminder_ar=when_label(next_due[lid].astimezone(tz)) if lid in next_due else None,
                score=scores[lid][0] if lid in scores else None, band=scores[lid][1] if lid in scores else None))
        return CustomersOut(rows=out, total=total, page=page, pages=max(1, -(-total // PAGE_SIZE)))

    def _filter(self, stmt: Select[*tuple[Any, ...]], me: Principal, q: str, view: View, stage: LeadStage | None,
                now: datetime) -> Select[*tuple[Any, ...]]:
        text = q.strip()
        if text:
            digits = re.sub(r"\D", "", text)
            like = f"%{text.lower()}%"
            match = [Customer.full_name.ilike(f"%{text}%"), Customer.email.ilike(like)]
            if len(digits) >= 4:                    # "0101 234" → the stored "+20101234..."
                match.append(Customer.phone_e164.like(f"%{digits.lstrip('0')}%"))
            stmt = stmt.where(or_(*match))
        if stage is not None:
            stmt = stmt.where(Lead.stage == stage)
        if view == "mine":
            stmt = stmt.where(Lead.owner_id == me.subject_id)
        elif view == "hot":
            stmt = stmt.where(exists().where(HandoffTicket.lead_id == Lead.id,
                                             HandoffTicket.reason == HandoffReason.HOT_LEAD,
                                             HandoffTicket.status.in_(OPEN)))
        elif view == "due_today":
            today = self._clock.today_local()
            end = self._reminders.day_start(today + timedelta(days=1))
            stmt = stmt.where(exists().where(Reminder.lead_id == Lead.id, Reminder.status == ReminderStatus.OPEN,
                                             Reminder.due_at < end))
        return stmt

    # -------------------------------------------------------------------------------------------- one customer
    async def detail(self, me: Principal, customer_id: uuid.UUID) -> CustomerOut:
        now = self._clock.now_utc()
        tz = self._clock.tz
        async with self._db.session() as s:
            c = await self._customer(s, customer_id)
            lead = await s.scalar(select(Lead).where(Lead.customer_id == c.id).order_by(Lead.created_at).limit(1))
            owner = await s.get(Staff, lead.owner_id) if lead and lead.owner_id else None
            if lead is not None:
                wants = await facts.wants(s, lead.id)
                liked, rejected = await facts.units(s, lead.id)
                viewings = await facts.viewings(s, lead.id, tz)
                requests = await self._requests(s, lead.id)
                chats = await self._chats(s, lead.id)
                notes = await self._notes(s, lead.id)
                timeline = await self._timeline(s, c.id, lead.id)
                hot_map = await self._hot(s, [lead.id])
                hot, hot_why = lead.id in hot_map, hot_map.get(lead.id)
                no_shows = (await self._viewing_counts(s, [lead.id])).get(lead.id, (0, 0, 0))[2]
            else:
                wants, liked, rejected, viewings, requests, chats, notes, timeline = [], [], [], [], [], [], [], []
                hot, hot_why, no_shows = False, None, 0
            s.add(AuditLog(occurred_at=now, actor_type=ActorType.STAFF, actor_id=str(me.subject_id),
                           action="customer.view", entity_type="customer", entity_id=str(c.id)))
            await s.commit()
        reminders = await self._reminders.for_lead(me, lead.id) if lead else []
        return CustomerOut(
            id=c.id, full_name=c.full_name, phone=local_phone(c.phone_e164), email=c.email,
            joined_ar=when_label(c.created_at.astimezone(tz)),
            marketing_ar="موافق على الإيميل" if c.marketing_email else "مش موافق على الرسايل التسويقية",
            stage=lead.stage if lead else LeadStage.NEW, stage_ar=STAGE_AR[lead.stage if lead else LeadStage.NEW],
            hot=hot, hot_why=hot_why,
            owner=Owner(id=owner.id, full_name=owner.full_name) if owner and owner.deleted_at is None else None,
            wants=wants, liked=liked, rejected=rejected, viewings=viewings, no_shows=no_shows, requests=requests,
            chats=chats, notes=notes, reminders=reminders, timeline=timeline)

    async def chat(self, me: Principal, customer_id: uuid.UUID, chat_id: uuid.UUID) -> ChatOut:
        roles: dict[MessageRole, Literal["customer", "assistant", "staff"]] = {
            MessageRole.CUSTOMER: "customer", MessageRole.ASSISTANT: "assistant", MessageRole.STAFF: "staff"}
        async with self._db.session() as s:
            c = await self._customer(s, customer_id)
            found = await s.scalar(select(Conversation.id).join(Lead, Conversation.lead_id == Lead.id)
                                   .where(Conversation.id == chat_id, Lead.customer_id == c.id))
            if found is None:
                raise NotFound("المحادثة دي مش موجودة.")
            rows = (await s.execute(select(Message.role, Message.content, Message.created_at, Message.display)
                                    .where(Message.conversation_id == chat_id, Message.role.in_(list(roles)))
                                    .order_by(Message.created_at, Message.id))).all()
        return ChatOut(id=chat_id, lines=[
            ChatLine(role=roles[r], text=t, at=at,
                     voice=r is MessageRole.CUSTOMER and isinstance(d, dict) and d.get("voice") is True)
            for r, t, at, d in rows])

    # -------------------------------------------------------------------------------------------- changes
    async def set_stage(self, me: Principal, customer_id: uuid.UUID, body: StageIn) -> CustomerOut:
        reason = (body.reason or "").strip()
        if body.stage in NEEDS_REASON and len(reason) < 3:
            raise ValidationFailed("اكتب السبب في كلمتين (مثلًا: اشترى B-203 كاش، أو اشترى من مشروع تاني).")
        lead_id = await self._lead(customer_id)
        now = self._clock.now_utc()
        async with self._db.session() as s:
            lead = await s.scalar(select(Lead).where(Lead.id == lead_id).with_for_update())
            assert lead is not None
            before = lead.stage
            if before is not body.stage:
                lead.stage = body.stage
                payload: dict[str, object] = {"from": before.value, "to": body.stage.value,
                                              "staff": str(me.subject_id)}
                if reason:
                    payload["reason"] = reason
                s.add(Activity(lead_id=lead_id, kind=ActivityKind.STAGE_CHANGE, actor_type=ActorType.STAFF,
                               payload=payload, occurred_at=now))
                await s.commit()
        return await self.detail(me, customer_id)

    async def set_owner(self, me: Principal, customer_id: uuid.UUID, staff_id: uuid.UUID | None) -> CustomerOut:
        lead_id = await self._lead(customer_id)
        now = self._clock.now_utc()
        async with self._db.session() as s:
            if staff_id is not None:
                rep = await s.get(Staff, staff_id)
                if rep is None or rep.deleted_at is not None or rep.disabled_at is not None:
                    raise ValidationFailed("الموظف ده مش متاح.")
            lead = await s.scalar(select(Lead).where(Lead.id == lead_id).with_for_update())
            assert lead is not None
            lead.owner_id = staff_id
            s.add(Activity(lead_id=lead_id, kind=ActivityKind.NOTE, actor_type=ActorType.STAFF, occurred_at=now,
                           payload={"event": "owner", "owner": str(staff_id) if staff_id else None,
                                    "staff": str(me.subject_id)}))
            await s.commit()
        return await self.detail(me, customer_id)

    async def add_note(self, me: Principal, customer_id: uuid.UUID, body: NoteIn) -> CustomerOut:
        lead_id = await self._lead(customer_id)
        async with self._db.session() as s:
            s.add(Activity(lead_id=lead_id, kind=ActivityKind.NOTE, actor_type=ActorType.STAFF,
                           occurred_at=self._clock.now_utc(),
                           payload={"event": "note", "body": body.body.strip(), "staff": str(me.subject_id)}))
            await s.commit()
        return await self.detail(me, customer_id)

    async def availability(self, me: Principal, customer_id: uuid.UUID, unit_code: str) -> Availability:
        async with self._db.session() as s:
            await self._customer(s, customer_id)
        return await self._viewings.availability(unit_code, customer_id)

    async def book(self, me: Principal, customer_id: uuid.UUID, body: BookIn) -> BookingReply:
        """Book for the customer (a phone call): the same rules as their own page; they get the usual email."""
        async with self._db.session() as s:
            await self._customer(s, customer_id)
        reply = await self._viewings.book_for(customer_id, body.unit_code, body.starts_at,
                                              f"staff:{me.subject_id}:{body.idempotency_key}", me.subject_id)
        if reply.booked and reply.viewing and not reply.replayed:
            await self._viewings.send_confirmation(customer_id, reply.viewing)
        return reply

    # -------------------------------------------------------------------------------------------- helpers
    @staticmethod
    async def _customer(s: AsyncSession, customer_id: uuid.UUID) -> Customer:
        c = await s.scalar(select(Customer).where(Customer.id == customer_id, *_real()))
        if c is None:
            raise NotFound("العميل ده مش موجود.")
        return c

    async def _lead(self, customer_id: uuid.UUID) -> uuid.UUID:
        async with self._db.session() as s:
            await self._customer(s, customer_id)
        return await ensure_lead(self._db, customer_id, await self._projects.project_id())

    @staticmethod
    async def _viewing_counts(s: AsyncSession,
                              lead_ids: list[uuid.UUID]) -> dict[uuid.UUID | None, tuple[int, int, int]]:
        if not lead_ids:
            return {}
        rows = (await s.execute(select(Booking.lead_id, Booking.status, func.count())
                                .where(Booking.lead_id.in_(lead_ids),
                                       Booking.status.in_([BookingStatus.BOOKED, BookingStatus.COMPLETED,
                                                           BookingStatus.NO_SHOW]))
                                .group_by(Booking.lead_id, Booking.status))).all()
        out: dict[uuid.UUID | None, tuple[int, int, int]] = {}
        for lead_id, status, n in rows:
            t, a, ns = out.get(lead_id, (0, 0, 0))
            out[lead_id] = (t + n, a + (n if status is BookingStatus.COMPLETED else 0),
                            ns + (n if status is BookingStatus.NO_SHOW else 0))
        return out

    @staticmethod
    async def _open_requests(s: AsyncSession, lead_ids: list[uuid.UUID]) -> dict[uuid.UUID | None, int]:
        if not lead_ids:
            return {}
        rows = (await s.execute(select(HandoffTicket.lead_id, func.count())
                                .where(HandoffTicket.lead_id.in_(lead_ids), HandoffTicket.status.in_(OPEN))
                                .group_by(HandoffTicket.lead_id))).all()
        return {lead_id: int(n) for lead_id, n in rows}

    @staticmethod
    async def _hot(s: AsyncSession, lead_ids: list[uuid.UUID]) -> dict[uuid.UUID | None, str]:
        """Leads with an open "مهتم جدًا" request → the signals behind it (the rule's summary, minus its prefix)."""
        if not lead_ids:
            return {}
        rows = await s.execute(select(HandoffTicket.lead_id, HandoffTicket.summary_ar)
                               .where(HandoffTicket.lead_id.in_(lead_ids),
                                      HandoffTicket.reason == HandoffReason.HOT_LEAD, HandoffTicket.status.in_(OPEN)))
        return {lead_id: summary.split(": ", 1)[-1] for lead_id, summary in rows.all()}

    @staticmethod
    async def _scores(s: AsyncSession, lead_ids: list[uuid.UUID]) -> dict[uuid.UUID | None, tuple[float, LeadBand]]:
        """Each lead's latest ML lead score (probability, band), if it has been scored."""
        if not lead_ids:
            return {}
        latest = (select(LeadScore.lead_id, func.max(LeadScore.scored_at).label("at"))
                  .where(LeadScore.lead_id.in_(lead_ids)).group_by(LeadScore.lead_id).subquery())
        rows = (await s.execute(select(LeadScore.lead_id, LeadScore.probability, LeadScore.band)
                                .join(latest, (latest.c.lead_id == LeadScore.lead_id)
                                      & (latest.c.at == LeadScore.scored_at)))).all()
        return {lead: (float(p), band) for lead, p, band in rows}

    @staticmethod
    async def _next_reminders(s: AsyncSession, lead_ids: list[uuid.UUID]) -> dict[uuid.UUID | None, datetime]:
        if not lead_ids:
            return {}
        rows = (await s.execute(select(Reminder.lead_id, func.min(Reminder.due_at))
                                .where(Reminder.lead_id.in_(lead_ids), Reminder.status == ReminderStatus.OPEN)
                                .group_by(Reminder.lead_id))).all()
        return {lead_id: due for lead_id, due in rows}  # noqa: C416 (rows are Row objects, not pairs for mypy)

    async def _requests(self, s: AsyncSession, lead_id: uuid.UUID) -> list[RequestLine]:
        rows = (await s.scalars(select(HandoffTicket).where(HandoffTicket.lead_id == lead_id)
                                .order_by(HandoffTicket.created_at.desc()).limit(20))).all()
        tz = self._clock.tz
        return [RequestLine(code=t.code, reason_ar=REASON_AR[t.reason], status=t.status,
                            outcome_ar=OUTCOME_AR[t.outcome] if t.outcome else
                            ("العميل لغاه" if t.status is TicketStatus.CANCELLED else None),
                            created_ar=when_label(t.created_at.astimezone(tz))) for t in rows]

    async def _chats(self, s: AsyncSession, lead_id: uuid.UUID) -> list[ChatSummary]:
        counts = (select(Message.conversation_id, func.count().label("n"), func.min(Message.created_at).label("first"),
                         func.max(Message.created_at).label("last"))
                  .where(Message.role.in_([MessageRole.CUSTOMER, MessageRole.ASSISTANT]))
                  .group_by(Message.conversation_id).subquery())
        rows = (await s.execute(select(Conversation.id, counts.c.n, counts.c.first, counts.c.last)
                                .join(counts, counts.c.conversation_id == Conversation.id)
                                .where(Conversation.lead_id == lead_id).order_by(counts.c.last.desc()))).all()
        out = []
        tz = self._clock.tz
        for cid, n, first, last in rows:
            preview = await s.scalar(select(Message.content).where(Message.conversation_id == cid,
                                                                   Message.role == MessageRole.CUSTOMER)
                                     .order_by(Message.created_at, Message.id).limit(1))
            out.append(ChatSummary(id=cid, started_ar=when_label(first.astimezone(tz)),
                                   last_ar=when_label(last.astimezone(tz)), messages=int(n),
                                   preview=(preview or "")[:120]))
        return out

    async def _notes(self, s: AsyncSession, lead_id: uuid.UUID) -> list[CustomerNote]:
        rows = (await s.scalars(select(Activity).where(Activity.lead_id == lead_id,
                                                       Activity.kind == ActivityKind.NOTE)
                                .order_by(Activity.occurred_at.desc()))).all()
        notes = [a for a in rows if a.payload.get("event") == "note"]
        names = await _names(s, [a.payload.get("staff") for a in notes])
        tz = self._clock.tz
        return [CustomerNote(author=names.get(a.payload.get("staff"), "موظف"), body=str(a.payload.get("body", "")),
                             at_ar=when_label(a.occurred_at.astimezone(tz))) for a in notes]

    async def _timeline(self, s: AsyncSession, customer_id: uuid.UUID, lead_id: uuid.UUID) -> list[TimelineLine]:
        """Everything that happened, newest first: the CRM's activity rows, and the customer's hearts."""
        acts = (await s.scalars(select(Activity).where(Activity.lead_id == lead_id)
                                .order_by(Activity.occurred_at.desc()).limit(TIMELINE_SHOWN))).all()
        hearts = (await s.execute(select(Unit.code, Favorite.created_at).join(Unit, Favorite.unit_id == Unit.id)
                                  .where(Favorite.customer_id == customer_id))).all()
        names = await _names(s, [a.payload.get("staff") for a in acts] + [a.payload.get("owner") for a in acts])
        types = {str(k): v for k, v in (await s.execute(select(UnitType.code, UnitType.name_ar))).all()}
        tz = self._clock.tz
        lines: list[tuple[datetime, TimelineLine]] = []
        for a in acts:
            said = _activity_ar(a, names, types)
            if said is not None:
                text, who = said
                lines.append((a.occurred_at, TimelineLine(at_ar=when_label(a.occurred_at.astimezone(tz)), text=text,
                                                          who=who)))
        for code, at in hearts:
            lines.append((at, TimelineLine(at_ar=when_label(at.astimezone(tz)), text=f"حفظ {code} في المفضلة",
                                           who="customer")))
        lines.sort(key=lambda x: x[0], reverse=True)
        return [line for _, line in lines[:TIMELINE_SHOWN]]


# ------------------------------------------------------------------------------------------------ the timeline
_BOOKING_AR = {
    "booked": "حجز معاينة {unit}",
    "rescheduled": "غيّر ميعاد معاينة {unit}",
    "cancelled": "لغى معاينة {unit}",
    "attended": "حضر معاينة {booking}",
    "no_show": "محضرش معاينة {booking}",
    "cancelled_by_team": "{staff} لغى معاينة {booking}",
}
_HANDOFF_AR = {
    "claimed": "{staff} استلم الطلب {ticket}",
    "released": "{staff} رجّع الطلب {ticket}",
    "assigned": "{staff} حوّل الطلب {ticket}",
    "resolved": "{staff} قفل الطلب {ticket}: {outcome}",
}


def _activity_ar(a: Activity, names: dict[object, str], types: dict[str, str]
                 ) -> tuple[str, Literal["customer", "daleel", "team", "system"]] | None:
    """One CRM activity row as a sentence the rep reads (None = not worth a line)."""
    p = a.payload
    staff = names.get(p.get("staff"), "حد من الفريق")
    team = a.actor_type is ActorType.STAFF
    if a.kind is ActivityKind.BOOKING:
        template = _BOOKING_AR.get(str(p.get("event")))
        if template is None:
            return None
        text = template.format(unit=p.get("unit_code", ""), booking=p.get("booking_code", ""), staff=staff)
        if p.get("event") in ("booked", "rescheduled", "cancelled"):
            by = {ActorType.AGENT: " عن طريق دليل", ActorType.STAFF: f" ({staff} حجزهاله)"}.get(a.actor_type, "")
            text += by if p.get("event") == "booked" else ""
            if p.get("late"):
                text += " قبلها بوقت قصير"
        return text, "team" if team else "customer"
    if a.kind is ActivityKind.HANDOFF:
        event = p.get("event") or p.get("action")
        ticket = p.get("ticket") or p.get("ticket_code") or ""
        if event == "cancelled":
            return f"لغى الطلب {ticket}", "customer"
        if event in _HANDOFF_AR:
            outcome = OUTCOME_AR[TicketOutcome(p["outcome"])] if p.get("outcome") in set(TicketOutcome) else ""
            return _HANDOFF_AR[str(event)].format(staff=staff, ticket=ticket, outcome=outcome).rstrip(": "), "team"
        reason = REASON_AR.get(HandoffReason(p["reason"])) if p.get("reason") in set(HandoffReason) else None
        return f"دليل حوّل للفريق: {reason or 'طلب'} ({ticket})", "daleel"
    if a.kind is ActivityKind.STAGE_CHANGE:
        to = STAGE_AR.get(LeadStage(p["to"])) if p.get("to") in set(LeadStage) else None
        if to is None:
            return None
        if team:
            reason = f" — {p['reason']}" if p.get("reason") else ""
            return f"{staff} غيّر المرحلة لـ {to}{reason}", "team"
        return f"المرحلة بقت {to}", "system"
    if a.kind is ActivityKind.PREFERENCE_CHANGE:
        if p.get("field") not in set(PreferenceField) or not p.get("value"):
            return None
        said = preference_ar(PreferenceField(p["field"]), str(p["value"]), types)
        return (f"قال لدليل: {said}", "customer") if said else None
    if a.kind is ActivityKind.MARKETING_CONSENT:
        return ("وافق على الرسايل التسويقية" if p.get("email") else "قفل الرسايل التسويقية"), "customer"
    if a.kind is ActivityKind.NOTE and p.get("event") == "unit":
        verb = "حجزله" if p.get("status") == "reserved" else "سجّل إنه اشترى"
        return f"{staff} {verb} {p.get('unit_code', '')}", "team"
    if a.kind is ActivityKind.NOTE and p.get("event") == "owner":
        owner = names.get(p.get("owner"))
        return (f"{staff} خلّى {owner} المسؤول" if owner else f"{staff} شال المسؤول"), "team"
    return None


async def _names(s: AsyncSession, ids: list[Any]) -> dict[object, str]:
    wanted = {uuid.UUID(str(i)) for i in ids if i}
    if not wanted:
        return {}
    rows = (await s.execute(select(Staff.id, Staff.full_name).where(Staff.id.in_(wanted)))).all()
    return {str(i): name for i, name in rows}


def _real() -> list[Any]:
    """Real customers only: no guests (one chat message), no simulator customers, no deleted accounts."""
    return [Customer.is_guest.is_(False), Customer.is_synthetic.is_(False), Customer.deleted_at.is_(None)]

