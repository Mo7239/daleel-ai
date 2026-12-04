"""Recommendations on the home page (batch R1): GET /recommendations/home.

Anyone may ask: a signed-in customer gets their rows (مختارة ليك, كمّل من حيث وقفت, شبه اللي عجبك, على مقاس
ميزانيتك, جاهزة للاستلام, الأكتر مشاهدة), a visitor the shared ones. The units page's "الأنسب ليك" and a unit's
"وحدات شبيهة" are on routes/units.py; the arithmetic is in services/recommender.py.
"""
from __future__ import annotations

from fastapi import APIRouter

from daleel.api.deps import ContainerDep, OptionalCustomerDep
from daleel.services.recommendations import HomeOut

router = APIRouter(prefix="/recommendations", tags=["recommendations"])


@router.get("/home")
async def home(c: ContainerDep, who: OptionalCustomerDep) -> HomeOut:
    return await c.recommendations.home(who.subject_id if who else None)
