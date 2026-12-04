"""IngestionService — turns an APPROVED document version into searchable chunks, then makes it the live version.

Order matters because MySQL and Qdrant can't share one transaction:
  1. mark PROCESSING                       (MySQL)
  2. load sections (DaleelPdfLoader) + split (LangChain splitter)   (local, off the event loop)
  3. store the chunks                      (MySQL, one transaction; re-runs replace, never duplicate)
  4. embed + store the vectors            (LangChain QdrantVectorStore; re-runs overwrite the same ids)
  5. switch: this version ACTIVE, the previous one EXPIRED   (MySQL, one transaction)
  6. drop the previous version's vectors   (Qdrant; best effort — `reconcile` repairs a failure)
A failure in 2-4 marks the new version FAILED and leaves the old one live: a document never disappears from search.
Even stale vectors are harmless: retrieval re-checks every hit against MySQL (active + external) before using it.

Repair tools: `reconcile` removes vectors no live version owns and reports live versions that have none;
`reindex` rebuilds the vectors of those live versions (e.g. after the vector store was wiped).
"""
from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from langchain_core.documents import Document as LcDocument  # LangChain's; `Document` here is our DB model
from sqlalchemy import delete, select, update

from daleel.core.clock import Clock
from daleel.core.errors import ConfigurationError, Conflict, DaleelError, NotFound, ValidationFailed
from daleel.core.logging import get_logger
from daleel.db.models import AuditLog, Chunk, Document, DocumentVersion
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.enums import ActorType, ApprovalStatus, IngestionStatus
from daleel.rag.chunker import ChunkDraft, Chunker
from daleel.rag.extract import PdfExtractor
from daleel.rag.index import VectorIndex
from daleel.rag.loader import DaleelPdfLoader
from daleel.repositories.documents import DocumentRepository
from daleel.services.leads import ProjectDirectory

log = get_logger(__name__)

_STALE_PROCESSING = timedelta(minutes=15)       # a PROCESSING mark older than this is a crashed run, not a live one
_EMBED_BATCH = 16                               # chunks per embedding request: progress moves once per batch

# (step, done, total) while a version is being prepared — step: "read" | "embed" | "activate"
Progress = Callable[[str, int, int], None]


@dataclass(frozen=True, slots=True)
class IngestReport:
    """Result of one successful ingestion (printed by the CLI)."""
    code: str                                   # "EXT-03"
    version_no: int                             # the version that is now live
    chunks: int                                 # chunks stored in MySQL = vectors stored in Qdrant
    superseded: tuple[int, ...]                 # version numbers that stopped being live


@dataclass(frozen=True, slots=True)
class ReconcileReport:
    """Result of `reconcile` (printed by the CLI)."""
    removed: int                                # vectors deleted because no live version owns them
    missing: tuple[str, ...]                    # live versions with NO vectors ("EXT-03 v1") → run `reindex`


class IngestionService:
    def __init__(self, db: Database, clock: Clock, projects: ProjectDirectory, data_dir: Path,
                 extractor: PdfExtractor, chunker: Chunker, index: VectorIndex) -> None:
        self._db, self._clock, self._projects, self._root = db, clock, projects, data_dir.resolve()
        self._extractor, self._chunker, self._index = extractor, chunker, index

    # ================================================================ public
    async def ingest(self, code: str, version_no: int | None = None, *, actor_id: str | None = None,
                     progress: Progress | None = None, project_id: uuid.UUID | None = None) -> IngestReport:
        """`project_id` None → the main project (document codes are per project: EXT-01 exists in each)."""
        version_id, doc_code, v_no, file_uri = await self._start(code, version_no, project_id)
        try:
            chunks = await self._index_version(version_id, doc_code, file_uri, progress)
        except Exception as exc:
            await self._fail(version_id, exc)
            raise
        if progress:
            progress("activate", chunks, chunks)
        old = await self._activate(version_id, actor_id)
        try:
            await self._index.delete_versions([vid for vid, _ in old])
        except Exception as exc:                  # harmless: MySQL no longer serves them; `reconcile` cleans up
            log.warning("old_vectors_not_deleted", code=doc_code, error=type(exc).__name__)
        log.info("document_ingested", code=doc_code, version_no=v_no, chunks=chunks)
        return IngestReport(code=doc_code, version_no=v_no, chunks=chunks, superseded=tuple(n for _, n in old))

    async def ingest_pending(self, *, actor_id: str | None = None) -> list[IngestReport | str]:
        """Every APPROVED version waiting for ingestion.

        One document's failure doesn't stop the others — except a configuration error (bad API key, missing
        poppler): it would fail every document the same way, so the run stops at the first one.
        """
        out: list[IngestReport | str] = []
        for _, code, no, _, project_id in await self._versions(ApprovalStatus.APPROVED):
            try:
                out.append(await self.ingest(code, no, actor_id=actor_id, project_id=project_id))
            except ConfigurationError as exc:
                out.append(f"{code} v{no}: {exc.message_ar} (وقفت هنا — باقي المستندات هتفشل بنفس السبب)")
                break
            except DaleelError as exc:
                out.append(f"{code} v{no}: {exc.message_ar}")
        return out

    async def reindex(self) -> list[IngestReport | str]:
        """Rebuild the vectors of every ACTIVE version that has none (the vector store was wiped or recreated).

        Status stays ACTIVE throughout: MySQL already serves these versions, only their vectors are missing.
        """
        out: list[IngestReport | str] = []
        await self._index.ensure()
        for version_id, code, no, file_uri, _ in await self._versions(ApprovalStatus.ACTIVE):
            if await self._index.count(version_id): #كل الفيكتورز الخاصة بالفرجين دي خلي بالك لاني كنت فاهمها غلط
                continue
            try:
                chunks = await self._index_version(version_id, code, file_uri)
                out.append(IngestReport(code=code, version_no=no, chunks=chunks, superseded=()))
            except ConfigurationError as exc:
                out.append(f"{code} v{no}: {exc.message_ar}")
                break
            except DaleelError as exc:
                out.append(f"{code} v{no}: {exc.message_ar}")
        return out

    async def reconcile(self) -> ReconcileReport:
        """Delete vectors no ACTIVE version owns, and report ACTIVE versions that have no vectors at all."""
        live = await self._versions(ApprovalStatus.ACTIVE)
        await self._index.ensure()
        removed = await self._index.delete_except_versions([vid for vid, *_ in live])
        missing = [f"{code} v{no}" for vid, code, no, _, _ in live if not await self._index.count(vid)]
        return ReconcileReport(removed=removed, missing=tuple(missing))

    # ================================================================ steps
    async def _start(self, code: str, version_no: int | None,
                     project_id: uuid.UUID | None) -> tuple[uuid.UUID, str, int, str]:
        async with UnitOfWork(self._db) as uow:
            repo = DocumentRepository(uow.session)
            doc = await repo.by_code(project_id or await self._projects.project_id(), code, lock=True)
            if doc is None:
                raise NotFound(f"مفيش مستند بالكود {code.strip().upper()}.", code=code)
            if not doc.indexed:
                raise ValidationFailed("المستند ده مش بيدخل البحث (أرقامه من قاعدة البيانات).", code=doc.code)
            version = await (repo.version(doc.id, version_no) if version_no else repo.latest_version(doc.id))
            if version is None:
                raise NotFound("النسخة دي مش موجودة.", code=doc.code, version_no=version_no)
            if version.status is not ApprovalStatus.APPROVED:
                raise Conflict(f"النسخة لازم تكون معتمدة الأول (حالتها {version.status.value}).", code=doc.code)
            running_since = version.updated_at
            if (version.ingestion_status is IngestionStatus.PROCESSING
                    and self._clock.now_utc() - running_since < _STALE_PROCESSING):
                raise Conflict("النسخة دي بتتعمل لها ingestion دلوقتي.", code=doc.code)
            version.ingestion_status, version.ingestion_error = IngestionStatus.PROCESSING, None
            version.updated_at = self._clock.now_utc()
            await uow.commit()
            return version.id, doc.code, version.version_no, version.file_uri

    async def _versions(self, status: ApprovalStatus) -> list[tuple[uuid.UUID, str, int, str, uuid.UUID]]:
        """(version id, document code, version no, file, project) of indexed documents with `status`, in EVERY
        project (batch P1): `reconcile` keeps the vectors of all of them, not only the main project's."""
        async with self._db.session() as s:
            rows = await s.execute(
                select(DocumentVersion.id, Document.code, DocumentVersion.version_no, DocumentVersion.file_uri,
                       Document.project_id)
                .join(Document).where(Document.indexed.is_(True), DocumentVersion.status == status)
                .order_by(Document.project_id, Document.code, DocumentVersion.version_no))
            return [(r[0], r[1], r[2], r[3], r[4]) for r in rows.all()]

    async def _index_version(self, version_id: uuid.UUID, doc_code: str, file_uri: str,
                             progress: Progress | None = None) -> int:
        """Steps 2-4: PDF → chunks (MySQL) → vectors (Qdrant), in batches so `progress` can follow along.
        Returns the number of chunks."""
        if progress:
            progress("read", 0, 0)
        drafts = await asyncio.to_thread(self._prepare, self._root / file_uri)
        if not drafts:
            raise ValidationFailed("المستند مفيهوش نص يتقري.", code=doc_code)
        ids = await self._store_chunks(version_id, drafts)
        docs = [LcDocument(page_content=d.embed_text,
                           metadata={"document_code": doc_code, "document_version_id": str(version_id),
                                     "audience": "external", "page": d.page, "section": d.section_ar})
                for d in drafts]
        for start in range(0, len(docs), _EMBED_BATCH):
            if progress:
                progress("embed", start, len(docs))
            await self._index.add(docs[start:start + _EMBED_BATCH], ids[start:start + _EMBED_BATCH])
        return len(drafts)

    def _prepare(self, pdf: Path) -> list[ChunkDraft]:
        return self._chunker.chunk(DaleelPdfLoader(pdf, self._extractor).load())

    async def _store_chunks(self, version_id: uuid.UUID, drafts: list[ChunkDraft]) -> list[uuid.UUID]:
        async with UnitOfWork(self._db) as uow:
            await uow.session.execute(delete(Chunk).where(Chunk.document_version_id == version_id))   # re-run safe
            rows = [Chunk(document_version_id=version_id, ordinal=d.ordinal, page=d.page, section_ar=d.section_ar,
                          text=d.text, token_count=d.token_count) for d in drafts]
            uow.session.add_all(rows)
            await uow.flush()
            ids = [r.id for r in rows]
            await uow.commit()
            return ids

    async def _activate(self, version_id: uuid.UUID, actor_id: str | None) -> list[tuple[uuid.UUID, int]]:
        async with UnitOfWork(self._db) as uow:
            version = await uow.session.get(DocumentVersion, version_id)
            if version is None:
                raise NotFound(version_id=str(version_id))
            await DocumentRepository(uow.session).lock_document(version.document_id)
            old = (await uow.session.execute(select(DocumentVersion.id, DocumentVersion.version_no).where(
                DocumentVersion.document_id == version.document_id, DocumentVersion.id != version_id,
                DocumentVersion.status == ApprovalStatus.ACTIVE))).all()
            if old:
                await uow.session.execute(update(DocumentVersion).where(DocumentVersion.id.in_([o[0] for o in old]))
                                          .values(status=ApprovalStatus.EXPIRED))
            version.status, version.ingestion_status = ApprovalStatus.ACTIVE, IngestionStatus.DONE
            uow.session.add(AuditLog(occurred_at=self._clock.now_utc(), actor_type=ActorType.SYSTEM, actor_id=actor_id,
                                     action="document.activate", entity_type="document_version",
                                     entity_id=str(version_id), before={"status": "approved"},
                                     after={"status": "active", "superseded": [str(o[0]) for o in old]}))
            await uow.commit()
            return [(o[0], o[1]) for o in old]

    async def _fail(self, version_id: uuid.UUID, exc: Exception) -> None:
        reason = exc.message_ar if isinstance(exc, DaleelError) else type(exc).__name__
        async with UnitOfWork(self._db) as uow:
            version = await uow.session.get(DocumentVersion, version_id)
            if version is not None:
                version.ingestion_status, version.ingestion_error = IngestionStatus.FAILED, reason[:2000]
                await uow.commit()
        log.error("document_ingestion_failed", version_id=str(version_id), error=reason)
