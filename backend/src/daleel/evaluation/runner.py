"""Runs the evaluation questions through the REAL KnowledgeService (same code path as the agent's tool, through
`retrieve`: the same search, plus the best servable score the threshold is compared with).

The service runs with no threshold (min_score = -1) so every run records the raw ranking and scores; thresholds
are judged afterwards by the sweep. Three modes say what the agent sends:
  agent    rewrite + the customer's words, except for follow-ups (their raw words mean nothing alone)
  rewrite  the rewrite only
  raw      the customer's words only (shows what rewriting is worth — follow-ups are expected to fail)
"""
from __future__ import annotations

import time
from collections.abc import Sequence
from enum import StrEnum

from daleel.domain.knowledge import KnowledgeQuery
from daleel.evaluation.dataset import EvalItem
from daleel.evaluation.metrics import ItemRun, Retrieved
from daleel.services.knowledge import KnowledgeService


class Mode(StrEnum):
    AGENT = "agent"
    REWRITE = "rewrite"
    RAW = "raw"


def query_for(item: EvalItem, mode: Mode) -> KnowledgeQuery:
    match mode:
        case Mode.AGENT:
            return KnowledgeQuery(question=item.question,
                                  original_text=None if item.is_follow_up else item.original_text)
        case Mode.REWRITE:
            return KnowledgeQuery(question=item.question)
        case Mode.RAW:
            return KnowledgeQuery(question=item.original_text)


async def run_items(service: KnowledgeService, items: Sequence[EvalItem], mode: Mode) -> list[ItemRun]:
    """`service` must be built with min_score = -1 (no threshold): the sweep needs every score."""
    runs: list[ItemRun] = []
    for item in items:
        started = time.perf_counter()
        found = await service.retrieve(query_for(item, mode))      # the agent's search + best_live
        ms = (time.perf_counter() - started) * 1000
        runs.append(ItemRun(
            item=item, ms=round(ms, 1),
            best_live=found.best_live if found.best_live is not None else -1.0,
            passages=tuple(Retrieved(document_code=p.citation.document_code, section=p.citation.section,
                                     score=p.score, text=p.text) for p in found.result.passages)))
    return runs
