"""HotLeadEvaluator — applies the company's hot-lead rule (master_facts HL-2026-07) to one lead.

A deterministic RULE, not a model: it is the company's commitment ("3+ signals → a rep within 2 hours"), and every
signal is explainable to the sales rep. The ML lead score (later) ranks leads; it does not replace this rule.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import select

from daleel.core.clock import Clock
from daleel.core.config import CrmSettings
from daleel.db.models import Customer, LeadPreference
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.crm import HotLeadAssessment
from daleel.domain.enums import ActorType, HandoffReason, PreferenceField, PreferenceStatus
from daleel.repositories.crm import CrmRepository
from daleel.services.tickets import TicketDesk

PAYMENT_TOOLS = ("get_payment_plans",)
_KNOWN = (PreferenceStatus.STATED, PreferenceStatus.INFERRED)

SIGNAL_LABELS_AR = {
    "budget_stated": "حدد الميزانية أو المقدم",
    "viewing_booked": "حاجز معاينة",
    "asked_payment_plans": "سأل عن خطط السداد",
    "buying_soon": "ناوي يشتري قريب",
    "recently_active": "اتكلم معانا مؤخرًا",
}


class HotLeadEvaluator:
    def __init__(self, db: Database, clock: Clock, settings: CrmSettings, desk: TicketDesk) -> None:
        self._db = db
        self._clock = clock
        self._cfg = settings
        self._desk = desk

    async def evaluate(self, lead_id: uuid.UUID) -> HotLeadAssessment:
        async with UnitOfWork(self._db) as uow:
            repo = CrmRepository(uow.session)
            lead = await repo.lock_lead(lead_id)
            signals = await self._signals(repo, lead_id, lead.last_contact_at)
            is_hot = len(signals) >= self._cfg.hot_lead_min_signals
            ticket = None
            guest = await uow.session.scalar(select(Customer.is_guest).where(Customer.id == lead.customer_id))
            if is_hot and not guest:                # a guest has no contact: the ticket waits until they sign up
                summary = "عميل ساخن (" + self._cfg.hot_lead_rule_version + "): " + "، ".join(
                    SIGNAL_LABELS_AR[s] for s in signals)
                outcome = await self._desk.open(
                    uow, lead, HandoffReason.HOT_LEAD, summary, actor=ActorType.SYSTEM,
                    key=f"auto:hot:{lead_id}:{self._clock.now_utc().isoformat()}")
                ticket = outcome.ticket
                await uow.commit()
        return HotLeadAssessment(rule_version=self._cfg.hot_lead_rule_version, signals=signals, is_hot=is_hot,
                                 ticket=ticket)

    async def _signals(self, repo: CrmRepository, lead_id: uuid.UUID,
                       last_contact_at: datetime | None) -> tuple[str, ...]:
        now = self._clock.now_utc()
        prefs = await repo.preferences(lead_id)

        def known(field: PreferenceField) -> LeadPreference | None:
            p = prefs.get(field.value)
            return p if p is not None and p.status in _KNOWN and p.value is not None else None

        out: list[str] = []
        if known(PreferenceField.BUDGET_TOTAL) or known(PreferenceField.DOWN_PAYMENT_MAX):
            out.append("budget_stated")
        if await repo.has_upcoming_booking(lead_id, now):
            out.append("viewing_booked")
        if await repo.called_tool(lead_id, PAYMENT_TOOLS):
            out.append("asked_payment_plans")
        timeline = known(PreferenceField.PURCHASE_TIMELINE)
        if timeline is not None and int(timeline.value or 0) <= self._cfg.hot_lead_timeline_months:
            out.append("buying_soon")
        recent = timedelta(hours=self._cfg.hot_lead_recent_hours)
        if last_contact_at is not None and now - last_contact_at <= recent:
            out.append("recently_active")
        return tuple(out)
