"""BookingService on the seeded data: every booking rule, atomic reschedule, ownership, and real concurrency."""
from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from daleel.core.clock import FixedClock
from daleel.core.config import BookingSettings, DatabaseSettings
from daleel.core.errors import NotFound
from daleel.db.models import Activity, Booking, Customer, Lead, Project, ViewingSlot
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.booking import BookingOutcome, BookingResult
from daleel.domain.enums import ActorType, BookingStatus, LeadStage
from daleel.services.booking import BookingService
from daleel.services.slots import SlotPlanner

CAIRO = ZoneInfo("Africa/Cairo")
NOW = datetime(2026, 10, 12, 8, 0, tzinfo=CAIRO)                 # Monday 08:00 Cairo
TUE_11 = datetime(2026, 10, 13, 11, 0)                            # naive = Cairo local (what the LLM sends)
AVAILABLE = ["A-019", "A-025", "A-116", "A-131", "A-514"]         # available units in the master data
RACE_UNITS = ["A-019", "A-025", "A-116", "A-131", "B-418"]


@dataclass
class World:
    db: Database
    svc: BookingService
    customers: list[uuid.UUID]


async def _customers(db: Database, n: int) -> list[uuid.UUID]:
    async with UnitOfWork(db) as uow:
        people = [Customer(full_name=f"عميل {i}", first_name=f"عميل{i}", phone_e164=f"+2010000000{i:02d}",
                           email=f"c{i}@example.com", password_hash="x") for i in range(n)]
        uow.session.add_all(people)
        await uow.commit()
        return [p.id for p in people]


@pytest.fixture
async def world(seeded_db: Database) -> AsyncIterator[World]:
    clock = FixedClock(NOW, CAIRO)
    rules = BookingSettings()
    async with seeded_db.session() as s:
        project_id = await s.scalar(select(Project.id))
    assert project_id is not None
    await SlotPlanner(seeded_db, clock, rules).ensure(project_id)
    yield World(seeded_db, BookingService(seeded_db, clock, rules), await _customers(seeded_db, 6))


async def _book(w: World, who: int, unit: str, at: datetime, key: str | None = None) -> BookingOutcome:
    return await w.svc.book(w.customers[who], unit, at, idempotency_key=key or f"k:{who}:{unit}:{at.isoformat()}",
                            actor=ActorType.CUSTOMER)


# ---------------------------------------------------------------- slot planner
async def test_planner_creates_working_hours_only_and_is_idempotent(world: World) -> None:
    planner = SlotPlanner(world.db, FixedClock(NOW, CAIRO), BookingSettings())
    tue = planner.starts_on(TUE_11.date())
    assert len(tue) == 8                                                     # 10:00 … 17:00
    assert tue[0].astimezone(CAIRO).hour == 10 and tue[-1].astimezone(CAIRO).hour == 17
    assert planner.starts_on(datetime(2026, 10, 16).date()) == []            # Friday: closed
    async with world.db.session() as s:
        project_id = await s.scalar(select(Project.id))
    assert project_id is not None
    assert await planner.ensure(project_id) == 0                             # already there


# ---------------------------------------------------------------- happy path
async def test_booking_creates_lead_stage_and_timeline(world: World) -> None:
    out = await _book(world, 0, "A-019", TUE_11)
    assert out.result is BookingResult.BOOKED and out.booking is not None
    assert out.booking.code.startswith("B-") and out.booking.starts_at == TUE_11.replace(tzinfo=CAIRO)
    async with world.db.session() as s:
        lead = await s.scalar(select(Lead).where(Lead.customer_id == world.customers[0]))
        assert lead is not None and lead.stage is LeadStage.VIEWING_BOOKED
        assert await s.scalar(select(func.count()).select_from(Activity).where(Activity.lead_id == lead.id)) == 1


async def test_same_request_twice_returns_the_same_booking(world: World) -> None:
    first = await _book(world, 0, "A-019", TUE_11, key="conv1:book")
    again = await _book(world, 0, "A-019", TUE_11, key="conv1:book")
    assert again.replayed and again.booking == first.booking
    async with world.db.session() as s:
        assert await s.scalar(select(func.count()).select_from(Booking)) == 1


# ---------------------------------------------------------------- per-customer rules
async def test_no_second_upcoming_viewing_of_the_same_unit(world: World) -> None:
    await _book(world, 0, "A-019", TUE_11)
    out = await _book(world, 0, "A-019", TUE_11 + timedelta(days=1))
    assert out.result is BookingResult.DUPLICATE_UNIT and out.booking is not None


async def test_different_units_at_different_hours_are_fine(world: World) -> None:
    assert (await _book(world, 0, "A-019", TUE_11)).ok
    assert (await _book(world, 0, "A-025", TUE_11 + timedelta(hours=1))).ok


async def test_customer_cannot_be_in_two_viewings_at_once(world: World) -> None:
    await _book(world, 0, "A-019", TUE_11)
    assert (await _book(world, 0, "A-025", TUE_11)).result is BookingResult.CUSTOMER_BUSY


async def test_max_upcoming_viewings_per_customer(world: World) -> None:
    for i, unit in enumerate(AVAILABLE[:3]):
        assert (await _book(world, 0, unit, TUE_11 + timedelta(hours=i))).ok
    out = await _book(world, 0, AVAILABLE[3], TUE_11 + timedelta(hours=4))
    assert out.result is BookingResult.TOO_MANY_ACTIVE


# ---------------------------------------------------------------- slot rules
async def test_one_customer_per_unit_per_hour(world: World) -> None:
    await _book(world, 0, "A-019", TUE_11)
    out = await _book(world, 1, "A-019", TUE_11)
    assert out.result is BookingResult.UNIT_TAKEN
    assert out.alternatives and all(a.starts_at != TUE_11.replace(tzinfo=CAIRO) for a in out.alternatives)
    assert (await _book(world, 1, "A-025", TUE_11)).ok                     # another unit, same hour: fine


async def test_slot_capacity(world: World) -> None:
    for who, unit in enumerate(AVAILABLE[:3]):
        assert (await _book(world, who, unit, TUE_11)).ok
    out = await _book(world, 3, AVAILABLE[3], TUE_11)
    assert out.result is BookingResult.SLOT_FULL and out.alternatives


@pytest.mark.parametrize("at", [NOW.replace(tzinfo=None) + timedelta(hours=1),         # under 2 h notice
                                NOW.replace(tzinfo=None, hour=11) + timedelta(days=20)])  # beyond 14 days
async def test_booking_window(world: World, at: datetime) -> None:
    assert (await _book(world, 0, "A-019", at)).result is BookingResult.OUTSIDE_WINDOW


@pytest.mark.parametrize("at", [datetime(2026, 10, 16, 11, 0),          # Friday
                                datetime(2026, 10, 13, 20, 0),          # after closing
                                datetime(2026, 10, 13, 11, 30)])        # not a slot start
async def test_times_without_a_slot(world: World, at: datetime) -> None:
    assert (await _book(world, 0, "A-019", at)).result is BookingResult.SLOT_NOT_OFFERED


async def test_sold_unit_cannot_be_viewed(world: World) -> None:
    assert (await _book(world, 0, "E-508", TUE_11)).result is BookingResult.UNIT_UNAVAILABLE


async def test_free_slots_hide_hours_where_the_unit_is_taken(world: World) -> None:
    await _book(world, 0, "A-019", TUE_11)
    slots = await world.svc.free_slots("A-019", TUE_11.date(), days=1)
    assert TUE_11.replace(tzinfo=CAIRO) not in {s.starts_at for s in slots}
    assert len(slots) == 7


# ---------------------------------------------------------------- reschedule / cancel
async def test_reschedule_is_atomic(world: World) -> None:
    booked = await _book(world, 0, "A-019", TUE_11)
    assert booked.booking is not None
    moved = await world.svc.reschedule(world.customers[0], booked.booking.code, TUE_11 + timedelta(hours=2),
                                       idempotency_key="move1", actor=ActorType.AGENT)
    assert moved.ok and moved.booking is not None and moved.booking.code != booked.booking.code
    async with world.db.session() as s:
        statuses = dict((await s.execute(select(Booking.code, Booking.status))).all())
    assert statuses == {booked.booking.code: BookingStatus.RESCHEDULED, moved.booking.code: BookingStatus.BOOKED}


async def test_failed_reschedule_keeps_the_original(world: World) -> None:
    booked = await _book(world, 0, "A-019", TUE_11)
    assert booked.booking is not None
    out = await world.svc.reschedule(world.customers[0], booked.booking.code, datetime(2026, 10, 16, 11, 0),
                                     idempotency_key="move-friday", actor=ActorType.AGENT)
    assert out.result is BookingResult.SLOT_NOT_OFFERED
    assert [b.code for b in await world.svc.upcoming(world.customers[0])] == [booked.booking.code]


async def test_cannot_touch_someone_elses_booking(world: World) -> None:
    booked = await _book(world, 0, "A-019", TUE_11)
    assert booked.booking is not None
    with pytest.raises(NotFound):
        await world.svc.cancel(world.customers[1], booked.booking.code, actor=ActorType.CUSTOMER)
    with pytest.raises(NotFound):
        await world.svc.reschedule(world.customers[1], booked.booking.code, TUE_11 + timedelta(hours=1),
                                   idempotency_key="steal", actor=ActorType.CUSTOMER)


async def test_cancel_is_idempotent_and_frees_the_unit(world: World) -> None:
    booked = await _book(world, 0, "A-019", TUE_11)
    assert booked.booking is not None
    for _ in range(2):
        view = await world.svc.cancel(world.customers[0], booked.booking.code, actor=ActorType.CUSTOMER)
        assert view.status is BookingStatus.CANCELLED
    assert (await _book(world, 1, "A-019", TUE_11)).ok                   # the hour is free again


# ---------------------------------------------------------------- concurrency (real parallel transactions)
async def test_last_places_go_to_exactly_as_many_customers_as_fit(world: World,
                                                                  test_db_settings: DatabaseSettings) -> None:
    """1 place already taken, capacity 3 → of 5 simultaneous requests exactly 2 succeed."""
    await _book(world, 5, "A-514", TUE_11)
    parallel_db = Database(test_db_settings.model_copy(update={"pool_size": 6}))   # 5 real parallel transactions
    svc = BookingService(parallel_db, FixedClock(NOW, CAIRO), BookingSettings())
    try:
        results = await asyncio.gather(*(
            svc.book(world.customers[i], unit, TUE_11, idempotency_key=f"race:{i}", actor=ActorType.CUSTOMER)
            for i, unit in enumerate(RACE_UNITS)))
    finally:
        await parallel_db.dispose()
    assert sorted(r.result.value for r in results) == ["booked", "booked", "slot_full", "slot_full", "slot_full"]
    async with world.db.session() as s:
        slot_id = await s.scalar(select(ViewingSlot.id).where(ViewingSlot.starts_at == TUE_11.replace(tzinfo=CAIRO)))
        booked = await s.scalar(select(func.count()).select_from(Booking).where(
            Booking.slot_id == slot_id, Booking.status == BookingStatus.BOOKED))
    assert booked == 3                                                     # never more than the capacity


async def test_same_customer_parallel_requests_for_one_unit_book_once(world: World,
                                                                     test_db_settings: DatabaseSettings) -> None:
    parallel_db = Database(test_db_settings.model_copy(update={"pool_size": 4}))
    svc = BookingService(parallel_db, FixedClock(NOW, CAIRO), BookingSettings())
    try:
        results = await asyncio.gather(*(
            svc.book(world.customers[0], "A-019", TUE_11 + timedelta(hours=h), idempotency_key=f"dbl:{h}",
                     actor=ActorType.CUSTOMER) for h in range(3)))
    finally:
        await parallel_db.dispose()
    assert sorted(r.result.value for r in results) == ["booked", "duplicate_unit", "duplicate_unit"]
