"""The team dashboard's "الطلبات": /staff/requests (staff whose temporary password is changed; services/request_desk.py
has the rules — data-deletion requests are for admins only).

    GET    /staff/requests?tab=waiting|mine|team|closed     a tab, and the numbers on all of them
    GET    /staff/requests/counts                           the numbers only (the menu badge, every 30 s)
    GET    /staff/requests/assignees                        who an admin can give a request to
    GET    /staff/requests/{code}                           everything about one (written to the audit log)
    POST   /staff/requests/{code}/claim                     "استلم الطلب" (the first one wins: 409 for the rest)
    POST   /staff/requests/{code}/release                   hand it back
    POST   /staff/requests/{code}/assign                    an admin gives it to someone
    POST   /staff/requests/{code}/notes                     a team note
    POST   /staff/requests/{code}/resolve                   the outcome + the reply the customer reads
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path

from daleel.api.deps import ActiveStaffDep, ContainerDep
from daleel.services.request_desk import (
    AssigneesOut,
    AssignIn,
    Counts,
    NoteIn,
    QueueOut,
    RequestDetail,
    ResolveIn,
    Tab,
)

router = APIRouter(prefix="/staff/requests", tags=["staff requests"])

Code = Annotated[str, Path(min_length=3, max_length=12)]


@router.get("")
async def queue(who: ActiveStaffDep, c: ContainerDep, tab: Tab = "waiting") -> QueueOut:
    return await c.requests_desk.queue(who, tab)


@router.get("/counts")
async def counts(who: ActiveStaffDep, c: ContainerDep) -> Counts:
    return await c.requests_desk.counts(who)


@router.get("/assignees")
async def assignees(who: ActiveStaffDep, c: ContainerDep) -> AssigneesOut:
    return await c.requests_desk.assignees(who)


@router.get("/{code}")
async def detail(code: Code, who: ActiveStaffDep, c: ContainerDep) -> RequestDetail:
    return await c.requests_desk.detail(who, code)


@router.post("/{code}/claim")
async def claim(code: Code, who: ActiveStaffDep, c: ContainerDep) -> RequestDetail:
    return await c.requests_desk.claim(who, code)


@router.post("/{code}/release")
async def release(code: Code, who: ActiveStaffDep, c: ContainerDep) -> RequestDetail:
    return await c.requests_desk.release(who, code)


@router.post("/{code}/assign")
async def assign(code: Code, body: AssignIn, who: ActiveStaffDep, c: ContainerDep) -> RequestDetail:
    return await c.requests_desk.assign(who, code, body.staff_id)


@router.post("/{code}/notes")
async def add_note(code: Code, body: NoteIn, who: ActiveStaffDep, c: ContainerDep) -> RequestDetail:
    return await c.requests_desk.note(who, code, body)


@router.post("/{code}/resolve")
async def resolve(code: Code, body: ResolveIn, who: ActiveStaffDep, c: ContainerDep) -> RequestDetail:
    return await c.requests_desk.resolve(who, code, body)
