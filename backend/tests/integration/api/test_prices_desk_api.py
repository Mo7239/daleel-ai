"""The team dashboard's "الأسعار" over HTTP: the board, a staff member's change waiting for an admin (the site keeps
the old price meanwhile), approving it into a new price list version, one waiting request per unit, an admin's own
change live after the final review, renewing a price's validity, rejecting, cancelling, and a request gone stale.
Real MySQL + Redis."""
from __future__ import annotations

from tests.integration.api.test_bookings_api import Api
from tests.integration.api.test_customers_desk_api import rep

PRICES = "/api/v1/staff/prices"


async def site_price(api: Api, headers: dict[str, str], code: str) -> object:
    card = (await api.http.get(f"/api/v1/units/{code}", headers=headers)).json()["card"]
    return card.get("price_egp")


async def test_staff_prepares_admin_approves_into_a_new_version(api: Api) -> None:
    _, nour = await rep(api, "نور حسن", "01011111111")
    _, boss = await rep(api, "محمد واصف", "01099999999", admin=True)
    _, salma = await api.customer(1)

    board = (await api.http.get(PRICES, params={"q": "A-019"}, headers=nour)).json()
    [row] = board["rows"]
    old = row["price"]
    assert old and row["listed"] is True and row["pending"] is None and row["until_ar"]

    draft = {"method": "percent", "unit_codes": ["A-019", "A-025"], "percent": "5", "reason": "زيادة الحديد"}
    review = (await api.http.post(f"{PRICES}/preview", headers=nour, json=draft)).json()
    assert review["goes_live_now"] is False and review["problems"] == []
    a019 = next(ln for ln in review["lines"] if ln["code"] == "A-019")
    assert a019["old"] == old and a019["new"] % 1000 == 0
    assert a019["diff_pct"] == round((a019["new"] - old) / old * 100, 1)

    r = await api.http.post(f"{PRICES}/requests", headers=nour, json=draft)
    assert r.status_code == 201, r.text
    req = r.json()
    assert req["status"] == "pending" and req["can_decide"] is False and req["can_cancel"] is True
    assert await site_price(api, salma, "A-019") == old                           # the site keeps the old price
    again = (await api.http.post(f"{PRICES}/preview", headers=nour, json=draft)).json()
    assert any("عليها طلب مستني" in p for p in again["problems"])                 # one waiting request per unit
    assert (await api.http.get(PRICES, params={"view": "pending"}, headers=nour)).json()["total"] == 2
    assert (await api.http.get(f"{PRICES}/counts", headers=boss)).json()["pending"] == 1
    assert (await api.http.post(f"{PRICES}/requests/{req['code']}/approve", headers=nour)).status_code == 403

    r = await api.http.post(f"{PRICES}/requests/{req['code']}/approve", headers=boss)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved" and r.json()["version"] == "v3" and r.json()["self_approved"] is False
    assert await site_price(api, salma, "A-019") == a019["new"]                   # live today
    after = (await api.http.get(PRICES, params={"q": "A-019"}, headers=nour)).json()["rows"][0]
    assert after["price"] == a019["new"] and after["open_ended"] is True
    prices = (await api.http.get("/api/v1/staff/units/A-019", headers=nour)).json()["prices"]
    assert [p["version"] for p in prices][:2] == ["v3", "v2"] and prices[0]["current"] is True
    assert prices[0]["approved_by"] == "محمد واصف"


async def test_admin_publishes_after_review_renews_and_staff_cancel_or_get_rejected(api: Api) -> None:
    _, nour = await rep(api, "نور حسن", "01011111111")
    _, boss = await rep(api, "محمد واصف", "01099999999", admin=True)

    fixed = {"method": "fixed", "prices": {"A-025": 9_000_000}, "reason": "سعر السوق", "valid_until": "2027-03-31"}
    assert (await api.http.post(f"{PRICES}/requests", headers=boss, json=fixed)).status_code == 409   # review first
    review = (await api.http.post(f"{PRICES}/preview", headers=boss, json=fixed)).json()
    assert review["goes_live_now"] is True and review["validity_ar"] == "لحد 31 مارس 2027"
    r = await api.http.post(f"{PRICES}/requests", headers=boss, json={**fixed, "confirmed": True})
    assert r.status_code == 201 and r.json()["status"] == "approved" and r.json()["self_approved"] is True
    row = (await api.http.get(PRICES, params={"q": "A-025"}, headers=nour)).json()["rows"][0]
    assert row["price"] == 9_000_000 and row["until_ar"] == "31 مارس 2027"

    renew = {"method": "renew", "unit_codes": ["A-025"], "reason": "تجديد"}
    r = await api.http.post(f"{PRICES}/requests", headers=boss, json={**renew, "confirmed": True})
    row = (await api.http.get(PRICES, params={"q": "A-025"}, headers=nour)).json()["rows"][0]
    assert row["price"] == 9_000_000 and row["open_ended"] is True                 # same price, open now

    big = {"method": "fixed", "prices": {"A-116": 99_000_000}, "reason": "غلطة"}
    review = (await api.http.post(f"{PRICES}/preview", headers=nour, json=big)).json()
    assert any("التغيير" in w for w in review["warnings"])                        # a warning, not a block
    code = (await api.http.post(f"{PRICES}/requests", headers=nour, json=big)).json()["code"]
    assert (await api.http.post(f"{PRICES}/requests/{code}/reject", headers=boss, json={"note": "x"})
            ).status_code == 422
    r = await api.http.post(f"{PRICES}/requests/{code}/reject", headers=boss, json={"note": "الرقم غلط"})
    assert r.json()["status"] == "rejected" and r.json()["decision_note"] == "الرقم غلط"

    code = (await api.http.post(f"{PRICES}/requests", headers=nour, json=big)).json()["code"]
    assert (await api.http.post(f"{PRICES}/requests/{code}/cancel", headers=boss)).status_code == 403
    assert (await api.http.post(f"{PRICES}/requests/{code}/cancel", headers=nour)).json()["status"] == "cancelled"
    tabs = (await api.http.get(f"{PRICES}/requests", params={"tab": "done"}, headers=nour)).json()
    assert {r["status"] for r in tabs["rows"]} >= {"approved", "rejected", "cancelled"}


async def test_a_request_whose_price_changed_goes_stale(api: Api) -> None:
    _, nour = await rep(api, "نور حسن", "01011111111")
    _, boss = await rep(api, "محمد واصف", "01099999999", admin=True)
    code = (await api.http.post(f"{PRICES}/requests", headers=nour,
                                json={"method": "percent", "unit_codes": ["A-131"], "percent": "-3",
                                      "reason": "تخفيض"})).json()["code"]
    r = await api.http.post("/api/v1/staff/units/A-131/status", headers=nour, json={"status": "reserved"})
    assert r.status_code == 200
    r = await api.http.post(f"{PRICES}/requests/{code}/approve", headers=boss)
    assert r.status_code == 409
    assert (await api.http.get(f"{PRICES}/requests/{code}", headers=boss)).json()["status"] == "stale"
