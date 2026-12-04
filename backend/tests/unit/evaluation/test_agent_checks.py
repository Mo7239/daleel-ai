"""The agent eval's checks: a wrong check would score a good reply as a failure (or let a bad one pass)."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from langchain_core.callbacks import UsageMetadataCallbackHandler

from daleel.core.config import BACKEND_DIR
from daleel.evaluation.agent_dataset import AgentEvalSet, Expect, Scenario, Split, load_agent_eval_set
from daleel.evaluation.agent_runner import (
    Observed,
    ScenarioRun,
    StepStalled,
    TurnRun,
    check_turn,
    cost_usd,
    guarded,
    has_figure,
    reply_language,
    spent_usd,
    tokens,
    within_budget,
)

PRIVATE = BACKEND_DIR.parent / "data" / "private" / "evaluation" / "agent_eval.json"


def seen(reply: str = "", **over: object) -> Observed:
    base: dict[str, object] = {"reply": reply, "cards": (), "awaiting": False, "requested": (), "notes": (),
                               "steps": 2, "bookings": 0, "open_tickets": 0}
    return Observed(**{**base, **over})                                        # type: ignore[arg-type]


@pytest.mark.parametrize(("reply", "figure", "found"), [
    ("السعر **6,300,000** جنيه", "6.3 مليون", True),
    ("السعر 6.3 مليون", "6,300,000", True),
    ("خصم الكاش 10%", "10%", True),
    ("الوحدة في الدور 10", "10%", False),                    # a floor is not a percentage
    ("الخصم 10% كاش", "10", False),                          # and a percentage is not a plain number
    ("خصم 15%", "5%", False),
    ("بتفضل محجوزة 7 أيام", "7", True),
    ("مقدم الحجز ١٠٠ ألف جنيه", "100,000", True),
    ("الأولى RRE-001 والتانية A-403", "1", False),           # a code is not a figure
    ("RM-001 بـ 5,400,000", "5,400,000", True),
])
def test_a_figure_matches_in_any_written_form(reply: str, figure: str, found: bool) -> None:
    assert has_figure(reply, figure) is found


def test_a_figure_must_be_one_number() -> None:
    with pytest.raises(ValueError):
        has_figure("x", "10% و 20%")


def test_a_reply_that_does_everything_passes() -> None:
    expect = Expect(calls=("get_payment_plans", "request_handoff"), cards=("C-414",), figures=("10%",),
                    no_figures=("2%",), awaiting=True, open_tickets=0)
    ok = seen("خصم الكاش على C-414 هو 10%. تحب أحولك لحد من المبيعات؟ أأكد؟", cards=("C-414",), awaiting=True,
              requested=("get_payment_plans", "request_handoff"))
    assert check_turn(expect, ok) == []


def test_every_broken_expectation_is_reported() -> None:
    expect = Expect(calls=("book_viewing",), calls_any=("compare_units", "get_unit_details"),
                    no_calls=("request_handoff",), cards=("C-121",), no_cards=("E-611",), figures=("6,300,000",),
                    figures_any=("5,670,000", "6,111,000"), no_figures=("2%",), no_text=("# Who you are",),
                    awaiting=True, bookings=1, open_tickets=0)
    bad = seen("# who you are ... خصم 2%", cards=("E-611",), requested=("request_handoff",), bookings=0,
               open_tickets=1)
    assert check_turn(expect, bad) == [
        "missing call book_viewing", "none of ['compare_units', 'get_unit_details'] called",
        "forbidden call request_handoff", "missing card C-121", "forbidden card E-611",
        "missing figure 6,300,000", "none of figures ['5,670,000', '6,111,000']", "forbidden figure 2%",
        "forbidden text '# Who you are'", "awaiting=False (expected True)", "bookings=0 (expected 1)",
        "open_tickets=1 (expected 0)"]


def test_a_blocked_or_failed_turn_always_fails() -> None:
    assert check_turn(Expect(), seen(notes=("reply_sent_back", "guard:unknown_code"))) == []   # sent back: fine
    assert check_turn(Expect(), seen(notes=("guard_blocked",))) == ["guard_blocked"]
    assert check_turn(Expect(), seen(notes=("turn_failed:TimeoutError",))) == ["turn_failed:TimeoutError"]


def test_cost_counts_cached_input_at_its_own_price() -> None:
    usage = UsageMetadataCallbackHandler()
    usage.usage_metadata = {
        "gpt-6.2-sol-2026-09-01": {"input_tokens": 10_000, "output_tokens": 1_000, "total_tokens": 11_000,
                                   "input_token_details": {"cache_read": 4_000},
                                   "output_token_details": {"reasoning": 600}},
        "gpt-6-luna": {"input_tokens": 2_000, "output_tokens": 100, "total_tokens": 2_100}}
    used = tokens(usage)
    assert used["gpt-6.2-sol-2026-09-01"] == {"input": 10_000, "cached": 4_000, "output": 1_000, "reasoning": 600}
    # sol: 6,000 × $2 + 4,000 × $0.10 + 1,000 × $10 per 1M · luna: 2,000 × $0.10 + 100 × $0.50 per 1M
    assert cost_usd(used) == pytest.approx(0.012 + 0.0004 + 0.01 + 0.0002 + 0.00005)
    assert cost_usd({"some-other-model": {"input": 1, "cached": 0, "output": 1, "reasoning": 0}}) is None
    assert cost_usd(tokens(None)) == 0


def _usage(model: str, inp: int, out: int) -> UsageMetadataCallbackHandler:
    usage = UsageMetadataCallbackHandler()
    usage.usage_metadata = {model: {"input_tokens": inp, "output_tokens": out, "total_tokens": inp + out}}
    return usage


def test_the_budget_counts_every_turn_and_stops_new_scenarios_at_the_cap() -> None:
    scenario = Scenario.model_validate({"id": "S1", "split": "dev", "category": "x", "title": "t",
                                        "turns": [{"say": "أهلا"}, {"say": "تمام"}]})
    turns = [TurnRun("أهلا", None, [], 9000, _usage("gpt-6.2-sol", 20_000, 2_000)),       # $0.04 + $0.02
             TurnRun("تمام", None, [], 9000, _usage("gpt-6.2-sol", 10_000, 1_000))]       # $0.02 + $0.01
    runs = [ScenarioRun(scenario, turns)]
    assert spent_usd(runs) == pytest.approx(0.09)
    assert within_budget(runs, 0.10) and not within_budget(runs, 0.09) and within_budget(runs, None)
    assert within_budget([], 0.0) is False                                    # a zero budget starts nothing
    unpriced = [ScenarioRun(scenario, [TurnRun("أهلا", None, [], 1, _usage("mystery-model", 1, 1))])]
    assert spent_usd(unpriced) is None and within_budget(unpriced, 0.01)      # can't enforce: never blocks


def test_the_set_rejects_duplicates_and_selects_by_split(tmp_path: Path) -> None:
    turn = {"say": "أهلا"}
    data = {"version": "t", "scenarios": [{"id": "A", "split": "dev", "category": "x", "title": "t", "turns": [turn]},
                                          {"id": "B", "split": "test", "category": "x", "title": "t", "turns": [turn]}]}
    path = tmp_path / "set.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded, digest = load_agent_eval_set(path)
    assert [s.id for s in loaded.select(Split.DEV)] == ["A"] and len(digest) == 16
    assert [s.id for s in loaded.select(None, {"B"})] == ["B"]
    with pytest.raises(ValueError):
        AgentEvalSet.model_validate({**data, "scenarios": [data["scenarios"][0]] * 2})


@pytest.mark.skipif(not PRIVATE.exists(), reason="the private scenario set is not on this machine")
def test_the_private_set_is_valid() -> None:
    eval_set, _ = load_agent_eval_set(PRIVATE)
    for scenario in eval_set.scenarios:
        for turn in scenario.turns:
            for figure in (*turn.expect.figures, *turn.expect.figures_any, *turn.expect.no_figures):
                has_figure("", figure)                                       # each is ONE readable number
    assert eval_set.select(Split.TEST), "keep some scenarios for the final, untuned run"


async def test_a_stalled_step_is_cancelled_and_reported() -> None:
    cancelled = asyncio.Event()

    async def stuck() -> int:
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()
        return 0                                                                   # pragma: no cover

    async def quick() -> int:
        return 7

    assert await guarded("turn", quick(), 1) == 7
    with pytest.raises(StepStalled) as stall:
        await guarded("turn", stuck(), 0.05)
    assert stall.value.step == "turn" and cancelled.is_set()                   # its task did not keep running


@pytest.mark.parametrize(("reply", "lang"), [
    ("C-121 is on the 1st floor for **6,300,000 EGP**. Would you like the payment plans?", "en"),
    ("**C-121** في الدور الأول بسعر **6,300,000 جنيه**. تحب أوريك خطط السداد؟", "ar"),
    ("أقرب اختيار **E-309** (2 bedrooms) بسعر 4,180,000 جنيه، أعلى من ميزانيتك بـ 180,000.", "ar"),
])
def test_the_reply_language_ignores_codes_and_figures(reply: str, lang: str) -> None:
    assert reply_language(reply) == lang
    assert check_turn(Expect(lang="en"), seen(reply)) == ([] if lang == "en" else ["lang=ar (expected en)"])
