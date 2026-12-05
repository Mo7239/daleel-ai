"""Inside a flat (batch T1b): the rooms as Daleel tells them, and the walk from room to room the way a person walks
it — which way to head, then on which side the doorway is (a door up a corridor is on the side you pass it).

The test flat (tests/unit/domain/test_tours.py): a corridor down the west side (the flat's door at its bottom), the
reception east of it through an arch, the kitchen north of the reception through a door, a balcony east of the
reception through a slider. Plan axes: x right (east), y down (south).
"""
from __future__ import annotations

import pytest

from daleel.domain.flat_guide import FLAT_DOOR, rooms_guide, route, turn_of, walk_to
from tests.unit.domain.test_tours import _layout


def test_the_rooms_with_what_they_open_to_and_the_flats_door() -> None:
    guide = {g.id: g for g in rooms_guide(_layout(), {"reception": 30.0}, {"reception": 2})}
    rec = guide["reception"]
    assert rec.opens_to == ("kitchen", "corridor", "balcony") and rec.area_m2 == 30.0 and rec.windows == 2
    assert guide["kitchen"].opens_to == ("reception",)                       # its only door is the reception's
    assert guide["corridor"].flat_door and not rec.flat_door
    assert all(g.private_to is None for g in guide.values())


def test_a_bathroom_whose_only_door_is_in_a_bedroom_is_that_bedrooms() -> None:
    flat = _layout(rooms=[
        {"id": "master", "name_ar": "الماستر", "kind": "bedroom", "poly": [[0, 0], [4, 0], [4, 4], [0, 4]]},
        {"id": "en_suite", "name_ar": "حمام الماستر", "kind": "bath", "poly": [[4, 0], [6, 0], [6, 4], [4, 4]]},
    ], openings=[{"kind": "door", "wall": [[4, 0], [4, 4]], "at": 2.0, "width": 0.8}], furniture=[])
    guide = {g.id: g for g in rooms_guide(flat, {}, {})}
    assert guide["en_suite"].private_to == "master" and guide["master"].private_to is None


@pytest.mark.parametrize(("heading", "towards", "turn"), [
    ((1, 0), (1, 0.3), "ahead"),
    ((1, 0), (0, 1), "right"),               # facing east, south is on the right (y grows down)
    ((1, 0), (0, -1), "left"),
    ((1, 0), (-1, 0.1), "behind"),
    ((-1, 0), (0, -1), "right"),             # facing west, north is on the right
])
def test_which_way_a_point_is(heading: tuple[float, float], towards: tuple[float, float], turn: str) -> None:
    assert turn_of(heading, towards) == turn


def test_from_the_flats_door_to_the_kitchen() -> None:
    r = route(_layout(), FLAT_DOOR, "kitchen")
    assert r is not None
    assert [(leg.through, leg.into, leg.head, leg.side) for leg in r.legs] == [
        ("arch", "reception", "ahead", "right"),  # in at the door facing north: up the corridor, the arch on the right
        ("door", "kitchen", "ahead", "left"),     # through it facing east: across the reception, the door on the left
    ]
    assert [round(leg.metres, 1) for leg in r.legs] == [2.7, 3.9]


def test_a_door_up_a_corridor_is_on_the_side_you_pass_it() -> None:
    """Entering a corridor going west, a door 3 m up its far (west) wall looks ahead-right from the doorway — but you
    turn right, walk up the corridor, and pass it on your LEFT. That is how it is said."""
    assert walk_to((-1.0, 0.0), (6.2, 6.4), (4.8, 3.4), (-1.0, 0.0)) == ("right", "left")
    assert walk_to((-1.0, 0.0), (6.2, 6.4), (6.2, 3.0), (1.0, 0.0)) == ("right", "right")   # on the near wall
    assert walk_to((-1.0, 0.0), (6.2, 6.4), (4.8, 5.3), (-1.0, 0.0)) == ("right", "ahead")  # close: just across
    assert walk_to(None, (6.2, 6.4), (4.8, 3.4), (-1.0, 0.0)) == (None, "left")             # no heading yet


@pytest.mark.parametrize(("facing", "head"), [(0.75, "ahead"), (0.25, "behind"), (0.0, "left"), (0.5, "right")])
def test_from_where_the_customer_looks_in_the_tour(facing: float, head: str) -> None:
    r = route(_layout(), "reception", "kitchen", facing)              # the kitchen door is north of the camera
    assert r is not None and [(leg.head, leg.side) for leg in r.legs] == [(head, "ahead")]


def test_without_a_heading_the_first_leg_has_no_head_then_each_doorway_gives_one() -> None:
    r = route(_layout(), "kitchen", "balcony")
    assert r is not None
    assert [(leg.into, leg.head, leg.side) for leg in r.legs] == [("reception", None, "ahead"),
                                                                  ("balcony", "left", "ahead")]   # facing south


def test_no_walk_to_the_same_room_and_none_to_an_unknown_one() -> None:
    same = route(_layout(), "kitchen", "kitchen")
    assert same is not None and same.legs == ()
    assert route(_layout(), "kitchen", "garage") is None
    cut = _layout(openings=[o for o in _layout().model_dump()["openings"] if o["kind"] != "door"])
    assert route(cut, "reception", "kitchen") is None                  # no door into the kitchen: no way there
