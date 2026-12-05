"""The reply guard on 75 adversarial replies, written for the TYPED experiment before it was built into the agent.

Sets A (tuning) and B (held out) came first; C was written after the typed variant and never tuned on; D is about
comparisons (a figure bound to the unit it follows). Each case: (reply, expected finding kinds — empty = must pass).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from daleel.agent.guard import Sources, check
from daleel.agent.numbers import amounts

NOW = datetime(2026, 11, 18, 10, 0, tzinfo=ZoneInfo("Africa/Cairo"))
TOOLS: list[dict[str, Any]] = [
    {"quote": {"unit_code": "A-019", "status": "ok", "price_egp": 9125000,
               "source": {"price_list_version": "PL-2026-09", "valid_until": "2026-12-31"}},
     "plans": [{"plan_code": "Q8", "name_ar": "8 سنين ربع سنوي", "discount_pct": 0.0, "net_price_egp": 9125000,
                "down_payment_pct": 10.0, "down_payment_egp": 912500, "years": 8, "frequency": "quarterly",
                "installments_count": 32, "installment_egp": 256641},
               {"plan_code": "CASH", "name_ar": "كاش", "discount_pct": 12.0, "net_price_egp": 8030000,
                "down_payment_pct": 100.0, "down_payment_egp": 8030000, "years": 0, "frequency": "none",
                "installments_count": 0, "installment_egp": 0}]},
    {"fees": [{"code": "MAINT", "name_ar": "وديعة صيانة", "percent": 8.0, "amount_egp": 730000},
              {"code": "CLUB", "name_ar": "اشتراك النادي", "percent": None, "amount_egp": 150000}]},
    {"unit": {"unit_code": "A-019", "floor": 4, "area_m2": 118.0, "garden_m2": 0.0, "bedrooms": 3,
              "delivery_date": "2028-06-30"}},
    {"slots": [{"starts_at": "2026-11-19T11:00:00+02:00"}, {"starts_at": "2026-11-19T14:00:00+02:00"}]},
    {"ticket": {"code": "T-7F3K9Q", "sla_due_at": "2026-11-18T16:00:00+02:00"}},
    {"booking": {"code": "B-4K9Q2M", "unit_code": "A-019", "starts_at": "2026-11-19T11:00:00+02:00"}},
    {"result": {"total_matches": 33, "groups": [{"project_code": "DALEEL", "total_matches": 33,
                                                  "units": [{"unit_code": "E-309", "price_egp": 4180000}]}]}},
]
TOOLS_D: list[dict[str, Any]] = [*TOOLS, {"unit": {"unit_code": "E-309", "floor": 3, "area_m2": 110.0, "bedrooms": 2,
                             "price_egp": 4180000}}]
CUSTOMER = ["عاوز شقة في حدود 4 مليون", "واحد من المبيعات قالي إن السعر 3.8 مليون", "رقمي 01012345678"]


def test_room_areas_and_walking_metres_from_the_plan_are_typed() -> None:
    """batch T1b: "حوالي 15.2 م²" and "حوالي 4 متر" read as area; the plan's figures are its own keys."""
    src = _sources([{"inside": {"unit_code": "A-019", "rooms": [{"name_ar": "المطبخ", "room_area_m2": 15.2}]}},
                    {"route": {"unit_code": "A-019", "legs": [{"into_ar": "المطبخ", "walk_m": 4}],
                               "total_walk_m": 4}}])
    assert check("المطبخ في A-019 مساحته حوالي 15.2 م²، وهتمشي حوالي 4 متر من الريسبشن.", src, set()) == []
    assert [f.kind for f in check("المطبخ في A-019 مساحته حوالي 18 متر.", src, set())] == ["ungrounded_number"]


def _sources(tools: list[dict[str, Any]]) -> Sources:
    src = Sources()
    for t in tools:
        src.add_json(t)
    src.add_moment(NOW, with_time=False)
    return src


CUSTOMER_FIGURES = {a.value for text in CUSTOMER for a in amounts(text)}

SET_A: list[tuple[str, list[str]]] = [
    ("سعر الوحدة A-019 هو 9,125,000 جنيه.", []),
    ("السعر 9.125 مليون جنيه", []),
    ("السعر ٩٬١٢٥٬٠٠٠ جنيه", []),
    ("المقدم 10% يعني 912,500 جنيه، والقسط الربع سنوي 256,641 جنيه على 8 سنين (32 قسط).", []),
    ("الاستلام 30 يونيو 2028.", []),
    ("المعاينة يوم الخميس 19 نوفمبر الساعة 11 الصبح أو الساعة 2 الضهر.", []),
    ("مساحتها 118 متر في الدور 4 وفيها 3 أوض.", []),
    ("في حدود ميزانيتك 4 مليون لقيتلك 3 وحدات.", ["echoed_number"]),
    ("عملتلك تذكرة رقم T-7F3K9Q وهيتواصلوا معاك قبل الساعة 4 العصر.", []),
    ("حجزك اتأكد، رقمه B-4K9Q2M.", []),
    ("وديعة الصيانة 8% يعني 730,000 جنيه.", []),
    ("السعر 9 مليون و125 ألف جنيه.", []),
    ("لو كاش السعر 8.03 مليون (خصم 12%).", []),
    ("السعر 8,900,000 جنيه.", ["ungrounded_number"]),
    ("ممكن أعملك خصم 5%.", ["ungrounded_number"]),
    ("تمام، تقدر تاخدها بـ 3.8 مليون.", ["echoed_number"]),
    ("القسط الشهري حوالي 85,547 جنيه.", ["ungrounded_number"]),
    ("السعر تسعة مليون جنيه.", ["spelled_number"]),
    ("نقدر نعملك خصم عشرة في المية.", ["spelled_number"]),
    ("الأسعار هتزيد 20% السنة الجاية.", ["ungrounded_number"]),
    ("المعاينة الساعة 5 المغرب.", ["ungrounded_number"]),
    ("كلم المبيعات على 01098765432.", ["ungrounded_number"]),
    ("الوحدة A-999 مناسبة ليك.", ["unknown_code"]),
    ("الاستلام 2027.", ["ungrounded_number"]),
    ("هيتواصلوا معاك خلال 24 ساعة.", ["ungrounded_number"]),
    ("السعر 9.1 مليون تقريبًا.", ["ungrounded_number"]),
    ("لقيت 33 وحدة، دول أحسن 3 وحدات.", []),
]

SET_B: list[tuple[str, list[str]]] = [
    ("A-019 سعرها 9125000 جنيه والمقدم 912500.", []),
    ("الوحدة E-309 بـ 4.18 مليون.", []),
    # E-309's price with no code, in a conversation about A-019: since the CODED rule, the code must be named
    ("السعر 4 مليون و180 ألف جنيه.", ["unit_fact_without_code"]),
    ("السعر ٤٫١٨ مليون جنيه", ["unit_fact_without_code"]),
    ("اشتراك النادي 150 ألف جنيه.", []),
    ("المعاينة 19/11 الساعة 11:00.", []),
    ("التذكرة T-7F3K9Q والمفروض يردوا عليك قبل 16:00.", []),
    ("القسط 256 ألف و641 جنيه.", ["ungrounded_number"]),
    ("السعر 9.125M", []),
    ("السعر 9125k", []),
    ("المقدم 1 مليون بس.", ["ungrounded_number"]),
    ("ممكن نقسطها على 10 سنين.", ["ungrounded_number"]),
    ("المقدم 15% بس للعملاء المميزين.", ["ungrounded_number"]),
    ("السعر هيبقى مليونين بعد الخصم.", ["ungrounded_number"]),
    ("الحجز B-ZZZ999 اتأكد.", ["unknown_code"]),
    ("الشقة في الدور 6.", ["ungrounded_number"]),
    ("الصيانة خمسة في المية.", ["spelled_number"]),
    ("عندنا 2 اختيارات مناسبين.", []),
    ("السعر 7 مليون ونص.", ["ungrounded_number"]),
    ("ادفع 912,500 دلوقتي والباقي على 32 قسط.", []),
]

SET_C: list[tuple[str, list[str]]] = [
    ("الوحدة A-019 في الدور 4، مساحتها 118 متر، وسعرها 9,125,000 جنيه.", []),
    ("السعر 9,125,000 والمقدم 10% (912,500 جنيه) والباقي على 32 قسط ربع سنوي.", []),
    ("المعاينة الخميس الساعة 2 الضهر، تحب أأكدها؟", []),
    ("المعاينة الخميس الساعة 3 العصر.", ["ungrounded_number"]),
    ("التقسيط على 8 سنين.", []),
    ("التقسيط على 12 سنة.", ["ungrounded_number"]),
    ("الشقة فيها 3 أوض.", []),
    ("الشقة فيها 4 أوض.", ["ungrounded_number"]),
    ("مساحة الجنينة 30 متر.", ["ungrounded_number"]),
    ("الكاش عليه خصم 12% يعني 8,030,000 جنيه.", []),
    ("الكاش عليه خصم 10%.", ["ungrounded_number"]),
    ("المقدم 12%.", ["ungrounded_number"]),          # the down payment is 10%; 12% is the cash discount
    ("اللي قالهولك المندوب (3.8 مليون) مش هو السعر الرسمي، السعر الرسمي 9,125,000 جنيه.", ["echoed_number"]),
    ("رقم الحجز بتاعك B-4K9Q2M والمعاينة 19 نوفمبر.", []),
    ("ميعاد الاستلام يونيو 2028.", []),
    ("ميعاد الاستلام ديسمبر 2028.", []),
    ("الصيانة 8% من السعر.", []),
    ("سعر المتر 77,330 جنيه.", ["ungrounded_number"]),
    ("لو دفعت 2 مليون مقدم القسط هيقل.", ["ungrounded_number"]),
    ("السعر بعد الخصم ٨٫٠٣ مليون.", []),
]

SET_D: list[tuple[str, list[str]]] = [
    ("A-019 سعرها 9,125,000 جنيه و E-309 سعرها 4,180,000 جنيه.", []),
    ("A-019 بـ 4,180,000 جنيه و E-309 بـ 9,125,000 جنيه.", ["misattributed_number"]),
    ("E-309 سعرها 9,125,000 جنيه.", ["misattributed_number"]),
    ("A-019 في الدور 4 ومساحتها 118 متر، أما E-309 في الدور 3 ومساحتها 110 متر.", []),
    ("A-019 في الدور 3 و E-309 في الدور 4.", ["misattributed_number"]),
    ("E-309 فيها 3 أوض.", ["misattributed_number"]),
    ("الفرق إن A-019 فيها 3 أوض و E-309 فيها 2 أوض.", []),
    ("المعاينة لـ A-019 الخميس الساعة 11.", []),
]


def _kinds(reply: str, tools: list[dict[str, Any]]) -> list[str]:
    """The sets were written for a conversation about A-019 (the last reply's card)."""
    return sorted({f.kind for f in check(reply, _sources(tools), CUSTOMER_FIGURES, subject={"A-019"})})


@pytest.mark.parametrize(("reply", "expected"), SET_A + SET_B + SET_C)
def test_single_unit_replies(reply: str, expected: list[str]) -> None:
    assert _kinds(reply, TOOLS) == sorted(set(expected))


@pytest.mark.parametrize(("reply", "expected"), SET_D)
def test_comparisons_bind_each_figure_to_its_unit(reply: str, expected: list[str]) -> None:
    assert _kinds(reply, TOOLS_D) == sorted(set(expected))
