"""The customer withdraws a request to a sales rep: only their own, only before a rep picked it up, and asking
again later opens a NEW ticket (the cancelled one never blocks it)."""
from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, update

from daleel.core.clock import FixedClock
from daleel.core.config import CrmSettings
from daleel.core.errors import Conflict, NotFound
from daleel.db.models import Activity, Customer, HandoffTicket
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.enums import ActivityKind, ActorType, HandoffReason, TicketStatus
from daleel.services.crm import CrmService
from daleel.services.hot_lead import HotLeadEvaluator
from daleel.services.leads import ProjectDirectory
from daleel.services.tickets import TicketDesk

CAIRO = ZoneInfo("Africa/Cairo")
NOW = datetime(2026, 11, 20, 16, 0, tzinfo=CAIRO)
AGENT = ActorType.AGENT


@dataclass
class World:
    db: Database
    crm: CrmService
    karim: uuid.UUID
    omar: uuid.UUID


@pytest.fixture
async def world(seeded_db: Database) -> AsyncIterator[World]:
    clock = FixedClock(NOW, CAIRO)
    desk = TicketDesk(clock, CrmSettings())
    crm = CrmService(seeded_db, clock, ProjectDirectory(seeded_db, "DALEEL"), desk,
                     HotLeadEvaluator(seeded_db, clock, CrmSettings(), desk))
    async with UnitOfWork(seeded_db) as uow:
        karim = Customer(full_name="كريم سامي", first_name="كريم", phone_e164="+201099988877",
                         email="karim@example.com", password_hash="x")
        omar = Customer(full_name="عمر علي", first_name="عمر", phone_e164="+201011122233", email="omar@example.com",
                        password_hash="x")
        uow.session.add_all([karim, omar])
        await uow.commit()
    yield World(seeded_db, crm, karim.id, omar.id)


async def _discount_ticket(w: World, summary: str = "طالب خصم على E-210") -> str:
    out = await w.crm.request_handoff(w.karim, HandoffReason.DISCOUNT_REQUEST, summary,
                                      key="conv1:handoff:discount_request", actor=AGENT)
    return out.ticket.code


async def test_the_customer_cancels_an_open_ticket_and_can_ask_again_later(world: World) -> None:
    code = await _discount_ticket(world)
    cancelled = await world.crm.cancel_ticket(world.karim, f" {code.lower()} ", actor=AGENT)   # any spelling
    assert cancelled.code == code and cancelled.status is TicketStatus.CANCELLED
    assert (await world.crm.profile(world.karim)).open_tickets == ()
    twice = await world.crm.cancel_ticket(world.karim, code, actor=AGENT)
    assert twice.status is TicketStatus.CANCELLED                               # cancelling twice is a no-op

    again = await world.crm.request_handoff(world.karim, HandoffReason.DISCOUNT_REQUEST, "رجع طلب الخصم تاني",
                                            key="conv1:handoff:discount_request", actor=AGENT)
    assert not again.already_open and again.ticket.code != code                 # a NEW ticket, same retry key
    async with world.db.session() as s:
        actions = (await s.scalars(select(Activity.payload).where(Activity.kind == ActivityKind.HANDOFF))).all()
    assert [a.get("action") for a in actions].count("cancelled") == 1           # on the lead's timeline, once


async def test_a_ticket_a_rep_picked_up_cannot_be_cancelled_from_the_chat(world: World) -> None:
    code = await _discount_ticket(world)
    async with UnitOfWork(world.db) as uow:                                     # a rep took it a moment ago
        await uow.session.execute(update(HandoffTicket).where(HandoffTicket.code == code)
                                  .values(status=TicketStatus.ASSIGNED))
        await uow.commit()
    with pytest.raises(Conflict):
        await world.crm.cancel_ticket(world.karim, code, actor=AGENT)


async def test_someone_elses_ticket_looks_exactly_like_a_missing_one(world: World) -> None:
    code = await _discount_ticket(world)
    for attempt in (code, "T-ZZZZZZ"):
        with pytest.raises(NotFound) as err:
            await world.crm.cancel_ticket(world.omar, attempt, actor=AGENT)
        assert "عمر" not in err.value.message_ar and "كريم" not in err.value.message_ar
    assert (await world.crm.profile(world.karim)).open_tickets[0].status is TicketStatus.OPEN
