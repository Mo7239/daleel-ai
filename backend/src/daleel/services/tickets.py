"""TicketDesk — opens and cancels handoff tickets (priority, SLA, timeline). Runs INSIDE the caller's transaction.

SLA hours are WORKING hours of the sales center (core/hours.py): the due time a customer is told is always a time
someone is actually there."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from daleel.core.clock import Clock
from daleel.core.config import CrmSettings
from daleel.core.errors import Conflict
from daleel.core.hours import SALES_CENTER, WorkingHours
from daleel.core.ids import public_code
from daleel.db.models import Activity, HandoffTicket, Lead
from daleel.db.uow import UnitOfWork
from daleel.domain.crm import HandoffOutcome, TicketView
from daleel.domain.enums import ActivityKind, ActorType, HandoffReason, Priority, TicketStatus
from daleel.repositories.crm import CrmRepository

_HIGH = frozenset({HandoffReason.HOT_LEAD, HandoffReason.COMPLAINT})
_REVIEW = frozenset({HandoffReason.LEGAL_QUESTION, HandoffReason.DATA_DELETION})


class TicketDesk:
    def __init__(self, clock: Clock, settings: CrmSettings, hours: WorkingHours = SALES_CENTER) -> None:
        self._clock = clock
        self._cfg = settings
        self._hours = hours

    @property
    def deletion_days(self) -> int:
        """Days the specialised department takes to delete a customer's data (the customer is told this)."""
        return self._cfg.data_deletion_days

    def due_at(self, sla: timedelta) -> datetime:
        """Now + the SLA in working hours (UTC, as stored)."""
        due = self._hours.add(self._clock.now_utc(), sla.total_seconds() / 3600, self._clock.tz)
        return due.astimezone(UTC)

    def policy(self, reason: HandoffReason) -> tuple[Priority, timedelta]:
        if reason in _HIGH:
            return Priority.HIGH, timedelta(hours=self._cfg.sla_high_hours)
        if reason in _REVIEW:
            return Priority.NORMAL, timedelta(hours=self._cfg.sla_review_hours)
        return Priority.NORMAL, timedelta(hours=self._cfg.sla_normal_hours)

    async def open(self, uow: UnitOfWork, lead: Lead, reason: HandoffReason, summary_ar: str, *, key: str,
                   actor: ActorType) -> HandoffOutcome:
        """Caller must hold the lead lock. One open ticket per (lead, reason): a repeat returns the existing one."""
        repo = CrmRepository(uow.session)
        existing = await repo.ticket_by_key(key) or await repo.open_ticket(lead.id, reason)
        if existing is not None:
            return HandoffOutcome(ticket=self.view(existing), already_open=True)
        priority, sla = self.policy(reason)
        code = public_code("T")
        while await repo.ticket_code_exists(code):
            code = public_code("T")
        now = self._clock.now_utc()
        ticket = HandoffTicket(code=code, lead_id=lead.id, reason=reason, priority=priority, status=TicketStatus.OPEN,
                               summary_ar=summary_ar, sla_due_at=self.due_at(sla), idempotency_key=key)
        uow.session.add(ticket)
        uow.session.add(Activity(lead_id=lead.id, kind=ActivityKind.HANDOFF, actor_type=actor, occurred_at=now,
                                 payload={"ticket_code": code, "reason": reason.value, "priority": priority.value}))
        return HandoffOutcome(ticket=self.view(ticket), already_open=False)

    def cancel(self, uow: UnitOfWork, ticket: HandoffTicket, *, actor: ActorType) -> TicketView:
        """Caller must hold the lead lock. Only a ticket no rep has picked up yet; cancelling twice is a no-op."""
        if ticket.status is TicketStatus.CANCELLED:
            return self.view(ticket)
        if ticket.status is TicketStatus.ASSIGNED:
            raise Conflict("موظف المبيعات استلم الطلب ده وبيشتغل عليه، فمينفعش يتلغي دلوقتي. "
                           "لو مبقتش محتاجه، قول للموظف لما يكلمك.", ticket_code=ticket.code)
        if ticket.status is TicketStatus.RESOLVED:
            raise Conflict("الطلب ده اتقفل خلاص.", ticket_code=ticket.code)
        now = self._clock.now_utc()
        ticket.status, ticket.resolved_at = TicketStatus.CANCELLED, now
        # free the retry key, so asking again for the same reason opens a NEW ticket instead of this cancelled one
        ticket.idempotency_key = f"{ticket.idempotency_key}:x:{ticket.code}"[-120:]
        uow.session.add(Activity(lead_id=ticket.lead_id, kind=ActivityKind.HANDOFF, actor_type=actor,
                                 occurred_at=now, payload={"ticket_code": ticket.code, "reason": ticket.reason.value,
                                                           "action": "cancelled"}))
        return self.view(ticket)

    def view(self, t: HandoffTicket) -> TicketView:
        return TicketView(code=t.code, reason=t.reason, priority=t.priority, status=t.status,
                          sla_due_at=t.sla_due_at.astimezone(self._clock.tz))
