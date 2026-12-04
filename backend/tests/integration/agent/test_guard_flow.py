"""The reply guard inside a real turn: an unsourced figure is sent back to the model with what to fix, and a reply
that keeps one is never sent — the customer gets a safe reply without figures, and the trace says why."""
from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from sqlalchemy import select

from daleel.agent.graph import GUARD_FALLBACK_AR
from daleel.db.models import Message
from daleel.db.session import Database
from daleel.domain.enums import MessageRole
from tests.integration.agent.support import Stack, call, make_customer

Build = Callable[..., Stack]


def _results(messages: Sequence[BaseMessage]) -> list[dict[str, Any]]:
    """Tool results since the customer's last message."""
    start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    return [json.loads(str(m.content)) for m in messages[start:] if isinstance(m, ToolMessage)]


def _say(text: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[call("reply", {"text": text, "awaiting_confirmation": False})])


async def _trace(db: Database) -> dict[str, Any]:
    async with db.session() as s:
        trace = await s.scalar(select(Message.trace).where(Message.role == MessageRole.ASSISTANT)
                               .order_by(Message.id.desc()).limit(1))
    assert isinstance(trace, dict)
    return trace


def _price_script(*, learns: bool) -> Callable[..., Any]:
    """Asks for A-019's price, then answers with an invented figure; fixes it when told — or never does."""
    async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        found = _results(messages)
        if not found:
            return AIMessage(content="", tool_calls=[call("get_unit_price", {"unit_code": "A-019"})])
        told = [r for r in found if r.get("error") == "ungrounded_facts"]
        if told and learns:
            price = f"{found[0]['quote']['price_egp']:,}"
            return _say(f"سعر A-019 الرسمي {price} جنيه.")
        return _say("سعر A-019 بعد الخصم الخاص 8,500,000 جنيه بس.")           # no tool gave 8,500,000

    return script


async def test_an_unsourced_figure_is_sent_back_and_the_fixed_reply_goes_out(stack: Build,
                                                                           seeded_db: Database) -> None:
    s = stack(_price_script(learns=True))
    result = await s.runner.handle(await make_customer(seeded_db, "سلمى", 1), None, "سعر A-019 كام؟")
    assert "9,125,000" in result.reply and "8,500,000" not in result.reply
    told = [r for r in _results(s.model.seen[-1][0]) if r.get("error") == "ungrounded_facts"]
    assert len(told) == 1 and "8,500,000" in told[0]["detail"]                # the model was told WHICH figure
    trace = await _trace(seeded_db)
    assert "guard:ungrounded_number" in trace["notes"] and "guard_blocked" not in trace["notes"]


async def test_a_reply_that_keeps_an_unsourced_figure_is_never_sent(stack: Build, seeded_db: Database) -> None:
    s = stack(_price_script(learns=False))
    result = await s.runner.handle(await make_customer(seeded_db, "سلمى", 1), None, "سعر A-019 كام؟")
    assert result.reply == GUARD_FALLBACK_AR and result.unit_codes == []
    trace = await _trace(seeded_db)
    assert trace["notes"].count("reply_sent_back") == 2 and "guard_blocked" in trace["notes"]
    state = (await s.graph.aget_state({"configurable": {"thread_id": str(result.conversation_id)}})).values
    assert state["messages"][-1].content == GUARD_FALLBACK_AR                 # the memory holds the safe reply
