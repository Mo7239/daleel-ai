"""Evaluation building blocks: the question-set rules, the metrics, the query modes and the embedding cache."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from daleel.core.errors import DependencyUnavailable
from daleel.domain.knowledge import KnowledgeStatus
from daleel.evaluation.cache import CachedEmbeddings
from daleel.evaluation.dataset import EvalItem, EvalSet
from daleel.evaluation.metrics import (
    ItemRun,
    Retrieved,
    context_precision,
    context_recall,
    covers_all,
    reciprocal_rank,
    separation_auc,
    summarise,
    sweep,
)
from daleel.evaluation.runner import Mode, query_for
from daleel.rag.embeddings import HashingEmbeddings

PAY = {"document_code": "EXT-04", "section": "رابعا: السداد"}
FAQ23 = {"document_code": "EXT-03", "section": "23. ماذا يحدث في حالة التأخر في سداد الأقساط؟"}
CLUB = {"document_code": "EXT-12", "section": "عضوية النادي"}


def item(**over: Any) -> EvalItem:
    base: dict[str, Any] = {"id": "K01", "split": "calibration", "category": "direct", "difficulty": "easy",
                            "persona": "regular", "question": "ماذا يحدث إذا تأخرت في السداد؟",
                            "original_text": "لو اتأخرت هيحصل ايه؟", "expected": "found",
                            "evidence": [[PAY, FAQ23]], "must_contain": ["1% شهريا", "فسخ العقد"]}
    return EvalItem.model_validate(base | over)


def p(ref: dict[str, str], score: float, text: str = "") -> Retrieved:
    return Retrieved(ref["document_code"], ref["section"], score, text)


# ---------------------------------------------------------------- the question set
def test_found_needs_evidence_and_no_source_has_none() -> None:
    with pytest.raises(ValidationError):
        item(evidence=[])
    with pytest.raises(ValidationError):
        item(expected="no_source")                                    # still carries evidence
    assert item(expected="no_source", evidence=[], must_contain=[]).expected is KnowledgeStatus.NO_SOURCE


def test_duplicate_ids_are_refused() -> None:
    with pytest.raises(ValidationError):
        EvalSet(version="1", items=(item(), item()))


# ---------------------------------------------------------------- metrics
def test_any_section_of_a_group_counts_but_every_group_is_needed() -> None:
    one_group = item()
    assert covers_all(one_group, [p(FAQ23, 0.6)])                     # FAQ or terms: either covers the fact
    two_groups = item(evidence=[[PAY, FAQ23], [CLUB]])
    assert not covers_all(two_groups, [p(PAY, 0.6)])
    assert covers_all(two_groups, [p(PAY, 0.6), p(CLUB, 0.5)])


def test_rank_recall_and_precision() -> None:
    it = item()
    passages = [p(CLUB, 0.7), p(PAY, 0.6, "غرامة 1% شهريا ... فسخ العقد")]
    assert reciprocal_rank(it, passages) == 0.5                       # first gold at rank 2
    assert context_recall(it, passages) == 1.0
    assert context_precision(it, passages) == 0.5
    assert context_recall(it, [p(FAQ23, 0.6, "غرامة 1% شهريا")]) == 0.5   # the termination is missing


def test_separation_auc() -> None:
    assert separation_auc([0.6, 0.7], [0.2, 0.3]) == 1.0              # a threshold can split them
    assert separation_auc([0.3], [0.3]) == 0.5
    assert separation_auc([], [0.2]) is None


def test_sweep_shows_what_each_threshold_would_do() -> None:
    found = ItemRun(item(), (p(PAY, 0.62, "1% شهريا فسخ العقد"), p(CLUB, 0.40)), 0.62, 10.0)
    absent = ItemRun(item(id="K02", expected="no_source", evidence=[], must_contain=[]), (p(CLUB, 0.21),), 0.21, 9.0)
    low, mid, high = sweep([found, absent], [0.2, 0.3, 0.7])
    assert (low["answered_correct"], low["abstained_ok"], low["precision"]) == (1.0, 0.0, 0.5)
    assert (mid["answered_correct"], mid["abstained_ok"]) == (1.0, 1.0)  # the gap between 0.21 and 0.62
    assert (high["missed"], high["abstained_ok"]) == (1.0, 1.0)
    summary = summarise([found, absent])
    assert summary["recall@k"] == 1.0 and summary["separation_auc"] == 1.0


def test_the_gate_acts_on_the_best_servable_score_and_keeps_every_passage() -> None:
    """A reranker dropped the 0.55 candidate of an out-of-scope question; what came back scores 0.30. Production
    still answers it at 0.5 (0.55 passes the gate), so the sweep must not count it as abstained. And the gold
    passage at 0.45 still reaches the in-scope question at 0.5: the gate never drops passages."""
    absent = ItemRun(item(id="K02", expected="no_source", evidence=[], must_contain=[]), (p(CLUB, 0.30),), 0.55, 9.0)
    found = ItemRun(item(), (p(PAY, 0.45, "1% شهريا فسخ العقد"),), 0.52, 10.0)
    (row,) = sweep([found, absent], [0.5])
    assert row["abstained_ok"] == 0.0
    assert (row["answered_correct"], row["answered_wrong"], row["missed"]) == (1.0, 0.0, 0.0)
    assert summarise([found, absent])["separation_auc"] == 0.0                     # 0.52 < 0.55


# ---------------------------------------------------------------- modes
def test_follow_ups_never_send_the_raw_words_in_agent_mode() -> None:
    follow = item(conversation=["لو لغيت قبل العقد فلوسي بترجع؟"], original_text="طب ولو بعد ما مضيت؟")
    assert query_for(follow, Mode.AGENT).original_text is None
    assert query_for(item(), Mode.AGENT).original_text == "لو اتأخرت هيحصل ايه؟"
    assert query_for(follow, Mode.RAW).question == "طب ولو بعد ما مضيت؟"


# ---------------------------------------------------------------- cache
async def test_each_text_is_embedded_once_across_runs(tmp_path: Path) -> None:
    path = tmp_path / "cache.json"
    first = CachedEmbeddings(HashingEmbeddings(32), "hashing-32", path)
    a = await first.aembed_documents(["سؤال", "سؤال", "تاني"])
    assert first.misses == 2 and a[0] == a[1]
    first.flush()
    second = CachedEmbeddings(HashingEmbeddings(32), "hashing-32", path)
    assert await second.aembed_documents(["سؤال", "تاني"]) == [a[0], a[2]] and second.misses == 0
    other_model = CachedEmbeddings(HashingEmbeddings(32), "other-model", path)
    await other_model.aembed_documents(["سؤال"])
    assert other_model.misses == 1                                     # vectors are never shared across models


def test_operator_message_names_the_failing_dependency() -> None:
    err = DependencyUnavailable(reason="vector store unavailable", error="ConnectError")
    assert err.message_ar in err.for_operator() and "vector store unavailable" in err.for_operator()
    assert "vector store" not in err.to_dict()["message_ar"]          # the customer never sees internals
