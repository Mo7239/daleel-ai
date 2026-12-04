"""DocumentRegistry — which files exist, which version is approved, and the paper trail.

Lifecycle of a document version:
    register → PENDING_APPROVAL ─ approve ─► indexed doc:  APPROVED  (goes ACTIVE only after ingestion succeeds)
                                            └► not indexed: ACTIVE   (older ACTIVE version → EXPIRED)
                               └ reject  ─► REJECTED
Price lists and the availability sheet are registered but NEVER indexed: their numbers live in SQL; the file is
kept so every price can be traced to the paper it came from.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from datetime import date
from pathlib import Path

from sqlalchemy import select, update

from daleel.core.clock import Clock
from daleel.core.errors import Conflict, NotFound, ValidationFailed
from daleel.core.logging import get_logger
from daleel.db.models import AuditLog, Document, DocumentVersion, PriceList
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.documents import DocumentVersionView, ImportReport, Manifest, RegisterOutcome
from daleel.domain.enums import ActorType, ApprovalStatus, DocumentAudience, IngestionStatus
from daleel.repositories.documents import DocumentRepository
from daleel.services.leads import ProjectDirectory

log = get_logger(__name__)

# numbers in these files are served from SQL (pricing / catalog), never from text retrieval
NOT_INDEXED = frozenset({"EXT-07", "EXT-08", "EXT-09", "EXT-11"})
# which document each price list was printed in (manifest code → price_list.version)
PRICE_LIST_DOCS = {"EXT-07": "v1", "EXT-08": "v2", "EXT-09": "v2-addendum"}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def _view(v: DocumentVersion, d: Document) -> DocumentVersionView:
    return DocumentVersionView(
        code=d.code, title_ar=d.title_ar, audience=d.audience, indexed=d.indexed, version_no=v.version_no,
        label=v.label, status=v.status, ingestion_status=v.ingestion_status, issue_date=v.issue_date,
        valid_until=v.valid_until, file_uri=v.file_uri, sha256=v.sha256, approved_at=v.approved_at)


class DocumentRegistry:
    def __init__(self, db: Database, clock: Clock, projects: ProjectDirectory, data_dir: Path) -> None:
        self._db = db
        self._clock = clock
        self._projects = projects
        self._root = data_dir.resolve()

    # ================================================================ register
    async def register(self, *, code: str, title_ar: str, audience: DocumentAudience, file: str, label: str,
                       issue_date: date | None = None, valid_until: date | None = None, indexed: bool | None = None,
                       status: ApprovalStatus = ApprovalStatus.PENDING_APPROVAL,
                       actor: ActorType = ActorType.SYSTEM, actor_id: str | None = None,
                       project_id: uuid.UUID | None = None) -> RegisterOutcome:
        """Add a file as a new version of a document of `project_id` (None: the main project). The same file twice in
        one project is a no-op, never a second version; the same file in another project is that project's own."""
        path, sha = await asyncio.to_thread(self._checked_file, file)       # file I/O off the event loop
        code = code.strip().upper()
        indexed = (audience is DocumentAudience.EXTERNAL and code not in NOT_INDEXED) if indexed is None else indexed
        if indexed and audience is DocumentAudience.INTERNAL:
            raise ValidationFailed("المستندات الداخلية مينفعش تدخل البحث.", code=code)
        project_id = project_id or await self._projects.project_id()
        async with UnitOfWork(self._db) as uow:
            repo = DocumentRepository(uow.session)
            if (same := await repo.version_by_sha(sha, project_id)) is not None:
                if same.document.code != code:
                    raise Conflict(f"الملف ده متسجل بالفعل كمستند {same.document.code}.", sha256=sha)
                return RegisterOutcome(version=_view(same, same.document), created=False)
            doc = await repo.by_code(project_id, code, lock=True)
            if doc is None:
                doc = Document(project_id=project_id, code=code, title_ar=title_ar, audience=audience, indexed=indexed)
                uow.session.add(doc)
                await uow.flush()
            elif doc.audience is not audience:
                raise Conflict("نوع المستند (داخلي/خارجي) مينفعش يتغير بين النسخ.", code=code)
            version = DocumentVersion(document_id=doc.id, version_no=await repo.next_version_no(doc.id), label=label,
                                      file_uri=path.relative_to(self._root).as_posix(), sha256=sha, status=status,
                                      # nothing to ingest for a file that never enters the index
                                      ingestion_status=IngestionStatus.PENDING if doc.indexed else IngestionStatus.DONE,
                                      issue_date=issue_date, valid_until=valid_until)
            uow.session.add(version)
            await uow.flush()
            self._audit(uow, "document.register", version, actor, actor_id, None,
                        {"code": code, "version_no": version.version_no, "status": status.value, "sha256": sha})
            await uow.commit()
            log.info("document_registered", code=code, version_no=version.version_no, indexed=indexed)
            return RegisterOutcome(version=_view(version, doc), created=True)

    # ================================================================ approve / reject
    async def approve(self, code: str, version_no: int | None = None, *, actor: ActorType = ActorType.SYSTEM,
                      actor_id: str | None = None, staff_id: uuid.UUID | None = None,
                      project_id: uuid.UUID | None = None) -> DocumentVersionView:
        async with UnitOfWork(self._db) as uow:
            doc, version = await self._pending(uow, code, version_no, project_id)
            before: dict[str, object] = {"status": version.status.value}
            version.approved_by_id, version.approved_at = staff_id, self._clock.now_utc()
            if doc.indexed:
                version.status = ApprovalStatus.APPROVED          # goes live only after its chunks are indexed
            else:
                await uow.session.execute(update(DocumentVersion)
                                          .where(DocumentVersion.document_id == doc.id,
                                                 DocumentVersion.status == ApprovalStatus.ACTIVE)
                                          .values(status=ApprovalStatus.EXPIRED))
                version.status = ApprovalStatus.ACTIVE
            self._audit(uow, "document.approve", version, actor, actor_id, before, {"status": version.status.value})
            await uow.commit()
            return _view(version, doc)

    async def reject(self, code: str, version_no: int | None = None, *, reason: str,
                     actor: ActorType = ActorType.SYSTEM, actor_id: str | None = None) -> DocumentVersionView:
        async with UnitOfWork(self._db) as uow:
            doc, version = await self._pending(uow, code, version_no)
            version.status = ApprovalStatus.REJECTED
            self._audit(uow, "document.reject", version, actor, actor_id, {"status": "pending_approval"},
                        {"status": "rejected", "reason": reason})
            await uow.commit()
            return _view(version, doc)

    async def list(self) -> tuple[DocumentVersionView, ...]:
        async with self._db.session() as s:
            versions = await DocumentRepository(s).versions(await self._projects.project_id())
        return tuple(_view(v, v.document) for v in versions)

    # ================================================================ manifest import
    async def import_manifest(self, documents_dir: Path, *, actor_id: str | None = None) -> ImportReport:
        """Register every file listed in manifest.json (idempotent). Indexed documents wait for approval;
        the others keep the status printed in the manifest (their truth is SQL, the file is the paper trail)."""
        manifest, prefix = await asyncio.to_thread(self._read_manifest, documents_dir)
        created = unchanged = 0
        for e in manifest.documents:
            indexed = e.scope is DocumentAudience.EXTERNAL and e.doc_id not in NOT_INDEXED
            out = await self.register(
                code=e.doc_id, title_ar=e.title_ar, audience=e.scope, file=(prefix / e.file).as_posix(),
                label=e.version, issue_date=e.issue_date, valid_until=e.valid_until, indexed=indexed,
                status=ApprovalStatus.PENDING_APPROVAL if indexed else e.status, actor_id=actor_id)
            created, unchanged = created + out.created, unchanged + (not out.created)
        linked = await self._link_price_lists()
        return ImportReport(data_version=manifest.data_version, created=created, unchanged=unchanged,
                            linked_price_lists=linked)

    async def _link_price_lists(self) -> int:
        """price_list.source_document_version → the printed file it came from."""
        project_id = await self._projects.project_id()
        linked = 0
        async with UnitOfWork(self._db) as uow:
            repo = DocumentRepository(uow.session)
            for code, pl_version in PRICE_LIST_DOCS.items():
                doc = await repo.by_code(project_id, code)
                latest = await repo.latest_version(doc.id) if doc else None
                pl = await uow.session.scalar(select(PriceList).where(PriceList.project_id == project_id,
                                                                      PriceList.version == pl_version))
                if latest is not None and pl is not None and pl.source_document_version_id != latest.id:
                    pl.source_document_version_id = latest.id
                    linked += 1
            await uow.commit()
        return linked

    # ================================================================ helpers
    async def _pending(self, uow: UnitOfWork, code: str, version_no: int | None,
                       project_id: uuid.UUID | None = None) -> tuple[Document, DocumentVersion]:
        repo = DocumentRepository(uow.session)
        doc = await repo.by_code(project_id or await self._projects.project_id(), code, lock=True)
        if doc is None:
            raise NotFound(f"مفيش مستند بالكود {code.strip().upper()}.", code=code)
        version = await (repo.version(doc.id, version_no) if version_no else repo.latest_version(doc.id))
        if version is None:
            raise NotFound("النسخة دي مش موجودة.", code=code, version_no=version_no)
        if version.status is not ApprovalStatus.PENDING_APPROVAL:
            raise Conflict(f"النسخة دي حالتها {version.status.value}، مش مستنية اعتماد.", code=code)
        return doc, version

    def _read_manifest(self, documents_dir: Path) -> tuple[Manifest, Path]:
        manifest = Manifest.model_validate(json.loads((documents_dir / "manifest.json").read_text("utf-8")))
        return manifest, documents_dir.resolve().relative_to(self._root)

    def _checked_file(self, file: str) -> tuple[Path, str]:
        path = self._safe_path(file)
        return path, _sha256(path)

    def _safe_path(self, file: str) -> Path:
        path = (self._root / file).resolve()
        if not path.is_relative_to(self._root):
            raise ValidationFailed("مسار الملف لازم يكون جوه فولدر الداتا.", file=file)
        if not path.is_file():
            raise NotFound(f"الملف مش موجود: {file}", file=file)
        return path

    def _audit(self, uow: UnitOfWork, action: str, v: DocumentVersion, actor: ActorType, actor_id: str | None,
               before: dict[str, object] | None, after: dict[str, object]) -> None:
        uow.session.add(AuditLog(occurred_at=self._clock.now_utc(), actor_type=actor, actor_id=actor_id,
                                 action=action, entity_type="document_version", entity_id=str(v.id),
                                 before=before, after=after))
