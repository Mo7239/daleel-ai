"""A project's live 3D model: the compound in the browser, moved through freely (batch M3).

    the package  "الموديل الحي": one ZIP the admin uploads per project, as the pipeline exports it —
                     data.json            the buildings' boxes, every unit's place on its facade, the trees, the sun
                     site.glb, buildings.glb, sky_2k.jpg
                     veg/*.glb            trees, bushes, lamps, the car, the grass clumps
                     tex/*.jpg|webp|png   the scanned surfaces
                 It is read here and never trusted: the size, every name (no "../", no folder but veg/ and tex/, no
                 file type the viewer doesn't load), data.json against its schema, every .glb's header and every
                 picture are checked; nothing is stored unless all of it is right.
    stored       under live/<hash of the whole package>/<its own path>: a new upload is a new folder, so a browser
                 holding the old one never mixes files of two versions, and every file may be cached "forever".
                 Each .glb / .json also as .gz (compressed once, here): the meshes are meshopt-packed, which gzip
                 halves again, so a phone downloads about half.
    statuses     never in the package: the page colours the units from the database (GET /projects/{code}) — a unit
                 sold this minute is grey on the live model this minute, exactly as on the old turn (batch M1).
    the old turn the M1 model (frames) stays: a device that can't run the live one (no WebGL 2) gets the turn.
"""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import io
import json
import uuid
import zipfile
from datetime import datetime
from pathlib import PurePosixPath
from typing import Literal

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from daleel.core.clock import Clock
from daleel.core.errors import NotFound, ValidationFailed
from daleel.core.logging import get_logger
from daleel.db.models import AuditLog, Building, Phase, Project, ProjectLiveModel, Unit
from daleel.db.session import Database
from daleel.domain.enums import ActorType, Market
from daleel.services.media import MediaStore

log = get_logger(__name__)

MAX_UNPACKED_MB = 600
GZIPPED = {".glb", ".json"}                 # stored with a compressed copy (".gz"): /media serves it to browsers
MAX_FILES = 400
REQUIRED = ("data.json", "site.glb", "buildings.glb", "sky_2k.jpg", "veg/car.glb", "veg/grass.glb")
FOLDERS = {"": {".json", ".glb", ".jpg"}, "veg": {".glb"}, "tex": {".jpg", ".jpeg", ".webp", ".png"}}
PICTURES = {".jpg", ".jpeg", ".webp", ".png"}
_GLB = b"glTF"

Vec = tuple[float, float, float]


def _vec(v: tuple[float, float, float]) -> tuple[float, float, float]:
    if not all(-5000 <= x <= 5000 for x in v):
        raise ValueError("الإحداثيات بالمتر ولازم تبقى جوه 5 كيلو من نص المشروع.")
    return v


# ------------------------------------------------------------------------------------------------ data.json
class LivePart(BaseModel):
    """One box on a facade."""
    center: Vec
    size: Vec
    normal: Vec

    @field_validator("center", "size", "normal")
    @classmethod
    def _v(cls, v: tuple[float, float, float]) -> tuple[float, float, float]:
        return _vec(v)


class LiveUnit(LivePart):
    """A unit's share of its facade: the main box (the camera looks at it from there) and, when its share runs along
    a face and round a corner, all of its parts (batch M3b) — the site lights and opens them as one unit."""
    parts: list[LivePart] | None = Field(None, max_length=12)


class LiveBuilding(BaseModel):
    phase: str | None = Field(None, max_length=10)
    floors: int = Field(ge=1, le=80)
    box: tuple[Vec, Vec]


class Sun(BaseModel):
    direction: Vec


class LiveData(BaseModel):
    """data.json, as the pipeline writes it (export_rt.py)."""
    version: Literal[1]
    buildings: dict[str, LiveBuilding] = Field(min_length=1, max_length=60)
    units: dict[str, LiveUnit] = Field(max_length=5000)
    instances: dict[str, list[list[float]]] = Field(max_length=40)
    sun: Sun
    centre: Vec

    @field_validator("instances")
    @classmethod
    def _instances(cls, v: dict[str, list[list[float]]]) -> dict[str, list[list[float]]]:
        if sum(len(rows) for rows in v.values()) > 60_000:
            raise ValueError("عدد الشجر والعربيات أكبر من المسموح.")
        if any(not 5 <= len(r) <= 8 for rows in v.values() for r in rows):
            raise ValueError("كل شجرة أو عربية لازم يبقى ليها من 5 لـ 8 أرقام.")
        return v


class LivePackage(BaseModel):
    data: LiveData
    files: dict[str, bytes]                 # its path in the package → its bytes (data.json too)
    digest: str                             # 16 hex of SHA-256 over every path and file: the folder it's stored in


def read_live_package(raw: bytes) -> LivePackage:
    """Check a live-model ZIP and read it. ValidationFailed (Arabic, one line) for anything wrong."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as e:
        raise ValidationFailed("الملف ده مش ZIP سليم.") from e
    members = [m for m in zf.infolist() if not m.is_dir() and not _junk(m.filename)]
    if not members:
        raise ValidationFailed("الـ ZIP فاضي.")
    if len(members) > MAX_FILES:
        raise ValidationFailed(f"الـ ZIP فيه أكتر من {MAX_FILES} ملف.")
    if sum(m.file_size for m in members) > MAX_UNPACKED_MB * 1024 * 1024:
        raise ValidationFailed("الـ ZIP بعد فكه أكبر من المسموح.")
    names = {m: PurePosixPath(m.filename.replace("\\", "/")) for m in members}
    top = _wrapper(list(names.values()))
    files: dict[str, bytes] = {}
    for m, path in names.items():
        rel = _safe(path, top)
        if rel in files:
            raise ValidationFailed(f"الملف {rel} موجود مرتين.")
        files[rel] = zf.read(m)
    missing = [r for r in REQUIRED if r not in files]
    if missing:
        raise ValidationFailed(f"الـ ZIP ناقصه: {'، '.join(missing)}.")
    try:
        data = LiveData.model_validate(json.loads(files["data.json"].decode("utf-8")))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ValidationFailed("ملف data.json مش مقروء.") from e
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        why = str(first["msg"]).removeprefix("Value error, ")
        raise ValidationFailed(f"ملف data.json فيه غلط ({where}): {why}") from e
    for rel, blob in files.items():
        _check_file(rel, blob)
    h = hashlib.sha256()
    for rel in sorted(files):
        h.update(rel.encode())
        h.update(hashlib.sha256(files[rel]).digest())
    return LivePackage(data=data, files=files, digest=h.hexdigest()[:16])


def _junk(name: str) -> bool:
    path = PurePosixPath(name.replace("\\", "/"))
    return path.name.startswith(".") or "__MACOSX" in path.parts or path.name.lower() == "thumbs.db"


def _wrapper(paths: list[PurePosixPath]) -> str | None:
    """The one folder everything sits in when the ZIP was made from the folder itself ("daleel_live/data.json")."""
    firsts = {p.parts[0] for p in paths}
    if len(firsts) == 1 and all(len(p.parts) > 1 for p in paths):
        return firsts.pop()
    return None


def _safe(path: PurePosixPath, top: str | None) -> str:
    parts = list(path.parts[1:] if top else path.parts)
    shown = "/".join(parts)
    if path.is_absolute() or any(p in ("", ".", "..") or ":" in p for p in parts):
        raise ValidationFailed(f"اسم الملف {shown} مش مسموح.")
    folder = "/".join(parts[:-1])
    suffix = PurePosixPath(parts[-1]).suffix.lower()
    if folder not in FOLDERS:
        raise ValidationFailed(f"الملف {shown} في فولدر مش معروف: المسموح veg/ و tex/ بس.")
    if suffix not in FOLDERS[folder]:
        raise ValidationFailed(f"الملف {shown} نوعه مش من اللي الموديل بيستخدمها.")
    return shown                            # as named: the viewer asks for "veg/Sphere.glb" (URLs are case-sensitive)


def _check_file(rel: str, blob: bytes) -> None:
    suffix = PurePosixPath(rel).suffix.lower()
    if suffix == ".glb":
        if len(blob) < 20 or blob[:4] != _GLB or int.from_bytes(blob[4:8], "little") != 2:
            raise ValidationFailed(f"الملف {rel} مش glb سليم (glTF 2).")
        if int.from_bytes(blob[8:12], "little") != len(blob):
            raise ValidationFailed(f"الملف {rel} ناقص أو بايظ.")
    elif suffix in PICTURES:
        try:
            Image.open(io.BytesIO(blob)).verify()
        except (UnidentifiedImageError, OSError) as e:
            raise ValidationFailed(f"الصورة {rel} مش مقروءة.") from e
    elif suffix == ".json" and rel != "data.json":
        try:
            json.loads(blob.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise ValidationFailed(f"الملف {rel} مش JSON سليم.") from e


def folder_key(digest: str) -> str:
    return f"live/{digest}"


# ------------------------------------------------------------------------------------------------ output
class LiveModelRow(BaseModel):
    """Output: the dashboard's view of a project's live model."""
    project: str
    version: int
    updated_at: datetime
    size_mb: float
    files: int
    buildings: list[str]
    units_placed: int                       # the project's listed units it has a place for
    units_total: int                        # the project's listed units
    unknown_units: list[str]                # in data.json but not listed in the project (the first 12)
    unknown_buildings: list[str]            # in data.json but not a building of the project


class LiveOut(BaseModel):
    """On the project's page: where the viewer loads the model from."""
    version: int
    base_url: str                           # ends with "/": base_url + "data.json", base_url + "veg/car.glb" …


# ------------------------------------------------------------------------------------------------ the desk
class LiveModelDesk:
    def __init__(self, db: Database, clock: Clock, store: MediaStore) -> None:
        self._db = db
        self._clock = clock
        self._store = store

    async def info(self, project_code: str) -> LiveModelRow | None:
        async with self._db.session() as s:
            project = await _project(s, project_code)
            lm = await live_of(s, project.id)
            return await self._row(s, project, lm) if lm is not None else None

    async def upload(self, me_id: uuid.UUID, project_code: str, raw: bytes) -> LiveModelRow:
        """A new live model for the project, or the old one replaced. Checked and stored before anything changes."""
        async with self._db.session() as s:
            project = await _project(s, project_code)
            if project.market is not Market.SALE:
                raise ValidationFailed("الموديل الحي للمشاريع اللي فيها وحدات للبيع بس.")
        package = await asyncio.to_thread(read_live_package, raw)
        await asyncio.to_thread(self._store_files, package)
        manifest = {rel: len(blob) for rel, blob in sorted(package.files.items())}
        async with self._db.session() as s:
            project = await _project(s, project_code, lock=True)
            lm = await live_of(s, project.id)
            before: dict[str, object] | None = ({"version": lm.version, "folder": lm.folder}
                                                if lm is not None else None)
            if lm is None:
                lm = ProjectLiveModel(project_id=project.id, version=1, folder="", files={}, units=[], buildings=[])
                s.add(lm)
            else:
                lm.version += 1
            lm.folder = folder_key(package.digest)
            lm.files = manifest
            lm.units = sorted(package.data.units)
            lm.buildings = sorted(package.data.buildings)
            await s.flush()
            self._audit(s, me_id, "project.live_model", project.id, before,
                        {"version": lm.version, "folder": lm.folder})
            await s.commit()
            await s.refresh(lm)
            log.info("live_model.uploaded", project=project.code, version=lm.version, files=len(manifest))
            return await self._row(s, project, lm)

    async def delete(self, me_id: uuid.UUID, project_code: str) -> None:
        async with self._db.session() as s:
            project = await _project(s, project_code, lock=True)
            lm = await live_of(s, project.id)
            if lm is None:
                raise NotFound("المشروع ده مالوش موديل حي.")
            self._audit(s, me_id, "project.live_model.delete", project.id,
                        {"version": lm.version, "folder": lm.folder}, None)
            await s.delete(lm)
            await s.commit()

    def out(self, lm: ProjectLiveModel) -> LiveOut:
        return LiveOut(version=lm.version, base_url=self._store.url(lm.folder) + "/")

    # ============================================================ internals
    def _store_files(self, package: LivePackage) -> None:
        folder = folder_key(package.digest)
        for rel, blob in package.files.items():
            key = f"{folder}/{rel}"
            if PurePosixPath(rel).suffix.lower() in GZIPPED and not self._store.exists(f"{key}.gz"):
                self._store.save(f"{key}.gz", gzip.compress(blob, compresslevel=9, mtime=0))
            if not self._store.exists(key):
                self._store.save(key, blob)

    async def _row(self, s: AsyncSession, project: Project, lm: ProjectLiveModel) -> LiveModelRow:
        listed = set(await s.scalars(select(Unit.code).join(Building).join(Phase)
                                     .where(Phase.project_id == project.id, Unit.listed_at.is_not(None))))
        codes = set(await s.scalars(select(Building.code).join(Phase).where(Phase.project_id == project.id)))
        units = set(lm.units)
        return LiveModelRow(project=project.code, version=lm.version, updated_at=lm.updated_at,
                            size_mb=round(sum(lm.files.values()) / 1024 / 1024, 1), files=len(lm.files),
                            buildings=list(lm.buildings), units_placed=len(units & listed), units_total=len(listed),
                            unknown_units=sorted(units - listed)[:12],
                            unknown_buildings=sorted(set(lm.buildings) - codes))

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


async def live_of(s: AsyncSession, project_id: uuid.UUID) -> ProjectLiveModel | None:
    return await s.scalar(select(ProjectLiveModel).where(ProjectLiveModel.project_id == project_id))
