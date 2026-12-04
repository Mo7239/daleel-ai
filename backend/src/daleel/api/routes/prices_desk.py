"""The team dashboard's "الأسعار": /staff/prices (services/price_desk.py has the rules).

    GET    /staff/prices                          the board: ?q=&building=&view=all|expiring|pending|unpriced|conflict
                                                  &project= (one project's units; none → the main project)
    GET    /staff/prices/counts                   waiting requests (the admins' badge) and prices ending soon
    POST   /staff/prices/preview                  the review of a change before sending / publishing it
    POST   /staff/prices/requests                 send it (staff: to the admins; admin: live, after `confirmed`)
    GET    /staff/prices/requests                 ?tab=pending|mine|done&page=
    GET    /staff/prices/requests/{code}          one request
    POST   /staff/prices/requests/{code}/approve  an admin
    POST   /staff/prices/requests/{code}/reject   an admin, with a note
    POST   /staff/prices/requests/{code}/cancel   whoever prepared it, while it waits
"""
from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Path, Query, status

from daleel.api.deps import ActiveStaffDep, AdminDep, ContainerDep
from daleel.services.price_desk import (
    BoardOut,
    BoardView,
    CountsOut,
    DecisionIn,
    DraftOut,
    PriceDraft,
    RequestOut,
    RequestsOut,
    RequestsTab,
)

router = APIRouter(prefix="/staff/prices", tags=["staff prices"])

Code = Annotated[str, Path(min_length=4, max_length=12)]
ProjectQ = Annotated[str | None, Query(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")]   # batch R1


@router.get("")
async def board(who: ActiveStaffDep, c: ContainerDep, q: Annotated[str, Query(max_length=10)] = "",
                building: uuid.UUID | None = None, view: BoardView = "all",
                page: Annotated[int, Query(ge=1, le=1000)] = 1,
                project: ProjectQ = None) -> BoardOut:
    return await c.price_desk.board(q, building, view, page, project)


@router.get("/counts")
async def counts(who: ActiveStaffDep, c: ContainerDep) -> CountsOut:
    return await c.price_desk.counts()


@router.post("/preview")
async def preview(body: PriceDraft, who: ActiveStaffDep, c: ContainerDep) -> DraftOut:
    return await c.price_desk.preview(who, body)


@router.post("/requests", status_code=status.HTTP_201_CREATED)
async def submit(body: PriceDraft, who: ActiveStaffDep, c: ContainerDep) -> RequestOut:
    return await c.price_desk.submit(who, body)


@router.get("/requests")
async def requests(who: ActiveStaffDep, c: ContainerDep, tab: RequestsTab = "pending",
                   page: Annotated[int, Query(ge=1, le=1000)] = 1) -> RequestsOut:
    return await c.price_desk.requests(who, tab, page)


@router.get("/requests/{code}")
async def request(code: Code, who: ActiveStaffDep, c: ContainerDep) -> RequestOut:
    return await c.price_desk.request(who, code)


@router.post("/requests/{code}/approve")
async def approve(code: Code, who: AdminDep, c: ContainerDep) -> RequestOut:
    return await c.price_desk.approve(who, code)


@router.post("/requests/{code}/reject")
async def reject(code: Code, body: DecisionIn, who: AdminDep, c: ContainerDep) -> RequestOut:
    return await c.price_desk.reject(who, code, body.note)


@router.post("/requests/{code}/cancel")
async def cancel(code: Code, who: ActiveStaffDep, c: ContainerDep) -> RequestOut:
    return await c.price_desk.cancel(who, code)
