from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from daleel.db.models import Fee, PaymentPlan, PlanPhaseRule, PriceList, UnitPrice


class ListedPrice(NamedTuple):
    """One unit's price in one list. The row's own dates (NULL: the list's) say when it is in force."""
    price_list: PriceList
    price_egp: int
    valid_from: date | None = None
    valid_until: date | None = None

    @property
    def starts(self) -> date:
        return self.valid_from or self.price_list.valid_from

    @property
    def ends(self) -> date | None:
        """The last day it may be quoted (None: open-ended)."""
        return self.valid_until if self.valid_until is not None else self.price_list.valid_until

    def in_force(self, today: date) -> bool:
        return self.starts <= today and (self.ends is None or today <= self.ends)


class PricingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def prices_for_unit(self, unit_id: uuid.UUID) -> list[ListedPrice]:
        """Every price this unit has in ANY list, whatever its status (the service decides what counts)."""
        stmt = (select(PriceList, UnitPrice.price_egp, UnitPrice.valid_from, UnitPrice.valid_until)
                .join(UnitPrice, UnitPrice.price_list_id == PriceList.id)
                .where(UnitPrice.unit_id == unit_id)
                .order_by(PriceList.valid_from, PriceList.created_at))
        return [ListedPrice(pl, price, start, end) for pl, price, start, end in (await self._s.execute(stmt)).all()]

    async def prices_for_units(self, unit_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[ListedPrice]]:
        """Same as `prices_for_unit` for many units in ONE query (search results, comparisons)."""
        if not unit_ids:
            return {}
        stmt = (select(UnitPrice.unit_id, PriceList, UnitPrice.price_egp, UnitPrice.valid_from, UnitPrice.valid_until)
                .join(PriceList, UnitPrice.price_list_id == PriceList.id)
                .where(UnitPrice.unit_id.in_(unit_ids))
                .order_by(PriceList.valid_from, PriceList.created_at))
        out: dict[uuid.UUID, list[ListedPrice]] = defaultdict(list)
        for unit_id, pl, price, start, end in (await self._s.execute(stmt)).all():
            out[unit_id].append(ListedPrice(pl, price, start, end))
        return out

    async def plans_for_phase(self, phase_id: uuid.UUID) -> list[tuple[PaymentPlan, PlanPhaseRule]]:
        stmt = (select(PaymentPlan, PlanPhaseRule)
                .join(PlanPhaseRule, PlanPhaseRule.plan_code == PaymentPlan.code)
                .where(PlanPhaseRule.phase_id == phase_id, PaymentPlan.is_active.is_(True))
                .order_by(PaymentPlan.down_payment_pct.desc()))
        return [(plan, rule) for plan, rule in (await self._s.execute(stmt)).all()]

    async def fees_for_project(self, project_id: uuid.UUID) -> list[Fee]:
        stmt = select(Fee).where(Fee.project_id == project_id).order_by(Fee.optional, Fee.code)
        return list(await self._s.scalars(stmt))
