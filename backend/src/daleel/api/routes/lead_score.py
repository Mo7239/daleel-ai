"""The ML lead score for the team (batch L2; services/lead_score.py has the rules).

    GET  /staff/lead-score                           admin: the active version (its test numbers against the rule,
                                                     bands, calibration, SHAP importance, report) and every version
    POST /staff/lead-score/versions/{v}/activate     admin: use this version (only one that passed its test)
    POST /staff/lead-score/run                       admin: score every active lead now
    GET  /staff/lead-score/leads?band=&limit=        team: the scored leads, the likeliest first
    GET  /staff/lead-score/customers/{id}            team: a customer's score, its reasons, its history, and the full
                                                     SHAP breakdown of it right now
"""
from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from daleel.api.deps import ActiveStaffDep, AdminDep, ContainerDep
from daleel.core.errors import Conflict
from daleel.domain.enums import LeadBand
from daleel.services.lead_score import CustomerScore, LeadScoreOut, ModelPage, RunOut, VersionOut

router = APIRouter(prefix="/staff/lead-score", tags=["staff lead score"])


@router.get("")
async def page(who: AdminDep, c: ContainerDep) -> ModelPage:
    return await c.lead_score.page()


@router.post("/versions/{version}/activate")
async def activate(version: str, who: AdminDep, c: ContainerDep) -> VersionOut:
    return await c.lead_score.activate(who.subject_id, version)


@router.post("/run")
async def run(who: AdminDep, c: ContainerDep) -> RunOut:
    out = await c.lead_score.run()
    if out is None:
        raise Conflict("مفيش إصدار مفعّل، أو التقييم شغال دلوقتي فعلاً.")
    return out


@router.get("/leads")
async def leads(who: ActiveStaffDep, c: ContainerDep, band: LeadBand | None = None,
                limit: Annotated[int, Query(ge=1, le=200)] = 50) -> list[LeadScoreOut]:
    return await c.lead_score.leads(band, limit)


@router.get("/customers/{customer_id}")
async def customer(customer_id: uuid.UUID, who: ActiveStaffDep, c: ContainerDep) -> CustomerScore:
    return await c.lead_score.customer(customer_id)
