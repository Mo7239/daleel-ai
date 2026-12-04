"""Leads: which project we sell, and the customer's lead in it. Shared by booking and CRM."""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from daleel.core.errors import Conflict, NotFound
from daleel.db.models import Customer, Lead, Project
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork


class ProjectDirectory:
    """Finds projects by code. With no code: the deployment's main project (APP__PROJECT_CODE) — still where leads,
    viewings and Daleel's answers live until the agent works across projects (batch P1). Looked up once, cached."""

    def __init__(self, db: Database, project_code: str) -> None:
        self._db = db
        self._code = project_code
        self._ids: dict[str, uuid.UUID] = {}

    @property
    def main_code(self) -> str:
        return self._code

    async def project_id(self, code: str | None = None) -> uuid.UUID:
        """`code` None → the main project. An unknown code → NotFound (a project is never created here)."""
        key = (code or self._code).strip().upper()
        if key not in self._ids:
            async with self._db.session() as s:
                found = await s.scalar(select(Project.id).where(Project.code == key))
            if found is None:
                raise NotFound(f"مفيش مشروع بالكود {key}.", project_code=key)
            self._ids[key] = found
        return self._ids[key]

    def forget(self, code: str) -> None:
        """A deleted project: drop it from the cache."""
        self._ids.pop(code.strip().upper(), None)


async def ensure_lead(db: Database, customer_id: uuid.UUID, project_id: uuid.UUID) -> uuid.UUID:
    """Get or create the customer's lead in a project (safe when two requests create it at the same moment)."""
    for _ in range(2):
        async with UnitOfWork(db) as uow:
            customer = await uow.session.get(Customer, customer_id)
            if customer is None or customer.deleted_at is not None:
                raise NotFound("الحساب ده مش موجود.", customer_id=str(customer_id))
            lead_id = await uow.session.scalar(
                select(Lead.id).where(Lead.customer_id == customer_id, Lead.project_id == project_id))
            if lead_id is not None:
                return lead_id
            lead = Lead(customer_id=customer_id, project_id=project_id)
            uow.session.add(lead)
            try:
                await uow.commit()
                return lead.id
            except IntegrityError:          # the other request created it first → read it on the next loop
                continue
    raise Conflict(reason="could not create lead")
