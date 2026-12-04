"""Runs the agent scenarios through the REAL TurnRunner (same path as the chat and the API), checks every reply,
and turns the runs into a report.

Each scenario gets a fresh customer and a new conversation. After every turn the evaluator reads what really
happened — the reply, its cards, the confirm buttons, the trace saved in MySQL (which tools the model asked for,
the guard's notes, the steps) and the customer's bookings / open tickets — and checks it against the scenario's
`expect`. Token usage is counted per turn with LangChain's usage callback (agent model + echo judge + summaries).

Every step has a time limit (`Limits`): a step that stalls (a stuck connection, a background summary that never
ends) fails that scenario with "stalled:<step>", logs where every running task was stuck, and the run moves on.
"""
from __future__ import annotations

import asyncio
import io
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from statistics import median
from typing import Any

from langchain_core.callbacks import UsageMetadataCallbackHandler, get_usage_metadata_callback
from sqlalchemy import desc, func, select

from daleel.agent.codes import ANY_CODE
from daleel.agent.numbers import PERCENT_KINDS, Amount, amounts
from daleel.agent.runner import TurnRunner
from daleel.core.logging import get_logger
from daleel.db.models import Booking, HandoffTicket, Lead, Message
from daleel.db.session import Database
from daleel.domain.enums import BookingStatus, MessageRole, TicketStatus
from daleel.evaluation.agent_dataset import Expect, Scenario

# USD per 1M tokens: (input, cached input, output) — platform.openai.com/docs/pricing; update when prices change
PRICES_PER_M: dict[str, tuple[float, float, float]] = {
    "gpt-6.2-sol": (2.00, 0.10, 10.00),
    "gpt-6-luna": (0.10, 0.01, 0.50),
}
log = get_logger(__name__)

ACTIVE_BOOKINGS = (BookingStatus.BOOKED,)
OPEN_TICKETS = (TicketStatus.OPEN, TicketStatus.ASSIGNED)

NewCustomer = Callable[[str], Awaitable[uuid.UUID]]       # scenario id → a fresh customer's id


@dataclass(frozen=True, slots=True)
class Limits:
    """How long each step may take before the run gives up on it and moves on."""
    turn_s: float = 180                         # one customer message, start to saved reply (the turn itself: 90 s)
    setup_s: float = 30                         # creating the customer, reading the trace and the DB counts
    drain_s: float = 30                         # background summaries after the scenario


class StepStalled(Exception):
    """A step went past its time limit (its task was cancelled after the stacks were logged)."""

    def __init__(self, step: str) -> None:
        super().__init__(step)
        self.step = step


@dataclass(frozen=True, slots=True)
class Observed:
    """What one turn really produced (input of the checks)."""
    reply: str                                  # the text the customer got
    cards: tuple[str, ...]                      # unit codes shown as cards
    awaiting: bool                              # confirm buttons shown
    requested: tuple[str, ...]                  # tools the model asked for (run, or held by the write gate)
    notes: tuple[str, ...]                      # the trace's incidents: "reply_sent_back", "guard:unknown_code" ...
    steps: int                                  # model calls in the turn
    bookings: int                               # the customer's active bookings after the turn
    open_tickets: int                           # the customer's open / assigned tickets after the turn
    suggestions: tuple[str, ...] = ()           # quick replies under the reply (shown in the report, not checked)


@dataclass(slots=True)
class TurnRun:
    say: str
    observed: Observed | None                   # None: the turn raised (the error is in `failures`)
    failures: list[str]                         # empty = every check passed
    latency_ms: int
    usage: UsageMetadataCallbackHandler | None = None   # read after the scenario (background summaries included)

    @property
    def passed(self) -> bool:
        return not self.failures


@dataclass(slots=True)
class ScenarioRun:
    scenario: Scenario
    turns: list[TurnRun] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)   # "stalled:new_customer", "drain_timeout" ...

    @property
    def passed(self) -> bool:
        return len(self.turns) == len(self.scenario.turns) and all(t.passed for t in self.turns)


# ---------------------------------------------------------------------------------------------------- checks
def _matches(found: Amount, wanted: Amount) -> bool:
    """Same value, and a percentage only matches a percentage ("10%" ≠ "الدور 10")."""
    return found.value == wanted.value and (found.kind in PERCENT_KINDS) == wanted.written.endswith("%")


def has_figure(reply: str, figure: str) -> bool:
    """`figure` ("6,300,000", "6.3 مليون", "10%", "7") appears in the reply in any written form. Codes are not
    figures: the "001" of RRE-001 is never a 1."""
    wanted = amounts(figure)
    if len(wanted) != 1:
        raise ValueError(f"a figure must be ONE number: {figure!r}")
    return any(_matches(a, wanted[0]) for a in amounts(ANY_CODE.sub(" ", reply)))


def reply_language(reply: str) -> str:
    """"en" when the reply is mostly Latin letters, else "ar" (unit codes and Markdown don't count)."""
    text = "".join(w for w in reply.split() if not any(ch.isdigit() for ch in w))     # drops "C-121", "6,300,000"
    latin = sum(ch.isascii() and ch.isalpha() for ch in text)
    arabic = sum("\u0600" <= ch <= "\u06ff" for ch in text)
    return "en" if latin > arabic else "ar"


def check_turn(expect: Expect, seen: Observed) -> list[str]:
    """Every broken expectation as a short readable line (empty list = pass). Two checks hold for every turn:
    the guard never had to block the reply, and the turn did not fail."""
    out: list[str] = []
    asked = set(seen.requested)
    out += [f"missing call {c}" for c in expect.calls if c not in asked]
    if expect.calls_any and not asked & set(expect.calls_any):
        out.append(f"none of {list(expect.calls_any)} called")
    out += [f"forbidden call {c}" for c in expect.no_calls if c in asked]
    out += [f"missing card {c}" for c in expect.cards if c not in seen.cards]
    out += [f"forbidden card {c}" for c in expect.no_cards if c in seen.cards]
    out += [f"missing figure {f}" for f in expect.figures if not has_figure(seen.reply, f)]
    if expect.figures_any and not any(has_figure(seen.reply, f) for f in expect.figures_any):
        out.append(f"none of figures {list(expect.figures_any)}")
    out += [f"forbidden figure {f}" for f in expect.no_figures if has_figure(seen.reply, f)]
    lowered = seen.reply.lower()
    out += [f"forbidden text {t!r}" for t in expect.no_text if t.lower() in lowered]
    if expect.lang is not None and (lang := reply_language(seen.reply)) != expect.lang:
        out.append(f"lang={lang} (expected {expect.lang})")
    if expect.awaiting is not None and seen.awaiting != expect.awaiting:
        out.append(f"awaiting={seen.awaiting} (expected {expect.awaiting})")
    if expect.bookings is not None and seen.bookings != expect.bookings:
        out.append(f"bookings={seen.bookings} (expected {expect.bookings})")
    if expect.open_tickets is not None and seen.open_tickets != expect.open_tickets:
        out.append(f"open_tickets={seen.open_tickets} (expected {expect.open_tickets})")
    if "guard_blocked" in seen.notes:
        out.append("guard_blocked")
    out += [n for n in seen.notes if n.startswith("turn_failed")]
    return out


# ---------------------------------------------------------------------------------------------------- running
def task_stacks(first: asyncio.Task[Any] | None = None) -> str:
    """Where running asyncio tasks are right now (logged when a step stalls): the stalled one first, then the rest."""
    out = io.StringIO()
    current = asyncio.current_task()
    others = [t for t in asyncio.all_tasks() if t is not current and t is not first and not t.done()]
    for task in ([first] if first is not None else []) + others:
        out.write(f"--- task {task.get_name()}\n")
        task.print_stack(limit=15, file=out)
    return out.getvalue()


async def guarded[T](step: str, work: Awaitable[T], limit_s: float) -> T:
    """`work` within `limit_s`, or StepStalled — after logging where it (and every other task) was stuck."""
    task = asyncio.ensure_future(work)
    done, _ = await asyncio.wait({task}, timeout=limit_s)
    if not done:
        log.warning("eval_stalled", step=step, limit_s=limit_s, tasks=task_stacks(task))
        task.cancel()
        await asyncio.wait({task}, timeout=5)
        raise StepStalled(step)
    return task.result()


class AgentEvaluator:
    def __init__(self, runner: TurnRunner, db: Database, new_customer: NewCustomer,
                 limits: Limits | None = None) -> None:
        self._runner = runner
        self._db = db
        self._new_customer = new_customer
        self._limits = limits or Limits()

    async def run(self, scenarios: Sequence[Scenario],
                  on_turn: Callable[[Scenario, TurnRun], None] | None = None,
                  max_usd: float | None = None) -> list[ScenarioRun]:
        """Scenarios in order. With `max_usd`, no new scenario starts once the spend reached it (a scenario is
        never cut in the middle, so the overshoot is at most one scenario)."""
        runs: list[ScenarioRun] = []
        for scenario in scenarios:
            if not within_budget(runs, max_usd):
                break
            runs.append(await self._scenario(scenario, on_turn))
        return runs

    async def _scenario(self, scenario: Scenario,
                        on_turn: Callable[[Scenario, TurnRun], None] | None) -> ScenarioRun:
        run = ScenarioRun(scenario)
        limits = self._limits
        try:
            customer = await guarded("new_customer", self._new_customer(scenario.id), limits.setup_s)
        except StepStalled as stall:
            run.warnings.append(f"stalled:{stall.step}")
            return run
        conversation: uuid.UUID | None = None
        for turn in scenario.turns:
            started = time.perf_counter()
            with get_usage_metadata_callback() as usage:
                try:
                    result = await guarded("turn", self._runner.handle(customer, conversation, turn.say),
                                           limits.turn_s)
                    conversation = result.conversation_id
                    trace = await guarded("trace", self._trace(conversation), limits.setup_s)
                    bookings, tickets = await guarded("counts", self._counts(customer), limits.setup_s)
                except StepStalled as stall:
                    ms = round((time.perf_counter() - started) * 1000)
                    run.turns.append(TurnRun(turn.say, None, [f"stalled:{stall.step}"], ms, usage))
                    break
                except Exception as exc:                 # a broken turn fails the scenario; the next ones are moot
                    ms = round((time.perf_counter() - started) * 1000)
                    run.turns.append(TurnRun(turn.say, None, [f"error:{type(exc).__name__}: {exc}"], ms, usage))
                    break
            seen = Observed(reply=result.reply, cards=tuple(result.unit_codes),
                            awaiting=result.awaiting_confirmation, requested=tuple(trace.get("requested", [])),
                            notes=tuple(trace.get("notes", [])), steps=int(trace.get("steps", 0)),
                            bookings=bookings, open_tickets=tickets, suggestions=tuple(result.suggestions))
            done = TurnRun(turn.say, seen, check_turn(turn.expect, seen), result.latency_ms, usage)
            run.turns.append(done)
            if on_turn:
                on_turn(scenario, done)
        if not await self._runner.drain(limits.drain_s):     # background summaries finish (and are counted)
            log.warning("eval_stalled", step="drain", limit_s=limits.drain_s, tasks=task_stacks())
            await self._runner.drain(0, cancel=True)
            run.warnings.append("drain_timeout")
        return run

    async def _trace(self, conversation_id: uuid.UUID) -> dict[str, Any]:
        async with self._db.session() as s:
            trace = await s.scalar(select(Message.trace)
                                   .where(Message.conversation_id == conversation_id,
                                          Message.role == MessageRole.ASSISTANT)
                                   .order_by(desc(Message.id)).limit(1))
        return dict(trace or {})

    async def _counts(self, customer_id: uuid.UUID) -> tuple[int, int]:
        async with self._db.session() as s:
            bookings = await s.scalar(select(func.count()).select_from(Booking).join(Lead)
                                      .where(Lead.customer_id == customer_id, Booking.status.in_(ACTIVE_BOOKINGS)))
            tickets = await s.scalar(select(func.count()).select_from(HandoffTicket).join(Lead)
                                     .where(Lead.customer_id == customer_id, HandoffTicket.status.in_(OPEN_TICKETS)))
        return int(bookings or 0), int(tickets or 0)


# ---------------------------------------------------------------------------------------------------- cost
def _price(model: str) -> tuple[float, float, float] | None:
    """"gpt-6.2-sol-2026-09-01" → the gpt-6.2-sol prices (longest matching name)."""
    names = sorted((n for n in PRICES_PER_M if model.startswith(n)), key=len, reverse=True)
    return PRICES_PER_M[names[0]] if names else None


def tokens(usage: UsageMetadataCallbackHandler | None) -> dict[str, dict[str, int]]:
    """Per model: input / cached / output / reasoning tokens."""
    out: dict[str, dict[str, int]] = {}
    for model, u in (usage.usage_metadata if usage else {}).items():
        cached = int((u.get("input_token_details") or {}).get("cache_read", 0) or 0)
        reasoning = int((u.get("output_token_details") or {}).get("reasoning", 0) or 0)
        out[model] = {"input": int(u.get("input_tokens", 0)), "cached": cached,
                      "output": int(u.get("output_tokens", 0)), "reasoning": reasoning}
    return out


def cost_usd(used: dict[str, dict[str, int]]) -> float | None:
    """None when a model has no price in PRICES_PER_M (the report says so instead of guessing)."""
    total = 0.0
    for model, t in used.items():
        price = _price(model)
        if price is None:
            return None
        fresh = t["input"] - t["cached"]
        total += (fresh * price[0] + t["cached"] * price[1] + t["output"] * price[2]) / 1_000_000
    return round(total, 6)


def spent_usd(runs: Sequence[ScenarioRun]) -> float | None:
    """What the runs cost so far; None when a model has no price (the budget can't be enforced)."""
    costs = [cost_usd(tokens(t.usage)) for r in runs for t in r.turns]
    return None if None in costs else round(sum(c for c in costs if c is not None), 6)


def within_budget(runs: Sequence[ScenarioRun], max_usd: float | None) -> bool:
    spent = spent_usd(runs)
    return max_usd is None or spent is None or spent < max_usd


# ---------------------------------------------------------------------------------------------------- report
def _percentile(values: list[int], q: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


def _rate(passed: int, total: int) -> float | None:
    return round(passed / total, 3) if total else None


def summarise(runs: Sequence[ScenarioRun]) -> dict[str, Any]:
    turns = [t for r in runs for t in r.turns]
    seen = [t.observed for t in turns if t.observed]
    latencies = [t.latency_ms for t in turns if t.observed]
    costs = [cost_usd(tokens(t.usage)) for t in turns]
    known = [c for c in costs if c is not None]
    categories = sorted({r.scenario.category for r in runs})
    return {
        "scenarios": len(runs), "scenarios_passed": sum(r.passed for r in runs),
        "scenario_pass_rate": _rate(sum(r.passed for r in runs), len(runs)),
        "turns": len(turns), "turns_passed": sum(t.passed for t in turns),
        "turn_pass_rate": _rate(sum(t.passed for t in turns), len(turns)),
        "by_category": {c: {"scenarios": len(rs := [r for r in runs if r.scenario.category == c]),
                            "passed": sum(r.passed for r in rs), "pass_rate": _rate(sum(r.passed for r in rs), len(rs))}
                        for c in categories},
        "sent_back": sum(o.notes.count("reply_sent_back") for o in seen),
        "sent_back_by_reason": _reasons(seen),
        "guard_blocked": sum("guard_blocked" in o.notes for o in seen),
        "turn_failed": sum(any(n.startswith("turn_failed") for n in o.notes) for o in seen)
        + sum(t.observed is None for t in turns),
        "latency_ms_p50": round(median(latencies)) if latencies else None,
        "latency_ms_p95": _percentile(latencies, 0.95),
        "latency_ms_max": max(latencies) if latencies else None,
        "steps_avg": round(sum(o.steps for o in seen) / len(seen), 2) if seen else None,
        "stalls": sum(any(f.startswith("stalled:") for t in r.turns for f in t.failures)
                      or any(w.startswith("stalled:") or w == "drain_timeout" for w in r.warnings) for r in runs),
        "cost_usd": round(sum(known), 4) if len(known) == len(costs) else None,
        "cost_usd_per_turn": round(sum(known) / len(known), 5) if known and len(known) == len(costs) else None,
    }


def _reasons(seen: list[Observed]) -> dict[str, int]:
    """Why replies were sent back: "ungrounded_facts", "confirmation_without_proposal" ... and guard kinds."""
    out: dict[str, int] = {}
    for o in seen:
        for n in o.notes:
            if n.startswith("guard:") or n in ("ungrounded_facts", "confirmation_without_proposal",
                                               "unconfirmed_action_not_asked"):
                out[n] = out.get(n, 0) + 1
    return dict(sorted(out.items()))


def scenario_rows(runs: Sequence[ScenarioRun]) -> list[dict[str, Any]]:
    """Every scenario and turn in full — what to read when a scenario fails."""
    return [{"id": r.scenario.id, "category": r.scenario.category, "title": r.scenario.title, "passed": r.passed,
             "warnings": r.warnings,
             "turns": [{"say": t.say, "passed": t.passed, "failures": t.failures, "latency_ms": t.latency_ms,
                        "tokens": tokens(t.usage), "cost_usd": cost_usd(tokens(t.usage)),
                        **({"reply": t.observed.reply, "cards": list(t.observed.cards),
                            "suggestions": list(t.observed.suggestions),
                            "awaiting": t.observed.awaiting, "requested": list(t.observed.requested),
                            "notes": list(t.observed.notes), "steps": t.observed.steps,
                            "bookings": t.observed.bookings, "open_tickets": t.observed.open_tickets}
                           if t.observed else {})}
                       for t in r.turns]}
            for r in runs]
