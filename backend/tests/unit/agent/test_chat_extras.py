"""Batch 2-a: the status lines, the quick replies, and the guard fixes (customer-typed codes, natural times)."""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from langchain_core.messages import HumanMessage, ToolMessage

from daleel.agent.graph import clean_suggestions
from daleel.agent.guard import check, customer_codes, sources_from
from daleel.agent.status import CHECKING, STARTED, Status, StatusFeed, status_for

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=ZoneInfo("Africa/Cairo"))


def tool(name: str, content: object) -> ToolMessage:
    return ToolMessage(content=json.dumps(content, ensure_ascii=False), tool_call_id="c1", name=name)


# ---------------------------------------------------------------- status lines
def test_each_real_step_has_its_line_and_bookkeeping_is_quiet() -> None:
    assert status_for("search_units") == Status("search_units", "بدوّرلك على وحدات تناسبك…")
    assert status_for(CHECKING) == Status(CHECKING, "بتأكد من كل رقم قبل ما أبعتهولك…")
    assert status_for("save_preferences") is None and status_for("record_unit_feedback") is None
    assert status_for("some_new_tool") == Status("some_new_tool", "ثواني بس…")      # a new tool never shows a blank


def test_the_feed_drops_repeats_and_survives_a_broken_listener() -> None:
    heard: list[str] = []
    feed = StatusFeed(lambda s: heard.append(s.text))
    for step in (STARTED, "search_units", "search_units", "save_preferences", "get_unit_price", "search_units"):
        feed(step)
    assert heard == ["ثواني بس…", "بدوّرلك على وحدات تناسبك…", "بجيبلك السعر الرسمي…", "بدوّرلك على وحدات تناسبك…"]
    assert feed.sent == [STARTED, "search_units", "get_unit_price", "search_units"]

    def broken(_: Status) -> None:
        raise RuntimeError("the client went away")

    quiet = StatusFeed(broken)
    quiet("search_units")
    quiet("get_unit_price")                          # no exception: the turn goes on
    assert quiet.sent == ["search_units", "get_unit_price"]


# ---------------------------------------------------------------- quick replies
@pytest.mark.parametrize(("raw", "clean"), [
    (["ورّيني خطط السداد", "  قارن   بينهم ", "احجزلي معاينة", "رابع اقتراح"], ["ورّيني خطط السداد", "قارن بينهم",
                                                                          "احجزلي معاينة"]),
    (["قارن بينهم", "قارن بينهم", "", "   "], ["قارن بينهم"]),
    (["ده اقتراح طويل جدًا جدًا جدًا ومش هيدخل في زرار صغير تحت الرد خالص لأنه أطول من ستين حرف"], []),
    ("مش قايمة", []),
    ([1, None, "تمام"], ["تمام"]),
])
def test_suggestions_are_made_safe_to_show(raw: object, clean: list[str]) -> None:
    assert clean_suggestions(raw) == clean


# ---------------------------------------------------------------- guard fix 1: codes the customer typed
def test_a_code_the_customer_typed_may_be_said_back() -> None:
    visible = [HumanMessage(content="في وحدة c-999؟")]
    reply = "مفيش وحدة بالكود C-999 عندنا، تحب أدورلك على حاجة قريبة؟"
    src = sources_from(visible, None, NOW)
    assert customer_codes(visible) == {"C-999"}
    assert check(reply, src, set()) != []                                    # without the fix: unknown_code
    assert check(reply, src, set(), typed_codes=customer_codes(visible)) == []
    invented = "مفيش C-999، بس فيه Z-123"                                      # a code nobody gave: still refused
    assert [f.text for f in check(invented, src, set(), typed_codes={"C-999"})] == ["Z-123"]


# ---------------------------------------------------------------- guard fix 2: times said naturally
def test_a_clock_time_may_be_written_the_way_people_say_it() -> None:
    passage = tool("search_knowledge", {"ok": True, "passages": [{"text": "مواعيد مركز المبيعات من 10:00 إلى 18:00"}]})
    src = sources_from([passage], None, NOW)
    assert check("مركز المبيعات مفتوح من 10 الصبح لـ 6 المسا.", src, set()) == []
    assert check("مركز المبيعات مفتوح من 10 الصبح لـ 7 المسا.", src, set()) != []   # a wrong hour is still caught