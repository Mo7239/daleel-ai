"""The units on sale over time, and what "a unit that fits this customer" means (batch L1).

A unit is on the shelf from `listed_at` until it is reserved or sold (`gone_at`). The features ask the shelf how many
units of the customer's type were available at a moment within their budget, and how far the cheapest one was from
it: a customer with nothing that fits rarely buys, however keen. Read from the database for real leads (L2); the
simulator moves its own copy (a unit bought by one customer is gone for the others, and a new phase relists units).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import numpy as np

STRETCH = 1.05                               # a unit up to 5% over the stated budget still "fits"


@dataclass(frozen=True, slots=True)
class ShelfUnit:
    code: str
    unit_type: str                           # UnitTypeCode's value: "apartment_3br", "townhouse" …
    price: int                               # EGP, the approved price
    listed_at: datetime
    gone_at: datetime | None = None          # reserved or sold (None: still available)


class Shelf:
    def __init__(self, units: list[ShelfUnit]) -> None:
        self.units = units
        self._type = np.array([u.unit_type for u in units], dtype=object)
        self._price = np.array([u.price for u in units], dtype=np.float64)
        self._from = np.array([u.listed_at.timestamp() for u in units], dtype=np.float64)
        self._gone = np.array([u.gone_at.timestamp() if u.gone_at else np.inf for u in units], dtype=np.float64)

    def _available(self, t: datetime, unit_type: str | None) -> np.ndarray:
        ts = t.timestamp()
        on = (self._from <= ts) & (self._gone > ts)
        if unit_type:
            on &= self._type == unit_type
        return on

    def fitting(self, t: datetime, budget: float | None, unit_type: str | None) -> tuple[int, float | None]:
        """How many units fit at t, and the cheapest available one's distance from the budget (a share of it:
        -0.2 = 20% under budget, 0.3 = 30% over). Without a budget: (-1, None) — unknown, not "none"."""
        on = self._available(t, unit_type)
        if budget is None or budget <= 0:
            return -1, None
        prices = self._price[on]
        if prices.size == 0:
            return 0, None
        fits = int((prices <= budget * STRETCH).sum())
        return fits, float(prices.min() / budget - 1)

    def cheapest(self, t: datetime, unit_type: str | None = None) -> float | None:
        prices = self._price[self._available(t, unit_type)]
        return float(prices.min()) if prices.size else None
