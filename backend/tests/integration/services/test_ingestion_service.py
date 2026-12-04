"""IngestionService: approved → chunks in MySQL + vectors in Qdrant → ACTIVE, with a safe switch between versions."""
from __future__ import annotations

import shutil
import uuid
from collections.abc import Iterator, Sequence
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from langchain_core.documents import Document
from qdrant_client import QdrantClient
from sqlalchemy import func, select

from daleel.core.clock import FixedClock
from daleel.core.config import BACKEND_DIR
from daleel.core.errors import ConfigurationError, Conflict, DaleelError, DependencyUnavailable, ValidationFailed
from daleel.db.models import AuditLog, Chunk, DocumentVersion
from daleel.db.session import Database
from daleel.domain.enums import ApprovalStatus, DocumentAudience, IngestionStatus
from daleel.rag.chunker import Chunker, approx_tokens
from daleel.rag.embeddings import HashingEmbeddings
from daleel.rag.extract import PdfExtractor
from daleel.rag.index import VectorIndex
from daleel.services.documents import DocumentRegistry
from daleel.services.ingestion import IngestionService
from daleel.services.leads import ProjectDirectory

pytestmark = pytest.mark.skipif(shutil.which("pdftohtml") is None, reason="poppler not installed")

CAIRO = ZoneInfo("Africa/Cairo")
EXTERNAL = BACKEND_DIR.parent / "data" / "documents" / "external"
FAQ, TERMS = next(EXTERNAL.glob("03_*.pdf")), next(EXTERNAL.glob("04_*.pdf"))


class FlakyIndex(VectorIndex):
    """Fails on add while `broken` is set — simulates Qdrant / the embedding API going down mid-ingestion."""
    broken = False
    error: DaleelError = DependencyUnavailable(reason="indexing failed")

    async def add(self, docs: Sequence[Document], ids: Sequence[uuid.UUID]) -> None:
        if self.broken:
            raise self.error
        await super().add(docs, ids)


@pytest.fixture
def qdrant() -> Iterator[QdrantClient]:
    client = QdrantClient(location=":memory:")          # a real Qdrant engine, in memory, per test
    yield client
    client.close()


@pytest.fixture
def root(tmp_path: Path) -> Path:
    shutil.copy(FAQ, tmp_path / "faq_v1.pdf")
    shutil.copy(TERMS, tmp_path / "faq_v2.pdf")          # a different file plays "the edited FAQ"
    return tmp_path


def parts(db: Database, root: Path, qdrant: QdrantClient) -> tuple[DocumentRegistry, IngestionService, FlakyIndex]:
    clock = FixedClock(datetime(2026, 10, 30, 12, 0, tzinfo=CAIRO), CAIRO)
    projects = ProjectDirectory(db, "DALEEL")
    index = FlakyIndex(qdrant, "test_chunks", HashingEmbeddings(128), 128)
    svc = IngestionService(db, clock, projects, root, PdfExtractor(),
                           Chunker(target_tokens=400, max_tokens=600, overlap=0.15, count=approx_tokens), index)
    return DocumentRegistry(db, clock, projects, root), svc, index


async def register(reg: DocumentRegistry, file: str, label: str, *, approve: bool = True) -> None:
    await reg.register(code="EXT-03", title_ar="الأسئلة الشائعة", audience=DocumentAudience.EXTERNAL,
                       file=file, label=label)
    if approve:
        await reg.approve("EXT-03")


async def versions(db: Database) -> list[tuple[int, ApprovalStatus, IngestionStatus]]:
    async with db.session() as s:
        rows = await s.execute(select(DocumentVersion.version_no, DocumentVersion.status,
                                      DocumentVersion.ingestion_status).order_by(DocumentVersion.version_no))
        return [tuple(r) for r in rows.all()]         # type: ignore[misc]


async def chunk_count(db: Database) -> int:
    async with db.session() as s:
        return int(await s.scalar(select(func.count()).select_from(Chunk)) or 0)


# ---------------------------------------------------------------- tests
async def test_approved_version_becomes_active_with_matching_chunks_and_vectors(
        seeded_db: Database, root: Path, qdrant: QdrantClient) -> None:
    reg, svc, index = parts(seeded_db, root, qdrant)
    await register(reg, "faq_v1.pdf", "1.0")
    rep = await svc.ingest("ext-03")
    assert (rep.code, rep.version_no, rep.chunks, rep.superseded) == ("EXT-03", 1, 40, ())
    assert await versions(seeded_db) == [(1, ApprovalStatus.ACTIVE, IngestionStatus.DONE)]
    assert await chunk_count(seeded_db) == await index.count() == 40
    async with seeded_db.session() as s:
        assert "document.activate" in set(await s.scalars(select(AuditLog.action)))
    hit = (await index.search("الحيوانات الأليفة", 1))[0]
    assert hit.metadata["document_code"] == "EXT-03" and hit.metadata["audience"] == "external"
    async with seeded_db.session() as s:
        stored = await s.get(Chunk, hit.chunk_id)                   # the vector's id IS the MySQL chunk id
    assert stored is not None and "الحيوانات الأليفة" in stored.text


async def test_unapproved_or_non_indexed_documents_are_refused(
        seeded_db: Database, root: Path, qdrant: QdrantClient) -> None:
    reg, svc, _ = parts(seeded_db, root, qdrant)
    await register(reg, "faq_v1.pdf", "1.0", approve=False)
    with pytest.raises(Conflict, match="معتمدة"):
        await svc.ingest("EXT-03")
    await reg.register(code="EXT-11", title_ar="كشف الوحدات", audience=DocumentAudience.EXTERNAL,
                       file="faq_v2.pdf", label="x")
    with pytest.raises(ValidationFailed):
        await svc.ingest("EXT-11")


async def test_rerun_replaces_instead_of_duplicating(
        seeded_db: Database, root: Path, qdrant: QdrantClient) -> None:
    reg, svc, index = parts(seeded_db, root, qdrant)
    await register(reg, "faq_v1.pdf", "1.0")
    index.broken = True
    with pytest.raises(DependencyUnavailable):
        await svc.ingest("EXT-03")
    assert await versions(seeded_db) == [(1, ApprovalStatus.APPROVED, IngestionStatus.FAILED)]
    index.broken = False
    await svc.ingest("EXT-03")                                   # retry after the failure
    assert await chunk_count(seeded_db) == await index.count() == 40


async def test_failed_new_version_keeps_the_old_one_live(
        seeded_db: Database, root: Path, qdrant: QdrantClient) -> None:
    reg, svc, index = parts(seeded_db, root, qdrant)
    await register(reg, "faq_v1.pdf", "1.0")
    await svc.ingest("EXT-03")
    await register(reg, "faq_v2.pdf", "1.1")
    index.broken = True
    with pytest.raises(DependencyUnavailable):
        await svc.ingest("EXT-03")
    assert await versions(seeded_db) == [(1, ApprovalStatus.ACTIVE, IngestionStatus.DONE),
                                         (2, ApprovalStatus.APPROVED, IngestionStatus.FAILED)]
    async with seeded_db.session() as s:
        v1 = await s.scalar(select(DocumentVersion.id).where(DocumentVersion.version_no == 1))
    assert v1 is not None and await index.count(v1) == 40


async def test_successful_new_version_expires_the_old_one_and_its_vectors(
        seeded_db: Database, root: Path, qdrant: QdrantClient) -> None:
    reg, svc, index = parts(seeded_db, root, qdrant)
    await register(reg, "faq_v1.pdf", "1.0")
    await svc.ingest("EXT-03")
    await register(reg, "faq_v2.pdf", "1.1")
    rep = await svc.ingest("EXT-03")
    assert rep.superseded == (1,)
    statuses = await versions(seeded_db)
    assert [(n, st) for n, st, _ in statuses] == [(1, ApprovalStatus.EXPIRED), (2, ApprovalStatus.ACTIVE)]
    assert await index.count() == rep.chunks                     # only v2's vectors remain


async def test_reconcile_removes_orphan_vectors(seeded_db: Database, root: Path, qdrant: QdrantClient) -> None:
    reg, svc, index = parts(seeded_db, root, qdrant)
    await register(reg, "faq_v1.pdf", "1.0")
    await svc.ingest("EXT-03")
    await index.add([Document(page_content="بقايا", metadata={"document_version_id": str(uuid.uuid4()),
                                                              "audience": "external"})], [uuid.uuid4()])
    rep = await svc.reconcile()
    assert (rep.removed, rep.missing) == (1, ())
    assert (await svc.reconcile()).removed == 0 and await index.count() == 40


async def test_wiped_vectors_are_reported_and_rebuilt_by_reindex(
        seeded_db: Database, root: Path, qdrant: QdrantClient) -> None:
    reg, svc, index = parts(seeded_db, root, qdrant)
    await register(reg, "faq_v1.pdf", "1.0")
    await svc.ingest("EXT-03")
    await index.delete_except_versions([])                       # the vector store lost everything
    assert (await svc.reconcile()).missing == ("EXT-03 v1",)
    rebuilt = await svc.reindex()
    assert len(rebuilt) == 1 and not isinstance(rebuilt[0], str) and rebuilt[0].chunks == 40
    assert await index.count() == await chunk_count(seeded_db) == 40
    assert await versions(seeded_db) == [(1, ApprovalStatus.ACTIVE, IngestionStatus.DONE)]   # never left ACTIVE
    assert await svc.reindex() == []                             # nothing missing → nothing done


async def test_a_configuration_error_stops_the_batch_at_the_first_document(
        seeded_db: Database, root: Path, qdrant: QdrantClient) -> None:
    reg, svc, index = parts(seeded_db, root, qdrant)
    await register(reg, "faq_v1.pdf", "1.0")
    await reg.register(code="EXT-04", title_ar="الشروط", audience=DocumentAudience.EXTERNAL,
                       file="faq_v2.pdf", label="1.0")
    await reg.approve("EXT-04")
    index.broken, index.error = True, ConfigurationError("مفتاح OpenAI مرفوض")
    out = await svc.ingest_pending()
    assert len(out) == 1 and isinstance(out[0], str) and "وقفت هنا" in out[0]   # EXT-04 was not even tried
    assert sorted(st.value for _, _, st in await versions(seeded_db)) == ["failed", "pending"]   # one tried, one not


async def test_ingest_pending_processes_every_approved_version(
        seeded_db: Database, root: Path, qdrant: QdrantClient) -> None:
    reg, svc, _ = parts(seeded_db, root, qdrant)
    await register(reg, "faq_v1.pdf", "1.0")
    out = await svc.ingest_pending()
    assert len(out) == 1 and not isinstance(out[0], str) and out[0].chunks == 40
    assert await svc.ingest_pending() == []
