from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from daleel.core.errors import NotFound
from daleel.db.models import (
    Booking,
    Building,
    Conversation,
    Customer,
    FollowupJob,
    HandoffTicket,
    Lead,
    LeadPreference,
    LeadUnit,
    Message,
    Phase,
    Project,
    ToolCall,
    Unit,
    ViewingSlot,
)
from daleel.domain.enums import BookingStatus, FollowupStatus, HandoffReason, TicketStatus

OPEN_TICKETS = (TicketStatus.OPEN, TicketStatus.ASSIGNED)


class CrmRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def lock_lead(self, lead_id: uuid.UUID) -> Lead:
        """Serialises every CRM write of ONE customer (no lost updates, no duplicate tickets)."""
        lead = await self._s.scalar(select(Lead).where(Lead.id == lead_id).with_for_update())
        if lead is None:
            raise NotFound(lead_id=str(lead_id))
        return lead

    async def customer(self, customer_id: uuid.UUID) -> Customer:
        customer = await self._s.get(Customer, customer_id)
        if customer is None or customer.deleted_at is not None:
            raise NotFound("الحساب ده مش موجود.", customer_id=str(customer_id))
        return customer

    async def lead(self, lead_id: uuid.UUID) -> Lead:
        lead = await self._s.get(Lead, lead_id)
        if lead is None:
            raise NotFound(lead_id=str(lead_id))
        return lead

    async def preferences(self, lead_id: uuid.UUID) -> dict[str, LeadPreference]:
        rows = await self._s.scalars(select(LeadPreference).where(LeadPreference.lead_id == lead_id))
        return {p.field.value: p for p in rows}

    async def known_project_codes(self, codes: set[str]) -> set[str]:
        """Which of these project codes are registered."""
        return set(await self._s.scalars(select(Project.code).where(Project.code.in_(codes))))

    async def unit_feedback(self, lead_id: uuid.UUID) -> list[LeadUnit]:
        stmt = (select(LeadUnit).where(LeadUnit.lead_id == lead_id)
                .options(selectinload(LeadUnit.unit).selectinload(Unit.building).selectinload(Building.phase)
                         .selectinload(Phase.project))
                .order_by(LeadUnit.first_shown_at))
        return list(await self._s.scalars(stmt))

    async def lead_unit(self, lead_id: uuid.UUID, unit_id: uuid.UUID) -> LeadUnit | None:
        return await self._s.get(LeadUnit, (lead_id, unit_id))

    async def open_tickets(self, lead_id: uuid.UUID) -> list[HandoffTicket]:
        stmt = (select(HandoffTicket).where(HandoffTicket.lead_id == lead_id, HandoffTicket.status.in_(OPEN_TICKETS))
                .order_by(HandoffTicket.sla_due_at))
        return list(await self._s.scalars(stmt))

    async def answered_tickets(self, lead_id: uuid.UUID, since: datetime, limit: int = 3) -> list[HandoffTicket]:
        """Requests the team closed since `since` with a reply the customer reads, newest first."""
        stmt = (select(HandoffTicket).where(HandoffTicket.lead_id == lead_id,
                                            HandoffTicket.status == TicketStatus.RESOLVED,
                                            HandoffTicket.reply_ar.is_not(None), HandoffTicket.resolved_at >= since)
                .order_by(HandoffTicket.resolved_at.desc()).limit(limit))
        return list(await self._s.scalars(stmt))

    async def open_ticket(self, lead_id: uuid.UUID, reason: HandoffReason) -> HandoffTicket | None:
        stmt = select(HandoffTicket).where(HandoffTicket.lead_id == lead_id, HandoffTicket.reason == reason,
                                           HandoffTicket.status.in_(OPEN_TICKETS))
        return await self._s.scalar(stmt)

    async def ticket_by_key(self, key: str) -> HandoffTicket | None:
        return await self._s.scalar(select(HandoffTicket).where(HandoffTicket.idempotency_key == key))

    async def ticket_by_code(self, code: str, *, lock: bool = False) -> HandoffTicket | None:
        """`lock=True`: a locking read — the latest committed row (e.g. a rep assigned it a second ago)."""
        stmt = select(HandoffTicket).where(HandoffTicket.code == code)
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return await self._s.scalar(stmt)

    async def ticket_code_exists(self, code: str) -> bool:
        return await self._s.scalar(select(HandoffTicket.id).where(HandoffTicket.code == code)) is not None

    async def scheduled_followups(self, lead_ids: list[uuid.UUID]) -> list[FollowupJob]:
        stmt = select(FollowupJob).where(FollowupJob.lead_id.in_(lead_ids),
                                         FollowupJob.status == FollowupStatus.SCHEDULED)
        return list(await self._s.scalars(stmt))

    async def lead_ids_of(self, customer_id: uuid.UUID) -> list[uuid.UUID]:
        return list(await self._s.scalars(select(Lead.id).where(Lead.customer_id == customer_id)))

    # ---------------------------------------------------------------- hot-lead signals
    async def has_upcoming_booking(self, lead_id: uuid.UUID, now_utc: datetime) -> bool:
        stmt = (select(func.count()).select_from(Booking).join(ViewingSlot)
                .where(Booking.lead_id == lead_id, Booking.status == BookingStatus.BOOKED,
                       ViewingSlot.starts_at > now_utc))
        return bool(await self._s.scalar(stmt))

    async def called_tool(self, lead_id: uuid.UUID, tools: tuple[str, ...]) -> bool:
        """Did the agent call one of these tools in this lead's conversations (e.g. it asked about plans)?"""
        stmt = (select(func.count()).select_from(ToolCall).join(Message).join(Conversation)
                .where(Conversation.lead_id == lead_id, ToolCall.tool.in_(tools), ToolCall.ok.is_(True)))
        return bool(await self._s.scalar(stmt))
