"""`retrieve` (used by the evaluation): best_live is EXACTLY the number the threshold gates — on the real documents."""
from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from qdrant_client import QdrantClient
from sqlalchemy import update

from daleel.db.models import DocumentVersion
from daleel.db.session import Database
from daleel.domain.enums import ApprovalStatus
from daleel.domain.knowledge import KnowledgeQuery, KnowledgeStatus
from daleel.rag.index import VectorIndex
from tests.integration.knowledge_setup import index, ingest_docs, knowledge

pytestmark = pytest.mark.skipif(shutil.which("pdftohtml") is None, reason="poppler not installed")

QUERIES = [KnowledgeQuery(question="هل مسموح بالحيوانات الأليفة في المشروع؟"),
           KnowledgeQuery(question="ماذا يحدث إذا ألغيت الحجز بعد توقيع العقد؟", original_text="لو لغيت بعد ما مضيت؟"),
           KnowledgeQuery(question="هل يوجد مطعم سوشي داخل المشروع؟")]          # out of scope: still has a best


@pytest.fixture
def qdrant() -> Iterator[QdrantClient]:
    client = QdrantClient(location=":memory:")
    yield client
    client.close()


@pytest.fixture
async def idx(seeded_db: Database, tmp_path: Path, qdrant: QdrantClient) -> VectorIndex:
    i = index(qdrant)
    await ingest_docs(seeded_db, tmp_path, i)
    return i


@pytest.mark.parametrize("query", QUERIES, ids=["pets", "after_signing", "sushi"])
async def test_no_source_happens_exactly_below_best_live(
        seeded_db: Database, idx: VectorIndex, query: KnowledgeQuery) -> None:
    best = (await knowledge(seeded_db, idx, min_score=-1.0).retrieve(query)).best_live
    assert best is not None
    at = knowledge(seeded_db, idx, min_score=best)
    found = await at.retrieve(query)
    assert found.result.status is KnowledgeStatus.FOUND and found.best_live == best    # the gate does not move it
    assert await at.search(query) == found.result                                   # search = retrieve's result
    above = await knowledge(seeded_db, idx, min_score=best + 1e-6).retrieve(query)
    assert above.result.status is KnowledgeStatus.NO_SOURCE


@pytest.mark.parametrize("query", QUERIES, ids=["pets", "after_signing", "sushi"])
async def test_the_gate_never_drops_a_passage(seeded_db: Database, idx: VectorIndex, query: KnowledgeQuery) -> None:
    ungated = await knowledge(seeded_db, idx, min_score=-1.0, return_k=4).retrieve(query)
    assert ungated.best_live is not None
    gated = await knowledge(seeded_db, idx, min_score=ungated.best_live, return_k=4).retrieve(query)
    assert gated == ungated                                   # same passages, even those scoring under the gate


async def test_vectors_mysql_refuses_never_count(seeded_db: Database, idx: VectorIndex) -> None:
    async with seeded_db.session() as s:
        await s.execute(update(DocumentVersion).values(status=ApprovalStatus.EXPIRED))
        await s.commit()
    gone = await knowledge(seeded_db, idx, min_score=-1.0).retrieve(QUERIES[0])
    assert gone.best_live is None and gone.result.status is KnowledgeStatus.NO_SOURCE
