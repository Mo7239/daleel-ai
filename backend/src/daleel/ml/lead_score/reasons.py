"""A score's reasons in Arabic (batch L1): what pushed this lead's probability up, and what held it down.

The model gives every feature a contribution to the score (LightGBM's own SHAP values). The biggest ones become short
sentences about what the customer did, with their own numbers — never "feature 17 = 3" — so a sales rep knows what to
say on the call. A feature that is NaN (not known) is never a reason: "we don't know their budget" is not something
the customer did. And a sentence is said only when it is true of the customer: a model may find that NO chat with
Daleel nudged a score up a little against the average lead — right in numbers, but "talked to Daleel a lot" would
be a lie, so it is not said (its share still shows in the full SHAP breakdown).
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from .features import FEATURES

Text = Callable[[float], str]
When = Callable[[float], bool]


def _n(v: float) -> str:
    return str(round(v)) if abs(v - round(v)) < 0.05 else f"{v:.1f}"


def _count(v: float, one: str, two: str, few: str, many: str | None = None) -> str:
    """How people say a count: وحدة · وحدتين · 5 وحدات · 12 وحدة."""
    n = round(v)
    if n == 1:
        return one
    if n == 2:
        return two
    return f"{n} {few if 3 <= n <= 10 else (many or one)}"


def _times(v: float) -> str:
    return _count(v, "مرة", "مرتين", "مرات")


def _units(v: float) -> str:
    return _count(v, "وحدة", "وحدتين", "وحدات")


def _visits(v: float) -> str:
    return _count(v, "معاينة", "معاينتين", "معاينات")


def _day_count(v: float) -> str:
    return _count(v, "يوم", "يومين", "أيام")


def _days_ago(v: float) -> str:
    n = round(v)
    return "النهارده" if n == 0 else "امبارح" if n == 1 else f"من {_day_count(n)}"


def _some(v: float) -> bool:          # it happened (a count, or a yes)
    return v >= 0.5


def _none(v: float) -> bool:          # it didn't
    return v < 0.5


def _always(v: float) -> bool:
    return True


@dataclass(frozen=True)
class Say:
    """What a feature's contribution means in words: `up` when it raised the score, `down` when it lowered it —
    each said only when the customer's own value makes the sentence true (`up_if`, `down_if`)."""
    up: Text | None
    down: Text | None
    up_if: When = _always
    down_if: When = _always


TEXTS: dict[str, Say] = {
    "days_since_signup": Say(lambda v: f"مسجّل من {_day_count(v)} بس", lambda v: f"مسجّل من {_day_count(v)}",
                             up_if=lambda v: v <= 45, down_if=lambda v: v > 45),
    "days_since_active": Say(lambda v: f"آخر نشاط ليه {_days_ago(v)}", lambda v: f"آخر نشاط ليه {_days_ago(v)}",
                             up_if=lambda v: v <= 3, down_if=lambda v: v > 7),
    "active_days_7": Say(lambda v: f"دخل {_day_count(v)} الأسبوع ده", lambda v: "مدخلش الأسبوع ده",
                         up_if=_some, down_if=_none),
    "active_days_30": Say(lambda v: f"دخل {_day_count(v)} في الشهر", lambda v: "نشاطه في الشهر قليل",
                          up_if=lambda v: v >= 3, down_if=lambda v: v < 3),
    "views_7": Say(lambda v: f"فتح {_units(v)} الأسبوع ده", lambda v: "مفتحش وحدات الأسبوع ده",
                   up_if=_some, down_if=_none),
    "views_30": Say(lambda v: f"فتح {_units(v)} في الشهر", lambda v: f"بيفتح وحدات كتير ({_n(v)}) من غير ما يقرر",
                    up_if=_some, down_if=lambda v: v >= 15),
    "views_trend": Say(lambda v: "نشاطه بيزيد الأسبوع ده", lambda v: "نشاطه بيقل",
                       up_if=lambda v: v > 1.2, down_if=lambda v: v < 0.8),
    "units_seen_30": Say(lambda v: f"شاف {_units(v)} مختلفة",
                         lambda v: f"بيلف على وحدات كتير ({_n(v)}) من غير تركيز",
                         up_if=_some, down_if=lambda v: v >= 10),
    "top_unit_views_14": Say(lambda v: f"رجع لنفس الوحدة {_times(v)} في أسبوعين", None, up_if=lambda v: v >= 2),
    "dwell_minutes_30": Say(lambda v: f"قعد {_n(v)} دقيقة على صفحات الوحدات", None, up_if=lambda v: v >= 1),
    "favorites_30": Say(lambda v: f"حفظ {_units(v)} في المفضلة", None, up_if=_some),
    "favorites_kept": Say(lambda v: f"عنده {_units(v)} في المفضلة", None, up_if=_some),
    "shares_30": Say(lambda v: f"بعت وحدات لحد ({_times(v)})", None, up_if=_some),
    "ask_daleel_30": Say(lambda v: f"سأل دليل عن وحدات {_times(v)}", None, up_if=_some),
    "filters_30": Say(None, lambda v: "لسه بيدوّر بالفلاتر", down_if=_some),
    "chat_messages_7": Say(lambda v: f"كلم دليل الأسبوع ده ({_n(v)} رسالة)", None, up_if=_some),
    "chat_messages_30": Say(lambda v: f"كلم دليل كتير ({_n(v)} رسالة في الشهر)", None, up_if=lambda v: v >= 5),
    "conversations_30": Say(lambda v: f"فتح {_count(v, 'محادثة', 'محادثتين', 'محادثات')} مع دليل", None,
                            up_if=_some),
    "voice_messages_30": Say(lambda v: "بيكلم دليل بالصوت", None, up_if=_some),
    "asked_plans_30": Say(lambda v: "سأل عن خطط السداد", None, up_if=_some),
    "asked_price_30": Say(lambda v: "سأل عن الأسعار", None, up_if=_some),
    "budget_stated": Say(lambda v: "قال ميزانيته", None, up_if=_some),
    "timeline_months": Say(lambda v: "ناوي يشتري خلال شهر" if v <= 1 else f"ناوي يشتري خلال {_n(v)} شهور",
                           lambda v: f"ناوي يشتري بعد {_n(v)} شهر",
                           up_if=lambda v: v <= 6, down_if=lambda v: v > 6),
    "investor": Say(lambda v: "بيشتري للاستثمار" if v >= 0.5 else "بيشتري يسكن",
                    lambda v: "بيشتري للاستثمار" if v >= 0.5 else "بيشتري يسكن"),
    "prefs_known": Say(lambda v: f"قال {_n(v)} من تفضيلاته", None, up_if=lambda v: v >= 2),
    "units_fitting": Say(lambda v: f"فيه {_units(v)} متاحة على ميزانيته",
                         lambda v: "مفيش وحدة متاحة في ميزانيته" if v < 0.5
                         else f"الوحدات المتاحة في ميزانيته قليلة ({_n(v)})",
                         up_if=_some, down_if=lambda v: v < 5),
    "cheapest_gap": Say(lambda v: "فيه وحدة أرخص من ميزانيته" if v <= 0 else "أرخص وحدة قريبة من ميزانيته",
                        lambda v: f"أرخص وحدة مناسبة أغلى من ميزانيته بـ {_n(v * 100)}%",
                        up_if=lambda v: v <= 0.05, down_if=lambda v: v > 0.05),
    "viewings_booked": Say(lambda v: f"حجز {_visits(v)}", None, up_if=_some),
    "viewings_upcoming": Say(lambda v: "عنده معاينة جاية", None, up_if=_some),
    "viewings_attended": Say(lambda v: f"حضر {_visits(v)}", None, up_if=_some),
    "viewings_no_show": Say(None, lambda v: f"مجاش لمعاينة ({_times(v)})", down_if=_some),
    "viewings_cancelled": Say(None, lambda v: f"لغى معاينة ({_times(v)})", down_if=_some),
    "days_since_attended": Say(lambda v: f"حضر معاينة {_days_ago(v)}",
                               lambda v: f"آخر معاينة حضرها {_days_ago(v)}",
                               up_if=lambda v: v <= 14, down_if=lambda v: v > 14),
    "requests_30": Say(lambda v: "طلب يكلم حد من الفريق", None, up_if=_some),
    "asked_discount": Say(lambda v: "طلب خصم", None, up_if=_some),
    "hours_to_claim": Say(lambda v: "الفريق رد على طلبه بسرعة",
                          lambda v: f"طلبه استنى {_n(v)} ساعة قبل ما حد يستلمه",
                          up_if=lambda v: v <= 4, down_if=lambda v: v > 12),
    "waiting_request": Say(None, lambda v: "عنده طلب لسه محدش استلمه", down_if=_some),
    "offers_opened_30": Say(lambda v: f"فتح {_count(v, 'عرض', 'عرضين', 'عروض')}", None, up_if=_some),
    "offers_ignored_30": Say(None, lambda v: "مبيفتحش العروض", down_if=_some),
}
assert set(TEXTS) == set(FEATURES), "every feature needs its Arabic reason"

# each feature's short name, for the full explanation (every feature's share of one lead's score)
LABELS_AR: dict[str, str] = {
    "days_since_signup": "أيام من التسجيل",
    "days_since_active": "أيام من آخر نشاط",
    "active_days_7": "أيام نشاط في الأسبوع",
    "active_days_30": "أيام نشاط في الشهر",
    "views_7": "وحدات فتحها في الأسبوع",
    "views_30": "وحدات فتحها في الشهر",
    "views_trend": "اتجاه نشاطه",
    "units_seen_30": "وحدات مختلفة شافها",
    "top_unit_views_14": "رجوعه لنفس الوحدة",
    "dwell_minutes_30": "دقايق على صفحات الوحدات",
    "favorites_30": "حفظ في المفضلة (الشهر)",
    "favorites_kept": "اللي في المفضلة دلوقتي",
    "shares_30": "مشاركة وحدات",
    "ask_daleel_30": "اسأل دليل",
    "filters_30": "استخدام الفلاتر",
    "chat_messages_7": "رسايل لدليل (الأسبوع)",
    "chat_messages_30": "رسايل لدليل (الشهر)",
    "conversations_30": "محادثات مع دليل",
    "voice_messages_30": "رسايل بالصوت",
    "asked_plans_30": "سأل عن خطط السداد",
    "asked_price_30": "سأل عن الأسعار",
    "budget_stated": "قال ميزانيته",
    "timeline_months": "ناوي يشتري بعد (شهور)",
    "investor": "استثمار ولا سكن",
    "prefs_known": "تفضيلات قالها",
    "units_fitting": "وحدات متاحة على ميزانيته",
    "cheapest_gap": "أرخص وحدة قصاد ميزانيته",
    "viewings_booked": "معاينات حجزها",
    "viewings_upcoming": "معاينات جاية",
    "viewings_attended": "معاينات حضرها",
    "viewings_no_show": "معاينات ماجاش ليها",
    "viewings_cancelled": "معاينات لغاها",
    "days_since_attended": "أيام من آخر معاينة",
    "requests_30": "طلبات للفريق",
    "asked_discount": "طلب خصم",
    "hours_to_claim": "ساعات لحد ما الفريق استلم طلبه",
    "waiting_request": "طلب لسه محدش استلمه",
    "offers_opened_30": "عروض فتحها",
    "offers_ignored_30": "عروض تجاهلها",
}
assert set(LABELS_AR) == set(FEATURES), "every feature needs its Arabic name"


def reasons(values: np.ndarray, contributions: np.ndarray, top: int = 3) -> tuple[list[str], list[str]]:
    """(the biggest reasons for, the biggest reasons against) — `contributions` is one row of SHAP values (the
    features', without the bias column), in the model's raw units."""
    up: list[tuple[float, str]] = []
    down: list[tuple[float, str]] = []
    for name, v, c in zip(FEATURES, values, contributions, strict=True):
        value = float(v)
        if math.isnan(value) or abs(c) < 0.03:
            continue
        say = TEXTS[name]
        if c > 0 and say.up is not None and say.up_if(value):
            up.append((c, say.up(value)))
        elif c < 0 and say.down is not None and say.down_if(value):
            down.append((-c, say.down(value)))
    return _pick(up, top), _pick(down, top)


def _pick(xs: list[tuple[float, str]], top: int) -> list[str]:
    """The strongest first, each sentence once."""
    out: list[str] = []
    for _, text in sorted(xs, reverse=True):
        if text not in out:
            out.append(text)
    return out[:top]
