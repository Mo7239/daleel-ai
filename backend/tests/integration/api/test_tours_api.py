"""Places and 3D tours over HTTP (batch T1): a project's pin and a unit's own; a pasted Google Maps link; a layout
ZIP uploaded to a project and shown by every unit it fits (type, bathrooms, finishing) — on the unit's page and as
the site's tour; a unit's tour chosen by hand or switched off; replacing and deleting a layout. Real MySQL."""
from __future__ import annotations

import io
import json
import zipfile
from collections.abc import AsyncIterator
from typing import Any

import pytest
from PIL import Image
from sqlalchemy import delete, select, update

from daleel.db.models import Building, Phase, Project, Unit, UnitLayout, UnitType
from tests.integration.api.test_bookings_api import Api
from tests.integration.api.test_customers_desk_api import rep
from tests.unit.domain.test_tours import FLAT

STAFF = "/api/v1/staff"
PUBLIC = "/api/v1/units"


@pytest.fixture
async def tidy(api: Api) -> AsyncIterator[None]:
    """The seeded project and its units go back as they were: no layouts, no pins, tours on auto."""
    yield
    async with api.db.session() as s:
        await s.execute(update(Unit).values(lat=None, lng=None, layout_id=None, tour_off=False))
        await s.execute(delete(UnitLayout))
        await s.execute(update(Project).values(lat=None, lng=None))
        await s.commit()


def _zip(flat: dict[str, Any] | None = None, shade: int = 150) -> bytes:
    out = io.BytesIO()
    img = io.BytesIO()
    Image.new("RGB", (2048, 1024), (shade, shade - 10, shade - 20)).save(img, "JPEG", quality=60)
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("layout.json", json.dumps(flat or FLAT, ensure_ascii=False))
        for room in ("reception", "kitchen", "corridor"):
            z.writestr(f"{room}.jpg", img.getvalue())
    return out.getvalue()


async def _a_flat(api: Api) -> tuple[str, dict[str, Any]]:
    """A listed unit of the seeded project and the layout form's fields that fit it."""
    async with api.db.session() as s:
        unit = await s.scalar(select(Unit).join(Building).join(Phase).join(Project)
                              .where(Project.code == "DALEEL", Unit.listed_at.is_not(None))
                              .order_by(Unit.code).limit(1))
        assert unit is not None
        baths = unit.bathrooms or await s.scalar(select(UnitType.bathrooms).where(UnitType.code == unit.unit_type_code))
        return unit.code, {"layout": "a3", "unit_type_code": unit.unit_type_code.value, "bathrooms": str(baths),
                           "finishing": unit.finishing.value}


async def test_pins_a_link_and_a_units_own_place(api: Api, tidy: None) -> None:
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    _, nour = await rep(api, "نور حسن", "01011111111")
    code, _ = await _a_flat(api)
    assert (await api.http.put(f"{STAFF}/projects/DALEEL/place", headers=nour,
                               json={"lat": "30.0074", "lng": "31.4913"})).status_code == 403   # admins only
    away = await api.http.put(f"{STAFF}/projects/DALEEL/place", headers=admin, json={"lat": "48.85", "lng": "2.35"})
    assert away.status_code == 422 and "برا مصر" in away.json()["error"]["message_ar"]
    r = await api.http.put(f"{STAFF}/projects/DALEEL/place", headers=admin, json={"lat": "30.0074", "lng": "31.4913"})
    assert r.status_code == 200 and r.json() == {"lat": 30.0074, "lng": 31.4913}
    row = next(p for p in (await api.http.get(f"{STAFF}/projects", headers=admin)).json()["rows"]
               if p["code"] == "DALEEL")
    assert row["pin"] == {"lat": 30.0074, "lng": 31.4913}
    choices = (await api.http.get(f"{STAFF}/units/choices", headers=nour, params={"project": "DALEEL"})).json()
    assert choices["project_pin"] == {"lat": 30.0074, "lng": 31.4913}           # a new unit starts there

    link = "https://www.google.com/maps/place/X/@30.0101,31.4999,17z/data=!3d30.0102!4d31.5003"
    found = await api.http.post(f"{STAFF}/places/resolve", headers=nour, json={"link": link})
    assert found.json() == {"lat": 30.0102, "lng": 31.5003}                # the place itself, not the map's centre
    nothing = await api.http.post(f"{STAFF}/places/resolve", headers=nour, json={"link": "https://example.com/x"})
    assert nothing.status_code == 422 and "مش لاقي مكان" in nothing.json()["error"]["message_ar"]

    desk = (await api.http.get(f"{STAFF}/units/{code}", headers=nour)).json()
    assert desk["place"] == {"same_as_project": True, "pin": {"lat": 30.0074, "lng": 31.4913},
                             "project_pin": {"lat": 30.0074, "lng": 31.4913}}
    no_pin = await api.http.put(f"{STAFF}/units/{code}/place", headers=nour, json={"same_as_project": False})
    assert no_pin.status_code == 422 and "حط دبوس" in no_pin.json()["error"]["message_ar"]
    own = await api.http.put(f"{STAFF}/units/{code}/place", headers=nour,
                             json={"same_as_project": False, "pin": {"lat": "30.02", "lng": "31.47"}})
    assert own.json()["same_as_project"] is False and own.json()["pin"] == {"lat": 30.02, "lng": 31.47}
    _, salma = await api.customer(1)
    place = (await api.http.get(f"{PUBLIC}/{code}", headers=salma)).json()["place"]
    assert place["own"] is True and place["maps_url"].endswith("query=30.020000,31.470000")
    back = await api.http.put(f"{STAFF}/units/{code}/place", headers=nour, json={"same_as_project": True})
    assert back.json()["same_as_project"] is True
    assert (await api.http.get(f"{PUBLIC}/{code}", headers=salma)).json()["place"]["own"] is False


async def test_a_layout_from_its_zip_to_every_unit_it_fits(api: Api, tidy: None) -> None:
    _, nour = await rep(api, "نور حسن", "01011111111")
    code, form = await _a_flat(api)
    _, salma = await api.customer(1)
    assert (await api.http.get(f"{PUBLIC}/{code}", headers=salma)).json()["tour"] is None
    assert (await api.http.get(f"{PUBLIC}/{code}/tour")).status_code == 404

    missing = _zip({**FLAT, "rooms": FLAT["rooms"] + [{"id": "study", "name_ar": "المكتب", "kind": "bedroom",
                                                         "poly": [[10, 0], [12, 0], [12, 3], [10, 3]]}]})
    bad = await api.http.post(f"{STAFF}/projects/DALEEL/layouts", headers=nour, data=form,
                              files={"file": ("a3.zip", missing, "application/zip")})
    assert bad.status_code == 422 and "ناقص صورة 360 لـ: المكتب" in bad.json()["error"]["message_ar"]
    r = await api.http.post(f"{STAFF}/projects/DALEEL/layouts", headers=nour, data=form,
                            files={"file": ("a3.zip", _zip(), "application/zip")})
    assert r.status_code == 201, r.text
    row = r.json()
    assert (row["code"], row["name"], row["rooms"], row["walk_points"], row["version"]) == \
        ("A3", "شقة تجربة", 3, 4, 1)
    assert row["units"] >= 1 and row["area_m2"] == 72.0                       # 30 + 24 + 18: indoors only
    again = await api.http.post(f"{STAFF}/projects/DALEEL/layouts", headers=nour, data=form,
                                files={"file": ("a3.zip", _zip(), "application/zip")})
    assert again.status_code == 409 and "استبدل ملفه" in again.json()["error"]["message_ar"]

    page = (await api.http.get(f"{PUBLIC}/{code}", headers=salma)).json()
    assert page["tour"] == {"layout": "A3", "name_ar": "شقة تجربة", "rooms": 3}
    tour = (await api.http.get(f"{PUBLIC}/{code}/tour")).json()
    assert tour["start"] == "reception" and [r["key"] for r in tour["rooms"]][:3] == ["reception", "kitchen",
                                                                                      "corridor"]
    rec = tour["rooms"][0]
    assert rec["pano_url"].startswith("/media/tours/") and rec["camera"] == [7.0, 6.5]
    assert {w["to"] for w in rec["walk_to"]} == {"kitchen", "corridor"}
    assert tour["rooms"][-1]["key"] == "balcony" and tour["rooms"][-1]["pano_url"] is None
    assert 'data-room="reception"' in tour["plan"]["svg"] and tour["plan"]["scale"] == 64
    assert tour["note_ar"].startswith("التصميم والفرش للتوضيح")

    choice = (await api.http.get(f"{STAFF}/units/{code}/tour", headers=nour)).json()
    assert (choice["mode"], choice["layout"], choice["fits"]) == ("auto", "A3", "A3")
    off = await api.http.put(f"{STAFF}/units/{code}/tour", headers=nour, json={"mode": "none"})
    assert off.json()["layout"] is None and off.json()["fits"] == "A3"
    assert (await api.http.get(f"{PUBLIC}/{code}/tour")).status_code == 404
    nope = await api.http.put(f"{STAFF}/units/{code}/tour", headers=nour, json={"mode": "layout", "layout": "B9"})
    assert nope.status_code == 422 and "مفيش نموذج B9" in nope.json()["error"]["message_ar"]
    chosen = await api.http.put(f"{STAFF}/units/{code}/tour", headers=nour, json={"mode": "layout", "layout": "a3"})
    assert (chosen.json()["mode"], chosen.json()["layout"]) == ("layout", "A3")
    blocked = await api.http.post(f"{STAFF}/projects/DALEEL/layouts/A3/delete", headers=nour)
    assert blocked.status_code == 409 and "مختار بالإيد" in blocked.json()["error"]["message_ar"]

    replaced = await api.http.post(f"{STAFF}/projects/DALEEL/layouts/A3/file", headers=nour,
                                   files={"file": ("a3.zip", _zip(shade=120), "application/zip")})
    assert replaced.json()["version"] == 2
    assert (await api.http.get(f"{PUBLIC}/{code}/tour")).json()["rooms"][0]["pano_url"] != rec["pano_url"]
    renamed = await api.http.patch(f"{STAFF}/projects/DALEEL/layouts/A3", headers=nour,
                                   json={"name": "شقة 3 أوض", "unit_type_code": form["unit_type_code"],
                                         "bathrooms": int(form["bathrooms"]), "finishing": form["finishing"]})
    assert renamed.json()["name"] == "شقة 3 أوض"

    await api.http.put(f"{STAFF}/units/{code}/tour", headers=nour, json={"mode": "auto"})
    assert (await api.http.post(f"{STAFF}/projects/DALEEL/layouts/A3/delete", headers=nour)).status_code == 204
    assert (await api.http.get(f"{STAFF}/projects/DALEEL/layouts", headers=nour)).json() == []
    assert (await api.http.get(f"{PUBLIC}/{code}/tour")).status_code == 404
