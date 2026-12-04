"""What the site records about a signed-in customer's browsing — the recommender's input (and phase 2's training data).

Recorded here, in our own database, never by a third-party tracker. The page sends a batch every few seconds:

    impression   a card was on screen (where: `surface`, at which `position`)
    click        a card was opened from a surface
    dwell        seconds on a unit page (capped at 30 minutes)
    filter       the filters applied on the units page (only known keys and simple values are kept)
    share        "مشاركة" on a unit page
    ask_daleel   "اسأل دليل عن الوحدة دي"

Views (the server records them when a unit page opens) and favorites (the heart) are not accepted from the page.
The server stamps the time; an unknown unit code is skipped, not an error (a card may have just been sold).
"""
from __future__ import annotations

import uuid
from typing import Annotated, Any

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert

from daleel.auth.ratelimit import FixedWindowLimiter
from daleel.core.clock import Clock
from daleel.db.models import InteractionEvent, Unit
from daleel.db.session import Database
from daleel.domain.enums import InteractionKind

BATCHES_PER_MINUTE = (60, 60)            # one batch every few seconds is plenty; a script gets cut off
MAX_DWELL_S = 1800
FROM_PAGE = frozenset({InteractionKind.IMPRESSION, InteractionKind.CLICK, InteractionKind.DWELL,
                       InteractionKind.FILTER, InteractionKind.SHARE, InteractionKind.ASK_DALEEL})
FILTER_KEYS = {"type", "phase", "view", "finishing", "price_min", "price_max", "area_min", "area_max",
               "floor_min", "floor_max", "garden", "ready", "sort"}

Surface = Annotated[str, Field(pattern=r"^[a-z_]{1,20}(:[a-z_]{1,18})?$")]


class EventIn(BaseModel):
    """Input: one event from the page."""
    kind: InteractionKind
    unit_code: str | None = Field(None, max_length=20)
    surface: Surface | None = None                   # "home:for_you", "units", "similar", "chat", "unit"
    position: int | None = Field(None, ge=0, le=500)
    value: float | None = Field(None, ge=0)          # dwell seconds
    reason: str | None = Field(None, max_length=80)  # the reason the card was shown with
    filters: dict[str, Any] | None = None            # kind=filter only

    @field_validator("kind")
    @classmethod
    def _from_page(cls, v: InteractionKind) -> InteractionKind:
        if v not in FROM_PAGE:
            raise ValueError("this kind is recorded by the server, not sent by the page")
        return v


class EventsIn(BaseModel):
    """Input: POST /me/events."""
    events: list[EventIn] = Field(min_length=1, max_length=50)


class EventsOut(BaseModel):
    recorded: int


class EventLog:
    def __init__(self, db: Database, clock: Clock, limits: FixedWindowLimiter) -> None:
        self._db = db
        self._clock = clock
        self._limits = limits

    async def record(self, customer_id: uuid.UUID, events: list[EventIn]) -> int:
        """Output: how many were kept (unknown units and empty filters are skipped)."""
        await self._limits.hit(f"customer:{customer_id}", *BATCHES_PER_MINUTE)
        codes = {e.unit_code.strip().upper() for e in events if e.unit_code}
        async with self._db.session() as s:
            ids = dict((await s.execute(select(Unit.code, Unit.id).where(Unit.code.in_(codes)))).all()) if codes else {}
        now = self._clock.now_utc()
        rows: list[dict[str, Any]] = []
        for e in events:
            row = _row(e, ids)
            if row is not None:
                rows.append(row | {"customer_id": customer_id, "occurred_at": now})
        if rows:
            async with self._db.session() as s:
                await s.execute(insert(InteractionEvent), rows)
                await s.commit()
        return len(rows)


def _row(e: EventIn, ids: dict[str, uuid.UUID]) -> dict[str, Any] | None:
    context: dict[str, Any] = {}
    if e.position is not None:
        context["position"] = e.position
    if e.reason:
        context["reason"] = e.reason
    if e.kind is InteractionKind.FILTER:
        filters = clean_filters(e.filters or {})
        if not filters:
            return None
        return {"kind": e.kind, "unit_id": None, "value": None, "surface": e.surface or "units",
                "context": context | filters}
    unit_id = ids.get((e.unit_code or "").strip().upper())
    if unit_id is None:
        return None
    value = min(e.value, MAX_DWELL_S) if e.kind is InteractionKind.DWELL and e.value is not None else None
    if e.kind is InteractionKind.DWELL and value is None:
        return None
    return {"kind": e.kind, "unit_id": unit_id, "value": value, "surface": e.surface, "context": context or None}


def clean_filters(raw: dict[str, Any]) -> dict[str, Any]:
    """Only the units page's own filter keys, with simple values (a string list, a number, a yes/no)."""
    return {key: v for key, v in raw.items() if key in FILTER_KEYS and _simple(v)}


def _simple(v: Any) -> bool:
    if isinstance(v, bool):
        return True
    if isinstance(v, int | float):
        return 0 <= v <= 10**9
    if isinstance(v, str):
        return len(v) <= 40
    if isinstance(v, list):
        return len(v) <= 10 and all(isinstance(x, str) and len(x) <= 40 for x in v)
    return False
