"""DocumentRegistry: versions, duplicates, approval gates, audit trail and the real manifest."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from daleel.core.clock import FixedClock
from daleel.core.config import BACKEND_DIR
from daleel.core.errors import Conflict, NotFound, ValidationFailed
from daleel.db.models import AuditLog, DocumentVersion, PriceList
from daleel.db.session import Database
from daleel.domain.enums import ApprovalStatus, DocumentAudience, IngestionStatus
from daleel.services.documents import DocumentRegistry
from daleel.services.leads import ProjectDirectory

CAIRO = ZoneInfo("Africa/Cairo")
DOCS_DIR = BACKEND_DIR.parent / "data" / "documents"


def registry(db: Database, root: Path) -> DocumentRegistry:
    clock = FixedClock(datetime(2026, 10, 12, 12, 0, tzinfo=CAIRO), CAIRO)
    return DocumentRegistry(db, clock, ProjectDirectory(db, "DALEEL"), root)


def write(root: Path, name: str, content: bytes) -> str:
    (root / name).write_bytes(content)
    return name


async def test_register_creates_a_pending_version_with_an_audit_row(seeded_db: Database, tmp_path: Path) -> None:
    reg = registry(seeded_db, tmp_path)
    out = await reg.register(code="ext-03", title_ar="الأسئلة الشائعة", audience=DocumentAudience.EXTERNAL,
                             file=write(tmp_path, "faq.pdf", b"faq v1"), label="1.0")
    v = out.version
    assert out.created and (v.code, v.version_no, v.indexed) == ("EXT-03", 1, True)
    assert (v.status, v.ingestion_status) == (ApprovalStatus.PENDING_APPROVAL, IngestionStatus.PENDING)
    async with seeded_db.session() as s:
        assert await s.scalar(select(AuditLog.action)) == "document.register"


async def test_same_file_twice_is_not_a_new_version(seeded_db: Database, tmp_path: Path) -> None:
    reg = registry(seeded_db, tmp_path)
    f = write(tmp_path, "faq.pdf", b"same bytes")
    await reg.register(code="EXT-03", title_ar="FAQ", audience=DocumentAudience.EXTERNAL, file=f, label="1.0")
    again = await reg.register(code="EXT-03", title_ar="FAQ", audience=DocumentAudience.EXTERNAL, file=f, label="1.0")
    assert not again.created and again.version.version_no == 1
    newer = await reg.register(code="EXT-03", title_ar="FAQ", audience=DocumentAudience.EXTERNAL,
                               file=write(tmp_path, "faq2.pdf", b"edited"), label="1.1")
    assert newer.created and newer.version.version_no == 2


async def test_same_file_under_another_code_is_refused(seeded_db: Database, tmp_path: Path) -> None:
    reg = registry(seeded_db, tmp_path)
    f = write(tmp_path, "x.pdf", b"one file")
    await reg.register(code="EXT-01", title_ar="a", audience=DocumentAudience.EXTERNAL, file=f, label="1.0")
    with pytest.raises(Conflict, match="EXT-01"):
        await reg.register(code="EXT-02", title_ar="b", audience=DocumentAudience.EXTERNAL, file=f, label="1.0")


async def test_internal_documents_can_never_be_indexed(seeded_db: Database, tmp_path: Path) -> None:
    reg = registry(seeded_db, tmp_path)
    out = await reg.register(code="INT-15", title_ar="سياسة الخصم", audience=DocumentAudience.INTERNAL,
                             file=write(tmp_path, "d.pdf", b"secret"), label="1.0")
    assert out.version.indexed is False
    with pytest.raises(ValidationFailed):
        await reg.register(code="INT-16", title_ar="x", audience=DocumentAudience.INTERNAL,
                           file=write(tmp_path, "e.pdf", b"secret 2"), label="1.0", indexed=True)


async def test_paths_outside_the_data_folder_are_refused(seeded_db: Database, tmp_path: Path) -> None:
    reg = registry(seeded_db, tmp_path / "data")
    (tmp_path / "data").mkdir()
    write(tmp_path, "outside.pdf", b"x")
    with pytest.raises(ValidationFailed):
        await reg.register(code="EXT-01", title_ar="a", audience=DocumentAudience.EXTERNAL, file="../outside.pdf",
                           label="1.0")


async def test_approving_an_indexed_doc_waits_for_ingestion(seeded_db: Database, tmp_path: Path) -> None:
    reg = registry(seeded_db, tmp_path)
    await reg.register(code="EXT-03", title_ar="FAQ", audience=DocumentAudience.EXTERNAL,
                       file=write(tmp_path, "f.pdf", b"faq"), label="1.0")
    v = await reg.approve("EXT-03", actor_id="cli:test")
    assert v.status is ApprovalStatus.APPROVED and v.approved_at is not None    # not ACTIVE until indexed
    with pytest.raises(Conflict):
        await reg.approve("EXT-03")                                              # nothing pending any more
    with pytest.raises(NotFound):
        await reg.approve("EXT-99")


async def test_approving_a_non_indexed_doc_supersedes_the_old_one(seeded_db: Database, tmp_path: Path) -> None:
    reg = registry(seeded_db, tmp_path)
    for i in (1, 2):
        await reg.register(code="EXT-11", title_ar="كشف الوحدات", audience=DocumentAudience.EXTERNAL,
                           file=write(tmp_path, f"s{i}.pdf", f"sheet {i}".encode()), label=f"v{i}")
        await reg.approve("EXT-11", i)
    by_no = {v.version_no: v.status for v in await reg.list()}
    assert by_no == {1: ApprovalStatus.EXPIRED, 2: ApprovalStatus.ACTIVE}


async def test_reject_keeps_a_reason(seeded_db: Database, tmp_path: Path) -> None:
    reg = registry(seeded_db, tmp_path)
    await reg.register(code="EXT-06", title_ar="المنطقة", audience=DocumentAudience.EXTERNAL,
                       file=write(tmp_path, "a.pdf", b"area"), label="1.0")
    assert (await reg.reject("EXT-06", reason="معلومات قديمة")).status is ApprovalStatus.REJECTED
    async with seeded_db.session() as s:
        after = await s.scalar(select(AuditLog.after).where(AuditLog.action == "document.reject"))
    assert after is not None and after["reason"] == "معلومات قديمة"


@pytest.mark.skipif(not (DOCS_DIR / "manifest.json").exists(), reason="documents not present")
async def test_real_manifest_import_is_complete_and_idempotent(seeded_db: Database) -> None:
    reg = registry(seeded_db, DOCS_DIR.parent)
    first = await reg.import_manifest(DOCS_DIR)
    assert (first.created, first.unchanged, first.linked_price_lists) == (18, 0, 3)
    views = await reg.list()
    indexed = sorted(v.code for v in views if v.indexed)
    assert indexed == ["EXT-01", "EXT-02", "EXT-03", "EXT-04", "EXT-05", "EXT-06", "EXT-10", "EXT-12", "EXT-13"]
    assert all(v.status is ApprovalStatus.PENDING_APPROVAL for v in views if v.indexed)
    assert {v.code: v.status for v in views}["EXT-07"] is ApprovalStatus.EXPIRED
    second = await reg.import_manifest(DOCS_DIR)
    assert (second.created, second.unchanged, second.linked_price_lists) == (0, 18, 0)
    async with seeded_db.session() as s:
        assert await s.scalar(select(func.count()).select_from(DocumentVersion)) == 18
        assert await s.scalar(select(func.count()).select_from(PriceList)
                              .where(PriceList.source_document_version_id.is_not(None))) == 3
