"""The team dashboard's "العروض" over HTTP: a discount offer prepared by staff (the list of recipients, one taken
off, the email itself), approved by an admin (sent by email to those who agreed; the site's price drops with the
old one kept for striking through), the click link, one-click unsubscribe, stopping it early, a price change on a
unit under an offer (it must say what happens to the offer), and the "sent in the last 3 days" mark.
Real MySQL + Redis."""
from __future__ import annotations

import re
import uuid

from sqlalchemy import update

from daleel.db.models import Customer
from tests.integration.api.test_bookings_api import Api
from tests.integration.api.test_customers_desk_api import rep

OFFERS = "/api/v1/staff/offers"
DRAFT = {"kind": "discount", "title": "خصم عمارة A", "unit_codes": ["A-019", "A-025"], "discount_pct": "5",
         "ends_on": "2027-01-31", "audience": "all"}


async def consenting(api: Api, n: int) -> tuple[uuid.UUID, dict[str, str]]:
    cid, headers = await api.customer(n)
    async with api.db.session() as s:
        await s.execute(update(Customer).where(Customer.id == cid).values(marketing_email=True))
        await s.commit()
    return cid, headers


async def card(api: Api, headers: dict[str, str], code: str) -> dict[str, object]:
    body: dict[str, object] = (await api.http.get(f"/api/v1/units/{code}", headers=headers)).json()["card"]
    return body


async def test_an_offer_from_draft_to_inbox_to_unsubscribe(api: Api) -> None:
    salma_id, salma = await consenting(api, 1)
    omar_id, _ = await consenting(api, 2)
    _, quiet = await api.customer(3)                                             # never agreed to offers
    _, nour = await rep(api, "نور حسن", "01011111111")
    _, boss = await rep(api, "محمد واصف", "01099999999", admin=True)
    before = (await card(api, salma, "A-019"))["price_egp"]
    assert isinstance(before, int)

    review = (await api.http.post(f"{OFFERS}/preview", headers=nour, json=DRAFT)).json()
    assert review["problems"] == [] and review["goes_live_now"] is False
    assert {r["id"] for r in review["recipients"]} == {str(salma_id), str(omar_id)}   # consent only
    a019 = next(ln for ln in review["lines"] if ln["code"] == "A-019")
    assert a019["price"] == before and a019["offer_price"] % 1000 == 0 and a019["offer_price"] < before
    assert "خصم 5%" in review["email_html"] and "وقّفها من هنا" in review["email_html"]
    big = (await api.http.post(f"{OFFERS}/preview", headers=nour, json={**DRAFT, "discount_pct": "15"})).json()
    assert big["warnings"] and big["problems"] == []                              # a warning, not a block
    assert (await api.http.post(f"{OFFERS}/preview", headers=nour, json={**DRAFT, "ends_on": None})
            ).status_code == 422                                                   # a discount needs its last day

    r = await api.http.post(OFFERS, headers=nour, json={**DRAFT, "removed": [str(omar_id)]})
    assert r.status_code == 201, r.text
    code = r.json()["code"]
    assert r.json()["status"] == "pending" and r.json()["stats"]["removed"] == 1
    assert (await card(api, salma, "A-019"))["price_egp"] == before                # nothing changes before approval
    again = (await api.http.post(f"{OFFERS}/preview", headers=nour, json=DRAFT)).json()
    assert any("عليها عرض تاني" in p for p in again["problems"])                 # one offer per unit

    api.mail.sent.clear()
    r = await api.http.post(f"{OFFERS}/{code}/approve", headers=boss)
    assert r.status_code == 200, r.text
    [(to, email, kind)] = api.mail.sent
    assert to.value == "u1@example.com" and kind == "offer" and "خصم 5%" in email.text
    offer = (await api.http.get(f"{OFFERS}/{code}", headers=boss)).json()
    assert offer["status"] == "live" and offer["stats"]["sent"] == 1 and offer["stats"]["removed"] == 1

    now = await card(api, salma, "A-019")
    assert now["price_egp"] == a019["offer_price"] and now["was_price_egp"] == before and now["offer_pct"] == 5.0
    assert now["offer_ends"] == "2027-01-31"
    assert (await card(api, quiet, "A-019"))["price_egp"] == a019["offer_price"]  # the site price is for everyone

    token = re.search(r"/offers/c/([0-9a-f]{32})", email.text)
    assert token
    r = await api.http.get(f"/api/v1/offers/c/{token.group(1)}", params={"u": "A-019"})
    assert r.status_code == 302 and r.headers["location"].endswith("/units/A-019")
    assert (await api.http.get(f"{OFFERS}/{code}", headers=boss)).json()["stats"]["clicked"] == 1
    unsub = re.search(r"/unsubscribe/([0-9a-f]{32})", email.text)
    assert unsub
    assert (await api.http.get(f"/api/v1/offers/unsubscribe/{unsub.group(1)}")).json()["subscribed"] is True
    assert (await api.http.post(f"/api/v1/offers/unsubscribe/{unsub.group(1)}")).json()["subscribed"] is False
    page = (await api.http.get(f"/api/v1/staff/customers/{salma_id}", headers=nour)).json()
    assert page["marketing_ar"] == "مش موافق على الرسايل التسويقية"

    assert (await api.http.post(f"{OFFERS}/{code}/stop", headers=nour)).status_code == 403
    assert (await api.http.post(f"{OFFERS}/{code}/stop", headers=boss)).json()["status"] == "stopped"
    assert (await card(api, salma, "A-019"))["price_egp"] == before               # back at once


async def test_a_price_change_under_an_offer_says_what_happens_to_it(api: Api) -> None:
    await consenting(api, 1)
    _, salma = await api.customer(4)
    _, nour = await rep(api, "نور حسن", "01011111111")
    _, boss = await rep(api, "محمد واصف", "01099999999", admin=True)
    r = await api.http.post(OFFERS, headers=boss, json={**DRAFT, "confirmed": True})
    assert r.status_code == 201 and r.json()["status"] == "live"

    change = {"method": "fixed", "prices": {"A-019": 9_900_000, "A-025": 9_000_000}, "reason": "سعر جديد"}
    review = (await api.http.post("/api/v1/staff/prices/preview", headers=nour, json=change)).json()
    assert len([p for p in review["problems"] if "اختار هيحصل فيه إيه" in p]) == 2
    assert review["lines"][0]["offer"]["discount_ar"] == "خصم 5%"
    choices = {"A-019": {"action": "drop"}, "A-025": {"action": "replace", "pct": "10"}}
    review = (await api.http.post("/api/v1/staff/prices/preview", headers=nour,
                                  json={**change, "offers": choices})).json()
    assert review["problems"] == [] and review["lines"][1]["offer_choice_ar"] == "عرض جديد: خصم 10%"
    code = (await api.http.post("/api/v1/staff/prices/requests", headers=nour,
                                json={**change, "offers": choices})).json()["code"]
    assert (await api.http.post(f"/api/v1/staff/prices/requests/{code}/approve", headers=boss)).status_code == 200

    a019 = await card(api, salma, "A-019")
    assert a019["price_egp"] == 9_900_000 and a019["was_price_egp"] is None     # out of the offer
    a025 = await card(api, salma, "A-025")
    assert a025["price_egp"] == 8_100_000 and a025["was_price_egp"] == 9_000_000 and a025["offer_pct"] == 10.0

    second = (await api.http.post(f"{OFFERS}/preview", headers=nour,
                                  json={**DRAFT, "kind": "new_units", "unit_codes": ["A-116"]})).json()
    assert [r["recent_ar"] for r in second["recipients"]] == ["اتبعتله عرض النهارده"]
