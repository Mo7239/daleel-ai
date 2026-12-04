"""Flats for rent over HTTP (batch R1): a flat in a rent project comes with its terms (the deposit, the shortest
contract, the furnishing) and a monthly rent in its own range; "اتأجرت"; the terms corrected like any fact; the
website's "إيجار" page (its own market, by governorate / project / furnishing) never mixing with "الوحدات"; the
unit's page without payment plans; the prices board per project; and Daleel's tools still blind to rentals.
Real MySQL + Redis."""
from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete, select

from daleel.core.errors import NotFound, ValidationFailed
from daleel.db.models import Building, Document, Phase, PriceList, Project, Unit
from daleel.services.catalog import CatalogService
from daleel.services.pricing import PricingService
from tests.integration.api.ready import make_ready
from tests.integration.api.test_bookings_api import Api
from tests.integration.api.test_customers_desk_api import rep
from tests.integration.api.test_units_desk_api import FACTS, UNITS, jpeg, upload_video

PROJECTS = "/api/v1/staff/projects"
PRICES = "/api/v1/staff/prices"
PUBLIC = "/api/v1/units"
RENT = {"market": "rent", "name": "ريحانة", "developer": "الريحان", "governorate": "dakahlia", "city": "المنصورة",
        "area": "حي الجامعة", "prefix": "RR"}
TERMS = {"deposit_egp": 17_000, "min_months": 12, "furnishing": "furnished"}


@pytest.fixture
async def clean(api: Api) -> AsyncIterator[None]:
    """Every project but the seeded one goes afterwards, with its units and price lists."""
    yield
    async with api.db.session() as s:
        extra = list(await s.scalars(select(Project.id).where(Project.code != "DALEEL")))
        if extra:
            await s.execute(delete(PriceList).where(PriceList.project_id.in_(extra)))
            phases = list(await s.scalars(select(Phase.id).where(Phase.project_id.in_(extra))))
            buildings = list(await s.scalars(select(Building.id).where(Building.phase_id.in_(phases)))) \
                if phases else []
            if buildings:
                await s.execute(delete(Unit).where(Unit.building_id.in_(buildings)))
                await s.execute(delete(Building).where(Building.id.in_(buildings)))
            if phases:
                await s.execute(delete(Phase).where(Phase.id.in_(phases)))
            await s.execute(delete(Document).where(Document.project_id.in_(extra)))
            await s.execute(delete(Project).where(Project.id.in_(extra)))
            await s.commit()
    api.container.projects_desk._projects.forget("RR")


async def _flat(api: Api, admin: dict[str, str], tmp_path: Path) -> dict[str, Any]:
    """A ready rent project with one building, and a complete new flat's body (not sent yet)."""
    assert (await api.http.post(PROJECTS, headers=admin, json=RENT)).status_code == 201
    await make_ready(api.db, "RR", "شروط الإيجار")
    building = (await api.http.post(f"{PROJECTS}/RR/buildings", headers=admin, json={"code": "A"})).json()
    keys = [(await api.http.post(f"{UNITS}/media/photos", headers=admin,
                                 files={"file": ("p.jpg", jpeg(c), "image/jpeg")})).json()["key"]
            for c in ((11, 22, 33), (44, 55, 66), (77, 88, 99))]
    return {**FACTS, "delivery_date": "2026-12-15", "rent": TERMS, "building_id": building["id"], "code": "RR-001",
            "photo_keys": keys, "video_key": await upload_video(api, admin, tmp_path), "price_egp": 8_500,
            "confirmed": True}


async def test_a_flat_for_rent_from_the_form_to_the_board(api: Api, clean: None, tmp_path: Path) -> None:
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    flat = await _flat(api, admin, tmp_path)

    choices = (await api.http.get(f"{UNITS}/choices", headers=admin, params={"project": "RR"})).json()
    assert choices["market"] == "rent" and [f["label"] for f in choices["furnishings"]] == \
        ["فاضية", "نص فرش", "مفروشة"]
    no_terms = await api.http.post(UNITS, headers=admin, json={**flat, "rent": None})
    assert no_terms.status_code == 422 and "شروط الإيجار" in no_terms.json()["error"]["message_ar"]
    too_low = await api.http.post(UNITS, headers=admin, json={**flat, "price_egp": 100})
    assert too_low.status_code == 422 and "الإيجار الشهري" in too_low.json()["error"]["message_ar"]
    r = await api.http.post(UNITS, headers=admin, json=flat)
    assert r.status_code == 201, r.text
    unit = r.json()
    assert (unit["market"], unit["project"], unit["listed"]) == ("rent", "RR", True)       # the admin confirmed
    assert unit["facts"]["rent"] == TERMS and unit["price_ar"] == "8,500"

    row = (await api.http.get(UNITS, headers=admin, params={"project": "RR"})).json()["rows"][0]
    assert (row["market"], row["furnishing_ar"], row["price_ar"]) == ("rent", "مفروشة", "8,500")

    changed = await api.http.patch(f"{UNITS}/RR-001", headers=admin,
                                   json={**FACTS, "delivery_date": "2026-12-15",
                                         "rent": {**TERMS, "deposit_egp": 25_500}})
    assert changed.status_code == 200, changed.text
    assert changed.json()["facts"]["rent"]["deposit_egp"] == 25_500
    assert "التأمين من 17,000 جنيه لـ 25,500 جنيه" in changed.json()["history"][0]["text"]
    lost = await api.http.patch(f"{UNITS}/RR-001", headers=admin, json={**FACTS, "delivery_date": "2026-12-15"})
    assert lost.status_code == 422                                  # a rent flat's terms can't be dropped

    board = (await api.http.get(PRICES, headers=admin, params={"project": "RR"})).json()
    assert (board["project"], board["market"]) == ("RR", "rent")
    assert [(x["code"], x["price"], x["per_m2_ar"]) for x in board["rows"]] == [("RR-001", 8_500, None)]
    assert all(not x["code"].startswith("RR") for x in (await api.http.get(PRICES, headers=admin)).json()["rows"])
    raise_5 = (await api.http.post(f"{PRICES}/preview", headers=admin,
                                   json={"method": "percent", "percent": "5", "unit_codes": ["RR-001"],
                                         "reason": "زيادة سنوية"})).json()
    assert raise_5["lines"][0]["new"] == 8_950                      # 8,925 rounded to 50, not to 1,000

    rented = await api.http.post(f"{UNITS}/RR-001/status", headers=admin, json={"status": "sold"})
    assert rented.status_code == 200 and rented.json()["unit"]["status_ar"] == "اتأجرت"
    assert rented.json()["unit"]["history"][0]["text"].endswith("سجّلها اتأجرت")

    await make_ready(api.db, "DALEEL")
    sale = await api.http.post(UNITS, headers=admin, json={**flat, "rent": TERMS, "code": "A-990",
                                                           "building_id": await _daleel_building(api)})
    assert sale.status_code == 422 and "للإيجار بس" in sale.json()["error"]["message_ar"]


async def test_the_rent_page_never_mixes_with_flats_for_sale(api: Api, clean: None, tmp_path: Path) -> None:
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    assert (await api.http.post(UNITS, headers=admin, json=await _flat(api, admin, tmp_path))).status_code == 201

    rent = (await api.http.get(PUBLIC, params={"market": "rent"})).json()
    assert [c["code"] for c in rent["items"]] == ["RR-001"]
    card = rent["items"][0]
    assert (card["market"], card["price_egp"], card["project_ar"], card["place_ar"]) == \
        ("rent", 8_500, "ريحانة", "المنصورة، الدقهلية")
    assert card["rent"] == {**TERMS, "furnishing_ar": "مفروشة"}
    sale = (await api.http.get(PUBLIC, params={"page_size": 48})).json()
    assert sale["total"] > 0 and all(c["market"] == "sale" for c in sale["items"])
    assert "RR-001" not in {c["code"] for c in sale["items"]}
    assert sale["items"][0]["project_ar"] == "دليل" and sale["items"][0]["place_ar"].endswith("القاهرة")

    async def found(**params: Any) -> list[str]:
        body = (await api.http.get(PUBLIC, params={"market": "rent", **params})).json()
        return [c["code"] for c in body["items"]]

    assert await found(governorate="dakahlia") == ["RR-001"]
    assert await found(governorate="cairo") == []
    assert await found(project="rr") == ["RR-001"]
    assert await found(project="DALEEL") == []
    assert await found(furnishing="furnished") == ["RR-001"]
    assert await found(furnishing="unfurnished") == []
    assert (await api.http.get(PUBLIC, params={"furnishing": "furnished"})).status_code == 422   # rent only
    assert (await api.http.get(PUBLIC, params={"market": "land"})).json()["items"] == []        # its own page

    filters = (await api.http.get(f"{PUBLIC}/filters", params={"market": "rent"})).json()
    assert filters["market"] == "rent" and filters["total"] == 1
    assert filters["governorates"] == [{"value": "dakahlia", "label": "الدقهلية", "count": 1}]
    assert filters["projects"] == [{"value": "RR", "label": "ريحانة", "governorate": "dakahlia", "count": 1}]
    assert filters["furnishings"] == [{"value": "furnished", "label": "مفروشة", "count": 1}]
    assert [g["value"] for g in (await api.http.get(f"{PUBLIC}/filters")).json()["governorates"]] == ["cairo"]

    _, salma = await api.customer(1)
    page = (await api.http.get(f"{PUBLIC}/RR-001", headers=salma)).json()
    assert page["card"]["rent"]["min_months"] == 12 and page["plans"] == []
    assert page["similar_url"] == "/rent?type=apartment_2br&project=RR"
    similar = (await api.http.get(f"{PUBLIC}/A-019/similar")).json()["cards"]
    assert similar and all(c["card"]["market"] == "sale" for c in similar)


async def test_daleel_still_knows_flats_for_sale_only(api: Api, clean: None, tmp_path: Path) -> None:
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    assert (await api.http.post(UNITS, headers=admin, json=await _flat(api, admin, tmp_path))).status_code == 201
    pricing = PricingService(api.db, api.container.clock)               # what the agent's MCP tools call
    catalog = CatalogService(api.db, pricing, api.container.projects_desk._projects)
    for ask in (lambda: catalog.details("RR-001"), lambda: catalog.compare(["RR-001", "A-019"])):
        with pytest.raises(NotFound):
            await ask()
    for price in (lambda: pricing.quote("RR-001"), lambda: pricing.payment_options("RR-001")):
        with pytest.raises(ValidationFailed, match="مالهاش خطط سداد"):   # the agent phase: said plainly
            await price()
    assert (await catalog.details("A-019")).unit_code == "A-019"


async def _daleel_building(api: Api) -> str:
    async with api.db.session() as s:
        return str(await s.scalar(select(Building.id).join(Phase).join(Project)
                                  .where(Project.code == "DALEEL", Building.code == "A")))
