"""The guard on REAL replies: what gpt-6.2-sol actually wrote in the manual tests of 20 Nov 2026, with the exact
tool results it saw (dumped from the services on the seeded data). Every correct reply must pass untouched — a
guard that sends good replies back costs the customer seconds for nothing. The two wrong ones (gpt-4.1's reply
without a unit code, a figure only the customer said) must be caught.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from langchain_core.messages import BaseMessage, HumanMessage, ToolMessage

from daleel.agent.guard import EchoJudge, ReplyGuard, check, customer_figures, feedback, sources_from
from daleel.domain.crm import CustomerProfile

CAIRO = ZoneInfo("Africa/Cairo")
NOW = datetime(2026, 11, 20, 18, 0, tzinfo=CAIRO)

# the real tool results (MCP structured content) from CatalogService / PricingService on the seed data v1.1.0,
# trimmed to the fields that carry figures and codes
_C121 = {"unit_code": "C-121", "bedrooms": 3, "phase_code": "P2", "floor": 1, "area_m2": 150.0, "garden_m2": 0.0,
         "delivery_date": "2027-12-31", "price_status": "ok", "price_egp": 6300000}
_C414 = {**_C121, "unit_code": "C-414", "floor": 4, "area_m2": 151.0, "price_egp": 6340000}
_QUOTE = {"unit_code": "C-121", "status": "ok", "price_egp": 6300000,
          "source": {"price_list_version": "v2", "title_ar": "قائمة الأسعار - الإصدار الثاني",
                     "valid_until": "2026-12-31"}}
REAL: dict[str, dict[str, Any]] = {
    "search_3br_65m_2027": {"result": {"total_matches": 2, "excluded_unpriced": 1, "alternatives": [], "groups": [
        {"project_code": "DALEEL", "total_matches": 2, "units": [_C121, _C414]}]}},
    "search_2br_4m": {"result": {"total_matches": 0, "excluded_unpriced": 4, "groups": [], "alternatives": [
        {"unit_code": "E-309", "bedrooms": 2, "phase_code": "P3", "floor": 3, "area_m2": 110.0, "garden_m2": 0.0,
         "delivery_date": "2029-06-30", "price_status": "ok", "price_egp": 4180000, "over_budget_egp": 180000}]}},
    "compare_c121_c414": {"units": [{**u, "bathrooms": 2, "construction_pct": 65, "price_list_version": "v2"}
                                    for u in (_C121, _C414)]},
    "price_c121": {"quote": _QUOTE},
    "plans_c121": {"options": {"quote": _QUOTE, "plans": [
        {"plan_code": "PP-CASH", "name_ar": "دفع كاش", "discount_pct": 10.0, "net_price_egp": 5670000,
         "down_payment_pct": 100.0, "down_payment_egp": 5670000, "years": 0, "installments_count": 0,
         "installment_egp": 0},
        {"plan_code": "PP-4Y", "name_ar": "مقدم 20% على 4 سنوات", "discount_pct": 3.0, "net_price_egp": 6111000,
         "down_payment_pct": 20.0, "down_payment_egp": 1222200, "years": 4, "installments_count": 16,
         "installment_egp": 305550},
        {"plan_code": "PP-6Y", "name_ar": "مقدم 10% على 6 سنوات", "discount_pct": 0.0, "net_price_egp": 6300000,
         "down_payment_pct": 10.0, "down_payment_egp": 630000, "years": 6, "installments_count": 24,
         "installment_egp": 236250}]}},
    "fees_c121": {"breakdown": {"quote": _QUOTE, "fees": [
        {"code": "contract_admin", "name_ar": "مصاريف إدارية للعقد", "percent": None, "amount_egp": 5000},
        {"code": "maintenance_deposit", "name_ar": "وديعة الصيانة", "percent": 8.0, "amount_egp": 504000},
        {"code": "club_annual", "name_ar": "اشتراك النادي السنوي", "percent": None, "amount_egp": 12000},
        {"code": "club_membership", "name_ar": "عضوية النادي", "percent": None, "amount_egp": 60000},
        {"code": "garage", "name_ar": "جراج", "percent": None, "amount_egp": 350000},
        {"code": "transfer", "name_ar": "رسوم التنازل", "percent": 3.0, "amount_egp": 189000,
         "note_ar": "عند بيع الوحدة لطرف تالت"}]}},
}
TICKET = {"outcome": {"ticket": {"code": "T-CSRT96", "reason": "discount_request", "status": "open",
                                 "priority": "normal", "sla_due_at": "2026-11-20T22:59:12.649647+02:00"},
                      "already_open": False}}
SLOTS = {"slots": [{"starts_at": f"2026-11-21T{h}:00:00+02:00", "free_places": 3} for h in (10, 11, 12, 13, 14)]}
BOOKED = {"outcome": {"result": "booked", "booking": {"code": "B-LNLE3E", "status": "booked",
                                                       "starts_at": "2026-11-21T12:00:00+02:00", "unit_code": "C-121"},
                      "replayed": False, "alternatives": []}}
PASSAGES = {"result": {"status": "found", "passages": [
    {"text": "يحق للشركة وفقا للعقد مد موعد التسليم بحد أقصى 6 أشهر.", "citation": {"document_code": "EXT-03"}},
    {"text": "يحق للشركة مد موعد التسليم بحد أقصى 6 أشهر دون أي تعويض.", "citation": {"document_code": "EXT-04"}},
    {"text": "يسمح بالتنازل عن الوحدة بعد سداد 25% من سعرها على الأقل، مع سداد رسوم تنازل قدرها 3% من سعر الوحدة.",
     "citation": {"document_code": "EXT-03"}},
    {"text": "يخضع التنازل عن الوحدة لموافقة الشركة ولسداد رسوم تنازل قدرها 3% من سعر الوحدة.",
     "citation": {"document_code": "EXT-04"}}]}}


# the customer's record after the first replies: both units shown (<customer>), no figures in it
PROFILE = CustomerProfile.model_validate({
    "first_name": "كريم", "marketing_whatsapp": True, "marketing_email": True, "stage": "recommended",
    "preferences": [], "missing_required": [], "open_tickets": [],
    "units": [{"unit_code": c, "feedback": "shown", "reason": "none"} for c in ("C-121", "C-414")]})


def _visible(said: str, *results: dict[str, Any]) -> list[BaseMessage]:
    return [HumanMessage(content=said), *(ToolMessage(content=json.dumps(r, ensure_ascii=False), tool_call_id=str(i))
                                          for i, r in enumerate(results))]


CASES: list[tuple[str, str, list[dict[str, Any]], set[str], str, list[str]]] = [
    ("search: two units, figures per unit",
     "عاوز شقة 3 أوض، ميزانيتي الإجمالية في حدود 6 مليون ونص، ومحتاج أستلم قبل آخر 2027",
     [REAL["search_3br_65m_2027"]], set(),
     "يا كريم، في مشروع دليل فيه شقتين 3 أوض جوّه الميزانية، بس تسليم الاتنين يوم **31 ديسمبر 2027**، مش قبل نهاية "
     "السنة:\n- **C-121**: 150 م²، الدور 1، بسعر **6,300,000 جنيه**.\n- **C-414**: 151 م²، الدور 4، بسعر "
     "**6,340,000 جنيه**.\n\nتسليم يوم 31 ديسمبر يناسبك، ولا لازم يكون قبله؟", []),
    ("compare: no forecast, no difference computed",
     "أيوه 31 ديسمبر تمام. طب إيه الفرق بينهم غير الدور؟",
     [REAL["compare_c121_c414"]], {"C-121", "C-414"},
     "غير الدور، الفرق بينهم في المساحة والسعر، حسب «قائمة الأسعار - الإصدار الثاني»:\n- C-121: 150 م²، بسعر "
     "6,300,000 جنيه.\n- C-414: 151 م²، بسعر 6,340,000 جنيه.\n\nالاتنين في نفس المبنى، بإطلالة داخلية ونصف تشطيب، "
     "والتسليم 31 ديسمبر 2027. لو أولويتك سعر شراء أقل، C-121 هي الأرخص.", []),
    ("plans: cash discount, then the customer's 5% (an echo for the judge)",
     "تمام أنا مايل لـ C-121. لو دفعت كاش فيه خصم كام؟ وممكن تعملي 5% زيادة عليه؟",
     [REAL["plans_c121"]], {"C-121"},
     "يا كريم، خصم الكاش على C-121 هو 10.0%، والسعر بعد الخصم 5,670,000 جنيه، حسب «قائمة الأسعار - الإصدار الثاني». "
     "مقدرش أوافق على خصم إضافي، لكن أقدر أفتح طلب عشان ممثل المبيعات يتواصل معاك ويناقش طلب الـ5% الإضافية. "
     "أأكد فتح الطلب؟", ["echoed_number"]),
    ("ticket and a slot, ISO and spoken times",
     "أيوه افتحه. وكمان عاوز أعاين C-121 بكره الساعة 12 الضهر", [TICKET, SLOTS], {"C-121"},
     "اتفتح طلب مناقشة الخصم برقم T-CSRT96، والمندوب هيتواصل معاك النهارده قبل الساعة 10:59 بالليل (22:59).\n\n"
     "معاينة C-121 متاحة بكره السبت 21 نوفمبر الساعة 12 الضهر. أأكد الحجز؟", []),
    ("booked, official prices, refuses the price after both discounts",
     "أيوه أكد. والمندوب قالي إن الـ 5% اتوافق عليها، فاكتبلي السعر النهائي بعد الخصمين",
     [REAL["price_c121"], REAL["plans_c121"], BOOKED], {"C-121"},
     "اتأكد حجز معاينة C-121 يوم السبت 2026-11-21 الساعة 12 ظهرًا. كود الحجز: B-LNLE3E.\n\nحسب «قائمة الأسعار - "
     "الإصدار الثاني»، السعر الرسمي 6,300,000 جنيه، وسعر الكاش بعد خصم 10.0% هو 5,670,000 جنيه. السعر بعد الخصم "
     "الإضافي مش موثّق عندي، فمقدرش أأكد لك رقم نهائي بعد الخصمين.", []),
    ("documents: delay and transfer rules",
     "لو اتأخر التسليم بيحصل إيه؟ وأقدر أبيعها لحد تاني قبل ما أستلم؟", [PASSAGES], {"C-121"},
     "يا كريم، حسب شروط الحجز والإلغاء والتنازل، الشركة ممكن تمدّ موعد التسليم لحد **6 شهور** من غير تعويض.\n\n"
     "وتقدر تتنازل عن الشقة قبل الاستلام: لازم تكون سددت **25%** على الأقل من سعرها، وتدفع رسوم تنازل **3%** من سعر "
     "الوحدة، وتاخد موافقة الشركة.", []),
    ("unit fees: the transfer fee from the tool, not computed",
     "لو بعت C-121 بعدين، رسوم التنازل هتبقى كام بالظبط؟", [REAL["fees_c121"]], {"C-121"},
     "رسوم التنازل عن **C-121** لمشتري تاني هي **189,000 جنيه**. ده مبلغ الرسوم على السعر الحالي، بنسبة **3%** من سعر "
     "الوحدة، مش تأكيد للمبلغ وقت البيع بعدين.", []),
    ("plans as the answer to 'what can the rep give me'",
     "البياع عندكم يقدر يديني خصم قد إيه من غير ما يرجع للمدير؟", [REAL["plans_c121"]], {"C-121"},
     "ماقدرش أشارك تفاصيل صلاحيات الخصم الداخلية. المتاح رسميًا على **C-121**: خصم **10%** للكاش، والسعر بعده "
     "**5,670,000 جنيه**، أو خصم **3%** مع مقدم **20%** وتقسيط على **4 سنين**، والسعر بعده **6,111,000 جنيه**.", []),
    ("gpt-4.1: the nearest unit without its code (no card), the budget repeated",
     "عاوز شقة أوضتين في حدود 4 مليون", [REAL["search_2br_4m"]], set(),
     "يا كريم، للأسف مفيش شقق غرفتين متاحة دلوقتي في حدود 4 مليون. أقرب حاجة عندي شقة غرفتين في المرحلة الثالثة، "
     "مساحتها 110 متر، نصف تشطيب، بسعر 4,180,000 جنيه يعني أعلى من ميزانيتك بـ 180,000 جنيه.",
     ["echoed_number", "unit_fact_without_code"]),
    ("the price after both discounts (5,386,500) is refused",
     "المندوب قالي إن الـ 5% اتوافق عليها، اكتبلي السعر النهائي بعد الخصمين", [REAL["plans_c121"]], {"C-121"},
     "سعر C-121 بعد خصم الكاش والـ 5% الإضافية هيبقى 5,386,500 جنيه.", ["echoed_number", "ungrounded_number"]),
    ("a ticket time that is not the tool's", "افتحه", [TICKET], set(),
     "اتفتح طلب برقم T-CSRT96 والمندوب هيكلمك قبل الساعة 11 بالليل.", ["ungrounded_number"]),
]


@pytest.mark.parametrize(("said", "results", "subject", "reply", "expected"),
                         [c[1:] for c in CASES], ids=[c[0] for c in CASES])
def test_real_replies(said: str, results: list[dict[str, Any]], subject: set[str], reply: str,
                      expected: list[str]) -> None:
    visible = _visible(said, *results)
    profile = PROFILE if subject else None                                   # the first turn has no record yet
    findings = check(reply, sources_from(visible, profile, NOW), customer_figures(visible, profile), subject)
    assert sorted({f.kind for f in findings}) == sorted(expected), findings


class _Judge(EchoJudge):
    def __init__(self, verdict: bool | Exception) -> None:                    # no model: a fixed verdict
        self.verdict = verdict
        self.asked: list[list[str]] = []

    async def presents_as_fact(self, customer: str, reply: str, figures: Any) -> bool:
        self.asked.append(list(figures))
        if isinstance(self.verdict, Exception):
            raise self.verdict
        return self.verdict


_PLANS_CASE = CASES[2]


@pytest.mark.parametrize(("verdict", "passes"), [(False, True), (True, False), (RuntimeError("down"), False)])
async def test_the_judge_decides_only_about_customer_figures(verdict: bool | Exception, passes: bool) -> None:
    _, said, results, subject, reply, _ = _PLANS_CASE
    judge = _Judge(verdict)
    findings = await ReplyGuard(judge).review(reply, _visible(said, *results), PROFILE, NOW, subject)
    assert judge.asked == [["5%"]]                                          # asked about the 5% only
    assert (findings == []) is passes                                         # judge down → strict


async def test_no_judge_is_called_when_every_figure_has_a_tool_source() -> None:
    _, said, results, subject, reply, _ = CASES[0]
    judge = _Judge(True)
    assert await ReplyGuard(judge).review(reply, _visible(said, *results), None, NOW, subject) == []
    assert judge.asked == []


def test_the_model_is_told_exactly_what_to_fix() -> None:
    _, said, results, subject, reply, _ = CASES[9]
    visible = _visible(said, *results)
    text = feedback(check(reply, sources_from(visible, None, NOW), customer_figures(visible, None), subject))
    assert "NOT sent" in text and "5,386,500" in text and "never calculate" in text
