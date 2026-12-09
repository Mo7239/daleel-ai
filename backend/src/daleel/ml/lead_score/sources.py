"""Where the lead score reads from the database (batch L1: the price list the simulated market sells; batch L2 adds
the real leads' histories).
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import select

from daleel.db.models import Building, Phase, PriceList, Project, Unit, UnitPrice
from daleel.db.session import Database
from daleel.domain.enums import ApprovalStatus, Market, UnitTypeCode


async def sale_price_list(db: Database) -> list[tuple[str, str, int]]:
    """Every listed unit for sale (not rentals, not land plots) with its last approved price: (code, type, EGP).
    Its status does not matter here: the simulated market starts with everything on sale."""
    async with db.session() as s:
        rows = (await s.execute(
            select(Unit.code, Unit.unit_type_code, UnitPrice.price_egp, PriceList.valid_from)
            .join(UnitPrice, UnitPrice.unit_id == Unit.id)
            .join(PriceList, PriceList.id == UnitPrice.price_list_id)
            .join(Building, Building.id == Unit.building_id)
            .join(Phase, Phase.id == Building.phase_id)
            .join(Project, Project.id == Phase.project_id)
            .where(PriceList.status == ApprovalStatus.ACTIVE, Unit.listed_at.is_not(None),
                   Project.market == Market.SALE, Unit.unit_type_code != UnitTypeCode.LAND_PLOT)
        )).all()
    latest: dict[str, tuple[str, int, date]] = {}
    for code, unit_type, price, since in rows:
        if code not in latest or since > latest[code][2]:
            latest[code] = (unit_type.value, int(price), since)
    return sorted((code, t, p) for code, (t, p, _) in latest.items())
