"""المشاريع over HTTP (batch P1): making projects (one market each, a governorate, a listing prefix), who may, the
picker, "ready" only with a live Arabic PDF, documents that never leak between projects, new units only in a ready
project whose market has a form (تمليك, إيجار from batch R1) with the project's codes, rent flats never offered as
flats to buy, and deleting. Real MySQL + Redis."""
from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import delete, select, update

from daleel.db.models import Building, Document, Phase, Project, Unit
from daleel.domain.catalog import UnitSearch
from daleel.domain.enums import (
    Finishing,
    UnitStatus,
    UnitTypeCode,
    ViewType,
)
from daleel.repositories.catalog import UnitRepository
from tests.integration.api.ready import make_ready
from tests.integration.api.test_bookings_api import Api
from tests.integration.api.test_customers_desk_api import rep
from tests.integration.api.test_units_desk_api import FACTS, UNITS, jpeg, upload_video

PROJECTS = "/api/v1/staff/projects"
DOCS = "/api/v1/staff/docs"
SALE = {"market": "sale", "name": "ريحانة · تمليك", "developer": "ريحانة للتطوير", "governorate": "dakahlia",
        "city": "طلخا", "area": "طريق المنصورة طلخا", "prefix": "rh", "construction": "under_construction",
        "delivery": "2028-06-30"}
RENT = {**SALE, "market": "rent", "name": "ريحانة · إيجار", "prefix": "RR", "construction": None, "delivery": None}
LAND = {**RENT, "market": "land", "name": "ريحانة · أراضي", "prefix": "RL"}


@pytest.fixture
async def clean(api: Api) -> AsyncIterator[None]:
    """Projects are master data (kept between tests): every project but the seeded one goes afterwards."""
    yield
    async with api.db.session() as s:
        extra = list(await s.scalars(select(Project.id).where(Project.code != "DALEEL")))
        if extra:
            phases = list(await s.scalars(select(Phase.id).where(Phase.project_id.in_(extra))))
            if phases:
                buildings = list(await s.scalars(select(Building.id).where(Building.phase_id.in_(phases))))
                if buildings:
                    await s.execute(delete(Unit).where(Unit.building_id.in_(buildings)))
                    await s.execute(delete(Building).where(Building.id.in_(buildings)))
                await s.execute(delete(Phase).where(Phase.id.in_(phases)))
            await s.execute(delete(Document).where(Document.project_id.in_(extra)))
            await s.execute(delete(Project).where(Project.id.in_(extra)))
            await s.commit()
    for code in ("RH", "RR", "NK"):
        api.container.projects_desk._projects.forget(code)


async def test_making_projects_and_who_may(api: Api, clean: None) -> None:
    _, nour = await rep(api, "نور حسن", "01011111111")
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    assert (await api.http.post(PROJECTS, headers=nour, json=SALE)).status_code == 403          # admins only
    assert (await api.http.get(PROJECTS, headers=nour)).status_code == 403
    assert (await api.http.post(PROJECTS, headers=admin, json={**SALE, "construction": None})).status_code == 422
    assert (await api.http.post(PROJECTS, headers=admin, json={**SALE, "prefix": "R1"})).status_code == 422
    assert (await api.http.post(PROJECTS, headers=admin, json={**SALE, "governorate": "mansoura"})).status_code == 422

    r = await api.http.post(PROJECTS, headers=admin, json=SALE)
    assert r.status_code == 201, r.text
    row = r.json()
    assert (row["code"], row["prefix"], row["example_code"], row["market_ar"], row["governorate_ar"]) == \
        ("RH", "RH", "RH-001", "تمليك", "الدقهلية")
    assert row["state"] == "waiting" and row["state_ar"] == "مستني أول مستند" and row["can_delete"]
    assert (await api.http.post(PROJECTS, headers=admin, json={**RENT, "name": SALE["name"]})).status_code == 409
    assert (await api.http.post(PROJECTS, headers=admin, json={**RENT, "prefix": "RH"})).status_code == 409
    assert (await api.http.post(PROJECTS, headers=admin, json=RENT)).status_code == 201

    board = (await api.http.get(PROJECTS, headers=admin)).json()
    assert board["counts"] == {"all": 3, "sale": 2, "rent": 1, "land": 0}
    main = next(p for p in board["rows"] if p["code"] == "DALEEL")
    assert main["main"] and not main["can_delete"] and main["example_code"] == "A-019"
    assert main["governorate"] == "cairo" and main["market"] == "sale"
    async with api.db.session() as s:                          # rent: one ready phase; sale: its status and date
        phases = dict((await s.execute(select(Project.code, Phase.construction_status)
                                       .join(Phase, Phase.project_id == Project.id)
                                       .where(Project.code.in_(["RH", "RR"])))).all())
    assert phases == {"RH": "under_construction", "RR": "ready"}


async def test_ready_only_with_a_live_pdf_and_documents_never_leak(api: Api, clean: None) -> None:
    _, nour = await rep(api, "نور حسن", "01011111111")
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    await api.http.post(PROJECTS, headers=admin, json=SALE)
    await api.http.post(PROJECTS, headers=admin, json=RENT)
    await api.http.post(PROJECTS, headers=admin, json=LAND)
    picker = {o["code"]: o for o in (await api.http.get(f"{PROJECTS}/options", headers=nour)).json()}
    assert not picker["RH"]["ready"] and picker["RH"]["why_not_ar"] == "مستني أول مستند عربي"

    await make_ready(api.db, "RH", "دليل المنطقة")
    await make_ready(api.db, "RR", "دليل المنطقة")             # the same guide in both projects: each its own
    await make_ready(api.db, "RL", "دليل المنطقة")
    await make_ready(api.db, "DALEEL")
    picker = (await api.http.get(f"{PROJECTS}/options", headers=nour)).json()
    by = {o["code"]: o for o in picker}
    assert all(by[c]["takes_listings"] for c in ("RH", "DALEEL", "RR", "RL"))      # every market (R1, L1)
    assert by["RL"]["why_not_ar"] is None
    assert [o["code"] for o in (await api.http.get(f"{PROJECTS}/options", headers=nour,
                                                    params={"market": "rent"})).json()] == ["RR"]

    rh = (await api.http.get(DOCS, headers=admin, params={"project": "RH"})).json()
    daleel = (await api.http.get(DOCS, headers=admin)).json()
    assert (rh["project"], [d["title"] for d in rh["rows"]]) == ("RH", ["دليل المنطقة"])
    assert (daleel["project"], [d["title"] for d in daleel["rows"]]) == ("DALEEL", ["شروط الحجز"])
    assert (await api.http.get(f"{DOCS}/EXT-01", headers=admin, params={"project": "RR"})).json()["title"] == \
        "دليل المنطقة"
    assert (await api.http.get(DOCS, headers=admin, params={"project": "NOPE"})).status_code == 404
    board = {p["code"]: p for p in (await api.http.get(PROJECTS, headers=admin)).json()["rows"]}
    assert board["RH"]["state"] == "ready" and board["RH"]["documents"] == 1


async def test_units_only_in_a_ready_project_with_its_codes(api: Api, clean: None, tmp_path: Path) -> None:
    _, nour = await rep(api, "نور حسن", "01011111111")
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    await api.http.post(PROJECTS, headers=admin, json=SALE)
    await api.http.post(PROJECTS, headers=admin, json=RENT)
    b = await api.http.post(f"{PROJECTS}/RH/buildings", headers=nour, json={"code": "a"})
    assert b.status_code == 201 and b.json()["code"] == "A"
    assert (await api.http.post(f"{PROJECTS}/RH/buildings", headers=nour, json={"code": "A"})).status_code == 409
    rent_building = (await api.http.post(f"{PROJECTS}/RR/buildings", headers=nour, json={"code": "A"})).json()

    choices = (await api.http.get(f"{UNITS}/choices", headers=nour, params={"project": "RH"})).json()
    assert (choices["project"], choices["prefix"], choices["next_code"]) == ("RH", "RH", "RH-001")
    assert [x["code"] for x in choices["buildings"]] == ["A"] and choices["buildings"][0]["next_code"] == "RH-001"

    keys = [(await api.http.post(f"{UNITS}/media/photos", headers=nour,
                                 files={"file": ("p.jpg", jpeg(c), "image/jpeg")})).json()["key"]
            for c in ((10, 20, 30), (40, 50, 60), (70, 80, 90))]
    new = {**FACTS, "building_id": b.json()["id"], "code": "RH-001", "photo_keys": keys,
           "video_key": await upload_video(api, nour, tmp_path), "price_egp": 3_900_000}
    not_ready = await api.http.post(UNITS, headers=nour, json=new)
    assert not_ready.status_code == 409 and "مستني أول مستند" in not_ready.json()["error"]["message_ar"]

    await make_ready(api.db, "RH")
    await make_ready(api.db, "RR")
    assert (await api.http.post(UNITS, headers=nour, json={**new, "code": "A-001"})).status_code == 422
    r = await api.http.post(UNITS, headers=nour, json=new)
    assert r.status_code == 201, r.text
    rent = await api.http.post(UNITS, headers=nour, json={**new, "building_id": rent_building["id"],
                                                          "code": "RR-001"})
    assert rent.status_code == 422 and "شروط الإيجار" in rent.json()["error"]["message_ar"]   # its terms (R1)

    listed = (await api.http.get(UNITS, headers=nour, params={"project": "RH"})).json()
    assert [(row["code"], row["project"], row["project_ar"]) for row in listed["rows"]] == \
        [("RH-001", "RH", "ريحانة · تمليك")]
    assert (await api.http.get(f"{UNITS}/choices", headers=nour, params={"project": "RH"})).json()["next_code"] == \
        "RH-002"
    everyone = (await api.http.get(UNITS, headers=nour)).json()
    assert everyone["total"] == 201                                                 # 200 seeded + RH-001

    blocked = await api.http.post(f"{PROJECTS}/RH/delete", headers=admin, json={"confirm": SALE["name"]})
    assert blocked.status_code == 409 and "إعلانات" in blocked.json()["error"]["message_ar"]


async def test_rent_flats_are_never_offered_as_flats_to_buy(api: Api, clean: None) -> None:
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    await api.http.post(PROJECTS, headers=admin, json=RENT)
    async with api.db.session() as s:                         # a listed rent flat (its own form comes next batch)
        phase_id = await s.scalar(select(Phase.id).join(Project).where(Project.code == "RR"))
        building = Building(phase_id=phase_id, code="A")
        s.add(building)
        await s.flush()
        s.add(Unit(code="RR-001", building_id=building.id, unit_type_code=UnitTypeCode.APARTMENT_2BR, floor=2,
                   area_m2=120, view=ViewType.GARDEN, finishing=Finishing.FULLY_FINISHED,
                   delivery_date=date(2026, 1, 1), status=UnitStatus.AVAILABLE))
        await s.commit()
        await s.execute(update(Unit).where(Unit.code == "RR-001").values(listed_at=Unit.created_at))
        await s.commit()
        codes = {u.code for u in await UnitRepository(s).search_available(UnitSearch())}
    assert "RR-001" not in codes and "A-019" in codes


async def test_editing_a_project_all_but_its_market_and_prefix(api: Api, clean: None) -> None:
    _, nour = await rep(api, "نور حسن", "01011111111")
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    await api.http.post(PROJECTS, headers=admin, json=SALE)
    await api.http.post(PROJECTS, headers=admin, json=RENT)
    edit = {"name": "ريحانة الجديدة", "developer": "ريحانة جروب", "governorate": "gharbia", "city": "طنطا",
            "area": "طريق طنطا", "total_area_feddan": "12.5", "construction": "ready", "delivery": "2026-01-31",
            "place": {"lat": "30.79", "lng": "31.0"}}
    assert (await api.http.patch(f"{PROJECTS}/RH", headers=nour, json=edit)).status_code == 403    # admins only
    taken = await api.http.patch(f"{PROJECTS}/RH", headers=admin, json={**edit, "name": RENT["name"]})
    assert taken.status_code == 409
    late = await api.http.patch(f"{PROJECTS}/RH", headers=admin, json={**edit, "construction": "off_plan"})
    assert late.status_code == 422 and "عدّى" in late.json()["error"]["message_ar"]
    r = await api.http.patch(f"{PROJECTS}/rh", headers=admin, json=edit)
    assert r.status_code == 200, r.text
    row = r.json()
    assert (row["code"], row["prefix"], row["market"], row["name"], row["developer"], row["governorate_ar"]) == \
        ("RH", "RH", "sale", "ريحانة الجديدة", "ريحانة جروب", "الغربية")
    assert (row["city"], row["area"], row["total_area_feddan"], row["construction"], row["delivery"]) == \
        ("طنطا", "طريق طنطا", 12.5, "ready", "2026-01-31")
    assert row["pin"] == {"lat": 30.79, "lng": 31.0}
    async with api.db.session() as s:
        pct = await s.scalar(select(Phase.construction_pct).join(Project).where(Project.code == "RH"))
    assert pct == 100
    rent = await api.http.patch(f"{PROJECTS}/RR", headers=admin,
                                json={**edit, "name": "ريحانة · إيجار", "construction": None, "delivery": None,
                                      "place": None})
    assert rent.status_code == 200 and rent.json()["construction"] is None and rent.json()["pin"] is None
    nothing = await api.http.patch(f"{PROJECTS}/NOPE", headers=admin, json=edit)
    assert nothing.status_code == 404


async def test_deleting_a_project(api: Api, clean: None) -> None:
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    await api.http.post(PROJECTS, headers=admin, json=RENT)
    url = f"{PROJECTS}/RR/delete"
    assert (await api.http.post(url, headers=admin, json={"confirm": "ريحانة"})).status_code == 422
    await make_ready(api.db, "RR")
    has_docs = await api.http.post(url, headers=admin, json={"confirm": RENT["name"]})
    assert has_docs.status_code == 409 and "مستندات" in has_docs.json()["error"]["message_ar"]
    async with api.db.session() as s:
        await s.execute(delete(Document).where(Document.project_id == select(Project.id).where(
            Project.code == "RR").scalar_subquery()))
        await s.commit()
    assert (await api.http.post(url, headers=admin, json={"confirm": f"  {RENT['name']} "})).status_code == 204
    assert [p["code"] for p in (await api.http.get(PROJECTS, headers=admin)).json()["rows"]] == ["DALEEL"]
    main = await api.http.post(f"{PROJECTS}/DALEEL/delete", headers=admin, json={"confirm": "دليل"})
    assert main.status_code == 409 and "الأساسي" in main.json()["error"]["message_ar"]
