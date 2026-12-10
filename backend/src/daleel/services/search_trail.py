"""The chat's searches, kept as events (batch R4): which market Daleel searched for a customer.

When the customer tells Daleel "عايز أرض سكني في المنصورة", the LLM understands it and calls search_lands — that
call IS the customer's need, understood by the model (no keyword rules here). The catalog MCP server writes one
`search` event for it (no unit, context = {"market": "land", "tool": "search_lands"}), and the recommender counts it
toward the markets the customer is after (services/interest.py), as much as a booked viewing.

    once     a model refines a search several times in a turn: one event per customer and market every
             SAME_SEARCH_MIN minutes is enough (the weight says "they asked for it", not "how many calls")
    never    in the way: a failure to write is logged and the search answers as usual
    unseen   the LLM sees nothing of it (same tools, same answers, same prompt)
"""
from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import select

from daleel.core.clock import Clock
from daleel.core.logging import get_logger
from daleel.db.models import InteractionEvent
from daleel.db.session import Database
from daleel.domain.enums import InteractionKind, Market

log = get_logger(__name__)

SAME_SEARCH_MIN = 30


class SearchTrail:
    def __init__(self, db: Database, clock: Clock) -> None:
        self._db = db
        self._clock = clock

    async def searched(self, customer_id: uuid.UUID, market: Market, tool: str) -> bool:
        """Input: who, the market searched and the tool. Output: True when an event was written (False: the same
        search was already noted in the last SAME_SEARCH_MIN minutes, or writing failed)."""
        now = self._clock.now_utc()
        try:
            async with self._db.session() as s:
                recent = await s.scalars(
                    select(InteractionEvent.context)
                    .where(InteractionEvent.customer_id == customer_id,
                           InteractionEvent.kind == InteractionKind.SEARCH,
                           InteractionEvent.occurred_at >= now - timedelta(minutes=SAME_SEARCH_MIN)))
                if any(isinstance(c, dict) and c.get("market") == market.value for c in recent):
                    return False
                s.add(InteractionEvent(customer_id=customer_id, kind=InteractionKind.SEARCH, surface="chat",
                                       context={"market": market.value, "tool": tool}, occurred_at=now))
                await s.commit()
            return True
        except Exception:                            # a note for the recommender never breaks the customer's search
            log.warning("search_trail_failed", market=market.value, tool=tool, exc_info=True)
            return False
