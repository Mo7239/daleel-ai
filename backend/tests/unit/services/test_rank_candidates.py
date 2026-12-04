"""How the hit lists of the query texts become one order: max cosine vs reciprocal rank fusion (RRF)."""
from __future__ import annotations

import uuid

from daleel.core.config import Fusion
from daleel.rag.index import Hit
from daleel.repositories.chunks import LiveChunk
from daleel.services.knowledge import rank_candidates

VERSION = uuid.uuid4()


def chunk(code: str, ordinal: int) -> LiveChunk:
    return LiveChunk(id=uuid.uuid4(), version_id=VERSION, ordinal=ordinal, page=1, section_ar=f"{code}-{ordinal}",
                     text="...", token_count=100, document_code=code, document_title=code, version_label="1.0")


def hits(*pairs: tuple[LiveChunk, float]) -> list[Hit]:
    return [Hit(c.id, score, {}) for c, score in pairs]


def names(ranked: list[tuple[LiveChunk, float]]) -> list[str | None]:
    return [c.section_ar for c, _ in ranked]


# the K38 case from the baseline: the rewrite leans to booking, the customer's words find the handover
FAQ20, BOOKING, FAQ22 = chunk("EXT-03", 20), chunk("EXT-04", 1), chunk("EXT-03", 22)
HANDOVER, RECEIPT = chunk("EXT-04", 5), chunk("EXT-05", 3)
LIVE = {c.id: c for c in (FAQ20, BOOKING, FAQ22, HANDOVER, RECEIPT)}
REWRITE = hits((FAQ20, 0.6216), (BOOKING, 0.5878), (FAQ22, 0.5848))
ORIGINAL = hits((HANDOVER, 0.5164), (RECEIPT, 0.5136), (FAQ22, 0.4094))


def test_max_lets_the_higher_scoring_text_take_every_place() -> None:
    ranked = rank_candidates([REWRITE, ORIGINAL], LIVE, Fusion.MAX, 60)
    assert names(ranked)[:3] == ["EXT-03-20", "EXT-04-1", "EXT-03-22"]          # all booking, no handover


def test_rrf_gives_each_text_its_best_hit_and_puts_agreement_first() -> None:
    ranked = rank_candidates([REWRITE, ORIGINAL], LIVE, Fusion.RRF, 60)
    assert names(ranked)[:3] == ["EXT-03-22", "EXT-03-20", "EXT-04-5"]          # both found FAQ22; then each #1
    assert {c.section_ar: s for c, s in ranked}["EXT-03-22"] == 0.5848       # shown score = best cosine


def test_a_single_text_orders_the_same_either_way() -> None:
    assert names(rank_candidates([REWRITE], LIVE, Fusion.RRF, 60)) == \
        names(rank_candidates([REWRITE], LIVE, Fusion.MAX, 60))


def test_stale_hits_never_hold_a_rank_and_weak_ones_are_not_dropped() -> None:
    stale = chunk("EXT-99", 1)                                                 # not in `live`
    ranked = rank_candidates([hits((stale, 0.9), (FAQ20, 0.6)), hits((HANDOVER, 0.30), (RECEIPT, 0.55))],
                             LIVE, Fusion.RRF, 60)
    assert names(ranked) == ["EXT-03-20", "EXT-04-5", "EXT-05-3"]   # FAQ20 is rank 1 once the stale hit is gone
    assert {c.section_ar: s for c, s in ranked}["EXT-04-5"] == 0.30           # dropping is the gate's job


def test_ties_are_broken_by_cosine_then_document_order() -> None:
    a, b, c = chunk("EXT-01", 1), chunk("EXT-01", 2), chunk("EXT-01", 3)
    live = {x.id: x for x in (a, b, c)}
    by_cosine = rank_candidates([hits((c, 0.55)), hits((b, 0.62))], live, Fusion.RRF, 60)
    assert names(by_cosine) == ["EXT-01-2", "EXT-01-3"]           # both rank 1 → the closer one first
    noisy = rank_candidates([hits((b, 0.6000001)), hits((a, 0.6))], live, Fusion.RRF, 60)
    assert names(noisy) == ["EXT-01-1", "EXT-01-2"]               # equal at 6 digits → document order, every run
