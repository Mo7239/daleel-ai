"""Places on the map and the 3D tours (batch T1; services/places.py and services/tours.py have the rules).

    PUT    /staff/projects/{code}/place                   the project's pin (admins)
    POST   /staff/places/resolve                          a pasted Google Maps link → its pin (whole team)
    PUT    /staff/units/{code}/place                      the unit's place: its project's, or its own pin
    GET    /staff/projects/{code}/layouts                 the project's layouts ("نماذج") and how many units show each
    POST   /staff/projects/{code}/layouts                 a new layout: its ZIP (multipart "file") + code, name,
                                                          unit_type_code, bathrooms, finishing
    POST   /staff/projects/{code}/layouts/{layout}/file   replace its ZIP (the code and what it fits stay)
    PATCH  /staff/projects/{code}/layouts/{layout}        its name and what it fits
    POST   /staff/projects/{code}/layouts/{layout}/delete gone (refused while units chose it by hand)
    GET    /staff/projects/{code}/layouts/{layout}/tour   preview it
    GET    /staff/units/{code}/tour                       a unit's tour choice and its project's layouts
    PUT    /staff/units/{code}/tour                       auto (the layout that fits) · a layout · none
    GET    /units/{code}/tour                             the site's "جوه الوحدة" (anyone with the link)
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Form, Path, UploadFile, status
from pydantic import ValidationError

from daleel.api.deps import ActiveStaffDep, AdminDep, ContainerDep
from daleel.core.errors import ValidationFailed
from daleel.domain.enums import Finishing, UnitTypeCode
from daleel.services.places import LinkIn, PinOut, PlaceIn, UnitPlaceIn, UnitPlaceOut
from daleel.services.tours import LayoutEditIn, LayoutMeta, LayoutRow, TourChoiceIn, TourOut, UnitTourOut

staff = APIRouter(prefix="/staff", tags=["staff places and tours"])
public = APIRouter(prefix="/units", tags=["units"])

Code = Annotated[str, Path(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")]
LayoutCode = Annotated[str, Path(min_length=1, max_length=10, pattern=r"^[A-Za-z0-9-]+$")]
UnitCode = Annotated[str, Path(min_length=1, max_length=20)]
_CHUNK = 1024 * 1024


async def _zip(file: UploadFile, limit_mb: int) -> bytes:
    """The upload, at most `limit_mb` (never more than the limit + 1 MB in memory)."""
    limit = limit_mb * 1024 * 1024
    parts, size = [], 0
    while chunk := await file.read(_CHUNK):
        size += len(chunk)
        if size > limit:
            raise ValidationFailed(f"ملف النموذج أكبر من {limit_mb} ميجا.")
        parts.append(chunk)
    return b"".join(parts)


# ---------------------------------------------------------------------------------------------------- places
@staff.put("/projects/{code}/place")
async def project_place(code: Code, body: PlaceIn, who: AdminDep, c: ContainerDep) -> PinOut:
    return await c.places.set_project(who.subject_id, code, body)


@staff.post("/places/resolve")
async def resolve_link(body: LinkIn, who: ActiveStaffDep, c: ContainerDep) -> PinOut:
    return await c.places.resolve(body)


@staff.put("/units/{code}/place")
async def unit_place(code: UnitCode, body: UnitPlaceIn, who: ActiveStaffDep, c: ContainerDep) -> UnitPlaceOut:
    return await c.places.set_unit(who.subject_id, code, body)


# ---------------------------------------------------------------------------------------------------- layouts
@staff.get("/projects/{code}/layouts")
async def layouts(code: Code, who: ActiveStaffDep, c: ContainerDep) -> list[LayoutRow]:
    return await c.tours.layouts(code)


@staff.post("/projects/{code}/layouts", status_code=status.HTTP_201_CREATED)
async def upload_layout(code: Code, file: UploadFile, who: ActiveStaffDep, c: ContainerDep,
                        layout: Annotated[str, Form(min_length=1, max_length=10)],
                        unit_type_code: Annotated[UnitTypeCode, Form()],
                        bathrooms: Annotated[int, Form(ge=1, le=10)],
                        finishing: Annotated[Finishing, Form()],
                        name: Annotated[str | None, Form(max_length=80)] = None) -> LayoutRow:
    try:
        meta = LayoutMeta(code=layout, name=name or None, unit_type_code=unit_type_code, bathrooms=bathrooms,
                          finishing=finishing)
    except ValidationError as e:                       # the form's own words (the code's shape, lands)
        raise ValidationFailed(str(e.errors()[0]["msg"]).removeprefix("Value error, ")) from e
    return await c.tours.upload(who.subject_id, code, meta, await _zip(file, c.settings.media.max_tour_mb))


@staff.post("/projects/{code}/layouts/{layout}/file")
async def replace_layout(code: Code, layout: LayoutCode, file: UploadFile, who: ActiveStaffDep,
                         c: ContainerDep) -> LayoutRow:
    return await c.tours.replace(who.subject_id, code, layout, await _zip(file, c.settings.media.max_tour_mb))


@staff.patch("/projects/{code}/layouts/{layout}")
async def edit_layout(code: Code, layout: LayoutCode, body: LayoutEditIn, who: ActiveStaffDep,
                      c: ContainerDep) -> LayoutRow:
    return await c.tours.edit(who.subject_id, code, layout, body)


@staff.post("/projects/{code}/layouts/{layout}/delete", status_code=status.HTTP_204_NO_CONTENT)
async def delete_layout(code: Code, layout: LayoutCode, who: ActiveStaffDep, c: ContainerDep) -> None:
    await c.tours.delete(who.subject_id, code, layout)


@staff.get("/projects/{code}/layouts/{layout}/tour")
async def preview_layout(code: Code, layout: LayoutCode, who: ActiveStaffDep, c: ContainerDep) -> TourOut:
    return await c.tours.preview(code, layout)


# ---------------------------------------------------------------------------------------------------- a unit
@staff.get("/units/{code}/tour")
async def unit_tour(code: UnitCode, who: ActiveStaffDep, c: ContainerDep) -> UnitTourOut:
    return await c.tours.unit_choice(code)


@staff.put("/units/{code}/tour")
async def set_unit_tour(code: UnitCode, body: TourChoiceIn, who: ActiveStaffDep, c: ContainerDep) -> UnitTourOut:
    return await c.tours.set_unit(who.subject_id, code, body)


@public.get("/{code}/tour")
async def tour(code: UnitCode, c: ContainerDep) -> TourOut:
    return await c.tours.tour_of(code)
