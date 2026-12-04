"""KnowledgeService with a reranker, on the real FAQ + booking terms (a fake grader: no network)."""
from __future__ import annotations

import shutil
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from daleel.core.config import RagSettings
from daleel.db.session import Database
from daleel.domain.knowledge import KnowledgeQuery, KnowledgeStatus, Passage
from daleel.rag.index import VectorIndex
from daleel.rag.rerank import Reranker
from daleel.services.knowledge import KnowledgeService
from daleel.services.leads import ProjectDirectory
from tests.integration.knowledge_setup import CLOCK, index, ingest_docs

pytestmark = pytest.mark.skipif(shutil.which("pdftohtml") is None, reason="poppler not installed")

AFTER_SIGNING = KnowledgeQuery(question="ماذا يحدث إذا ألغيت الحجز بعد توقيع العقد؟")


class Grader:
    """Grades 3 the sections containing `wanted`, 0 the rest — or fails (returns None) when `wanted` is None."""

    def __init__(self, wanted: str | None) -> None:
        self.wanted, self.seen = wanted, 0

    async def relevance(self, query: Sequence[str], passages: Sequence[Passage]) -> list[int] | None:
        self.seen = len(passages)
        if self.wanted is None:
            return None
        return [3 if self.wanted in (p.citation.section or "") else 0 for p in passages]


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


def service(db: Database, idx: VectorIndex, grader: Reranker | None) -> KnowledgeService:
    rag = RagSettings(min_score=-1.0, return_k=3, rerank_pool=6)
    return KnowledgeService(db, CLOCK, ProjectDirectory(db, "DALEEL"), idx, rag, reranker=grader)


async def test_the_pool_is_graded_and_only_relevant_passages_come_back(seeded_db: Database, idx: VectorIndex) -> None:
    grader = Grader("الإلغاء بعد")
    res = await service(seeded_db, idx, grader).search(AFTER_SIGNING)
    assert 3 < grader.seen <= 6                                     # graded more than it returns
    assert res.status is KnowledgeStatus.FOUND and res.passages
    assert all("الإلغاء بعد" in (p.citation.section or "") for p in res.passages)   # the 0s were dropped
    assert all(0 < p.score <= 1 for p in res.passages)             # the score shown is still the cosine


async def test_a_failed_reranker_gives_the_fused_order(seeded_db: Database, idx: VectorIndex) -> None:
    plain = await service(seeded_db, idx, None).search(AFTER_SIGNING)
    failed = await service(seeded_db, idx, Grader(None)).search(AFTER_SIGNING)
    assert [p.citation.section for p in failed.passages] == [p.citation.section for p in plain.passages]
