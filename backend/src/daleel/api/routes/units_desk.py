"""The team dashboard's "الوحدات": /staff/units (services/units_desk.py has the rules).

    GET    /staff/units                       the list: ?q=&status=&building=&type=&page=&project=
    GET    /staff/units/choices?project=      a project's buildings (+ the next code), types, views, finishings, limits
    POST   /staff/units/media/photos          one photo (multipart "file") → its key and URLs
    POST   /staff/units/media/videos          one MP4 (multipart "file") → its key, URL and length
    POST   /staff/units                       a whole new unit: the facts, 3-6 photo keys and the video key
    GET    /staff/units/{code}                one unit's page
    PATCH  /staff/units/{code}                correct the facts (not the code or the building)
    PUT    /staff/units/{code}/media          the photos (in order) and the video, complete
    GET    /staff/units/{code}/impact         the viewings taking it off the market would cancel (?customer_id=)
    POST   /staff/units/{code}/status         اتحجزت / اتباعت / رجعت متاحة
"""
from __future__ import annotations

import tempfile
import uuid
from pathlib import Path as FilePath
from typing import Annotated

from fastapi import APIRouter, Path, Query, UploadFile, status

from daleel.api.deps import ActiveStaffDep, ContainerDep
from daleel.domain.enums import UnitTypeCode
from daleel.services.media import MediaRejected
from daleel.services.units_desk import (
    ChoicesOut,
    ImpactOut,
    MediaIn,
    PhotoOut,
    StatusFilter,
    StatusIn,
    StatusOut,
    UnitDeskOut,
    UnitFacts,
    UnitIn,
    UnitsPage,
    VideoOut,
)

router = APIRouter(prefix="/staff/units", tags=["staff units"])

Code = Annotated[str, Path(min_length=3, max_length=10)]
_CHUNK = 1 << 20
ProjectQ = Annotated[str | None, Query(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")]


@router.get("")
async def search(who: ActiveStaffDep, c: ContainerDep, q: Annotated[str, Query(max_length=10)] = "",
                 status_: Annotated[StatusFilter, Query(alias="status")] = "all", building: uuid.UUID | None = None,
                 type_: Annotated[UnitTypeCode | None, Query(alias="type")] = None,
                 page: Annotated[int, Query(ge=1, le=1000)] = 1, project: ProjectQ = None) -> UnitsPage:
    return await c.units_desk.search(q, status_, building, type_, page, project)


@router.get("/choices")
async def choices(who: ActiveStaffDep, c: ContainerDep, project: ProjectQ = None) -> ChoicesOut:
    return await c.units_desk.choices(project)


@router.post("/media/photos", status_code=status.HTTP_201_CREATED)
async def upload_photo(file: UploadFile, who: ActiveStaffDep, c: ContainerDep) -> PhotoOut:
    limit = c.settings.media.max_image_mb * 1024 * 1024
    data = await file.read(limit + 1)                 # never more than the limit + 1 byte in memory
    if len(data) > limit:
        raise MediaRejected(f"الصورة أكبر من {c.settings.media.max_image_mb} ميجا.")
    return await c.units_desk.upload_photo(data)


@router.post("/media/videos", status_code=status.HTTP_201_CREATED)
async def upload_video(file: UploadFile, who: ActiveStaffDep, c: ContainerDep) -> VideoOut:
    limit = c.settings.media.max_video_mb * 1024 * 1024
    with tempfile.TemporaryDirectory() as tmp:
        path = FilePath(tmp) / "upload.mp4"
        size = 0
        with path.open("wb") as out:                  # streamed to disk: a 300 MB video never sits in memory
            while chunk := await file.read(_CHUNK):
                size += len(chunk)
                if size > limit:
                    raise MediaRejected(f"الفيديو أكبر من {c.settings.media.max_video_mb} ميجا.")
                out.write(chunk)
        return await c.units_desk.upload_video(path)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create(body: UnitIn, who: ActiveStaffDep, c: ContainerDep) -> UnitDeskOut:
    return await c.units_desk.create(who, body)


@router.get("/{code}")
async def detail(code: Code, who: ActiveStaffDep, c: ContainerDep) -> UnitDeskOut:
    return await c.units_desk.detail(code)


@router.patch("/{code}")
async def update(code: Code, body: UnitFacts, who: ActiveStaffDep, c: ContainerDep) -> UnitDeskOut:
    return await c.units_desk.update(who, code, body)


@router.put("/{code}/media")
async def set_media(code: Code, body: MediaIn, who: ActiveStaffDep, c: ContainerDep) -> UnitDeskOut:
    return await c.units_desk.set_media(who, code, body)


@router.get("/{code}/impact")
async def impact(code: Code, who: ActiveStaffDep, c: ContainerDep, customer_id: uuid.UUID | None = None) -> ImpactOut:
    return await c.units_desk.impact(code, customer_id)


@router.post("/{code}/status")
async def set_status(code: Code, body: StatusIn, who: ActiveStaffDep, c: ContainerDep) -> StatusOut:
    return await c.units_desk.set_status(who, code, body)
