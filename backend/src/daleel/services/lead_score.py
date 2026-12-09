"""The ML lead score in the running system (batch L2): versions, scoring the real leads, and why.

    versions    every trained version folder (scripts/train_lead_score.py) is registered in model_version when the
                admin opens the model page; one is active at a time, chosen by an admin, and only one that passed
                its own test ("fit_to_use": it beat the hot-lead rule clearly). Nothing is scored before one is chosen.
    scoring     every hour (LEAD_SCORE__EVERY_MINUTES) and on an admin's "قيّم دلوقتي": every active lead — a real
                customer (not a guest, not simulated, not erased) in a sale project, who did something in the last
                30 days or joined since, and has not bought there — is read from the database (ml/lead_score/
                sources.py, the same records the model learned from), scored and banded together with the others,
                and written to lead_score with its reasons (from the SHAP values). A row is written only when
                something changed (the band, the probability by a point or more, the version) or a day went by: the
                history stays readable and the table small. Two API workers never score at once (a Redis lock).
    why         a lead's latest reasons (for / against), its score over time, and the full SHAP breakdown of its
                score right now: every feature, its value and what it added — the explanation behind the number.
The hot-lead RULE (services/hot_lead.py) stays the company's commitment and keeps opening its requests; the score
only ranks the leads.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import math
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import structlog
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import func, select, update

from daleel.core.clock import Clock
from daleel.core.config import LeadScoreSettings
from daleel.core.errors import Conflict, NotFound
from daleel.db.models import AuditLog, Customer, Lead, LeadScore, ModelVersion, Project
from daleel.db.session import Database
from daleel.domain.enums import ActorType, LeadBand, LeadStage, Market, ModelKind
from daleel.ml.lead_score.features import FEATURES, Featurizer
from daleel.ml.lead_score.model import LeadScoreModel
from daleel.ml.lead_score.reasons import LABELS_AR
from daleel.ml.lead_score.shelf import Shelf
from daleel.ml.lead_score.sources import histories, project_shelves

log = structlog.get_logger(__name__)
LOCK_KEY = "lead_score:run"
LOCK_SECONDS = 600
MOVE = 0.01                       # a new row when the probability moved by a point or more
STALE = timedelta(hours=24)       # … or a day went by
HISTORY_POINTS = 60

BAND_AR = {LeadBand.HOT: "ساخن", LeadBand.WARM: "دافي", LeadBand.COLD: "بارد"}


# ------------------------------------------------------------------------------------------------ output
class TestNumbers(BaseModel):
    pr_auc: float
    roc_auc: float
    recall_top10: float
    precision_top10: float
    brier: float | None = None


class BandNumbers(BaseModel):
    band: LeadBand
    label_ar: str
    share: float                  # of the leads scored together
    buy_rate: float               # of them, bought within the horizon
    buyers_caught: float          # of all buyers


class ImportanceOut(BaseModel):
    feature: str
    label_ar: str
    mean_abs_shap: float          # the feature's average share of a score (|SHAP|, log-odds) on the test weeks


class VersionOut(BaseModel):
    version: str
    trained_at: datetime
    active: bool
    fit_to_use: bool
    on_disk: bool
    model: TestNumbers | None
    rule: TestNumbers | None


class ModelPage(BaseModel):
    """GET /staff/lead-score: the active version in full, and every version."""
    active: VersionOut | None
    horizon_days: int | None
    data: dict[str, Any] | None
    compared: dict[str, TestNumbers]          # rule · logistic · model · ceiling, on the test weeks
    bands: list[BandNumbers]
    rule_hot: BandNumbers | None
    calibration: list[dict[str, float]]
    importance: list[ImportanceOut]
    report_md: str | None
    versions: list[VersionOut]
    last_run: datetime | None
    scored_now: dict[str, int]                # the latest band of every scored lead: hot / warm / cold


class RunOut(BaseModel):
    version: str
    scored: int
    written: int
    bands: dict[str, int]
    at: datetime


class LeadScoreOut(BaseModel):
    lead_id: uuid.UUID
    customer_id: uuid.UUID
    name: str
    project_code: str
    probability: float
    band: LeadBand
    band_ar: str
    reasons_for: list[str]
    reasons_against: list[str]
    scored_at: datetime
    version: str


class ScorePoint(BaseModel):
    at: datetime
    probability: float
    band: LeadBand


class ShapRow(BaseModel):
    feature: str
    label_ar: str
    value: float | None           # None: not known
    contribution: float           # log-odds added (+) or taken (−)


class Explained(BaseModel):
    probability: float            # calibrated, right now
    bias: float                   # the average lead (log-odds)
    raw_log_odds: float           # bias + every contribution
    features: list[ShapRow]       # biggest effect first


class CustomerScore(BaseModel):
    """GET /staff/lead-score/customers/{id}: the customer's leads (one per project), each with its story."""
    leads: list[LeadScoreDetail]


class LeadScoreDetail(BaseModel):
    latest: LeadScoreOut | None
    history: list[ScorePoint]
    explained: Explained | None


CustomerScore.model_rebuild()


# ------------------------------------------------------------------------------------------------ the desk
class LeadScoreDesk:
    def __init__(self, db: Database, clock: Clock, settings: LeadScoreSettings, redis: Redis) -> None:
        self._db = db
        self._clock = clock
        self._cfg = settings
        self._redis = redis
        self._model: LeadScoreModel | None = None

    @property
    def folder(self) -> Path:
        return Path(self._cfg.models_dir)

    # ------------------------------------------------------------------------------------------------ versions
    async def sync(self) -> None:
        """Register the version folders on disk that the database doesn't know yet."""
        found: dict[str, dict[str, Any]] = {}
        if self.folder.is_dir():
            for meta_file in sorted(self.folder.glob("*/meta.json")):
                try:
                    meta = json.loads(meta_file.read_text(encoding="utf-8"))
                    found[str(meta["version"])] = meta
                except (OSError, ValueError, KeyError):
                    log.warning("lead_score_bad_folder", folder=str(meta_file.parent))
        if not found:
            return
        async with self._db.session() as s:
            known = set(await s.scalars(select(ModelVersion.version).where(ModelVersion.kind == ModelKind.LEAD_SCORE)))
            for version, meta in found.items():
                if version in known:
                    continue
                s.add(ModelVersion(kind=ModelKind.LEAD_SCORE, version=version, artifact_uri=version,
                                   metrics=_summary(meta), is_active=False,
                                   trained_at=datetime.fromisoformat(meta["trained_at"])))
            await s.commit()

    async def page(self) -> ModelPage:
        await self.sync()
        async with self._db.session() as s:
            rows = list(await s.scalars(select(ModelVersion).where(ModelVersion.kind == ModelKind.LEAD_SCORE)
                                        .order_by(ModelVersion.trained_at.desc())))
            last_run = await s.scalar(select(func.max(LeadScore.scored_at)))
            latest = _latest_rows()
            counts = dict((await s.execute(select(LeadScore.band, func.count()).join(
                latest, (latest.c.lead_id == LeadScore.lead_id) & (latest.c.at == LeadScore.scored_at))
                .group_by(LeadScore.band))).all())
        versions = [self._version_out(r) for r in rows]
        active_row = next((r for r in rows if r.is_active), None)
        meta = self._meta(active_row.artifact_uri) if active_row else None
        active = next((v for v in versions if v.active), None)
        if meta is None:
            return ModelPage(active=active, horizon_days=None, data=None, compared={}, bands=[], rule_hot=None,
                             calibration=[], importance=[], report_md=None, versions=versions, last_run=last_run,
                             scored_now={b.value: int(counts.get(b, 0)) for b in LeadBand})
        m = meta["metrics"]
        report = self.folder / active_row.artifact_uri / "report.md" if active_row else None
        return ModelPage(
            active=active, horizon_days=meta["horizon_days"], data=meta["data"],
            compared={k: _numbers(v) for k, v in m["test"].items() if k != "model_uncalibrated"},
            bands=[BandNumbers(band=LeadBand(k), label_ar=BAND_AR[LeadBand(k)], **v) for k, v in m["bands"].items()],
            rule_hot=BandNumbers(band=LeadBand.HOT, label_ar="ساخن بالقاعدة", **m["rule_hot"]),
            calibration=m["calibration"],
            importance=[ImportanceOut(feature=i["feature"], label_ar=LABELS_AR.get(i["feature"], i["feature"]),
                                      mean_abs_shap=i["mean_abs_shap"]) for i in m["importance"]],
            report_md=report.read_text(encoding="utf-8") if report and report.exists() else None,
            versions=versions, last_run=last_run, scored_now={b.value: int(counts.get(b, 0)) for b in LeadBand})

    async def activate(self, me_id: uuid.UUID | None, version: str) -> VersionOut:
        """`me_id`: the admin; None: from the command line (scripts/lead_score.py), recorded as the system."""
        await self.sync()
        async with self._db.session() as s:
            row = await s.scalar(select(ModelVersion).where(ModelVersion.kind == ModelKind.LEAD_SCORE,
                                                            ModelVersion.version == version))
            if row is None:
                raise NotFound("الإصدار ده مش موجود.")
            meta = self._meta(row.artifact_uri)
            if meta is None:
                raise Conflict("ملفات الإصدار ده مش موجودة على السيرفر.")
            if not meta.get("fit_to_use"):
                raise Conflict("الإصدار ده ماغلبش القاعدة الحالية في اختباره، فمينفعش يتفعّل.")
            try:
                LeadScoreModel.load(self.folder / row.artifact_uri)
            except ValueError as e:
                raise Conflict("الإصدار ده اتدرّب على مميزات قديمة: درّب إصدار جديد.") from e
            before = await s.scalar(select(ModelVersion.version).where(ModelVersion.kind == ModelKind.LEAD_SCORE,
                                                                       ModelVersion.is_active.is_(True)))
            await s.execute(update(ModelVersion).where(ModelVersion.kind == ModelKind.LEAD_SCORE)
                            .values(is_active=False))
            row.is_active = True
            s.add(AuditLog(occurred_at=self._clock.now_utc(),
                           actor_type=ActorType.STAFF if me_id else ActorType.SYSTEM,
                           actor_id=str(me_id) if me_id else "scripts.lead_score",
                           action="lead_score.activate", entity_type="model_version", entity_id=str(row.id),
                           before={"version": before}, after={"version": version}))
            await s.commit()
            out = self._version_out(row)
        self._model = None
        return out

    # ------------------------------------------------------------------------------------------------ scoring
    async def run(self) -> RunOut | None:
        """Score every active lead now. None: no version is active, or another worker is already scoring."""
        if not await self._redis.set(LOCK_KEY, "1", nx=True, ex=LOCK_SECONDS):
            return None
        try:
            return await self._run()
        finally:
            await self._redis.delete(LOCK_KEY)

    async def _run(self) -> RunOut | None:
        loaded = await self._active()
        if loaded is None:
            return None
        model, version_id = loaded
        now = self._clock.now_utc()
        since = now - timedelta(days=self._cfg.active_days)
        async with self._db.session() as s:
            leads = (await s.execute(
                select(Lead.id, Lead.project_id)
                .join(Customer, Customer.id == Lead.customer_id).join(Project, Project.id == Lead.project_id)
                .where(Customer.is_guest.is_(False), Customer.is_synthetic.is_(False), Customer.deleted_at.is_(None),
                       Project.market == Market.SALE, Lead.stage != LeadStage.WON))).all()
        shelves = await project_shelves(self._db)
        found = await histories(self._db, [lead for lead, _ in leads])
        ids: list[uuid.UUID] = []
        rows: list[np.ndarray] = []
        for lead, project in leads:
            h = found.get(lead)
            if h is None or h.purchases:
                continue                                          # bought there already
            row = Featurizer(shelves.get(project, Shelf([]))).row(h, now)
            idle = row.values[FEATURES.index("days_since_active")]
            if h.signed_up_at < since and not (idle == idle and idle <= self._cfg.active_days):
                continue                                          # quiet for too long
            ids.append(lead)
            rows.append(row.values)
        scored = model.score(np.vstack(rows)) if rows else []
        written = await self._write(version_id, now, ids, scored)
        bands = {b.value: sum(1 for x in scored if x.band is b) for b in LeadBand}
        log.info("lead_score_run", version=model.version, scored=len(scored), written=written, **bands)
        return RunOut(version=model.version, scored=len(scored), written=written, bands=bands, at=now)

    async def _write(self, version_id: uuid.UUID, now: datetime, ids: list[uuid.UUID], scored: list[Any]) -> int:
        if not ids:
            return 0
        async with self._db.session() as s:
            latest = _latest_rows()
            last = {r.lead_id: r for r in await s.scalars(
                select(LeadScore).join(latest, (latest.c.lead_id == LeadScore.lead_id)
                                       & (latest.c.at == LeadScore.scored_at))
                .where(LeadScore.lead_id.in_(ids)))}
            written = 0
            for lead, sc in zip(ids, scored, strict=True):
                prev = last.get(lead)
                if prev is not None and prev.model_version_id == version_id and prev.band is sc.band \
                        and abs(float(prev.probability) - sc.probability) < MOVE and now - prev.scored_at < STALE:
                    continue
                s.add(LeadScore(lead_id=lead, model_version_id=version_id,
                                probability=Decimal(f"{sc.probability:.4f}"), band=sc.band,
                                explanation={"for": sc.reasons_for, "against": sc.reasons_against,
                                             "shap": sc.contributions},
                                scored_at=now))
                written += 1
            await s.commit()
        return written

    async def _active(self) -> tuple[LeadScoreModel, uuid.UUID] | None:
        async with self._db.session() as s:
            row = await s.scalar(select(ModelVersion).where(ModelVersion.kind == ModelKind.LEAD_SCORE,
                                                            ModelVersion.is_active.is_(True)))
        if row is None:
            return None
        if self._model is None or self._model.version != row.version:
            try:
                self._model = await asyncio.to_thread(LeadScoreModel.load, self.folder / row.artifact_uri)
            except (OSError, ValueError):
                log.error("lead_score_model_unreadable", version=row.version)
                return None
        return self._model, row.id

    # ------------------------------------------------------------------------------------------------ reading
    async def leads(self, band: LeadBand | None = None, limit: int = 50) -> list[LeadScoreOut]:
        """Every scored lead's latest score, the likeliest first."""
        async with self._db.session() as s:
            latest = _latest_rows()
            q = (select(LeadScore, Lead.customer_id, Customer.full_name, Project.code, ModelVersion.version)
                 .join(latest, (latest.c.lead_id == LeadScore.lead_id) & (latest.c.at == LeadScore.scored_at))
                 .join(Lead, Lead.id == LeadScore.lead_id).join(Customer, Customer.id == Lead.customer_id)
                 .join(Project, Project.id == Lead.project_id)
                 .join(ModelVersion, ModelVersion.id == LeadScore.model_version_id)
                 .where(Customer.deleted_at.is_(None))
                 .order_by(LeadScore.probability.desc()).limit(limit))
            if band is not None:
                q = q.where(LeadScore.band == band)
            rows = (await s.execute(q)).all()
        return [_out(sc, customer, name, code, version) for sc, customer, name, code, version in rows]

    async def customer(self, customer_id: uuid.UUID) -> CustomerScore:
        async with self._db.session() as s:
            name = await s.scalar(select(Customer.full_name).where(Customer.id == customer_id,
                                                                   Customer.deleted_at.is_(None)))
            if name is None:
                raise NotFound("العميل ده مش موجود.")
            leads = (await s.execute(select(Lead.id, Lead.project_id, Project.code)
                                     .join(Project, Project.id == Lead.project_id)
                                     .where(Lead.customer_id == customer_id))).all()
            scores = (await s.execute(
                select(LeadScore, ModelVersion.version)
                .join(ModelVersion, ModelVersion.id == LeadScore.model_version_id)
                .where(LeadScore.lead_id.in_([lead for lead, _, _ in leads]))
                .order_by(LeadScore.scored_at.desc()))).all()
        loaded = await self._active()
        shelves = await project_shelves(self._db) if loaded else {}
        found = await histories(self._db, [lead for lead, _, _ in leads]) if loaded else {}
        now = self._clock.now_utc()
        out: list[LeadScoreDetail] = []
        for lead, project, code in leads:
            mine = [(sc, v) for sc, v in scores if sc.lead_id == lead]
            latest = _out(mine[0][0], customer_id, name, code, mine[0][1]) if mine else None
            history = [ScorePoint(at=sc.scored_at, probability=float(sc.probability), band=sc.band)
                       for sc, _ in reversed(mine[:HISTORY_POINTS])]
            explained = None
            if loaded and lead in found:
                row = Featurizer(shelves.get(project, Shelf([]))).row(found[lead], now)
                explained = _explained(loaded[0], row.values)
            if latest or explained:
                out.append(LeadScoreDetail(latest=latest, history=history, explained=explained))
        return CustomerScore(leads=out)

    # ------------------------------------------------------------------------------------------------ helpers
    def _meta(self, artifact: str) -> dict[str, Any] | None:
        f = self.folder / artifact / "meta.json"
        try:
            meta: dict[str, Any] = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return meta

    def _version_out(self, row: ModelVersion) -> VersionOut:
        m = row.metrics or {}
        return VersionOut(version=row.version, trained_at=row.trained_at, active=row.is_active,
                          fit_to_use=bool(m.get("fit_to_use")),
                          on_disk=(self.folder / row.artifact_uri / "meta.json").exists(),
                          model=TestNumbers(**m["model"]) if m.get("model") else None,
                          rule=TestNumbers(**m["rule"]) if m.get("rule") else None)


def _latest_rows() -> Any:
    """Each lead's latest scored_at (a subquery to join on)."""
    return (select(LeadScore.lead_id, func.max(LeadScore.scored_at).label("at"))
            .group_by(LeadScore.lead_id).subquery())


def _numbers(d: dict[str, Any]) -> TestNumbers:
    return TestNumbers(pr_auc=d["pr_auc"], roc_auc=d["roc_auc"], recall_top10=d["recall_top10"],
                       precision_top10=d["precision_top10"], brier=d.get("brier"))


def _summary(meta: dict[str, Any]) -> dict[str, Any]:
    t = meta["metrics"]["test"]
    return {"fit_to_use": bool(meta.get("fit_to_use")), "model": _numbers(t["model"]).model_dump(),
            "rule": _numbers(t["rule"]).model_dump()}


def _out(sc: LeadScore, customer: uuid.UUID, name: str, code: str, version: str) -> LeadScoreOut:
    e = sc.explanation or {}
    return LeadScoreOut(lead_id=sc.lead_id, customer_id=customer, name=name, project_code=code,
                        probability=float(sc.probability), band=sc.band, band_ar=BAND_AR[sc.band],
                        reasons_for=list(e.get("for", [])), reasons_against=list(e.get("against", [])),
                        scored_at=sc.scored_at, version=version)


def _explained(model: LeadScoreModel, values: np.ndarray) -> Explained:
    e = model.explain(values)
    feats = [ShapRow(feature=f, label_ar=LABELS_AR[f], value=None if math.isnan(v) else round(float(v), 3),
                     contribution=round(float(c), 4))
             for f, v, c in zip(FEATURES, values, e.contributions, strict=True)]
    feats.sort(key=lambda r: -abs(r.contribution))
    return Explained(probability=round(e.probability, 4), bias=round(e.bias, 4),
                     raw_log_odds=round(e.bias + float(e.contributions.sum()), 4), features=feats)


class LeadScoreRunner:
    """Scores the active leads every `every_minutes` while the API runs (the first a minute after it starts)."""

    def __init__(self, desk: LeadScoreDesk, every_minutes: int) -> None:
        self._desk = desk
        self._every = every_minutes * 60
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._every > 0 and self._task is None:
            self._task = asyncio.create_task(self._loop(), name="lead-score")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        await asyncio.sleep(60)
        while True:
            try:
                await self._desk.run()
            except Exception:                                    # a bad hour never stops the next one
                log.exception("lead_score_run_failed")
            await asyncio.sleep(self._every)
