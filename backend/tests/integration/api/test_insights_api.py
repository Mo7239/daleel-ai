"""The admin's "المؤشرات" over HTTP: every number comes from what was recorded — a unit sold and one reserved by
staff, a customer who keeps coming back to one unit, saves it and asks Daleel about it, a request past its time —
the headlines say what the numbers say, the period is respected, admins only. Real MySQL + Redis."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from daleel.db.models import Customer, HandoffTicket
from daleel.domain.enums import HandoffReason
from daleel.services.leads import ProjectDirectory, ensure_lead
from tests.integration.api.test_bookings_api import Api
from tests.integration.api.test_customers_desk_api import rep

INSIGHTS = "/api/v1/staff/insights"
UNITS = "/api/v1/staff/units"
EVENTS = "/api/v1/me/events"


async def test_the_page_tells_what_happened(api: Api) -> None:
    salma_id, salma = await api.customer(1)
    _, nour = await rep(api, "نور حسن", "01011111111")
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)

    before = (await api.http.get(INSIGHTS, params={"period": "7d"}, headers=admin)).json()
    stock_before = next(k for k in before["kpis"] if k["key"] == "stock_value")["value"]
    assert (await api.http.post(f"{UNITS}/A-019/status", headers=nour,
                                json={"status": "sold", "customer_id": str(salma_id)})).status_code == 200
    assert (await api.http.post(f"{UNITS}/A-025/status", headers=nour, json={"status": "reserved"})).status_code == 200
    assert (await api.http.put("/api/v1/me/favorites/A-116", headers=salma)).status_code in (200, 201, 204)
    r = await api.http.post(EVENTS, headers=salma, json={"events": [
        *[{"kind": "click", "unit_code": "A-116", "surface": "units", "position": 0} for _ in range(3)],
        {"kind": "ask_daleel", "unit_code": "A-116", "surface": "unit"},
        {"kind": "filter", "surface": "units", "filters": {"type": ["duplex"], "price_max": 9000000}},
    ]})
    assert r.status_code == 200
    lead_id = await ensure_lead(api.db, salma_id,
                                await ProjectDirectory(api.db, api.container.settings.app.project_code).project_id())
    now = datetime.now(UTC)
    async with api.db.session() as s:
        s.add(HandoffTicket(code="T-LATE001", lead_id=lead_id, reason=HandoffReason.HUMAN_REQUESTED, summary_ar="x",
                            sla_due_at=now - timedelta(hours=1), idempotency_key="T-LATE001",
                            created_at=now - timedelta(hours=3)))
        await s.commit()

    assert (await api.http.get(INSIGHTS, headers=nour)).status_code == 403                       # admins only
    assert (await api.http.get(INSIGHTS, params={"period": "year"}, headers=admin)).status_code == 422
    out = (await api.http.get(INSIGHTS, params={"period": "7d"}, headers=admin)).json()
    assert out["period_ar"] == "آخر 7 أيام"
    kpi = {k["key"]: k for k in out["kpis"]}
    assert len(out["kpis"]) == 8
    assert (kpi["sold"]["value"], kpi["reserved"]["value"]) == (1, 1)
    assert kpi["sales_value"]["value"] > 0 and kpi["sales_value"]["money"]
    assert kpi["stock_value"]["value"] < stock_before                     # two units left the market
    assert kpi["open_requests"]["value"] == 1 and kpi["open_requests"]["hint_ar"] == "1 متأخرة"
    assert len(kpi["sold"]["spark"]) == 7 and kpi["sold"]["spark"][-1] == 1      # one point a day, today last

    sales = out["sales"]
    assert sum(d["values"]["sold"] for d in sales["daily"]) == 1
    assert sum(t["count"] for t in sales["by_type"]) == 2
    assert sum(p["taken"] for p in sales["by_phase"]) >= 2

    customers = out["customers"]
    steps = {s["key"]: s["count"] for s in customers["funnel"]["steps"]}
    assert steps["signed_up"] >= 1 and steps["bought"] == 1 and steps["engaged"] >= 1
    top = customers["top_units"][0]
    assert (top["code"], top["views"], top["favorites"], top["asks"]) == ("A-116", 3, 1, 1)
    assert {f["key"] for f in customers["filters"]} == {"type", "price_max"}
    hot = customers["hot"][0]
    assert hot["customer_id"] == str(salma_id)
    assert hot["signals_ar"] == ["رجع لنفس الوحدة أكتر من مرة", "سأل دليل عن الوحدات مرة", "حفظ وحدة في المفضلة"]

    assert out["team"]["open_requests"] == 1 and out["team"]["late_requests"] == 1
    texts = [h["text_ar"] for h in out["headlines"]]
    assert texts[0] == "طلب عدّى ميعاده ومحدش استلمه لسه."   # the most urgent first, said as people say it
    assert any(t.startswith("أسخن عميل دلوقتي: ") for t in texts)
    assert all(h["tone"] in ("good", "watch", "info") for h in out["headlines"])

    async with api.db.session() as s:                                                 # a simulated customer
        s.add(Customer(full_name="سيم تجريبي", first_name="سيم", password_hash="!synthetic",
                       email="sim1@synthetic.daleel.invalid", is_synthetic=True))
        await s.commit()
    shown = (await api.http.get(INSIGHTS, params={"period": "7d"}, headers=admin)).json()
    assert shown["has_demo"] and not shown["demo"]
    assert next(k for k in shown["kpis"] if k["key"] == "new_customers")["value"] == 1        # not counted
    demo = (await api.http.get(INSIGHTS, params={"period": "7d", "demo": "true"}, headers=admin)).json()
    assert next(k for k in demo["kpis"] if k["key"] == "new_customers")["value"] == 2         # counted in on asking

    for period in ("today", "30d", "90d", "month"):
        r = await api.http.get(INSIGHTS, params={"period": period}, headers=admin)
        assert r.status_code == 200, (period, r.text)
        assert next(k for k in r.json()["kpis"] if k["key"] == "sold")["value"] == 1
