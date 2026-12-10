"""Which markets a customer is after right now (batch R3): buying, renting, land — or two of them, or all three.

Pure arithmetic, no database (services/recommendations.py gathers the touches), so every number can be tested.

    touch     one thing the customer did with a unit of some market (opened it, stayed on it, saved it, asked Daleel
              about it, booked a viewing, was shown it by Daleel in the chat), with its weight and when
    mix       each market's share of the customer's recent attention: every touch fades to half every
              `half_life_days` days, so a market they stopped looking at fades out by itself, a little a day
    plan      which markets the home page shows, in what order and how deep: a market at `min_share` or more is
              shown (the biggest one always); one with half the attention or more gets the full set of rows,
              the others a short set (their picks and what is wanted there)

A customer nothing is known about yet gets every market there is, for sale first (the site's main market), the
others short — they see what Daleel offers, and their first clicks start tipping the scale.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from daleel.domain.enums import Market

MARKETS: tuple[Market, ...] = (Market.SALE, Market.RENT, Market.LAND)       # also the order of a tie
LEAD_SHARE = 0.5                   # this much of the attention or more: the market's full set of rows
_NOTHING = 1e-6                    # a total below this is no attention at all


@dataclass(frozen=True, slots=True)
class Touch:
    """Input: one thing the customer did with a unit, before it fades (the kind's weight) and when."""
    market: Market
    weight: float
    at: datetime


@dataclass(frozen=True, slots=True)
class MarketMix:
    """Output: each market's share (0..1, together 1) and the faded total behind them (0: nothing known)."""
    shares: Mapping[Market, float] = field(default_factory=dict)
    total: float = 0.0

    @property
    def known(self) -> bool:
        return self.total > _NOTHING

    def share(self, market: Market) -> float:
        return self.shares.get(market, 0.0)


@dataclass(frozen=True, slots=True)
class MarketRows:
    """Output: one market on the home page, and whether it gets the full set of rows."""
    market: Market
    full: bool


def mix(touches: Iterable[Touch], now: datetime, half_life_days: float) -> MarketMix:
    """Input: the customer's touches, the time now and the half-life. Output: each market's share of the faded total.
    A touch from the future (clock skew) counts as now."""
    weights: dict[Market, float] = {}
    for t in touches:
        if t.weight <= 0:
            continue
        age = max((now - t.at).total_seconds() / 86_400, 0.0)
        weights[t.market] = weights.get(t.market, 0.0) + t.weight * 0.5 ** (age / half_life_days)
    total = sum(weights.values())
    if total <= _NOTHING:
        return MarketMix()
    return MarketMix(shares={m: w / total for m, w in weights.items()}, total=total)


def plan(m: MarketMix, available: Sequence[Market], min_share: float) -> list[MarketRows]:
    """Input: the customer's mix, the markets that have units to show and the smallest share shown.
    Output: the markets the home page shows, the most wanted first.

    The shares are taken among the available markets only (attention to a market with nothing left to show is
    not shown, and does not shrink the others)."""
    present = [market for market in MARKETS if market in available]
    if not present:
        return []
    among = {market: m.share(market) for market in present}
    total = sum(among.values())
    if not m.known or total <= _NOTHING:                     # nothing known: everything, for sale first
        return [MarketRows(market, full=i == 0) for i, market in enumerate(present)]
    shares = {market: s / total for market, s in among.items()}
    ranked = sorted(present, key=lambda market: (-shares[market], MARKETS.index(market)))
    shown = [market for market in ranked if shares[market] >= min_share] or ranked[:1]
    return [MarketRows(market, full=shares[market] >= LEAD_SHARE) for market in shown]


def describe(m: MarketMix) -> str:
    """For logs and test.py: "rent 62% · sale 38%" (the biggest first)."""
    if not m.known:
        return "nothing yet"
    ranked = sorted(m.shares.items(), key=lambda kv: (-kv[1], MARKETS.index(kv[0])))
    return " · ".join(f"{market.value} {round(100 * s)}%" for market, s in ranked)
