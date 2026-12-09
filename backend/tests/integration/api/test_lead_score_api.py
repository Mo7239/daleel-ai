"""The ML lead score over HTTP (batch L2): trained versions are found on disk and registered; one that failed its
test can't be used; an admin activates one; a run scores the real active leads — the keen customer above the quiet
one, with Arabic reasons from the SHAP values — and writes again only what changed; the team reads a customer's score,
its history and its full SHAP breakdown (the bias and the contributions add up to the score); a customer who has
bought is no longer scored; admins only where it says so. Real MySQL + Redis."""
from __future__ import annotations

import json
import math
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import update

from daleel.core.config import LeadScoreSettings
from daleel.db.models import Customer, InteractionEvent, LeadPreference, Unit
from daleel.domain.enums import InteractionKind, PreferenceField, PreferenceStatus
from daleel.ml.lead_score.model import Bands
from daleel.ml.lead_score.simulate import Simulator, demo_units
from daleel.ml.lead_score.train import train
from daleel.services.leads import ProjectDirectory, ensure_lead
from tests.integration.api.test_bookings_api import Api
from tests.integration.api.test_customers_desk_api import rep

BASE = "/api/v1/staff/lead-score"
UNITS = "/api/v1/staff/units"


@pytest.fixture(scope="module")
def models(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Two versions on disk: one that passed its test, and a copy marked as having failed it."""
    root = tmp_path_factory.mktemp("lead_score")
    market = Simulator(demo_units(), seed=5).run(customers=4000, days=270)
    result = train(market, bands=Bands(0.10, 0.15, 0.30, 0.05), version="ls-good")
    assert result.report["fit_to_use"]
    result.model.save(root / "ls-good", result.report_md)
    shutil.copytree(root / "ls-good", root / "ls-weak")
    meta = json.loads((root / "ls-weak" / "meta.json").read_text(encoding="utf-8"))
    meta.update(version="ls-weak", fit_to_use=False, trained_at="2026-01-01T00:00:00+00:00")
    (root / "ls-weak" / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return root


async def test_versions_scoring_and_why(api: Api, models: Path) -> None:
    api.container.lead_score._cfg = LeadScoreSettings(models_dir=str(models))   # this test's own versions
    _, nour = await rep(api, "نور حسن", "01011111111")
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)

    # the versions: found on disk, none active yet, nothing to score
    assert (await api.http.get(BASE, headers=nour)).status_code == 403
    page = (await api.http.get(BASE, headers=admin)).json()
    assert [(v["version"], v["active"], v["fit_to_use"]) for v in page["versions"]] == [
        ("ls-good", False, True), ("ls-weak", False, False)]
    assert page["active"] is None and page["scored_now"] == {"hot": 0, "warm": 0, "cold": 0}
    assert (await api.http.post(f"{BASE}/run", headers=admin)).status_code == 409
    r = await api.http.post(f"{BASE}/versions/ls-weak/activate", headers=admin)
    assert r.status_code == 409 and "ماغلبش القاعدة" in r.json()["error"]["message_ar"]
    assert (await api.http.post(f"{BASE}/versions/ls-nope/activate", headers=admin)).status_code == 404
    r = await api.http.post(f"{BASE}/versions/ls-good/activate", headers=admin)
    assert r.status_code == 200 and r.json()["active"]
    page = (await api.http.get(BASE, headers=admin)).json()
    assert page["active"]["version"] == "ls-good" and page["horizon_days"] == 30
    assert page["compared"]["model"]["roc_auc"] > page["compared"]["rule"]["roc_auc"]
    assert [b["band"] for b in page["bands"]] == ["hot", "warm", "cold"]
    assert page["importance"][0]["label_ar"] and page["importance"][0]["mean_abs_shap"] > 0   # SHAP importance
    assert page["report_md"].startswith("# تقرير موديل تقييم العملاء")

    # two real customers: one keen (back to one unit, a heart, "اسأل دليل", a budget, buying soon), one quiet
    salma_id, _ = await api.customer(1)
    omar_id, _ = await api.customer(2)
    project = await ProjectDirectory(api.db, api.container.settings.app.project_code).project_id()
    salma_lead = await ensure_lead(api.db, salma_id, project)
    await ensure_lead(api.db, omar_id, project)
    now = datetime.now(UTC)
    async with api.db.session() as s:
        await s.execute(update(Customer).where(Customer.id == salma_id).values(full_name="سلمى فؤاد"))
        unit = (await s.execute(Unit.__table__.select().where(Unit.code == "A-116"))).first()
        assert unit is not None
        for d in (1, 2, 3, 5):
            s.add(InteractionEvent(customer_id=salma_id, unit_id=unit.id, kind=InteractionKind.CLICK,
                                   occurred_at=now - timedelta(days=d)))
            s.add(InteractionEvent(customer_id=salma_id, unit_id=unit.id, kind=InteractionKind.DWELL,
                                   value=180, occurred_at=now - timedelta(days=d)))
        s.add(InteractionEvent(customer_id=salma_id, unit_id=unit.id, kind=InteractionKind.FAVORITE,
                               occurred_at=now - timedelta(days=2)))
        s.add(InteractionEvent(customer_id=salma_id, unit_id=unit.id, kind=InteractionKind.ASK_DALEEL,
                               occurred_at=now - timedelta(days=1)))
        s.add(InteractionEvent(customer_id=omar_id, kind=InteractionKind.FILTER, occurred_at=now - timedelta(days=9)))
        for field, value in ((PreferenceField.BUDGET_TOTAL, "9000000"), (PreferenceField.PURCHASE_TIMELINE, "1"),
                             (PreferenceField.UNIT_TYPE, "apartment_3br")):
            s.add(LeadPreference(lead_id=salma_lead, field=field, value=value, status=PreferenceStatus.STATED,
                                 updated_at=now - timedelta(days=1)))
        await s.commit()

    run = (await api.http.post(f"{BASE}/run", headers=admin)).json()
    assert run["version"] == "ls-good" and run["scored"] >= 2 and run["written"] == run["scored"]
    again = (await api.http.post(f"{BASE}/run", headers=admin)).json()
    assert again["scored"] == run["scored"] and again["written"] == 0             # nothing changed: nothing written

    leads = (await api.http.get(f"{BASE}/leads", headers=nour)).json()
    by = {x["customer_id"]: x for x in leads}
    salma, omar = by[str(salma_id)], by[str(omar_id)]
    assert salma["probability"] > omar["probability"]
    assert salma["name"] == "سلمى فؤاد" and salma["band_ar"] in ("ساخن", "دافي", "بارد")
    assert salma["reasons_for"] and all(any("؀" <= ch <= "ۿ" for ch in t) for t in salma["reasons_for"])

    story = (await api.http.get(f"{BASE}/customers/{salma_id}", headers=nour)).json()["leads"][0]
    assert story["latest"]["probability"] == salma["probability"] and len(story["history"]) == 1
    shap = story["explained"]
    assert len(shap["features"]) == 39
    assert shap["features"][0]["label_ar"]
    assert abs(shap["bias"] + sum(f["contribution"] for f in shap["features"]) - shap["raw_log_odds"]) < 0.01
    assert [abs(f["contribution"]) for f in shap["features"]] == sorted(
        (abs(f["contribution"]) for f in shap["features"]), reverse=True)            # biggest effect first
    favs = next(f for f in shap["features"] if f["feature"] == "favorites_30")
    assert favs["value"] == 1
    assert next(f for f in shap["features"] if f["feature"] == "investor")["value"] is None   # not known
    assert math.isclose(shap["probability"], salma["probability"], abs_tol=0.02)

    # the customers list carries each one's score, and the admin's insights take their hottest from the model
    rows = (await api.http.get("/api/v1/staff/customers", headers=nour)).json()["rows"]
    mine = next(r for r in rows if r["id"] == str(salma_id))
    assert (mine["score"], mine["band"]) == (salma["probability"], salma["band"])
    insights = (await api.http.get("/api/v1/staff/insights", params={"period": "7d"}, headers=admin)).json()
    assert insights["customers"]["hot_source"] == "model"
    top = insights["customers"]["hot"][0]
    assert top["customer_id"] == str(salma_id) and top["probability"] == salma["probability"]
    assert top["signals_ar"] == salma["reasons_for"]

    # she bought: no longer scored
    r = await api.http.post(f"{UNITS}/A-116/status", headers=nour,
                            json={"status": "sold", "customer_id": str(salma_id)})
    assert r.status_code == 200
    after = (await api.http.post(f"{BASE}/run", headers=admin)).json()
    assert after["scored"] == run["scored"] - 1
    assert (await api.http.get(f"{BASE}/customers/{salma_id}", headers=nour)).status_code == 200
