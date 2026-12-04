"""The account page ("بياناتي"): what the customer controls themselves besides their name, number and password
(those are in auth/customers.py) — marketing emails, and asking for their data to be deleted.

    marketing     the email switch (the same consent the chat turns OFF on "stop messaging me"; only here can it be
                  turned ON). WhatsApp stays as it is until that channel is live.
    deletion      opens a data_deletion request for القسم المختص — the same ticket the chat opens — never deletes on
                  the spot. Asking twice while one is open returns the open one.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel
from sqlalchemy import select

from daleel.core.clock import Clock
from daleel.db.models import HandoffTicket, Lead
from daleel.db.session import Database
from daleel.domain.arabic_time import when_label
from daleel.domain.enums import ActorType, HandoffReason, TicketStatus
from daleel.services.crm import CrmService

DELETION_SUMMARY = "العميل طلب مسح بياناته من صفحة بياناتي في الموقع."


class DeletionOut(BaseModel):
    """Output: the customer's open data-deletion request (or the one just opened)."""
    code: str                    # "T-7F3K9Q"
    due_ar: str                  # "القسم المختص هيتواصل معاك قبل ..."
    days: int                    # the data is deleted within this many days
    already_open: bool = False   # asking again returned the open request


class MarketingOut(BaseModel):
    """Output: the consent after a change."""
    marketing_email: bool
    marketing_whatsapp: bool


class MyAccount:
    def __init__(self, db: Database, clock: Clock, crm: CrmService) -> None:
        self._db = db
        self._clock = clock
        self._crm = crm

    async def set_marketing_email(self, customer_id: uuid.UUID, on: bool) -> MarketingOut:
        view = await self._crm.set_marketing_consent(customer_id, whatsapp=None, email=on)
        return MarketingOut(marketing_email=view.marketing_email, marketing_whatsapp=view.marketing_whatsapp)

    async def open_deletion(self, customer_id: uuid.UUID) -> DeletionOut | None:
        """The customer's open (or picked-up) deletion request, if any."""
        stmt = (select(HandoffTicket).join(Lead, HandoffTicket.lead_id == Lead.id)
                .where(Lead.customer_id == customer_id, HandoffTicket.reason == HandoffReason.DATA_DELETION,
                       HandoffTicket.status.in_((TicketStatus.OPEN, TicketStatus.ASSIGNED)))
                .order_by(HandoffTicket.created_at.desc()).limit(1))
        async with self._db.session() as s:
            ticket = await s.scalar(stmt)
        if ticket is None:
            return None
        return self._out(ticket.code, ticket.sla_due_at)

    async def request_deletion(self, customer_id: uuid.UUID) -> DeletionOut:
        outcome = await self._crm.request_handoff(customer_id, HandoffReason.DATA_DELETION, DELETION_SUMMARY,
                                                  key=f"me:{customer_id}:data_deletion", actor=ActorType.CUSTOMER)
        out = self._out(outcome.ticket.code, outcome.ticket.sla_due_at)
        return out.model_copy(update={"already_open": outcome.already_open})

    def _out(self, code: str, due: datetime) -> DeletionOut:
        local = due.astimezone(self._clock.tz)
        return DeletionOut(code=code, due_ar=f"القسم المختص هيتواصل معاك قبل {when_label(local)}",
                           days=self._crm.deletion_days)
