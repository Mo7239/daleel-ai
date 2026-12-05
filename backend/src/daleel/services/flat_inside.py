"""What Daleel knows about the inside of a unit (batch T1b): its layout's rooms, and the way between them.

A listed unit shows a layout (services/tours.py: the one chosen for it, or the one that fits its type, bathrooms
and finishing); the layout's plan (domain/tours.py) and its stored room facts are read here and handed to the
catalog MCP server, which gives them to the model. A unit without a layout (or with its tour switched off) has no
plan for Daleel either — the same answer the site gives.

Rooms are named by their key ("kitchen") or their Arabic name ("المطبخ"): the model may pass either.
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from daleel.core.errors import NotFound, ValidationFailed
from daleel.db.models import Unit, UnitLayout
from daleel.db.session import Database
from daleel.domain.flat_guide import FLAT_DOOR, HEAD_AR, SIDE_AR, THROUGH_AR, Side, Turn, rooms_guide, route
from daleel.domain.tours import LayoutFile
from daleel.repositories.catalog import UnitRepository
from daleel.services.tours import NOTE_AR, layout_of

_CLOSED = ConfigDict(frozen=True)


class InsideRoom(BaseModel):
    model_config = _CLOSED
    key: str                                   # "kitchen": the route tool takes it
    name_ar: str
    kind: str                                  # bedroom · bath · kitchen · reception · corridor · balcony
    room_area_m2: float                        # about (the plan's floor)
    outdoor: bool                              # a balcony / terrace
    windows: int                               # windows and glass sliders in its walls
    opens_to: tuple[str, ...]                  # the rooms its doors and arches lead to (Arabic names)
    flat_door: bool                            # the flat's own door opens into it
    private_to: str | None                     # a bathroom whose only door is in this bedroom (Arabic name)


class UnitInside(BaseModel):
    """Output: the inside of one unit."""
    model_config = _CLOSED
    unit_code: str
    layout_code: str
    layout_name_ar: str
    indoor_area_m2: float                      # the rooms' floors, indoors only (not the unit's sold area)
    bedrooms: int
    bathrooms: int
    rooms: tuple[InsideRoom, ...]
    note_ar: str                               # "التصميم والفرش للتوضيح · المساحات تقريبية"


class WalkLeg(BaseModel):
    """One leg, as a person walks it: head this way, walk this far, and the doorway is on this side."""
    model_config = _CLOSED
    head: Turn | None                          # which way to head first, from where they face; None: unknown
    head_ar: str | None                        # "امشي على طول" · "لف يمين" · "لف شمال" · "لف لورا"
    walk_m: int                                # metres to the doorway, rounded (at least 1)
    through_ar: str                            # "الباب" · "الفتحة" · "الباب الإزاز السحاب"
    door_side: Side                            # where that doorway is once they get there
    door_side_ar: str                          # "قدامك" · "على إيدك اليمين" · "على إيدك الشمال"
    into_ar: str                               # the room behind it


class UnitRoute(BaseModel):
    """Output: how to walk from one room (or the flat's door) to another."""
    model_config = _CLOSED
    unit_code: str
    from_ar: str                               # a room's name, or "باب الشقة"
    from_flat_door: bool                       # no starting room was given: the walk starts at the flat's door
    to_ar: str
    facing_known: bool                         # the first leg's turn is from where the customer looks in the tour
    already_there: bool
    legs: tuple[WalkLeg, ...]
    total_walk_m: int                          # the legs' metres added up


class InsideDesk:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def inside(self, unit_code: str) -> UnitInside:
        unit, layout = await self._layout(unit_code)
        plan = LayoutFile.model_validate(layout.plan)
        facts = {r.key: r for r in layout.rooms}
        names = {r.id: r.name_ar for r in plan.rooms}
        guide = rooms_guide(plan, {k: float(r.area_m2) for k, r in facts.items()},
                            {k: r.windows for k, r in facts.items()})
        rooms = tuple(InsideRoom(key=g.id, name_ar=g.name_ar, kind=g.kind, room_area_m2=g.area_m2, outdoor=g.outdoor,
                                 windows=g.windows, opens_to=tuple(names[x] for x in g.opens_to),
                                 flat_door=g.flat_door, private_to=names[g.private_to] if g.private_to else None)
                      for g in guide)
        return UnitInside(unit_code=unit.code, layout_code=layout.code, layout_name_ar=layout.name_ar,
                          indoor_area_m2=float(layout.area_m2), bedrooms=sum(r.kind == "bedroom" for r in rooms),
                          bathrooms=sum(r.kind == "bath" for r in rooms), rooms=rooms, note_ar=NOTE_AR)

    async def route(self, unit_code: str, to_room: str, from_room: str | None = None,
                    facing: float | None = None) -> UnitRoute:
        """`from_room` None: from the flat's own door. `facing` (0..1, the 360° u) only with a `from_room`."""
        unit, layout = await self._layout(unit_code)
        plan = LayoutFile.model_validate(layout.plan)
        names = {r.id: r.name_ar for r in plan.rooms}
        end = _room(plan, to_room)
        start = FLAT_DOOR if from_room is None else _room(plan, from_room)
        found = route(plan, start, end, facing if start != FLAT_DOOR else None)
        if found is None:
            raise ValidationFailed(f"مفيش طريق في المسقط من {names.get(start, 'باب الشقة')} لـ{names[end]}.")
        legs = tuple(WalkLeg(head=leg.head, head_ar=HEAD_AR[leg.head] if leg.head else None,
                             walk_m=max(1, round(leg.metres)), through_ar=THROUGH_AR[leg.through],
                             door_side=leg.side, door_side_ar=SIDE_AR[leg.side], into_ar=names[leg.into])
                     for leg in found.legs)
        return UnitRoute(unit_code=unit.code, from_ar=names.get(start, THROUGH_AR["entrance"]),
                         from_flat_door=start == FLAT_DOOR, to_ar=names[end],
                         facing_known=start == FLAT_DOOR or facing is not None, already_there=start == end,
                         legs=legs, total_walk_m=sum(leg.walk_m for leg in legs))

    async def _layout(self, unit_code: str) -> tuple[Unit, UnitLayout]:
        async with self._db.session() as s:
            unit = await UnitRepository(s).get_by_code(unit_code)
            if unit is None:
                raise NotFound(f"مفيش وحدة بالكود {unit_code.strip().upper()}.", unit_code=unit_code)
            layout = await layout_of(s, unit)
            if layout is None:
                raise NotFound(f"الوحدة {unit.code} لسه مالهاش مسقط عندنا.", unit_code=unit.code)
            return unit, layout


def _room(plan: LayoutFile, wanted: str) -> str:
    """A room by its key or its Arabic name (as the model may pass either)."""
    w = " ".join(wanted.split())
    for r in plan.rooms:
        if w.lower() == r.id or w == r.name_ar:
            return r.id
    known = "، ".join(f"{r.name_ar} ({r.id})" for r in plan.rooms)
    raise ValidationFailed(f"مفيش أوضة اسمها {w[:40]} في المسقط. الأوض: {known}.")

