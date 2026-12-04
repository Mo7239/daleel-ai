"""Plots of land over HTTP (batch L1): a plot in a land project comes with its facts (use, building ratio, height,
frontage, street, facades, utilities, papers) and is a "قطعة أرض" in a block; the flat-only facts are fixed; the
facts are corrected like any other; the website's "أراضي" page (its own market, by use and utilities) never mixes
with flats; and Daleel's tools still don't know plots. Also: a flat's own bathrooms. Real MySQL + Redis."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from daleel.core.errors import NotFound
from daleel.services.catalog import CatalogService
from daleel.services.pricing import PricingService
from tests.integration.api.ready import make_ready
from tests.integration.api.test_bookings_api import Api
from tests.integration.api.test_customers_desk_api import rep
from tests.integration.api.test_rentals_api import clean  # noqa: F401  (the fixture: extra projects go afterwards)
from tests.integration.api.test_units_desk_api import FACTS, UNITS, jpeg, upload_video

PROJECTS = "/api/v1/staff/projects"
PUBLIC = "/api/v1/units"
LAND = {"market": "land", "name": "أرض الجامعة", "developer": "الدلتا للتعمير", "governorate": "dakahlia",
        "city": "المنصورة", "area": "طريق جمصة", "prefix": "MG"}
PLOT = {"land_use": "residential", "build_ratio_pct": 60, "floors_above_ground": 4, "frontage_m": "20.00",
        "street_width_m": "15.00", "facades": 2, "utilities": "full", "papers": "registered"}


async def _plot(api: Api, admin: dict[str, str], tmp_path: Path) -> dict[str, Any]:
    """A ready land project with one block, and a complete new plot's body (600 m² at 9,000 a m²)."""
    assert (await api.http.post(PROJECTS, headers=admin, json=LAND)).status_code == 201
    await make_ready(api.db, "MG", "شروط حجز الأراضي")
    block = await api.http.post(f"{PROJECTS}/MG/buildings", headers=admin, json={"code": "B12"})
    assert block.status_code == 201, block.text
    keys = [(await api.http.post(f"{UNITS}/media/photos", headers=admin,
                                 files={"file": ("p.jpg", jpeg(c), "image/jpeg")})).json()["key"]
            for c in ((11, 22, 33), (44, 55, 66), (77, 88, 99))]
    return {**FACTS, "area_m2": "600.00", "bathrooms": None, "delivery_date": "2026-12-15", "land": PLOT,
            "building_id": block.json()["id"], "code": "MG-001", "photo_keys": keys,
            "video_key": await upload_video(api, admin, tmp_path), "price_egp": 5_400_000, "confirmed": True}


async def test_a_plot_from_the_form_to_its_page(api: Api, clean: None, tmp_path: Path) -> None:  # noqa: F811
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    plot = await _plot(api, admin, tmp_path)
    choices = (await api.http.get(f"{UNITS}/choices", headers=admin, params={"project": "MG"})).json()
    assert choices["market"] == "land" and [b["code"] for b in choices["buildings"]] == ["B12"]
    assert [u["label"] for u in choices["land_uses"]] == ["سكني", "تجاري", "إداري", "سكني تجاري"]
    assert "land_plot" not in [t["value"] for t in choices["types"]]
    assert all(t["bathrooms"] for t in choices["types"])

    no_facts = await api.http.post(UNITS, headers=admin, json={**plot, "land": None})
    assert no_facts.status_code == 422 and "بيانات القطعة" in no_facts.json()["error"]["message_ar"]
    r = await api.http.post(UNITS, headers=admin, json=plot)
    assert r.status_code == 201, r.text
    unit = r.json()
    assert (unit["market"], unit["type_ar"], unit["facts"]["land"]["build_ratio_pct"]) == ("land", "قطعة أرض", 60)
    assert (unit["facts"]["floor"], unit["facts"]["view"], unit["facts"]["bathrooms"]) == (0, "street", None)

    changed = await api.http.patch(f"{UNITS}/MG-001", headers=admin,
                                   json={**FACTS, "area_m2": "600.00", "delivery_date": "2026-12-15",
                                         "land": {**PLOT, "utilities": "partial", "floors_above_ground": 5}})
    assert changed.status_code == 200, changed.text
    text = changed.json()["history"][0]["text"]
    assert "الارتفاع من أرضي + 4 لـ أرضي + 5" in text and "المرافق من مرافق كاملة لـ مرافق جزئية" in text
    assert "الفيو" not in text                                     # a plot's fixed facts are never news

    row = (await api.http.get(UNITS, headers=admin, params={"project": "MG"})).json()["rows"][0]
    assert (row["market"], row["land_use_ar"]) == ("land", "سكني")

    lands = (await api.http.get(PUBLIC, params={"market": "land"})).json()
    card = lands["items"][0]
    assert (card["code"], card["market"], card["price_egp"], card["type_ar"]) == ("MG-001", "land", 5_400_000,
                                                                                   "قطعة أرض")
    assert card["land"]["utilities_ar"] == "مرافق جزئية" and card["land"]["facades"] == 2
    assert "MG-001" not in {c["code"] for c in (await api.http.get(PUBLIC, params={"page_size": 48})).json()["items"]}

    async def found(**params: Any) -> list[str]:
        body = (await api.http.get(PUBLIC, params={"market": "land", **params})).json()
        return [c["code"] for c in body["items"]]

    assert await found(land_use="residential") == ["MG-001"]
    assert await found(land_use="commercial") == []
    assert await found(utilities="none") == []
    assert (await api.http.get(PUBLIC, params={"land_use": "residential"})).status_code == 422   # lands only
    filters = (await api.http.get(f"{PUBLIC}/filters", params={"market": "land"})).json()
    assert filters["land_uses"] == [{"value": "residential", "label": "سكني", "count": 1}]
    assert filters["utilities"] == [{"value": "partial", "label": "مرافق جزئية", "count": 1}]

    _, salma = await api.customer(1)
    page = (await api.http.get(f"{PUBLIC}/MG-001", headers=salma)).json()
    assert page["plans"] == [] and page["similar_url"] == "/lands?project=MG"
    assert page["card"]["bathrooms"] == 0

    pricing = PricingService(api.db, api.container.clock)           # what the agent's MCP tools call
    catalog = CatalogService(api.db, pricing, api.container.projects_desk._projects)
    with pytest.raises(NotFound):
        await catalog.details("MG-001")


async def test_a_flat_has_its_own_bathrooms(api: Api, clean: None) -> None:  # noqa: F811
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    await make_ready(api.db, "DALEEL")
    before = (await api.http.get(f"{UNITS}/A-019", headers=admin)).json()["facts"]
    n = before["bathrooms"]                                         # its type's, until someone sets its own
    assert n >= 1
    missing = await api.http.patch(f"{UNITS}/A-019", headers=admin, json={**before, "bathrooms": None})
    assert missing.status_code == 422 and "الحمامات" in missing.json()["error"]["message_ar"]
    r = await api.http.patch(f"{UNITS}/A-019", headers=admin, json={**before, "bathrooms": n + 1})
    assert r.status_code == 200, r.text
    assert f"الحمامات من {n} لـ {n + 1}" in r.json()["history"][0]["text"]
    _, salma = await api.customer(1)
    assert (await api.http.get(f"{PUBLIC}/A-019", headers=salma)).json()["card"]["bathrooms"] == n + 1
    await api.http.patch(f"{UNITS}/A-019", headers=admin, json={**before, "bathrooms": n})   # as it was
