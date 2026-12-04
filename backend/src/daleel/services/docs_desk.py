"""The admin dashboard's "المستندات" (batch A1): the files Daleel answers from, a new version or a new document,
and what the agent will actually read.

    the board       every document of the project in three groups: Daleel answers from it (searchable), its numbers
                    come from the database (reference: price lists, the availability sheet) and internal. Each row:
                    the live version, its chunk count, and a newer version that is being prepared or that failed
    uploading       one PDF → checks before anything is saved as a version (text that can be read, Arabic, not the
                    same file as an older version) → the admin confirms the review → registered + approved at once
                    (only admins reach this page) → for a searchable document, prepared in the background
    preparing       IngestionService: read → split → embed in batches → switch. The old version stays live until the
                    new one is ready; a failure leaves it live and shows why, with "جرّب تاني" and "امسح النسخة"
    trying it       a question searched inside the live version only (one embedding, no LLM): the passages the
                    agent would get, with their page
    stopping        a document taken out of search at once (the admin types its code); a new version brings it back
    deleting        gone for good: the document, every version, its chunks, vectors and uploaded files (the code typed
                    again). The same file can then be uploaded again. Refused while a price list points at it

Every call works on ONE project (`project`: its code; None → the main one), picked at the top of the page (batch P1):
document codes (EXT-01…) are per project, and a project takes listings once one of its Arabic PDFs is live here.
Progress lives in this process only (the preparation runs here); another process sees "بيتجهز" without steps.
"""
from __future__ import annotations

import asyncio
import hashlib
import re
import shutil
import subprocess
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from daleel.auth.sessions import Principal
from daleel.core.clock import Clock
from daleel.core.config import Settings
from daleel.core.errors import ConfigurationError, Conflict, DaleelError, NotFound, ValidationFailed
from daleel.core.logging import get_logger
from daleel.db.models import AuditLog, Chunk, Document, DocumentVersion, PriceList, Project, Staff
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.enums import ActorType, ApprovalStatus, DocumentAudience, IngestionStatus
from daleel.rag.chunker import Chunker
from daleel.rag.extract import PdfExtractor
from daleel.rag.index import VectorIndex
from daleel.repositories.documents import DocumentRepository
from daleel.services.documents import DocumentRegistry
from daleel.services.ingestion import IngestionService
from daleel.services.leads import ProjectDirectory
from daleel.services.price_desk import MONTHS

log = get_logger(__name__)

DocKind = Literal["searchable", "reference", "internal"]
KIND_AR: dict[str, str] = {"searchable": "دليل بيرد منها", "reference": "أرقامها من قاعدة البيانات",
                           "internal": "داخلية"}
MAX_PDF_MB = 25
_STALE = timedelta(minutes=15)                    # same rule as IngestionService: an older PROCESSING mark crashed
_INCOMING_TTL_S = 24 * 3600                       # uploads never turned into a version are deleted after a day
_MIN_LETTERS = 80                                 # fewer readable letters than this = a scanned (image-only) PDF
_SEARCH_K = 5
_HIT_CHARS = 600
_UPLOAD_ID = r"^[0-9a-f]{64}$"
_GENERIC_ERROR = "حصلت مشكلة في الاتصال بـ OpenAI أو Qdrant. جرّب تاني."


@dataclass(frozen=True, slots=True)
class RagParts:
    """What preparing and searching need. Built on first use: the API must not open the vector store at start."""
    index: VectorIndex
    extractor: PdfExtractor
    chunker: Chunker


# ------------------------------------------------------------------------------------------------------- output
class StepOut(BaseModel):
    """Output: where a preparation is. step: read (pages + splitting) · embed (done of total chunks) · activate."""
    step: Literal["read", "embed", "activate"]
    done: int
    total: int


class LiveOut(BaseModel):
    """Output: the version Daleel answers from now."""
    version_no: int
    label: str                                    # "1.2"
    chunks: int
    since_ar: str                                 # "1 أكتوبر"


class PendingOut(BaseModel):
    """Output: a newer version that is not live yet. state: processing · failed · waiting (never started)."""
    version_no: int
    label: str
    state: Literal["processing", "failed", "waiting"]
    error_ar: str | None
    progress: StepOut | None


class DocRow(BaseModel):
    code: str                                     # "EXT-05"
    title: str
    kind: DocKind
    live: LiveOut | None
    pending: PendingOut | None
    stopped: bool                                 # had a live version, an admin stopped it
    updated_ar: str


class DocsBoard(BaseModel):
    """Output of GET /staff/docs. `working`: something is being prepared → the page refreshes itself."""
    project: str                                  # its code
    project_ar: str
    rows: list[DocRow]
    counts: dict[str, int]                        # per kind
    working: bool


class VersionOut(BaseModel):
    """Output: one version on a document's page. state: live · processing · failed · waiting · ended · rejected."""
    version_no: int
    label: str
    state: Literal["live", "processing", "failed", "waiting", "ended", "rejected"]
    state_ar: str
    chunks: int
    uploaded_by: str | None
    created_ar: str
    issue_ar: str | None
    valid_ar: str                                 # "مفتوح" or "لحد 31 ديسمبر 2026"
    error_ar: str | None
    progress: StepOut | None
    can_retry: bool
    can_discard: bool


class DocOut(BaseModel):
    """Output of GET /staff/docs/{code}."""
    code: str
    title: str
    kind: DocKind
    kind_ar: str
    versions: list[VersionOut]                    # newest first
    can_search: bool                              # searchable with a live version
    can_stop: bool
    working: bool


class InspectOut(BaseModel):
    """Output of POST /staff/docs/inspect: the checks of an uploaded PDF, before it becomes a version."""
    upload_id: str                                # its sha256: what POST /staff/docs sends back
    file_name: str
    pages: int
    size_kb: int
    has_text: bool                                # False = image-only (scanned): OCR isn't available yet
    arabic: bool
    duplicate_ar: str | None                      # "الملف ده نفسه متسجل كنسخة 1.0 من EXT-03"
    snippet: str                                  # the first words, to see it's the right file


class SearchHit(BaseModel):
    page: int | None
    section: str | None
    text: str
    score: float                                  # cosine, 2 decimals


class SearchOut(BaseModel):
    hits: list[SearchHit]


class UploadOut(BaseModel):
    """Output of POST /staff/docs. `ingest`: the route starts preparing it in the background."""
    code: str
    version_no: int
    ingest: bool


# -------------------------------------------------------------------------------------------------------- input
class UploadIn(BaseModel):
    """Input: turn an inspected upload into a version — of an existing document (`code`) or of a new one
    (`title` + `kind`). `confirmed`: the admin ticked "راجعت الملف"."""
    upload_id: str = Field(pattern=_UPLOAD_ID)
    file_name: str = Field(min_length=1, max_length=200)
    code: str | None = Field(None, max_length=20)
    title: str | None = Field(None, min_length=3, max_length=120)
    kind: DocKind | None = None
    label: str = Field(min_length=1, max_length=30)
    issue_date: date | None = None
    valid_until: date | None = None
    confirmed: bool = False

    @model_validator(mode="after")
    def _one_target(self) -> UploadIn:
        if (self.code is None) == (self.title is None or self.kind is None):
            raise ValueError("اختار مستند موجود، أو اكتب عنوان ونوع لمستند جديد.")
        if self.issue_date and self.valid_until and self.valid_until < self.issue_date:
            raise ValueError("تاريخ الصلاحية لازم يكون بعد تاريخ الإصدار.")
        return self


class SearchIn(BaseModel):
    q: str = Field(min_length=3, max_length=300)


class StopIn(BaseModel):
    confirm: str = Field(max_length=20)           # the document's code, typed by the admin


# -------------------------------------------------------------------------------------------------------- helpers
def _kind(doc: Document) -> DocKind:
    if doc.audience is DocumentAudience.INTERNAL:
        return "internal"
    return "searchable" if doc.indexed else "reference"


def error_ar(raw: str | None) -> str | None:
    """Stored errors are an Arabic message or an exception's class name — the admin always reads Arabic."""
    if raw is None:
        return None
    return raw if re.search(r"[ء-ي]", raw) else _GENERIC_ERROR


@dataclass(frozen=True, slots=True)
class _PdfFacts:
    pages: int
    has_text: bool
    arabic: bool
    snippet: str


class DocsDesk:
    def __init__(self, db: Database, clock: Clock, projects: ProjectDirectory, settings: Settings,
                 rag: RagParts | Callable[[], RagParts] | None = None) -> None:
        self._db, self._clock, self._projects, self._settings = db, clock, projects, settings
        self._root = settings.app.data_dir.resolve()
        self._incoming = self._root / "documents" / "incoming"
        self._uploads = self._root / "documents" / "uploads"
        self._registry = DocumentRegistry(db, clock, projects, self._root)
        self._rag_source = rag
        self._rag: RagParts | None = rag if isinstance(rag, RagParts) else None
        self._ingestion: IngestionService | None = None
        self._progress: dict[uuid.UUID, StepOut] = {}

    # ================================================================ board / one document
    async def board(self, project: str | None = None) -> DocsBoard:
        project_id = await self._projects.project_id(project)
        async with self._db.session() as s:
            p = await s.get(Project, project_id)
            project_code, project_ar = (p.code, p.name_ar) if p else ("", "")
            docs = list(await s.scalars(select(Document).where(Document.project_id == project_id)
                                        .options(selectinload(Document.versions)).order_by(Document.code)))
            chunks = await self._chunk_counts(s, [v.id for d in docs for v in d.versions])
        rows = [self._row(d, chunks) for d in docs]
        counts = {k: sum(r.kind == k for r in rows) for k in KIND_AR}
        return DocsBoard(project=project_code, project_ar=project_ar, rows=rows, counts=counts,
                         working=any(r.pending is not None and r.pending.state == "processing" for r in rows))

    async def document(self, code: str, project: str | None = None) -> DocOut:
        async with self._db.session() as s:
            doc = await self._doc(s, code, project)
            versions = sorted(doc.versions, key=lambda v: v.version_no, reverse=True)
            chunks = await self._chunk_counts(s, [v.id for v in versions])
            ids = {v.uploaded_by_id for v in versions if v.uploaded_by_id}
            names = dict((await s.execute(select(Staff.id, Staff.full_name).where(Staff.id.in_(ids)))).all()) \
                if ids else {}
        out = [self._version(v, chunks.get(v.id, 0), names.get(v.uploaded_by_id) if v.uploaded_by_id else None)
               for v in versions]
        live = any(v.state == "live" for v in out)
        return DocOut(code=doc.code, title=doc.title_ar, kind=_kind(doc), kind_ar=KIND_AR[_kind(doc)], versions=out,
                      can_search=live and doc.indexed, can_stop=live,
                      working=any(v.state == "processing" for v in out))

    # ================================================================ upload
    async def inspect(self, data: bytes, file_name: str, project: str | None = None) -> InspectOut:
        """Save an uploaded PDF aside (by its hash) and check it. Nothing is a version until `upload`."""
        if not data.startswith(b"%PDF-"):
            raise ValidationFailed("الملف لازم يكون PDF.")
        sha = hashlib.sha256(data).hexdigest()
        path = self._incoming / f"{sha}.pdf"
        await asyncio.to_thread(self._save_incoming, path, data)
        facts = await asyncio.to_thread(self._facts, path)
        return InspectOut(upload_id=sha, file_name=Path(file_name).name[:200] or "file.pdf", pages=facts.pages,
                          size_kb=max(1, round(len(data) / 1024)), has_text=facts.has_text, arabic=facts.arabic,
                          duplicate_ar=await self._duplicate(sha, await self._projects.project_id(project)),
                          snippet=facts.snippet)

    async def upload(self, me: Principal, body: UploadIn, project: str | None = None) -> UploadOut:
        """An inspected PDF → a new approved version. A searchable one still has to be prepared (`run`)."""
        if not body.confirmed:
            raise ValidationFailed("لازم تعلّم إنك راجعت الملف الأول.")
        incoming = self._incoming / f"{body.upload_id}.pdf"
        if not incoming.is_file():
            raise NotFound("الملف ده مش موجود أو اتمسح. ارفعه تاني.")
        facts = await asyncio.to_thread(self._facts, incoming)
        project_id = await self._projects.project_id(project)
        if (dup := await self._duplicate(body.upload_id, project_id)) is not None:
            raise Conflict(dup)
        async with self._db.session() as s:
            if body.code is not None:
                doc = await self._doc(s, body.code, project)
                code, title, audience, indexed = doc.code, doc.title_ar, doc.audience, doc.indexed
                if any(v.label == body.label.strip() for v in doc.versions):
                    raise Conflict(f"فيه نسخة {body.label.strip()} للمستند ده بالفعل. اختار رقم تاني.")
                if any(self._processing(v) for v in doc.versions):
                    raise Conflict("فيه نسخة من المستند ده بتتجهز دلوقتي. استنى لما تخلص.")
            else:
                assert body.title is not None and body.kind is not None          # the validator guarantees it
                title = body.title.strip()
                if await s.scalar(select(Document.id).where(Document.project_id == project_id,
                                                            Document.title_ar == title)):
                    raise Conflict("فيه مستند بنفس الاسم. ارفع نسخة جديدة منه بدل مستند جديد.")
                audience = DocumentAudience.INTERNAL if body.kind == "internal" else DocumentAudience.EXTERNAL
                indexed = body.kind == "searchable"
                code = await self._next_code(s, project_id, audience)
        if indexed and not facts.has_text:
            raise ValidationFailed("الملف ده صور بس من غير نص يتقري، ودليل مش هيقدر يقراه (الـ OCR لسه مش متاح).")
        if indexed and not facts.arabic:
            raise ValidationFailed("الملفات اللي دليل بيرد منها لازم تكون بالعربي.")
        final = self._uploads / f"{code}-{body.upload_id[:12]}.pdf"
        await asyncio.to_thread(self._move, incoming, final)
        actor_id = str(me.subject_id)
        out = await self._registry.register(
            code=code, title_ar=title, audience=audience, file=final.relative_to(self._root).as_posix(),
            label=body.label.strip(), issue_date=body.issue_date, valid_until=body.valid_until, indexed=indexed,
            actor=ActorType.STAFF, actor_id=actor_id, project_id=project_id)
        version = await self._registry.approve(code, out.version.version_no, actor=ActorType.STAFF,
                                               actor_id=actor_id, staff_id=me.subject_id, project_id=project_id)
        async with UnitOfWork(self._db) as uow:
            await uow.session.execute(update(DocumentVersion).where(
                DocumentVersion.sha256 == body.upload_id,
                DocumentVersion.document_id == select(Document.id).where(
                    Document.project_id == project_id, Document.code == code).scalar_subquery())
                .values(uploaded_by_id=me.subject_id))
            await uow.commit()
        log.info("document_uploaded", code=code, version_no=version.version_no, indexed=indexed)
        return UploadOut(code=code, version_no=version.version_no, ingest=indexed)

    async def run(self, code: str, version_no: int, actor_id: str | None, project: str | None = None) -> None:
        """Prepare one version (a background task). Failures are already written on the version by the service."""
        key: uuid.UUID | None = None
        try:
            ingestion = self._ingestor()
            project_id = await self._projects.project_id(project)
            async with self._db.session() as s:
                doc = await self._doc(s, code, project)
                key = next(v.id for v in doc.versions if v.version_no == version_no)

            def progress(step: str, done: int, total: int) -> None:
                if key is not None:
                    self._progress[key] = StepOut(step=step, done=done, total=total)

            await ingestion.ingest(code, version_no, actor_id=actor_id, progress=progress, project_id=project_id)
        except DaleelError as exc:
            log.warning("document_preparation_failed", code=code, version_no=version_no, error=exc.message_ar)
            await self._mark_failed(code, version_no, exc.message_ar, project)
        except Exception as exc:                       # a background task must never take the process down
            log.exception("document_preparation_crashed", code=code, version_no=version_no)
            await self._mark_failed(code, version_no, type(exc).__name__, project)
        finally:
            if key is not None:
                self._progress.pop(key, None)

    async def retry(self, me: Principal, code: str, version_no: int, project: str | None = None) -> UploadOut:
        """A failed (or never started) version → prepare it again. The route runs it in the background."""
        async with self._db.session() as s:
            doc = await self._doc(s, code, project)
            v = self._find(doc, version_no)
            if not doc.indexed or v.status is not ApprovalStatus.APPROVED or self._processing(v):
                raise Conflict("النسخة دي مش مستنية تجهيز.")
        return UploadOut(code=doc.code, version_no=version_no, ingest=True)

    async def discard(self, me: Principal, code: str, version_no: int, project: str | None = None) -> DocOut:
        """A version that never went live → removed from the list (its chunks and any vectors too)."""
        async with UnitOfWork(self._db) as uow:
            doc = await self._doc(uow.session, code, project, lock=True)
            v = self._find(doc, version_no)
            if v.status is not ApprovalStatus.APPROVED or self._processing(v):
                raise Conflict("مينفعش تمسح النسخة دي.")
            v.status = ApprovalStatus.REJECTED
            await uow.session.execute(delete(Chunk).where(Chunk.document_version_id == v.id))
            self._audit(uow, me, "document.discard", v, {"status": "approved"}, {"status": "rejected"})
            await uow.commit()
            version_id, indexed = v.id, doc.indexed
        if indexed:
            await self._drop_vectors([version_id])
        return await self.document(code, project)

    async def stop(self, me: Principal, code: str, confirm: str, project: str | None = None) -> DocOut:
        """Out of search at once: the live version ends. A new version brings the document back."""
        async with UnitOfWork(self._db) as uow:
            doc = await self._doc(uow.session, code, project, lock=True)
            if confirm.strip().upper() != doc.code:
                raise ValidationFailed(f"اكتب {doc.code} بالظبط علشان توقفه.")
            if any(self._processing(v) for v in doc.versions):
                raise Conflict("فيه نسخة بتتجهز دلوقتي. استنى لما تخلص أو امسحها الأول.")
            live = [v for v in doc.versions if v.status is ApprovalStatus.ACTIVE]
            if not live:
                raise Conflict("المستند ده مش شغال أصلاً.")
            for v in live:
                v.status = ApprovalStatus.EXPIRED
                self._audit(uow, me, "document.stop", v, {"status": "active"}, {"status": "expired"})
            await uow.commit()
            ids, indexed = [v.id for v in live], doc.indexed
        if indexed:
            await self._drop_vectors(ids)
        log.info("document_stopped", code=code)
        return await self.document(code, project)

    async def delete(self, me: Principal, code: str, confirm: str, project: str | None = None) -> None:
        """For good: the document row (its versions and chunks go with it, ON DELETE CASCADE), then the vectors and
        the files this page uploaded. The manifest's original files are never touched."""
        async with UnitOfWork(self._db) as uow:
            doc = await self._doc(uow.session, code, project, lock=True)
            if confirm.strip().upper() != doc.code:
                raise ValidationFailed(f"اكتب {doc.code} بالظبط علشان تمسحه.")
            if any(self._processing(v) for v in doc.versions):
                raise Conflict("فيه نسخة بتتجهز دلوقتي. استنى لما تخلص.")
            ids = [v.id for v in doc.versions]
            if ids and await uow.session.scalar(select(PriceList.id).where(
                    PriceList.source_document_version_id.in_(ids)).limit(1)):
                raise Conflict("المستند ده مربوط بقايمة أسعار، فمينفعش يتمسح. وقّفه بدل كده.")
            files = [self._root / v.file_uri for v in doc.versions]
            uow.session.add(AuditLog(occurred_at=self._clock.now_utc(), actor_type=ActorType.STAFF,
                                     actor_id=str(me.subject_id), action="document.delete", entity_type="document",
                                     entity_id=str(doc.id), before={"code": doc.code, "title": doc.title_ar,
                                                                    "versions": len(ids)}, after=None))
            await uow.session.execute(delete(Document).where(Document.id == doc.id))
            await uow.commit()
            indexed = doc.indexed
        if indexed:
            await self._drop_vectors(ids)
        await asyncio.to_thread(self._remove_uploads, files)
        log.info("document_deleted", code=code)

    # ================================================================ trying it / the file
    async def search(self, code: str, q: str, project: str | None = None) -> SearchOut:
        async with self._db.session() as s:
            doc = await self._doc(s, code, project)
            live = next((v for v in doc.versions if v.status is ApprovalStatus.ACTIVE), None)
            if live is None or not doc.indexed:
                raise Conflict("المستند ده مش داخل البحث دلوقتي.")
        hits = await self._parts().index.search_version(q, live.id, _SEARCH_K)
        async with self._db.session() as s:
            rows = {c.id: c for c in await s.scalars(select(Chunk).where(Chunk.id.in_([h.chunk_id for h in hits])))}
        return SearchOut(hits=[SearchHit(page=rows[h.chunk_id].page, section=rows[h.chunk_id].section_ar,
                                         text=rows[h.chunk_id].text[:_HIT_CHARS], score=round(h.score, 2))
                               for h in hits if h.chunk_id in rows])

    async def file(self, code: str, version_no: int, project: str | None = None) -> Path:
        async with self._db.session() as s:
            v = self._find(await self._doc(s, code, project), version_no)
        path = (self._root / v.file_uri).resolve()
        if not path.is_relative_to(self._root) or not path.is_file():
            raise NotFound("الملف مش موجود على السيرفر.")
        return path

    # ================================================================ internals
    def _parts(self) -> RagParts:
        if self._rag is None:
            source = self._rag_source
            try:
                self._rag = source() if callable(source) else default_rag(self._settings)
            except DaleelError:
                raise
            except RuntimeError as exc:                # local Qdrant folder already opened by another process
                raise ConfigurationError("Qdrant المحلي مفتوح من برنامج تاني (سيرفر الـ MCP). شغّل Qdrant من "
                                         "Docker وحط VECTOR__QDRANT_URL بدل VECTOR__QDRANT_PATH.",
                                         error=str(exc)[:200]) from exc
        return self._rag

    def _ingestor(self) -> IngestionService:
        if self._ingestion is None:
            parts = self._parts()
            self._ingestion = IngestionService(self._db, self._clock, self._projects, self._root, parts.extractor,
                                               parts.chunker, parts.index)
        return self._ingestion

    async def _drop_vectors(self, version_ids: list[uuid.UUID]) -> None:
        try:
            await self._parts().index.delete_versions(version_ids)
        except Exception as exc:                       # harmless: MySQL no longer serves them; `reconcile` cleans up
            log.warning("vectors_not_deleted", error=type(exc).__name__)

    async def _mark_failed(self, code: str, version_no: int, reason: str, project: str | None = None) -> None:
        """Errors before the service marked the version (no API key, Qdrant down at the start) → FAILED too."""
        async with UnitOfWork(self._db) as uow:
            doc = await self._doc(uow.session, code, project)
            v = next((x for x in doc.versions if x.version_no == version_no), None)
            if (v is not None and v.status is ApprovalStatus.APPROVED
                    and v.ingestion_status is not IngestionStatus.FAILED):
                v.ingestion_status, v.ingestion_error = IngestionStatus.FAILED, reason[:2000]
                await uow.commit()

    async def _doc(self, s: AsyncSession, code: str, project: str | None = None, *, lock: bool = False) -> Document:
        stmt = select(Document).where(Document.project_id == await self._projects.project_id(project),
                                      Document.code == code.strip().upper()).options(selectinload(Document.versions))
        if lock:
            stmt = stmt.with_for_update()
        doc = await s.scalar(stmt)
        if doc is None:
            raise NotFound(f"مفيش مستند بالكود {code.strip().upper()}.")
        return doc

    @staticmethod
    def _find(doc: Document, version_no: int) -> DocumentVersion:
        v = next((x for x in doc.versions if x.version_no == version_no), None)
        if v is None:
            raise NotFound("النسخة دي مش موجودة.")
        return v

    def _processing(self, v: DocumentVersion) -> bool:
        if v.ingestion_status is not IngestionStatus.PROCESSING or v.status is not ApprovalStatus.APPROVED:
            return False
        return self._clock.now_utc() - self._utc(v.updated_at) < _STALE

    @staticmethod
    async def _chunk_counts(s: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
        if not ids:
            return {}
        rows = await s.execute(select(Chunk.document_version_id, func.count()).where(
            Chunk.document_version_id.in_(ids)).group_by(Chunk.document_version_id))
        return {r[0]: int(r[1]) for r in rows.all()}

    async def _next_code(self, s: AsyncSession, project_id: uuid.UUID, audience: DocumentAudience) -> str:
        """EXT-19 / INT-19: one running number for the project's documents, the prefix says who may read it."""
        codes = await s.scalars(select(Document.code).where(Document.project_id == project_id))
        numbers = [int(m.group(1)) for c in codes if (m := re.search(r"-(\d+)$", c))]
        prefix = "INT" if audience is DocumentAudience.INTERNAL else "EXT"
        return f"{prefix}-{max(numbers, default=0) + 1:02d}"

    async def _duplicate(self, sha: str, project_id: uuid.UUID) -> str | None:
        """The same file already in THIS project (another project may hold the same PDF as its own)."""
        async with self._db.session() as s:
            same = await DocumentRepository(s).version_by_sha(sha, project_id)
        if same is None:
            return None
        return f"الملف ده نفسه متسجل كنسخة {same.label} من {same.document.code}."

    # ---------------------------------------------------------------- rows
    def _row(self, doc: Document, chunks: dict[uuid.UUID, int]) -> DocRow:
        versions = sorted(doc.versions, key=lambda v: v.version_no)
        live_v = next((v for v in reversed(versions) if v.status is ApprovalStatus.ACTIVE), None)
        newer = [v for v in versions if v.status is ApprovalStatus.APPROVED
                 and (live_v is None or v.version_no > live_v.version_no)]
        pending_v = newer[-1] if newer else None
        live = LiveOut(version_no=live_v.version_no, label=live_v.label, chunks=chunks.get(live_v.id, 0),
                       since_ar=self._day(live_v.approved_at or live_v.created_at)) if live_v else None
        pending = None
        if pending_v is not None:
            state = self._state(pending_v)
            pending = PendingOut(version_no=pending_v.version_no, label=pending_v.label,
                                 state=state if state in ("processing", "failed") else "waiting",
                                 error_ar=self._error(pending_v), progress=self._progress.get(pending_v.id))
        latest = max((v.updated_at for v in versions), default=None)
        return DocRow(code=doc.code, title=doc.title_ar, kind=_kind(doc), live=live, pending=pending,
                      stopped=live is None and pending is None
                      and any(v.status is ApprovalStatus.EXPIRED for v in versions),
                      updated_ar=self._day(latest) if latest else "")

    def _state(self, v: DocumentVersion) -> Literal["live", "processing", "failed", "waiting", "ended", "rejected"]:
        if v.status is ApprovalStatus.ACTIVE:
            return "live"
        if v.status is ApprovalStatus.APPROVED:
            if self._processing(v):
                return "processing"
            if v.ingestion_status in (IngestionStatus.FAILED, IngestionStatus.PROCESSING):   # crashed run = failed
                return "failed"
            return "waiting"
        if v.status is ApprovalStatus.REJECTED:
            return "rejected"
        return "ended"

    def _error(self, v: DocumentVersion) -> str | None:
        if v.status is ApprovalStatus.APPROVED and v.ingestion_status is IngestionStatus.PROCESSING \
                and not self._processing(v):
            return "التجهيز اتقطع في النص (السيرفر وقف). جرّب تاني."
        return error_ar(v.ingestion_error) if v.ingestion_status is IngestionStatus.FAILED else None

    def _version(self, v: DocumentVersion, chunks: int, uploader: str | None) -> VersionOut:
        state = self._state(v)
        names = {"live": "شغالة", "processing": "بتتجهز", "failed": "فشلت", "waiting": "مستنية تجهيز",
                 "ended": "انتهت", "rejected": "اتمسحت"}
        return VersionOut(version_no=v.version_no, label=v.label, state=state, state_ar=names[state], chunks=chunks,
                          uploaded_by=uploader, created_ar=self._day(v.created_at),
                          issue_ar=self._day_full(v.issue_date) if v.issue_date else None,
                          valid_ar=f"لحد {self._day_full(v.valid_until)}" if v.valid_until else "مفتوح",
                          error_ar=self._error(v), progress=self._progress.get(v.id),
                          can_retry=state in ("failed", "waiting"), can_discard=state in ("failed", "waiting"))

    # ---------------------------------------------------------------- dates
    @staticmethod
    def _utc(at: datetime) -> datetime:
        return at if at.tzinfo else at.replace(tzinfo=UTC)

    def _day(self, at: datetime) -> str:
        local = self._utc(at).astimezone(self._clock.tz)
        today = self._clock.today_local()
        if local.date() == today:
            return "النهارده"
        label = f"{local.day} {MONTHS[local.month - 1]}"
        return label if local.year == today.year else f"{label} {local.year}"

    @staticmethod
    def _day_full(d: date) -> str:
        return f"{d.day} {MONTHS[d.month - 1]} {d.year}"

    # ---------------------------------------------------------------- files (worker thread)
    def _save_incoming(self, path: Path, data: bytes) -> None:
        self._incoming.mkdir(parents=True, exist_ok=True)
        cutoff = time.time() - _INCOMING_TTL_S
        for old in self._incoming.glob("*.pdf"):       # uploads that never became a version
            if old.stat().st_mtime < cutoff and old != path:
                old.unlink(missing_ok=True)
        path.write_bytes(data)

    def _remove_uploads(self, files: list[Path]) -> None:
        uploads = self._uploads.resolve()
        for f in files:
            path = f.resolve()
            if path.is_relative_to(uploads):           # only what this page uploaded, never the manifest's files
                path.unlink(missing_ok=True)

    def _move(self, src: Path, dst: Path) -> None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(src, dst)

    def _facts(self, path: Path) -> _PdfFacts:
        """Pages (pdfinfo) and the text (pdftotext) of OUR uploaded file: readable letters, Arabic or not."""
        folder = self._settings.rag.poppler_bin or None
        info_bin, text_bin = shutil.which("pdfinfo", path=folder), shutil.which("pdftotext", path=folder)
        if info_bin is None or text_bin is None:
            raise ConfigurationError(reason="poppler not found — install poppler or set RAG__POPPLER_BIN")
        info = subprocess.run([info_bin, str(path)], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", check=False)
        found = re.search(r"Pages:\s+(\d+)", info.stdout)
        if info.returncode != 0 or found is None:
            raise ValidationFailed("الملف ده مش PDF سليم، أو عليه باسورد.")
        text = subprocess.run([text_bin, "-enc", "UTF-8", str(path), "-"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", check=False).stdout
        letters = re.findall(r"[A-Za-zء-ي]", text)
        arabic = sum(1 for ch in letters if "ء" <= ch <= "ي")
        flat = " ".join(text.split())
        return _PdfFacts(pages=int(found.group(1)), has_text=len(letters) >= _MIN_LETTERS,
                         arabic=bool(letters) and arabic / len(letters) >= 0.5, snippet=flat[:260])

    def _audit(self, uow: UnitOfWork, me: Principal, action: str, v: DocumentVersion, before: dict[str, object],
               after: dict[str, object]) -> None:
        uow.session.add(AuditLog(occurred_at=self._clock.now_utc(), actor_type=ActorType.STAFF,
                                 actor_id=str(me.subject_id), action=action, entity_type="document_version",
                                 entity_id=str(v.id), before=before, after=after))


def default_rag(settings: Settings) -> RagParts:
    """Production: the same vector store, extractor and chunker as the scripts and the knowledge MCP server."""
    from daleel.rag.wiring import chunker, extractor, qdrant_client, vector_index
    return RagParts(index=vector_index(settings, qdrant_client(settings)), extractor=extractor(settings),
                    chunker=chunker(settings))
