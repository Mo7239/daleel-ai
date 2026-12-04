"""Unit cards: the ONE card the site shows for a unit — on the units page and under the agent's replies in the chat.

The agent only names the units (TurnResult.unit_codes, codes a tool returned). The card's facts come from the
database here, never from the model's text: the official price (the active price list, or no price when it may not
be said), area, rooms, floor, delivery, finishing, the cover photo. The chat saves its cards with the reply as a
snapshot, so an old message keeps showing what the customer saw that day even after a price list changes.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from pydantic import BaseModel, ConfigDict

from daleel.core.logging import get_logger
from daleel.db.models import Unit
from daleel.db.session import Database
from daleel.domain.catalog import UnitDetails
from daleel.domain.enums import (
    ConstructionStatus,
    Furnishing,
    Governorate,
    LandPapers,
    LandUse,
    Market,
    UnitStatus,
    Utilities,
)
from daleel.domain.labels import FINISHING_AR, VIEW_AR
from daleel.domain.places import FURNISHING_AR, GOVERNORATE_AR, LAND_USE_AR, PAPERS_AR, UTILITIES_AR
from daleel.domain.pricing import QuoteStatus
from daleel.repositories.catalog import UnitRepository
from daleel.repositories.media import MediaRepository
from daleel.services.catalog import CatalogService
from daleel.services.media import MediaStore, photo_urls

log = get_logger(__name__)


class RentCard(BaseModel):
    """A flat for rent's terms on its card (batch R1). Its price is the monthly rent; `delivery` is "متاحة من"."""
    model_config = ConfigDict(frozen=True)

    deposit_egp: int                   # "التأمين"
    min_months: int                    # the shortest contract
    furnishing: Furnishing
    furnishing_ar: str                 # "مفروشة"


class LandCard(BaseModel):
    """A plot's facts on its card (batch L1). Its price is the total; the pages show the price per m² beside it."""
    model_config = ConfigDict(frozen=True)

    land_use: LandUse
    land_use_ar: str                   # "سكني"
    build_ratio_pct: int               # 60
    floors_above_ground: int           # 4 → "أرضي + 4"
    frontage_m: float
    street_width_m: float
    facades: int                       # 2 = ناصية
    utilities: Utilities
    utilities_ar: str                  # "مرافق كاملة"
    papers: LandPapers
    papers_ar: str                     # "مسجلة"


class Where(BaseModel):
    """Which project a card's unit is in, and where (batch R1): the pages show more than one project now."""
    model_config = ConfigDict(frozen=True)

    project: str = ""                  # "RH"
    project_ar: str = ""               # "ريحانة"
    place_ar: str = ""                 # "المنصورة، الدقهلية"
    governorate: Governorate | None = None
    market: Market = Market.SALE
    rent: RentCard | None = None
    land: LandCard | None = None

    @classmethod
    def of(cls, unit: Unit) -> Where:
        """Input: a unit loaded with building → phase → project (its rental terms load with it)."""
        p = unit.building.phase.project
        terms = unit.rental
        return cls(project=p.code, project_ar=p.name_ar, place_ar=f"{p.city_ar}، {GOVERNORATE_AR[p.governorate]}",
                   governorate=p.governorate, market=p.market,
                   rent=RentCard(deposit_egp=terms.deposit_egp, min_months=terms.min_months,
                                 furnishing=terms.furnishing, furnishing_ar=FURNISHING_AR[terms.furnishing])
                   if terms else None,
                   land=_land_card(unit))


def _land_card(unit: Unit) -> LandCard | None:
    plot = unit.land
    if plot is None:
        return None
    return LandCard(land_use=plot.land_use, land_use_ar=LAND_USE_AR[plot.land_use],
                    build_ratio_pct=plot.build_ratio_pct, floors_above_ground=plot.floors_above_ground,
                    frontage_m=float(plot.frontage_m), street_width_m=float(plot.street_width_m),
                    facades=plot.facades, utilities=plot.utilities, utilities_ar=UTILITIES_AR[plot.utilities],
                    papers=plot.papers, papers_ar=PAPERS_AR[plot.papers])


class UnitCard(BaseModel):
    """Output: one card (JSON on the units page, in the SSE `reply` event, in the history, and in message.display).
    Fields added later have defaults, so cards saved in older messages still read."""
    model_config = ConfigDict(frozen=True)

    code: str                          # "B-418"
    type_ar: str                       # "شقة 3 غرف"
    phase_ar: str                      # "المرحلة الأولى"
    price_egp: int | None              # the official price; None when it may not be said ("تواصل معانا للسعر")
    area_m2: float
    garden_m2: float
    bedrooms: int
    bathrooms: int
    floor: int                         # 0 = ground floor
    view_ar: str                       # "حديقة" (the master data's own words)
    finishing_ar: str                  # "تشطيب كامل"
    delivery: date                     # the frontend writes it as a month ("يونيو 2027")
    status: UnitStatus                 # available / reserved / sold (a card from an old message may be sold now)
    cover_url: str | None              # the first photo, card size; None = no photo yet (a placeholder is shown)
    url: str                           # the unit's page on the site
    ready_now: bool = False            # its phase is built: "جاهزة للاستلام" instead of a delivery month
    photo_count: int = 0
    was_price_egp: int | None = None   # a live offer: the price without it (struck through)
    offer_pct: float | None = None     # "خصم 5%"
    offer_ends: date | None = None     # "لحد 31 ديسمبر"
    # batch R1: the project, the place, the market and a rental's terms (old saved cards: a flat for sale)
    project: str = ""
    project_ar: str = ""
    place_ar: str = ""
    governorate: Governorate | None = None
    market: Market = Market.SALE
    rent: RentCard | None = None
    land: LandCard | None = None

    @classmethod
    def of(cls, unit: UnitDetails, photos: Sequence[str], store: MediaStore, where: Where | None = None) -> UnitCard:
        """Input: the unit's details, its photo keys (cover first) and where it is. Output: its card."""
        return cls(**(where or Where()).model_dump(),
                   code=unit.unit_code, type_ar=unit.unit_type_ar, phase_ar=unit.phase_name_ar,
                   price_egp=unit.price_egp if unit.price_status is QuoteStatus.OK else None,
                   area_m2=float(unit.area_m2), garden_m2=float(unit.garden_m2), bedrooms=unit.bedrooms,
                   bathrooms=unit.bathrooms, floor=unit.floor, view_ar=VIEW_AR.get(unit.view, ""),
                   finishing_ar=FINISHING_AR.get(unit.finishing, ""), delivery=unit.delivery_date,
                   status=unit.status, cover_url=photo_urls(photos[0], store).card if photos else None,
                   url=f"/units/{unit.unit_code}", ready_now=unit.construction_status is ConstructionStatus.READY,
                   photo_count=len(photos),
                   was_price_egp=unit.list_price_egp if unit.price_status is QuoteStatus.OK else None,
                   offer_pct=float(unit.offer_pct) if unit.offer_pct is not None else None,
                   offer_ends=unit.offer_ends_on)


class CardBuilder:
    def __init__(self, catalog: CatalogService, db: Database, store: MediaStore) -> None:
        self._catalog = catalog
        self._db = db
        self._store = store

    async def cards_for(self, units: Sequence[UnitDetails]) -> list[UnitCard]:
        """Input: units already loaded (the units page). Output: their cards, same order (one photo query)."""
        if not units:
            return []
        codes = [u.unit_code for u in units]
        async with self._db.session() as s:
            photos = await MediaRepository(s).photos_by_code(codes)
            where = {x.code: Where.of(x) for x in await UnitRepository(s).get_many(codes)}
        return [UnitCard.of(u, photos.get(u.unit_code, []), self._store, where.get(u.unit_code)) for u in units]

    async def where_of(self, codes: Sequence[str]) -> dict[str, Where]:
        """Each listed unit's project, place, market and rental terms (the units page's filters count them)."""
        if not codes:
            return {}
        async with self._db.session() as s:
            return {x.code: Where.of(x) for x in await UnitRepository(s).get_many(list(codes))}

    async def build(self, unit_codes: list[str]) -> list[UnitCard]:
        """Input: the codes the agent carded, in its order. Output: their cards. A database problem here must not
        lose the reply the customer is waiting for: it is logged and the reply goes out without cards."""
        if not unit_codes:
            return []
        try:
            return await self.cards_for(await self._catalog.details_many(unit_codes))
        except Exception:
            log.exception("cards_failed", unit_codes=unit_codes)
            return []
