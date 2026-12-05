"""The team dashboard's "الوحدات" (batch S4): every unit, its facts, photos and video, and its status.

    the list        search by code, status / building / type filters, 25 a page: the cover, the facts, the status,
                    the photos count, the interest ("12 حفظوها · 3 معاينات جاية") and the price (read only here)
    one unit        the facts form, the photos (order = the site's order, the first is the cover), the video,
                    the upcoming viewings and "اللي اتغيّر" (who changed what, from the audit log)
    a new unit      one complete form: the facts, 3 to 6 photos and the video — there are no drafts. It goes on the
                    site and to Daleel at once (its price comes from "الأسعار", until then "السعر بيتحدّث حاليًا")
    a flat for rent the same unit, in a rent project (batch R1): + its terms (the deposit, the shortest contract,
                    the furnishing); its price is the monthly rent and its delivery date the day it can be moved into
    a plot of land  the same unit, in a land project (batch L1): its building is its block, + its facts (use,
                    building ratio, height, frontage, street, facades, utilities, papers); its price is the total (the
                    form multiplies the price per m²). The flat-only facts are fixed values (`LAND_FIXED`), never shown
    bathrooms       each flat's own count (batch L1), the form starting from its type's
    the status      اتحجزت / اتباعت (optionally for a customer: written on their page) and back to متاحة (with a
                    reason). Taken off the market, it leaves the site and Daleel's search at once, and the other
                    customers' upcoming viewings of it are cancelled with an email that says the unit is no longer
                    available (the team's words never go in an email)

Files are uploaded first, one at a time (POST /staff/units/media/...): each answer is a storage key, and the form
sends the keys. A key comes from the file's content, so the same photo is stored once whoever uploads it. The code
and the building never change once a unit exists (old chats, favorites and booking emails show the code). Units are
never deleted: a sold unit's page stays, says it was sold and points to similar ones.
"""
from __future__ import annotations

import asyncio
import math
import re
import uuid
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from daleel.auth.sessions import Principal
from daleel.core.clock import Clock
from daleel.core.config import MediaSettings
from daleel.core.errors import Conflict, NotFound, ValidationFailed
from daleel.core.logging import get_logger
from daleel.db.models import (
    Activity,
    AuditLog,
    Booking,
    Building,
    Customer,
    Favorite,
    LandPlot,
    Lead,
    Phase,
    PriceRequest,
    PriceRequestLine,
    Project,
    RentalTerms,
    Staff,
    Unit,
    UnitMedia,
    UnitType,
    ViewingSlot,
)
from daleel.db.session import Database
from daleel.domain.arabic_time import when_label
from daleel.domain.enums import (
    ActivityKind,
    ActorType,
    BookingStatus,
    Finishing,
    Furnishing,
    LandPapers,
    LandUse,
    Market,
    MediaKind,
    PriceRequestStatus,
    StaffRole,
    UnitStatus,
    UnitTypeCode,
    Utilities,
    ViewType,
)
from daleel.domain.labels import CONSTRUCTION_AR, FINISHING_AR, VIEW_AR
from daleel.domain.places import FURNISHING_AR, LAND_USE_AR, PAPERS_AR, UTILITIES_AR, status_ar
from daleel.domain.pricing import QuoteStatus
from daleel.services.leads import ProjectDirectory, ensure_lead
from daleel.services.media import (
    CARD,
    LARGE,
    MediaStore,
    prepare_photo,
    prepare_video,
    store_photo,
    store_video,
)
from daleel.services.places import PinOut, UnitPlaceIn, UnitPlaceOut, apply_unit_place, unit_place
from daleel.services.price_desk import PriceDesk, PriceLine, check_price
from daleel.services.pricing import PricingService
from daleel.services.projects_desk import ProjectsDesk
from daleel.services.tours import TourChoiceIn, UnitTourOut, apply_choice, unit_tour
from daleel.services.viewings_board import ViewingsBoard

log = get_logger(__name__)

PAGE_SIZE = 25
MIN_PHOTOS = 3
MIN_REASON = 3
FIELD_AR = {"unit_type_code": "النوع", "floor": "الدور", "area_m2": "المساحة", "garden_m2": "الجاردن",
            "view": "الفيو", "finishing": "التشطيب", "delivery_date": "التسليم", "deposit_egp": "التأمين",
            "min_months": "أقل مدة", "furnishing": "الفرش", "bathrooms": "الحمامات", "land_use": "الاستخدام",
            "build_ratio_pct": "نسبة البناء", "floors_above_ground": "الارتفاع", "frontage_m": "الواجهة",
            "street_width_m": "عرض الشارع", "facades": "الواجهات", "utilities": "المرافق", "papers": "الورق"}
RENT_FIELDS = ("deposit_egp", "min_months", "furnishing")
LAND_FIELDS = ("land_use", "build_ratio_pct", "floors_above_ground", "frontage_m", "street_width_m", "facades",
               "utilities", "papers")
# a plot's flat-only columns: fixed, never shown (its type is "قطعة أرض")
LAND_FIXED: dict[str, Any] = {"unit_type_code": UnitTypeCode.LAND_PLOT, "floor": 0, "garden_m2": Decimal("0.00"),
                              "view": ViewType.STREET, "finishing": Finishing.SEMI_FINISHED, "bathrooms": None}
_PHOTO_KEY = re.compile(r"photos/[0-9a-f]{16}")
_VIDEO_KEY = re.compile(r"videos/[0-9a-f]{16}\.mp4")

StatusFilter = Literal["all", "available", "reserved", "sold"]


# ------------------------------------------------------------------------------------------------------- input
class RentIn(BaseModel):
    """Input: a flat for rent's terms (batch R1). Long-term rentals only."""
    deposit_egp: int = Field(ge=0, le=10_000_000)           # "التأمين": an amount, set per flat
    min_months: int = Field(ge=1, le=60)                    # the shortest contract
    furnishing: Furnishing


class LandIn(BaseModel):
    """Input: a plot's facts (batch L1)."""
    land_use: LandUse
    build_ratio_pct: int = Field(ge=1, le=100)              # نسبة البناء
    floors_above_ground: int = Field(ge=0, le=40)           # "أرضي + 4" → 4
    frontage_m: Decimal = Field(gt=0, le=1000, decimal_places=2)
    street_width_m: Decimal = Field(gt=0, le=200, decimal_places=2)
    facades: int = Field(ge=1, le=4)                         # 1 واجهة · 2 ناصية · 3 واجهات
    utilities: Utilities
    papers: LandPapers


class UnitFacts(BaseModel):
    """Input: what can be corrected on a unit (the code and the building are fixed). `rent`: a flat in a rent
    project's terms; `land`: a plot's facts — each required in its market, refused anywhere else. `bathrooms`:
    a flat's own count (a plot has none). A plot's flat-only facts are replaced by fixed values."""
    unit_type_code: UnitTypeCode
    floor: int = Field(ge=0, le=60)
    area_m2: Decimal = Field(gt=0, le=2000, decimal_places=2)
    garden_m2: Decimal = Field(ge=0, le=5000, decimal_places=2)
    view: ViewType
    finishing: Finishing
    delivery_date: date

    @field_validator("delivery_date")
    @classmethod
    def _sensible(cls, v: date) -> date:
        if not date(2020, 1, 1) <= v <= date(2040, 12, 31):
            raise ValueError("ميعاد التسليم مش منطقي.")
        return v

    rent: RentIn | None = None
    land: LandIn | None = None
    bathrooms: int | None = Field(default=None, ge=1, le=10)


class MediaIn(BaseModel):
    """Input: the unit's photos in the site's order (the first is the cover) and its video — always complete."""
    photo_keys: list[str] = Field(min_length=MIN_PHOTOS, max_length=12)
    video_key: str = Field(min_length=10, max_length=60)


class UnitIn(UnitFacts, MediaIn):
    """Input: a whole new unit — the facts, the photos, the video and its first price. Nothing is saved unless all of
    it is there. The unit stays off the site until the price goes live: at once for an admin who `confirmed` the
    final review, after an admin's approval for a staff member."""
    building_id: uuid.UUID
    code: str = Field(min_length=3, max_length=10)
    price_egp: int = Field(ge=1, le=10_000_000_000)    # its range depends on the market (check_price)
    price_until: date | None = None                  # None: open-ended
    confirmed: bool = False
    place: UnitPlaceIn | None = None                 # None: its project's pin (batch T1)
    tour: TourChoiceIn | None = None                 # None: the project's layout that fits it (batch T1)


class StatusIn(BaseModel):
    """Input: اتحجزت / اتباعت (maybe for a customer), or back to متاحة (a reason, kept inside the team)."""
    status: UnitStatus
    customer_id: uuid.UUID | None = None
    reason: str | None = Field(default=None, max_length=300)


# ------------------------------------------------------------------------------------------------------- output
class UnitRow(BaseModel):
    code: str
    project: str                       # its project's code (batch P1)
    project_ar: str
    market: Market                     # rent: the price is monthly (batch R1)
    furnishing_ar: str | None          # a flat for rent's furnishing ("مفروشة"), None for sale
    land_use_ar: str | None            # a plot's use ("سكني"), None for a flat
    cover: str | None                  # the cover's small file URL
    type_ar: str
    building: str
    floor: int
    area_m2: float
    view_ar: str
    status: UnitStatus
    status_ar: str
    listed: bool                       # False: waiting for its first price (on no page, unknown to Daleel)
    photos: int
    has_video: bool
    favorites: int                     # real customers who saved it
    upcoming: int                      # viewings still to come
    price_ar: str                      # "4,250,000" · "بيتحدّث" · "—" (not for sale)


class UnitsPage(BaseModel):
    rows: list[UnitRow]
    total: int
    page: int
    pages: int
    counts: dict[str, int]             # "all", "available", "reserved", "sold"


class BuildingOut(BaseModel):
    id: uuid.UUID
    code: str
    phase_ar: str
    next_code: str                     # the suggested code of a new unit in it ("A-201")


class Choice(BaseModel):
    value: str
    label: str
    bathrooms: int | None = None       # a type's usual count: where the form's "الحمامات" starts (batch L1)


class ChoicesOut(BaseModel):
    """Output: everything the forms and filters offer — for one project (batch P1)."""
    project: str
    project_ar: str
    market: Market                     # rent: the form asks for the rental terms, and "متاحة من" for the date
    prefix: str | None                 # new units' codes: "RH" → RH-001; None → the building's letter (A-201)
    next_code: str | None              # the project's next code when it has a prefix
    buildings: list[BuildingOut]
    types: list[Choice]
    views: list[Choice]
    finishings: list[Choice]
    furnishings: list[Choice]
    land_uses: list[Choice]            # a plot's (batch L1)
    utilities: list[Choice]
    papers: list[Choice]
    max_photos: int
    max_image_mb: int
    max_video_mb: int
    project_pin: PinOut | None = None  # where a new unit is unless it gets its own pin (batch T1)
    max_tour_mb: int = 150             # one layout's ZIP (batch T3)


class PhotoOut(BaseModel):
    key: str
    card: str
    large: str


class VideoOut(BaseModel):
    key: str
    url: str
    seconds: float | None = None       # known right after an upload


class ViewingLine(BaseModel):
    code: str
    customer_id: uuid.UUID | None
    customer: str
    when_ar: str


class HistoryLine(BaseModel):
    text: str                          # "نور حسن غيّرت المساحة من 160 لـ 165"
    at_ar: str


class UnitDeskOut(BaseModel):
    """Output: one unit's page."""
    code: str
    project: str
    project_ar: str
    market: Market
    building_id: uuid.UUID
    building: str
    phase_ar: str                      # "المرحلة الأولى (جاهزة للاستلام)"
    status: UnitStatus
    status_ar: str
    facts: UnitFacts
    type_ar: str
    photos: list[PhotoOut]
    video: VideoOut | None
    favorites: int
    viewings: list[ViewingLine]        # upcoming
    price_ar: str
    listed: bool
    price_request: str | None          # the price request waiting for this unit ("PR-7K2Q")
    prices: list[PriceLine]            # every price it had, newest first
    history: list[HistoryLine]
    place: UnitPlaceOut                # its project's pin or its own (batch T1)
    tour: UnitTourOut                  # its 3D tour: the layout that fits, one chosen, or none (batch T1)


class ImpactOut(BaseModel):
    """Output: what taking the unit off the market would cancel (shown before confirming)."""
    viewings: list[ViewingLine]


class StatusOut(BaseModel):
    unit: UnitDeskOut
    cancelled: int                     # viewings cancelled (each customer emailed)


class UnitsDesk:
    def __init__(self, db: Database, clock: Clock, store: MediaStore, media: MediaSettings, pricing: PricingService,
                 projects: ProjectDirectory, board: ViewingsBoard, prices: PriceDesk,
                 projects_desk: ProjectsDesk) -> None:
        self._db = db
        self._projects_desk = projects_desk
        self._clock = clock
        self._store = store
        self._media = media
        self._pricing = pricing
        self._projects = projects
        self._board = board
        self._price_desk = prices

    # -------------------------------------------------------------------------------------------- reading
    async def search(self, q: str = "", status: StatusFilter = "all", building: uuid.UUID | None = None,
                     unit_type: UnitTypeCode | None = None, page: int = 1, project: str | None = None) -> UnitsPage:
        """`project`: one project's units only (its code); none → every project's."""
        stmt = select(Unit).join(Building, Unit.building_id == Building.id)
        if project:
            stmt = stmt.join(Phase, Building.phase_id == Phase.id).where(
                Phase.project_id == await self._projects.project_id(project))
        if q.strip():
            stmt = stmt.where(Unit.code.like(f"%{q.strip().upper().replace('%', '')}%"))
        if building:
            stmt = stmt.where(Unit.building_id == building)
        if unit_type:
            stmt = stmt.where(Unit.unit_type_code == unit_type)
        async with self._db.session() as s:
            by_status = dict((await s.execute(stmt.with_only_columns(Unit.status, func.count())
                                              .group_by(Unit.status))).all())
            if status != "all":
                stmt = stmt.where(Unit.status == UnitStatus(status))
            total = sum(by_status.values()) if status == "all" else by_status.get(UnitStatus(status), 0)
            pages = max(1, math.ceil(total / PAGE_SIZE))
            page = min(max(1, page), pages)
            units = (await s.scalars(stmt.options(selectinload(Unit.unit_type), selectinload(Unit.building)
                                                  .selectinload(Building.phase).selectinload(Phase.project))
                                     .order_by(Unit.code).limit(PAGE_SIZE).offset((page - 1) * PAGE_SIZE))).all()
            ids = [u.id for u in units]
            media = await self._media_counts(s, ids)
            favorites = await self._favorites(s, ids)
            upcoming = await self._upcoming_counts(s, ids)
        prices = await self._prices(list(units))
        rows = []
        for u in units:
            photos, has_video = media[u.id]
            rows.append(UnitRow(code=u.code, project=u.building.phase.project.code,
                                project_ar=u.building.phase.project.name_ar,
                                market=u.building.phase.project.market,
                                furnishing_ar=FURNISHING_AR[u.rental.furnishing] if u.rental else None,
                                land_use_ar=LAND_USE_AR[u.land.land_use] if u.land else None,
                                cover=self._card(photos[0]) if photos else None,
                                type_ar=u.unit_type.name_ar, building=u.building.code, floor=u.floor,
                                area_m2=float(u.area_m2), view_ar=VIEW_AR[u.view], status=u.status,
                                status_ar=status_ar(u.status, u.building.phase.project.market),
                                listed=u.listed_at is not None,
                                photos=len(photos), has_video=has_video,
                                favorites=favorites.get(u.id, 0), upcoming=upcoming.get(u.id, 0),
                                price_ar=prices[u.code]))
        counts = {"all": sum(by_status.values()), **{st.value: by_status.get(st, 0) for st in UnitStatus}}
        return UnitsPage(rows=rows, total=total, page=page, pages=pages, counts=counts)

    async def choices(self, project: str | None = None) -> ChoicesOut:
        project_id = await self._projects.project_id(project)
        async with self._db.session() as s:
            p = await s.get(Project, project_id)
            assert p is not None                          # project_id() only returns existing projects
            buildings = (await s.scalars(select(Building).join(Phase, Building.phase_id == Phase.id)
                                         .where(Phase.project_id == project_id)
                                         .options(selectinload(Building.phase))
                                         .order_by(Phase.code, Building.code))).all()
            codes = (await s.scalars(select(Unit.code))).all()
            types = (await s.scalars(select(UnitType).order_by(UnitType.bedrooms, UnitType.code))).all()
        prefixed = _next_code(p.listing_prefix, codes) if p.listing_prefix else None
        return ChoicesOut(
            project=p.code, project_ar=p.name_ar, market=p.market, prefix=p.listing_prefix, next_code=prefixed,
            buildings=[BuildingOut(id=b.id, code=b.code, phase_ar=b.phase.name_ar,
                                   next_code=prefixed or _next_code(b.code, codes))
                       for b in buildings],
            types=[Choice(value=t.code.value, label=t.name_ar, bathrooms=t.bathrooms) for t in types
                   if t.code is not UnitTypeCode.LAND_PLOT],          # a plot's type is never picked
            views=[Choice(value=v.value, label=label) for v, label in VIEW_AR.items()],
            finishings=[Choice(value=f.value, label=label) for f, label in FINISHING_AR.items()],
            furnishings=[Choice(value=f.value, label=label) for f, label in FURNISHING_AR.items()],
            land_uses=[Choice(value=x.value, label=label) for x, label in LAND_USE_AR.items()],
            utilities=[Choice(value=x.value, label=label) for x, label in UTILITIES_AR.items()],
            papers=[Choice(value=x.value, label=label) for x, label in PAPERS_AR.items()],
            max_photos=self._media.max_photos, max_image_mb=self._media.max_image_mb,
            max_video_mb=self._media.max_video_mb, max_tour_mb=self._media.max_tour_mb,
            project_pin=PinOut(lat=float(p.lat), lng=float(p.lng)) if p.lat is not None and p.lng is not None
            else None)

    async def detail(self, code: str) -> UnitDeskOut:
        async with self._db.session() as s:
            u = await self._unit(s, code)
            photos, video = await self._media_of(s, u.id)
            favorites = (await self._favorites(s, [u.id])).get(u.id, 0)
            viewings = await self._upcoming(s, u.id)
            project = u.building.phase.project
            history = await self._history(s, u.id, project.market)
            out = UnitDeskOut(
                code=u.code, project=project.code, project_ar=project.name_ar, market=project.market,
                building_id=u.building_id, building=u.building.code,
                phase_ar=f"{u.building.phase.name_ar} ({CONSTRUCTION_AR[u.building.phase.construction_status]})",
                status=u.status, status_ar=status_ar(u.status, project.market), facts=_facts(u),
                type_ar=u.unit_type.name_ar,
                photos=[self._photo(k) for k in photos],
                video=VideoOut(key=video, url=self._store.url(video)) if video else None,
                favorites=favorites, viewings=viewings, price_ar="", listed=u.listed_at is not None,
                price_request=await s.scalar(
                    select(PriceRequest.code).join(PriceRequestLine, PriceRequestLine.request_id == PriceRequest.id)
                    .where(PriceRequestLine.unit_id == u.id, PriceRequest.status == PriceRequestStatus.PENDING)),
                prices=[], history=history, place=unit_place(u, project),
                tour=await unit_tour(s, u, project.id))
            unit = u
        return out.model_copy(update={"price_ar": (await self._prices([unit]))[unit.code],
                                      "prices": await self._price_desk.unit_prices(unit.id)})

    async def impact(self, code: str, keep_customer: uuid.UUID | None) -> ImpactOut:
        async with self._db.session() as s:
            u = await self._unit(s, code)
            lines = await self._upcoming(s, u.id)
        return ImpactOut(viewings=[v for v in lines if keep_customer is None or v.customer_id != keep_customer])

    # -------------------------------------------------------------------------------------------- files
    async def upload_photo(self, data: bytes) -> PhotoOut:
        """Check it, make the two WebP sizes, store them (all off the event loop: it is CPU work)."""
        def run() -> str:
            photo = prepare_photo(data, self._media)
            store_photo(photo, self._store)
            return photo.key
        return self._photo(await asyncio.to_thread(run))

    async def upload_video(self, path: Path) -> VideoOut:
        """`path`: the upload, already on disk. MP4, at most the agreed size and 6 minutes."""
        def run() -> tuple[str, float]:
            video = prepare_video(path, self._media)
            store_video(video, path, self._store)
            return video.key, video.seconds
        key, seconds = await asyncio.to_thread(run)
        return VideoOut(key=key, url=self._store.url(key), seconds=round(seconds, 1))

    # -------------------------------------------------------------------------------------------- changing
    async def create(self, me: Principal, body: UnitIn) -> UnitDeskOut:
        self._check_media(body)
        if me.role is StaffRole.ADMIN and not body.confirmed:
            raise Conflict("راجع الوحدة وسعرها وأكّد الأول.")
        if body.price_until is not None and body.price_until < self._clock.today_local():
            raise ValidationFailed("ميعاد نهاية السعر عدّى.")
        code = body.code.strip().upper()
        now = self._clock.now_utc()
        async with self._db.session() as s:
            building = await s.scalar(select(Building).where(Building.id == body.building_id).options(
                selectinload(Building.phase).selectinload(Phase.project)))
            if building is None:
                raise NotFound("العمارة دي مش موجودة.")
            project = building.phase.project
        await self._projects_desk.require_listings(project.id)       # a live Arabic PDF, a market with a form
        _check_market(project.market, body)
        check_price(body.price_egp, project.market)
        async with self._db.session() as s:
            prefix = project.listing_prefix
            if prefix and not re.fullmatch(rf"{re.escape(prefix)}-\d{{3}}", code):
                raise ValidationFailed(f"الكود لازم يبدأ بكود المشروع، زي {prefix}-001.")
            if not prefix and not re.fullmatch(rf"{re.escape(building.code)}-\d{{2,4}}", code):
                raise ValidationFailed(f"الكود لازم يبدأ بحرف العمارة، زي {building.code}-201.")
            if await s.scalar(select(Unit.id).where(Unit.code == code)):
                raise Conflict(f"فيه وحدة بالكود {code} قبل كده.")
            if project.market is Market.LAND:
                await _land_type(s)
            unit = Unit(code=code, building_id=building.id, status=UnitStatus.AVAILABLE,
                        **_columns(body, project.market))
            if body.rent is not None:
                unit.rental = RentalTerms(**body.rent.model_dump())
            if body.land is not None:
                unit.land = LandPlot(**body.land.model_dump())
            apply_unit_place(unit, body.place)
            s.add(unit)
            await apply_choice(s, unit, project.id, body.tour)
            await s.flush()
            # NULL on purpose (the column's default lists the units seeded or migrated): hidden until it has a price
            await s.execute(update(Unit).where(Unit.id == unit.id).values(listed_at=None))
            self._set_media(s, unit.id, body)
            s.add(self._audit(me, now, "unit.create", unit.id,
                              after={**_plain(body, project.market), "photos": len(body.photo_keys), "video": True,
                                     "price": body.price_egp}))
            await s.commit()
            unit_id = unit.id
        await self._price_desk.submit_new_unit(me, unit_id, body.price_egp, body.price_until, confirmed=body.confirmed)
        return await self.detail(code)

    async def update(self, me: Principal, code: str, body: UnitFacts) -> UnitDeskOut:
        now = self._clock.now_utc()
        async with self._db.session() as s:
            u = await self._unit(s, code, lock=True)
            market = u.building.phase.project.market
            _check_market(market, body)
            before, after = _plain(_facts(u), market), _plain(body, market)
            changed = {k for k in after if after[k] != before.get(k)}
            if not changed:
                raise Conflict("مفيش حاجة اتغيّرت.")
            for k, v in _columns(body, market).items():
                if k in changed:
                    setattr(u, k, v)
            if body.rent is not None and u.rental is not None:
                for k in RENT_FIELDS:
                    if k in changed:
                        setattr(u.rental, k, getattr(body.rent, k))
            if body.land is not None and u.land is not None:
                for k in LAND_FIELDS:
                    if k in changed:
                        setattr(u.land, k, getattr(body.land, k))
            s.add(self._audit(me, now, "unit.update", u.id, before={k: before[k] for k in sorted(changed)},
                              after={k: after[k] for k in sorted(changed)}))
            await s.commit()
        return await self.detail(code)

    async def set_media(self, me: Principal, code: str, body: MediaIn) -> UnitDeskOut:
        self._check_media(body)
        now = self._clock.now_utc()
        async with self._db.session() as s:
            u = await self._unit(s, code, lock=True)
            photos, video = await self._media_of(s, u.id)
            if photos == body.photo_keys and video == body.video_key:
                raise Conflict("مفيش حاجة اتغيّرت.")
            for row in (await s.scalars(select(UnitMedia).where(UnitMedia.unit_id == u.id))).all():
                await s.delete(row)
            await s.flush()
            self._set_media(s, u.id, body)
            added = len(set(body.photo_keys) - set(photos))
            removed = len(set(photos) - set(body.photo_keys))
            s.add(self._audit(me, now, "unit.media", u.id, before={"photos": photos, "video": video},
                              after={"photos": body.photo_keys, "video": body.video_key, "added": added,
                                     "removed": removed, "cover": body.photo_keys[0] != (photos or [""])[0],
                                     "new_video": body.video_key != video}))
            await s.commit()
        return await self.detail(code)

    async def set_status(self, me: Principal, code: str, body: StatusIn) -> StatusOut:
        """Off the market (reserved / sold): the other customers' upcoming viewings are cancelled, each emailed.
        Back to available: a reason. The customer, when given, gets a line on their page."""
        now = self._clock.now_utc()
        reason = (body.reason or "").strip()
        if body.status is UnitStatus.AVAILABLE and len(reason) < MIN_REASON:
            raise ValidationFailed("اكتب سبب رجوعها متاحة.")
        lead_id = None
        if body.customer_id:
            async with self._db.session() as s:
                project_id = (await self._unit(s, code)).building.phase.project_id
            lead_id = await self._lead_of(body.customer_id, project_id)       # the customer's record IN its project
        async with self._db.session() as s:
            u = await self._unit(s, code, lock=True)
            if u.status is body.status:
                raise Conflict(f"الوحدة {status_ar(u.status, u.building.phase.project.market)} أصلًا.")
            before = u.status
            u.status = body.status
            details: dict[str, Any] = {"status": body.status.value}
            if reason:
                details["reason"] = reason
            if body.customer_id and body.status is not UnitStatus.AVAILABLE:
                details["customer"] = str(body.customer_id)
                s.add(Activity(lead_id=lead_id, kind=ActivityKind.NOTE, actor_type=ActorType.STAFF, occurred_at=now,
                               payload={"event": "unit", "unit_code": u.code, "status": body.status.value,
                                        "staff": str(me.subject_id)}))
            s.add(self._audit(me, now, "unit.status", u.id, before={"status": before.value}, after=details))
            await s.commit()
            unit_id = u.id
        cancelled = 0
        if body.status is not UnitStatus.AVAILABLE:
            async with self._db.session() as s:
                lines = await self._upcoming(s, unit_id)
            for v in lines:
                if body.customer_id and v.customer_id == body.customer_id:
                    continue                                  # the buyer's own viewing stays
                try:
                    await self._board.cancel_unit_gone(me, v.code)
                    cancelled += 1
                except (Conflict, NotFound):                  # started or cancelled meanwhile: nothing to undo
                    log.info("unit_gone_viewing_skipped", booking=v.code)
        return StatusOut(unit=await self.detail(code), cancelled=cancelled)

    # -------------------------------------------------------------------------------------------- helpers
    def _check_media(self, body: MediaIn) -> None:
        keys = body.photo_keys
        if len(keys) > self._media.max_photos:
            raise ValidationFailed(f"أقصى عدد {self._media.max_photos} صور.")
        if len(set(keys)) != len(keys):
            raise ValidationFailed("فيه صورة متكررة.")
        if any(not _PHOTO_KEY.fullmatch(k) or not self._store.exists(f"{k}/{CARD}") for k in keys):
            raise ValidationFailed("فيه صورة مترفعتش صح. ارفعها تاني.")
        if not _VIDEO_KEY.fullmatch(body.video_key) or not self._store.exists(body.video_key):
            raise ValidationFailed("الفيديو مترفعش صح. ارفعه تاني.")

    @staticmethod
    def _set_media(s: AsyncSession, unit_id: uuid.UUID, body: MediaIn) -> None:
        s.add_all([UnitMedia(unit_id=unit_id, kind=MediaKind.PHOTO, uri=k, sort_order=i)
                   for i, k in enumerate(body.photo_keys)])
        s.add(UnitMedia(unit_id=unit_id, kind=MediaKind.VIDEO, uri=body.video_key, sort_order=0))

    async def _unit(self, s: AsyncSession, code: str, *, lock: bool = False) -> Unit:
        stmt = select(Unit).where(Unit.code == code.strip().upper()).options(
            selectinload(Unit.unit_type),
            selectinload(Unit.building).selectinload(Building.phase).selectinload(Phase.project))
        u = await s.scalar(stmt.with_for_update() if lock else stmt)
        if u is None:
            raise NotFound("الوحدة دي مش موجودة.")
        return u

    async def _lead_of(self, customer_id: uuid.UUID, project_id: uuid.UUID) -> uuid.UUID:
        async with self._db.session() as s:
            real = await s.scalar(select(Customer.id).where(Customer.id == customer_id, Customer.is_guest.is_(False),
                                                            Customer.is_synthetic.is_(False),
                                                            Customer.deleted_at.is_(None)))
        if real is None:
            raise NotFound("العميل ده مش موجود.")
        return await ensure_lead(self._db, customer_id, project_id)

    def _audit(self, me: Principal, now: datetime, action: str, unit_id: uuid.UUID, *,
               before: dict[str, Any] | None = None, after: dict[str, Any] | None = None) -> AuditLog:
        return AuditLog(occurred_at=now, actor_type=ActorType.STAFF, actor_id=str(me.subject_id), action=action,
                        entity_type="unit", entity_id=str(unit_id), before=before, after=after)

    def _card(self, key: str) -> str:
        return self._store.url(f"{key}/{CARD}")

    def _photo(self, key: str) -> PhotoOut:
        return PhotoOut(key=key, card=self._card(key), large=self._store.url(f"{key}/{LARGE}"))

    @staticmethod
    async def _media_of(s: AsyncSession, unit_id: uuid.UUID) -> tuple[list[str], str | None]:
        rows = (await s.execute(select(UnitMedia.kind, UnitMedia.uri).where(UnitMedia.unit_id == unit_id)
                                .order_by(UnitMedia.sort_order, UnitMedia.id))).all()
        videos = [uri for kind, uri in rows if kind is MediaKind.VIDEO]
        return [uri for kind, uri in rows if kind is MediaKind.PHOTO], videos[0] if videos else None

    @staticmethod
    async def _media_counts(s: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[list[str], bool]]:
        """Unit → (its photo keys, cover first; whether it has a video)."""
        out: dict[uuid.UUID, tuple[list[str], bool]] = {i: ([], False) for i in ids}
        if not ids:
            return out
        rows = (await s.execute(select(UnitMedia.unit_id, UnitMedia.kind, UnitMedia.uri)
                                .where(UnitMedia.unit_id.in_(ids))
                                .order_by(UnitMedia.unit_id, UnitMedia.sort_order, UnitMedia.id))).all()
        for unit_id, kind, uri in rows:
            photos, video = out[unit_id]
            out[unit_id] = ([*photos, uri], video) if kind is MediaKind.PHOTO else (photos, True)
        return out

    @staticmethod
    async def _favorites(s: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
        if not ids:
            return {}
        rows = await s.execute(select(Favorite.unit_id, func.count())
                               .join(Customer, Favorite.customer_id == Customer.id)
                               .where(Favorite.unit_id.in_(ids), Customer.is_synthetic.is_(False),
                                      Customer.deleted_at.is_(None)).group_by(Favorite.unit_id))
        return dict(rows.all())

    async def _upcoming_counts(self, s: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
        if not ids:
            return {}
        rows = await s.execute(select(Booking.unit_id, func.count())
                               .join(ViewingSlot, Booking.slot_id == ViewingSlot.id)
                               .where(Booking.unit_id.in_(ids), Booking.status == BookingStatus.BOOKED,
                                      ViewingSlot.starts_at > self._clock.now_utc()).group_by(Booking.unit_id))
        return {k: v for k, v in rows.all() if k is not None}

    async def _upcoming(self, s: AsyncSession, unit_id: uuid.UUID) -> list[ViewingLine]:
        rows = (await s.execute(
            select(Booking.code, Customer.id, Customer.full_name, Customer.is_synthetic, ViewingSlot.starts_at)
            .join(ViewingSlot, Booking.slot_id == ViewingSlot.id).join(Lead, Booking.lead_id == Lead.id)
            .join(Customer, Lead.customer_id == Customer.id)
            .where(Booking.unit_id == unit_id, Booking.status == BookingStatus.BOOKED,
                   ViewingSlot.starts_at > self._clock.now_utc())
            .order_by(ViewingSlot.starts_at))).all()
        tz = self._clock.tz
        return [ViewingLine(code=code, customer_id=None if synthetic else cid,
                            customer="عميل تجريبي" if synthetic else name,
                            when_ar=when_label(at.astimezone(tz))) for code, cid, name, synthetic, at in rows]

    async def _history(self, s: AsyncSession, unit_id: uuid.UUID, market: Market) -> list[HistoryLine]:
        rows = (await s.scalars(select(AuditLog).where(AuditLog.entity_type == "unit",
                                                       AuditLog.entity_id == str(unit_id))
                                .order_by(AuditLog.occurred_at.desc(), AuditLog.id.desc()).limit(30))).all()
        staff_ids = {uuid.UUID(r.actor_id) for r in rows if r.actor_id and _is_uuid(r.actor_id)}
        customer_ids = {uuid.UUID(str((r.after or {})["customer"])) for r in rows if (r.after or {}).get("customer")}
        names: dict[str, str] = {}
        if staff_ids:
            names |= {str(i): n for i, n in (await s.execute(select(Staff.id, Staff.full_name)
                                                             .where(Staff.id.in_(staff_ids)))).all()}
        if customer_ids:
            names |= {str(i): n for i, n in (await s.execute(select(Customer.id, Customer.full_name)
                                                             .where(Customer.id.in_(customer_ids)))).all()}
        types = dict((await s.execute(select(UnitType.code, UnitType.name_ar))).all())
        tz = self._clock.tz
        out = []
        for r in rows:
            text = _history_ar(r, names, {str(k.value): v for k, v in types.items()}, market)
            if text:
                out.append(HistoryLine(text=text, at_ar=when_label(r.occurred_at.astimezone(tz))))
        return out

    async def _prices(self, units: list[Unit]) -> dict[str, str]:
        quotes = await self._pricing.quotes_for(units) if units else {}
        out = {}
        for u in units:
            q = quotes.get(u.code)
            if u.listed_at is None:
                out[u.code] = "مستنية سعر"
            elif u.status is not UnitStatus.AVAILABLE or q is None or q.status is QuoteStatus.UNIT_UNAVAILABLE:
                out[u.code] = "—"
            elif q.status is QuoteStatus.OK and q.price_egp is not None:
                out[u.code] = f"{q.price_egp:,}"
            else:
                out[u.code] = "بيتحدّث"
        return out


# ------------------------------------------------------------------------------------------------------- helpers
def _facts(u: Unit) -> UnitFacts:
    rent, land = u.rental, u.land
    return UnitFacts(unit_type_code=u.unit_type_code, floor=u.floor, area_m2=u.area_m2, garden_m2=u.garden_m2,
                     view=u.view, finishing=u.finishing, delivery_date=u.delivery_date,
                     bathrooms=None if land else u.baths,
                     rent=RentIn(deposit_egp=rent.deposit_egp, min_months=rent.min_months,
                                 furnishing=rent.furnishing) if rent else None,
                     land=LandIn(**{k: getattr(land, k) for k in LAND_FIELDS}) if land else None)


_COLUMNS = tuple(k for k in UnitFacts.model_fields if k not in ("rent", "land"))


def _columns(body: UnitFacts, market: Market) -> dict[str, Any]:
    """The unit's own columns (the rental terms and a plot's facts live in their own rows); a plot's flat-only
    columns are the fixed values."""
    out = {k: getattr(body, k) for k in _COLUMNS}
    return out | LAND_FIXED if market is Market.LAND else out


async def _land_type(s: AsyncSession) -> None:
    """The "قطعة أرض" type exists (the migration adds it; a database built another way gets it here)."""
    if await s.get(UnitType, UnitTypeCode.LAND_PLOT) is None:
        s.add(UnitType(code=UnitTypeCode.LAND_PLOT, name_ar="قطعة أرض", bedrooms=0, bathrooms=0))
        await s.flush()


def _check_market(market: Market, body: UnitFacts) -> None:
    """A flat for rent comes with its terms (batch R1), a plot with its facts (batch L1), a flat with its
    bathrooms — and nothing of another market's."""
    if market is Market.RENT and body.rent is None:
        raise ValidationFailed("اكتب شروط الإيجار: التأمين وأقل مدة والفرش.")
    if market is not Market.RENT and body.rent is not None:
        raise ValidationFailed("شروط الإيجار للوحدات اللي للإيجار بس.")
    if market is Market.LAND and body.land is None:
        raise ValidationFailed("اكتب بيانات القطعة: الاستخدام ونسبة البناء والارتفاع والواجهة والمرافق والورق.")
    if market is not Market.LAND and body.land is not None:
        raise ValidationFailed("بيانات القطعة للأراضي بس.")
    if market is not Market.LAND and body.bathrooms is None:
        raise ValidationFailed("اكتب عدد الحمامات.")
    if market is not Market.LAND and body.unit_type_code is UnitTypeCode.LAND_PLOT:
        raise ValidationFailed("قطعة الأرض للأراضي بس.")


def _plain(body: UnitFacts, market: Market = Market.SALE) -> dict[str, Any]:
    """The facts as JSON-safe values for the audit log (Decimal → "165.00", date → "2027-06-30"); a flat for
    rent's terms and a plot's facts sit beside them. A plot's fixed flat-only columns are left out."""
    values: dict[str, Any] = {k: getattr(body, k) for k in _COLUMNS
                              if market is not Market.LAND or k not in LAND_FIXED}
    if body.rent is not None:
        values |= {k: getattr(body.rent, k) for k in RENT_FIELDS}
    if body.land is not None:
        values |= {k: getattr(body.land, k) for k in LAND_FIELDS}
    out = {}
    for k, v in values.items():
        out[k] = v.value if hasattr(v, "value") else (f"{v:.2f}" if isinstance(v, Decimal) else
                                                      v.isoformat() if isinstance(v, date) else v)
    return out


def _next_code(start: str, codes: Sequence[str]) -> str:
    """The highest number after `start` + 1, three digits: a building's letter ("A-200" → "A-201") or a project's
    prefix ("RH-007" → "RH-008"); none yet → "A-001" / "RH-001"."""
    numbers = [int(m.group(1)) for c in codes if (m := re.fullmatch(rf"{re.escape(start)}-(\d+)", c))]
    return f"{start}-{(max(numbers) + 1 if numbers else 1):03d}"


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _value_ar(field: str, value: Any, types: dict[str, str]) -> str:
    if value is None:
        return "—"
    text = str(value)
    if field == "unit_type_code":
        return types.get(text, text)
    if field == "view" and text in set(ViewType):
        return VIEW_AR[ViewType(text)]
    if field == "finishing" and text in set(Finishing):
        return FINISHING_AR[Finishing(text)]
    if field == "furnishing" and text in set(Furnishing):
        return FURNISHING_AR[Furnishing(text)]
    if field == "deposit_egp":
        return f"{int(text):,} جنيه"
    if field == "min_months":
        return f"{text} شهر"
    if field == "land_use" and text in set(LandUse):
        return LAND_USE_AR[LandUse(text)]
    if field == "utilities" and text in set(Utilities):
        return UTILITIES_AR[Utilities(text)]
    if field == "papers" and text in set(LandPapers):
        return PAPERS_AR[LandPapers(text)]
    if field == "build_ratio_pct":
        return f"{text}%"
    if field == "floors_above_ground":
        return f"أرضي + {text}"
    if field in ("frontage_m", "street_width_m"):
        return f"{text} م"
    if field in ("area_m2", "garden_m2"):
        return f"{Decimal(text).normalize():f} م²"
    return text


def _history_ar(r: AuditLog, names: dict[str, str], types: dict[str, str], market: Market) -> str | None:
    """One audit row as the sentence on the unit page ("اللي اتغيّر")."""
    who = names.get(r.actor_id or "", "حد من الفريق")
    before, after = r.before or {}, r.after or {}
    if r.action == "unit.create":
        return f"{who} ضاف الوحدة"
    if r.action == "unit.update":
        label = FIELD_AR | ({"delivery_date": "متاحة من"} if market is not Market.SALE else {})
        parts = [f"{label.get(k, k)} من {_value_ar(k, before.get(k), types)} لـ {_value_ar(k, v, types)}"
                 for k, v in after.items()]
        return f"{who} غيّر " + "، و".join(parts) if parts else None
    if r.action == "unit.media":
        bits = []
        if after.get("added"):
            bits.append(f"ضاف {after['added']} صور" if after["added"] > 2 else
                        ("ضاف صورة" if after["added"] == 1 else "ضاف صورتين"))
        if after.get("removed"):
            bits.append(f"شال {after['removed']} صور" if after["removed"] > 2 else
                        ("شال صورة" if after["removed"] == 1 else "شال صورتين"))
        if after.get("new_video"):
            bits.append("غيّر الفيديو")
        if after.get("cover") and not bits:
            bits.append("غيّر الغلاف")
        return f"{who} " + " و".join(bits or ["رتّب الصور"])
    if r.action == "unit.status":
        to = after.get("status")
        if to == UnitStatus.AVAILABLE.value:
            return f"{who} رجّعها متاحة: \"{after.get('reason', '')}\""
        verb = "حجزها" if to == UnitStatus.RESERVED.value else f"سجّلها {status_ar(UnitStatus.SOLD, market)}"
        customer = names.get(str(after.get("customer", "")))
        return f"{who} {verb}" + (f" لـ {customer}" if customer else "")
    return None

