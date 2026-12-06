"""The projects on the website and each project's 3D model (batch M1; services/masterplan.py has the rules).

    GET    /projects                                 "المشاريع": the projects for sale, their counts and phases (anyone)
    GET    /projects/{code}                          a project's page: buildings, every listed unit, its model (anyone)
    GET    /staff/projects/{code}/masterplan         its model, or null (admins)
    POST   /staff/projects/{code}/masterplan         a new model or the old one replaced: its ZIP (multipart "file")
    POST   /staff/projects/{code}/masterplan/delete  gone (admins)
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, UploadFile, status

from daleel.api.deps import AdminDep, ContainerDep
from daleel.core.errors import ValidationFailed
from daleel.services.masterplan import MasterplanRow, ProjectCard, ProjectPage

public = APIRouter(prefix="/projects", tags=["projects"])
staff = APIRouter(prefix="/staff/projects", tags=["staff projects"])

Code = Annotated[str, Path(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")]
MAX_MB = 300
_CHUNK = 1024 * 1024


async def _zip(file: UploadFile) -> bytes:
    """The upload, at most MAX_MB (never more than the limit + 1 MB in memory)."""
    limit = MAX_MB * 1024 * 1024
    parts, size = [], 0
    while chunk := await file.read(_CHUNK):
        size += len(chunk)
        if size > limit:
            raise ValidationFailed(f"ملف الموديل أكبر من {MAX_MB} ميجا.")
        parts.append(chunk)
    return b"".join(parts)


@public.get("")
async def projects(c: ContainerDep) -> list[ProjectCard]:
    return await c.masterplan.projects()


@public.get("/{code}")
async def project(code: Code, c: ContainerDep) -> ProjectPage:
    return await c.masterplan.project(code)


@staff.get("/{code}/masterplan")
async def info(code: Code, who: AdminDep, c: ContainerDep) -> MasterplanRow | None:
    return await c.masterplan.info(code)


@staff.post("/{code}/masterplan", status_code=status.HTTP_201_CREATED)
async def upload(code: Code, file: UploadFile, who: AdminDep, c: ContainerDep) -> MasterplanRow:
    return await c.masterplan.upload(who.subject_id, code, await _zip(file))


@staff.post("/{code}/masterplan/delete", status_code=status.HTTP_204_NO_CONTENT)
async def delete(code: Code, who: AdminDep, c: ContainerDep) -> None:
    await c.masterplan.delete(who.subject_id, code)
