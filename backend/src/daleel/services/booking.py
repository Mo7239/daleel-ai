"""BookingService — viewing bookings, used by BOTH the chat (MCP) and the units page (REST).

Concurrency: every change runs in ONE transaction that first locks the customer's lead row, then the slot row
(always in that order → no deadlocks). With READ COMMITTED each check sees what others just committed, so:
  * two customers can't take the last place of a slot,
  * two requests of the same customer can't both pass the per-customer rules.
Expected outcomes (slot full, unit taken...) are returned as `BookingOutcome`, never raised.
"""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select

from daleel.core.clock import Clock
from daleel.core.config import BookingSettings
from daleel.core.errors import Conflict, NotFound
from daleel.core.ids import public_code
from daleel.core.logging import get_logger
from daleel.db.models import Activity, Booking, Lead, Unit
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.booking import BookingOutcome, BookingResult, BookingView, SlotView
from daleel.domain.enums import ActivityKind, ActorType, BookingStatus, LeadStage, UnitStatus
from daleel.repositories.booking import BookingRepository
from daleel.repositories.catalog import UnitRepository
from daleel.services.hot_lead import HotLeadEvaluator
from daleel.services.leads import ensure_lead
from daleel.services.slots import SlotPlanner

log = get_logger(__name__)

# a booking moves the lead forward, never backward (a lead in negotiation stays in negotiation)
_STAGES_BEFORE_VIEWING = frozenset({LeadStage.NEW, LeadStage.CONTACTED, LeadStage.QUALIFIED, LeadStage.RECOMMENDED})
_ALTERNATIVES = 3
CUTOFF_AR = "تغيير الميعاد لازم يكون قبل المعاينة {hours} على الأقل. لو مش هتقدر تيجي، تقدر تلغيها."


def hours_ar(n: int) -> str:
    """2 → "بساعتين", 5 → "بـ5 ساعات" (how long before: Arabic counts the way people say them)."""
    return {1: "بساعة", 2: "بساعتين"}.get(n, f"بـ{n} ساعات" if 3 <= n <= 10 else f"بـ{n} ساعة")


class BookingService:
    def __init__(self, db: Database, clock: Clock, settings: BookingSettings, *,
                 hot_leads: HotLeadEvaluator | None = None) -> None:
        self._db = db
        self._clock = clock
        self._cfg = settings
        self._hot_leads = hot_leads          # a booking is a hot-lead signal → re-evaluate after each one
        self._planner = SlotPlanner(db, clock, settings)
        self._planned_on: dict[uuid.UUID, date] = {}

    @property
    def rules(self) -> BookingSettings:
        return self._cfg

    # ================================================================ queries
    async def free_slots(self, unit_code: str, from_day: date | None = None, days: int = 7) -> tuple[SlotView, ...]:
        """Bookable slots for ONE unit: inside the booking window, with a free place, unit not taken. The unit's
        project gets its slots first if it has none yet (every project's sales center: the agent phase)."""
        async with self._db.session() as s:
            unit = await self._unit(UnitRepository(s), unit_code)
        await self._ensure_slots(unit.building.phase.project_id)
        async with self._db.session() as s:
            start, end = self._window()
            if from_day is not None:
                start = max(start, datetime.combine(from_day, datetime.min.time(), tzinfo=self._clock.tz))
                end = min(end, start + timedelta(days=days))
            rows = await BookingRepository(s).free_slots(unit.building.phase.project_id, start, end,
                                                         exclude_unit_id=unit.id)
        return tuple(SlotView(starts_at=self._local(slot.starts_at), free_places=free) for slot, free in rows)

    async def upcoming(self, customer_id: uuid.UUID) -> tuple[BookingView, ...]:
        async with self._db.session() as s:
            lead_ids = list(await s.scalars(select(Lead.id).where(Lead.customer_id == customer_id)))
            repo = BookingRepository(s)
            now = self._clock.now_utc()
            out = [b for lead_id in lead_ids for b in await repo.upcoming_for_lead(lead_id, now)]
        return tuple(self._view(b) for b in sorted(out, key=lambda b: b.slot.starts_at))

    # ================================================================ commands
    async def book(self, customer_id: uuid.UUID, unit_code: str, starts_at: datetime, *,
                   idempotency_key: str, actor: ActorType, staff_id: uuid.UUID | None = None) -> BookingOutcome:
        """`staff_id`: a sales rep booked it for the customer (kept on the customer's timeline)."""
        return await self._place(customer_id, unit_code, starts_at, idempotency_key, actor, replacing_code=None,
                                 staff_id=staff_id)

    async def reschedule(self, customer_id: uuid.UUID, booking_code: str, new_starts_at: datetime, *,
                         idempotency_key: str, actor: ActorType) -> BookingOutcome:
        """Move a booking to another time — cancel-old + create-new happen atomically (both or neither)."""
        async with self._db.session() as s:
            old = await BookingRepository(s).by_code(booking_code)
        if old is None or old.unit is None:
            raise NotFound(f"مفيش حجز بالكود {booking_code.strip().upper()}.", booking_code=booking_code)
        return await self._place(customer_id, old.unit.code, new_starts_at, idempotency_key, actor,
                                 replacing_code=old.code)

    async def cancel(self, customer_id: uuid.UUID, booking_code: str, *, actor: ActorType) -> BookingView:
        """Idempotent: cancelling an already-cancelled booking just returns it. Allowed until the viewing starts
        (blocking it would not make the customer come — it would only keep the rep waiting); a cancellation in the
        last `change_cutoff_hours` is marked `late` on the lead's timeline for the sales team."""
        async with UnitOfWork(self._db) as uow:
            await self._read_committed(uow)
            repo = BookingRepository(uow.session)
            booking = await self._owned_booking(uow, customer_id, booking_code)
            await repo.lock_lead(booking.lead_id)
            await uow.session.refresh(booking, ["status"])    # re-read under the lock (a parallel cancel/move)
            if booking.status is BookingStatus.CANCELLED:
                return self._view(booking)
            if booking.status is not BookingStatus.BOOKED or booking.slot.starts_at <= self._clock.now_utc():
                raise Conflict("الحجز ده مينفعش يتلغي (اتنفذ أو اتغير قبل كده).", status=booking.status.value)
            late = not self.can_change(booking.slot.starts_at)
            booking.status = BookingStatus.CANCELLED
            booking.cancelled_at = self._clock.now_utc()
            self._activity(uow, booking.lead_id, actor, "cancelled", booking, booking.unit.code if booking.unit else "",
                           late=late)
            await uow.commit()
            return self._view(booking)

    # ================================================================ the transaction
    async def _place(self, customer_id: uuid.UUID, unit_code: str, starts_at: datetime, key: str,
                     actor: ActorType, replacing_code: str | None,
                     staff_id: uuid.UUID | None = None) -> BookingOutcome:
        start_utc = self.to_utc(starts_at)
        async with self._db.session() as s:
            unit = await self._unit(UnitRepository(s), unit_code)
        project_id = unit.building.phase.project_id
        lead_id = await ensure_lead(self._db, customer_id, project_id)

        async with UnitOfWork(self._db) as uow:
            await self._read_committed(uow)
            repo = BookingRepository(uow.session)
            lead = await repo.lock_lead(lead_id)                       # 1st lock: this customer

            if (seen := await repo.by_idempotency_key(key)) is not None:   # same request again → same answer
                if seen.lead_id != lead.id:
                    raise Conflict(reason="idempotency key reused by another customer")
                return BookingOutcome(result=BookingResult.BOOKED, booking=self._view(seen), replayed=True)

            replacing = None
            if replacing_code is not None:
                replacing = await self._owned_booking(uow, customer_id, replacing_code)
                if replacing.status is not BookingStatus.BOOKED or replacing.slot.starts_at <= self._clock.now_utc():
                    raise Conflict("الحجز ده مينفعش يتغير ميعاده.", status=replacing.status.value)
                self._before_cutoff(replacing)

            upcoming = [b for b in await repo.upcoming_for_lead(lead.id, self._clock.now_utc())
                        if replacing is None or b.id != replacing.id]
            refusal = self._customer_rules(unit, upcoming, start_utc)
            if refusal is not None:
                return refusal

            slot = await repo.lock_slot(project_id, start_utc)        # 2nd lock: this hour
            if slot is None:
                return await self._refuse(BookingResult.SLOT_NOT_OFFERED, unit, start_utc)
            if any(b.slot_id == slot.id for b in upcoming):
                clash = next(b for b in upcoming if b.slot_id == slot.id)
                return BookingOutcome(result=BookingResult.CUSTOMER_BUSY, booking=self._view(clash))
            in_slot = [b for b in await repo.active_in_slot(slot.id) if replacing is None or b.id != replacing.id]
            if any(b.unit_id == unit.id for b in in_slot):
                return await self._refuse(BookingResult.UNIT_TAKEN, unit, start_utc)
            if len(in_slot) >= slot.capacity or slot.closed_at is not None:   # closed by the team = full
                return await self._refuse(BookingResult.SLOT_FULL, unit, start_utc)

            booking = Booking(code=await self._new_code(repo), lead_id=lead.id, slot_id=slot.id, unit_id=unit.id,
                              idempotency_key=key, replaces_id=replacing.id if replacing else None)
            booking.slot = slot                    # slot is loaded in THIS session; the unit (other session) isn't
            if replacing is not None:
                replacing.status = BookingStatus.RESCHEDULED
            if lead.stage in _STAGES_BEFORE_VIEWING:
                lead.stage = LeadStage.VIEWING_BOOKED
            uow.session.add(booking)
            self._activity(uow, lead.id, actor, "rescheduled" if replacing else "booked", booking, unit.code,
                           replaces=replacing.code if replacing else None, staff_id=staff_id)
            await uow.commit()
        log.info("viewing_booked", booking=booking.code, unit=unit.code, rescheduled=replacing is not None)
        if self._hot_leads is not None:
            await self._hot_leads.evaluate(lead_id)
        return BookingOutcome(result=BookingResult.BOOKED, booking=self._view(booking, unit.code))

    def _customer_rules(self, unit: Unit, upcoming: list[Booking], start_utc: datetime) -> BookingOutcome | None:
        """Rules that don't depend on the slot — checked before touching (locking) it."""
        if unit.status is not UnitStatus.AVAILABLE:
            return BookingOutcome(result=BookingResult.UNIT_UNAVAILABLE)
        if (same := next((b for b in upcoming if b.unit_id == unit.id), None)) is not None:
            return BookingOutcome(result=BookingResult.DUPLICATE_UNIT, booking=self._view(same))
        if len(upcoming) >= self._cfg.max_active_per_customer:
            return BookingOutcome(result=BookingResult.TOO_MANY_ACTIVE)
        earliest, latest = self._window()
        if not earliest <= start_utc < latest:
            return BookingOutcome(result=BookingResult.OUTSIDE_WINDOW)
        return None

    async def _ensure_slots(self, project_id: uuid.UUID) -> None:
        """Slots are rows (a booking locks its row): make sure the booking window exists — once a day per project
        and process (the planner only adds what's missing, so another process doing it too is harmless)."""
        today = self._clock.today_local()
        if self._planned_on.get(project_id) != today:
            await self._planner.ensure(project_id)
            self._planned_on[project_id] = today

    async def _refuse(self, result: BookingResult, unit: Unit, around_utc: datetime) -> BookingOutcome:
        """A slot-level refusal + the nearest free slots for the same unit (read after our lock is released)."""
        return BookingOutcome(result=result, alternatives=await self._nearest(unit, around_utc))

    async def _nearest(self, unit: Unit, around_utc: datetime) -> tuple[SlotView, ...]:
        start, end = self._window()
        async with self._db.session() as s:
            rows = await BookingRepository(s).free_slots(unit.building.phase.project_id, start, end,
                                                         exclude_unit_id=unit.id)
        closest = sorted(rows, key=lambda r: abs(r[0].starts_at - around_utc))[:_ALTERNATIVES]
        return tuple(SlotView(starts_at=self._local(slot.starts_at), free_places=free)
                     for slot, free in sorted(closest, key=lambda r: r[0].starts_at))

    # ================================================================ helpers
    def can_change(self, starts_at: datetime) -> bool:
        """A viewing may be MOVED only until `change_cutoff_hours` before it starts (cancelling: until it starts)."""
        return starts_at - self._clock.now_utc() >= timedelta(hours=self._cfg.change_cutoff_hours)

    def _before_cutoff(self, booking: Booking) -> None:
        if not self.can_change(booking.slot.starts_at):
            raise Conflict(CUTOFF_AR.format(hours=hours_ar(self._cfg.change_cutoff_hours)), booking_code=booking.code)

    async def _owned_booking(self, uow: UnitOfWork, customer_id: uuid.UUID, code: str) -> Booking:
        """A booking of THIS customer. Someone else's booking is reported as not found (no information leak)."""
        booking = await BookingRepository(uow.session).by_code(code)
        if booking is not None:
            owner = await uow.session.scalar(select(Lead.customer_id).where(Lead.id == booking.lead_id))
            if owner == customer_id:
                return booking
        raise NotFound(f"مفيش حجز بالكود {code.strip().upper()}.", booking_code=code)

    @staticmethod
    async def _read_committed(uow: UnitOfWork) -> None:
        """Each statement sees the latest committed rows (MySQL's default snapshot would hide them)."""
        await uow.session.connection(execution_options={"isolation_level": "READ COMMITTED"})

    @staticmethod
    async def _new_code(repo: BookingRepository) -> str:
        while True:
            code = public_code("B")
            if await repo.by_code(code) is None:
                return code

    @staticmethod
    async def _unit(repo: UnitRepository, code: str) -> Unit:
        unit = await repo.get_by_code(code)
        if unit is None:
            raise NotFound(f"مفيش وحدة بالكود {code.strip().upper()} في المشروع.", unit_code=code)
        return unit

    def _window(self) -> tuple[datetime, datetime]:
        now = self._clock.now_utc()
        return now + timedelta(hours=self._cfg.min_notice_hours), now + timedelta(days=self._cfg.horizon_days)

    def to_utc(self, value: datetime) -> datetime:
        """Customer times are Cairo local; a naive datetime is read as Cairo time."""
        aware = value if value.tzinfo is not None else value.replace(tzinfo=self._clock.tz)
        return aware.astimezone(UTC)

    def _local(self, value: datetime) -> datetime:
        return value.astimezone(self._clock.tz)

    def _view(self, b: Booking, unit_code: str | None = None) -> BookingView:
        code = unit_code if unit_code is not None else (b.unit.code if b.unit else "")
        return BookingView(code=b.code, unit_code=code, starts_at=self._local(b.slot.starts_at), status=b.status)

    def _activity(self, uow: UnitOfWork, lead_id: uuid.UUID, actor: ActorType, event: str, booking: Booking,
                  unit_code: str, replaces: str | None = None, late: bool = False,
                  staff_id: uuid.UUID | None = None) -> None:
        payload: dict[str, object] = {"event": event, "booking_code": booking.code, "unit_code": unit_code,
                                      "starts_at": self._local(booking.slot.starts_at).isoformat()}
        if replaces:
            payload["replaces"] = replaces
        if late:
            payload["late"] = True                 # cancelled in the last hours before the viewing
        if staff_id:
            payload["staff"] = str(staff_id)       # a sales rep did it for the customer
        uow.session.add(Activity(lead_id=lead_id, kind=ActivityKind.BOOKING, actor_type=actor, payload=payload,
                                 occurred_at=self._clock.now_utc()))
