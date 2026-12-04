"""Make synthetic customers who browse the site, so the recommender has something to learn from (batch R1).

    python -m scripts.simulate_customers                  300 customers, 30 days, seed 7 (replaces earlier ones)
    python -m scripts.simulate_customers --customers 500 --days 45 --seed 11
    python -m scripts.simulate_customers --reset          delete every synthetic customer and stop

There is no real browsing data yet, so this makes it: each customer belongs to one of five personas and browses the
real catalog the way that persona would — cards seen on the home page and the units page, units opened, time spent,
filters, the heart, "مش مناسبة" with a reason. What they do follows how well each unit fits them, with noise.

    عيلة       3 rooms or a townhouse, a garden, a mid-to-high budget
    مستثمر     2 rooms, ready now, a careful budget
    فاخر       duplex or townhouse, the top of the price list, a pool or garden view
    أول بيت    2 rooms, the lowest budget, a low or middle floor
    محتار      says almost nothing and opens a bit of everything

Every row is marked: customers have is_synthetic, no verified email or phone and no usable password, so they can
never log in; staff screens leave them out; --reset deletes them with everything they made. They make no bookings
(those would take real viewing slots). The same seed always makes the same customers. Running it again replaces
the earlier synthetic customers; real customers are never touched.
"""
from __future__ import annotations

import argparse
import asyncio
import math
import random
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.mysql import insert

from daleel.core.clock import SystemClock
from daleel.core.config import get_settings
from daleel.core.logging import configure_logging
from daleel.db.models import Customer, Favorite, InteractionEvent, Lead, LeadPreference, LeadUnit, Unit
from daleel.db.session import Database
from daleel.domain.catalog import UnitSearch
from daleel.domain.enums import FeedbackReason, InteractionKind, PreferenceField, PreferenceStatus, UnitFeedback
from daleel.services.catalog import CatalogService
from daleel.services.leads import ProjectDirectory
from daleel.services.pricing import PricingService
from daleel.services.recommender import Item, floor_band

NO_PASSWORD = "!synthetic"            # not an argon2 hash: no password can ever match it
EMAIL_DOMAIN = "synthetic.daleel.invalid"
CHUNK = 2000

FIRST = ["أحمد", "محمد", "محمود", "مصطفى", "عمر", "يوسف", "كريم", "خالد", "طارق", "هشام", "إسلام", "شريف",
         "مريم", "سارة", "نور", "هبة", "منى", "ياسمين", "دينا", "رنا", "آية", "سلمى", "ريهام", "نهى"]
LAST = ["عبد الله", "حسن", "إبراهيم", "السيد", "علي", "فؤاد", "منصور", "شاكر", "عادل", "سليمان", "رشاد", "فهمي"]


# ------------------------------------------------------------------------------------------------ the personas
@dataclass(frozen=True)
class Persona:
    key: str
    name_ar: str
    share: float                    # of all customers
    types: dict[str, float]         # how much each unit type appeals (0..1)
    budget_q: float                 # the budget sits at this quantile of the catalog's prices
    garden: bool | None = None      # wants a garden (True), doesn't care (None)
    ready: bool = False             # wants to move in / rent out now
    floors: tuple[str, ...] = ()    # liked floor bands
    views: tuple[str, ...] = ()     # liked views
    sessions: tuple[int, int] = (3, 10)
    states: float = 0.85            # chance to state each preference (in the chat)


PERSONAS = (
    Persona("family", "عيلة", 0.30, {"apartment_3br": 1.0, "townhouse": 0.9, "duplex": 0.6, "apartment_2br": 0.15},
            0.70, garden=True, floors=("ground", "low"), views=("garden",)),
    Persona("investor", "مستثمر", 0.20, {"apartment_2br": 1.0, "apartment_3br": 0.5, "duplex": 0.2,
                                          "townhouse": 0.1}, 0.40, ready=True, sessions=(4, 12)),
    Persona("luxury", "فاخر", 0.15, {"duplex": 1.0, "townhouse": 1.0, "apartment_3br": 0.35, "apartment_2br": 0.05},
            1.0, views=("pool", "garden"), floors=("high", "ground")),
    Persona("first_home", "أول بيت", 0.20, {"apartment_2br": 1.0, "apartment_3br": 0.45, "duplex": 0.1,
                                             "townhouse": 0.05}, 0.30, floors=("low", "middle"), sessions=(2, 8)),
    Persona("undecided", "محتار", 0.15, {"apartment_2br": 0.5, "apartment_3br": 0.5, "duplex": 0.5,
                                          "townhouse": 0.5}, 0.60, sessions=(2, 7), states=0.15),
)


# ------------------------------------------------------------------------------------------------ the plan (pure)
@dataclass
class SimEvent:
    kind: InteractionKind
    code: str | None
    at: datetime
    surface: str | None = None
    value: float | None = None
    context: dict[str, Any] | None = None


@dataclass
class SimCustomer:
    """Output: one synthetic customer and everything they did (written to the database by `write`)."""
    id: uuid.UUID
    persona: str
    full_name: str
    email: str
    joined: datetime
    prefs: dict[PreferenceField, str]
    events: list[SimEvent] = field(default_factory=list)
    favorites: dict[str, datetime] = field(default_factory=dict)
    feedback: dict[str, tuple[UnitFeedback, FeedbackReason, datetime]] = field(default_factory=dict)


def plan(items: Sequence[Item], *, customers: int, days: int, seed: int, now: datetime) -> list[SimCustomer]:
    """Input: the available units, how many customers, over how many days, the seed, now. Output: the customers."""
    if not items:
        return []
    rng = random.Random(seed)
    prices = sorted(i.price for i in items if i.price)
    personas = rng.choices(PERSONAS, weights=[p.share for p in PERSONAS], k=customers)
    out = []
    for n, persona in enumerate(personas, start=1):
        cid = uuid.UUID(int=rng.getrandbits(128), version=4)
        budget = _quantile(prices, persona.budget_q) * rng.uniform(0.88, 1.15) if prices else None
        types = _jitter(persona.types, rng)
        sim = SimCustomer(id=cid, persona=persona.key, full_name=f"{rng.choice(FIRST)} {rng.choice(LAST)}",
                          email=f"sim{seed}-{n:04d}@{EMAIL_DOMAIN}",
                          joined=now - timedelta(days=rng.uniform(1, days), hours=rng.uniform(0, 12)),
                          prefs=_stated(persona, types, budget, rng))
        _browse(sim, persona, types, budget, items, rng, now)
        out.append(sim)
    return out


def fit(item: Item, persona: Persona, types: dict[str, float], budget: float | None) -> float:
    """How much this unit appeals to this customer, 0..1 (what drives their clicks, time and hearts)."""
    s = types.get(item.unit_type, 0.1)
    if budget and item.price:
        over = item.price / budget - 1
        s *= 1.0 if over <= 0 else 0.55 if over <= 0.07 else 0.2 if over <= 0.2 else 0.05
        if persona.key == "luxury":                       # the top of the list is the point
            s *= 0.6 + 0.4 * min(item.price / budget, 1.0)
    if persona.garden is True:
        s *= 1.0 if item.garden else 0.45
    if persona.ready:
        s *= 1.0 if item.ready else 0.5
    if persona.floors:
        s *= 1.0 if floor_band(item.floor).value in persona.floors else 0.75
    if persona.views:
        s *= 1.0 if item.view in persona.views else 0.8
    return max(0.0, min(1.0, s))


def _stated(persona: Persona, types: dict[str, float], budget: float | None,
            rng: random.Random) -> dict[PreferenceField, str]:
    said: dict[PreferenceField, str] = {}
    if budget and rng.random() < persona.states:
        said[PreferenceField.BUDGET_TOTAL] = str(int(round(budget, -5)))
    if rng.random() < persona.states:
        said[PreferenceField.UNIT_TYPE] = max(types, key=lambda t: types[t])
    if persona.garden is not None and rng.random() < persona.states:
        said[PreferenceField.GARDEN_REQUIRED] = "true" if persona.garden else "false"
    if persona.ready and rng.random() < persona.states:
        said[PreferenceField.READY_NOW] = "true"
    if persona.floors and rng.random() < persona.states * 0.6:
        said[PreferenceField.FLOOR_PREF] = persona.floors[0]
    if persona.views and rng.random() < persona.states * 0.5:
        said[PreferenceField.VIEW] = persona.views[0]
    return said


def _browse(sim: SimCustomer, persona: Persona, types: dict[str, float], budget: float | None,
            items: Sequence[Item], rng: random.Random, now: datetime) -> None:
    appeal = {i.code: fit(i, persona, types, budget) for i in items}
    span = (now - sim.joined).total_seconds()
    starts = sorted(sim.joined + timedelta(seconds=rng.uniform(0, span))
                    for _ in range(rng.randint(*persona.sessions)))
    for start in starts:
        at = start
        surface = rng.choices(["home:for_you", "home:popular", "units", "similar"], weights=[3, 2, 4, 1])[0]
        if surface == "units" and rng.random() < 0.6:
            sim.events.append(SimEvent(InteractionKind.FILTER, None, at, "units", context=_filters(sim.prefs, rng)))
        # what the page showed: leaning toward what fits (the site already ranks a bit), plus everything else
        shown = _sample(items, [0.15 + appeal[i.code] ** 2 for i in items], rng.randint(6, 12), rng)
        for pos, item in enumerate(shown):
            at += timedelta(seconds=rng.uniform(1, 4))
            sim.events.append(SimEvent(InteractionKind.IMPRESSION, item.code, at, surface, context={"position": pos}))
        for pos, item in enumerate(shown):
            a = appeal[item.code]
            if rng.random() >= 0.04 + 0.55 * a:
                continue
            at += timedelta(seconds=rng.uniform(5, 40))
            sim.events.append(SimEvent(InteractionKind.CLICK, item.code, at, surface, context={"position": pos}))
            sim.events.append(SimEvent(InteractionKind.VIEW, item.code, at, "unit"))
            seconds = min(1800.0, rng.lognormvariate(math.log(12 + 150 * a), 0.6))
            sim.events.append(SimEvent(InteractionKind.DWELL, item.code, at + timedelta(seconds=seconds), "unit",
                                       value=round(seconds, 1)))
            at += timedelta(seconds=seconds)
            if a >= 0.6 and rng.random() < 0.10:
                sim.events.append(SimEvent(InteractionKind.SHARE, item.code, at, "unit"))
            if a >= 0.5 and rng.random() < 0.12:
                sim.events.append(SimEvent(InteractionKind.ASK_DALEEL, item.code, at, "unit"))
            if a >= 0.7 and item.code not in sim.favorites and rng.random() < 0.45:
                sim.favorites[item.code] = at
                sim.events.append(SimEvent(InteractionKind.FAVORITE, item.code, at, "unit"))
                sim.feedback[item.code] = (UnitFeedback.LIKED, FeedbackReason.NONE, at)
            elif a < 0.3 and item.code not in sim.favorites and rng.random() < 0.25:
                sim.feedback[item.code] = (UnitFeedback.REJECTED, _why_not(item, persona, budget, rng), at)


def _filters(prefs: dict[PreferenceField, str], rng: random.Random) -> dict[str, Any]:
    f: dict[str, Any] = {"sort": rng.choice(["price_asc", "price_asc", "area_desc", "delivery_asc"])}
    if PreferenceField.UNIT_TYPE in prefs and rng.random() < 0.8:
        f["type"] = [prefs[PreferenceField.UNIT_TYPE]]
    if PreferenceField.BUDGET_TOTAL in prefs and rng.random() < 0.7:
        f["price_max"] = int(prefs[PreferenceField.BUDGET_TOTAL])
    if prefs.get(PreferenceField.GARDEN_REQUIRED) == "true" and rng.random() < 0.6:
        f["garden"] = True
    if prefs.get(PreferenceField.READY_NOW) == "true" and rng.random() < 0.6:
        f["ready"] = True
    return f


def _why_not(item: Item, persona: Persona, budget: float | None, rng: random.Random) -> FeedbackReason:
    if budget and item.price and item.price > budget * 1.05:
        return FeedbackReason.PRICE
    if persona.floors and floor_band(item.floor).value not in persona.floors:
        return FeedbackReason.FLOOR
    if persona.views and item.view not in persona.views:
        return FeedbackReason.VIEW
    if persona.ready and not item.ready:
        return FeedbackReason.DELIVERY
    return rng.choice([FeedbackReason.AREA, FeedbackReason.OTHER])


def _sample(items: Sequence[Item], weights: list[float], k: int, rng: random.Random) -> list[Item]:
    """k different units, each picked with its weight."""
    pool, w, out = list(items), list(weights), []
    for _ in range(min(k, len(pool))):
        i = rng.choices(range(len(pool)), weights=w)[0]
        out.append(pool.pop(i))
        w.pop(i)
    return out


def _quantile(sorted_values: list[int], q: float) -> float:
    return float(sorted_values[min(len(sorted_values) - 1, int(q * (len(sorted_values) - 1) + 0.5))])


def _jitter(types: dict[str, float], rng: random.Random) -> dict[str, float]:
    return {t: max(0.02, min(1.0, v * rng.uniform(0.8, 1.15))) for t, v in types.items()}


# ------------------------------------------------------------------------------------------------ the database
async def reset(db: Database) -> int:
    """Delete every synthetic customer (their leads, preferences, hearts and events go with them)."""
    async with db.session() as s:
        result = await s.execute(delete(Customer).where(Customer.is_synthetic.is_(True)))
        await s.commit()
    return int(getattr(result, "rowcount", 0) or 0)


async def write(db: Database, project_id: uuid.UUID, sims: Sequence[SimCustomer]) -> dict[str, int]:
    """Input: the planned customers. Output: how many rows of each kind were written."""
    codes = {e.code for s in sims for e in s.events if e.code} | {c for s in sims for c in s.favorites}
    unit_ids: dict[str, uuid.UUID] = {}
    if codes:
        async with db.session() as s:
            unit_ids = dict((await s.execute(select(Unit.code, Unit.id).where(Unit.code.in_(codes)))).all())
    customers: list[dict[str, Any]] = []
    leads: list[dict[str, Any]] = []
    prefs: list[dict[str, Any]] = []
    feedback: list[dict[str, Any]] = []
    hearts: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    for sim in sims:
        lead_id = uuid.uuid5(sim.id, "lead")
        customers.append({"id": sim.id, "full_name": sim.full_name, "first_name": sim.full_name.split()[0],
                          "email": sim.email, "password_hash": NO_PASSWORD, "is_synthetic": True,
                          "created_at": sim.joined, "updated_at": sim.joined})
        leads.append({"id": lead_id, "customer_id": sim.id, "project_id": project_id,
                      "created_at": sim.joined, "updated_at": sim.joined})
        prefs += [{"lead_id": lead_id, "field": f, "value": v, "status": PreferenceStatus.STATED, "set_at_turn": 0,
                   "updated_at": sim.joined} for f, v in sim.prefs.items()]
        feedback += [{"lead_id": lead_id, "unit_id": unit_ids[c], "feedback": fb, "reason": why, "first_shown_at": at,
                      "updated_at": at} for c, (fb, why, at) in sim.feedback.items() if c in unit_ids]
        hearts += [{"customer_id": sim.id, "unit_id": unit_ids[c], "created_at": at}
                   for c, at in sim.favorites.items() if c in unit_ids]
        events += [{"customer_id": sim.id, "unit_id": unit_ids.get(e.code) if e.code else None, "kind": e.kind,
                    "value": Decimal(str(e.value)) if e.value is not None else None, "surface": e.surface,
                    "context": e.context, "occurred_at": e.at}
                   for e in sim.events if e.code is None or e.code in unit_ids]
    async with db.session() as s:
        for model, rows in ((Customer, customers), (Lead, leads), (LeadPreference, prefs), (LeadUnit, feedback),
                            (Favorite, hearts), (InteractionEvent, events)):
            for i in range(0, len(rows), CHUNK):
                await s.execute(insert(model), rows[i:i + CHUNK])
        await s.commit()
    return {"customers": len(customers), "preferences": len(prefs), "feedback": len(feedback),
            "favorites": len(hearts), "events": len(events)}


async def count(db: Database) -> int:
    async with db.session() as s:
        return int(await s.scalar(select(func.count()).select_from(Customer).where(Customer.is_synthetic.is_(True)))
                   or 0)


# ------------------------------------------------------------------------------------------------ the command
async def main(customers: int, days: int, seed: int, only_reset: bool) -> int:
    settings = get_settings()
    configure_logging(settings)
    db = Database(settings.db)
    clock = SystemClock(settings.app.tz)
    projects = ProjectDirectory(db, settings.app.project_code)
    try:
        removed = await reset(db)
        if only_reset:
            print(f"اتمسح {removed} عميل تجريبي بكل اللي عملوه.")
            return 0
        units = await CatalogService(db, PricingService(db, clock), projects).browse(UnitSearch())
        sims = plan([Item.of(u) for u in units], customers=customers, days=days, seed=seed, now=clock.now_utc())
        if not sims:
            print("مفيش وحدات متاحة في الكتالوج: شغّل seed الأول.")
            return 1
        made = await write(db, await projects.project_id(), sims)
        by = {p.key: sum(s.persona == p.key for s in sims) for p in PERSONAS}
        if removed:
            print(f"اتمسح {removed} عميل تجريبي قديم.")
        print(f"اتعمل {made['customers']} عميل تجريبي على {days} يوم (seed {seed}):")
        print("  " + "، ".join(f"{p.name_ar} {by[p.key]}" for p in PERSONAS))
        print(f"  {made['events']} حدث، {made['favorites']} في المفضلة، {made['feedback']} رأي في وحدة، "
              f"{made['preferences']} تفضيل متقال")
        print("الصفحة الرئيسية بتحسب الأكتر مشاهدة كل 5 دقايق: اعمل restart للباك إند لو عاوز تشوفها دلوقتي.")
    finally:
        await db.dispose()
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--customers", type=int, default=300)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--reset", action="store_true", help="delete the synthetic customers and stop")
    args = parser.parse_args()
    if not 1 <= args.customers <= 5000 or not 1 <= args.days <= 60:
        parser.error("--customers 1..5000, --days 1..60")
    sys.exit(asyncio.run(main(args.customers, args.days, args.seed, args.reset)))
