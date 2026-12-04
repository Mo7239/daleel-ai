"""Tickets through the whole turn, as seen with the real model: a second request for the same reason while a
ticket is open gets THAT ticket back — no new proposal, no question for the customer."""
from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from sqlalchemy import select

from daleel.db.models import HandoffTicket, Message
from daleel.db.session import Database
from daleel.domain.enums import TicketStatus
from tests.integration.agent.support import Stack, call, make_customer

Build = Callable[..., Stack]


def _results(messages: Sequence[BaseMessage]) -> list[dict[str, Any]]:
    """Tool results since the customer's last message."""
    start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    return [json.loads(str(m.content)) for m in messages[start:] if isinstance(m, ToolMessage)]


def _say(text: str, *, awaiting: bool = False) -> AIMessage:
    return AIMessage(content="", tool_calls=[call("reply", {"text": text, "awaiting_confirmation": awaiting})])


async def _tickets(db: Database) -> list[tuple[str, TicketStatus]]:
    async with db.session() as s:
        return [(r.code, r.status) for r in (await s.execute(select(HandoffTicket.code, HandoffTicket.status))).all()]


async def test_a_ticket_already_open_for_that_reason_is_returned_without_asking_again(stack: Build,
                                                                                    seeded_db: Database) -> None:
    async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        found = _results(messages)
        if not found:                                              # every turn: the model asks for a discount ticket
            return AIMessage(content="", tool_calls=[call("request_handoff", {
                "reason": "discount_request", "summary_ar": "العميلة عاوزة خصم إضافي على A-019"})])
        if found[0].get("status") == "needs_confirmation":
            return _say("تحب أحولك لحد من المبيعات؟", awaiting=True)
        if found[0].get("status") == "already_open":
            return _say(f"طلبك {found[0]['ticket']['code']} مفتوح بالفعل.")
        return _say(f"تمام، طلبك {found[0]['outcome']['ticket']['code']}.")

    s = stack(script)
    salma = await make_customer(seeded_db, "سلمى", 1)
    first = await s.runner.handle(salma, None, "ممكن خصم؟")
    await s.runner.handle(salma, first.conversation_id, "أيوه")
    [(code, _)] = await _tickets(seeded_db)

    again = await s.runner.handle(salma, first.conversation_id, "طب والخصم التاني؟")
    assert code in again.reply and not again.awaiting_confirmation            # no question, no new proposal
    assert await _tickets(seeded_db) == [(code, TicketStatus.OPEN)]
    async with seeded_db.session() as db:
        trace = await db.scalar(select(Message.trace).order_by(Message.id.desc()).limit(1))
    assert trace is not None and "ticket_already_open" in trace["notes"]
