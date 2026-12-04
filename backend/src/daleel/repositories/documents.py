from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from daleel.db.models import Document, DocumentVersion


class DocumentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def by_code(self, project_id: uuid.UUID, code: str, *, lock: bool = False) -> Document | None:
        stmt = select(Document).where(Document.project_id == project_id, Document.code == code.strip().upper())
        if lock:
            stmt = stmt.with_for_update()                # serialises version numbering of ONE document
        return await self._s.scalar(stmt)

    async def lock_document(self, document_id: uuid.UUID) -> Document | None:
        return await self._s.scalar(select(Document).where(Document.id == document_id).with_for_update())

    async def version_by_sha(self, sha256: str, project_id: uuid.UUID | None = None) -> DocumentVersion | None:
        """The version made of this exact file — in `project_id` only when given (each project keeps its own PDFs:
        the same area guide may be uploaded for the sale and the rent project of one compound)."""
        stmt = select(DocumentVersion).where(DocumentVersion.sha256 == sha256).options(
            selectinload(DocumentVersion.document))
        if project_id is not None:
            stmt = stmt.join(Document, DocumentVersion.document_id == Document.id).where(
                Document.project_id == project_id)
        return await self._s.scalar(stmt)

    async def next_version_no(self, document_id: uuid.UUID) -> int:
        current = await self._s.scalar(select(func.max(DocumentVersion.version_no))
                                       .where(DocumentVersion.document_id == document_id))
        return int(current or 0) + 1

    async def version(self, document_id: uuid.UUID, version_no: int) -> DocumentVersion | None:
        return await self._s.scalar(select(DocumentVersion).where(DocumentVersion.document_id == document_id,
                                                                  DocumentVersion.version_no == version_no))

    async def latest_version(self, document_id: uuid.UUID) -> DocumentVersion | None:
        return await self._s.scalar(select(DocumentVersion).where(DocumentVersion.document_id == document_id)
                                    .order_by(DocumentVersion.version_no.desc()).limit(1))

    async def versions(self, project_id: uuid.UUID) -> list[DocumentVersion]:
        stmt = (select(DocumentVersion).join(Document).where(Document.project_id == project_id)
                .options(selectinload(DocumentVersion.document))
                .order_by(Document.code, DocumentVersion.version_no))
        return list(await self._s.scalars(stmt))
