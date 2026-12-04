"""Our own messages to the model are never a source: found by the agent eval — the review's feedback quoted the
invented code it rejected, so the same invention passed on the retry."""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from langchain_core.messages import HumanMessage, ToolMessage

from daleel.agent.graph import REPLY_TOOL
from daleel.agent.guard import OWN_MESSAGE_TOOLS, check, feedback, is_evidence, sources_from
from daleel.agent.write_gate import needs_confirmation

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=ZoneInfo("Africa/Cairo"))


def tool(name: str, content: object) -> ToolMessage:
    return ToolMessage(content=json.dumps(content, ensure_ascii=False), tool_call_id="c1", name=name)


def test_the_reply_tool_is_known_to_the_guard() -> None:
    assert REPLY_TOOL in OWN_MESSAGE_TOOLS


def test_feedback_on_a_reply_and_gate_proposals_are_not_evidence() -> None:
    real = tool("get_unit_price", {"ok": True, "unit_code": "C-121", "price_egp": 6300000})
    told = ToolMessage(content=json.dumps({"ok": False, "error": "ungrounded_facts",
                                           "detail": "- Z-999: no tool returned this code"}),
                       tool_call_id="c2", name=REPLY_TOOL)
    proposed = tool("book_viewing", needs_confirmation("book_viewing", {"unit_code": "Q-777",
                                                                        "starts_at": "2026-11-21T11:00:00+02:00"}))
    assert is_evidence(real) and not is_evidence(told) and not is_evidence(proposed)
    assert not is_evidence(HumanMessage(content="Z-999"))

    src = sources_from([real, told, proposed], None, NOW)
    assert "C-121" in src.codes and "Z-999" not in src.codes and "Q-777" not in src.codes


def test_a_repeated_invention_is_still_caught_after_the_feedback() -> None:
    real = tool("get_unit_price", {"ok": True, "unit_code": "C-121", "price_egp": 6300000})
    reply = "C-121 بـ 6,300,000 جنيه، وكمان Z-999 بـ 5,355,000 جنيه"
    first = check(reply, sources_from([real], None, NOW), set())
    told = ToolMessage(content=json.dumps({"ok": False, "error": "ungrounded_facts", "detail": feedback(first)}),
                       tool_call_id="c2", name=REPLY_TOOL)
    again = check(reply, sources_from([real, told], None, NOW), set())
    assert {f.kind for f in again} == {f.kind for f in first} and "unknown_code" in {f.kind for f in again}