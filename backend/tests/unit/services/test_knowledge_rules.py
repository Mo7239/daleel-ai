"""Pure rules of the knowledge search: which texts are searched, small-to-big assembly, error mapping."""
from __future__ import annotations

import uuid

import openai
import pytest
from pydantic import ValidationError

from daleel.core.errors import ConfigurationError, DependencyUnavailable
from daleel.domain.knowledge import KnowledgeQuery
from daleel.rag.index import dependency_error
from daleel.repositories.chunks import LiveChunk
from daleel.services.knowledge import grow_block, stitch


def test_both_texts_are_searched_only_when_they_differ() -> None:
    assert KnowledgeQuery(question="هل مسموح بالحيوانات الأليفة؟",
                          original_text="ينفع أجيب الكلب؟").texts() == ["هل مسموح بالحيوانات الأليفة؟",
                                                                        "ينفع أجيب الكلب؟"]
    assert KnowledgeQuery(question="رسوم الجراج كام؟", original_text="  رسوم   الجراج كام؟ ").texts() == \
        ["رسوم الجراج كام؟"]
    assert KnowledgeQuery(question="رسوم الجراج كام؟").texts() == ["رسوم الجراج كام؟"]


def test_query_is_closed_and_bounded() -> None:
    with pytest.raises(ValidationError):
        KnowledgeQuery(question="x")                                          # too short
    with pytest.raises(ValidationError):
        KnowledgeQuery(question="سؤال واضح", customer_id="someone")         # type: ignore[call-arg]


def test_stitch_writes_the_repeated_overlap_once() -> None:
    first = "تسدد الأقساط وفقا لخطة السداد.\nفي حالة التأخر تحتسب غرامة 1% شهريا."
    second = "في حالة التأخر تحتسب غرامة 1% شهريا.\nالتأخر في ثلاثة أقساط يعطي الحق في الفسخ."
    assert stitch([first, second]) == ("تسدد الأقساط وفقا لخطة السداد.\nفي حالة التأخر تحتسب غرامة 1% شهريا."
                                       "\nالتأخر في ثلاثة أقساط يعطي الحق في الفسخ.")
    assert stitch(["سطر أول", "سطر تاني"]) == "سطر أول\nسطر تاني"                 # no overlap → plain join


def _run(n: int, tokens: int) -> list[LiveChunk]:
    v = uuid.uuid4()
    return [LiveChunk(uuid.uuid4(), v, i, 1, "رابعا: السداد", f"جزء {i}", tokens, "EXT-04", "الشروط", "1.0")
            for i in range(n)]


def test_a_section_that_fits_is_returned_whole() -> None:
    run = _run(3, 300)                                               # 900 tokens ≤ 1200
    assert grow_block(run, {run[0].id: 0.8}, 0, 1200) == (0, 2)


def test_the_block_uses_the_whole_budget_and_prefers_what_comes_after() -> None:
    run = _run(10, 100)                                              # 1000 tokens > 500
    assert grow_block(run, {run[5].id: 0.8}, 5, 500) == (5, 9)       # 5 pieces, not just ±1, text after first


def test_overlapping_hits_become_one_block_grown_towards_each_other() -> None:
    run = _run(10, 300)
    scores = {run[5].id: 0.9, run[7].id: 0.7}
    lo, hi = grow_block(run, scores, 5, 1200)
    assert (lo, hi) == (5, 8) and lo <= 7 <= hi                       # 7 is inside: no second, duplicated window


def test_far_hits_get_separate_blocks_that_never_share_a_piece() -> None:
    run = _run(10, 300)
    scores = {run[1].id: 0.9, run[8].id: 0.7}
    first = grow_block(run, scores, 1, 600)
    second = grow_block(run, scores, 8, 600, taken=set(range(first[0], first[1] + 1)))
    assert first[1] < second[0]                                       # disjoint
    assert first == (1, 2) and second == (8, 9)


def test_a_rejected_api_key_is_a_configuration_error_not_a_retry() -> None:
    expired = openai.AuthenticationError.__new__(openai.AuthenticationError)   # what OpenAI raises on a 401
    assert isinstance(dependency_error(expired, "indexing failed"), ConfigurationError)
    assert "LLM__API_KEY" in dependency_error(expired, "x").message_ar
    assert isinstance(dependency_error(TimeoutError(), "search failed"), DependencyUnavailable)
