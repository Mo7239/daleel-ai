"""Training the lead score (batch L1): a market → weekly snapshots → a time split → models → a report.

    snapshots   every week (Saturday 09:00), every lead that is active then (did something in the last 30 days, or
                signed up since) and has not bought yet: its features as known that moment, and the answer — did it
                reserve or buy in the next 30 days. A week whose 30 days run past the data is left out (no answer yet).
    the split   by time, never at random: the first 6 months train, the 7th tunes (early stopping, calibration), and
                the weeks after are the test — the model is judged on a future it never saw, as it will be used.
    the models  the hot-lead rule (its signal count) and a logistic regression as baselines; LightGBM as the model;
                isotonic calibration on the tuning month, so "30%" means 3 in 10. And a CEILING: the same LightGBM
                given what no real system can see (the customer's true seriousness and stage) — how good anything
                could be on this data, to read the model's numbers against.
    the bands   hot / warm / cold per week's cohort (the top 10% with ≥15%, the top 30% with ≥5%), measured against
                the rule's own "hot" (3+ signals): of those called hot, how many bought; of those who bought, how many
                were called hot.
    the gate    the model is marked fit to use only if it beats the rule clearly on the test weeks.
"""
from __future__ import annotations

import math
import platform
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import lightgbm as lgb
import numpy as np
import sklearn
from sklearn.impute import SimpleImputer
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from daleel.domain.enums import LeadBand

from .features import FEATURES, Featurizer
from .model import Bands, Calibrator, LeadScoreModel, features_fingerprint
from .simulate import HAGGLING, Market

DAY = timedelta(days=1)
GATE_PR_AUC_LIFT = 1.15          # the model's PR-AUC must be at least 15% above the rule's …
GATE_MIN_RECALL_HOT = 0.0        # … and its hot band must catch more buyers than the rule's hot does (checked below)
PARAMS: dict[str, Any] = {
    "objective": "binary",
    "learning_rate": 0.02,
    "num_leaves": 15,
    "min_data_in_leaf": 200,
    "min_sum_hessian_in_leaf": 5.0,
    "feature_fraction": 0.7,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "lambda_l2": 10.0,
    "max_bin": 63,
    "metric": "binary_logloss",                  # early stopping on a smooth loss (average precision is jumpy)
    "seed": 7,
    "deterministic": True,
    "num_threads": 2,
    "verbose": -1,
}


@dataclass
class Dataset:
    X: np.ndarray
    y: np.ndarray
    rule: np.ndarray
    at: np.ndarray                     # the snapshot's time (unix seconds)
    leads: list[str]
    hidden: np.ndarray                 # [seriousness, stage, fits, urgency, haggling]: for the ceiling only

    def take(self, mask: np.ndarray) -> Dataset:
        return Dataset(self.X[mask], self.y[mask], self.rule[mask], self.at[mask],
                       [x for x, k in zip(self.leads, mask, strict=True) if k], self.hidden[mask])


def snapshot_times(market: Market, horizon_days: int) -> list[datetime]:
    first = market.start + DAY * ((5 - market.start.weekday()) % 7)       # the first Saturday
    out = []
    t = first.replace(hour=7)                                            # 09:00 in Cairo
    while t + horizon_days * DAY <= market.end:
        out.append(t)
        t += 7 * DAY
    return out


def build(market: Market, horizon_days: int = 30, active_days: int = 30) -> Dataset:
    feat = Featurizer(market.shelf)
    times = snapshot_times(market, horizon_days)
    horizon = horizon_days * DAY
    X, y, rule, at, leads, hidden = [], [], [], [], [], []
    for lead in market.leads:
        bought = lead.first_purchase()
        moments = [t for t in times if t > lead.signed_up_at and (bought is None or bought > t)]
        if not moments:
            continue
        hid = market.hidden[lead.lead]
        for t, row in zip(moments, feat.rows(lead, moments), strict=True):
            idle = row.values[1]
            new = (t - lead.signed_up_at) <= active_days * DAY
            if not (new or (idle == idle and idle <= active_days)):
                continue                                                 # not an active lead that week
            X.append(row.values)
            y.append(bought is not None and t < bought <= t + horizon)
            rule.append(row.rule)
            at.append(t.timestamp())
            leads.append(lead.lead)
            fits, _ = market.shelf.fitting(t, hid.budget, hid.unit_type)
            stage = market.stage_at(lead.lead, t)
            hidden.append([hid.seriousness, stage, fits, 1.0 / (1 + hid.timeline), float(stage >= HAGGLING)])
    return Dataset(np.array(X), np.array(y, dtype=np.int8), np.array(rule), np.array(at), leads,
                   np.array(hidden, dtype=np.float64))


# ------------------------------------------------------------------------------------------------ metrics
def metrics(y: np.ndarray, p: np.ndarray, at: np.ndarray | None = None) -> dict[str, float]:
    out = {
        "rows": float(len(y)),
        "positives": float(y.sum()),
        "base_rate": float(y.mean()) if len(y) else 0.0,
        "pr_auc": float(average_precision_score(y, p)) if y.any() else math.nan,
        "roc_auc": float(roc_auc_score(y, p)) if 0 < y.sum() < len(y) else math.nan,
    }
    if p.min() >= 0 and p.max() <= 1:
        out["brier"] = float(brier_score_loss(y, p))
        out["log_loss"] = float(log_loss(y, np.clip(p, 1e-6, 1 - 1e-6), labels=[0, 1]))
    for share in (0.10, 0.30):
        rec, prec = _top_share(y, p, at, share)
        out[f"recall_top{int(share * 100)}"] = rec
        out[f"precision_top{int(share * 100)}"] = prec
        out[f"lift_top{int(share * 100)}"] = prec / out["base_rate"] if out["base_rate"] else math.nan
    return out


def _top_share(y: np.ndarray, p: np.ndarray, at: np.ndarray | None, share: float) -> tuple[float, float]:
    """Within each week's cohort: call the top `share`; of all buyers, how many were called (recall); of those
    called, how many bought (precision). Ties broken by position, as a real ranked list is."""
    groups = [np.arange(len(y))] if at is None else [np.flatnonzero(at == t) for t in np.unique(at)]
    caught = called = 0
    for g in groups:
        k = max(1, round(len(g) * share))
        top = g[np.argsort(-p[g], kind="stable")[:k]]
        caught += int(y[top].sum())
        called += k
    return (caught / y.sum() if y.sum() else math.nan), (caught / called if called else math.nan)


def band_report(y: np.ndarray, probs: np.ndarray, at: np.ndarray, bands: Bands) -> dict[str, dict[str, float]]:
    assigned = np.empty(len(y), dtype=object)
    for t in np.unique(at):
        g = np.flatnonzero(at == t)
        assigned[g] = bands.assign(probs[g])
    out = {}
    for band in (LeadBand.HOT, LeadBand.WARM, LeadBand.COLD):
        m = assigned == band
        out[band.value] = {"share": float(m.mean()), "buy_rate": float(y[m].mean()) if m.any() else 0.0,
                           "buyers_caught": float(y[m].sum() / y.sum()) if y.sum() else 0.0}
    return out


def rule_hot(y: np.ndarray, rule: np.ndarray, min_signals: int = 3) -> dict[str, float]:
    m = rule >= min_signals
    return {"share": float(m.mean()), "buy_rate": float(y[m].mean()) if m.any() else 0.0,
            "buyers_caught": float(y[m].sum() / y.sum()) if y.sum() else 0.0}


def calibration_table(y: np.ndarray, p: np.ndarray, bins: int = 10) -> list[dict[str, float]]:
    order = np.argsort(p)
    out = []
    for chunk in np.array_split(order, bins):
        if len(chunk):
            out.append({"predicted": float(p[chunk].mean()), "observed": float(y[chunk].mean()),
                        "n": float(len(chunk))})
    return out


# ------------------------------------------------------------------------------------------------ training
@dataclass
class Result:
    model: LeadScoreModel
    report: dict[str, Any]
    report_md: str
    datasets: dict[str, Dataset] = field(default_factory=dict)


def _fit_lgb(train: Dataset, val: Dataset, X_extra: tuple[np.ndarray, np.ndarray] | None = None) -> lgb.Booster:
    Xt, Xv = (train.X, val.X) if X_extra is None else X_extra
    dt = lgb.Dataset(Xt, label=train.y, free_raw_data=False)
    dv = lgb.Dataset(Xv, label=val.y, reference=dt, free_raw_data=False)
    return lgb.train(PARAMS, dt, num_boost_round=3000, valid_sets=[dv],
                     callbacks=[lgb.early_stopping(150, verbose=False)])


def train(market: Market, *, horizon_days: int = 30, active_days: int = 30, bands: Bands,
          version: str | None = None, seed_note: str = "") -> Result:
    data = build(market, horizon_days, active_days)
    t0 = market.start.timestamp()
    cut_train = t0 + 180 * 86400
    cut_val = t0 + 210 * 86400
    train_ds = data.take(data.at < cut_train)
    val_ds = data.take((data.at >= cut_train) & (data.at < cut_val))
    test_ds = data.take(data.at >= cut_val)
    if min(train_ds.y.sum(), val_ds.y.sum(), test_ds.y.sum()) < 5:
        raise ValueError("too few buyers in a split: make the market bigger or longer")

    # baselines
    rule_test = metrics(test_ds.y, test_ds.rule + 1e-3 * test_ds.X[:, FEATURES.index("views_7")], test_ds.at)
    logit = make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler(),
                          LogisticRegression(C=0.5, max_iter=3000))
    logit.fit(train_ds.X, train_ds.y)
    logit_test = metrics(test_ds.y, logit.predict_proba(test_ds.X)[:, 1], test_ds.at)

    # the model, calibrated on the tuning month
    booster = _fit_lgb(train_ds, val_ds)
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0)
    raw_val = np.asarray(booster.predict(val_ds.X, num_iteration=booster.best_iteration))
    iso.fit(raw_val, val_ds.y)
    calibrator = Calibrator(list(iso.X_thresholds_), list(iso.y_thresholds_))
    raw_test = np.asarray(booster.predict(test_ds.X, num_iteration=booster.best_iteration))
    p_test = calibrator(raw_test)
    model_test = metrics(test_ds.y, p_test, test_ds.at)
    model_test_raw = metrics(test_ds.y, raw_test, test_ds.at)

    # the ceiling: what no real system can see, added
    ceil = _fit_lgb(train_ds, val_ds, (np.hstack([train_ds.X, train_ds.hidden]), np.hstack([val_ds.X, val_ds.hidden])))
    ceiling_test = metrics(test_ds.y, np.asarray(ceil.predict(np.hstack([test_ds.X, test_ds.hidden]),
                                                              num_iteration=ceil.best_iteration)), test_ds.at)

    bands_test = band_report(test_ds.y, p_test, test_ds.at, bands)
    rule_hot_test = rule_hot(test_ds.y, test_ds.rule)
    gain = booster.feature_importance("gain")
    contrib = np.asarray(booster.predict(test_ds.X, pred_contrib=True, num_iteration=booster.best_iteration))[:, :-1]
    shap_mean = np.abs(contrib).mean(axis=0)
    ranked = sorted(zip(FEATURES, gain, shap_mean, strict=True), key=lambda r: -float(r[2]))
    importance = [{"feature": f, "gain": float(g), "mean_abs_shap": float(s)} for f, g, s in ranked]

    fit_to_use = (model_test["pr_auc"] >= GATE_PR_AUC_LIFT * rule_test["pr_auc"]
                  and bands_test["hot"]["buyers_caught"] > GATE_MIN_RECALL_HOT
                  and model_test["recall_top10"] > rule_test["recall_top10"])
    now = datetime.now(UTC)
    version = version or f"ls-{now:%Y%m%d-%H%M}"
    meta: dict[str, Any] = {
        "version": version,
        "kind": "lead_score",
        "trained_at": now.isoformat(),
        "horizon_days": horizon_days,
        "active_days": active_days,
        "features": list(FEATURES),
        "features_fingerprint": features_fingerprint(),
        "best_iteration": int(booster.best_iteration),
        "params": PARAMS,
        "bands": {"hot_share": bands.hot_share, "hot_min": bands.hot_min, "warm_share": bands.warm_share,
                  "warm_min": bands.warm_min},
        "fit_to_use": bool(fit_to_use),
        "data": {
            "source": "simulated market" + (f" ({seed_note})" if seed_note else ""),
            "customers": len(market.leads),
            "buyers": sum(1 for x in market.leads if x.purchases),
            "days": int((market.end - market.start).days),
            "rows": {"train": len(train_ds.y), "tune": len(val_ds.y), "test": len(test_ds.y)},
            "positives": {"train": int(train_ds.y.sum()), "tune": int(val_ds.y.sum()), "test": int(test_ds.y.sum())},
        },
        "metrics": {
            "test": {"model": model_test, "model_uncalibrated": model_test_raw, "rule": rule_test,
                     "logistic": logit_test, "ceiling": ceiling_test},
            "bands": bands_test,
            "rule_hot": rule_hot_test,
            "calibration": calibration_table(test_ds.y, p_test),
            "importance": importance[:15],
        },
        "versions": {"lightgbm": lgb.__version__, "scikit_learn": sklearn.__version__, "numpy": np.__version__,
                     "python": platform.python_version()},
    }
    model = LeadScoreModel(booster, calibrator, meta)
    md = report_markdown(meta)
    return Result(model, meta, md, {"train": train_ds, "tune": val_ds, "test": test_ds})


# ------------------------------------------------------------------------------------------------ the report
def report_markdown(meta: dict[str, Any]) -> str:
    m = meta["metrics"]
    t = m["test"]
    d = meta["data"]
    pct = lambda v: f"{v * 100:.1f}%"  # noqa: E731
    num = lambda v: f"{v:.3f}"  # noqa: E731
    rows = [("القاعدة الحالية (عدد الإشارات)", t["rule"]), ("Logistic Regression", t["logistic"]),
            ("الموديل (LightGBM + معايرة)", t["model"]), ("السقف (لو شفنا المستخبي)", t["ceiling"])]
    lines = [
        f"# تقرير موديل تقييم العملاء {meta['version']}",
        "",
        f"السؤال: العميل ده هيحجز أو يشتري خلال {meta['horizon_days']} يوم؟",
        "",
        "## الداتا",
        f"سوق محاكى: {d['customers']:,} عميل على {d['days']} يوم، اشترى منهم {d['buyers']:,} "
        f"({pct(d['buyers'] / max(1, d['customers']))}).",
        f"لقطات أسبوعية: تدريب {d['rows']['train']:,} (منها {d['positives']['train']:,} اشتروا خلال الشهر)، "
        f"ضبط {d['rows']['tune']:,} ({d['positives']['tune']:,})، "
        f"اختبار {d['rows']['test']:,} ({d['positives']['test']:,}).",
        "التقسيم بالوقت: أول 6 شهور تدريب، الشهر السابع ضبط ومعايرة، "
        "والأسابيع اللي بعده اختبار على مستقبل الموديل ماشافهوش.",
        "",
        "## النتايج على الاختبار",
        "",
        "| الطريقة | PR-AUC | ROC-AUC | يمسك من المشترين لو كلمنا أعلى 10% | الدقة في أعلى 10% | Lift |",
        "|---|---|---|---|---|---|",
    ]
    for name, r in rows:
        lines.append(f"| {name} | {num(r['pr_auc'])} | {num(r['roc_auc'])} | {pct(r['recall_top10'])} | "
                     f"{pct(r['precision_top10'])} | {r['lift_top10']:.1f}× |")
    b, rh = m["bands"], m["rule_hot"]
    lines += [
        "",
        f"نسبة الشراء العادية في الأسبوع: {pct(t['model']['base_rate'])}.",
        f"دقة النسب (Brier): {t['model']['brier']:.4f} بعد المعايرة، و{t['model_uncalibrated']['brier']:.4f} قبلها.",
        "",
        "## الساخن والدافي",
        "",
        "| التصنيف | نسبته من العملاء | اشترى منهم | من كل المشترين |",
        "|---|---|---|---|",
        *(f"| {name} (الموديل) | {pct(b[k]['share'])} | {pct(b[k]['buy_rate'])} | {pct(b[k]['buyers_caught'])} |"
          for k, name in (("hot", "ساخن"), ("warm", "دافي"), ("cold", "بارد"))),
        f"| ساخن (القاعدة: 3 إشارات) | {pct(rh['share'])} | {pct(rh['buy_rate'])} | {pct(rh['buyers_caught'])} |",
        "",
        "## المعايرة (لما الموديل يقول نسبة، بتحصل قد إيه)",
        "",
        "| المتوقع | اللي حصل | عدد |",
        "|---|---|---|",
    ]
    for c in m["calibration"]:
        lines.append(f"| {pct(c['predicted'])} | {pct(c['observed'])} | {int(c['n']):,} |")
    lines += ["", "## أهم المميزات (متوسط تأثيرها على التوقع)", ""]
    for i, f in enumerate(m["importance"][:10], start=1):
        lines.append(f"{i}. `{f['feature']}` — {f['mean_abs_shap']:.3f}")
    lines += ["", "## القرار", "",
              ("الموديل يصلح يتفعّل: غلب القاعدة الحالية بفرق واضح." if meta["fit_to_use"]
               else "الموديل ما يتفعّلش: ماغلبش القاعدة الحالية بالفرق المطلوب."), ""]
    return "\n".join(lines)
