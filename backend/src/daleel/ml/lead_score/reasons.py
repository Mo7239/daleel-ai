"""A score's reasons in Arabic (batch L1): what pushed this lead's probability up, and what held it down.

The model gives every feature a contribution to the score (LightGBM's own SHAP values). The biggest ones become short
sentences about what the customer did, with their own numbers — never "feature 17 = 3" — so a sales rep knows what to
say on the call. A feature that is NaN (not known) is never a reason: "we don't know their budget" is not something
the customer did.
"""
from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np

from .features import FEATURES

Text = Callable[[float], str]


def _n(v: float) -> str:
    return str(round(v)) if abs(v - round(v)) < 0.05 else f"{v:.1f}"


def _times(v: float) -> str:
    n = round(v)
    return "مرة" if n == 1 else "مرتين" if n == 2 else f"{n} مرات" if n <= 10 else f"{n} مرة"


def _days(v: float) -> str:
    n = round(v)
    return "النهارده" if n == 0 else "امبارح" if n == 1 else "من يومين" if n == 2 else f"من {n} يوم"


# feature → (why it raises the score, why it lowers it); None: that direction is never said
TEXTS: dict[str, tuple[Text | None, Text | None]] = {
    "days_since_signup": (lambda v: f"مسجّل من {_n(v)} يوم بس", lambda v: f"مسجّل من {_n(v)} يوم"),
    "days_since_active": (lambda v: f"آخر نشاط ليه {_days(v)}", lambda v: f"آخر نشاط ليه {_days(v)}"),
    "active_days_7": (lambda v: f"دخل {_n(v)} أيام الأسبوع ده", lambda v: "مدخلش كتير الأسبوع ده"),
    "active_days_30": (lambda v: f"دخل {_n(v)} يوم في الشهر", lambda v: "نشاطه في الشهر قليل"),
    "views_7": (lambda v: f"فتح {_n(v)} وحدة الأسبوع ده", lambda v: "مفتحش وحدات الأسبوع ده"),
    "views_30": (lambda v: f"فتح {_n(v)} وحدة في الشهر", lambda v: f"بيفتح وحدات كتير ({_n(v)}) من غير ما يقرر"),
    "views_trend": (lambda v: "نشاطه بيزيد الأسبوع ده", lambda v: "نشاطه بيقل"),
    "units_seen_30": (lambda v: f"شاف {_n(v)} وحدة مختلفة", lambda v: f"بيلف على وحدات كتير ({_n(v)}) من غير تركيز"),
    "top_unit_views_14": (lambda v: f"رجع لنفس الوحدة {_times(v)} في أسبوعين", None),
    "dwell_minutes_30": (lambda v: f"قعد {_n(v)} دقيقة على صفحات الوحدات", None),
    "favorites_30": (lambda v: f"حفظ {_n(v)} وحدة في المفضلة", None),
    "favorites_kept": (lambda v: f"عنده {_n(v)} وحدة في المفضلة", None),
    "shares_30": (lambda v: f"بعت وحدات لحد ({_times(v)})", None),
    "ask_daleel_30": (lambda v: f"سأل دليل عن وحدات {_times(v)}", None),
    "filters_30": (None, lambda v: "لسه بيدوّر بالفلاتر"),
    "chat_messages_7": (lambda v: f"كلم دليل الأسبوع ده ({_n(v)} رسالة)", None),
    "chat_messages_30": (lambda v: f"كلم دليل كتير ({_n(v)} رسالة في الشهر)", None),
    "conversations_30": (lambda v: f"فتح {_n(v)} محادثة مع دليل", None),
    "voice_messages_30": (lambda v: "بيكلم دليل بالصوت", None),
    "asked_plans_30": (lambda v: "سأل عن خطط السداد", None),
    "asked_price_30": (lambda v: "سأل عن الأسعار", None),
    "budget_stated": (lambda v: "قال ميزانيته", None),
    "timeline_months": (lambda v: "ناوي يشتري خلال شهر" if v <= 1 else f"ناوي يشتري خلال {_n(v)} شهور",
                        lambda v: f"ناوي يشتري بعد {_n(v)} شهر"),
    "investor": (lambda v: "بيشتري للاستثمار" if v >= 0.5 else "بيشتري يسكن",
                 lambda v: "بيشتري للاستثمار" if v >= 0.5 else "بيشتري يسكن"),
    "prefs_known": (lambda v: f"قال {_n(v)} من تفضيلاته", None),
    "units_fitting": (lambda v: f"فيه {_n(v)} وحدة متاحة على ميزانيته", lambda v: "مفيش وحدة متاحة في ميزانيته"
                      if v < 0.5 else f"الوحدات المتاحة في ميزانيته قليلة ({_n(v)})"),
    "cheapest_gap": (lambda v: "فيه وحدة أرخص من ميزانيته" if v <= 0 else "أرخص وحدة قريبة من ميزانيته",
                     lambda v: f"أرخص وحدة مناسبة أغلى من ميزانيته بـ {_n(v * 100)}%"),
    "viewings_booked": (lambda v: f"حجز {_n(v)} معاينة", None),
    "viewings_upcoming": (lambda v: "عنده معاينة جاية", None),
    "viewings_attended": (lambda v: f"حضر {_n(v)} معاينة", None),
    "viewings_no_show": (None, lambda v: f"مجاش لمعاينة ({_times(v)})"),
    "viewings_cancelled": (None, lambda v: f"لغى معاينة ({_times(v)})"),
    "days_since_attended": (lambda v: f"حضر معاينة {_days(v)}", lambda v: f"آخر معاينة حضرها {_days(v)}"),
    "requests_30": (lambda v: "طلب يكلم حد من الفريق", None),
    "asked_discount": (lambda v: "طلب خصم", None),
    "hours_to_claim": (lambda v: "الفريق رد على طلبه بسرعة", lambda v: f"طلبه استنى {_n(v)} ساعة قبل ما حد يستلمه"),
    "waiting_request": (None, lambda v: "عنده طلب لسه محدش استلمه"),
    "offers_opened_30": (lambda v: f"فتح {_n(v)} عرض", None),
    "offers_ignored_30": (None, lambda v: "مبيفتحش العروض"),
}
assert set(TEXTS) == set(FEATURES), "every feature needs its Arabic reason"


def reasons(values: np.ndarray, contributions: np.ndarray, top: int = 3) -> tuple[list[str], list[str]]:
    """(the biggest reasons for, the biggest reasons against) — `contributions` is one row of SHAP values (the
    features', without the bias column), in the model's raw units."""
    up: list[tuple[float, str]] = []
    down: list[tuple[float, str]] = []
    for name, v, c in zip(FEATURES, values, contributions, strict=True):
        if (isinstance(v, float) and math.isnan(v)) or abs(c) < 0.03:
            continue
        pos, neg = TEXTS[name]
        if c > 0 and pos is not None:
            up.append((c, pos(float(v))))
        elif c < 0 and neg is not None:
            down.append((-c, neg(float(v))))
    return _pick(up, top), _pick(down, top)


def _pick(xs: list[tuple[float, str]], top: int) -> list[str]:
    """The strongest first, each sentence once."""
    out: list[str] = []
    for _, text in sorted(xs, reverse=True):
        if text not in out:
            out.append(text)
    return out[:top]
