"""Evaluate the knowledge retrieval on the private question set, and compare runs.

    python -m scripts.evaluate_knowledge run --label baseline                  # calibration split, agent mode
    python -m scripts.evaluate_knowledge run --label baseline --mode raw       # what the rewriting is worth
    python -m scripts.evaluate_knowledge run --label rrf60 --fusion rrf --rrf-k 60   # try a setting, .env untouched
    python -m scripts.evaluate_knowledge run --label k4 --return-k 4 --retrieve-k 16
    python -m scripts.evaluate_knowledge run --label llm1 --rerank llm --rerank-min-relevance 1
    python -m scripts.evaluate_knowledge run --label final --split test --final   # ONCE, at the very end
    python -m scripts.evaluate_knowledge compare REPORT_A.json REPORT_B.json

Each run writes a JSON report (data/private/evaluation/reports/) holding the configuration, the question-set
hash, threshold-free metrics overall / per category / per difficulty, a threshold sweep and every item's ranking.
`compare` also lists the questions a change fixed or broke (recomputed from the question set, so it works on
any two reports). Query embeddings and rerank grades are cached on disk: each distinct request is paid for once,
across all runs, and reruns give identical results.
`top_score` (and the AUC and sweep built on it) is the best servable candidate's cosine — what the answer gate
compares with min_score — and the sweep is exact (the gate never drops passages). Older reports (other
`top_score_basis` / `sweep_basis` in meta) computed both differently: compare their rankings, not their sweeps.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from daleel.core.clock import SystemClock
from daleel.core.config import Fusion, RagSettings, Rerank, Settings, get_settings
from daleel.core.errors import DaleelError
from daleel.core.logging import configure_logging
from daleel.db.session import Database
from daleel.evaluation.cache import CachedEmbeddings, CachedReranker
from daleel.evaluation.dataset import EvalItem, Split, load_eval_set
from daleel.evaluation.metrics import ItemRun, Retrieved, covers_all, reciprocal_rank, summarise, sweep
from daleel.evaluation.runner import Mode, run_items
from daleel.rag import wiring
from daleel.rag.embeddings import openai_embeddings
from daleel.rag.rerank import llm_reranker
from daleel.services.knowledge import KnowledgeService
from daleel.services.leads import ProjectDirectory

THRESHOLDS = [round(0.15 + 0.01 * i, 2) for i in range(56)]            # 0.15 … 0.70
HEADLINE = ("hit@1", "recall@k", "mrr", "context_recall", "context_precision", "separation_auc",
            "top_score_in_scope_min", "top_score_out_of_scope_max", "latency_ms_p50", "latency_ms_p95")


def _eval_dir(settings: Settings) -> Path:
    return settings.app.data_dir / "private" / "evaluation"


def _eval_path(settings: Settings, data: str | None) -> Path:
    return Path(data) if data else _eval_dir(settings) / "knowledge_eval.json"


def _report(runs: list[ItemRun], settings: Settings, rag: RagSettings, args: argparse.Namespace, data_hash: str,
            version: str, misses: int, rerank_misses: int) -> dict[str, Any]:
    def by(key: Callable[[ItemRun], str]) -> dict[str, dict[str, float | int | None]]:
        return {v: summarise([r for r in runs if key(r) == v]) for v in sorted({key(r) for r in runs})}

    return {
        "meta": {"label": args.label, "split": args.split, "mode": args.mode, "created": datetime.now().isoformat(),
                 "eval_set_version": version, "eval_set_hash": data_hash, "items": len(runs),
                 "embedding_model": wiring.embedding_model_id(settings), "new_embeddings_paid": misses,
                 "new_rerank_calls_paid": rerank_misses, "top_score_basis": "best_live",
                 "sweep_basis": "answer_gate"},
        "config": {"retrieve_k": rag.retrieve_k, "return_k": rag.return_k, "section_max_tokens": rag.section_max_tokens,
                   "chunk_target_tokens": rag.chunk_target_tokens, "chunk_max_tokens": rag.chunk_max_tokens,
                   "chunk_overlap": rag.chunk_overlap, "fusion": rag.fusion.value, "rrf_k": rag.rrf_k,
                   "rerank": rag.rerank.value, "rerank_model": rag.rerank_model, "rerank_pool": rag.rerank_pool,
                   "rerank_min_relevance": rag.rerank_min_relevance,
                   "retriever": f"dense, {rag.fusion.value} fusion, small-to-big greedy, rerank {rag.rerank.value}"},
        "overall": summarise(runs),
        "by_category": by(lambda r: r.item.category),
        "by_difficulty": by(lambda r: r.item.difficulty.value),
        "sweep": sweep(runs, THRESHOLDS),
        "items": [{"id": r.item.id, "category": r.item.category, "expected": r.item.expected.value,
                   "top_score": r.top_score, "ms": r.ms,
                   "passages": [{"document": p.document_code, "section": p.section, "score": p.score}
                                for p in r.passages]} for r in runs],
    }


def _setting(rep: dict[str, Any]) -> str:
    """The settings that differ between experiments, in one line (older reports lack the newer keys)."""
    c = rep["config"]
    fusion = c.get("fusion", "max")                                     # reports older than RRF were all max
    out = f"fusion={fusion}" + (f" k={c.get('rrf_k')}" if fusion == "rrf" else "")
    if c.get("rerank", "none") != "none":
        out += f" rerank={c['rerank']}(pool={c['rerank_pool']}, min={c['rerank_min_relevance']})"
    return out + f" retrieve_k={c['retrieve_k']} return_k={c['return_k']}"


def _print_report(rep: dict[str, Any]) -> None:
    m, o = rep["meta"], rep["overall"]
    print(f"\n== {m['label']} | split={m['split']} mode={m['mode']} {_setting(rep)} | {m['items']} questions "
          f"({o['in_scope']} in scope, {o['out_of_scope']} out) | paid: {m['new_embeddings_paid']} embeddings, "
          f"{m.get('new_rerank_calls_paid', 0)} rerank calls")
    for key in HEADLINE:
        print(f"  {key:30} {o[key]}")
    print("\n  category        n   recall@k   mrr     ctx_recall  top_in_min  top_out_max")
    for cat, s in rep["by_category"].items():
        print(f"  {cat:14} {s['in_scope'] + s['out_of_scope']:3}   {s['recall@k']!s:8}   {s['mrr']!s:6}  "
              f"{s['context_recall']!s:10}  {s['top_score_in_scope_min']!s:10}  {s['top_score_out_of_scope_max']}")
    print("\n  threshold  answered_ok  answered_wrong  missed  abstained_ok  precision")
    for row in rep["sweep"]:
        if round(row["threshold"] * 100) % 5 == 0:
            print(f"  {row['threshold']:<9}  {row['answered_correct']:<11}  {row['answered_wrong']:<14}  "
                  f"{row['missed']:<6}  {row['abstained_ok']:<12}  {row['precision']}")


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings)
    split = None if args.split == "all" else Split(args.split)
    if split is not Split.CALIBRATION and not args.final:
        print("❌ الـ test split بيتشغل مرة واحدة في الآخر بس — أضف --final لو ده المقصود.")
        return 1
    eval_set, data_hash = load_eval_set(_eval_path(settings, args.data))
    items = eval_set.select(split)
    overrides: dict[str, Any] = {"min_score": -1.0}                   # no threshold: the sweep judges them all
    if args.fusion:
        overrides["fusion"] = Fusion(args.fusion)
    if args.rrf_k:
        overrides["rrf_k"] = args.rrf_k
    if args.retrieve_k:
        overrides["retrieve_k"] = args.retrieve_k
    if args.return_k:
        overrides["return_k"] = args.return_k
    if args.rerank:
        overrides["rerank"] = Rerank(args.rerank)
    if args.rerank_min_relevance is not None:
        overrides["rerank_min_relevance"] = args.rerank_min_relevance
    rag = RagSettings.model_validate(settings.rag.model_dump() | overrides)   # validated, this run only
    db = Database(settings.db)
    qdrant = wiring.qdrant_client(settings)
    emb = CachedEmbeddings(openai_embeddings(settings.llm), wiring.embedding_model_id(settings),
                           _eval_dir(settings) / "cache" / "query_embeddings.json")
    grader = (CachedReranker(llm_reranker(settings.llm, rag), rag.rerank_model,
                             _eval_dir(settings) / "cache" / "rerank_grades.json")
              if rag.rerank is Rerank.LLM else None)
    try:
        service = KnowledgeService(db, SystemClock(settings.app.tz), ProjectDirectory(db, settings.app.project_code),
                                   wiring.vector_index(settings, qdrant, emb), rag, reranker=grader)
        runs = await run_items(service, items, Mode(args.mode))
    except DaleelError as exc:
        print(f"❌ {exc.for_operator()}")
        return 1
    finally:
        await asyncio.to_thread(emb.flush)
        if grader is not None:
            await asyncio.to_thread(grader.flush)
        qdrant.close()
        await db.dispose()
    rep = _report(runs, settings, rag, args, data_hash, eval_set.version, emb.misses,
                  grader.misses if grader is not None else 0)
    out = _eval_dir(settings) / "reports" / f"{datetime.now():%Y%m%d-%H%M%S}_{args.label}_{args.split}_{args.mode}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, ensure_ascii=False, indent=1), "utf-8")
    _print_report(rep)
    print(f"\n📄 {out}")
    return 0


def _outcome(item: EvalItem, rep_item: dict[str, Any]) -> tuple[bool, float]:
    """(all evidence covered, reciprocal rank) of one reported item, recomputed against the question set."""
    passages = [Retrieved(p["document"], p["section"], p["score"], "") for p in rep_item["passages"]]
    return covers_all(item, passages), reciprocal_rank(item, passages)


def compare(args: argparse.Namespace) -> int:
    a, b = (json.loads(Path(p).read_text("utf-8")) for p in (args.a, args.b))
    if a["meta"]["eval_set_hash"] != b["meta"]["eval_set_hash"] or a["meta"]["split"] != b["meta"]["split"]:
        print("⚠️ التقريرين على أسئلة مختلفة (hash أو split مختلف) — المقارنة مش عادلة.")
    basis = [(r["meta"].get("top_score_basis"), r["meta"].get("sweep_basis")) for r in (a, b)]
    if basis[0] != basis[1]:
        print("⚠️ top_score/sweep محسوبين بطريقتين مختلفتين: قارن الترتيب والتغطية بس، مش top_score/AUC/sweep.")
    print(f"\nA = {a['meta']['label']} ({a['meta']['mode']}, {_setting(a)})")
    print(f"B = {b['meta']['label']} ({b['meta']['mode']}, {_setting(b)})")
    print(f"\n{'metric':30} {'A':>14} {'B':>14}      Δ")
    for key in HEADLINE:
        va, vb = a["overall"][key], b["overall"][key]
        delta = f"{vb - va:+.4f}" if isinstance(va, int | float) and isinstance(vb, int | float) else ""
        print(f"{key:30} {va!s:>14} {vb!s:>14}  {delta:>8}")
    print(f"\n{'recall@k by category':30}")
    for cat in sorted(set(a["by_category"]) | set(b["by_category"])):
        va, vb = a["by_category"].get(cat, {}).get("recall@k"), b["by_category"].get(cat, {}).get("recall@k")
        print(f"  {cat:28} {va!s:>14} {vb!s:>14}")

    eval_set, _ = load_eval_set(_eval_path(get_settings(), args.data))
    items = {i.id: i for i in eval_set.items if i.evidence}
    in_b = {r["id"]: r for r in b["items"]}
    print("\nquestions that changed (in scope):")
    changed = 0
    for ra in a["items"]:
        if ra["id"] not in items or ra["id"] not in in_b:
            continue
        (ok_a, rr_a), (ok_b, rr_b) = _outcome(items[ra["id"]], ra), _outcome(items[ra["id"]], in_b[ra["id"]])
        if ok_a != ok_b or rr_a != rr_b:
            changed += 1
            mark = "✅ fixed " if ok_b and not ok_a else "❌ broke " if ok_a and not ok_b else "↕ rank  "
            print(f"  {mark} {ra['id']:4} {ra['category']:14} covered {ok_a!s:5} → {ok_b!s:5}   "
                  f"first gold rank {round(1 / rr_a) if rr_a else '-'} → {round(1 / rr_b) if rr_b else '-'}")
    if not changed:
        print("  (none)")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("--label", required=True, help="a name for this configuration, e.g. baseline, k4, llm1")
    r.add_argument("--split", choices=["calibration", "test", "all"], default="calibration")
    r.add_argument("--mode", choices=[m.value for m in Mode], default=Mode.AGENT.value)
    r.add_argument("--fusion", choices=[f.value for f in Fusion], default=None, help="override RAG__FUSION")
    r.add_argument("--rrf-k", type=int, default=None, help="override RAG__RRF_K")
    r.add_argument("--retrieve-k", type=int, default=None, help="override RAG__RETRIEVE_K")
    r.add_argument("--return-k", type=int, default=None, help="override RAG__RETURN_K")
    r.add_argument("--rerank", choices=[x.value for x in Rerank], default=None, help="override RAG__RERANK")
    r.add_argument("--rerank-min-relevance", type=int, default=None, help="override RAG__RERANK_MIN_RELEVANCE")
    r.add_argument("--final", action="store_true", help="required to run the test split")
    r.add_argument("--data", default=None, help="another question-set file (default: the private one)")
    c = sub.add_parser("compare")
    c.add_argument("a")
    c.add_argument("b")
    c.add_argument("--data", default=None, help="the question set the reports were made with")
    parsed = parser.parse_args()
    sys.exit(asyncio.run(run(parsed)) if parsed.command == "run" else compare(parsed))
