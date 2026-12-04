"""What Daleel can sell right now, project by project — read-only, no API calls, no cost.

    python -m scripts.agent_inventory

For writing evaluation scenarios against the real demo data: every project with a unit on the site (its market and
governorate), its customer documents that are live today, and its available units with the price a customer would
be told (a flat for rent: its monthly rent and terms; a plot: its total, area and use). Customer data is never read.
"""
from __future__ import annotations

import asyncio
import sys

from sqlalchemy import select

from daleel.core.clock import SystemClock
from daleel.core.config import get_settings
from daleel.core.logging import configure_logging
from daleel.db.models import Building, Document, DocumentVersion, Phase, Project, Unit
from daleel.db.session import Database
from daleel.domain.catalog import UnitSearch
from daleel.domain.enums import ApprovalStatus, DocumentAudience, Market, UnitStatus
from daleel.domain.places import FURNISHING_AR, GOVERNORATE_AR, LAND_USE_AR, MARKET_AR
from daleel.repositories.catalog import UnitRepository
from daleel.services.pricing import PricingService

MAX_UNITS = 12                     # per project: enough to write scenarios, not a dump of the whole catalogue
_ALL = UnitSearch()


async def main() -> int:
    settings = get_settings()
    configure_logging(settings)
    db = Database(settings.db)
    clock = SystemClock(settings.app.tz)
    pricing = PricingService(db, clock)
    try:
        async with db.session() as s:
            listed = (select(Phase.project_id).join(Building, Building.phase_id == Phase.id)
                      .join(Unit, Unit.building_id == Building.id).where(Unit.listed_at.is_not(None)))
            projects = list(await s.scalars(select(Project).where(Project.id.in_(listed)).order_by(Project.code)))
        for p in projects:
            print(f"\n=== {p.code} · {p.name_ar} · {MARKET_AR[p.market]} · {p.district_ar}، {p.city_ar} · "
                  f"{GOVERNORATE_AR[p.governorate]} ({p.governorate.value})")
            async with db.session() as s:
                docs = (await s.execute(
                    select(Document.code, Document.title_ar, DocumentVersion.label)
                    .join(DocumentVersion, DocumentVersion.document_id == Document.id)
                    .where(Document.project_id == p.id, Document.audience == DocumentAudience.EXTERNAL,
                           Document.indexed.is_(True), DocumentVersion.status == ApprovalStatus.ACTIVE)
                    .order_by(Document.code))).all()
                units = [u for u in await UnitRepository(s).search_available(_ALL, project_codes=[p.code],
                                                                              market=p.market)
                         if u.status is UnitStatus.AVAILABLE]
            print("  documents: " + (", ".join(f"{c} «{t}» v{v}" for c, t, v in docs) or "(none live)"))
            quotes = await pricing.quotes_for(units)
            print(f"  available units: {len(units)}")
            for u in units[:MAX_UNITS]:
                q = quotes[u.code]
                price = f"{q.price_egp:,}" if q.price_egp is not None else f"(no price: {q.status.value})"
                if p.market is Market.RENT and u.rental is not None:
                    extra = (f"rent {price}/month · deposit {u.rental.deposit_egp:,} · min {u.rental.min_months} "
                             f"months · {FURNISHING_AR[u.rental.furnishing]}")
                elif p.market is Market.LAND and u.land is not None:
                    extra = f"total {price} · {LAND_USE_AR[u.land.land_use]}"
                else:
                    extra = f"{u.unit_type.name_ar} · {price}"
                print(f"    {u.code} · {u.area_m2} m² · {extra} · from {u.delivery_date}")
    finally:
        await db.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
