"""A project made ready for listings in tests: a searchable Arabic document LIVE in it (batch P1)."""
from __future__ import annotations

import hashlib
import uuid

from sqlalchemy import select

from daleel.db.models import Document, DocumentVersion, Project
from daleel.db.session import Database
from daleel.domain.enums import ApprovalStatus, DocumentAudience, IngestionStatus


async def make_ready(db: Database, project_code: str, title: str = "شروط الحجز") -> uuid.UUID:
    """A searchable Arabic document LIVE in the project (what the documents page leaves after preparing a PDF)."""
    async with db.session() as s:
        project_id = await s.scalar(select(Project.id).where(Project.code == project_code))
        assert project_id is not None
        n = len((await s.scalars(select(Document.id).where(Document.project_id == project_id))).all()) + 1
        doc = Document(project_id=project_id, code=f"EXT-{n:02d}", title_ar=title, audience=DocumentAudience.EXTERNAL,
                       indexed=True)
        s.add(doc)
        await s.flush()
        s.add(DocumentVersion(document_id=doc.id, version_no=1, label="1.0", file_uri=f"documents/{project_code}.pdf",
                              sha256=hashlib.sha256(f"{project_code}{title}".encode()).hexdigest(),
                              status=ApprovalStatus.ACTIVE, ingestion_status=IngestionStatus.DONE))
        await s.commit()
        return doc.id
