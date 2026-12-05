"""The admin's "المشاريع" page and the project picker (batch P1; services/projects_desk.py has the rules).

    GET    /staff/projects                    every project: market, place, state, counts (admins)
    POST   /staff/projects                    a new project (admins)
    PATCH  /staff/projects/{code}             changed: all but the market and the prefix (admins)
    POST   /staff/projects/{code}/delete      gone, the name typed again; refused while anything hangs on it (admins)
    GET    /staff/projects/options?market=    the picker: ready projects first (whole team)
    POST   /staff/projects/{code}/buildings   a building while adding a unit (whole team)
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, status

from daleel.api.deps import ActiveStaffDep, AdminDep, ContainerDep
from daleel.domain.enums import Market
from daleel.services.projects_desk import (
    BuildingIn,
    BuildingOut,
    DeleteIn,
    ProjectEditIn,
    ProjectIn,
    ProjectOption,
    ProjectRow,
    ProjectsOut,
)

router = APIRouter(prefix="/staff/projects", tags=["staff projects"])

Code = Annotated[str, Path(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")]


@router.get("")
async def board(who: AdminDep, c: ContainerDep) -> ProjectsOut:
    return await c.projects_desk.board()


@router.get("/options")
async def options(who: ActiveStaffDep, c: ContainerDep, market: Market | None = None) -> list[ProjectOption]:
    return await c.projects_desk.options(market)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create(body: ProjectIn, who: AdminDep, c: ContainerDep) -> ProjectRow:
    return await c.projects_desk.create(who.subject_id, body)


@router.patch("/{code}")
async def edit(code: Code, body: ProjectEditIn, who: AdminDep, c: ContainerDep) -> ProjectRow:
    return await c.projects_desk.edit(who.subject_id, code, body)


@router.post("/{code}/delete", status_code=status.HTTP_204_NO_CONTENT)
async def delete(code: Code, body: DeleteIn, who: AdminDep, c: ContainerDep) -> None:
    await c.projects_desk.delete(who.subject_id, code, body.confirm)


@router.post("/{code}/buildings", status_code=status.HTTP_201_CREATED)
async def add_building(code: Code, body: BuildingIn, who: ActiveStaffDep, c: ContainerDep) -> BuildingOut:
    return await c.projects_desk.add_building(who.subject_id, code, body)
