"""CrmService — what we know about the customer, handoffs and communication consent.

Used by the chat (crm MCP server) and later by the account page / dashboard (REST). Rules enforced here:
  * the agent only ever gets the first name + consent flags — never phone, email or full name,
  * what the customer SAID always beats what the agent INFERRED (a guess never overwrites a statement),
  * a lead's stage only moves forward,
  * chat can only turn marketing OFF; turning it ON happens on the account page (explicit consent),
  * every change is written to the lead's timeline (Activity).
"""
from __future__ import annotations

import uuid
from datetime import timedelta

from daleel.core.clock import Clock
from daleel.core.errors import NotFound
from daleel.db.models import Activity, HandoffTicket, Lead, LeadPreference, LeadUnit, Unit
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.crm import (
    ConsentView,
    CustomerProfile,
    HandoffOutcome,
    OptOutChannel,
    PreferenceUpdate,
    PreferenceView,
    SavePreferencesResult,
    TeamReply,
    TicketView,
    UnitFeedbackView,
)
from daleel.domain.enums import (
    ActivityKind,
    ActorType,
    Channel,
    FeedbackReason,
    FollowupStatus,
    HandoffReason,
    LeadStage,
    PreferenceField,
    PreferenceStatus,
    UnitFeedback,
)
from daleel.repositories.catalog import UnitRepository
from daleel.repositories.crm import CrmRepository
from daleel.services.hot_lead import HotLeadEvaluator
from daleel.services.leads import ProjectDirectory, ensure_lead
from daleel.services.tickets import TicketDesk

# what the agent must know before recommending (qualification completeness KPI)
REPLIES_DAYS = 30                                   # the team's replies the agent knows about ("طلباتي")
REQUIRED = (PreferenceField.BUDGET_TOTAL, PreferenceField.UNIT_TYPE, PreferenceField.READY_NOW)

_STAGE_ORDER = list(LeadStage)                      # enum order = funnel order
# how strongly we know something: a write only replaces an equal or weaker one
_STRENGTH = {
    PreferenceStatus.STATED: 3, PreferenceStatus.DONT_CARE: 3, PreferenceStatus.DECLINED: 3,
    PreferenceStatus.INFERRED: 2, PreferenceStatus.NEEDS_CHOICE: 1, PreferenceStatus.INFERRED_LOW_CONF: 1,
}


def _advance(lead: Lead, to: LeadStage) -> bool:
    """Move forward only (never out of won / lost). Returns True when the stage changed."""
    if lead.stage in (LeadStage.WON, LeadStage.LOST) or _STAGE_ORDER.index(to) <= _STAGE_ORDER.index(lead.stage):
        return False
    lead.stage = to
    return True


def _unit_view(unit: Unit, feedback: UnitFeedback, reason: FeedbackReason) -> UnitFeedbackView:
    """A unit the customer saw, with its project (loaded: building → phase → project)."""
    project = unit.building.phase.project
    return UnitFeedbackView(unit_code=unit.code, feedback=feedback, reason=reason, project_code=project.code,
                            project_name_ar=project.name_ar, market=project.market.value)


def _pref_view(p: LeadPreference) -> PreferenceView:
    return PreferenceView(field=p.field, status=p.status, value=p.value, value_text_ar=p.value_text_ar)


class CrmService:
    def __init__(self, db: Database, clock: Clock, projects: ProjectDirectory, desk: TicketDesk,
                 hot_leads: HotLeadEvaluator) -> None:
        self._db = db
        self._clock = clock
        self._projects = projects
        self._desk = desk
        self._hot = hot_leads

    @property
    def deletion_days(self) -> int:
        return self._desk.deletion_days

    async def _lead_id(self, customer_id: uuid.UUID) -> uuid.UUID:
        return await ensure_lead(self._db, customer_id, await self._projects.project_id())

    # ================================================================ read
    async def profile(self, customer_id: uuid.UUID) -> CustomerProfile:
        lead_id = await self._lead_id(customer_id)
        async with self._db.session() as s:
            repo = CrmRepository(s)
            customer = await repo.customer(customer_id)
            lead = await repo.lead(lead_id)
            prefs = await repo.preferences(lead_id)
            units = await repo.unit_feedback(lead_id)
            tickets = await repo.open_tickets(lead_id)
            answered = await repo.answered_tickets(lead_id, self._clock.now_utc() - timedelta(days=REPLIES_DAYS))
        return CustomerProfile(
            first_name=customer.first_name,
            marketing_whatsapp=customer.marketing_whatsapp, marketing_email=customer.marketing_email,
            stage=lead.stage,
            preferences=tuple(_pref_view(p) for p in prefs.values()),
            missing_required=self._missing(prefs),
            units=tuple(_unit_view(u.unit, u.feedback, u.reason) for u in units),
            open_tickets=tuple(self._desk.view(t) for t in tickets),
            team_replies=tuple(_reply(t, self._clock) for t in answered),
            is_guest=customer.is_guest,
        )

    # ================================================================ write
    async def save_preferences(self, customer_id: uuid.UUID, updates: list[PreferenceUpdate], *,
                               actor: ActorType, turn: int = 0) -> SavePreferencesResult:
        lead_id = await self._lead_id(customer_id)
        await self._check_projects(updates)
        now = self._clock.now_utc()
        saved: list[PreferenceView] = []
        ignored: list[PreferenceField] = []
        async with UnitOfWork(self._db) as uow:
            repo = CrmRepository(uow.session)
            lead = await repo.lock_lead(lead_id)
            prefs = await repo.preferences(lead_id)
            for upd in {u.field: u for u in updates}.values():          # last update per field wins
                current = prefs.get(upd.field.value)
                if current is not None and _STRENGTH[upd.status] < _STRENGTH[current.status]:
                    ignored.append(upd.field)                            # a guess never overwrites a statement
                    continue
                if current is None:
                    current = LeadPreference(lead_id=lead_id, field=upd.field)
                    uow.session.add(current)
                    prefs[upd.field.value] = current
                old = (current.status, current.value)
                current.status, current.value = upd.status, (str(upd.value) if upd.value is not None else None)
                current.value_text_ar, current.set_at_turn, current.updated_at = upd.value_text_ar, turn, now
                saved.append(_pref_view(current))
                if old != (current.status, current.value):
                    self._activity(uow, lead_id, ActivityKind.PREFERENCE_CHANGE, actor,
                                   {"field": upd.field.value, "status": upd.status.value, "value": current.value})
            lead.last_contact_at = now
            self._stage(uow, lead, LeadStage.CONTACTED, actor)
            missing = self._missing(prefs)
            if not missing:
                self._stage(uow, lead, LeadStage.QUALIFIED, actor)
            stage = lead.stage
            await uow.commit()
        hot = await self._hot.evaluate(lead_id)
        return SavePreferencesResult(saved=tuple(saved), ignored=tuple(ignored), stage=stage,
                                     missing_required=missing, hot_lead=hot)

    async def _check_projects(self, updates: list[PreferenceUpdate]) -> None:
        """A project preference must name a registered project — the model can't invent one."""
        wanted = {str(u.value) for u in updates if u.field is PreferenceField.PROJECT and u.value is not None}
        if not wanted:
            return
        async with self._db.session() as s:
            known = await CrmRepository(s).known_project_codes(wanted)
        unknown = sorted(wanted - known)
        if unknown:
            raise NotFound(f"مفيش مشروع بالكود {', '.join(unknown)}.", project_codes=unknown)

    async def record_unit_feedback(self, customer_id: uuid.UUID, unit_code: str, feedback: UnitFeedback,
                                   reason: FeedbackReason, *, actor: ActorType) -> UnitFeedbackView:
        lead_id = await self._lead_id(customer_id)
        now = self._clock.now_utc()
        async with self._db.session() as s:
            unit = await UnitRepository(s).get_by_code(unit_code)
        if unit is None:
            raise NotFound(f"مفيش وحدة بالكود {unit_code.strip().upper()} في المشروع.", unit_code=unit_code)
        async with UnitOfWork(self._db) as uow:
            repo = CrmRepository(uow.session)
            lead = await repo.lock_lead(lead_id)
            row = await repo.lead_unit(lead_id, unit.id)
            if row is None:
                row = LeadUnit(lead_id=lead_id, unit_id=unit.id, first_shown_at=now, updated_at=now)
                uow.session.add(row)
            # "shown" never downgrades an opinion the customer already gave
            if feedback is not UnitFeedback.SHOWN or row.feedback is None:
                row.feedback, row.reason = feedback, reason
            row.updated_at = now
            lead.last_contact_at = now
            self._stage(uow, lead, LeadStage.RECOMMENDED, actor)
            await uow.commit()
            return _unit_view(unit, row.feedback, row.reason)

    async def request_handoff(self, customer_id: uuid.UUID, reason: HandoffReason, summary_ar: str, *,
                              key: str, actor: ActorType) -> HandoffOutcome:
        lead_id = await self._lead_id(customer_id)
        async with UnitOfWork(self._db) as uow:
            lead = await CrmRepository(uow.session).lock_lead(lead_id)
            outcome = await self._desk.open(uow, lead, reason, summary_ar, key=key, actor=actor)
            await uow.commit()
        return outcome

    async def cancel_ticket(self, customer_id: uuid.UUID, ticket_code: str, *, actor: ActorType) -> TicketView:
        """The customer withdraws a request. Someone else's ticket looks exactly like a missing one."""
        code = ticket_code.strip().upper()
        async with UnitOfWork(self._db) as uow:
            repo = CrmRepository(uow.session)
            ticket = await repo.ticket_by_code(code)
            if ticket is None or ticket.lead_id not in await repo.lead_ids_of(customer_id):
                raise NotFound(f"مفيش طلب بالكود {code} في حسابك.", ticket_code=code)
            await repo.lock_lead(ticket.lead_id)
            locked = await repo.ticket_by_code(code, lock=True)     # the status as of the lock, not before it
            assert locked is not None
            view = self._desk.cancel(uow, locked, actor=actor)
            await uow.commit()
        return view

    async def opt_out(self, customer_id: uuid.UUID, channel: OptOutChannel, *, actor: ActorType) -> ConsentView:
        """Stop marketing on a channel (or all). Effective immediately: scheduled follow-ups are skipped."""
        whatsapp = False if channel in (OptOutChannel.WHATSAPP, OptOutChannel.ALL) else None
        email = False if channel in (OptOutChannel.EMAIL, OptOutChannel.ALL) else None
        return await self._set_consent(customer_id, whatsapp, email, actor)

    async def set_marketing_consent(self, customer_id: uuid.UUID, *, whatsapp: bool | None = None,
                                    email: bool | None = None) -> ConsentView:
        """Account settings page — the ONLY place consent can be turned on. None = leave that channel as it is."""
        return await self._set_consent(customer_id, whatsapp, email, ActorType.CUSTOMER)

    # ================================================================ helpers
    async def _set_consent(self, customer_id: uuid.UUID, whatsapp: bool | None, email: bool | None,
                           actor: ActorType) -> ConsentView:
        async with UnitOfWork(self._db) as uow:
            repo = CrmRepository(uow.session)
            lead_ids = await repo.lead_ids_of(customer_id)
            for lead_id in lead_ids:
                await repo.lock_lead(lead_id)
            customer = await repo.customer(customer_id)
            if whatsapp is not None:
                customer.marketing_whatsapp = whatsapp
            if email is not None:
                customer.marketing_email = email
            blocked = {c for c, on in ((Channel.WHATSAPP, customer.marketing_whatsapp),
                                       (Channel.EMAIL, customer.marketing_email)) if not on}
            cancelled = 0
            for job in await repo.scheduled_followups(lead_ids):
                if job.channel in blocked:
                    job.status, job.skip_reason = FollowupStatus.SKIPPED, "marketing_off"
                    cancelled += 1
            for lead_id in lead_ids:
                self._activity(uow, lead_id, ActivityKind.MARKETING_CONSENT, actor,
                               {"whatsapp": customer.marketing_whatsapp, "email": customer.marketing_email})
            view = ConsentView(marketing_whatsapp=customer.marketing_whatsapp,
                               marketing_email=customer.marketing_email, cancelled_followups=cancelled)
            await uow.commit()
        return view

    @staticmethod
    def _missing(prefs: dict[str, LeadPreference]) -> tuple[PreferenceField, ...]:
        settled = (PreferenceStatus.STATED, PreferenceStatus.INFERRED, PreferenceStatus.DONT_CARE,
                   PreferenceStatus.DECLINED)
        return tuple(f for f in REQUIRED if (p := prefs.get(f.value)) is None or p.status not in settled)

    def _stage(self, uow: UnitOfWork, lead: Lead, to: LeadStage, actor: ActorType) -> None:
        before = lead.stage
        if _advance(lead, to):
            self._activity(uow, lead.id, ActivityKind.STAGE_CHANGE, actor, {"from": before.value, "to": to.value})

    def _activity(self, uow: UnitOfWork, lead_id: uuid.UUID, kind: ActivityKind, actor: ActorType,
                  payload: dict[str, object]) -> None:
        uow.session.add(Activity(lead_id=lead_id, kind=kind, actor_type=actor, payload=payload,
                                 occurred_at=self._clock.now_utc()))


def _reply(t: HandoffTicket, clock: Clock) -> TeamReply:
    resolved = (t.resolved_at or clock.now_utc()).astimezone(clock.tz)
    return TeamReply(code=t.code, reason=t.reason, outcome=t.outcome.value if t.outcome else None,
                     resolved_at=resolved, reply_ar=t.reply_ar or "")
