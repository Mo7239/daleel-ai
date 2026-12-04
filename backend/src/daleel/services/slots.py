"""SlotPlanner — turns the sales-center opening hours into real `viewing_slot` rows.

Slots must be rows (not computed on the fly) because a booking LOCKS its slot row to enforce capacity.
Idempotent: running it again only adds the slots that are missing. Run daily (Celery beat later).
"""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy.exc import IntegrityError

from daleel.core.clock import Clock
from daleel.core.config import BookingSettings
from daleel.core.logging import get_logger
from daleel.db.models import ViewingSlot
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.repositories.booking import BookingRepository

log = get_logger(__name__)


class SlotPlanner:
    def __init__(self, db: Database, clock: Clock, settings: BookingSettings) -> None:
        self._db = db
        self._clock = clock
        self._cfg = settings

    def starts_on(self, day: date) -> list[datetime]:
        """UTC start times of every slot on a local calendar day (empty on closed days)."""
        if day.weekday() in self._cfg.closed_weekdays: # weekday return a number
            return []
        tz = self._clock.tz
        first = datetime.combine(day, time(self._cfg.open_hour), tzinfo=tz)
        close = datetime.combine(day, time(0), tzinfo=tz) + timedelta(hours=self._cfg.close_hour)
        step = timedelta(minutes=self._cfg.slot_minutes)
        out, start = [], first
        while start + step <= close:
            out.append(start.astimezone(UTC))
            start += step
        return out

    async def ensure(self, project_id: uuid.UUID, days: int | None = None) -> int:
        """Create the missing slots from today up to `days` ahead (default: the booking horizon). Returns #added."""
        today = self._clock.today_local()
        horizon = days if days is not None else self._cfg.horizon_days
        wanted = [s for d in range(horizon + 1) for s in self.starts_on(today + timedelta(days=d))]
        if not wanted:
            return 0
        async with UnitOfWork(self._db) as uow:
            existing = await BookingRepository(uow.session).existing_slot_starts(
                project_id, min(wanted), max(wanted) + timedelta(seconds=1))
            missing = [s for s in wanted if s not in existing]
            uow.session.add_all(ViewingSlot(project_id=project_id, starts_at=s, capacity=self._cfg.capacity_per_slot,
                                            duration_minutes=self._cfg.slot_minutes) for s in missing)
            try:
                await uow.commit()
            except IntegrityError:            # another planner inserted the same slots at the same moment
                log.info("slot_planner_race_lost", project_id=str(project_id))
                return 0
        log.info("slots_planned", project_id=str(project_id), added=len(missing))
        return len(missing)
