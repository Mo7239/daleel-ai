"""The projects on the website and each project's 3D model from the outside (batch M1).

    the model   "موديل المشروع": one ZIP the admin uploads per project — masterplan.json + the frames of one turn round
                the project (0001.jpg … or frame_0001.jpg …, as Blender names them). masterplan.json says, per frame,
                each building's outline and where each unit can be seen (the pipeline computes it from the 3D scene;
                nothing here is placed by hand). The ZIP is read here and never trusted: its size, its files, the JSON
                and every frame are checked; nothing is saved unless all of it is right. Replacing it keeps nothing
                of the old one; the units' statuses and prices are never in it — they come from the database on
                every request, so a unit sold this minute is grey on the model this minute.
    frames      stored as WebP (960 and 1920 wide, and 3840 from a 4K render: the site loads that one only for the
                frame on screen while zoomed in) under masterplan/<content hash>.webp: the same picture is stored once
                and browsers may keep it.
    projects    "المشاريع" on the site: the projects for sale with listed units, each with its counts (متاح، محجوز،
                مباع), its lowest price, its phases — and its model when it has one.
    views (M4)  the model can instead be a few fixed views of the project from above ("mode": "views", 1–8 stills
                up to 8192 wide, rendered at 8K): the site lets the customer drag and zoom inside one, VOOM-style,
                every unit coloured by its own outline. Such a still is cut into 512-px tiles at every zoom level
                (masterplan/tiles/<content hash>/<level>/<x>_<y>.webp; level 0 the full size, each next one half):
                the browser loads only the tiles on screen, sharp at any zoom, light on a phone.
    a project   its page: the project, its phases and buildings, every listed unit (sold and reserved too, without
                a price: only an available unit's price may be said), and its model — and its live model when it
                has one (batch M3, services/live_model.py): the page opens with that, the frames stay for weak devices.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
import uuid
import zipfile
from collections import Counter
from datetime import date, datetime
from pathlib import PurePosixPath
from typing import Any, Literal

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from daleel.core.clock import Clock
from daleel.core.errors import NotFound, ValidationFailed
from daleel.core.logging import get_logger
from daleel.db.models import AuditLog, Building, Phase, Project, ProjectLiveModel, ProjectMasterplan, Unit, UnitLayout
from daleel.db.session import Database
from daleel.domain.enums import ActorType, Finishing, Market, UnitStatus, UnitTypeCode
from daleel.domain.labels import CONSTRUCTION_AR, FINISHING_AR, VIEW_AR
from daleel.domain.places import GOVERNORATE_AR
from daleel.domain.pricing import QuoteStatus
from daleel.services.live_model import LiveModelDesk, LiveOut, live_of
from daleel.services.media import MediaStore
from daleel.services.pricing import PricingService

log = get_logger(__name__)

FRAMES = (12, 240)                          # how many frames one turn may have
FRAME_WIDTH = (960, 4096)
VIEWS = (1, 8)                              # how many stills a "views" model may have (batch M4)
VIEW_WIDTH = (1920, 8192)
TILE = 512
TILE_QUALITY = 82
MAX_UNPACKED_MB = 600
SIZES = {"xl": (3840, 78), "lg": (1920, 80), "sm": (960, 74)}  # width, WebP quality
XL_FROM = 2400                              # a narrower frame has no "xl" of its own: zooming in uses its "lg"
FRAME_NAME = re.compile(r"^(?:frame_?)?(\d{1,4})\.(jpe?g|png|webp)$")
STATUS_AR: dict[UnitStatus, str] = {UnitStatus.AVAILABLE: "متاحة", UnitStatus.RESERVED: "محجوزة",
                                    UnitStatus.SOLD: "اتباعت"}

Point = tuple[float, float]


def _point(p: tuple[float, float]) -> tuple[float, float]:
    if not all(-0.1 <= v <= 1.1 for v in p):
        raise ValueError("النقط لازم تبقى نسبة من الصورة (من 0 لـ 1).")
    return p


# ------------------------------------------------------------------------------------------------ the file
class BuildingMeta(BaseModel):
    phase: str | None = Field(None, max_length=10)
    label_ar: str = Field(min_length=1, max_length=40)


class Shape(BaseModel):
    """A building (or one townhouse: `unit`) in one frame: its outline (one or more polygons) and its label's point."""
    id: str = Field(min_length=1, max_length=5)
    unit: str | None = Field(None, max_length=10)
    polys: list[list[Point]] = Field(min_length=1, max_length=12)
    top: Point

    @field_validator("polys")
    @classmethod
    def _polys(cls, v: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
        for poly in v:
            if not 3 <= len(poly) <= 600:
                raise ValueError("كل شكل لازم يكون من 3 لـ 600 نقطة.")
            for p in poly:
                _point(p)
        return v

    @field_validator("top")
    @classmethod
    def _top(cls, v: tuple[float, float]) -> tuple[float, float]:
        return _point(v)


class UnitSpot(BaseModel):
    """Where one unit can be seen: frame number → its point; `best`: the frame that shows it best."""
    building: str = Field(min_length=1, max_length=5)
    at: dict[str, Point] = {}
    best: int | None = None

    @field_validator("at")
    @classmethod
    def _at(cls, v: dict[str, tuple[float, float]]) -> dict[str, tuple[float, float]]:
        for p in v.values():
            _point(p)
        return v


class MasterplanFile(BaseModel):
    """masterplan.json, as the pipeline writes it."""
    version: Literal[1]
    mode: Literal["turn", "views"] = "turn"
    frames: int = Field(ge=VIEWS[0], le=FRAMES[1])
    aspect: float = Field(ge=1.0, le=2.5)
    buildings: dict[str, BuildingMeta] = Field(min_length=1, max_length=60)
    shapes: dict[str, list[Shape]]
    units: dict[str, UnitSpot] = Field(max_length=5000)

    @model_validator(mode="after")
    def _frames(self) -> MasterplanFile:
        low, high = FRAMES if self.mode == "turn" else VIEWS
        if not low <= self.frames <= high:
            what = "اللفة لازم تبقى" if self.mode == "turn" else "الصور الثابتة لازم تبقى"
            raise ValueError(f"{what} من {low} لـ {high}.")
        known = {str(i) for i in range(1, self.frames + 1)}
        if not set(self.shapes) <= known:
            raise ValueError("فيه أشكال لفريمات مش موجودة.")
        for spot in self.units.values():
            if not set(spot.at) <= known or (spot.best is not None and str(spot.best) not in known):
                raise ValueError("فيه وحدات على فريمات مش موجودة.")
        return self


class Package(BaseModel):
    plan: MasterplanFile
    frames: list[bytes]                     # in turning order


def read_package(data: bytes) -> Package:
    """Check a model ZIP and read it. ValidationFailed (Arabic, one line) for anything wrong."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ValidationFailed("الملف ده مش ZIP سليم.") from e
    members = [m for m in zf.infolist() if not m.is_dir() and not _junk(m.filename)]
    if sum(m.file_size for m in members) > MAX_UNPACKED_MB * 1024 * 1024:
        raise ValidationFailed("الـ ZIP بعد فكه أكبر من المسموح.")
    plan_file = None
    numbered: dict[int, zipfile.ZipInfo] = {}
    for m in members:
        name = PurePosixPath(m.filename.replace("\\", "/")).name.lower()
        if name == "masterplan.json":
            plan_file = m
            continue
        hit = FRAME_NAME.fullmatch(name)
        if hit is None:
            raise ValidationFailed(f"الملف {name} مش مفهوم: المطلوب masterplan.json وفريمات مترقمة (0001.jpg …).")
        n = int(hit.group(1))
        if n in numbered:
            raise ValidationFailed(f"الفريم رقم {n} موجود مرتين.")
        numbered[n] = m
    if plan_file is None:
        raise ValidationFailed("الـ ZIP مفيهوش masterplan.json (أماكن العماير والوحدات).")
    try:
        plan = MasterplanFile.model_validate(json.loads(zf.read(plan_file).decode("utf-8")))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ValidationFailed("ملف masterplan.json مش مقروء.") from e
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        why = str(first["msg"]).removeprefix("Value error, ")
        raise ValidationFailed(f"ملف masterplan.json فيه غلط ({where}): {why}") from e
    if sorted(numbered) != list(range(1, plan.frames + 1)):
        raise ValidationFailed(f"المطلوب {plan.frames} فريم مترقمين من 1 لـ {plan.frames}، والموجود {len(numbered)}.")
    frames = [zf.read(numbered[i]) for i in range(1, plan.frames + 1)]
    _check_frames(frames, plan.aspect, FRAME_WIDTH if plan.mode == "turn" else VIEW_WIDTH)
    return Package(plan=plan, frames=frames)


def _junk(name: str) -> bool:
    base = PurePosixPath(name.replace("\\", "/"))
    return base.name.startswith(".") or "__MACOSX" in base.parts


def _check_frames(frames: list[bytes], aspect: float, widths: tuple[int, int]) -> None:
    size = None
    for i, data in enumerate(frames, start=1):
        try:
            img = Image.open(io.BytesIO(data))
            img.verify()
            w, h = Image.open(io.BytesIO(data)).size
        except (UnidentifiedImageError, OSError) as e:
            raise ValidationFailed(f"الفريم رقم {i} مش صورة مقروءة.") from e
        if size is None:
            size = (w, h)
            if not widths[0] <= w <= widths[1]:
                raise ValidationFailed(f"عرض الفريمات لازم يكون بين {widths[0]} و{widths[1]} بكسل.")
            if abs(w / h - aspect) > 0.01:
                raise ValidationFailed("مقاس الفريمات مش زي اللي مكتوب في masterplan.json.")
        elif (w, h) != size:
            raise ValidationFailed(f"الفريم رقم {i} مقاسه {w}×{h}، والباقيين {size[0]}×{size[1]}.")


def _webp(data: bytes, width: int, quality: int) -> bytes:
    img = Image.open(io.BytesIO(data)).convert("RGB")
    if img.width > width:
        img = img.resize((width, round(img.height * width / img.width)), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, "WEBP", quality=quality, method=5)
    return out.getvalue()


def frame_key(data: bytes) -> str:
    return f"masterplan/{hashlib.sha256(data).hexdigest()[:16]}.webp"


# ------------------------------------------------------------------------------------------------ output
class MasterplanRow(BaseModel):
    """Output: the dashboard's view of a project's model."""
    project: str
    mode: Literal["turn", "views"] = "turn"   # a turn's frames, or stills from above (batch M4)
    frames: int
    version: int
    updated_at: datetime
    cover_url: str
    buildings: list[str]
    units_placed: int                       # the project's listed units the model shows somewhere
    units_total: int                        # the project's listed units
    unknown_units: list[str]                # in the file but not listed in the project (the first 12)


class TilesOut(BaseModel):
    """A still cut into tiles (batch M4): level 0 is the full size, each next level half; a tile is `size` px."""
    base: str                               # base + f"{level}/{x}_{y}.webp"
    width: int
    height: int
    size: int
    levels: int


class FrameOut(BaseModel):
    lg: str
    sm: str
    xl: str                                 # zoomed in: 3840 wide (the "lg" again for a model rendered smaller)
    tiles: TilesOut | None = None           # a "views" model's still: its tiles


class Counts(BaseModel):
    available: int = 0
    reserved: int = 0
    sold: int = 0
    total: int = 0


class PhaseOut(BaseModel):
    code: str
    name_ar: str
    construction_ar: str
    construction_pct: int
    delivery: date
    counts: Counts


class ProjectCard(BaseModel):
    """Output: one project on "المشاريع"."""
    code: str
    name_ar: str
    developer_ar: str
    location_ar: str                        # "التجمع الخامس، القاهرة الجديدة"
    governorate_ar: str
    total_area_feddan: float | None
    counts: Counts
    price_from: int | None                  # the lowest price that may be said among its available units
    phases: list[PhaseOut]
    cover_url: str | None                   # its model's first frame (None: no model yet)
    has_model: bool
    has_live: bool = False                  # a live 3D model too (batch M3): the page opens with it
    turn: list[FrameOut] = []               # its model's frames: the cards and the home page turn it (no hotspots)


class BuildingOut(BaseModel):
    code: str
    label_ar: str
    phase: str
    floors: int                             # its highest floor + 1 (ground = 0)
    counts: Counts
    price_from: int | None


class UnitOut(BaseModel):
    code: str
    building: str
    floor: int
    unit_type: str
    type_ar: str
    bedrooms: int
    bathrooms: int
    area_m2: float
    garden_m2: float
    view_ar: str
    finishing_ar: str
    delivery: date
    status: UnitStatus
    status_ar: str
    price_egp: int | None                   # available and may be said only
    list_price_egp: int | None              # before a live offer
    has_tour: bool


class ModelOut(BaseModel):
    """The model as the page draws it: frames + hotspots (only for the project's listed units). "views": a few
    stills to drag and zoom in, every unit its own outline (batch M4); "turn": the frames of one turn (batch M1)."""
    mode: Literal["turn", "views"] = "turn"
    version: int
    aspect: float
    frames: list[FrameOut]
    shapes: dict[str, list[Shape]]
    spots: dict[str, UnitSpot]


class ProjectPage(BaseModel):
    """Output: GET /projects/{code}."""
    project: ProjectCard
    buildings: list[BuildingOut]
    units: list[UnitOut]
    model: ModelOut | None
    live: LiveOut | None = None             # the live model (batch M3); "model" stays: the turn for weak devices


# ------------------------------------------------------------------------------------------------ the desk
class MasterplanDesk:
    def __init__(self, db: Database, clock: Clock, store: MediaStore, pricing: PricingService,
                 live: LiveModelDesk) -> None:
        self._db = db
        self._clock = clock
        self._store = store
        self._pricing = pricing
        self._live = live

    # ============================================================ the dashboard
    async def info(self, project_code: str) -> MasterplanRow | None:
        async with self._db.session() as s:
            project = await _project(s, project_code)
            mp = await _model_of(s, project.id)
            return await self._row(s, project, mp) if mp is not None else None

    async def upload(self, me_id: uuid.UUID, project_code: str, data: bytes) -> MasterplanRow:
        """A new model for the project, or the old one replaced. Checked and stored before anything changes."""
        async with self._db.session() as s:
            project = await _project(s, project_code)
            if project.market is not Market.SALE:
                raise ValidationFailed("موديل المشروع للمشاريع اللي فيها وحدات للبيع بس.")
        package = await asyncio.to_thread(read_package, data)
        frames = await asyncio.to_thread(self._store_frames, package.frames, package.plan.mode == "views")
        async with self._db.session() as s:
            project = await _project(s, project_code, lock=True)
            mp = await _model_of(s, project.id)
            before: dict[str, object] | None = ({"version": mp.version, "frames": mp.frame_count}
                                                if mp is not None else None)
            if mp is None:
                mp = ProjectMasterplan(project_id=project.id, version=1, frame_count=0, aspect=0, frames=[], plan={})
                s.add(mp)
            else:
                mp.version += 1
            mp.frame_count = package.plan.frames
            mp.aspect = round(package.plan.aspect, 4)          # type: ignore[assignment]
            mp.frames = frames
            mp.plan = package.plan.model_dump(mode="json", exclude={"version", "frames", "aspect"})   # + its mode
            await s.flush()
            self._audit(s, me_id, "project.masterplan", project.id, before,
                        {"version": mp.version, "frames": mp.frame_count})
            await s.commit()
            await s.refresh(mp)
            log.info("masterplan.uploaded", project=project.code, frames=mp.frame_count, version=mp.version)
            return await self._row(s, project, mp)

    async def delete(self, me_id: uuid.UUID, project_code: str) -> None:
        async with self._db.session() as s:
            project = await _project(s, project_code, lock=True)
            mp = await _model_of(s, project.id)
            if mp is None:
                raise NotFound("المشروع ده مالوش موديل 3D.")
            self._audit(s, me_id, "project.masterplan.delete", project.id,
                        {"version": mp.version, "frames": mp.frame_count}, None)
            await s.delete(mp)
            await s.commit()

    # ============================================================ the site
    async def projects(self) -> list[ProjectCard]:
        """Every project for sale with listed units: the ones with a model first, then by name."""
        async with self._db.session() as s:
            projects = list(await s.scalars(
                select(Project).where(Project.market == Market.SALE).options(selectinload(Project.phases))))
            units = await _listed_units(s, [p.id for p in projects])
            models = {m.project_id: m for m in await s.scalars(select(ProjectMasterplan))}
            lives = set(await s.scalars(select(ProjectLiveModel.project_id)))
        prices = await self._prices(units)
        by_project: dict[uuid.UUID, list[Unit]] = {}
        for u in units:
            by_project.setdefault(u.building.phase.project_id, []).append(u)
        cards = [self._card(p, by_project[p.id], prices, models.get(p.id), p.id in lives)
                 for p in projects if p.id in by_project]
        return sorted(cards, key=lambda c: (not (c.has_model or c.has_live), c.name_ar))

    async def project(self, code: str) -> ProjectPage:
        async with self._db.session() as s:
            project = await s.scalar(select(Project).where(Project.code == code.strip().upper(),
                                                           Project.market == Market.SALE)
                                     .options(selectinload(Project.phases)))
            if project is None:
                raise NotFound("المشروع ده مش موجود.")
            units = await _listed_units(s, [project.id])
            if not units:
                raise NotFound("المشروع ده لسه مفيهوش وحدات معروضة.")
            mp = await _model_of(s, project.id)
            lm = await live_of(s, project.id)
            layouts = list(await s.scalars(select(UnitLayout).where(UnitLayout.project_id == project.id)))
        prices = await self._prices(units)
        fits = {(lay.unit_type_code, lay.bathrooms, lay.finishing) for lay in layouts}
        meta = {k: BuildingMeta.model_validate(v) for k, v in (mp.plan.get("buildings", {}) if mp else {}).items()}
        buildings: dict[str, list[Unit]] = {}
        for u in units:
            buildings.setdefault(u.building.code, []).append(u)
        return ProjectPage(
            project=self._card(project, units, prices, mp, lm is not None),
            buildings=[BuildingOut(code=b, label_ar=meta[b].label_ar if b in meta else f"عمارة {b}",
                                   phase=us[0].building.phase.code, floors=max(u.floor for u in us) + 1,
                                   counts=_counts(us), price_from=_lowest(us, prices))
                       for b, us in sorted(buildings.items())],
            units=[self._unit(u, prices, fits) for u in sorted(units, key=lambda u: u.code)],
            model=self._model(mp, {u.code for u in units}) if mp is not None else None,
            live=self._live.out(lm) if lm is not None else None)

    # ============================================================ internals
    def _store_frames(self, frames: list[bytes], tiled: bool = False) -> list[dict[str, Any]]:
        out = []
        for data in frames:
            keys: dict[str, Any] = {}
            if tiled:
                keys["tiles"] = self._store_tiles(data)
            wide = Image.open(io.BytesIO(data)).width >= XL_FROM
            for size, (width, quality) in SIZES.items():
                if size == "xl" and not wide:
                    continue
                pic = _webp(data, width, quality)
                key = frame_key(pic)
                if not self._store.exists(key):
                    self._store.save(key, pic)
                keys[size] = key
            out.append(keys)
        return out

    def _store_tiles(self, data: bytes) -> dict[str, Any]:
        """Cut a still into 512-px WebP tiles at every level (full size, half, quarter …, down to one tile)."""
        img = Image.open(io.BytesIO(data)).convert("RGB")
        folder = f"masterplan/tiles/{hashlib.sha256(data).hexdigest()[:16]}"
        width, height = img.size
        level = 0
        while True:
            if not self._store.exists(f"{folder}/{level}/0_0.webp"):
                for ty in range(0, img.height, TILE):
                    for tx in range(0, img.width, TILE):
                        tile = img.crop((tx, ty, min(tx + TILE, img.width), min(ty + TILE, img.height)))
                        buf = io.BytesIO()
                        tile.save(buf, "WEBP", quality=TILE_QUALITY, method=4)
                        self._store.save(f"{folder}/{level}/{tx // TILE}_{ty // TILE}.webp", buf.getvalue())
            if img.width <= TILE and img.height <= TILE:
                break
            img = img.resize((max(1, (img.width + 1) // 2), max(1, (img.height + 1) // 2)), Image.Resampling.LANCZOS)
            level += 1
        return {"folder": folder, "width": width, "height": height, "size": TILE, "levels": level + 1}

    async def _prices(self, units: list[Unit]) -> dict[str, tuple[int, int | None]]:
        """Available units whose price may be said: code → (price, the list price before a live offer)."""
        available = [u for u in units if u.status is UnitStatus.AVAILABLE]
        quotes = await self._pricing.quotes_for(available) if available else {}
        return {c: (q.price_egp, q.offer.list_price_egp if q.offer else None) for c, q in quotes.items()
                if q.status is QuoteStatus.OK and q.price_egp is not None}

    def _card(self, project: Project, units: list[Unit], prices: dict[str, tuple[int, int | None]],
              mp: ProjectMasterplan | None, live: bool) -> ProjectCard:
        by_phase: dict[str, list[Unit]] = {}
        for u in units:
            by_phase.setdefault(u.building.phase.code, []).append(u)
        return ProjectCard(
            code=project.code, name_ar=project.name_ar, developer_ar=project.developer_ar,
            location_ar=f"{project.district_ar}، {project.city_ar}",
            governorate_ar=GOVERNORATE_AR[project.governorate],
            total_area_feddan=float(project.total_area_feddan) if project.total_area_feddan is not None else None,
            counts=_counts(units), price_from=_lowest(units, prices),
            phases=[PhaseOut(code=p.code, name_ar=p.name_ar, construction_ar=CONSTRUCTION_AR[p.construction_status],
                             construction_pct=p.construction_pct, delivery=p.delivery_date,
                             counts=_counts(by_phase.get(p.code, [])))
                    for p in project.phases if p.code in by_phase],
            cover_url=self._store.url(mp.frames[0]["lg"]) if mp is not None and mp.frames else None,
            has_model=mp is not None, has_live=live, turn=self._turn(mp))

    @staticmethod
    def _unit(u: Unit, prices: dict[str, tuple[int, int | None]],
              fits: set[tuple[UnitTypeCode, int, Finishing]]) -> UnitOut:
        price = prices.get(u.code)
        tour = not u.tour_off and (u.layout_id is not None or (u.unit_type_code, u.baths, u.finishing) in fits)
        return UnitOut(code=u.code, building=u.building.code, floor=u.floor, unit_type=u.unit_type_code.value,
                       type_ar=u.unit_type.name_ar, bedrooms=u.unit_type.bedrooms, bathrooms=u.baths,
                       area_m2=float(u.area_m2), garden_m2=float(u.garden_m2), view_ar=VIEW_AR[u.view],
                       finishing_ar=FINISHING_AR[u.finishing], delivery=u.delivery_date, status=u.status,
                       status_ar=STATUS_AR[u.status], price_egp=price[0] if price else None,
                       list_price_egp=price[1] if price else None, has_tour=tour)

    def _model(self, mp: ProjectMasterplan, codes: set[str]) -> ModelOut:
        plan = mp.plan
        return ModelOut(mode=plan.get("mode", "turn"), version=mp.version, aspect=float(mp.aspect),
                        frames=self._frames(mp),
                        shapes={k: [Shape.model_validate(x) for x in v] for k, v in plan.get("shapes", {}).items()},
                        spots={c: UnitSpot.model_validate(v) for c, v in plan.get("units", {}).items() if c in codes})

    def _turn(self, mp: ProjectMasterplan | None) -> list[FrameOut]:
        """What the cards and the home page turn: the frames of a turn; a "views" model's first still only."""
        if mp is None:
            return []
        frames = self._frames(mp)
        return frames[:1] if mp.plan.get("mode") == "views" else frames

    def _frames(self, mp: ProjectMasterplan) -> list[FrameOut]:
        url = self._store.url
        return [FrameOut(lg=url(f["lg"]), sm=url(f["sm"]), xl=url(f.get("xl", f["lg"])),
                         tiles=TilesOut(base=url(f["tiles"]["folder"]) + "/", width=f["tiles"]["width"],
                                        height=f["tiles"]["height"], size=f["tiles"]["size"],
                                        levels=f["tiles"]["levels"]) if "tiles" in f else None)
                for f in mp.frames]

    async def _row(self, s: AsyncSession, project: Project, mp: ProjectMasterplan) -> MasterplanRow:
        listed = {u.code for u in await _listed_units(s, [project.id])}
        spots = mp.plan.get("units", {})
        placed = {c for c, v in spots.items() if v.get("at")}
        return MasterplanRow(project=project.code, mode=mp.plan.get("mode", "turn"), frames=mp.frame_count,
                             version=mp.version,
                             updated_at=mp.updated_at, cover_url=self._store.url(mp.frames[0]["sm"]),
                             buildings=sorted(mp.plan.get("buildings", {})),
                             units_placed=len(placed & listed), units_total=len(listed),
                             unknown_units=sorted(set(spots) - listed)[:12])

    def _audit(self, s: AsyncSession, me_id: uuid.UUID, action: str, entity_id: uuid.UUID,
               before: dict[str, object] | None, after: dict[str, object] | None) -> None:
        s.add(AuditLog(occurred_at=self._clock.now_utc(), actor_type=ActorType.STAFF, actor_id=str(me_id),
                       action=action, entity_type="project", entity_id=str(entity_id), before=before, after=after))


async def _project(s: AsyncSession, code: str, *, lock: bool = False) -> Project:
    q = select(Project).where(Project.code == code.strip().upper())
    project = await s.scalar(q.with_for_update() if lock else q)
    if project is None:
        raise NotFound("المشروع ده مش موجود.")
    return project


async def _model_of(s: AsyncSession, project_id: uuid.UUID) -> ProjectMasterplan | None:
    return await s.scalar(select(ProjectMasterplan).where(ProjectMasterplan.project_id == project_id))


async def _listed_units(s: AsyncSession, project_ids: list[uuid.UUID]) -> list[Unit]:
    if not project_ids:
        return []
    return list(await s.scalars(
        select(Unit).join(Building).join(Phase)
        .where(Phase.project_id.in_(project_ids), Unit.listed_at.is_not(None))
        .options(selectinload(Unit.building).selectinload(Building.phase).selectinload(Phase.project),
                 selectinload(Unit.unit_type))))


def _counts(units: list[Unit]) -> Counts:
    c = Counter(u.status for u in units)
    return Counts(available=c[UnitStatus.AVAILABLE], reserved=c[UnitStatus.RESERVED], sold=c[UnitStatus.SOLD],
                  total=len(units))


def _lowest(units: list[Unit], prices: dict[str, tuple[int, int | None]]) -> int | None:
    found = [prices[u.code][0] for u in units if u.code in prices]
    return min(found) if found else None
