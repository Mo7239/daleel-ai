"""Favorites ("المفضلة"): the heart on a unit card.

    add      a row in `favorite` (adding twice is harmless) + the recommender's event + Daleel learns the customer
             LIKES this unit (the same CRM record the chat writes when they say "عجبتني دي")
    remove   the row goes + the event; "liked" falls back to "shown" (never touches a "rejected" they said in chat)
    list     the cards, newest first — sold and reserved ones too (the page shows what happened to them)
    codes    just the codes: the site loads them once to fill the hearts

Favorites survive a unit being sold: the customer chose it, so it stays until THEY remove it.
"""
from __future__ import annotations

import uuid

from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.mysql import insert

from daleel.core.clock import Clock
from daleel.core.errors import Conflict, NotFound
from daleel.core.logging import get_logger
from daleel.db.models import Favorite, InteractionEvent, Lead, LeadUnit, Unit
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.enums import ActorType, FeedbackReason, InteractionKind, UnitFeedback
from daleel.services.cards import CardBuilder, UnitCard
from daleel.services.crm import CrmService

log = get_logger(__name__)

MAX_FAVORITES = 100              # far beyond what a person saves; stops a script from filling the table


class FavoritesOut(BaseModel):
    """Output: GET /me/favorites — newest first."""
    cards: list[UnitCard]


class FavoriteCodesOut(BaseModel):
    """Output: GET /me/favorites/codes and of every add/remove — the hearts to fill."""
    codes: list[str]


class FavoritesService:
    def __init__(self, db: Database, clock: Clock, cards: CardBuilder, crm: CrmService) -> None:
        self._db = db
        self._clock = clock
        self._cards = cards
        self._crm = crm

    async def codes(self, customer_id: uuid.UUID) -> list[str]:
        stmt = (select(Unit.code).join(Favorite, Favorite.unit_id == Unit.id)
                .where(Favorite.customer_id == customer_id).order_by(Favorite.created_at.desc(), Unit.code))
        async with self._db.session() as s:
            return list((await s.scalars(stmt)).all())

    async def page(self, customer_id: uuid.UUID) -> FavoritesOut:
        return FavoritesOut(cards=await self._cards.build(await self.codes(customer_id)))

    async def add(self, customer_id: uuid.UUID, unit_code: str) -> list[str]:
        unit_id, code = await self._unit(unit_code)
        now = self._clock.now_utc()
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            count = len((await s.scalars(select(Favorite.unit_id).where(Favorite.customer_id == customer_id))).all())
            if count >= MAX_FAVORITES:
                raise Conflict(f"المفضلة فيها {MAX_FAVORITES} وحدة. شيل حاجة الأول.", customer_id=str(customer_id))
            added = await s.execute(insert(Favorite).values(customer_id=customer_id, unit_id=unit_id, created_at=now)
                                    .prefix_with("IGNORE"))
            if getattr(added, "rowcount", 0):
                s.add(InteractionEvent(customer_id=customer_id, unit_id=unit_id, kind=InteractionKind.FAVORITE,
                                       occurred_at=now))
            await uow.commit()
        await self._crm.record_unit_feedback(customer_id, code, UnitFeedback.LIKED, FeedbackReason.NONE,
                                             actor=ActorType.CUSTOMER)
        log.info("favorite_added", unit=code)
        return await self.codes(customer_id)

    async def remove(self, customer_id: uuid.UUID, unit_code: str) -> list[str]:
        unit_id, code = await self._unit(unit_code)
        now = self._clock.now_utc()
        async with UnitOfWork(self._db) as uow:
            s = uow.session
            gone = await s.execute(delete(Favorite).where(Favorite.customer_id == customer_id,
                                                          Favorite.unit_id == unit_id))
            if getattr(gone, "rowcount", 0):
                s.add(InteractionEvent(customer_id=customer_id, unit_id=unit_id, kind=InteractionKind.UNFAVORITE,
                                       occurred_at=now))
                leads = select(Lead.id).where(Lead.customer_id == customer_id).scalar_subquery()
                await s.execute(update(LeadUnit).where(LeadUnit.lead_id.in_(leads), LeadUnit.unit_id == unit_id,
                                                       LeadUnit.feedback == UnitFeedback.LIKED)
                                .values(feedback=UnitFeedback.SHOWN, updated_at=now))
            await uow.commit()
        log.info("favorite_removed", unit=code)
        return await self.codes(customer_id)

    async def _unit(self, unit_code: str) -> tuple[uuid.UUID, str]:
        code = unit_code.strip().upper()
        async with self._db.session() as s:
            unit_id = await s.scalar(select(Unit.id).where(Unit.code == code, Unit.listed_at.is_not(None)))
        if unit_id is None:
            raise NotFound(f"مفيش وحدة بالكود {code}.", unit_code=code)
        return unit_id, code
