"""The projects on the site and a project's 3D model over HTTP (batch M1): "المشاريع" counts every listed unit by
status; a project's page lists them all (a price only for an available one); the admin uploads the model's ZIP (checked
before anything is stored), replaces it and deletes it; the page draws only the project's own units; a unit sold this
minute is sold on the model this minute; the unit's page links to the model. Real MySQL."""
from __future__ import annotations

import io
import json
import zipfile
from collections.abc import AsyncIterator
from typing import Any

import pytest
from PIL import Image
from sqlalchemy import delete, select, update

from daleel.db.models import Building, Phase, Project, ProjectMasterplan, Unit
from daleel.domain.enums import UnitStatus
from tests.integration.api.test_bookings_api import Api
from tests.integration.api.test_customers_desk_api import rep

STAFF = "/api/v1/staff/projects"
SITE = "/api/v1/projects"
FRAMES = 12


@pytest.fixture
async def tidy(api: Api) -> AsyncIterator[None]:
    """No model afterwards, every unit's status as it was."""
    async with api.db.session() as s:
        before = {u.id: u.status for u in await s.scalars(select(Unit))}
    yield
    async with api.db.session() as s:
        await s.execute(delete(ProjectMasterplan))
        for uid, st in before.items():
            await s.execute(update(Unit).where(Unit.id == uid).values(status=st))
        await s.commit()


async def _listed(api: Api) -> list[Unit]:
    async with api.db.session() as s:
        return list(await s.scalars(select(Unit).join(Building).join(Phase).join(Project)
                                    .where(Project.code == "DALEEL", Unit.listed_at.is_not(None))
                                    .order_by(Unit.code)))


def _plan(units: dict[str, str], frames: int = FRAMES) -> dict[str, Any]:
    poly = [[0.1, 0.1], [0.3, 0.1], [0.3, 0.5], [0.1, 0.5]]
    return {
        "version": 1, "frames": frames, "aspect": 1.7778,
        "buildings": {"A": {"phase": "P1", "label_ar": "عمارة A"}, "T": {"phase": "P3", "label_ar": "التاون هاوس"}},
        "shapes": {str(f): [{"id": "A", "unit": None, "polys": [poly], "top": [0.2, 0.08]}]
                   for f in range(1, frames + 1)},
        "units": {code: {"building": b, "at": {"1": [0.2, 0.3], "2": [0.21, 0.3]}, "best": 1}
                  for code, b in units.items()},
    }


def _zip(plan: dict[str, Any] | None, frames: int = FRAMES, size: tuple[int, int] = (960, 540),
         odd: int | None = None) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        if plan is not None:
            z.writestr("masterplan.json", json.dumps(plan, ensure_ascii=False))
        for i in range(1, frames + 1):
            pic = io.BytesIO()
            Image.new("RGB", (640, 360) if i == odd else size, (120 + i, 140, 160)).save(pic, "JPEG", quality=60)
            z.writestr(f"exterior/frame_{i:04d}.jpg", pic.getvalue())
    return out.getvalue()


def _post(api: Api, headers: dict[str, str], data: bytes) -> Any:
    return api.http.post(f"{STAFF}/DALEEL/masterplan", headers=headers,
                         files={"file": ("daleel.zip", data, "application/zip")})


async def test_the_projects_and_a_projects_page_count_every_listed_unit(api: Api, tidy: None) -> None:
    units = await _listed(api)
    cards = (await api.http.get(SITE)).json()                                # anyone: no sign-in
    card = next(c for c in cards if c["code"] == "DALEEL")
    assert card["counts"] == {"available": sum(u.status is UnitStatus.AVAILABLE for u in units),
                              "reserved": sum(u.status is UnitStatus.RESERVED for u in units),
                              "sold": sum(u.status is UnitStatus.SOLD for u in units), "total": len(units)}
    assert card["has_model"] is False and card["cover_url"] is None and card["turn"] == []
    assert all(c["code"] not in ("RH", "RM") for c in cards)                  # rentals and lands have their pages
    cheapest = (await api.http.get("/api/v1/units", params={"project": "DALEEL", "sort": "price_asc"})).json()
    assert card["price_from"] == cheapest["items"][0]["price_egp"]

    page = (await api.http.get(f"{SITE}/daleel")).json()                     # any case
    assert page["model"] is None and len(page["units"]) == len(units)
    assert sum(b["counts"]["total"] for b in page["buildings"]) == len(units)
    sold = next(u for u in page["units"] if u["status"] == "sold")
    assert sold["price_egp"] is None and sold["status_ar"] == "اتباعت"
    assert any(u["price_egp"] for u in page["units"] if u["status"] == "available")
    assert (await api.http.get(f"{SITE}/NOPE")).status_code == 404
    assert (await api.http.get(f"{SITE}/RH")).status_code == 404               # not a project for sale


async def test_the_admin_uploads_the_model_and_the_page_draws_its_own_units(api: Api, tidy: None) -> None:
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    _, nour = await rep(api, "نور حسن", "01011111111")
    first, second = (await _listed(api))[:2]
    plan = _plan({first.code: "A", second.code: "A", "Z-999": "A"})

    assert (await _post(api, nour, _zip(plan))).status_code == 403            # admins only
    assert (await api.http.get(f"{STAFF}/DALEEL/masterplan", headers=admin)).json() is None
    cases = [
        (_zip(None), "مفيهوش masterplan.json"),
        (_zip(plan, frames=FRAMES - 1), f"المطلوب {FRAMES} فريم"),
        (_zip(plan, odd=5), "الفريم رقم 5 مقاسه 640×360"),
        (_zip({**plan, "aspect": 1.3333}), "مقاس الفريمات مش زي"),
        (_zip({**plan, "shapes": {"99": []}}), "فريمات مش موجودة"),
        (b"not a zip", "مش ZIP سليم"),
    ]
    for data, words in cases:
        bad = await _post(api, admin, data)
        assert bad.status_code == 422 and words in bad.json()["error"]["message_ar"], bad.text
    assert (await api.http.get(f"{STAFF}/DALEEL/masterplan", headers=admin)).json() is None   # nothing kept

    r = await _post(api, admin, _zip(plan))
    assert r.status_code == 201, r.text
    row = r.json()
    assert (row["frames"], row["version"], row["units_placed"], row["unknown_units"]) == (FRAMES, 1, 2, ["Z-999"])
    assert row["buildings"] == ["A", "T"] and row["cover_url"].startswith("/media/masterplan/")

    page = (await api.http.get(f"{SITE}/DALEEL")).json()
    model = page["model"]
    assert len(model["frames"]) == FRAMES and model["aspect"] == 1.7778
    assert model["frames"][0]["lg"].endswith(".webp") and model["frames"][0]["sm"] != model["frames"][0]["lg"]
    assert model["frames"][0]["xl"] == model["frames"][0]["lg"]               # a 960 render: zooming uses its "lg"
    assert set(model["spots"]) == {first.code, second.code}                   # never a unit it doesn't have
    assert model["spots"][first.code]["best"] == 1 and len(model["shapes"]["1"]) == 1
    assert next(b for b in page["buildings"] if b["code"] == "A")["label_ar"] == "عمارة A"
    card = next(c for c in (await api.http.get(SITE)).json() if c["code"] == "DALEEL")
    assert card["has_model"] is True and card["cover_url"] == model["frames"][0]["lg"]
    assert card["turn"] == model["frames"]                                    # the cards and the home page turn it

    _, salma = await api.customer(1)
    assert (await api.http.get(f"/api/v1/units/{first.code}", headers=salma)).json()["model_project"] == "DALEEL"

    async with api.db.session() as s:                                        # sold this minute
        await s.execute(update(Unit).where(Unit.id == first.id).values(status=UnitStatus.SOLD))
        await s.commit()
    unit = next(u for u in (await api.http.get(f"{SITE}/DALEEL")).json()["units"] if u["code"] == first.code)
    assert unit["status"] == "sold" and unit["price_egp"] is None

    again = await _post(api, admin, _zip(_plan({second.code: "A"}), size=(2560, 1440)))      # a sharper render
    assert again.json()["version"] == 2 and again.json()["units_placed"] == 1
    frame = (await api.http.get(f"{SITE}/DALEEL")).json()["model"]["frames"][0]
    assert len({frame["sm"], frame["lg"], frame["xl"]}) == 3                   # zooming in gets its own
    assert set((await api.http.get(f"{SITE}/DALEEL")).json()["model"]["spots"]) == {second.code}

    assert (await api.http.post(f"{STAFF}/DALEEL/masterplan/delete", headers=admin)).status_code == 204
    assert (await api.http.get(f"{SITE}/DALEEL")).json()["model"] is None
    assert (await api.http.post(f"{STAFF}/DALEEL/masterplan/delete", headers=admin)).status_code == 404
    assert (await api.http.get(f"/api/v1/units/{first.code}", headers=salma)).json()["model_project"] is None


async def test_a_views_model_is_tiled_and_its_units_are_outlined(api: Api, tidy: None) -> None:
    """Batch M4: a few stills from above instead of a turn — each cut into tiles at every zoom level."""
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    first, second = (await _listed(api))[:2]
    plan = {**_plan({first.code: "A", second.code: "A"}, frames=3), "mode": "views"}
    poly = [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2], [0.1, 0.2]]
    for f in ("1", "2", "3"):
        plan["shapes"][f].append({"id": "A", "unit": first.code, "polys": [poly], "top": [0.15, 0.15]})

    bad = await _post(api, admin, _zip({**plan, "mode": "turn"}, frames=3, size=(2048, 1152)))
    assert bad.status_code == 422 and "اللفة لازم تبقى من 12" in bad.json()["error"]["message_ar"]
    bad = await _post(api, admin, _zip(plan, frames=3, size=(1280, 720)))
    assert bad.status_code == 422 and "بين 1920 و8192" in bad.json()["error"]["message_ar"]

    r = await _post(api, admin, _zip(plan, frames=3, size=(2048, 1152)))
    assert r.status_code == 201, r.text
    assert (r.json()["mode"], r.json()["frames"]) == ("views", 3)                     # the dashboard says "صور ثابتة"
    page = (await api.http.get(f"{SITE}/DALEEL")).json()
    model = page["model"]
    assert model["mode"] == "views" and len(model["frames"]) == 3
    tiles = model["frames"][0]["tiles"]
    assert (tiles["width"], tiles["height"], tiles["size"], tiles["levels"]) == (2048, 1152, 512, 3)
    assert tiles["base"].startswith("/media/masterplan/tiles/") and tiles["base"].endswith("/")
    corner = await api.http.get(tiles["base"] + "0/3_2.webp")               # 2048×1152: 4×3 tiles at full size
    assert corner.status_code == 200 and corner.headers["content-type"] == "image/webp"
    assert (await api.http.get(tiles["base"] + "2/0_0.webp")).status_code == 200      # one tile at the smallest
    assert (await api.http.get(tiles["base"] + "0/4_0.webp")).status_code == 404
    assert [s["unit"] for s in model["shapes"]["2"]] == [None, first.code]
    card = next(c for c in (await api.http.get(SITE)).json() if c["code"] == "DALEEL")
    assert card["has_model"] is True and len(card["turn"]) == 1                # the cards show the first still
