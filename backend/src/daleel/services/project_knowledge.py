"""ProjectKnowledge — which project's documents answer a question, decided by the server, never guessed by the model.

Projects have different policies (a deposit, a refund window, pets, payment plans), and a customer often talks about
units of several projects in one chat ("the first one", then "and the second?"). So the model names the UNITS the
question is about; this service finds each unit's project in the database and asks KnowledgeService once per
project. The answers come back separately, each named by its project and the units it applies to, so a passage of
one project can never answer for another.

Which project(s), in order:
  1. `unit_codes`  → the projects of those units (unknown codes → NotFound; nothing is guessed);
  2. `project`     → that project (a code from the agent's project list; unknown → NotFound);
  3. the project the customer STATED (CRM);
  4. only one project has documents → that one;
  5. otherwise → each project with documents answers, side by side (at most MAX_OVERVIEW, the question embedded
     once) — what a sales person says when the customer hasn't picked a project yet; more → no answer, and the
     projects to ask the customer about (`choose_from`).
"""
from __future__ import annotations

import asyncio
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select

from daleel.core.clock import Clock
from daleel.core.errors import NotFound, ValidationFailed
from daleel.db.models import Project
from daleel.db.session import Database
from daleel.domain.knowledge import KnowledgeQuery, KnowledgeScope, ProjectAnswer, ProjectChoice, ScopedKnowledge
from daleel.domain.places import GOVERNORATE_AR
from daleel.repositories.catalog import UnitRepository
from daleel.repositories.chunks import ChunkRepository
from daleel.services.catalog import CatalogService
from daleel.services.knowledge import KnowledgeService

MAX_SCOPE_UNITS = 4                    # a question about more units than a comparison holds is not one question
MAX_OVERVIEW = 4                       # projects answered side by side when the customer hasn't picked one


@dataclass(frozen=True, slots=True)
class _Scope:
    project: Project
    applies_to: tuple[str, ...] = ()


def _choice(p: Project) -> ProjectChoice:
    return ProjectChoice(project_code=p.code, project_name_ar=p.name_ar, market=p.market.value,
                         place_ar=f"{p.city_ar}، {GOVERNORATE_AR[p.governorate]}")


class ProjectKnowledge:
    def __init__(self, db: Database, clock: Clock, knowledge: KnowledgeService, catalog: CatalogService) -> None:
        self._db, self._clock, self._knowledge, self._catalog = db, clock, knowledge, catalog

    async def search(self, query: KnowledgeQuery, *, unit_codes: Sequence[str] = (), project: str | None = None,
                     customer_id: uuid.UUID | None = None) -> ScopedKnowledge:
        how, scopes = await self._scopes(unit_codes, project, customer_id)
        if how is KnowledgeScope.ASK:
            return ScopedKnowledge(scope=how, choose_from=tuple(_choice(sc.project) for sc in scopes))
        vectors = await self._knowledge.embed(query) if len(scopes) > 1 else None
        results = await asyncio.gather(*(self._knowledge.search(query, sc.project.code, vectors) for sc in scopes))
        return ScopedKnowledge(scope=how, answers=tuple(
            ProjectAnswer(project_code=sc.project.code, project_name_ar=sc.project.name_ar,
                          market=sc.project.market.value, applies_to=sc.applies_to, result=r)
            for sc, r in zip(scopes, results, strict=True)))

    async def _scopes(self, unit_codes: Sequence[str], project: str | None,
                      customer_id: uuid.UUID | None) -> tuple[KnowledgeScope, list[_Scope]]:
        codes = list(dict.fromkeys(c.strip().upper() for c in unit_codes if c.strip()))
        if codes:
            return KnowledgeScope.UNITS, await self._of_units(codes)
        if project:
            return KnowledgeScope.PROJECT, [_Scope(await self._project(project))]
        if customer_id is not None:
            stated = (await self._catalog.buyer_context(customer_id)).project_scope
            if stated:
                found = await self._find(stated)
                if found is not None:
                    return KnowledgeScope.CUSTOMER, [_Scope(found)]
        async with self._db.session() as s:
            found_all = await ChunkRepository(s).projects_with_documents(self._clock.today_local())
        documented = [_Scope(p) for p in found_all]
        if len(documented) == 1:
            return KnowledgeScope.ONLY, documented
        return (KnowledgeScope.OVERVIEW if len(documented) <= MAX_OVERVIEW else KnowledgeScope.ASK), documented

    async def _of_units(self, codes: list[str]) -> list[_Scope]:
        if len(codes) > MAX_SCOPE_UNITS:
            raise ValidationFailed(f"اسأل عن {MAX_SCOPE_UNITS} وحدات بالكتير في المرة.", count=len(codes))
        async with self._db.session() as s:
            units = {u.code: u for u in await UnitRepository(s).get_many(codes)}
        missing = [c for c in codes if c not in units]
        if missing:
            raise NotFound(f"مش لاقي الوحدات دي: {', '.join(missing)}", missing=missing)
        by_project: dict[str, tuple[Project, list[str]]] = {}          # in the order the units were named
        for code in codes:
            p = units[code].building.phase.project
            by_project.setdefault(p.code, (p, []))[1].append(code)
        return [_Scope(p, tuple(c)) for p, c in by_project.values()]

    async def _project(self, code: str) -> Project:
        found = await self._find(code)
        if found is None:
            raise NotFound(f"مفيش مشروع بالكود {code.strip().upper()}.", project_code=code)
        return found

    async def _find(self, code: str) -> Project | None:
        async with self._db.session() as s:
            return await s.scalar(select(Project).where(Project.code == code.strip().upper()))
