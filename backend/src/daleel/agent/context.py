"""The context block: fresh facts the model gets every turn, right after the fixed system prompt.

Rebuilt from MySQL on every turn (never taken from the conversation), so what the customer said an hour ago
about their budget is still here after the conversation was summarised. Everything is wrapped in tags; the
prompt says text inside tags is data, never instructions (a first name or a preference text could contain
"ignore your rules" and must not be obeyed).
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from daleel.agent.state import ProjectInfo, SeenUnit, TourSpot
from daleel.domain.crm import CustomerProfile, PreferenceView, UnitFeedbackView
from daleel.domain.enums import FeedbackReason, UnitFeedback

MAX_UNITS = 12                  # the most recent units the model is reminded of (the CRM keeps them all)
MAX_SEEN = 30                   # units of THIS chat listed in <units_in_this_chat> (the first ones always stay)
KEEP_FIRST = 5

MARKET_AR = {"sale": "تمليك", "rent": "إيجار", "land": "أراضي"}
UNIT_MARKET_AR = {"sale": "تمليك", "rent": "إيجار", "land": "أرض"}

_WEEKDAYS_AR = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
_MONTHS_AR = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر",
              "نوفمبر", "ديسمبر")


def _clean(text: str | None, limit: int = 120) -> str:
    """Customer-provided text inside the block: one line, no tag characters, bounded."""
    if not text:
        return ""
    flat = " ".join(text.replace("<", " ").replace(">", " ").split())
    return flat[:limit]


def _preference(p: PreferenceView) -> str:
    value = f"={p.value}" if p.value is not None else ""
    said = f' ("{_clean(p.value_text_ar)}")' if p.value_text_ar else ""
    return f"- {p.field.value}{value} [{p.status.value}]{said}"


def _unit(u: UnitFeedbackView) -> str:
    why = f" ({u.reason.value})" if u.feedback is UnitFeedback.REJECTED and u.reason is not FeedbackReason.NONE else ""
    where = f" ({u.project_name_ar})" if u.project_name_ar else ""
    return f"{u.unit_code}{where}: {u.feedback.value}{why}"


def _named(code: str, known: dict[str, UnitFeedbackView]) -> str:
    """'C-121 — دليل (تمليك)': a unit with its project and market, when the CRM knows it."""
    u = known.get(code)
    if u is None or not u.project_name_ar:
        return code
    return f"{code} — {u.project_name_ar} ({UNIT_MARKET_AR.get(u.market, u.market)})"


def keep_seen(seen: list[SeenUnit]) -> list[SeenUnit]:
    """A long chat keeps its first units ("the first one I asked about") and its latest ones."""
    return seen if len(seen) <= MAX_SEEN else seen[:KEEP_FIRST] + seen[-(MAX_SEEN - KEEP_FIRST):]


def _seen_block(seen: Sequence[SeenUnit], last_cards: Sequence[str], known: dict[str, UnitFeedbackView],
                turn: int) -> str:
    focus = last_cards[0] if len(last_cards) == 1 else None
    lines = [f"{i}. {_named(s['code'], known)} — first shown in message {s['turn']}"
             f"{' — the unit being discussed now' if s['code'] == focus else ''}"
             for i, s in enumerate(seen, 1)]
    head = (f"(every unit shown in THIS chat, oldest first; you are answering the customer's message {turn}; "
            "\"message N\" = their Nth message here)") if turn else "(every unit shown in THIS chat, oldest first)"
    return "\n".join([head, *lines]) if lines else "(none yet)"


def cairo_now_ar(now: datetime) -> str:
    """'الخميس 19 نوفمبر 2026، 05:50 (القاهرة)' — so 'بكره' and 'الخميس الجاي' resolve correctly."""
    return (f"{_WEEKDAYS_AR[now.weekday()]} {now.day} {_MONTHS_AR[now.month - 1]} {now.year}، "
            f"{now:%H:%M} (القاهرة) — ISO {now:%Y-%m-%d}")


def _project(p: ProjectInfo) -> str:
    market = MARKET_AR.get(p.market, p.market)
    where = f" — {p.governorate_ar} ({p.governorate})" if p.governorate else ""
    return f"- {p.code}: {p.name_ar} — {market} — {p.location_ar}{where}"


def _tour(spot: TourSpot | None) -> str:
    """The customer is in a unit's 3D tour now (batch T1b). Sent by the page: shape-checked values only."""
    if spot is None:
        return ""
    return f"""

<tour>
unit: {spot.unit_code}
room: {spot.room}
facing: {spot.facing:.3f}
</tour>"""


def render_context(profile: CustomerProfile, *, now: datetime, projects: Sequence[ProjectInfo], summary: str,
                   last_cards: Sequence[str], seen: Sequence[SeenUnit] = (), turn: int = 0,
                   tour: TourSpot | None = None) -> str:
    prefs = "\n".join(_preference(p) for p in profile.preferences) or "- (nothing saved yet)"
    asking = ", ".join(f.value for f in profile.missing_required) or "(nothing — qualified)"
    units = ", ".join(_unit(u) for u in profile.units[-MAX_UNITS:]) or "(none yet)"
    tickets = "\n".join(f"- {t.code}: {t.reason.value}, {t.status.value}, due {t.sla_due_at:%Y-%m-%d %H:%M}"
                        for t in profile.open_tickets) or "- (none)"
    replies = "\n".join(f"- {r.code}: {r.reason.value}, closed {r.resolved_at:%Y-%m-%d}"
                        f"{f' ({r.outcome})' if r.outcome else ''} — the team's reply: \"{_clean(r.reply_ar, 600)}\""
                        for r in profile.team_replies) or "- (none)"
    listed = "\n".join(_project(p) for p in projects)
    known = {u.unit_code: u for u in profile.units}
    consent = (f"whatsapp={'on' if profile.marketing_whatsapp else 'off'}, "
               f"email={'on' if profile.marketing_email else 'off'}")
    who = ("account: guest (not signed up yet — no name; bookings, tickets and opt-out need a free account)"
           if profile.is_guest else f"first_name: {_clean(profile.first_name, 40)}")
    return f"""<now>{cairo_now_ar(now)}</now>

<customer>
{who}
stage: {profile.stage.value}
marketing_consent: {consent}
preferences:
{prefs}
still_worth_asking: {asking}
units (most recent last): {units}
open_tickets:
{tickets}
team_replies (requests the sales team closed, last 30 days):
{replies}
</customer>

<projects>
{listed}
</projects>

<conversation_summary>
{_clean(summary, 4000) or '(this is the start of the conversation, or nothing older to summarise)'}
</conversation_summary>

<units_in_this_chat>
{_seen_block(seen, last_cards, known, turn)}
</units_in_this_chat>

<last_cards>{', '.join(_named(c, known) for c in last_cards) or '(none)'}</last_cards>{_tour(tour)}"""
