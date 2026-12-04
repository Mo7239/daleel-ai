"""The turn as the chat screen sees it (batch 2-a): status lines from the real steps, then the reply with its quick
replies — on real infrastructure with a scripted model, like test_runner.py."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Sequence
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from sqlalchemy import select

from daleel.agent.runner import TurnResult
from daleel.agent.status import Status
from daleel.db.models import Message
from daleel.db.session import Database
from daleel.domain.enums import MessageRole
from tests.integration.agent.support import Stack, call, make_customer

Build = Callable[..., Stack]


def _results(messages: Sequence[BaseMessage]) -> list[dict[str, Any]]:
    starts = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    tail = messages[starts[-1]:] if starts else messages
    return [json.loads(str(m.content)) for m in tail if isinstance(m, ToolMessage)]


def reply(text: str, suggestions: list[str], *, awaiting: bool = False) -> AIMessage:
    return AIMessage(content="", tool_calls=[call("reply", {"text": text, "awaiting_confirmation": awaiting,
                                                             "suggestions": suggestions})])


def search_then(answer: Callable[[str, list[dict[str, Any]]], AIMessage]) -> Callable[..., Any]:
    async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        found = _results(messages)
        if not found:
            return AIMessage(content="", tool_calls=[call("search_units", {"filters": {
                "unit_types": ["apartment_3br"], "phases": ["P1"]}})])
        best = found[0]["result"]["groups"][0]["units"][0]["unit_code"]
        return answer(best, found)
    return script


async def test_the_stream_says_what_is_happening_then_gives_the_reply(stack: Build, seeded_db: Database) -> None:
    s = stack(search_then(lambda best, _: reply(f"أنسب حاجة {best}.", ["ورّيني خطط السداد", "احجزلي معاينة"])))
    salma = await make_customer(seeded_db, "سلمى", 1)
    events = [e async for e in s.runner.stream(salma, None, "عاوز شقة 3 أوض في المرحلة الأولى")]

    statuses = [e.text for e in events if isinstance(e, Status)]
    assert statuses == ["ثواني بس…", "بدوّرلك على وحدات تناسبك…", "بكتبلك الرد…"]
    result = events[-1]
    assert isinstance(result, TurnResult) and sum(isinstance(e, TurnResult) for e in events) == 1
    assert result.unit_codes == ["B-418"] and result.suggestions == ["ورّيني خطط السداد", "احجزلي معاينة"]
    async with seeded_db.session() as db:
        saved = await db.get(Message, result.message_id)
    assert saved is not None and saved.role is MessageRole.ASSISTANT and saved.content == result.reply
    assert saved.trace is not None and saved.trace["suggestions"] == result.suggestions
    assert saved.trace["status"] == ["started", "search_units", "writing"]


async def test_a_suggestion_with_an_invented_figure_is_sent_back(stack: Build, seeded_db: Database) -> None:
    def answer(best: str, found: list[dict[str, Any]]) -> AIMessage:
        if any(r.get("error") == "ungrounded_facts" for r in found):          # the guard sent it back
            return reply(f"أنسب حاجة {best}.", ["ورّيني خطط السداد"])
        return reply(f"أنسب حاجة {best}.", ["عايزها بـ 3,100,000"])            # a price no tool gave

    s = stack(search_then(answer))
    salma = await make_customer(seeded_db, "سلمى", 1)
    events = [e async for e in s.runner.stream(salma, None, "عاوز شقة 3 أوض في المرحلة الأولى")]
    assert "بتأكد من كل رقم قبل ما أبعتهولك…" in [e.text for e in events if isinstance(e, Status)]
    result = events[-1]
    assert isinstance(result, TurnResult) and result.suggestions == ["ورّيني خطط السداد"]


async def test_no_suggestions_while_asking_to_confirm(stack: Build, seeded_db: Database) -> None:
    async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        if not _results(messages):
            return AIMessage(content="", tool_calls=[call("request_handoff", {
                "reason": "human_requested", "summary_ar": "العميلة عاوزة تكلم مندوب مبيعات"})])
        return reply("هخلي حد من فريق المبيعات يكلمك. أأكد؟", ["أيوه أكد", "لأ شكرًا"], awaiting=True)

    s = stack(script)
    salma = await make_customer(seeded_db, "سلمى", 1)
    result = await s.runner.handle(salma, None, "عاوزة أكلم حد من المبيعات")
    assert result.awaiting_confirmation and result.suggestions == []             # the app shows confirm buttons


async def test_closing_the_page_does_not_stop_the_turn(stack: Build, seeded_db: Database) -> None:
    gate = asyncio.Event()

    async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        await gate.wait()                                                        # the model is still thinking...
        return reply("أهلًا بيك يا سلمى، بتدوري على إيه؟", [])

    s = stack(script)
    salma = await make_customer(seeded_db, "سلمى", 1)
    stream = s.runner.stream(salma, None, "أهلًا")
    first = await anext(stream)
    assert isinstance(first, Status)
    await stream.aclose()                                                        # ...and the customer left
    gate.set()
    assert await s.runner.drain(timeout_s=10)
    async with seeded_db.session() as db:
        saved = (await db.scalars(select(Message).where(Message.role == MessageRole.ASSISTANT))).all()
    assert [m.content for m in saved] == ["أهلًا بيك يا سلمى، بتدوري على إيه؟"]  # finished and saved anyway