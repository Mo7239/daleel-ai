from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from daleel.db.models import Building, LandPlot, Phase, Project, RentalTerms, Unit
from daleel.domain.catalog import UnitSearch
from daleel.domain.enums import ConstructionStatus, Furnishing, Governorate, LandUse, Market, UnitStatus, Utilities

# what every caller needs next to a unit: building → phase → project, and the unit type (names, bedrooms)
_UNIT_RELATIONS = (selectinload(Unit.building).selectinload(Building.phase).selectinload(Phase.project),
                   selectinload(Unit.unit_type))


class UnitRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def get_by_code(self, code: str) -> Unit | None:
        """The unit with building → phase and its type loaded. A unit whose first price isn't live yet doesn't exist
        for the site, Daleel or bookings (listed_at is NULL)."""
        return await self._s.scalar(select(Unit).where(Unit.code == code.strip().upper(), Unit.listed_at.is_not(None))
                                    .options(*_UNIT_RELATIONS))

    async def get_many(self, codes: list[str]) -> list[Unit]:
        wanted = [c.strip().upper() for c in codes]
        return list(await self._s.scalars(select(Unit).where(Unit.code.in_(wanted), Unit.listed_at.is_not(None))
                                          .options(*_UNIT_RELATIONS)))

    async def search_available(self, q: UnitSearch, *, project_codes: Sequence[str] = (),
                               market: Market = Market.SALE, governorates: Sequence[Governorate] = (),
                               furnishing: Furnishing | None = None, land_uses: Sequence[LandUse] = (),
                               utilities: Utilities | None = None) -> list[Unit]:
        """Every AVAILABLE unit of `market` projects matching the physical filters (in `project_codes` and
        `governorates`, if given; a rental's `furnishing`). Units for sale only by default (batch P1): a rent
        project's flats are never offered as flats to buy.

        Price filters and the customer's rejections are applied by the service."""
        stmt = (select(Unit).join(Building).join(Phase).join(Project).options(*_UNIT_RELATIONS)
                .where(Unit.status == UnitStatus.AVAILABLE, Unit.listed_at.is_not(None), Project.market == market)
                .order_by(Unit.code))
        if project_codes:
            stmt = stmt.where(Project.code.in_(project_codes))
        if governorates:
            stmt = stmt.where(Project.governorate.in_(governorates))
        if furnishing is not None:
            stmt = stmt.join(RentalTerms, RentalTerms.unit_id == Unit.id).where(RentalTerms.furnishing == furnishing)
        if land_uses or utilities is not None:                       # a plot's facts (batch L1)
            stmt = stmt.join(LandPlot, LandPlot.unit_id == Unit.id)
            if land_uses:
                stmt = stmt.where(LandPlot.land_use.in_(land_uses))
            if utilities is not None:
                stmt = stmt.where(LandPlot.utilities == utilities)
        if q.exclude_codes:
            stmt = stmt.where(Unit.code.not_in(q.exclude_codes))
        if q.unit_types:
            stmt = stmt.where(Unit.unit_type_code.in_(q.unit_types))
        if q.phases:
            stmt = stmt.where(Phase.code.in_([p.strip().upper() for p in q.phases]))
        if q.ready_now is True:
            stmt = stmt.where(Phase.construction_status == ConstructionStatus.READY)
        elif q.ready_now is False:
            stmt = stmt.where(Phase.construction_status != ConstructionStatus.READY)
        if q.delivery_by is not None:
            stmt = stmt.where(Unit.delivery_date <= q.delivery_by)
        if q.views:
            stmt = stmt.where(Unit.view.in_(q.views))
        if q.finishing is not None:
            stmt = stmt.where(Unit.finishing == q.finishing)
        if q.floor_min is not None:
            stmt = stmt.where(Unit.floor >= q.floor_min)
        if q.floor_max is not None:
            stmt = stmt.where(Unit.floor <= q.floor_max)
        if q.garden_required is True:
            stmt = stmt.where(Unit.garden_m2 > 0)
        elif q.garden_required is False:
            stmt = stmt.where(Unit.garden_m2 == 0)
        if q.area_min_m2 is not None:
            stmt = stmt.where(Unit.area_m2 >= q.area_min_m2)
        if q.area_max_m2 is not None:
            stmt = stmt.where(Unit.area_m2 <= q.area_max_m2)
        return list(await self._s.scalars(stmt))
