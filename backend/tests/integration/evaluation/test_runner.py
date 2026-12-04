"""The runner drives the real KnowledgeService (no threshold) and its rankings are reproducible."""
from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from daleel.db.session import Database
from daleel.evaluation.dataset import EvalItem
from daleel.evaluation.metrics import summarise
from daleel.evaluation.runner import Mode, run_items
from tests.integration.knowledge_setup import index, ingest_docs, knowledge

pytestmark = pytest.mark.skipif(shutil.which("pdftohtml") is None, reason="poppler not installed")

ITEMS = [
    EvalItem.model_validate({
        "id": "K01", "split": "calibration", "category": "direct", "difficulty": "easy", "persona": "regular",
        "question": "هل يسمح بتربية الحيوانات الأليفة في المشروع؟", "original_text": "ينفع أربي قطة؟",
        "expected": "found", "must_contain": ["يسمح بتربية الحيوانات الأليفة"],
        "evidence": [[{"document_code": "EXT-03", "section": "17. هل يسمح بتربية الحيوانات الأليفة؟"}]]}),
    EvalItem.model_validate({
        "id": "K02", "split": "calibration", "category": "follow_up", "difficulty": "hard", "persona": "regular",
        "conversation": ["لو لغيت قبل العقد فلوسي بترجع؟"], "question": "ماذا يحدث إذا ألغيت الحجز بعد توقيع العقد؟",
        "original_text": "طب ولو بعد ما مضيت؟", "expected": "found", "must_contain": ["10%"],
        "evidence": [[{"document_code": "EXT-04", "section": "ثالثا: الإلغاء بعد التعاقد"}]]}),
    EvalItem.model_validate({
        "id": "K03", "split": "calibration", "category": "out_of_scope", "difficulty": "easy", "persona": "regular",
        "question": "هل يوجد مطعم سوشي داخل المشروع؟", "original_text": "عندكم سوشي؟", "expected": "no_source"}),
]


@pytest.fixture
def qdrant() -> Iterator[QdrantClient]:
    client = QdrantClient(location=":memory:")
    yield client
    client.close()


async def test_runs_score_every_item_and_repeat_identically(
        seeded_db: Database, tmp_path: Path, qdrant: QdrantClient) -> None:
    idx = index(qdrant)
    await ingest_docs(seeded_db, tmp_path, idx)
    service = knowledge(seeded_db, idx, min_score=-1.0)
    first = await run_items(service, ITEMS, Mode.AGENT)
    second = await run_items(service, ITEMS, Mode.AGENT)
    assert [[(p.document_code, p.section, p.score) for p in r.passages] for r in first] == \
        [[(p.document_code, p.section, p.score) for p in r.passages] for r in second]      # reproducible
    assert all(r.passages for r in first)                              # no threshold: out-of-scope still ranked
    assert all(r.best_live == r.top_score > -1.0 for r in first)
    assert all(p.score <= r.best_live + 1e-4 for r in first for p in r.passages)   # nothing beats the best (±rounding)
    summary = summarise(first)
    assert summary["in_scope"] == 2 and summary["out_of_scope"] == 1
    assert summary["recall@k"] is not None and summary["separation_auc"] is not None
