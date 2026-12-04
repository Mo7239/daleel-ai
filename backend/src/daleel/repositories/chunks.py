from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date

from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from daleel.db.models import Chunk, Document, DocumentVersion, Project
from daleel.domain.enums import ApprovalStatus, DocumentAudience


@dataclass(frozen=True, slots=True)
class LiveChunk:
    """A chunk that MySQL allows a customer to see right now, with what its citation needs."""
    id: uuid.UUID
    version_id: uuid.UUID
    ordinal: int                 # position in its document (consecutive + same section = pieces of one section)
    page: int | None
    section_ar: str | None
    text: str
    token_count: int
    document_code: str
    document_title: str
    version_label: str


class ChunkRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    @staticmethod
    def _servable(today: date) -> tuple[ColumnElement[bool], ...]:
        """What makes a document version servable to a customer today (the same rule `live_external` applies)."""
        return (Document.audience == DocumentAudience.EXTERNAL, Document.indexed.is_(True),
                DocumentVersion.status == ApprovalStatus.ACTIVE,
                or_(DocumentVersion.valid_until.is_(None), DocumentVersion.valid_until >= today))

    async def servable_versions(self, project_id: uuid.UUID, today: date) -> list[uuid.UUID]:
        """The versions a customer of this project may be answered from today: the vector search looks only in
        these (lock 1 — recall: other projects' passages never take its places)."""
        return list(await self._s.scalars(
            select(DocumentVersion.id).join(Document, DocumentVersion.document_id == Document.id)
            .where(Document.project_id == project_id, *self._servable(today))))

    async def projects_with_documents(self, today: date) -> list[Project]:
        """Projects that have at least one servable document today, by code."""
        return list(await self._s.scalars(
            select(Project).where(Project.id.in_(
                select(Document.project_id).join(DocumentVersion, DocumentVersion.document_id == Document.id)
                .where(*self._servable(today)))).order_by(Project.code)))

    async def live_external(self, project_id: uuid.UUID, ids: Sequence[uuid.UUID],
                            today: date) -> dict[uuid.UUID, LiveChunk]:
        """The subset of `ids` that is servable: ACTIVE version, not past its valid-until date, EXTERNAL and
        indexed document of this project. Anything else (stale vector, expired or internal) is left out."""
        if not ids:
            return {}
        rows = await self._s.execute(
            select(Chunk.id, Chunk.document_version_id, Chunk.ordinal, Chunk.page, Chunk.section_ar, Chunk.text,
                   Chunk.token_count, Document.code, Document.title_ar, DocumentVersion.label)
            .join(DocumentVersion, Chunk.document_version_id == DocumentVersion.id)
            .join(Document, DocumentVersion.document_id == Document.id)
            .where(Chunk.id.in_(list(ids)), Document.project_id == project_id, *self._servable(today)))
        return {r[0]: LiveChunk(id=r[0], version_id=r[1], ordinal=r[2], page=r[3], section_ar=r[4], text=r[5],
                                token_count=r[6], document_code=r[7], document_title=r[8], version_label=r[9])
                for r in rows.all()}

    async def section_runs(self, hits: Sequence[LiveChunk]) -> dict[uuid.UUID, list[LiveChunk]]:
        """For each hit: every piece of the section it belongs to, in order (itself alone when not split).

        Pieces of one split section share the version and the section path and have consecutive ordinals;
        siblings of a live chunk are live too (same version), so they reuse its citation fields.
        """
        if not hits:
            return {}
        keys = {(h.version_id, h.section_ar) for h in hits}
        conds = [and_(Chunk.document_version_id == v,
                      Chunk.section_ar.is_(None) if sec is None else Chunk.section_ar == sec) for v, sec in keys]
        rows = (await self._s.execute(
            select(Chunk.id, Chunk.document_version_id, Chunk.ordinal, Chunk.page, Chunk.section_ar, Chunk.text,
                   Chunk.token_count).where(or_(*conds)).order_by(Chunk.document_version_id, Chunk.ordinal))).all()
        out: dict[uuid.UUID, list[LiveChunk]] = {}
        for hit in hits:
            same = [r for r in rows if r[1] == hit.version_id and r[4] == hit.section_ar]
            ordinals = {r[2] for r in same}
            lo = hi = hit.ordinal
            while lo - 1 in ordinals:
                lo -= 1
            while hi + 1 in ordinals:
                hi += 1
            out[hit.id] = [replace(hit, id=r[0], ordinal=r[2], page=r[3], text=r[5], token_count=r[6])
                           for r in same if lo <= r[2] <= hi]
        return out
