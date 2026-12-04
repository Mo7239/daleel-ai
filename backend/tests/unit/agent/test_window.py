"""What the model sees: cut only at a customer message, old tool results stubbed, crash leftovers removed."""
from __future__ import annotations

import json
import random

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from daleel.agent.window import compaction_split, model_view, sanitize, stub, transcript, turn_starts


def _turn(n: int, calls: int) -> list[BaseMessage]:
    """One turn: customer text, `calls` tool calls with their results, then the reply."""
    msgs: list[BaseMessage] = [HumanMessage(content=f"رسالة {n}", id=f"h{n}")]
    if calls:
        ids = [f"c{n}-{i}" for i in range(calls)]
        msgs.append(AIMessage(content="", id=f"a{n}", tool_calls=[
            {"id": i, "name": "search_units", "args": {}} for i in ids]))
        msgs += [ToolMessage(content=json.dumps({"result": {"units": [{"unit_code": f"A-{n % 900 + 100}",
                                                                       "price_egp": 5_000_000}]}}),
                             tool_call_id=i, name="search_units", id=f"t{i}") for i in ids]
    msgs.append(AIMessage(content=f"رد {n}", id=f"r{n}"))
    return msgs


def _valid(view: list[BaseMessage]) -> bool:
    """OpenAI's rule: tool results answer the tool calls of the AI message right before them, all of them."""
    open_ids: set[str] = set()
    for m in view:
        if isinstance(m, ToolMessage):
            if m.tool_call_id not in open_ids:
                return False
            open_ids.discard(m.tool_call_id)
            continue
        if open_ids:
            return False
        if isinstance(m, AIMessage):
            open_ids = {c["id"] or "" for c in m.tool_calls}
    return not open_ids


def test_the_view_is_always_valid_over_a_long_day() -> None:
    rng = random.Random(3)
    history: list[BaseMessage] = []
    for n in range(300):
        history += _turn(n, rng.choice([0, 0, 1, 2, 3]))
        view = model_view(history, keep_turns=8)
        assert _valid(view)
        assert isinstance(view[0], HumanMessage)                                 # starts at a customer message
        assert len(turn_starts(view)) == min(n + 1, 8)


def test_only_the_current_and_previous_turn_keep_full_tool_results() -> None:
    history = _turn(1, 1) + _turn(2, 1) + _turn(3, 1)
    tools = [m for m in model_view(history, keep_turns=8) if isinstance(m, ToolMessage)]
    assert str(tools[0].content).startswith("[earlier search_units result → A-101")   # turn 1: stub, codes kept
    assert "5000000" not in str(tools[0].content)                               # its numbers are gone
    assert "5000000" in str(tools[1].content) and "5000000" in str(tools[2].content)


def test_a_crashed_turn_is_dropped_from_the_view() -> None:
    crashed = AIMessage(content="", id="a2", tool_calls=[{"id": "x", "name": "get_my_viewings", "args": {}}])
    history = [*_turn(1, 1), HumanMessage(content="رسالة 2", id="h2"), crashed]
    view = model_view(history, keep_turns=8)
    assert _valid(view) and view[-1].id == "h2"                                 # the unanswered call is gone
    assert sanitize([ToolMessage(content="{}", tool_call_id="orphan")]) == []


def test_stub_keeps_tool_name_and_codes_only() -> None:
    message = ToolMessage(content=json.dumps({"booking": {"code": "B-4K9Q2M", "unit_code": "A-019"}}),
                          tool_call_id="c", name="book_viewing", id="t")
    s = stub(message)
    assert (s.tool_call_id, s.id, s.name) == ("c", "t", "book_viewing")
    assert "A-019" in str(s.content) and "B-4K9Q2M" in str(s.content)


def test_compaction_removes_whole_turns_only_after_the_threshold() -> None:
    history: list[BaseMessage] = []
    for n in range(12):
        history += _turn(n, 2)
    assert compaction_split(history, keep_turns=8, compact_after=12) == []
    history += _turn(12, 1)
    drop = compaction_split(history, keep_turns=8, compact_after=12)
    assert len(turn_starts(drop)) == 5 and drop[-1].id == "r4"                  # turns 0-4 out, whole turns
    assert _valid(history[len(drop):])


def test_the_summariser_never_sees_tool_results() -> None:
    text = transcript(_turn(1, 1))
    assert "العميل: رسالة 1" in text and "(استخدم search_units)" in text and "5000000" not in text
