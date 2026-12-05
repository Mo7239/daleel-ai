"""A layout's plan → its rooms' facts, the walk-to points and the plan's SVG (batch T1). No database."""
from __future__ import annotations

import io
import json
import zipfile
from typing import Any

import pytest
from PIL import Image
from pydantic import ValidationError

from daleel.core.errors import ValidationFailed
from daleel.domain.plan_svg import draw
from daleel.domain.tours import LayoutFile, pano_uv, polygon_area, room_facts
from daleel.services.tours import read_package

# a small flat: a reception (with its 360° taken in the middle), a kitchen north of it through a door, a corridor
# west of it through an arch, a balcony east of it through a slider; windows in the reception and the kitchen
FLAT: dict[str, Any] = {
    "name_ar": "شقة تجربة",
    "wall": {"exterior": 0.25, "interior": 0.12},
    "rooms": [
        {"id": "reception", "name_ar": "الريسبشن", "kind": "reception", "poly": [[4, 4], [10, 4], [10, 9], [4, 9]],
         "camera": [7, 6.5]},
        {"id": "kitchen", "name_ar": "المطبخ", "kind": "kitchen", "poly": [[4, 0], [10, 0], [10, 4], [4, 4]]},
        {"id": "corridor", "name_ar": "الطرقة", "kind": "corridor", "poly": [[2, 0], [4, 0], [4, 9], [2, 9]]},
        {"id": "balcony", "name_ar": "البلكونة", "kind": "balcony", "poly": [[10, 5], [12, 5], [12, 8], [10, 8]],
         "outdoor": True},
    ],
    "openings": [
        {"kind": "door", "wall": [[4, 4], [10, 4]], "at": 3.0, "width": 0.9, "into": "kitchen"},
        {"kind": "arch", "wall": [[4, 4], [4, 9]], "at": 2.5, "width": 1.4},
        {"kind": "slider", "wall": [[10, 4], [10, 9]], "at": 2.5, "width": 2.0},
        {"kind": "window", "wall": [[4, 9], [10, 9]], "at": 3.0, "width": 1.6, "sill": 0.9},
        {"kind": "window", "wall": [[4, 0], [10, 0]], "at": 3.0, "width": 1.2, "sill": 1.1},
        {"kind": "entrance", "wall": [[2, 9], [4, 9]], "at": 1.0, "width": 1.0, "into": "corridor"},
    ],
    "furniture": [{"kind": "sofa_l", "room": "reception", "at": [7, 7.5], "size": [3, 2]}],
}


def _layout(**changes: Any) -> LayoutFile:
    return LayoutFile.model_validate({**json.loads(json.dumps(FLAT)), **changes})


def test_the_pictures_turn_clockwise_from_east() -> None:
    cam = (5.0, 5.0, 1.5)
    assert pano_uv(cam, (8, 5, 1.5)) == (0.0, 0.5)          # east, on the horizon
    assert pano_uv(cam, (5, 8, 1.5))[0] == 0.25              # south (plan +y)
    assert pano_uv(cam, (2, 5, 1.5))[0] == 0.5               # west
    assert pano_uv(cam, (5, 2, 1.5))[0] == 0.75              # north
    assert pano_uv(cam, (5, 2, 0.0))[1] > 0.5                # below the eye → lower in the picture


def test_rooms_areas_windows_neighbours_and_walk_to_points() -> None:
    facts = {f.id: f for f in room_facts(_layout(), {"reception", "kitchen", "corridor"})}
    rec = facts["reception"]
    assert rec.area_m2 == 30 and rec.windows == 2 and rec.balcony         # the window + the slider
    assert set(rec.joins) == {"kitchen", "corridor", "balcony"}
    assert rec.camera == (7.0, 6.5, 1.5)
    to = {w.to: w for w in rec.walk_to}
    assert set(to) == {"kitchen", "corridor"}                              # the balcony has no 360°
    assert abs(to["kitchen"].u - 0.75) < 0.01 and to["kitchen"].label_ar == "المطبخ"   # the door is due north
    assert abs(to["corridor"].u - 0.5) < 0.01                               # the arch is due west
    assert facts["kitchen"].camera[:2] == (7.0, 2.0)                        # no camera given: the room's middle
    assert facts["corridor"].walk_to[0].to == "reception"
    assert facts["balcony"].outdoor and facts["balcony"].walk_to == []


def test_a_bad_plan_is_refused_in_arabic() -> None:
    bad = json.loads(json.dumps(FLAT))
    bad["rooms"][0]["poly"] = [[4, 4], [10, 5], [10, 9], [4, 9]]
    with pytest.raises(ValidationError, match="أفقي أو رأسي"):
        LayoutFile.model_validate(bad)
    with pytest.raises(ValidationError, match="مش موجودة"):
        _layout(openings=[{"kind": "door", "wall": [[4, 4], [10, 4]], "at": 3, "width": 0.9, "into": "garage"}])
    with pytest.raises(ValidationError, match="بنفس الـ id"):
        _layout(rooms=FLAT["rooms"] + [FLAT["rooms"][1]])


def test_the_plan_svg_has_a_button_per_room_and_escapes_names() -> None:
    layout = _layout(name_ar="<b>شقة</b>")
    layout.rooms[1].name_ar = 'مطبخ "مفتوح" <script>'
    plan = draw(layout)
    assert plan.svg.count('class="room"') == 4 and 'data-room="kitchen"' in plan.svg
    assert "<script>" not in plan.svg and "&lt;script&gt;" in plan.svg and "&lt;b&gt;" in plan.svg
    assert plan.origin == (1.1, -0.9) and plan.scale == 64
    assert polygon_area(FLAT["rooms"][1]["poly"]) == 24


# ------------------------------------------------------------------------------------------------ the ZIP
def _jpeg(w: int = 2048, h: int = 1024) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (w, h), (180, 170, 150)).save(out, "JPEG", quality=60)
    return out.getvalue()


def _zip(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


def test_a_layout_zip_is_read_and_checked() -> None:
    good = {"tour/layout.json": json.dumps(FLAT, ensure_ascii=False).encode(), "tour/reception.jpg": _jpeg(),
            "tour/kitchen.JPG": _jpeg(), "tour/corridor.jpg": _jpeg(), "__MACOSX/._x": b"junk"}
    package = read_package(_zip(good))
    assert set(package.panos) == {"reception", "kitchen", "corridor"}       # the balcony needs none
    with pytest.raises(ValidationFailed, match="ناقص صورة 360 لـ: الطرقة"):
        read_package(_zip({k: v for k, v in good.items() if "corridor" not in k}))
    with pytest.raises(ValidationFailed, match="العرض ضعف الطول"):
        read_package(_zip({**good, "tour/kitchen.JPG": _jpeg(2048, 2048)}))
    with pytest.raises(ValidationFailed, match=r"layout\.json"):
        read_package(_zip({k: v for k, v in good.items() if not k.endswith(".json")}))
    with pytest.raises(ValidationFailed, match="مش ZIP"):
        read_package(b"not a zip at all")
    broken = {**good, "tour/layout.json": json.dumps({**FLAT, "rooms": []}).encode()}
    with pytest.raises(ValidationFailed, match=r"layout\.json فيه غلط"):
        read_package(_zip(broken))
