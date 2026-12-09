"""The admin's "المؤشرات": /staff/insights (admins only; services/insights.py has the numbers and the rules).

    GET /staff/insights?period=&demo=   today · 7d · 30d · 90d · month — everything on the page in one answer;
                                        demo=true counts the simulated customers in (for showing the page)
"""
from __future__ import annotations

from fastapi import APIRouter

from daleel.api.deps import AdminDep, ContainerDep
from daleel.services.insights import InsightsOut, Period

router = APIRouter(prefix="/staff/insights", tags=["staff insights"])


@router.get("")
async def overview(who: AdminDep, c: ContainerDep, period: Period = "30d", demo: bool = False) -> InsightsOut:
    return await c.insights.overview(period, demo)
