"""The team dashboard's "المعاينات": /staff/viewings (services/viewings_board.py has the rules).

    GET    /staff/viewings                          the strip: yesterday + 13 days, viewings per day
    GET    /staff/viewings/days/{day}               one day: its hours, who booked each, the numbers
    POST   /staff/viewings/{code}/attendance        {"attended": true|false} — حضر / محضرش
    POST   /staff/viewings/{code}/cancel            {"reason": ...} — the customer is emailed (never the reason)
    POST   /staff/viewings/hours/{slot_id}/close    no new bookings at that hour
    POST   /staff/viewings/hours/{slot_id}/open
"""
from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Path, Query

from daleel.api.deps import ActiveStaffDep, ContainerDep
from daleel.services.viewings_board import CancelIn, DayOut, DaysOut, HourOut, MarkIn, ViewingRow

router = APIRouter(prefix="/staff/viewings", tags=["staff viewings"])

Code = Annotated[str, Path(min_length=3, max_length=12)]
ProjectQ = Annotated[str | None, Query(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")]   # batch P1


@router.get("")
async def days(who: ActiveStaffDep, c: ContainerDep, project: ProjectQ = None) -> DaysOut:
    return await c.viewings_board.days(project)


@router.get("/days/{day}")
async def day(day: date, who: ActiveStaffDep, c: ContainerDep, project: ProjectQ = None) -> DayOut:
    return await c.viewings_board.day(day, project)


@router.post("/{code}/attendance")
async def attendance(code: Code, body: MarkIn, who: ActiveStaffDep, c: ContainerDep) -> ViewingRow:
    return await c.viewings_board.mark(who, code, body.attended)


@router.post("/{code}/cancel")
async def cancel(code: Code, body: CancelIn, who: ActiveStaffDep, c: ContainerDep) -> ViewingRow:
    return await c.viewings_board.cancel(who, code, body.reason)


@router.post("/hours/{slot_id}/close")
async def close_hour(slot_id: uuid.UUID, who: ActiveStaffDep, c: ContainerDep) -> HourOut:
    return await c.viewings_board.close_hour(who, slot_id, closed=True)


@router.post("/hours/{slot_id}/open")
async def open_hour(slot_id: uuid.UUID, who: ActiveStaffDep, c: ContainerDep) -> HourOut:
    return await c.viewings_board.close_hour(who, slot_id, closed=False)
