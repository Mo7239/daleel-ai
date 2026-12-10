"""Recommendations across markets over HTTP (batch R3): the home page follows the markets a customer is after —
renting only, then renting and buying, then buying only once renting fades, then land — a visitor sees every
market, "الأنسب ليك" works on the rent and land pages, and "وحدات شبيهة" of a flat for rent speaks in monthly rent.
Real MySQL + Redis, on flats and plots made the way the team makes them (over HTTP)."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from daleel.db.models import InteractionEvent, Unit
from daleel.domain.enums import InteractionKind, Market
from daleel.services.search_trail import SearchTrail
from tests.integration.api.test_bookings_api import Api
from tests.integration.api.test_customers_desk_api import rep
from tests.integration.api.test_lands_api import _plot
from tests.integration.api.test_rentals_api import _flat, clean  # noqa: F401  (the fixture)
from tests.integration.api.test_units_desk_api import UNITS as STAFF_UNITS

HOME = "/api/v1/recommendations/home"
UNITS = "/api/v1/units"
RENTALS = ("RR-001", "RR-002", "RR-003")
PLOTS = ("MG-001", "MG-002", "MG-003")
pytestmark = pytest.mark.usefixtures("clean")


async def _listings(api: Api, tmp_path: Path) -> None:
    """Three flats for rent in ريحانة (free since December 1st) and three plots in أرض الجامعة."""
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    flat = {**await _flat(api, admin, tmp_path), "delivery_date": "2026-12-01"}
    for code, rent, furnishing in (("RR-001", 8_500, "furnished"), ("RR-002", 9_000, "unfurnished"),
                                   ("RR-003", 12_000, "semi_furnished")):
        body = {**flat, "code": code, "price_egp": rent, "rent": {**flat["rent"], "furnishing": furnishing}}
        assert (await api.http.post(STAFF_UNITS, headers=admin, json=body)).status_code == 201
    plot = {**await _plot(api, admin, tmp_path), "delivery_date": "2026-12-01"}
    for code, price, use in (("MG-001", 5_400_000, "residential"), ("MG-002", 5_700_000, "residential"),
                             ("MG-003", 6_600_000, "commercial")):
        body = {**plot, "code": code, "price_egp": price, "land": {**plot["land"], "land_use": use}}
        assert (await api.http.post(STAFF_UNITS, headers=admin, json=body)).status_code == 201


async def opened(api: Api, customer_id: uuid.UUID, codes: tuple[str, ...] | list[str], *, days_ago: float = 0,
                 times: int = 1) -> None:
    """The customer opened these units `times` times each, `days_ago` days ago (written as the page would)."""
    at = datetime.now(UTC) - timedelta(days=days_ago)
    async with api.db.session() as s:
        ids = dict((await s.execute(select(Unit.code, Unit.id).where(Unit.code.in_(codes)))).all())
        s.add_all(InteractionEvent(customer_id=customer_id, kind=InteractionKind.CLICK, unit_id=ids[c],
                                   surface="units", occurred_at=at) for c in codes for _ in range(times))
        await s.commit()


async def home(api: Api, headers: dict[str, str] | None = None) -> list[dict[str, Any]]:
    r = await api.http.get(HOME, headers=headers or {})
    assert r.status_code == 200, r.text
    rows: list[dict[str, Any]] = r.json()["rows"]
    return rows


def markets(rows: list[dict[str, Any]]) -> list[str]:
    """The markets the rows hold, in the order they first appear ("continue" holds any)."""
    seen: list[str] = []
    for row in rows:
        if row["market"] and row["market"] not in seen:
            seen.append(row["market"])
    return seen


async def test_a_visitor_sees_every_market(api: Api, tmp_path: Path) -> None:
    await _listings(api, tmp_path)
    rows = await home(api)
    assert [r["key"] for r in rows] == ["ready", "available_rent", "available_land"]
    assert [r["title_ar"] for r in rows[1:]] == ["أقرب شقق متاحة للسكن", "أقرب أراضي متاحة"]
    assert {c["card"]["code"] for c in rows[1]["cards"]} == set(RENTALS)
    assert all(c["reason_ar"] == "متاحة دلوقتي" for c in rows[1]["cards"])


async def test_the_home_page_follows_the_markets_the_customer_is_after(api: Api, tmp_path: Path) -> None:
    await _listings(api, tmp_path)
    flats = [u["code"] for u in (await api.http.get(UNITS, params={"page_size": 8})).json()["items"]][:4]

    # renting only: the rows are flats for rent (and what they opened)
    renter, headers = await api.customer(1)
    await opened(api, renter, RENTALS, times=2)
    rows = await home(api, headers)
    assert markets(rows) == ["rent"]
    assert [r["key"] for r in rows][:2] == ["for_you_rent", "continue"]
    assert all(r["kind"] != "budget" for r in rows)                     # a month's rent is not a purchase budget

    # …then a look at flats to buy: both, renting first and in full, buying short
    await opened(api, renter, flats[:2])
    rows = await home(api, headers)
    assert markets(rows) == ["rent", "sale"]
    sale = [r["kind"] for r in rows if r["market"] == "sale"]
    assert sale and set(sale) <= {"for_you", "popular"}

    # renting a month ago, buying this week: renting has faded out
    buyer, headers = await api.customer(2)
    await opened(api, buyer, RENTALS, days_ago=30, times=2)
    await opened(api, buyer, flats, times=1)
    assert markets(await home(api, headers)) == ["sale"]

    # buying last week, land today: land is shown, and first
    turned, headers = await api.customer(3)
    await opened(api, turned, flats[:2], days_ago=7, times=2)
    await opened(api, turned, PLOTS, times=2)
    rows = await home(api, headers)
    assert markets(rows) == ["land", "sale"] and rows[0]["key"] == "for_you_land"

    # all three about as much: all three, each short
    everything, headers = await api.customer(4)
    await opened(api, everything, [*RENTALS[:2], *PLOTS[:2], *flats[:2]])
    rows = await home(api, headers)
    assert sorted(markets(rows)) == ["land", "rent", "sale"]
    assert {r["kind"] for r in rows} <= {"for_you", "continue", "popular"}


async def test_for_you_on_the_rent_and_land_pages(api: Api, tmp_path: Path) -> None:
    await _listings(api, tmp_path)
    customer_id, headers = await api.customer(1)
    await opened(api, customer_id, ["RR-003"], times=3)
    mine = (await api.http.get(UNITS, headers=headers,
                               params={"market": "rent", "sort": "for_you", "page_size": 48})).json()
    cheap = (await api.http.get(UNITS, params={"market": "rent", "page_size": 48})).json()
    assert mine["total"] == cheap["total"] == 3
    assert {u["code"] for u in mine["items"]} == set(RENTALS) and set(mine["reasons"]) <= set(RENTALS)
    lands = (await api.http.get(UNITS, headers=headers,
                                params={"market": "land", "sort": "for_you", "page_size": 48})).json()
    assert {u["code"] for u in lands["items"]} == set(PLOTS)


async def test_similar_rentals_speak_in_monthly_rent(api: Api, tmp_path: Path) -> None:
    await _listings(api, tmp_path)
    cards = (await api.http.get(f"{UNITS}/RR-001/similar")).json()["cards"]
    assert {c["card"]["code"] for c in cards} == {"RR-002", "RR-003"}            # flats for rent only
    reasons = {c["card"]["code"]: c["reason_ar"] for c in cards}
    assert reasons["RR-002"] == "أغلى بـ 500 جنيه في الشهر، فاضية"
    assert reasons["RR-003"] == "نص فرش"                                         # 41% dearer: the card says it
    plots = (await api.http.get(f"{UNITS}/MG-001/similar")).json()["cards"]
    assert plots[0]["card"]["code"] == "MG-002"                                  # the same use, the closest price
    assert {c["card"]["code"] for c in plots} == {"MG-002", "MG-003"}


async def test_telling_daleel_about_land_brings_land_home(api: Api, tmp_path: Path) -> None:
    """Batch R4: the customer browsed flats to buy, then asked Daleel for land in the chat — the model's
    search_lands call is noted, and land joins the home page at once (before any plot is opened)."""
    await _listings(api, tmp_path)
    flats = [u["code"] for u in (await api.http.get(UNITS, params={"page_size": 8})).json()["items"]][:3]
    customer_id, headers = await api.customer(1)
    await opened(api, customer_id, flats, times=4, days_ago=0.1)                  # 12 opens of flats to buy
    assert markets(await home(api, headers)) == ["sale"]
    assert await SearchTrail(api.db, api.container.clock).searched(customer_id, Market.LAND, "search_lands")
    assert markets(await home(api, headers)) == ["sale", "land"]                  # 4 of 16: a quarter
    why = await api.container.recommendations.interest(customer_id)
    assert [(m.value, full) for m, full in why.shown] == [("sale", True), ("land", False)]
    assert why.notes[0].what == "searched in chat" and why.notes[0].unit_code is None

