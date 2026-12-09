"""A project's live 3D model over HTTP (batch M3): the admin uploads its ZIP (every name, file and data.json checked
before anything is stored), replaces it and deletes it; the page says where to load it from (the models gzipped for
browsers that take it), and its units' statuses still come from the database; the projects list and the unit's page
know the project has a model. Real MySQL."""
from __future__ import annotations

import io
import json
import struct
import zipfile
from collections.abc import AsyncIterator
from typing import Any

import pytest
from PIL import Image
from sqlalchemy import delete, select

from daleel.db.models import Building, Phase, Project, ProjectLiveModel, ProjectMasterplan, Unit
from tests.integration.api.test_bookings_api import Api
from tests.integration.api.test_customers_desk_api import rep

STAFF = "/api/v1/staff/projects"
SITE = "/api/v1/projects"


@pytest.fixture
async def tidy(api: Api) -> AsyncIterator[None]:
    yield
    async with api.db.session() as s:
        await s.execute(delete(ProjectLiveModel))
        await s.execute(delete(ProjectMasterplan))
        await s.commit()


async def _listed(api: Api) -> list[Unit]:
    async with api.db.session() as s:
        return list(await s.scalars(select(Unit).join(Building).join(Phase).join(Project)
                                    .where(Project.code == "DALEEL", Unit.listed_at.is_not(None))
                                    .order_by(Unit.code)))


def glb() -> bytes:
    """The smallest real glTF 2 binary: a JSON chunk only."""
    body = json.dumps({"asset": {"version": "2.0"}}).encode()
    body += b" " * (-len(body) % 4)
    chunk = struct.pack("<II", len(body), 0x4E4F534A) + body
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunk)) + chunk


def jpg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 32), (120, 150, 200)).save(out, "JPEG", quality=60)
    return out.getvalue()


ONE = {"center": [0, 0, 0], "size": [1, 1, 1], "normal": [0, 0, 1]}


def data(units: list[str], buildings: tuple[str, ...] = ("A",)) -> dict[str, Any]:
    box = {"center": [35.3, 1.8, -40.9], "size": [10.4, 3.4, 1.8], "normal": [0.0, 0.0, -1.0]}
    return {
        "version": 1,
        "buildings": {b: {"phase": "P1", "floors": 7, "box": [[30, 0, -22], [94, 25.8, -40]]} for b in buildings},
        "units": {u: {**box, "parts": [box, {**box, "normal": [1.0, 0.0, 0.0]}]} if i == 0 else box
                  for i, u in enumerate(units)},                                # the first: two parts round a corner
        "instances": {"car": [[6.0, 0.0, 14.0, -1.571, 1.0, 4, 4.4]], "tree0": [[1.0, 0.0, 2.0, 0.3, 1.1]]},
        "sun": {"direction": [-0.9, 0.3, 0.3]},
        "centre": [134, 0, -112],
    }


def package(d: dict[str, Any] | None, *, top: str = "daleel_live/", extra: dict[str, bytes] | None = None,
            drop: str | None = None) -> bytes:
    files: dict[str, bytes] = {"site.glb": glb(), "buildings.glb": glb(), "sky_2k.jpg": jpg(),
                               "veg/car.glb": glb(), "veg/grass.glb": glb(), "veg/Sphere.glb": glb(),
                               "tex/asphalt_diff_1k.jpg": jpg(), **(extra or {})}
    if d is not None:
        files["data.json"] = json.dumps(d).encode()
    if drop:
        files.pop(drop)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, blob in files.items():
            z.writestr(top + name, blob)
        z.writestr("__MACOSX/._data.json", b"junk")                          # ignored, never stored
    return out.getvalue()


def _post(api: Api, headers: dict[str, str], blob: bytes) -> Any:
    return api.http.post(f"{STAFF}/DALEEL/live-model", headers=headers,
                         files={"file": ("live.zip", blob, "application/zip")})


async def test_the_admin_uploads_the_live_model_and_the_page_loads_it(api: Api, tidy: None) -> None:
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    _, nour = await rep(api, "نور حسن", "01011111111")
    first, second = (await _listed(api))[:2]
    good = data([first.code, second.code, "Z-999"], ("A", "Q"))

    assert (await _post(api, nour, package(good))).status_code == 403          # admins only
    assert (await api.http.get(f"{STAFF}/DALEEL/live-model", headers=admin)).json() is None
    cases = [
        (b"not a zip", "مش ZIP سليم"),
        (package(None), "ناقصه: data.json"),
        (package(good, drop="veg/car.glb"), "veg/car.glb"),
        (package({**good, "version": 2}), "data.json فيه غلط"),
        (package({**good, "units": {"A-1": {"center": [9e6, 0, 0], "size": [1, 1, 1], "normal": [0, 0, 1]}}}),
         "جوه 5 كيلو"),
        (package({**good, "units": {"A-1": {**ONE, "parts": [ONE] * 13}}}),
         "data.json فيه غلط (units.A-1.parts)"),
        (package(good, extra={"../evil.glb": glb()}), "مش مسموح"),
        (package(good, extra={"scripts/run.glb": glb()}), "فولدر مش معروف"),
        (package(good, extra={"tex/x.exe": b"MZ"}), "نوعه مش من اللي"),
        (package(good, extra={"veg/bad.glb": b"glTF" + b"\0" * 20}), "veg/bad.glb مش glb سليم"),
        (package(good, extra={"tex/bad.jpg": b"\xff\xd8 not really"}), "tex/bad.jpg مش مقروءة"),
    ]
    for blob, words in cases:
        bad = await _post(api, admin, blob)
        assert bad.status_code == 422 and words in bad.json()["error"]["message_ar"], bad.text
    assert (await api.http.get(f"{STAFF}/DALEEL/live-model", headers=admin)).json() is None   # nothing kept

    r = await _post(api, admin, package(good))
    assert r.status_code == 201, r.text
    row = r.json()
    assert (row["version"], row["files"], row["units_placed"]) == (1, 8, 2)
    assert (await api.http.get(f"{STAFF}/DALEEL/live-model", headers=admin)).json() == row
    assert row["unknown_units"] == ["Z-999"] and row["unknown_buildings"] == ["Q"]
    assert row["buildings"] == ["A", "Q"]

    page = (await api.http.get(f"{SITE}/DALEEL")).json()
    live = page["live"]
    assert live["version"] == 1 and live["base_url"].startswith("/media/live/") and live["base_url"].endswith("/")
    assert page["model"] is None                                               # no frames: no fallback turn
    assert len(page["units"]) == len(await _listed(api))                       # statuses from the database
    served = await api.http.get(live["base_url"] + "veg/car.glb")                 # gzipped where the browser takes it
    assert served.headers["content-type"] == "model/gltf-binary" and served.headers["content-encoding"] == "gzip"
    assert served.content == glb() and "Accept-Encoding" in served.headers["vary"]
    plain = await api.http.get(live["base_url"] + "veg/car.glb", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers and plain.content == glb()
    assert (await api.http.get(live["base_url"] + "sky_2k.jpg")).headers.get("content-encoding") is None
    info = await api.http.get(live["base_url"] + "data.json")
    assert info.json()["centre"] == [134, 0, -112] and info.headers["content-type"] == "application/json"
    assert (await api.http.get(live["base_url"] + "__MACOSX/._data.json")).status_code == 404
    assert (await api.http.get(live["base_url"] + "veg/Sphere.glb")).status_code == 200     # named as it was
    card = next(c for c in (await api.http.get(SITE)).json() if c["code"] == "DALEEL")
    assert card["has_live"] is True and card["has_model"] is False

    _, salma = await api.customer(1)
    assert (await api.http.get(f"/api/v1/units/{first.code}", headers=salma)).json()["model_project"] == "DALEEL"

    again = await _post(api, admin, package(data([second.code])))              # replaced: a new folder
    assert again.json()["version"] == 2 and again.json()["units_placed"] == 1
    moved = (await api.http.get(f"{SITE}/DALEEL")).json()["live"]
    assert moved["version"] == 2 and moved["base_url"] != live["base_url"]
    assert (await api.http.get(live["base_url"] + "data.json")).status_code == 200   # an open page keeps working

    assert (await api.http.post(f"{STAFF}/DALEEL/live-model/delete", headers=admin)).status_code == 204
    assert (await api.http.get(f"{SITE}/DALEEL")).json()["live"] is None
    assert (await api.http.post(f"{STAFF}/DALEEL/live-model/delete", headers=admin)).status_code == 404
    assert (await api.http.get(f"/api/v1/units/{first.code}", headers=salma)).json()["model_project"] is None
    assert (await api.http.post(f"{STAFF}/NOPE/live-model", headers=admin,
                                files={"file": ("x.zip", package(good), "application/zip")})).status_code == 404
