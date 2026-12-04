from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from daleel.core.errors import NotFound
from daleel.db.models import Booking, Lead, ViewingSlot
from daleel.domain.enums import BookingStatus

ACTIVE = (BookingStatus.BOOKED,)


class BookingRepository:
    """All queries used INSIDE the booking transaction. `lock_*` take row locks (SELECT ... FOR UPDATE)."""

    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    # ---------------------------------------------------------------- locks
    async def lock_lead(self, lead_id: uuid.UUID) -> Lead:
        """Serialises every booking change of ONE customer (two tabs, double clicks, chat + page at once)."""
        lead = await self._s.scalar(select(Lead).where(Lead.id == lead_id).with_for_update())
        if lead is None:
            raise NotFound(lead_id=str(lead_id))
        return lead

    async def lock_slot(self, project_id: uuid.UUID, starts_at_utc: datetime) -> ViewingSlot | None:
        """Serialises bookings of ONE slot (capacity + one-customer-per-unit checks)."""
        stmt = (select(ViewingSlot)
                .where(ViewingSlot.project_id == project_id, ViewingSlot.starts_at == starts_at_utc)
                .with_for_update())
        return await self._s.scalar(stmt)

    # ---------------------------------------------------------------- reads
    async def by_idempotency_key(self, key: str) -> Booking | None:
        return await self._s.scalar(select(Booking).where(Booking.idempotency_key == key)
                                    .options(selectinload(Booking.slot), selectinload(Booking.unit)))

    async def by_code(self, code: str) -> Booking | None:
        return await self._s.scalar(select(Booking).where(Booking.code == code.strip().upper())
                                    .options(selectinload(Booking.slot), selectinload(Booking.unit)))

    async def active_in_slot(self, slot_id: uuid.UUID) -> list[Booking]:
        stmt = (select(Booking).where(Booking.slot_id == slot_id, Booking.status.in_(ACTIVE))
                .options(selectinload(Booking.unit)))
        return list(await self._s.scalars(stmt))

    async def upcoming_for_lead(self, lead_id: uuid.UUID, now_utc: datetime) -> list[Booking]:
        stmt = (select(Booking).join(ViewingSlot)
                .where(Booking.lead_id == lead_id, Booking.status.in_(ACTIVE), ViewingSlot.starts_at > now_utc)
                .options(selectinload(Booking.slot), selectinload(Booking.unit))
                .order_by(ViewingSlot.starts_at))
        return list(await self._s.scalars(stmt))

    async def free_slots(self, project_id: uuid.UUID, start_utc: datetime, end_utc: datetime,
                         exclude_unit_id: uuid.UUID | None = None) -> list[tuple[ViewingSlot, int]]:
        """Slots in [start, end) with free places; optionally skipping slots where that unit is already booked."""
        used = (select(Booking.slot_id, func.count().label("n")).where(Booking.status.in_(ACTIVE))
                .group_by(Booking.slot_id).subquery())
        stmt = (select(ViewingSlot, func.coalesce(used.c.n, 0))
                .outerjoin(used, used.c.slot_id == ViewingSlot.id)
                .where(ViewingSlot.project_id == project_id,
                       ViewingSlot.starts_at >= start_utc, ViewingSlot.starts_at < end_utc,
                       ViewingSlot.closed_at.is_(None),                  # closed by the team: never offered
                       func.coalesce(used.c.n, 0) < ViewingSlot.capacity)
                .order_by(ViewingSlot.starts_at))
        if exclude_unit_id is not None:
            taken = select(Booking.slot_id).where(Booking.unit_id == exclude_unit_id, Booking.status.in_(ACTIVE))
            stmt = stmt.where(ViewingSlot.id.not_in(taken))
        return [(slot, slot.capacity - int(n)) for slot, n in (await self._s.execute(stmt)).all()]

    async def slots_with_use(self, project_id: uuid.UUID, start_utc: datetime, end_utc: datetime,
                             unit_id: uuid.UUID) -> list[tuple[ViewingSlot, int, bool]]:
        """EVERY slot in [start, end) — full ones too (the calendar shows them crossed out) — with its active
        bookings count and whether `unit_id` is already being viewed in it."""
        used = (select(Booking.slot_id, func.count().label("n")).where(Booking.status.in_(ACTIVE))
                .group_by(Booking.slot_id).subquery())
        taken = set(await self._s.scalars(
            select(Booking.slot_id).where(Booking.unit_id == unit_id, Booking.status.in_(ACTIVE))))
        stmt = (select(ViewingSlot, func.coalesce(used.c.n, 0))
                .outerjoin(used, used.c.slot_id == ViewingSlot.id)
                .where(ViewingSlot.project_id == project_id,
                       ViewingSlot.starts_at >= start_utc, ViewingSlot.starts_at < end_utc)
                .order_by(ViewingSlot.starts_at))
        return [(slot, int(n), slot.id in taken) for slot, n in (await self._s.execute(stmt)).all()]

    async def existing_slot_starts(self, project_id: uuid.UUID, start_utc: datetime,
                                   end_utc: datetime) -> set[datetime]:
        stmt = select(ViewingSlot.starts_at).where(ViewingSlot.project_id == project_id,
                                                   ViewingSlot.starts_at >= start_utc,
                                                   ViewingSlot.starts_at < end_utc)
        return set(await self._s.scalars(stmt))
