"""Evaluate the whole agent on the private scenario set (real model, MCP servers, MySQL, Redis 8), and compare runs.

    python -m scripts.evaluate_agent run --label baseline                       # dev split, effort from .env
    python -m scripts.evaluate_agent run --label low --effort low               # same, reasoning effort low
    python -m scripts.evaluate_agent run --label s07 --ids S07,S08              # just these scenarios (debugging)
    python -m scripts.evaluate_agent run --label low --effort low --max-usd 0.7 # stop starting scenarios at $0.70
    python -m scripts.evaluate_agent run --label final --split test --final     # ONCE, at the very end
    python -m scripts.evaluate_agent compare REPORT_A.json REPORT_B.json

Start the 5 MCP servers first (python -m scripts.run_mcp <server>). Every scenario uses a fresh demo customer;
viewing slots for the coming days are generated on start. Each run writes a JSON report
(data/private/evaluation/reports/) with the configuration, the scenario-set hash, the headline numbers (pass rates,
replies sent back / blocked by the review, latency, steps, cost) and every turn in full (reply, cards, tools asked
for, notes, failures). This costs real money (about 4-5 US cents per turn with gpt-6.2-sol): `--max-usd` stops
starting new scenarios once the spend reaches it, and the report lists the ones skipped.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
import uuid
from datetime import datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

from daleel.agent.wiring import open_agent
from daleel.core.clock import SystemClock
from daleel.core.config import ReasoningEffort, Settings, get_settings
from daleel.core.logging import configure_logging
from daleel.db.models import Customer
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.evaluation.agent_dataset import Split, load_agent_eval_set
from daleel.evaluation.agent_runner import AgentEvaluator, ScenarioRun, TurnRun, scenario_rows, spent_usd, summarise
from daleel.services.leads import ProjectDirectory
from daleel.services.slots import SlotPlanner

HEADLINE = ("scenario_pass_rate", "turn_pass_rate", "sent_back", "guard_blocked", "turn_failed", "stalls",
            "latency_ms_p50", "latency_ms_p95", "steps_avg", "cost_usd", "cost_usd_per_turn")


def _eval_dir(settings: Settings) -> Path:
    return settings.app.data_dir / "private" / "evaluation"


def _with_effort(settings: Settings, effort: str | None) -> Settings:
    """--effort low|medium|high → this run only (.env untouched); "default" → the model's own default (None)."""
    if effort is None:
        return settings
    value = None if effort == "default" else ReasoningEffort(effort)
    return settings.model_copy(update={"agent": settings.agent.model_copy(update={"reasoning_effort": value})})


def _demo_customer(db: Database) -> Any:
    async def make(scenario_id: str) -> uuid.UUID:
        tag = uuid.uuid4().hex[:8]
        async with UnitOfWork(db) as uow:
            c = Customer(full_name="عميلة تقييم", first_name="سارة", phone_e164=f"+2012{int(tag, 16) % 10**8:08d}",
                         email=f"eval.{scenario_id.lower()}.{tag}@example.com", password_hash="x")
            uow.session.add(c)
            await uow.commit()
            return c.id
    return make


def _print_turn(scenario: Any, turn: TurnRun) -> None:
    mark = "✓" if turn.passed else "✗"
    print(f"  {scenario.id} {mark} {turn.latency_ms / 1000:5.1f}s  {turn.say[:50]}")
    for failure in turn.failures:
        print(f"        ✗ {failure}")
    if turn.failures and turn.observed:
        print(f"        reply: {turn.observed.reply[:240]}")
        print(f"        calls: {list(turn.observed.requested)} · notes: {list(turn.observed.notes)}")


def _print_summary(summary: dict[str, Any], runs: list[ScenarioRun]) -> None:
    print(f"\nscenarios {summary['scenarios_passed']}/{summary['scenarios']} · "
          f"turns {summary['turns_passed']}/{summary['turns']}")
    for category, c in summary["by_category"].items():
        print(f"  {category:<12} {c['passed']}/{c['scenarios']}")
    print(f"sent back {summary['sent_back']} {summary['sent_back_by_reason']} · blocked {summary['guard_blocked']} "
          f"· failed {summary['turn_failed']} · stalls {summary['stalls']}")
    print(f"latency p50 {summary['latency_ms_p50']} ms · p95 {summary['latency_ms_p95']} ms · "
          f"steps {summary['steps_avg']} · cost ${summary['cost_usd']} (${summary['cost_usd_per_turn']}/turn)")
    failed = [r.scenario.id for r in runs if not r.passed]
    if failed:
        print(f"failed: {', '.join(failed)}")
    for r in runs:
        if r.warnings:
            print(f"⚠️  {r.scenario.id}: {', '.join(r.warnings)} (where it was stuck: the eval_stalled log line)")


async def run(args: argparse.Namespace) -> int:
    settings = _with_effort(get_settings(), args.effort)
    configure_logging(settings)
    split = None if args.split == "all" else Split(args.split)
    if split is not Split.DEV and not args.final:
        print("❌ الـ test split بيتشغل مرة واحدة في الآخر بس — أضف --final لو ده المقصود.")
        return 2
    path = Path(args.data) if args.data else _eval_dir(settings) / "agent_eval.json"
    eval_set, data_hash = load_agent_eval_set(path)
    scenarios = eval_set.select(split, set(args.ids.split(",")) if args.ids else None)
    if not scenarios:
        print("❌ no scenarios selected")
        return 2
    effort = settings.agent.reasoning_effort
    print(f"{len(scenarios)} scenarios · {settings.llm.agent_model} · effort {effort.value if effort else 'default'}\n")

    db = Database(settings.db)
    try:
        projects = ProjectDirectory(db, settings.app.project_code)
        await SlotPlanner(db, SystemClock(settings.app.tz), settings.booking).ensure(await projects.project_id())
        async with open_agent(settings, db) as runner:
            runs = await AgentEvaluator(runner, db, _demo_customer(db)).run(scenarios, _print_turn, args.max_usd)
    finally:
        await db.dispose()

    summary = summarise(runs)
    skipped = [s.id for s in scenarios[len(runs):]]
    prompt = files("daleel.agent").joinpath("prompts/system.md").read_bytes()
    report = {
        "meta": {"label": args.label, "split": args.split, "created": datetime.now().isoformat(),
                 "eval_set_version": eval_set.version, "eval_set_hash": data_hash,
                 "ids": [s.id for s in scenarios], "prompt_hash": hashlib.sha256(prompt).hexdigest()[:16],
                 "max_usd": args.max_usd, "spent_usd": spent_usd(runs), "skipped_for_budget": skipped},
        "config": {"agent_model": settings.llm.agent_model, "summary_model": settings.llm.summary_model,
                   "reasoning_effort": effort.value if effort else None,
                   "max_model_steps": settings.agent.max_model_steps, "keep_turns": settings.agent.keep_turns},
        "overall": summary,
        "scenarios": scenario_rows(runs),
    }
    out = _eval_dir(settings) / "reports" / f"{datetime.now():%Y%m%d-%H%M%S}_agent_{args.label}_{args.split}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    _print_summary(summary, runs)
    if skipped:
        print(f"⚠️  budget reached (${spent_usd(runs)}): skipped {', '.join(skipped)}")
    print(f"\nreport: {out}")
    return 0


def compare(args: argparse.Namespace) -> int:
    a, b = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (args.a, args.b))
    if a["meta"]["eval_set_hash"] != b["meta"]["eval_set_hash"]:
        print("⚠️  the two reports used different scenario sets")
    print(f"{'':<20} {a['meta']['label']:>14} {b['meta']['label']:>14}")
    for key in HEADLINE:
        print(f"{key:<20} {a['overall'].get(key)!s:>14} {b['overall'].get(key)!s:>14}")
    passed_a = {s["id"]: s["passed"] for s in a["scenarios"]}
    passed_b = {s["id"]: s["passed"] for s in b["scenarios"]}
    common = passed_a.keys() & passed_b.keys()
    fixed = sorted(i for i in common if passed_b[i] and not passed_a[i])
    broke = sorted(i for i in common if passed_a[i] and not passed_b[i])
    print(f"\nfixed: {', '.join(fixed) or '-'}\nbroke: {', '.join(broke) or '-'}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("--label", required=True)
    r.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    r.add_argument("--effort", choices=["low", "medium", "high", "default"], default=None,
                   help="reasoning effort for this run (default: AGENT__REASONING_EFFORT from .env)")
    r.add_argument("--ids", default=None, help="comma-separated scenario ids, e.g. S07,S08")
    r.add_argument("--data", default=None, help="another scenario file (default: the private agent_eval.json)")
    r.add_argument("--max-usd", type=float, default=None,
                   help="stop starting new scenarios once this much was spent (a scenario is never cut mid-way)")
    r.add_argument("--final", action="store_true", help="required to run the test split")
    c = sub.add_parser("compare")
    c.add_argument("a")
    c.add_argument("b")
    args = parser.parse_args()
    return asyncio.run(run(args)) if args.command == "run" else compare(args)


if __name__ == "__main__":
    sys.exit(main())