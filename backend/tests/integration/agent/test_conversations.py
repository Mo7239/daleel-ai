"""Conversation ownership: a customer can open only their own conversations, and each turn's token names them."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from pydantic import SecretStr
from sqlalchemy import select, update

from daleel.agent.conversations import ConversationService
from daleel.core.clock import FixedClock
from daleel.core.config import McpSettings
from daleel.core.errors import NotFound
from daleel.db.models import Conversation, Customer, Lead
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.mcp_servers.auth import AgentTokenIssuer, AgentTokenVerifier
from daleel.services.leads import ProjectDirectory

CAIRO = ZoneInfo("Africa/Cairo")
MCP = McpSettings(service_secret=SecretStr("c" * 40))


def _service(db: Database) -> ConversationService:
    issuer = AgentTokenIssuer(MCP, FixedClock(datetime.now(UTC), CAIRO))
    return ConversationService(db, ProjectDirectory(db, "DALEEL"), issuer)


async def _customer(db: Database, n: int) -> uuid.UUID:
    async with UnitOfWork(db) as uow:
        c = Customer(full_name=f"عميل {n}", first_name=f"عميل{n}", phone_e164=f"+20109876540{n}",
                     email=f"k{n}@example.com", password_hash="x")
        uow.session.add(c)
        await uow.commit()
        return c.id


async def test_first_message_creates_a_conversation_whose_thread_is_its_id(seeded_db: Database) -> None:
    customer = await _customer(seeded_db, 1)
    turn = await _service(seeded_db).start_turn(customer, None)
    s = turn.session
    assert s.is_new and s.thread_id == str(s.conversation_id) and s.customer_id == customer
    async with seeded_db.session() as db:
        row = (await db.execute(select(Conversation.thread_id, Lead.customer_id)
                                .join(Lead).where(Conversation.id == s.conversation_id))).one()
    assert (row.thread_id, row.customer_id) == (s.thread_id, customer)


async def test_the_turn_token_names_this_customer_and_conversation(seeded_db: Database) -> None:
    customer = await _customer(seeded_db, 1)
    turn = await _service(seeded_db).start_turn(customer, None)
    access = await AgentTokenVerifier(MCP).verify_token(turn.token)
    assert access is not None
    assert (access.claims["sub"], access.claims["cid"]) == (str(customer), str(turn.session.conversation_id))
    assert turn.token not in repr(turn)                                   # never ends up in a log line


async def test_the_owner_reopens_the_same_conversation(seeded_db: Database) -> None:
    customer = await _customer(seeded_db, 1)
    service = _service(seeded_db)
    first = (await service.start_turn(customer, None)).session
    again = (await service.start_turn(customer, first.conversation_id)).session
    assert (again.conversation_id, again.thread_id, again.lead_id, again.is_new) == (
        first.conversation_id, first.thread_id, first.lead_id, False)


async def test_two_conversations_of_one_customer_share_the_lead_not_the_thread(seeded_db: Database) -> None:
    customer = await _customer(seeded_db, 1)
    service = _service(seeded_db)
    a, b = (await service.start_turn(customer, None)).session, (await service.start_turn(customer, None)).session
    assert a.lead_id == b.lead_id and a.thread_id != b.thread_id


@pytest.mark.parametrize("whose", ["another_customer", "made_up"])
async def test_anybody_elses_conversation_is_simply_not_found(seeded_db: Database, whose: str) -> None:
    owner, intruder = await _customer(seeded_db, 1), await _customer(seeded_db, 2)
    service = _service(seeded_db)
    target = ((await service.start_turn(owner, None)).session.conversation_id if whose == "another_customer"
              else uuid.uuid4())
    with pytest.raises(NotFound) as err:
        await service.start_turn(intruder, target)
    assert err.value.message_ar == "المحادثة دي مش موجودة."             # same answer: ids can't be probed


async def test_a_deleted_account_cannot_continue_or_start(seeded_db: Database) -> None:
    customer = await _customer(seeded_db, 1)
    service = _service(seeded_db)
    conversation = (await service.start_turn(customer, None)).session.conversation_id
    async with UnitOfWork(seeded_db) as uow:
        await uow.session.execute(update(Customer).where(Customer.id == customer)
                                  .values(deleted_at=datetime.now(UTC)))
        await uow.commit()
    with pytest.raises(NotFound):
        await service.start_turn(customer, conversation)
    with pytest.raises(NotFound):
        await service.start_turn(customer, None)
