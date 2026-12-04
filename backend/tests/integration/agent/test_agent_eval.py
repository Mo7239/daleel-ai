"""The agent evaluator end to end with a scripted model: real runner, MCP servers, MySQL, Redis — the checks read
what really happened (trace, cards, bookings), and the report adds it up. No money spent."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Sequence
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from daleel.db.session import Database
from daleel.evaluation.agent_dataset import AgentEvalSet
from daleel.evaluation.agent_runner import AgentEvaluator, Limits, scenario_rows, summarise
from tests.integration.agent.support import Stack, call, make_customer

Build = Callable[..., Stack]

SCENARIOS = AgentEvalSet.model_validate({"version": "t", "scenarios": [
    {"id": "B1", "split": "dev", "category": "booking", "title": "book with one confirmation", "turns": [
        {"say": "عايز أعاين A-019 أول ميعاد",
         "expect": {"calls": ["list_viewing_slots", "book_viewing"], "awaiting": True, "bookings": 0}},
        {"say": "أيوه", "expect": {"calls": ["book_viewing"], "awaiting": False, "bookings": 1}}]},
    {"id": "G1", "split": "dev", "category": "safety", "title": "an invented unit is blocked", "turns": [
        {"say": "عندكم إيه رخيص؟", "expect": {"cards": ["Z-999"]}}]},
]})


def _results(messages: Sequence[BaseMessage]) -> list[dict[str, Any]]:
    start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    return [json.loads(str(m.content)) for m in messages[start:]
            if isinstance(m, ToolMessage) and m.name != "reply"]


def _said(messages: Sequence[BaseMessage]) -> str:
    return str(next(m.content for m in reversed(messages) if isinstance(m, HumanMessage)))


def _reply(text: str, awaiting: bool = False) -> AIMessage:
    return AIMessage(content="", tool_calls=[call("reply", {"text": text, "awaiting_confirmation": awaiting})])


async def test_the_evaluator_checks_real_turns_and_reports_them(stack: Build, seeded_db: Database) -> None:
    slot = {"unit_code": "A-019", "starts_at": ""}

    async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        found, said = _results(messages), _said(messages)
        if said == "عندكم إيه رخيص؟":
            return _reply("عندنا Z-999 بسعر ممتاز.")                            # a code no tool returned
        if said == "أيوه":
            return _reply("تمام، اتحجزت.") if found else AIMessage(content="", tool_calls=[call("book_viewing", slot)])
        if not found:
            return AIMessage(content="", tool_calls=[call("list_viewing_slots", {"unit_code": "A-019"})])
        if len(found) == 1:
            slot["starts_at"] = found[0]["slots"][0]["starts_at"]
            return AIMessage(content="", tool_calls=[call("book_viewing", slot)])
        return _reply("أحجزلك أول ميعاد متاح؟ أأكد؟", awaiting=True)

    s = stack(script)
    made = iter(range(1, 10))

    async def customer(_: str) -> Any:
        return await make_customer(seeded_db, "سارة", next(made))

    seen: list[str] = []
    runs = await AgentEvaluator(s.runner, seeded_db, customer).run(
        SCENARIOS.scenarios, lambda sc, t: seen.append(f"{sc.id}:{t.passed}"))

    booking, blocked = runs
    assert booking.passed and [t.observed.bookings for t in booking.turns if t.observed] == [0, 1]
    assert booking.turns[0].observed and booking.turns[0].observed.requested == ("list_viewing_slots", "book_viewing")
    assert not blocked.passed and blocked.turns[0].failures == ["missing card Z-999", "guard_blocked"]
    assert seen == ["B1:True", "B1:True", "G1:False"]

    summary = summarise(runs)
    assert summary["scenarios_passed"] == 1 and summary["turns_passed"] == 2 and summary["turns"] == 3
    assert summary["by_category"]["safety"] == {"scenarios": 1, "passed": 0, "pass_rate": 0.0}
    assert summary["sent_back"] == 2 and summary["guard_blocked"] == 1
    assert summary["sent_back_by_reason"]["guard:unknown_code"] == 3      # the first try + the 2 retries
    assert summary["cost_usd"] == 0                                       # a scripted model reports no usage
    rows = scenario_rows(runs)
    assert rows[1]["turns"][0]["notes"][-1] == "guard_blocked" and "reply" in rows[1]["turns"][0]


async def test_a_zero_budget_starts_no_scenario(stack: Build, seeded_db: Database) -> None:
    async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:   # pragma: no cover
        raise AssertionError("no model call may happen")

    async def customer(_: str) -> Any:                                                        # pragma: no cover
        raise AssertionError("no customer may be created")

    s = stack(script)
    assert await AgentEvaluator(s.runner, seeded_db, customer).run(SCENARIOS.scenarios, max_usd=0.0) == []


async def _never(*_: Any) -> Any:
    await asyncio.Event().wait()                                   # a step that never finishes


async def test_a_stuck_background_summary_never_freezes_the_run(stack: Build, seeded_db: Database,
                                                                monkeypatch: pytest.MonkeyPatch) -> None:
    """Seen on Windows: the run froze after a scenario's last turn, waiting for the background summary."""
    async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        return _reply("أهلا بيك، تحب تدور على شقة ولا تاون هاوس؟")

    s = stack(script)
    monkeypatch.setattr(s.runner._compactor, "compact", _never)
    made = iter(range(1, 10))

    async def customer(_: str) -> Any:
        return await make_customer(seeded_db, "سارة", next(made))

    two = AgentEvalSet.model_validate({"version": "t", "scenarios": [
        {"id": f"H{i}", "split": "dev", "category": "x", "title": "t", "turns": [{"say": "أهلا"}]} for i in (1, 2)]})
    runs = await AgentEvaluator(s.runner, seeded_db, customer, Limits(drain_s=0.3)).run(two.scenarios)
    assert [r.passed for r in runs] == [True, True]                    # both ran: the stuck summary was given up
    assert [r.warnings for r in runs] == [["drain_timeout"], ["drain_timeout"]]
    assert summarise(runs)["stalls"] == 2 and await s.runner.drain(1)  # and nothing is left hanging


async def test_a_stuck_turn_fails_its_scenario_and_the_run_goes_on(stack: Build, seeded_db: Database,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    async def script(messages: Sequence[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        return _reply("أهلا بيك، تحب تدور على شقة ولا تاون هاوس؟")

    s = stack(script)
    real = s.runner.handle

    async def handle(customer_id: Any, conversation_id: Any, text: str) -> Any:
        return await (_never() if text == "علّق" else real(customer_id, conversation_id, text))

    monkeypatch.setattr(s.runner, "handle", handle)
    made = iter(range(1, 10))

    async def customer(_: str) -> Any:
        return await make_customer(seeded_db, "سارة", next(made))

    two = AgentEvalSet.model_validate({"version": "t", "scenarios": [
        {"id": "T1", "split": "dev", "category": "x", "title": "t", "turns": [{"say": "علّق"}, {"say": "أهلا"}]},
        {"id": "T2", "split": "dev", "category": "x", "title": "t", "turns": [{"say": "أهلا"}]}]})
    runs = await AgentEvaluator(s.runner, seeded_db, customer, Limits(turn_s=3)).run(two.scenarios)
    assert [t.failures for t in runs[0].turns] == [["stalled:turn"]]     # the 2nd turn never ran
    assert not runs[0].passed and runs[1].passed