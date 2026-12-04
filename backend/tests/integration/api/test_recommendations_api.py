"""Recommendations phase 1 over HTTP (batch R1): the events the page sends, the home rows (a visitor's and a
customer's), "الأنسب ليك" on the units page, "وحدات شبيهة", and the synthetic customers — real MySQL + Redis."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from scripts.simulate_customers import count, plan, reset, write
from sqlalchemy import func, select

from daleel.db.models import Customer, InteractionEvent, LeadPreference, LeadUnit, Unit
from daleel.domain.catalog import UnitSearch
from daleel.domain.enums import FeedbackReason, InteractionKind, PreferenceField, PreferenceStatus, UnitFeedback
from daleel.services.catalog import CatalogService
from daleel.services.leads import ProjectDirectory, ensure_lead
from daleel.services.pricing import PricingService
from daleel.services.recommender import Item
from tests.integration.api.test_bookings_api import Api

EVENTS = "/api/v1/me/events"
HOME = "/api/v1/recommendations/home"
UNITS = "/api/v1/units"


async def all_units(api: Api) -> list[dict[str, Any]]:
    r = await api.http.get(UNITS, params={"page_size": 48})
    body = r.json()
    items: list[dict[str, Any]] = body["items"]
    for page in range(2, body["pages"] + 1):
        items += (await api.http.get(UNITS, params={"page_size": 48, "page": page})).json()["items"]
    return items


async def project_id(api: Api) -> Any:
    return await ProjectDirectory(api.db, api.container.settings.app.project_code).project_id()


async def say(api: Api, customer_id: Any, prefs: dict[PreferenceField, str]) -> None:
    """The customer told Daleel these (as the chat would save them)."""
    lead_id = await ensure_lead(api.db, customer_id, await project_id(api))
    async with api.db.session() as s:
        s.add_all(LeadPreference(lead_id=lead_id, field=f, value=v, status=PreferenceStatus.STATED,
                                 updated_at=datetime.now(UTC)) for f, v in prefs.items())
        await s.commit()


async def reject(api: Api, customer_id: Any, code: str, reason: FeedbackReason) -> None:
    lead_id = await ensure_lead(api.db, customer_id, await project_id(api))
    async with api.db.session() as s:
        unit_id = await s.scalar(select(Unit.id).where(Unit.code == code))
        now = datetime.now(UTC)
        s.add(LeadUnit(lead_id=lead_id, unit_id=unit_id, feedback=UnitFeedback.REJECTED, reason=reason,
                       first_shown_at=now, updated_at=now))
        await s.commit()


# ------------------------------------------------------------------------------------------------ events
async def test_the_page_sends_what_it_saw_and_did(api: Api) -> None:
    customer_id, salma = await api.customer(1)
    code = (await all_units(api))[0]["code"]
    r = await api.http.post(EVENTS, headers=salma, json={"events": [
        {"kind": "impression", "unit_code": code, "surface": "home:for_you", "position": 0,
         "reason": "في حدود ميزانيتك"},
        {"kind": "click", "unit_code": code.lower(), "surface": "home:for_you", "position": 0},
        {"kind": "dwell", "unit_code": code, "surface": "unit", "value": 99999},
        {"kind": "dwell", "unit_code": code, "surface": "unit"},                     # no seconds: skipped
        {"kind": "impression", "unit_code": "Z-999", "surface": "units"},            # unknown unit: skipped
        {"kind": "filter", "surface": "units", "filters": {"type": ["duplex"], "price_max": 9000000,
                                                            "garden": True, "evil": "<script>", "note": {"x": 1}}},
        {"kind": "filter", "filters": {"evil": "x"}},                                # nothing usable: skipped
    ]})
    assert r.status_code == 200 and r.json() == {"recorded": 4}
    async with api.db.session() as s:
        rows = (await s.execute(select(InteractionEvent.kind, InteractionEvent.surface, InteractionEvent.value,
                                       InteractionEvent.context)
                                .where(InteractionEvent.customer_id == customer_id)
                                .order_by(InteractionEvent.id))).all()
    kinds = [k for k, *_ in rows]
    assert kinds == [InteractionKind.IMPRESSION, InteractionKind.CLICK, InteractionKind.DWELL, InteractionKind.FILTER]
    assert rows[0][3] == {"position": 0, "reason": "في حدود ميزانيتك"}
    assert float(rows[2][2]) == 1800                                                  # capped at 30 minutes
    assert rows[3][1] == "units" and rows[3][3] == {"type": ["duplex"], "price_max": 9000000, "garden": True}


async def test_events_are_for_signed_in_customers_and_only_the_page_kinds(api: Api) -> None:
    _, salma = await api.customer(1)
    assert (await api.http.post(EVENTS, json={"events": [{"kind": "share", "unit_code": "A-001"}]})).status_code == 401
    bad: dict[str, Any]
    for bad in ({"events": []}, {"events": [{"kind": "view", "unit_code": "A-001"}]},      # views: the server's
                {"events": [{"kind": "favorite", "unit_code": "A-001"}]},                 # the heart: its own route
                {"events": [{"kind": "click", "unit_code": "A-001", "surface": "Home Page"}]},
                {"events": [{"kind": "click", "unit_code": "A-001"}] * 51}):
        assert (await api.http.post(EVENTS, headers=salma, json=bad)).status_code == 422, bad


# ------------------------------------------------------------------------------------------------ home
async def test_a_visitor_gets_the_shared_rows(api: Api) -> None:
    r = await api.http.get(HOME)
    assert r.status_code == 200
    body = r.json()
    assert body["personalized"] is False
    keys = [row["key"] for row in body["rows"]]
    assert keys == ["ready"]                                                # nobody has looked at anything yet
    ready = body["rows"][0]["cards"]
    assert 2 <= len(ready) <= 10 and all(c["reason_ar"] == "جاهزة للاستلام" for c in ready)

    _, salma = await api.customer(1)
    hot = [u["code"] for u in await all_units(api)][:3]
    await api.http.post(EVENTS, headers=salma, json={"events": [
        {"kind": "click", "unit_code": c, "surface": "units"} for c in hot for _ in range(3)]})
    api.container.recommendations.forget_shared()
    rows = {row["key"]: row for row in (await api.http.get(HOME)).json()["rows"]}
    assert [c["card"]["code"] for c in rows["popular"]["cards"]] == sorted(hot)    # equal heat: by code
    assert rows["popular"]["title_ar"] == "الأكتر مشاهدة الأسبوع ده"


async def test_a_customer_gets_rows_built_from_what_they_said_and_did(api: Api) -> None:
    customer_id, salma = await api.customer(1)
    units = await all_units(api)
    flats = [u for u in units if u["type_ar"] == "شقة 3 غرف" and u["price_egp"]]
    budget = sorted(u["price_egp"] for u in flats)[len(flats) // 2]
    await say(api, customer_id, {PreferenceField.BUDGET_TOTAL: str(budget),
                                 PreferenceField.UNIT_TYPE: "apartment_3br"})
    saved, opened, rejected = flats[0]["code"], flats[1]["code"], flats[2]["code"]
    assert (await api.http.put(f"/api/v1/me/favorites/{saved}", headers=salma)).status_code in (200, 204)
    await api.http.post(EVENTS, headers=salma, json={"events": [
        {"kind": "click", "unit_code": opened, "surface": "units"},
        {"kind": "dwell", "unit_code": opened, "surface": "unit", "value": 120}]})
    await reject(api, customer_id, rejected, FeedbackReason.VIEW)

    r = await api.http.get(HOME, headers=salma)
    body = r.json()
    assert r.status_code == 200 and body["personalized"] is True
    rows = {row["key"]: row for row in body["rows"]}
    assert next(iter(rows)) == "for_you" and "budget" in rows and "similar" in rows
    shown = {c["card"]["code"] for row in body["rows"] for c in row["cards"]}
    assert rejected not in shown                                              # "مش مناسبة" never comes back
    for_you = rows["for_you"]["cards"]
    assert all(c["reason_ar"] and 0 <= c["score"] <= 100 for c in for_you)
    assert sum(c["card"]["type_ar"] == "شقة 3 غرف" for c in for_you) >= len(for_you) // 2
    assert all(c["card"]["price_egp"] is None or c["card"]["price_egp"] <= budget
               for c in rows["budget"]["cards"])
    assert all(c["reason_ar"].startswith(("أقل من ميزانيتك", "في حدود ميزانيتك")) for c in rows["budget"]["cards"])
    assert all(c["reason_ar"].startswith("شبه ") for c in rows["similar"]["cards"])
    counts: dict[str, int] = {}
    for code in (c["card"]["code"] for row in body["rows"] for c in row["cards"]):
        counts[code] = counts.get(code, 0) + 1
    assert max(counts.values()) <= 2                                          # a unit in two rows at most


# ------------------------------------------------------------------------------------------------ the units page
async def test_for_you_reorders_the_same_units_and_never_hides_one(api: Api) -> None:
    customer_id, salma = await api.customer(1)
    await say(api, customer_id, {PreferenceField.UNIT_TYPE: "townhouse"})
    params: dict[str, str | int] = {"page_size": 48, "sort": "for_you"}
    mine = (await api.http.get(UNITS, params=params, headers=salma)).json()
    cheap = (await api.http.get(UNITS, params={"page_size": 48})).json()
    assert mine["total"] == cheap["total"]
    assert mine["items"][0]["type_ar"] == "تاون هاوس"
    assert mine["reasons"][mine["items"][0]["code"]] == "تاون هاوس زي ما طلبت"
    assert set(mine["reasons"]) <= {u["code"] for u in mine["items"]}

    filtered = (await api.http.get(UNITS, params=params | {"type": "apartment_2br"}, headers=salma)).json()
    assert filtered["total"] > 0 and {u["type_ar"] for u in filtered["items"]} == {"شقة غرفتين"}   # the filter wins

    visitor = (await api.http.get(UNITS, params=params)).json()                 # a visitor: the cheapest first
    assert [u["code"] for u in visitor["items"]] == [u["code"] for u in cheap["items"]] and visitor["reasons"] == {}
    assert (await api.http.get(UNITS, params={"sort": "random"})).status_code == 422


async def test_similar_units(api: Api) -> None:
    units = await all_units(api)
    target = next(u for u in units if u["type_ar"] == "دوبلكس")
    r = await api.http.get(f"{UNITS}/{target['code']}/similar")
    cards = r.json()["cards"]
    assert r.status_code == 200 and 1 <= len(cards) <= 8
    assert target["code"] not in {c["card"]["code"] for c in cards}
    assert cards[0]["card"]["type_ar"] == "دوبلكس" and all(c["reason_ar"] for c in cards)
    assert [c["score"] for c in cards] == sorted((c["score"] for c in cards), reverse=True)
    assert (await api.http.get(f"{UNITS}/Z-999/similar")).json() == {"cards": []}

    customer_id, salma = await api.customer(1)
    await reject(api, customer_id, cards[0]["card"]["code"], FeedbackReason.OTHER)
    mine = (await api.http.get(f"{UNITS}/{target['code']}/similar", headers=salma)).json()["cards"]
    assert cards[0]["card"]["code"] not in {c["card"]["code"] for c in mine}


# ------------------------------------------------------------------------------------------------ the simulator
async def test_synthetic_customers_are_written_marked_and_deleted(api: Api) -> None:
    real_id, _ = await api.customer(1)
    projects = ProjectDirectory(api.db, api.container.settings.app.project_code)
    found = await CatalogService(api.db, PricingService(api.db, api.container.clock), projects).browse(UnitSearch())
    sims = plan([Item.of(u) for u in found], customers=25, days=30, seed=9, now=datetime.now(UTC))
    made = await write(api.db, await project_id(api), sims)
    assert made["customers"] == 25 and made["events"] > 100 and made["favorites"] > 0
    assert await count(api.db) == 25
    async with api.db.session() as s:
        flags = (await s.execute(select(Customer.is_synthetic, Customer.verified_email, Customer.password_hash)
                                 .where(Customer.email == sims[0].email))).one()
    assert flags == (True, None, "!synthetic")
    r = await api.http.post("/api/v1/auth/login", json={"identifier": sims[0].email, "password": "!synthetic"})
    assert r.status_code == 401                                                # can never sign in

    api.container.recommendations.forget_shared()
    rows = {row["key"] for row in (await api.http.get(HOME)).json()["rows"]}
    assert "popular" in rows                                                    # their browsing is the heat

    assert await reset(api.db) == 25 and await count(api.db) == 0
    async with api.db.session() as s:
        left = await s.scalar(select(func.count()).select_from(InteractionEvent)
                              .where(InteractionEvent.customer_id.in_([x.id for x in sims])))
        assert left == 0 and await s.get(Customer, real_id) is not None          # real customers untouched
