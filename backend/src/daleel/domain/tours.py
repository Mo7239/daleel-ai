"""A unit layout ("نموذج", batch T1): the plan of a flat in metres and what the 3D tour is made of.

The file the 3D pipeline writes (layout.json, inside the ZIP the team uploads) is read here — never trusted:

    rooms       id, Arabic name, kind, the floor polygon (metres, x right, y down, walls along x or y), optionally
                where the 360° camera stood ("camera": [x, y] or [x, y, z]; else the room's label point, 1.5 m up)
                and "outdoor" for a balcony (no 360°)
    openings    doors, arches, sliders, windows and the flat's entrance, each cut into one wall line
    furniture   symbols for the 2D plan only
    wall        the exterior and interior wall thicknesses

From it come the rooms' areas, which rooms a door joins, the windows of each room (what Daleel tells a customer)
and the walk-to points of the tour: for each doorway between two rooms that both have a 360°, where that doorway
sits in the picture (u, v ∈ [0, 1)).

The 360° pictures are equirectangular, 2:1, as the pipeline renders them (Blender, the camera turned 90°/0/90°):
across the picture the view turns clockwise — u = 0 (and 1) looks east (plan +x), u = 0.25 south (plan +y),
u = 0.5 west, u = 0.75 north; v = 0 is straight up, 0.5 the horizon.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import pairwise
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

EPS = 1e-6
CAMERA_Z = 1.5                       # eye height of the 360° cameras (metres)
DOOR_Z = 1.05                        # a walk-to point sits about at a door's handle height

RoomKind = Literal["bedroom", "bath", "kitchen", "reception", "corridor", "balcony"]
OpeningKind = Literal["door", "window", "arch", "slider", "entrance"]
WALKABLE: frozenset[str] = frozenset({"door", "arch", "slider"})
GLAZED: frozenset[str] = frozenset({"window", "slider"})


# ------------------------------------------------------------------------------------------------ the file
class RoomIn(BaseModel):
    id: str = Field(min_length=1, max_length=30, pattern=r"^[a-z][a-z0-9_]*$")
    name_ar: str = Field(min_length=2, max_length=40)
    kind: RoomKind
    poly: list[tuple[float, float]] = Field(min_length=3, max_length=40)
    label_at: tuple[float, float] | None = None
    camera: tuple[float, float] | tuple[float, float, float] | None = None
    outdoor: bool = False

    @field_validator("poly")
    @classmethod
    def _square_walls(cls, v: list[tuple[float, float]]) -> list[tuple[float, float]]:
        for (x1, y1), (x2, y2) in edges(v):
            if abs(x1 - x2) > EPS and abs(y1 - y2) > EPS:
                raise ValueError("حيطان الأوضة لازم تكون أفقي أو رأسي بس.")
        if polygon_area(v) < 0.5:
            raise ValueError("مساحة الأوضة صغيرة أوي.")
        return v


class OpeningIn(BaseModel):
    kind: OpeningKind
    wall: tuple[tuple[float, float], tuple[float, float]]
    at: float = Field(ge=0)
    width: float = Field(gt=0.2, le=6)
    into: str | None = None
    sill: float | None = Field(None, ge=0, le=2.5)


class FurnitureIn(BaseModel):
    kind: str = Field(max_length=30)
    room: str = Field(max_length=30)
    at: tuple[float, float]
    size: tuple[float, float]
    rot: int = 0


class WallIn(BaseModel):
    exterior: float = Field(0.25, gt=0.05, le=0.6)
    interior: float = Field(0.12, gt=0.05, le=0.4)


class LayoutFile(BaseModel):
    """layout.json, as the pipeline writes it."""
    name_ar: str = Field(min_length=2, max_length=80)
    code: str | None = Field(None, max_length=10)
    wall: WallIn = WallIn()
    rooms: list[RoomIn] = Field(min_length=1, max_length=30)
    openings: list[OpeningIn] = Field(default_factory=list, max_length=120)
    furniture: list[FurnitureIn] = Field(default_factory=list, max_length=300)

    @model_validator(mode="after")
    def _consistent(self) -> LayoutFile:
        ids = [r.id for r in self.rooms]
        if len(set(ids)) != len(ids):
            raise ValueError("فيه أوضتين بنفس الـ id في الملف.")
        for o in self.openings:
            (x1, y1), (x2, y2) = o.wall
            if abs(x1 - x2) > EPS and abs(y1 - y2) > EPS:
                raise ValueError("كل فتحة لازم تكون في حيطة أفقي أو رأسي.")
            if o.at > math.hypot(x2 - x1, y2 - y1) + EPS:
                raise ValueError("فيه فتحة مكانها برا الحيطة بتاعتها.")
            if o.into is not None and o.into not in ids:
                raise ValueError(f"الباب بيفتح على أوضة مش موجودة ({o.into}).")
        known = set(ids)
        if any(f.room not in known for f in self.furniture):
            raise ValueError("فيه قطعة عفش في أوضة مش موجودة.")
        return self


# ------------------------------------------------------------------------------------------------ geometry
def edges(poly: list[tuple[float, float]] | list[list[float]]) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    pts = [(float(p[0]), float(p[1])) for p in poly]
    return [(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]


def polygon_area(poly: list[tuple[float, float]] | list[list[float]]) -> float:
    s = 0.0
    for (x1, y1), (x2, y2) in edges(poly):
        s += x1 * y2 - x2 * y1
    return abs(s) / 2


def inside(p: tuple[float, float], poly: list[tuple[float, float]]) -> bool:
    x, y = p
    hit = False
    for (x1, y1), (x2, y2) in edges(poly):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def label_point(poly: list[tuple[float, float]]) -> tuple[float, float]:
    """The bounding box's centre, or (an L shape) the inside point nearest to it."""
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    if inside((cx, cy), poly):
        return cx, cy
    grid = [(min(xs) + (max(xs) - min(xs)) * i / 10, min(ys) + (max(ys) - min(ys)) * j / 10)
            for i in range(1, 10) for j in range(1, 10)]
    return min((p for p in grid if inside(p, poly)), key=lambda p: abs(p[0] - cx) + abs(p[1] - cy))


def _line_key(a: tuple[float, float], b: tuple[float, float]) -> tuple[str, float]:
    return ("h", round(a[1], 4)) if abs(a[1] - b[1]) < EPS else ("v", round(a[0], 4))


def _span(a: tuple[float, float], b: tuple[float, float], axis: str) -> tuple[float, float]:
    lo, hi = (a[0], b[0]) if axis == "h" else (a[1], b[1])
    return (min(lo, hi), max(lo, hi))


def opening_span(o: OpeningIn) -> tuple[str, float, float, float]:
    """(axis "h"/"v", the line's position, from, to) along the wall line."""
    (x1, y1), (x2, y2) = o.wall
    axis, pos = _line_key((x1, y1), (x2, y2))
    start, end = (x1, x2) if axis == "h" else (y1, y2)
    centre = start + (1 if end >= start else -1) * o.at
    return axis, pos, centre - o.width / 2, centre + o.width / 2


def opening_centre(o: OpeningIn) -> tuple[float, float]:
    axis, pos, lo, hi = opening_span(o)
    mid = (lo + hi) / 2
    return (mid, pos) if axis == "h" else (pos, mid)


@dataclass
class Piece:
    """A straight run of wall between two points, with the rooms on its sides and the opening cut there."""
    a: tuple[float, float]
    b: tuple[float, float]
    rooms: list[str]
    exterior: bool
    railing: bool = False
    opening: OpeningIn | None = None


def pieces(layout: LayoutFile) -> list[Piece]:
    """Every wall run, split at room corners and openings (the plan draws these)."""
    by_id = {r.id: r for r in layout.rooms}
    lines: dict[tuple[str, float], list[tuple[float, float, str]]] = {}
    for r in layout.rooms:
        for a, b in edges(r.poly):
            key = _line_key(a, b)
            lo, hi = _span(a, b, key[0])
            lines.setdefault(key, []).append((lo, hi, r.id))
    cuts: dict[tuple[str, float], list[tuple[float, float, OpeningIn]]] = {}
    for o in layout.openings:
        axis, pos, lo, hi = opening_span(o)
        cuts.setdefault((axis, round(pos, 4)), []).append((lo, hi, o))
    out: list[Piece] = []
    for (axis, pos), spans in lines.items():
        stops = sorted({v for lo, hi, _ in spans for v in (lo, hi)} |
                       {v for lo, hi, _ in cuts.get((axis, pos), []) for v in (lo, hi)})
        for lo, hi in pairwise(stops):
            if hi - lo < EPS:
                continue
            mid = (lo + hi) / 2
            owners = [rid for s, e, rid in spans if s - EPS <= mid <= e + EPS]
            if not owners:
                continue
            indoor = [rid for rid in owners if not by_id[rid].outdoor]
            railing, exterior = (True, True) if not indoor else (False, len(indoor) == 1)
            opening = next((o for s, e, o in cuts.get((axis, pos), []) if s - EPS <= mid <= e + EPS), None)
            a = (lo, pos) if axis == "h" else (pos, lo)
            b = (hi, pos) if axis == "h" else (pos, hi)
            out.append(Piece(a, b, owners, exterior, railing, opening))
    return out


def sides(layout: LayoutFile, o: OpeningIn) -> list[str]:
    """The rooms whose wall the opening is cut into (one: an outside wall; two: a door between rooms)."""
    axis, pos, lo, hi = opening_span(o)
    mid = (lo + hi) / 2
    out = []
    for r in layout.rooms:
        for a, b in edges(r.poly):
            key = _line_key(a, b)
            if key == (axis, round(pos, 4)):
                s, e = _span(a, b, axis)
                if s - EPS <= mid <= e + EPS:
                    out.append(r.id)
                    break
    return out


# ------------------------------------------------------------------------------------------------ the tour
@dataclass(frozen=True)
class WalkTo:
    """A walk-to point in a room's 360°: the room behind the doorway, where the doorway is in the picture."""
    to: str
    label_ar: str
    u: float
    v: float


@dataclass
class RoomFacts:
    id: str
    name_ar: str
    kind: str
    area_m2: Decimal
    outdoor: bool
    camera: tuple[float, float, float]
    windows: int                                     # windows + sliders in its walls
    balcony: bool                                    # a door / slider onto the balcony
    joins: list[str] = field(default_factory=list)   # rooms a door or arch leads to
    walk_to: list[WalkTo] = field(default_factory=list)


def pano_uv(camera: tuple[float, float, float], point: tuple[float, float, float]) -> tuple[float, float]:
    """Where a plan point (x, y, z) shows in a 360° taken at `camera` (see the module's convention)."""
    dx, dy, dz = point[0] - camera[0], -(point[1] - camera[1]), point[2] - camera[2]
    azimuth = math.atan2(dy, dx)                                 # 0 = east, counter-clockwise
    elevation = math.atan2(dz, math.hypot(dx, dy))
    u = (-azimuth / (2 * math.pi)) % 1.0
    v = 0.5 - elevation / math.pi
    return round(u, 4), round(v, 4)


def room_facts(layout: LayoutFile, with_pano: set[str]) -> list[RoomFacts]:
    """Every room's area, windows, neighbours and — for rooms with a 360° — its walk-to points (one per neighbour
    that has a 360°: the doorway nearest the camera)."""
    by_id = {r.id: r for r in layout.rooms}
    facts: dict[str, RoomFacts] = {}
    for r in layout.rooms:
        if r.camera is not None:
            cam = (r.camera[0], r.camera[1], r.camera[2] if len(r.camera) == 3 else CAMERA_Z)
        else:
            lx, ly = r.label_at or label_point(r.poly)
            cam = (lx, ly, CAMERA_Z)
        facts[r.id] = RoomFacts(id=r.id, name_ar=r.name_ar, kind=r.kind,
                                area_m2=Decimal(str(round(polygon_area(r.poly), 1))), outdoor=r.outdoor,
                                camera=(round(cam[0], 3), round(cam[1], 3), round(cam[2], 3)), windows=0,
                                balcony=False)
    nearest: dict[tuple[str, str], tuple[float, WalkTo]] = {}
    for o in layout.openings:
        owners = sides(layout, o)
        if o.kind in GLAZED:
            for rid in owners:
                facts[rid].windows += 1
        if len(owners) != 2:
            continue
        a, b = owners
        if o.kind not in WALKABLE:
            continue
        for x, y in ((a, b), (b, a)):
            if by_id[y].outdoor:
                facts[x].balcony = True
            if y not in facts[x].joins:
                facts[x].joins.append(y)
        cx, cy = opening_centre(o)
        for here, there in ((a, b), (b, a)):
            if here not in with_pano or there not in with_pano:
                continue
            cam = facts[here].camera
            dist = math.hypot(cx - cam[0], cy - cam[1])
            u, v = pano_uv(cam, (cx, cy, DOOR_Z))
            point = WalkTo(to=there, label_ar=facts[there].name_ar, u=u, v=v)
            if (here, there) not in nearest or dist < nearest[(here, there)][0]:
                nearest[(here, there)] = (dist, point)
    for (here, _), (_, point) in sorted(nearest.items(), key=lambda kv: (kv[0][0], kv[1][1].u)):
        facts[here].walk_to.append(point)
    return [facts[r.id] for r in layout.rooms]
