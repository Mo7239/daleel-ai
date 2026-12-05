"""Unit layouts and their 3D tours (batch T1).

    a layout    a project's "نموذج": one ZIP the team uploads — layout.json (the plan: rooms, doors, windows, where
                each 360° was taken) + one 360° picture per indoor room, named after the room ("master.jpg"). The
                ZIP is read here and never trusted: its size, its files, the plan and every picture are checked;
                nothing is saved unless all of it is right. From it: the plan's SVG, each room's area, windows and
                neighbours, and the walk-to points (domain/tours.py). Replacing the ZIP keeps the layout's code and
                what it fits; every unit on it shows the new one at once.
    fits        a unit takes, in its own project, the layout with its type, bathrooms and finishing — unless the
                team chose one for it by hand, or chose "no tour". Lands have no layouts.
    the tour    the site's "جوه الوحدة": the plan, the rooms, each 360° and its walk-to points.
    pictures    stored under tours/<content hash>.jpg: like the photos, a file's name comes from its content, so the
                same picture is stored once and browsers may keep it.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
import uuid
import zipfile
from datetime import datetime
from decimal import Decimal
from pathlib import PurePosixPath
from typing import Literal

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from daleel.core.clock import Clock
from daleel.core.errors import Conflict, NotFound, ValidationFailed
from daleel.core.logging import get_logger
from daleel.db.models import AuditLog, Building, LayoutRoom, Phase, Project, Unit, UnitLayout, UnitType
from daleel.db.session import Database
from daleel.domain.enums import ActorType, Finishing, Market, UnitTypeCode
from daleel.domain.labels import FINISHING_AR
from daleel.domain.plan_svg import draw
from daleel.domain.tours import LayoutFile, room_facts
from daleel.services.media import MediaStore

log = get_logger(__name__)

MAX_FILES = 60
MAX_UNPACKED_MB = 400                       # a ZIP bomb stops here, whatever its packed size
PANO_WIDTH = (2048, 8192)
PANO_TYPES = (".jpg", ".jpeg", ".png", ".webp")
CODE = re.compile(r"^[A-Z0-9][A-Z0-9-]{0,9}$")
NOTE_AR = "التصميم والفرش للتوضيح · المساحات تقريبية"
Mode = Literal["auto", "layout", "none"]


# ------------------------------------------------------------------------------------------------ input
class LayoutMeta(BaseModel):
    """Input: what a layout is called and which units it fits (the upload form's fields)."""
    code: str = Field(min_length=1, max_length=10)
    name: str | None = Field(None, min_length=2, max_length=80)      # None: layout.json's name
    unit_type_code: UnitTypeCode
    bathrooms: int = Field(ge=1, le=10)
    finishing: Finishing

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        v = v.strip().upper()
        if not CODE.fullmatch(v):
            raise ValueError("كود النموذج حروف إنجليزي وأرقام، لحد 10، زي A3.")
        return v

    @field_validator("unit_type_code")
    @classmethod
    def _flat(cls, v: UnitTypeCode) -> UnitTypeCode:
        if v is UnitTypeCode.LAND_PLOT:
            raise ValueError("الأراضي مالهاش نماذج.")
        return v


class LayoutEditIn(BaseModel):
    """Input: a layout's name and what it fits (its ZIP stays)."""
    name: str = Field(min_length=2, max_length=80)
    unit_type_code: UnitTypeCode
    bathrooms: int = Field(ge=1, le=10)
    finishing: Finishing


class TourChoiceIn(BaseModel):
    """Input: a unit's tour — the layout that fits it (auto), one chosen by hand, or none."""
    mode: Mode = "auto"
    layout: str | None = Field(None, max_length=10)


# ------------------------------------------------------------------------------------------------ output
class LayoutRow(BaseModel):
    code: str
    name: str
    unit_type_code: UnitTypeCode
    type_ar: str
    bathrooms: int
    finishing: Finishing
    finishing_ar: str
    area_m2: float
    rooms: int                              # indoor rooms with a 360°
    walk_points: int
    units: int                              # units showing it now (fit + chosen)
    version: int
    updated_at: datetime


class WalkToOut(BaseModel):
    to: str
    label_ar: str
    u: float                                # where the doorway is in the 360° (0..1 across: 0 east, .25 south)
    v: float                                # 0 = straight up, 0.5 = the horizon


class TourRoomOut(BaseModel):
    key: str
    name_ar: str
    kind: str
    area_m2: float
    outdoor: bool
    windows: int
    pano_url: str | None
    camera: tuple[float, float]             # where the 360° was taken (metres on the plan)
    walk_to: list[WalkToOut]


class PlanOut(BaseModel):
    svg: str                                # drawn by us from the checked plan: the page may place it as is
    origin: tuple[float, float]             # metres at the SVG's (0, 0)
    scale: float                            # SVG units per metre
    width: float
    height: float


class TourOut(BaseModel):
    """Output: "جوه الوحدة" — the plan and the rooms."""
    layout: str
    name_ar: str
    area_m2: float
    note_ar: str
    plan: PlanOut
    rooms: list[TourRoomOut]                # indoor rooms with a 360° first (the plan's order), then outdoors
    start: str                              # the room it opens in (the reception when it has one)


class TourBrief(BaseModel):
    """Output: on a unit's page — it has a tour (the page loads it when opened)."""
    layout: str
    name_ar: str
    rooms: int


class LayoutOption(BaseModel):
    code: str
    name: str
    fits: bool                              # it matches the unit (type, bathrooms, finishing)


class UnitTourOut(BaseModel):
    """Output: a unit's tour on the team's form."""
    mode: Mode
    layout: str | None                      # the layout it shows now (None: no tour)
    layout_name: str | None
    fits: str | None                        # the layout that fits it (what "auto" picks), None when none does
    options: list[LayoutOption]             # its project's layouts


# ------------------------------------------------------------------------------------------------ the ZIP
class Package(BaseModel):
    layout: LayoutFile
    panos: dict[str, bytes]                 # room id → JPEG


def read_package(data: bytes) -> Package:
    """Check a layout ZIP and read it. ValidationFailed (Arabic, one line) for anything wrong."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ValidationFailed("الملف ده مش ZIP سليم.") from e
    members = [m for m in zf.infolist() if not m.is_dir() and not _junk(m.filename)]
    if len(members) > MAX_FILES:
        raise ValidationFailed(f"الـ ZIP فيه ملفات كتير ({len(members)}). المطلوب layout.json وصورة لكل أوضة.")
    if sum(m.file_size for m in members) > MAX_UNPACKED_MB * 1024 * 1024:
        raise ValidationFailed("الـ ZIP بعد فكه أكبر من المسموح.")
    by_name: dict[str, zipfile.ZipInfo] = {}
    for m in members:
        name = PurePosixPath(m.filename.replace("\\", "/")).name.lower()
        if name in by_name:
            raise ValidationFailed(f"فيه ملفين بنفس الاسم في الـ ZIP ({name}).")
        by_name[name] = m
    if "layout.json" not in by_name:
        raise ValidationFailed("الـ ZIP مفيهوش layout.json (ملف المسقط).")
    try:
        layout = LayoutFile.model_validate(json.loads(zf.read(by_name["layout.json"]).decode("utf-8")))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ValidationFailed("ملف layout.json مش مقروء.") from e
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        why = str(first["msg"]).removeprefix("Value error, ")
        raise ValidationFailed(f"ملف layout.json فيه غلط ({where}): {why}") from e
    panos: dict[str, bytes] = {}
    missing = []
    for room in layout.rooms:
        if room.outdoor:
            continue
        found = next((by_name[room.id + ext] for ext in PANO_TYPES if room.id + ext in by_name), None)
        if found is None:
            missing.append(room.name_ar)
            continue
        panos[room.id] = _pano(zf.read(found), room.name_ar)
    if missing:
        raise ValidationFailed("ناقص صورة 360 لـ: " + "، ".join(missing) + " (اسم كل صورة = id الأوضة في المسقط).")
    return Package(layout=layout, panos=panos)


def _junk(name: str) -> bool:
    base = PurePosixPath(name.replace("\\", "/"))
    return base.name.startswith(".") or "__MACOSX" in base.parts


def _pano(data: bytes, room_ar: str) -> bytes:
    """A 2:1 equirectangular picture, 2048–8192 wide → JPEG (kept as is when it already is one)."""
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError) as e:
        raise ValidationFailed(f"صورة {room_ar} مش مقروءة.") from e
    w, h = img.size
    if abs(w - 2 * h) > 2:
        raise ValidationFailed(f"صورة {room_ar} لازم تكون 360 (العرض ضعف الطول بالظبط)، دي {w}×{h}.")
    if not PANO_WIDTH[0] <= w <= PANO_WIDTH[1]:
        raise ValidationFailed(f"صورة {room_ar} عرضها لازم يكون بين {PANO_WIDTH[0]} و{PANO_WIDTH[1]} بكسل.")
    if img.format == "JPEG":
        return data
    out = io.BytesIO()
    img.convert("RGB").save(out, "JPEG", quality=90, optimize=True)
    return out.getvalue()


def pano_key(data: bytes) -> str:
    return f"tours/{hashlib.sha256(data).hexdigest()[:16]}.jpg"


# ------------------------------------------------------------------------------------------------ fitting
async def fitting_layout(s: AsyncSession, unit: Unit) -> UnitLayout | None:
    """The layout that fits the unit in its project (type, bathrooms, finishing; the oldest if two do)."""
    baths = unit.bathrooms if unit.bathrooms is not None else await s.scalar(
        select(UnitType.bathrooms).where(UnitType.code == unit.unit_type_code))
    return await s.scalar(
        select(UnitLayout).join(Phase, Phase.project_id == UnitLayout.project_id)
        .join(Building, Building.phase_id == Phase.id)
        .where(Building.id == unit.building_id, UnitLayout.unit_type_code == unit.unit_type_code,
               UnitLayout.bathrooms == baths, UnitLayout.finishing == unit.finishing)
        .order_by(UnitLayout.created_at, UnitLayout.code).limit(1))


async def layout_of(s: AsyncSession, unit: Unit) -> UnitLayout | None:
    """The layout the unit shows: none (switched off), the one chosen for it, or the one that fits."""
    if unit.tour_off:
        return None
    if unit.layout_id is not None:
        return await s.get(UnitLayout, unit.layout_id)
    return await fitting_layout(s, unit)


async def brief_of(s: AsyncSession, unit: Unit) -> TourBrief | None:
    layout = await layout_of(s, unit)
    if layout is None:
        return None
    return TourBrief(layout=layout.code, name_ar=layout.name_ar,
                     rooms=sum(r.pano_key is not None for r in layout.rooms))


async def apply_choice(s: AsyncSession, unit: Unit, project_id: uuid.UUID, body: TourChoiceIn | None) -> None:
    """Set a unit's tour choice (checked: a chosen layout is one of its project's)."""
    body = body or TourChoiceIn()
    if body.mode == "layout":
        if not body.layout:
            raise ValidationFailed("اختار النموذج.")
        chosen = await s.scalar(select(UnitLayout).where(UnitLayout.project_id == project_id,
                                                         UnitLayout.code == body.layout.strip().upper()))
        if chosen is None:
            raise ValidationFailed(f"مفيش نموذج {body.layout.strip().upper()} في المشروع ده.")
        unit.layout_id, unit.tour_off = chosen.id, False
    else:
        unit.layout_id, unit.tour_off = None, body.mode == "none"


async def unit_tour(s: AsyncSession, unit: Unit, project_id: uuid.UUID) -> UnitTourOut:
    fits = await fitting_layout(s, unit)
    shown = await layout_of(s, unit)
    layouts = list(await s.scalars(select(UnitLayout).where(UnitLayout.project_id == project_id)
                                   .order_by(UnitLayout.code)))
    mode: Mode = "none" if unit.tour_off else "layout" if unit.layout_id is not None else "auto"
    return UnitTourOut(mode=mode, layout=shown.code if shown else None, layout_name=shown.name_ar if shown else None,
                       fits=fits.code if fits else None,
                       options=[LayoutOption(code=lay.code, name=lay.name_ar,
                                             fits=fits is not None and lay.id == fits.id) for lay in layouts])


# ------------------------------------------------------------------------------------------------ the desk
class TourDesk:
    def __init__(self, db: Database, clock: Clock, store: MediaStore) -> None:
        self._db, self._clock, self._store = db, clock, store

    # ============================================================ the team
    async def layouts(self, project_code: str) -> list[LayoutRow]:
        async with self._db.session() as s:
            project = await self._project(s, project_code)
            layouts = list(await s.scalars(select(UnitLayout).where(UnitLayout.project_id == project.id)
                                           .order_by(UnitLayout.code)))
            return [await self._row(s, project, lay) for lay in layouts]

    async def upload(self, me_id: uuid.UUID, project_code: str, meta: LayoutMeta, data: bytes) -> LayoutRow:
        package = await asyncio.to_thread(read_package, data)
        async with self._db.session() as s:
            project = await self._project(s, project_code, lock=True)
            if project.market is Market.LAND:
                raise Conflict("الأراضي مالهاش نماذج.")
            if await s.scalar(select(UnitLayout.id).where(UnitLayout.project_id == project.id,
                                                          UnitLayout.code == meta.code)):
                raise Conflict(f"فيه نموذج {meta.code} في المشروع ده قبل كده. استبدل ملفه بدل ما ترفعه تاني.")
            layout = UnitLayout(project_id=project.id, code=meta.code, name_ar=meta.name or package.layout.name_ar,
                                unit_type_code=meta.unit_type_code, bathrooms=meta.bathrooms,
                                finishing=meta.finishing, version=1, **await self._store_package(package))
            layout.rooms = self._rooms(package)
            s.add(layout)
            await s.flush()
            s.add(self._audit(me_id, "layout.upload", layout.id, None,
                              {"project": project.code, **meta.model_dump(mode="json"), "rooms": len(package.panos)}))
            await s.commit()
            log.info("layout_uploaded", project=project.code, code=meta.code, rooms=len(package.panos))
            return await self._row(s, project, layout)

    async def replace(self, me_id: uuid.UUID, project_code: str, code: str, data: bytes) -> LayoutRow:
        package = await asyncio.to_thread(read_package, data)
        async with self._db.session() as s:
            project = await self._project(s, project_code)
            layout = await self._layout(s, project, code, lock=True)
            for k, v in (await self._store_package(package)).items():
                setattr(layout, k, v)
            layout.rooms.clear()
            await s.flush()
            layout.rooms = self._rooms(package)
            layout.version += 1
            s.add(self._audit(me_id, "layout.replace", layout.id, None,
                              {"project": project.code, "code": layout.code, "version": layout.version,
                               "rooms": len(package.panos)}))
            await s.commit()
            log.info("layout_replaced", project=project.code, code=layout.code, version=layout.version)
            return await self._row(s, project, layout)

    async def edit(self, me_id: uuid.UUID, project_code: str, code: str, body: LayoutEditIn) -> LayoutRow:
        if body.unit_type_code is UnitTypeCode.LAND_PLOT:
            raise ValidationFailed("الأراضي مالهاش نماذج.")
        async with self._db.session() as s:
            project = await self._project(s, project_code)
            layout = await self._layout(s, project, code, lock=True)
            before: dict[str, object] = {"name": layout.name_ar, "unit_type_code": layout.unit_type_code.value,
                      "bathrooms": layout.bathrooms, "finishing": layout.finishing.value}
            after = body.model_dump(mode="json")
            if before == after:
                raise Conflict("مفيش حاجة اتغيّرت.")
            layout.name_ar, layout.unit_type_code = body.name, body.unit_type_code
            layout.bathrooms, layout.finishing = body.bathrooms, body.finishing
            s.add(self._audit(me_id, "layout.edit", layout.id, before, after))
            await s.commit()
            return await self._row(s, project, layout)

    async def delete(self, me_id: uuid.UUID, project_code: str, code: str) -> None:
        async with self._db.session() as s:
            project = await self._project(s, project_code)
            layout = await self._layout(s, project, code, lock=True)
            chosen = await s.scalar(select(func.count()).select_from(Unit).where(Unit.layout_id == layout.id))
            if chosen:
                raise Conflict(f"النموذج ده مختار بالإيد لـ {chosen} وحدة. غيّر جولتهم الأول.")
            s.add(self._audit(me_id, "layout.delete", layout.id, {"project": project.code, "code": layout.code},
                              None))
            await s.delete(layout)
            await s.commit()

    async def preview(self, project_code: str, code: str) -> TourOut:
        async with self._db.session() as s:
            project = await self._project(s, project_code)
            return self._tour(await self._layout(s, project, code))

    async def unit_choice(self, unit_code: str) -> UnitTourOut:
        async with self._db.session() as s:
            unit, project_id = await self._unit(s, unit_code)
            return await unit_tour(s, unit, project_id)

    async def set_unit(self, me_id: uuid.UUID, unit_code: str, body: TourChoiceIn) -> UnitTourOut:
        async with self._db.session() as s:
            unit, project_id = await self._unit(s, unit_code, lock=True)
            before = {"layout_id": str(unit.layout_id) if unit.layout_id else None, "tour_off": unit.tour_off}
            await apply_choice(s, unit, project_id, body)
            s.add(AuditLog(occurred_at=self._clock.now_utc(), actor_type=ActorType.STAFF, actor_id=str(me_id),
                           action="unit.tour", entity_type="unit", entity_id=str(unit.id), before=before,
                           after=body.model_dump(mode="json")))
            await s.commit()
            return await unit_tour(s, unit, project_id)

    # ============================================================ the site
    async def tour_of(self, unit_code: str) -> TourOut:
        """The unit's tour (any status: a shared link to a sold flat still opens). NotFound: it has none."""
        async with self._db.session() as s:
            unit = await s.scalar(select(Unit).where(Unit.code == unit_code.strip().upper(),
                                                     Unit.listed_at.is_not(None)))
            layout = await layout_of(s, unit) if unit is not None else None
            if layout is None:
                raise NotFound("الوحدة دي مالهاش جولة 3D.")
            return self._tour(layout)

    # ============================================================ internals
    async def _store_package(self, package: Package) -> dict[str, object]:
        plan = draw(package.layout)

        def save() -> None:
            for data in package.panos.values():
                key = pano_key(data)
                if not self._store.exists(key):
                    self._store.save(key, data)
        await asyncio.to_thread(save)
        indoor = sum((Decimal(str(round(f.area_m2, 1))) for f in room_facts(package.layout, set())
                      if not f.outdoor), Decimal(0))
        return {"plan": package.layout.model_dump(mode="json"), "plan_svg": plan.svg,
                "plan_origin_x": Decimal(str(plan.origin[0])), "plan_origin_y": Decimal(str(plan.origin[1])),
                "plan_scale": Decimal(str(plan.scale)), "area_m2": indoor}

    @staticmethod
    def _rooms(package: Package) -> list[LayoutRoom]:
        facts = room_facts(package.layout, set(package.panos))
        return [LayoutRoom(key=f.id, name_ar=f.name_ar, kind=f.kind, area_m2=f.area_m2, outdoor=f.outdoor,
                           windows=f.windows, balcony=f.balcony, joins=f.joins,
                           pano_key=pano_key(package.panos[f.id]) if f.id in package.panos else None,
                           camera_x=Decimal(str(f.camera[0])), camera_y=Decimal(str(f.camera[1])),
                           walk_to=[{"to": w.to, "label_ar": w.label_ar, "u": w.u, "v": w.v} for w in f.walk_to],
                           sort_order=i)
                for i, f in enumerate(facts)]

    def _tour(self, layout: UnitLayout) -> TourOut:
        rooms = sorted(layout.rooms, key=lambda r: (r.pano_key is None, r.sort_order))
        start = next((r.key for r in rooms if r.kind == "reception" and r.pano_key), None) or \
            next((r.key for r in rooms if r.pano_key), rooms[0].key)
        return TourOut(
            layout=layout.code, name_ar=layout.name_ar, area_m2=float(layout.area_m2), note_ar=NOTE_AR,
            plan=PlanOut(svg=layout.plan_svg, origin=(float(layout.plan_origin_x), float(layout.plan_origin_y)),
                         scale=float(layout.plan_scale), width=_svg_size(layout.plan_svg)[0],
                         height=_svg_size(layout.plan_svg)[1]),
            rooms=[TourRoomOut(key=r.key, name_ar=r.name_ar, kind=r.kind, area_m2=float(r.area_m2), outdoor=r.outdoor,
                               windows=r.windows, pano_url=self._store.url(r.pano_key) if r.pano_key else None,
                               camera=(float(r.camera_x), float(r.camera_y)),
                               walk_to=[WalkToOut(**w) for w in r.walk_to]) for r in rooms],
            start=start)

    async def _row(self, s: AsyncSession, project: Project, layout: UnitLayout) -> LayoutRow:
        units = list(await s.scalars(select(Unit).join(Building).join(Phase).where(
            Phase.project_id == project.id, Unit.tour_off.is_(False))))
        showing = 0
        for u in units:
            if u.layout_id == layout.id:
                showing += 1
            elif u.layout_id is None:
                fit = await fitting_layout(s, u)
                showing += fit is not None and fit.id == layout.id
        type_ar = await s.scalar(select(UnitType.name_ar).where(UnitType.code == layout.unit_type_code)) or ""
        return LayoutRow(code=layout.code, name=layout.name_ar, unit_type_code=layout.unit_type_code, type_ar=type_ar,
                         bathrooms=layout.bathrooms, finishing=layout.finishing,
                         finishing_ar=FINISHING_AR[layout.finishing], area_m2=float(layout.area_m2),
                         rooms=sum(r.pano_key is not None for r in layout.rooms),
                         walk_points=sum(len(r.walk_to) for r in layout.rooms), units=showing,
                         version=layout.version, updated_at=layout.updated_at)

    @staticmethod
    async def _project(s: AsyncSession, code: str, *, lock: bool = False) -> Project:
        stmt = select(Project).where(Project.code == code.strip().upper())
        if lock:
            stmt = stmt.with_for_update()
        p = await s.scalar(stmt)
        if p is None:
            raise NotFound(f"مفيش مشروع بالكود {code.strip().upper()}.")
        return p

    @staticmethod
    async def _layout(s: AsyncSession, project: Project, code: str, *, lock: bool = False) -> UnitLayout:
        stmt = select(UnitLayout).where(UnitLayout.project_id == project.id, UnitLayout.code == code.strip().upper())
        if lock:
            stmt = stmt.with_for_update()
        layout = await s.scalar(stmt)
        if layout is None:
            raise NotFound(f"مفيش نموذج {code.strip().upper()} في {project.name_ar}.")
        return layout

    @staticmethod
    async def _unit(s: AsyncSession, code: str, *, lock: bool = False) -> tuple[Unit, uuid.UUID]:
        stmt = select(Unit).where(Unit.code == code.strip().upper()).options(
            selectinload(Unit.building).selectinload(Building.phase))
        if lock:
            stmt = stmt.with_for_update()
        unit = await s.scalar(stmt)
        if unit is None:
            raise NotFound("الوحدة دي مش موجودة.")
        return unit, unit.building.phase.project_id

    def _audit(self, me_id: uuid.UUID, action: str, entity_id: uuid.UUID, before: dict[str, object] | None,
               after: dict[str, object] | None) -> AuditLog:
        return AuditLog(occurred_at=self._clock.now_utc(), actor_type=ActorType.STAFF, actor_id=str(me_id),
                        action=action, entity_type="unit_layout", entity_id=str(entity_id), before=before,
                        after=after)


_VIEWBOX = re.compile(r'viewBox="0 0 ([\d.]+) ([\d.]+)"')


def _svg_size(svg: str) -> tuple[float, float]:
    m = _VIEWBOX.search(svg)
    return (float(m.group(1)), float(m.group(2))) if m else (0.0, 0.0)
