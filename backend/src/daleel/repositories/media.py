"""unit_media rows: which photos (in order) and which video belong to a unit."""
from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from daleel.db.models import Unit, UnitMedia
from daleel.domain.enums import MediaKind


class MediaRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def photos_by_code(self, codes: Sequence[str]) -> dict[str, list[str]]:
        """Unit code → its photo keys, cover first (sort_order). Units with no photo are absent."""
        if not codes:
            return {}
        rows = await self._s.execute(
            select(Unit.code, UnitMedia.uri).join(UnitMedia, UnitMedia.unit_id == Unit.id)
            .where(Unit.code.in_(list(codes)), UnitMedia.kind == MediaKind.PHOTO)
            .order_by(Unit.code, UnitMedia.sort_order, UnitMedia.id))
        found: dict[str, list[str]] = {}
        for code, uri in rows:
            found.setdefault(code, []).append(uri)
        return found

    async def media_of(self, unit_id: uuid.UUID) -> tuple[list[str], str | None]:
        """One unit's photo keys (cover first) and its video key (None when it has none)."""
        rows = (await self._s.execute(
            select(UnitMedia.kind, UnitMedia.uri).where(UnitMedia.unit_id == unit_id)
            .order_by(UnitMedia.sort_order, UnitMedia.id))).all()
        photos = [uri for kind, uri in rows if kind is MediaKind.PHOTO]
        videos = [uri for kind, uri in rows if kind is MediaKind.VIDEO]
        return photos, videos[0] if videos else None

    async def replace(self, unit_ids: Sequence[uuid.UUID], photo_keys: Sequence[str], video_key: str | None) -> int:
        """Give every unit in `unit_ids` exactly these photos (in this order) and this video, dropping what they had.
        Returns the number of rows written. The caller commits."""
        await self._s.execute(delete(UnitMedia).where(UnitMedia.unit_id.in_(list(unit_ids))))
        rows = [UnitMedia(unit_id=unit_id, kind=MediaKind.PHOTO, uri=key, sort_order=i)
                for unit_id in unit_ids for i, key in enumerate(photo_keys)]
        if video_key:
            rows += [UnitMedia(unit_id=unit_id, kind=MediaKind.VIDEO, uri=video_key, sort_order=0)
                     for unit_id in unit_ids]
        self._s.add_all(rows)
        return len(rows)
