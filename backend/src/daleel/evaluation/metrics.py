"""Retrieval metrics. Pure functions over what one search returned; no threshold is applied when running, so
every threshold can be judged afterwards on the same run (the sweep) — the final one is chosen only once the
whole pipeline (BM25, reranker, MMR...) has been decided.

Per in-scope item (expected = found):
  hit@1              the first passage is a gold section
  recall@k           every evidence group is covered by the returned passages (k = return_k)
  reciprocal rank    1 / rank of the first gold passage (0 when none)
  context recall     share of `must_contain` phrases present in the returned text
  context precision  share of returned passages that are gold
Across items:
  separation (AUC)   chance an in-scope question's top score beats an out-of-scope one's (1.0 = a threshold
                     can split them perfectly, 0.5 = no better than a coin)

"Top score" is the best cosine among the SERVABLE candidates (`best_live`), before fusion, rerank and return_k —
exactly what the service's answer gate compares with `min_score`. The gate never drops passages, so what an
answered question receives does not depend on the threshold: the sweep below is exact, whatever the fusion,
the reranker or k.
"""
from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from daleel.domain.knowledge import KnowledgeStatus
from daleel.evaluation.dataset import EvalItem, EvidenceRef


@dataclass(frozen=True, slots=True)
class Retrieved:
    """One returned passage, as much of it as the metrics need."""
    document_code: str
    section: str | None
    score: float
    text: str


@dataclass(frozen=True, slots=True)
class ItemRun:
    """What one search returned for one evaluation item (no threshold applied)."""
    item: EvalItem
    passages: tuple[Retrieved, ...]
    best_live: float                    # best servable candidate's cosine (-1.0 = no candidate at all)
    ms: float

    @property
    def top_score(self) -> float:
        """What a threshold acts on: answered ⇔ top_score >= min_score (the returned passages may score lower)."""
        return self.best_live


def _is(ref: EvidenceRef, p: Retrieved) -> bool:
    return p.document_code == ref.document_code and p.section == ref.section


def is_gold(item: EvalItem, p: Retrieved) -> bool:
    return any(_is(ref, p) for group in item.evidence for ref in group)


def covers_all(item: EvalItem, passages: Sequence[Retrieved]) -> bool:
    return all(any(_is(ref, p) for ref in group for p in passages) for group in item.evidence)


def reciprocal_rank(item: EvalItem, passages: Sequence[Retrieved]) -> float:
    return next((1.0 / rank for rank, p in enumerate(passages, 1) if is_gold(item, p)), 0.0)


def context_recall(item: EvalItem, passages: Sequence[Retrieved]) -> float:
    if not item.must_contain:
        return 1.0
    text = "\n".join(p.text for p in passages)
    return sum(m in text for m in item.must_contain) / len(item.must_contain)


def context_precision(item: EvalItem, passages: Sequence[Retrieved]) -> float:
    return sum(is_gold(item, p) for p in passages) / len(passages) if passages else 0.0


def separation_auc(in_scope: Sequence[float], out_of_scope: Sequence[float]) -> float | None:
    if not in_scope or not out_of_scope:
        return None
    wins = sum(1.0 if a > b else 0.5 if a == b else 0.0 for a in in_scope for b in out_of_scope)
    return wins / (len(in_scope) * len(out_of_scope))


def _mean(values: Sequence[float]) -> float | None:
    return round(statistics.fmean(values), 4) if values else None


def _pct(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 1)


def summarise(runs: Sequence[ItemRun]) -> dict[str, float | int | None]:
    """Threshold-free quality of one group of runs."""
    found = [r for r in runs if r.item.expected is KnowledgeStatus.FOUND]
    absent = [r for r in runs if r.item.expected is KnowledgeStatus.NO_SOURCE]
    return {
        "in_scope": len(found),
        "out_of_scope": len(absent),
        "hit@1": _mean([float(bool(r.passages) and is_gold(r.item, r.passages[0])) for r in found]),
        "recall@k": _mean([float(covers_all(r.item, r.passages)) for r in found]),
        "mrr": _mean([reciprocal_rank(r.item, r.passages) for r in found]),
        "context_recall": _mean([context_recall(r.item, r.passages) for r in found]),
        "context_precision": _mean([context_precision(r.item, r.passages) for r in found]),
        "separation_auc": (None if (auc := separation_auc([r.top_score for r in found],
                                                          [r.top_score for r in absent])) is None
                           else round(auc, 4)),
        "top_score_in_scope_min": round(min(r.top_score for r in found), 4) if found else None,
        "top_score_in_scope_median": round(statistics.median(r.top_score for r in found), 4) if found else None,
        "top_score_out_of_scope_median": (round(statistics.median(r.top_score for r in absent), 4)
                                          if absent else None),
        "top_score_out_of_scope_max": round(max(r.top_score for r in absent), 4) if absent else None,
        "latency_ms_p50": _pct([r.ms for r in runs], 0.5),
        "latency_ms_p95": _pct([r.ms for r in runs], 0.95),
    }


def sweep(runs: Sequence[ItemRun], thresholds: Sequence[float]) -> list[dict[str, float]]:
    """What each candidate `min_score` WOULD do on these runs — exactly, as the service applies it: a question is
    answered ⇔ its top score (best_live) >= t, and then it receives the same passages whatever t is.

    answered_correct  in-scope questions answered AND with all their evidence
    answered_wrong    in-scope questions answered but missing evidence (the dangerous kind)
    missed            in-scope questions turned into no_source
    abstained_ok      out-of-scope questions correctly turned into no_source
    precision         context precision of the passages that survive, over answered in-scope questions
    """
    found = [r for r in runs if r.item.expected is KnowledgeStatus.FOUND]
    absent = [r for r in runs if r.item.expected is KnowledgeStatus.NO_SOURCE]
    rows = []
    for t in thresholds:
        answered = [r for r in found if r.top_score >= t]
        correct = [r for r in answered if covers_all(r.item, r.passages)]
        rows.append({
            "threshold": round(t, 3),
            "answered_correct": round(len(correct) / len(found), 4) if found else 0.0,
            "answered_wrong": round((len(answered) - len(correct)) / len(found), 4) if found else 0.0,
            "missed": round((len(found) - len(answered)) / len(found), 4) if found else 0.0,
            "abstained_ok": round(sum(r.top_score < t for r in absent) / len(absent), 4) if absent else 0.0,
            "precision": _mean([context_precision(r.item, r.passages) for r in answered]) or 0.0,
        })
    return rows
