"""The admin's "الموظفين" page: /staff/team (admins only; services/team.py has the rules).

    GET    /staff/team                       everyone (not deleted)
    POST   /staff/team                       add: name, mobile number, role → the temporary password, ONCE
    POST   /staff/team/{id}/password         a new temporary password (they forgot theirs), ONCE
    POST   /staff/team/{id}/disable          no sign-in, every session ends
    POST   /staff/team/{id}/enable
    DELETE /staff/team/{id}                  for good (history kept as "موظف محذوف")
    GET    /staff/team/performance?period=   "أداء الفريق": 7d · 30d · month
"""
from __future__ import annotations

import uuid
from http import HTTPStatus

from fastapi import APIRouter

from daleel.api.deps import AdminDep, ContainerDep
from daleel.services.team import Member, MemberIn, PasswordOut, TeamOut
from daleel.services.team_performance import PerformanceOut, Period

router = APIRouter(prefix="/staff/team", tags=["staff team"])


@router.get("")
async def members(who: AdminDep, c: ContainerDep) -> TeamOut:
    return await c.team.members(who)


@router.get("/performance")
async def performance(who: AdminDep, c: ContainerDep, period: Period = "30d") -> PerformanceOut:
    return await c.performance.report(period)


@router.post("", status_code=HTTPStatus.CREATED)
async def add(body: MemberIn, who: AdminDep, c: ContainerDep) -> PasswordOut:
    return await c.team.add(who, body)


@router.post("/{staff_id}/password")
async def new_password(staff_id: uuid.UUID, who: AdminDep, c: ContainerDep) -> PasswordOut:
    return await c.team.new_password(who, staff_id)


@router.post("/{staff_id}/disable")
async def disable(staff_id: uuid.UUID, who: AdminDep, c: ContainerDep) -> Member:
    return await c.team.disable(who, staff_id)


@router.post("/{staff_id}/enable")
async def enable(staff_id: uuid.UUID, who: AdminDep, c: ContainerDep) -> Member:
    return await c.team.enable(who, staff_id)


@router.delete("/{staff_id}", status_code=HTTPStatus.NO_CONTENT)
async def delete(staff_id: uuid.UUID, who: AdminDep, c: ContainerDep) -> None:
    await c.team.delete(who, staff_id)
