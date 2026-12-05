"""What the customer sees while a turn runs ("بدوّرلك على وحدات تناسبك…"): fixed phrases tied to REAL steps.

The phrase comes from code — the step that is actually happening (a tool about to run, the guard sending a reply
back) — never from the model, so it can't promise something that isn't happening. One phrase per kind of step;
the same phrase twice in a row is sent once.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

STARTED = "started"
WRITING = "writing"
CHECKING = "checking"

_PHRASES: dict[str, str] = {
    STARTED: "ثواني بس…",
    "search_units": "بدوّرلك على وحدات تناسبك…",
    "search_rentals": "بدوّرلك على شقق إيجار تناسبك…",
    "search_lands": "بدوّرلك على أراضي تناسبك…",
    "get_unit_details": "بجيبلك تفاصيل الوحدة…",
    "compare_units": "بقارن بينهم…",
    "get_unit_layout": "بشوف مسقط الشقة…",
    "get_route_in_unit": "بشوفلك الطريق جوه الشقة…",
    "get_unit_price": "بجيبلك السعر الرسمي…",
    "get_payment_plans": "بشوف خطط السداد المتاحة…",
    "get_unit_fees": "بجيبلك الرسوم الإضافية…",
    "search_knowledge": "براجع مستندات المشروع…",
    "list_viewing_slots": "بشوف المواعيد الفاضية…",
    "book_viewing": "بجهزلك الحجز…",
    "reschedule_viewing": "بجهز التعديل…",
    "cancel_viewing": "بجهز الإلغاء…",
    "request_handoff": "بجهز طلبك لفريق المبيعات…",
    "cancel_ticket": "بجهز إلغاء الطلب…",
    CHECKING: "بتأكد من كل رقم قبل ما أبعتهولك…",
    WRITING: "بكتبلك الرد…",
}
QUIET = frozenset({"save_preferences", "record_unit_feedback", "opt_out", "get_customer_profile"})   # bookkeeping


@dataclass(frozen=True, slots=True)
class Status:
    """Output: one status line for the chat screen."""
    key: str                       # "search_units", "checking" ... (the UI may pick an icon by it)
    text: str                      # "بدوّرلك على وحدات تناسبك…"


def status_for(step: str) -> Status | None:
    """The phrase for a step, or None for steps the customer doesn't need to watch (saving a preference)."""
    if step in QUIET:
        return None
    return Status(step, _PHRASES.get(step, _PHRASES[STARTED]))


class StatusFeed:
    """Hands each NEW phrase to the listener (the SSE stream); repeats and quiet steps are dropped.
    A listener that fails never breaks the turn: the status line is a nicety, the reply is what matters."""

    def __init__(self, listener: Callable[[Status], None] | None = None) -> None:
        self._listener = listener
        self._last: str | None = None
        self.sent: list[str] = []                  # keys, in order (kept in the trace)

    def __call__(self, step: str) -> None:
        status = status_for(step)
        if status is None or status.text == self._last:
            return
        self._last = status.text
        self.sent.append(status.key)
        if self._listener is not None:
            try:
                self._listener(status)
            except Exception:                      # pragma: no cover - a broken listener must not fail the turn
                self._listener = None
