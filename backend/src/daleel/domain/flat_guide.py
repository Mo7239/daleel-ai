"""Inside a flat (batch T1b): its rooms as Daleel tells them, and the way from one room to another.

Both come from the layout's checked plan (domain/tours.py: metres, x right, y down). Nothing here is said to the
customer as is: the catalog MCP server hands these facts to the model, which words them.

    the rooms   each room's area, windows, which rooms its doors and arches open to, whether the flat's own door
                opens into it, and — for a bathroom whose only door is in one bedroom — that it is that bedroom's.
    a route     the shortest walk (metres, door to door) from a room — or from the flat's door — to another, as
                legs, each told the way a person walks it: first which way to head (`head`: on, or turn right /
                left / back — from where you face), then where the doorway is when you get there (`side`). A door
                in the wall in front of you is "قدامك"; a door further along a side wall — a corridor's — is
                reached by turning to walk along that wall, and is then on your right or left. (Seen from where
                you stand at the start, a door up a corridor on its far wall looks "ahead-right"; walking up the
                corridor it is on your LEFT — that is what people say, so that is what is computed.)
                `head` needs a heading: in the 3D tour it is where the customer looks (`facing`, the 360° u:
                0 east, 0.25 south); after each doorway it is the way you walk through it. Without one, the first
                leg has no `head`. Left and right follow the plan as drawn: y grows down, so turning clockwise on
                the plan is turning right — the same in the tour, whose pictures share the plan's axes.

The plan has no real compass (its "east" is the drawing's), so no direction is ever said as north or south.
"""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass
from typing import Literal

from daleel.domain.tours import WALKABLE, LayoutFile, inside, label_point, opening_centre, opening_span, sides

Turn = Literal["ahead", "right", "left", "behind"]
Side = Literal["ahead", "right", "left"]
HEAD_AR: dict[Turn, str] = {"ahead": "امشي على طول", "right": "لف يمين", "left": "لف شمال", "behind": "لف لورا"}
SIDE_AR: dict[Side, str] = {"ahead": "قدامك", "right": "على إيدك اليمين", "left": "على إيدك الشمال"}
THROUGH_AR = {"door": "الباب", "arch": "الفتحة", "slider": "الباب الإزاز السحاب", "entrance": "باب الشقة"}
AHEAD_DEG = 35.0                     # within ±35° of the heading: "قدامك"
BEHIND_DEG = 145.0                   # beyond ±145°: "وراك"
FLAT_DOOR = "entrance"               # a route's start at the flat's own door
_STEP = 0.05                         # metres: a point just inside a room, to tell which side of a door is which
ALONG_M = 1.5                        # a door this far along a wall (and further along than away) is walked to
                                     # along that wall: you turn to walk beside it, and it is then on one side

Point = tuple[float, float]


@dataclass(frozen=True, slots=True)
class Doorway:
    """A walkable opening between two rooms (a door, an arch, a slider)."""
    kind: str
    rooms: tuple[str, str]
    at: Point
    axis: str                        # its wall: "h" (along x) or "v" (along y) — you walk through it across that


@dataclass(frozen=True, slots=True)
class RoomGuide:
    id: str
    name_ar: str
    kind: str
    area_m2: float
    outdoor: bool
    windows: int
    opens_to: tuple[str, ...]        # room ids, in the plan's order
    flat_door: bool                  # the flat's own door opens into it
    private_to: str | None           # a bathroom only reachable from this bedroom (its en-suite)


@dataclass(frozen=True, slots=True)
class Leg:
    """Head `head` from where you face, walk `metres`, and the doorway `through` into `into` is on `side`."""
    through: str                     # "door", "arch", "slider"
    into: str
    metres: float
    head: Turn | None                # None: no heading yet (the first leg, outside the tour)
    side: Side                       # where the doorway is once you are there


@dataclass(frozen=True, slots=True)
class Route:
    start: str                       # a room id, or FLAT_DOOR
    end: str
    legs: tuple[Leg, ...]

    @property
    def metres(self) -> float:
        return sum(leg.metres for leg in self.legs)


# ------------------------------------------------------------------------------------------------ the plan
def doorways(layout: LayoutFile) -> list[Doorway]:
    out = []
    for o in layout.openings:
        owners = sides(layout, o)
        if o.kind in WALKABLE and len(owners) == 2:
            out.append(Doorway(o.kind, (owners[0], owners[1]), opening_centre(o), opening_span(o)[0]))
    return out


def flat_door(layout: LayoutFile) -> tuple[str, Point, str] | None:
    """The room the flat's own door opens into, where that door is, and its wall's axis."""
    for o in layout.openings:
        if o.kind == "entrance":
            owners = sides(layout, o)
            if owners:
                return (o.into if o.into in owners else owners[0]), opening_centre(o), opening_span(o)[0]
    return None


def camera_of(layout: LayoutFile, room: str) -> Point:
    r = next(x for x in layout.rooms if x.id == room)
    if r.camera is not None:
        return float(r.camera[0]), float(r.camera[1])
    return r.label_at or label_point(r.poly)


def rooms_guide(layout: LayoutFile, areas: dict[str, float], windows: dict[str, int]) -> list[RoomGuide]:
    """Every room as Daleel tells it (`areas` and `windows` come from the stored room facts)."""
    joins: dict[str, list[str]] = {r.id: [] for r in layout.rooms}
    for d in doorways(layout):
        a, b = d.rooms
        if b not in joins[a]:
            joins[a].append(b)
        if a not in joins[b]:
            joins[b].append(a)
    order = {r.id: i for i, r in enumerate(layout.rooms)}
    door = flat_door(layout)
    kinds = {r.id: r.kind for r in layout.rooms}
    out = []
    for r in layout.rooms:
        near = tuple(sorted(joins[r.id], key=order.__getitem__))
        private = near[0] if r.kind == "bath" and len(near) == 1 and kinds[near[0]] == "bedroom" else None
        out.append(RoomGuide(id=r.id, name_ar=r.name_ar, kind=r.kind, area_m2=areas.get(r.id, 0.0), outdoor=r.outdoor,
                             windows=windows.get(r.id, 0), opens_to=near,
                             flat_door=door is not None and door[0] == r.id, private_to=private))
    return out


# ------------------------------------------------------------------------------------------------ a route
def heading_of(facing: float) -> Point:
    """The plan direction a 360° view looks along (u turns: 0 east, 0.25 south)."""
    a = facing * 2 * math.pi
    return math.cos(a), math.sin(a)


def turn_of(heading: Point, towards: Point) -> Turn:
    """Which way `towards` is for someone facing `heading` (plan axes: y down, so clockwise = right)."""
    cross = heading[0] * towards[1] - heading[1] * towards[0]
    dot = heading[0] * towards[0] + heading[1] * towards[1]
    deg = math.degrees(math.atan2(cross, dot))
    if abs(deg) <= AHEAD_DEG:
        return "ahead"
    if abs(deg) >= BEHIND_DEG:
        return "behind"
    return "right" if deg > 0 else "left"


def _into(layout: LayoutFile, at: Point, room: str, axis: str) -> Point:
    """The way you face just after walking through the doorway at `at` into `room`: across its wall (`axis`: "h"
    a wall along x, crossed along y; "v" the other way). Only across: a point along the wall may sit on the
    room's own edge and look "inside"."""
    poly = next(r.poly for r in layout.rooms if r.id == room)
    steps = ((0.0, 1.0), (0.0, -1.0)) if axis == "h" else ((1.0, 0.0), (-1.0, 0.0))
    for dx, dy in steps:
        if inside((at[0] + dx * _STEP, at[1] + dy * _STEP), poly):
            return dx, dy
    return 0.0, 0.0


def route(layout: LayoutFile, start: str, end: str, facing: float | None = None) -> Route | None:
    """The shortest walk from room `start` (or FLAT_DOOR) to room `end`, door to door. None: no way there.
    `facing` (the 360° u the customer looks at) only makes sense standing in `start`'s 360°."""
    ids = {r.id for r in layout.rooms}
    if end not in ids or (start != FLAT_DOOR and start not in ids):
        return None
    heading: Point | None
    if start == FLAT_DOOR:
        door = flat_door(layout)
        if door is None:
            return None
        here, origin, axis = door
        heading = _into(layout, origin, here, axis)
    else:
        here, origin = start, camera_of(layout, start)
        heading = heading_of(facing) if facing is not None else None
    if here == end:
        return Route(start, end, ())
    ways = doorways(layout)
    # Dijkstra over (room, point): from a point in a room to each of its doorways, arriving in the next room
    best: dict[tuple[str, Point], float] = {(here, origin): 0.0}
    back: dict[tuple[str, Point], tuple[tuple[str, Point], Doorway]] = {}
    queue: list[tuple[float, str, Point]] = [(0.0, here, origin)]
    goal: tuple[str, Point] | None = None
    while queue:
        cost, room, at = heapq.heappop(queue)
        if cost > best.get((room, at), math.inf):
            continue
        if room == end:
            goal = (room, at)
            break
        for d in ways:
            if room not in d.rooms:
                continue
            nxt = d.rooms[1] if d.rooms[0] == room else d.rooms[0]
            step = math.dist(at, d.at)
            if cost + step < best.get((nxt, d.at), math.inf):
                best[(nxt, d.at)] = cost + step
                back[(nxt, d.at)] = ((room, at), d)
                heapq.heappush(queue, (cost + step, nxt, d.at))
    if goal is None:
        return None
    hops: list[tuple[Point, Doorway, str]] = []            # (from point, doorway, into room), start → end
    node = goal
    while node in back:
        prev, d = back[node]
        hops.append((prev[1], d, node[0]))
        node = prev
    hops.reverse()
    legs = []
    for at, d, into in hops:
        through = _into(layout, d.at, into, d.axis)
        head, side = walk_to(heading, at, d.at, through)
        legs.append(Leg(through=d.kind, into=into, metres=math.dist(at, d.at), head=head, side=side))
        heading = through
    return Route(start, end, tuple(legs))


def walk_to(heading: Point | None, at: Point, door: Point, through: Point) -> tuple[Turn | None, Side]:
    """From `at`, facing `heading` (None: unknown), to a doorway at `door` whose way through is `through` (a unit
    vector across its wall). Output: which way to head first, and where the doorway is once you get there."""
    w = (door[0] - at[0], door[1] - at[1])
    if math.hypot(*w) < 0.3:                                       # you are at it already
        return ("ahead" if heading else None), "ahead"
    across = abs(w[0] * through[0] + w[1] * through[1])            # how far away from the door's wall
    along_v = (w[0] - (w[0] * through[0] + w[1] * through[1]) * through[0],
               w[1] - (w[0] * through[0] + w[1] * through[1]) * through[1])
    along = math.hypot(*along_v)                                   # how far along it
    if along >= ALONG_M and along > across:
        t = (along_v[0] / along, along_v[1] / along)               # walk beside the wall, the door on one side
        side = turn_of(t, through)
        return (turn_of(heading, t) if heading else None), ("ahead" if side == "behind" else side)
    head = turn_of(heading, w) if heading else None
    return head, "ahead"

