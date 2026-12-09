"""A trained lead-score version on disk, and how it scores (batch L1).

    <models_dir>/<version>/
        model.txt         the LightGBM trees, in LightGBM's own text format (no pickle: loading runs no code)
        calibrator.json   the isotonic map from the trees' raw probability to a real one
        meta.json         the features it was trained on (and their fingerprint), the bands, the metrics, the versions
        report.md         the training report, in Arabic

A version whose feature list is not today's is refused on load: a model must never be handed numbers in an order it
was not trained on.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np

from daleel.domain.enums import LeadBand

from .features import FEATURES
from .reasons import reasons


def features_fingerprint(names: tuple[str, ...] = FEATURES) -> str:
    return hashlib.sha256("|".join(names).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Bands:
    """Hot: the top `hot_share` of the leads scored together AND at least `hot_min`; warm likewise, below it."""
    hot_share: float
    hot_min: float
    warm_share: float
    warm_min: float

    def assign(self, probs: np.ndarray) -> list[LeadBand]:
        n = len(probs)
        if n == 0:
            return []
        order = np.argsort(-probs, kind="stable")
        rank = np.empty(n, dtype=np.int64)
        rank[order] = np.arange(n)
        hot_n = max(1, round(n * self.hot_share))
        warm_n = max(hot_n, round(n * self.warm_share))
        out = []
        for p, k in zip(probs, rank, strict=True):
            if k < hot_n and p >= self.hot_min:
                out.append(LeadBand.HOT)
            elif k < warm_n and p >= self.warm_min:
                out.append(LeadBand.WARM)
            else:
                out.append(LeadBand.COLD)
        return out


class Calibrator:
    """Isotonic regression, kept as its breakpoints (applied with a plain interpolation)."""

    def __init__(self, x: list[float], y: list[float]) -> None:
        self.x = np.asarray(x, dtype=np.float64)
        self.y = np.asarray(y, dtype=np.float64)

    def __call__(self, raw: np.ndarray) -> np.ndarray:
        if self.x.size == 0:
            return raw
        return np.asarray(np.clip(np.interp(raw, self.x, self.y), 0.0, 1.0), dtype=np.float64)

    def to_json(self) -> dict[str, list[float]]:
        return {"x": [float(v) for v in self.x], "y": [float(v) for v in self.y]}    # full precision: loads the same


@dataclass(frozen=True)
class Scored:
    probability: float
    band: LeadBand
    reasons_for: list[str]
    reasons_against: list[str]
    contributions: dict[str, float]          # the biggest ones, by feature (raw units), for the record


@dataclass(frozen=True)
class Explanation:
    bias: float                              # the average lead's log-odds (SHAP's base value)
    contributions: np.ndarray                # one per feature, in FEATURES order
    raw: float                               # the trees' probability
    probability: float                       # after calibration


class LeadScoreModel:
    def __init__(self, booster: lgb.Booster, calibrator: Calibrator, meta: dict[str, Any]) -> None:
        self.booster = booster
        self.calibrator = calibrator
        self.meta = meta
        b = meta["bands"]
        self.bands = Bands(b["hot_share"], b["hot_min"], b["warm_share"], b["warm_min"])

    @property
    def version(self) -> str:
        return str(self.meta["version"])

    # ------------------------------------------------------------------------------------------------ disk
    def save(self, folder: Path, report_md: str | None = None) -> Path:
        folder.mkdir(parents=True, exist_ok=False)
        self.booster.save_model(str(folder / "model.txt"))
        (folder / "calibrator.json").write_text(json.dumps(self.calibrator.to_json()), encoding="utf-8")
        (folder / "meta.json").write_text(json.dumps(self.meta, ensure_ascii=False, indent=2), encoding="utf-8")
        if report_md is not None:
            (folder / "report.md").write_text(report_md, encoding="utf-8")
        return folder

    @classmethod
    def load(cls, folder: Path) -> LeadScoreModel:
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        if tuple(meta["features"]) != FEATURES or meta["features_fingerprint"] != features_fingerprint():
            raise ValueError(f"lead-score model {meta.get('version')} was trained on other features: retrain it")
        cal = json.loads((folder / "calibrator.json").read_text(encoding="utf-8"))
        booster = lgb.Booster(model_file=str(folder / "model.txt"))
        return cls(booster, Calibrator(cal["x"], cal["y"]), meta)

    # ------------------------------------------------------------------------------------------------ scoring
    def raw(self, X: np.ndarray) -> np.ndarray:
        return np.asarray(self.booster.predict(X, num_iteration=self.booster.best_iteration or None))

    def probability(self, X: np.ndarray) -> np.ndarray:
        return self.calibrator(self.raw(X))

    def explain(self, x: np.ndarray) -> Explanation:
        """One lead's SHAP values: what every feature added to (or took from) its score, in the trees' log-odds.
        bias + the sum of the contributions = the trees' raw log-odds; the calibration then makes it a probability."""
        row = x.reshape(1, -1)
        contrib = np.asarray(self.booster.predict(row, pred_contrib=True,
                                                  num_iteration=self.booster.best_iteration or None))[0]
        raw = float(self.raw(row)[0])
        return Explanation(bias=float(contrib[-1]), contributions=contrib[:-1].astype(np.float64), raw=raw,
                           probability=float(self.calibrator(np.array([raw]))[0]))

    def score(self, X: np.ndarray, top: int = 3) -> list[Scored]:
        """Score leads that are ranked together (all active leads at one moment): probabilities, bands, reasons."""
        if X.shape[0] == 0:
            return []
        probs = self.probability(X)
        bands = self.bands.assign(probs)
        contrib = np.asarray(self.booster.predict(X, pred_contrib=True,
                                                  num_iteration=self.booster.best_iteration or None))
        out = []
        for i in range(X.shape[0]):
            c = contrib[i, :-1]                       # the last column is the bias
            up, down = reasons(X[i], c, top)
            big = np.argsort(-np.abs(c))[:6]
            out.append(Scored(float(probs[i]), bands[i], up, down,
                              {FEATURES[j]: round(float(c[j]), 4) for j in big if abs(c[j]) >= 0.01}))
        return out
