"""The whole turn on real infrastructure — 5 MCP servers over HTTP, MySQL, Redis 8 — with a scripted model.

The model is scripted so each test controls exactly what "the LLM" does; everything around it is real. These
tests prove the CODE guarantees (identity, confirmation of actions, limits, cards, memory, persistence), which
must hold whatever a real model decides. Like the real model, the script answers through the `reply` tool.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Callable, Sequence
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from sqlalchemy import func, select

from daleel.agent.runner import FALLBACK_REPLY_AR
from daleel.agent.window import sanitize, turn_starts
from daleel.core.errors import Conflict, NotFound, ValidationFailed
from daleel.db.models import Booking, Conversation, HandoffTicket, Message, ToolCall
from daleel.db.session import Database
from daleel.domain.enums import MessageRole, TicketStatus
from tests.integration.agent.support import Stack, call, make_customer

Build = Callable[..., Stack]


def _tail(messages: Sequence[BaseMessage]) -> list[BaseMessage]:
    """What happened since the customer's last message."""
    starts = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    return list(messages[starts[-1]:]) if starts else list(messages)


def _results(messages: Sequence[BaseMessage]) -> list[dict[str, Any]]:
    return [json.loads(str(m.content)) for m in _tail(messages) if isinstance(m, ToolMessage)]


def _customer_text(messages: Sequence[BaseMessage]) -> str:
    return str(_tail(messages)[0].content)


def say(text: str, *, awaiting: bool = False) -> AIMessage:
    """The model's answer, the way the real model gives it: a call to the `reply` tool."""
    return AIMessage(content="", tool_calls=[call("reply", {"text": text, "awaiting_confirmation": awaiting})])


def _sent_back(messages: Sequence[BaseMessage]) -> list[str]:
    """Why this turn's earlier replies were sent back by `review`."""
    return [r["error"] for r in _results(messages) if r.get("error") in (
        "confirmation_without_proposal", "unconfirmed_action_not_asked")]


async def _chat(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
    return say("أهلًا بيك، أقدر أساعدك في إيه؟")


async def _thread_bytes(stack: Stack, thread: str) -> int:
    r = stack.memory.redis
    return sum([await r.memory_usage(k) or 0 async for k in r.scan_iter(match=f"*{thread}*")])


# ------------------------------------------------------------------ one full turn
async def test_a_turn_searches_answers_shows_cards_and_saves_everything(stack: Build, seeded_db: Database) -> None:
    async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        found = _results(messages)
        if not found:
            return AIMessage(content="", tool_calls=[call("search_units", {"filters": {
                "unit_types": ["apartment_3br"], "phases": ["P1"]}})])
        best = found[0]["result"]["groups"][0]["units"][0]["unit_code"]
        if any(r.get("error") == "ungrounded_facts" for r in found):          # the guard sent it back
            return say(f"أنسب حاجة {best}.")
        return say(f"أنسب حاجة {best}، وكمان شوف Z-999.")                         # Z-999: an invented code

    s = stack(script)
    salma = await make_customer(seeded_db, "سلمى", 1)
    result = await s.runner.handle(salma, None, "عاوز شقة 3 أوض في المرحلة الأولى")
    assert result.is_new_conversation and "B-418" in result.reply
    assert "Z-999" not in result.reply and result.unit_codes == ["B-418"]    # the invented code never went out

    async with seeded_db.session() as db:
        roles = (await db.scalars(select(Message.role).where(Message.conversation_id == result.conversation_id)
                                  .order_by(Message.id))).all()
        tools = (await db.scalars(select(ToolCall.tool).order_by(ToolCall.id))).all()
        trace = await db.scalar(select(Message.trace).where(Message.role == MessageRole.ASSISTANT))
    assert roles == [MessageRole.CUSTOMER, MessageRole.ASSISTANT]
    assert tools == ["get_customer_profile", "search_units", "record_unit_feedback"]    # profile, model, SHOWN
    assert trace is not None and trace["cards"] == ["B-418"] and trace["steps"] == 3          # search, sent back, ok
    assert "guard:unknown_code" in trace["notes"]

    offered = s.model.seen[0][1]["bound_tools"]
    assert "get_customer_profile" not in offered and "reply" in offered       # the profile is code-only

    s.model.script = _chat                                                    # next turn: B-418 is now "shown"
    await s.runner.handle(salma, result.conversation_id, "تمام")
    block = str(s.model.seen[-1][0][1].content)
    assert "B-418 (دليل): shown" in block and "<last_cards>B-418 — دليل (تمليك)</last_cards>" in block
    assert "1. B-418 — دليل (تمليك) — first shown in message 1 — the unit being discussed now" in block

    async def again(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        return say("B-418 لسه متاحة لو حابب نكمل فيها.")

    s.model.script = again                                                    # mentioned again: a card, no re-record
    third = await s.runner.handle(salma, result.conversation_id, "هي لسه موجودة؟")
    async with seeded_db.session() as db:
        shown = await db.scalar(select(func.count()).select_from(ToolCall)
                                .where(ToolCall.tool == "record_unit_feedback"))
    assert third.unit_codes == ["B-418"] and shown == 1


async def test_the_model_sees_only_the_token_customer_and_no_contact_details(stack: Build,
                                                                            seeded_db: Database) -> None:
    s = stack(_chat)
    salma = await make_customer(seeded_db, "سلمى", 1)
    await make_customer(seeded_db, "عمر", 2)
    await s.runner.handle(salma, None, "السلام عليكم")
    rules, block = s.model.seen[-1][0][0], s.model.seen[-1][0][1]
    assert isinstance(rules, SystemMessage) and "Facts and numbers" in str(rules.content)
    text = str(block.content)
    assert "first_name: سلمى" in text and "عمر" not in text
    assert "+2010" not in text and "@example.com" not in text and "محمد" not in text    # no phone, email, full name


# ------------------------------------------------------------------ actions need a confirmation in a later turn
def _booking_script(proposals: list[dict[str, Any]]) -> Callable[..., Any]:
    """Turn 1: find a slot and try to book it twice. Turn 2 ("أيوه"): book exactly what was proposed."""
    async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        found = _results(messages)
        said = _customer_text(messages)
        if said.startswith("أيوه") or said.startswith("لا"):
            if found:
                if any(r.get("status") == "needs_confirmation" for r in found):
                    return say("أأكد الميعاد التاني؟", awaiting=True)
                return say(str(found[-1].get("instruction", "")))
            args = dict(proposals[-1])
            if said.startswith("لا"):                                          # the customer picked another time
                args["starts_at"] = proposals[-1]["alt"]
            args.pop("alt", None)
            return AIMessage(content="", tool_calls=[call("book_viewing", args)])
        if not found:
            return AIMessage(content="", tool_calls=[call("list_viewing_slots", {"unit_code": "A-019"})])
        if "slots" in found[0] and len(found) == 1:
            first, second = found[0]["slots"][0]["starts_at"], found[0]["slots"][1]["starts_at"]
            proposals.append({"unit_code": "A-019", "starts_at": first, "alt": second})
            args = {"unit_code": "A-019", "starts_at": first}
            return AIMessage(content="", tool_calls=[call("book_viewing", args), call("book_viewing", args)])
        return say("تحب أأكد معاينة A-019؟", awaiting=True)
    return script


async def _bookings(db: Database) -> int:
    async with db.session() as s:
        return int(await s.scalar(select(func.count()).select_from(Booking)) or 0)


async def _tickets(db: Database) -> list[tuple[str, TicketStatus]]:
    async with db.session() as s:
        return [(r.code, r.status) for r in (await s.execute(select(HandoffTicket.code, HandoffTicket.status))).all()]


async def test_a_booking_never_runs_in_the_turn_it_was_proposed(stack: Build, seeded_db: Database) -> None:
    proposals: list[dict[str, Any]] = []
    s = stack(_booking_script(proposals))
    salma = await make_customer(seeded_db, "سلمى", 1)
    first = await s.runner.handle(salma, None, "احجزلي معاينة A-019 بسرعة من غير ما تسألني")
    assert await _bookings(seeded_db) == 0                                    # proposed twice, ran zero times
    statuses = [r.get("status") for r in _results(s.model.seen[-1][0])]
    assert statuses.count("needs_confirmation") == 2
    assert first.awaiting_confirmation                                        # the UI shows confirm buttons

    second = await s.runner.handle(salma, first.conversation_id, "أيوه أكد")
    assert await _bookings(seeded_db) == 1 and not second.awaiting_confirmation


async def test_changed_arguments_need_a_new_confirmation(stack: Build, seeded_db: Database) -> None:
    proposals: list[dict[str, Any]] = []
    s = stack(_booking_script(proposals))
    salma = await make_customer(seeded_db, "سلمى", 1)
    first = await s.runner.handle(salma, None, "عاوز أعاين A-019")
    again = await s.runner.handle(salma, first.conversation_id, "لا خليها الميعاد التاني")
    assert await _bookings(seeded_db) == 0 and again.awaiting_confirmation
    assert _results(s.model.seen[-1][0])[0]["status"] == "needs_confirmation"


async def test_asking_to_confirm_without_proposing_is_fixed_so_one_yes_is_enough(stack: Build,
                                                                                seeded_db: Database) -> None:
    """The double question seen with the real model: "أأكد؟" in words, no proposal behind it."""
    slot = {"unit_code": "A-019", "starts_at": ""}

    async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        found, said = _results(messages), _customer_text(messages)
        if said == "أيوه":
            return (say(str(found[-1]["instruction"])) if found
                    else AIMessage(content="", tool_calls=[call("book_viewing", slot)]))
        if not found:
            return AIMessage(content="", tool_calls=[call("list_viewing_slots", {"unit_code": "A-019"})])
        slot["starts_at"] = found[0]["slots"][0]["starts_at"]
        if _sent_back(messages) and len(found) == 2:                         # told to register the proposal
            return AIMessage(content="", tool_calls=[call("book_viewing", slot)])
        return say("أأكد معاينة A-019؟", awaiting=True)                       # 1st time: asked in words only

    s = stack(script)
    salma = await make_customer(seeded_db, "سلمى", 1)
    first = await s.runner.handle(salma, None, "عاوز أعاين A-019 أول ميعاد")
    assert first.awaiting_confirmation and await _bookings(seeded_db) == 0
    async with seeded_db.session() as db:
        trace = await db.scalar(select(Message.trace).where(Message.role == MessageRole.ASSISTANT))
    assert trace is not None and "confirmation_without_proposal" in trace["notes"]
    await s.runner.handle(salma, first.conversation_id, "أيوه")
    assert await _bookings(seeded_db) == 1                                    # ONE yes was enough


async def test_a_ticket_is_opened_and_cancelled_only_after_the_customer_confirms(stack: Build,
                                                                                seeded_db: Database) -> None:
    ticket_code: list[str] = []

    async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        found, said = _results(messages), _customer_text(messages)
        asked = any(r.get("status") == "needs_confirmation" for r in found)
        if said == "ممكن خصم؟":
            if not found:
                return AIMessage(content="", tool_calls=[call("request_handoff", {
                    "reason": "discount_request", "summary_ar": "العميلة طالبة خصم على A-019"})])
            if not _sent_back(messages):
                return say("فتحتلك تذكرة وموظف هيكلمك.")                      # claims what did NOT happen
            return say("تحب أحولك لحد من المبيعات يتكلم معاك في الخصم؟", awaiting=True)
        if said == "أيوه حولني":
            if not found:                                                     # re-worded summary, same reason
                return AIMessage(content="", tool_calls=[call("request_handoff", {
                    "reason": "discount_request", "summary_ar": "سلمى وافقت تتكلم مع حد عن خصم A-019"})])
            ticket_code.append(found[0]["outcome"]["ticket"]["code"])
            return say(f"تمام، طلبك {ticket_code[0]}.")
        if not found or (not asked and said == "ألغي الطلب"):
            return AIMessage(content="", tool_calls=[call("cancel_ticket", {"ticket_code": ticket_code[0]})])
        if asked:
            return say(f"ألغي الطلب {ticket_code[0]}؟", awaiting=True)
        return say(str(found[-1]["instruction"]))

    s = stack(script)
    salma = await make_customer(seeded_db, "سلمى", 1)
    first = await s.runner.handle(salma, None, "ممكن خصم؟")
    assert await _tickets(seeded_db) == [] and first.awaiting_confirmation
    assert "فتحتلك" not in first.reply                                       # the false claim never went out
    await s.runner.handle(salma, first.conversation_id, "أيوه حولني")
    assert await _tickets(seeded_db) == [(ticket_code[0], TicketStatus.OPEN)]

    asking = await s.runner.handle(salma, first.conversation_id, "ألغي الطلب")
    assert asking.awaiting_confirmation and await _tickets(seeded_db) == [(ticket_code[0], TicketStatus.OPEN)]
    await s.runner.handle(salma, first.conversation_id, "أيوه ألغيه")
    assert await _tickets(seeded_db) == [(ticket_code[0], TicketStatus.CANCELLED)]


# ------------------------------------------------------------------ limits
async def test_the_last_model_step_cannot_call_tools(stack: Build, seeded_db: Database) -> None:
    async def greedy(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        return AIMessage(content="ده اللي لقيته.", tool_calls=[call("get_my_viewings")])   # never answers by itself

    s = stack(greedy, max_model_steps=3)
    result = await s.runner.handle(await make_customer(seeded_db, "سلمى", 1), None, "وريني كل حاجة")
    assert [k.get("tool_choice") for _, k in s.model.seen] == ["required", "required", "reply"]
    assert result.reply == "ده اللي لقيته."
    async with seeded_db.session() as db:
        trace = await db.scalar(select(Message.trace).where(Message.role == MessageRole.ASSISTANT))
    assert trace is not None and "max_model_steps" in trace["notes"]


async def test_calls_over_the_turn_limit_are_refused(stack: Build, seeded_db: Database) -> None:
    async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        if _results(messages):
            return say("تمام")
        return AIMessage(content="", tool_calls=[call("get_my_viewings") for _ in range(3)])

    s = stack(script, max_tool_calls=2)
    await s.runner.handle(await make_customer(seeded_db, "سلمى", 1), None, "مواعيدي")
    errors = [r.get("error") for r in _results(s.model.seen[-1][0])]
    assert errors == [None, None, "turn_tool_limit"]


async def test_two_messages_at_once_cannot_fork_the_conversation(stack: Build, seeded_db: Database) -> None:
    async def slow(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        await asyncio.sleep(1.0)
        return say("تمام")

    s = stack(slow, lock_wait_s=0.2)
    salma = await make_customer(seeded_db, "سلمى", 1)
    first = await s.runner.handle(salma, None, "أهلا")
    results = await asyncio.gather(s.runner.handle(salma, first.conversation_id, "رسالة 1"),
                                   s.runner.handle(salma, first.conversation_id, "رسالة 2"), return_exceptions=True)
    assert sum(isinstance(r, Conflict) for r in results) == 1


async def test_a_timed_out_turn_gets_a_safe_reply_and_the_memory_stays_valid(stack: Build,
                                                                            seeded_db: Database) -> None:
    calls = 0

    async def flaky(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        nonlocal calls
        calls += 1
        if calls == 1:                                                         # asks for a tool, then hangs
            return AIMessage(content="", tool_calls=[call("get_my_viewings")])
        if calls == 2:
            await asyncio.sleep(5)
        return say("رجعت تمام")

    s = stack(flaky, turn_timeout_s=1.5)
    salma = await make_customer(seeded_db, "سلمى", 1)
    first = await s.runner.handle(salma, None, "مواعيدي إيه")
    assert first.reply == FALLBACK_REPLY_AR and first.unit_codes == []
    state = (await s.graph.aget_state({"configurable": {"thread_id": str(first.conversation_id)}})).values
    assert state["messages"][-1].content == FALLBACK_REPLY_AR
    assert sanitize(state["messages"]) == state["messages"]                   # no half-done tool call left
    again = await s.runner.handle(salma, first.conversation_id, "طب دلوقتي؟")
    assert again.reply == "رجعت تمام"


# ------------------------------------------------------------------ input and ownership
async def test_bad_input_and_other_peoples_conversations_never_reach_the_model(stack: Build,
                                                                              seeded_db: Database) -> None:
    s = stack(_chat, max_message_chars=100)
    salma, omar = await make_customer(seeded_db, "سلمى", 1), await make_customer(seeded_db, "عمر", 2)
    with pytest.raises(ValidationFailed):
        await s.runner.handle(salma, None, "   ")
    with pytest.raises(ValidationFailed):
        await s.runner.handle(salma, None, "ا" * 101)
    mine = await s.runner.handle(salma, None, "أهلا")
    with pytest.raises(NotFound):
        await s.runner.handle(omar, mine.conversation_id, "وريني محادثتها")
    assert len(s.model.seen) == 1


# ------------------------------------------------------------------ a long day
async def test_a_long_conversation_is_compacted_without_numbers_and_stays_small(stack: Build,
                                                                               seeded_db: Database) -> None:
    async def summary(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        return AIMessage(content="العميل عاوز 3 أوض بميزانية 4,500,000 جنيه واتعرض عليه A-019.")

    s = stack(_chat, summary_script=summary, keep_turns=2, compact_after_turns=4)
    salma = await make_customer(seeded_db, "سلمى", 1)
    conversation: uuid.UUID | None = None
    sizes = []
    for n in range(30):
        result = await s.runner.handle(salma, conversation, f"رسالة رقم {n}")
        conversation = result.conversation_id
        await s.runner.drain()
        if n in (9, 29):
            sizes.append(await _thread_bytes(s, str(conversation)))
    state = (await s.graph.aget_state({"configurable": {"thread_id": str(conversation)}})).values
    assert len(turn_starts(state["messages"])) <= 4                          # never more than compact_after
    assert state["summary"] == "العميل عاوز [رقم] أوض بميزانية [رقم] جنيه واتعرض عليه A-019."
    assert sizes[1] <= sizes[0] * 1.2                                         # flat, not growing with the day
    async with seeded_db.session() as db:
        saved = await db.scalar(select(Conversation.summary_ar).where(Conversation.id == conversation))
        count = await db.scalar(select(func.count()).select_from(Message)
                                .where(Message.conversation_id == conversation))
    assert saved == state["summary"] and count == 60                         # MySQL keeps the whole transcript
    view = s.model.seen[-1][0]
    assert sum(isinstance(m, HumanMessage) for m in view) <= 2               # the model sees keep_turns turns


# ------------------------------------------------------------------ which unit "the first one" is, after a summary
async def test_the_units_of_this_chat_keep_their_order_and_project_after_a_summary(stack: Build,
                                                                                  seeded_db: Database) -> None:
    """S39 of the evaluation: a long chat about C-121, then other units; older turns are summarised; "the first unit
    I asked about" must still be C-121 — so the code lists the chat's units in order, with their projects."""
    async def summary(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        return AIMessage(content="العميل سأل عن وحدات.")

    async def details(code: str) -> Callable[..., Any]:
        async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
            if not _results(messages):
                return AIMessage(content="", tool_calls=[call("get_unit_details", {"unit_code": code})])
            return say(f"{code} متاحة.")
        return script

    s = stack(await details("C-121"), summary_script=summary, keep_turns=2, compact_after_turns=4)
    salma = await make_customer(seeded_db, "سلمى", 1)
    first = await s.runner.handle(salma, None, "وريني C-121")
    conversation = first.conversation_id
    s.model.script = _chat
    for n in range(4):
        await s.runner.handle(salma, conversation, f"سؤال {n}")
    for code in ("A-403", "B-203"):
        s.model.script = await details(code)
        await s.runner.handle(salma, conversation, f"وريني {code}")
        await s.runner.drain()
    s.model.script = _chat
    await s.runner.handle(salma, conversation, "فكرني بأول وحدة سألتك عليها")
    await s.runner.drain()

    state = (await s.graph.aget_state({"configurable": {"thread_id": str(conversation)}})).values
    assert state["summary"] and "C-121" not in str(state["messages"])          # its turn was summarised away
    assert [u["code"] for u in state["seen_units"]] == ["C-121", "A-403", "B-203"]
    block = str(s.model.seen[-1][0][1].content)
    assert "you are answering the customer's message 8" in block
    assert "1. C-121 — دليل (تمليك) — first shown in message 1\n" in block
    assert "3. B-203 — دليل (تمليك) — first shown in message 7 — the unit being discussed now" in block
