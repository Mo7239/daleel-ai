"""KnowledgeService against the real FAQ + booking terms: what may reach a customer, and what never does."""
from __future__ import annotations

import shutil
import uuid
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from langchain_core.documents import Document
from qdrant_client import QdrantClient
from sqlalchemy import update

from daleel.db.models import DocumentVersion
from daleel.db.session import Database
from daleel.domain.enums import ApprovalStatus
from daleel.domain.knowledge import KnowledgeQuery, KnowledgeStatus
from daleel.rag.index import VectorIndex
from tests.integration.knowledge_setup import index, ingest_docs, knowledge

pytestmark = pytest.mark.skipif(shutil.which("pdftohtml") is None, reason="poppler not installed")

PETS = "هل مسموح بالحيوانات الأليفة في المشروع؟"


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


async def test_answers_from_the_faq_with_a_citation(seeded_db: Database, idx: VectorIndex) -> None:
    res = await knowledge(seeded_db, idx).search(KnowledgeQuery(question=PETS))
    assert res.status is KnowledgeStatus.FOUND and 1 <= len(res.passages) <= 3
    top = res.passages[0]
    assert "الحيوانات الأليفة" in (top.citation.section or "")
    assert (top.citation.document, top.citation.document_code, top.citation.version) == \
        ("الأسئلة الشائعة", "EXT-03", "1.0")
    assert top.citation.page is not None and top.score > 0
    assert [p.score for p in res.passages] == sorted((p.score for p in res.passages), reverse=True)


async def test_the_customers_own_words_rescue_a_poor_rewrite(seeded_db: Database, idx: VectorIndex) -> None:
    svc = knowledge(seeded_db, idx, min_score=0.3)
    poor = KnowledgeQuery(question="blorf zzq quux")
    assert (await svc.search(poor)).status is KnowledgeStatus.NO_SOURCE
    both = KnowledgeQuery(question="blorf zzq quux", original_text="الحيوانات الأليفة مسموحة؟")
    res = await svc.search(both)
    assert res.status is KnowledgeStatus.FOUND and res.passages[0].citation.document_code == "EXT-03"


async def test_below_the_threshold_is_no_source(seeded_db: Database, idx: VectorIndex) -> None:
    res = await knowledge(seeded_db, idx, min_score=0.99).search(KnowledgeQuery(question=PETS))
    assert res.status is KnowledgeStatus.NO_SOURCE and res.passages == ()


async def test_a_version_expired_in_mysql_is_never_served_even_if_its_vectors_remain(
        seeded_db: Database, idx: VectorIndex) -> None:
    async with seeded_db.session() as s:
        await s.execute(update(DocumentVersion).values(status=ApprovalStatus.EXPIRED))
        await s.commit()
    assert await idx.count() > 0                                       # vectors still there...
    res = await knowledge(seeded_db, idx).search(KnowledgeQuery(question=PETS))
    assert res.status is KnowledgeStatus.NO_SOURCE                     # ...but MySQL decides


async def test_a_version_past_its_valid_until_date_is_not_served(
        seeded_db: Database, tmp_path: Path, qdrant: QdrantClient) -> None:
    i = index(qdrant)
    await ingest_docs(seeded_db, tmp_path, i, valid_until=date(2026, 10, 1))   # clock says 2026-10-30
    res = await knowledge(seeded_db, i).search(KnowledgeQuery(question=PETS))
    assert res.status is KnowledgeStatus.NO_SOURCE


async def test_orphan_vectors_never_reach_the_customer(seeded_db: Database, idx: VectorIndex) -> None:
    await idx.add([Document(page_content=PETS + " نعم بدون أي شروط", metadata={
        "document_code": "EXT-03", "document_version_id": str(uuid.uuid4()), "audience": "external"})],
        [uuid.uuid4()])                                                # closest possible text, but no MySQL row
    res = await knowledge(seeded_db, idx).search(KnowledgeQuery(question=PETS))
    assert all("بدون أي شروط" not in p.text for p in res.passages)


async def test_late_payment_returns_the_whole_section_even_when_it_was_split(
        seeded_db: Database, tmp_path: Path, qdrant: QdrantClient) -> None:
    """The fine (1% monthly) and the consequence (contract termination) sit in different pieces of
    "رابعا: السداد" once it is split; the customer must get both, and the section only once."""
    i = index(qdrant)
    await ingest_docs(seeded_db, tmp_path, i, chunk_tokens=(60, 80))        # forces the section to split
    res = await knowledge(seeded_db, i).search(KnowledgeQuery(question="إيه اللي بيحصل لو اتأخرت في السداد؟",
                                                              original_text="لو اتأخرت في قسط هيحصل إيه؟"))
    payment = [p for p in res.passages if p.citation.section == "رابعا: السداد"]
    assert len(payment) == 1                                            # one passage, not one per piece
    text = payment[0].text
    assert "غرامة تأخير قدرها 1% شهريا" in text and "فسخ العقد" in text  # rule + consequence together
    assert text.count("غرامة تأخير") == 1                               # the overlap is not repeated


async def test_a_huge_section_returns_the_hit_and_its_neighbours_only(
        seeded_db: Database, tmp_path: Path, qdrant: QdrantClient) -> None:
    i = index(qdrant)
    await ingest_docs(seeded_db, tmp_path, i, chunk_tokens=(20, 25))        # "أولا: الحجز" → many small pieces
    query = KnowledgeQuery(question="أولا: الحجز")
    whole = await knowledge(seeded_db, i, section_max_tokens=1200).search(query)
    small = knowledge(seeded_db, i, chunk_target_tokens=100, chunk_max_tokens=200, section_max_tokens=200)
    capped = await small.search(query)
    booking = next(p for p in whole.passages if p.citation.section == "أولا: الحجز")
    piece = next(p for p in capped.passages if p.citation.section == "أولا: الحجز")
    assert len(piece.text) < len(booking.text)                          # capped: a window, not the whole section


async def test_at_most_return_k_passages(seeded_db: Database, idx: VectorIndex) -> None:
    res = await knowledge(seeded_db, idx, retrieve_k=8, return_k=2).search(
        KnowledgeQuery(question="شروط الحجز والإلغاء"))
    assert res.status is KnowledgeStatus.FOUND and len(res.passages) == 2
