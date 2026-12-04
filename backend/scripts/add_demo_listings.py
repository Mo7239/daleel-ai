"""Demo data for the agent phase: 10 more flats for rent and 10 more plots, made exactly like the team makes them.

    python -m scripts.add_demo_listings                     # RRE-002..RRE-011 and RM-002..RM-011
    python -m scripts.add_demo_listings --rent RRE --land RM

Each one goes through the staff form's own service (UnitsDesk.create, as the first admin, confirmed): the same
checks, audit line and live price as a unit added from "الوحدات". They reuse the photos and the video of the
project's first unit (RRE-001 / RM-001), so nothing is uploaded. Safe to run again: a code that exists is skipped.
The facts follow the projects' PDFs (a plot's building ratio and height by its use).
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from daleel.api.container import Container, build_container
from daleel.auth.sessions import Principal
from daleel.core.config import get_settings
from daleel.core.errors import DaleelError
from daleel.core.logging import configure_logging
from daleel.db.models import Building, Phase, Project, Staff, Unit, UnitMedia
from daleel.domain.enums import MediaKind, SessionSubject, StaffRole
from daleel.services.units_desk import UnitIn

# code suffix, type, m², floor, garden m², bathrooms, view, finishing, rent/month, deposit, shortest contract,
# furnishing, available from — none between 8,000 and 9,000 a month (RRE-001 is 8,000)
RENTALS: list[tuple[Any, ...]] = [
    (2, "apartment_2br", 95, 1, 0, 1, "street", "fully_finished", 6_500, 13_000, 12, "unfurnished", date(2026, 12, 15)),
    (3, "apartment_2br", 105, 2, 0, 1, "internal", "fully_finished", 7_200, 15_000, 12, "semi_furnished",
     date(2026, 12, 15)),
    (4, "apartment_3br", 140, 3, 0, 2, "garden", "fully_finished", 9_500, 19_000, 12, "unfurnished", date(2027, 1, 1)),
    (5, "apartment_3br", 150, 4, 0, 2, "street", "fully_finished", 11_000, 22_000, 12, "semi_furnished",
     date(2027, 1, 1)),
    (6, "apartment_3br", 160, 5, 0, 2, "garden", "fully_finished", 13_500, 27_000, 12, "furnished", date(2026, 12, 15)),
    (7, "apartment_2br", 110, 0, 40, 1, "garden", "fully_finished", 7_800, 15_600, 6, "furnished", date(2026, 12, 15)),
    (8, "duplex", 210, 6, 0, 3, "garden", "fully_finished", 18_000, 36_000, 24, "furnished", date(2027, 2, 1)),
    (9, "apartment_2br", 100, 2, 0, 1, "internal", "semi_finished", 6_000, 12_000, 6, "unfurnished",
     date(2026, 12, 15)),
    (10, "apartment_3br", 135, 1, 0, 2, "street", "fully_finished", 9_800, 19_600, 12, "furnished", date(2027, 1, 1)),
    (11, "apartment_2br", 120, 7, 0, 2, "street", "fully_finished", 7_600, 16_000, 24, "semi_furnished",
     date(2027, 2, 1)),
]

# code suffix, use, m², price per m², facades, frontage m, street m, utilities, papers, available from — no
# residential plot between 5.4 and 6 million (RM-001 is 5,400,000)
PLOTS: list[tuple[Any, ...]] = [
    (2, "residential", 300, 9_500, 1, 15, 12, "full", "registered", date(2026, 12, 15)),
    (3, "residential", 400, 10_000, 2, 20, 15, "full", "registered", date(2026, 12, 15)),
    (4, "residential", 450, 9_800, 1, 18, 12, "partial", "preliminary", date(2027, 1, 1)),
    (5, "residential", 600, 11_000, 2, 24, 20, "full", "registered", date(2026, 12, 15)),
    (6, "residential", 700, 10_500, 1, 25, 15, "full", "allocation", date(2027, 1, 1)),
    (7, "mixed", 500, 13_000, 2, 22, 20, "full", "registered", date(2026, 12, 15)),
    (8, "mixed", 800, 12_500, 3, 30, 25, "full", "registered", date(2027, 2, 1)),
    (9, "commercial", 600, 15_000, 2, 25, 30, "full", "registered", date(2026, 12, 15)),
    (10, "commercial", 1_000, 14_000, 1, 35, 30, "partial", "preliminary", date(2027, 2, 1)),
    (11, "residential", 350, 9_000, 1, 14, 10, "none", "allocation", date(2027, 1, 1)),
]
BY_USE = {"residential": (60, 4), "mixed": (65, 5), "commercial": (70, 3)}       # building ratio %, ground + N


async def _template(s: Any, prefix: str) -> tuple[uuid.UUID, list[str], str]:
    """The project's first unit: its building, its photos in order, its video."""
    unit = await s.scalar(select(Unit).where(Unit.code == f"{prefix}-001"))
    if unit is None:
        raise SystemExit(f"❌ مفيش وحدة {prefix}-001 أبدأ منها (صورها وفيديوها).")
    media = list(await s.scalars(select(UnitMedia).where(UnitMedia.unit_id == unit.id)
                                 .order_by(UnitMedia.sort_order)))
    photos = [m.uri for m in media if m.kind is MediaKind.PHOTO]
    video = next(m.uri for m in media if m.kind is MediaKind.VIDEO)
    return unit.building_id, photos, video


def _rent(prefix: str, building: uuid.UUID, photos: list[str], video: str, row: tuple[Any, ...]) -> UnitIn:
    n, kind, area, floor, garden, baths, view, finishing, rent, deposit, months, furnishing, start = row
    return UnitIn(code=f"{prefix}-{n:03d}", building_id=building, unit_type_code=kind, floor=floor,
                  area_m2=Decimal(area), garden_m2=Decimal(garden), bathrooms=baths, view=view, finishing=finishing,
                  delivery_date=start, rent={"deposit_egp": deposit, "min_months": months, "furnishing": furnishing},
                  photo_keys=photos, video_key=video, price_egp=rent, confirmed=True)


def _plot(prefix: str, building: uuid.UUID, photos: list[str], video: str, row: tuple[Any, ...]) -> UnitIn:
    n, use, area, per_m2, facades, frontage, street, utilities, papers, start = row
    ratio, floors = BY_USE[use]
    return UnitIn(code=f"{prefix}-{n:03d}", building_id=building, unit_type_code="apartment_2br", floor=0,
                  area_m2=Decimal(area), garden_m2=Decimal(0), view="street", finishing="semi_finished",
                  delivery_date=start,
                  land={"land_use": use, "build_ratio_pct": ratio, "floors_above_ground": floors,
                        "frontage_m": Decimal(frontage), "street_width_m": Decimal(street), "facades": facades,
                        "utilities": utilities, "papers": papers},
                  photo_keys=photos, video_key=video, price_egp=area * per_m2, confirmed=True)


async def add(container: Container, rent_prefix: str, land_prefix: str) -> int:
    """How many were added (0 when all were there already); -1 when one was refused (the rest stop)."""
    async with container.db.session() as s:
        admin = await s.scalar(select(Staff.id).where(Staff.role == StaffRole.ADMIN, Staff.disabled_at.is_(None),
                                                      Staff.deleted_at.is_(None)).order_by(Staff.created_at))
        if admin is None:
            print("❌ مفيش أدمن — اعمل واحد بـ python -m scripts.create_admin الأول.")
            return -1
        rent_t = await _template(s, rent_prefix)
        land_t = await _template(s, land_prefix)
        existing = set(await s.scalars(select(Unit.code).join(Building).join(Phase).join(Project)
                                       .where(Project.listing_prefix.in_([rent_prefix, land_prefix]))))
    me = Principal(subject=SessionSubject.STAFF, subject_id=admin, session_id=uuid.uuid4(), role=StaffRole.ADMIN)
    bodies = [_rent(rent_prefix, *rent_t, r) for r in RENTALS] + [_plot(land_prefix, *land_t, p) for p in PLOTS]
    added = 0
    for body in bodies:
        if body.code in existing:
            print(f"  same    {body.code} (already there)")
            continue
        try:
            await container.units_desk.create(me, body)
        except DaleelError as exc:
            print(f"❌ {body.code}: {exc.message_ar}")
            return -1
        added += 1
        print(f"  added   {body.code} · {body.price_egp:,}")
    return added


async def main(rent_prefix: str, land_prefix: str) -> int:
    settings = get_settings()
    configure_logging(settings)
    container = build_container(settings)
    try:
        added = await add(container, rent_prefix, land_prefix)
    finally:
        await container.close()
    if added < 0:
        return 1
    print(f"\n✅ اتضاف {added} وحدة.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rent", default="RRE", help="the rent project's code prefix")
    parser.add_argument("--land", default="RM", help="the land project's code prefix")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.rent.upper(), args.land.upper())))
