"""The chat's small pure pieces (2-b; the card updated in 3-a): conversation titles, the SSE wire format, a card."""
from __future__ import annotations

import json
import uuid
from datetime import date
from decimal import Decimal

from daleel.agent.chat import ErrorEvent, ReplyEvent, ReplyOut, StatusEvent, title_of
from daleel.agent.status import Status
from daleel.api.routes.chat import sse_event
from daleel.core.config import MediaSettings
from daleel.core.errors import Conflict
from daleel.domain.catalog import UnitDetails
from daleel.domain.enums import ConstructionStatus, Finishing, UnitStatus, UnitTypeCode, ViewType
from daleel.domain.pricing import QuoteStatus
from daleel.services.cards import UnitCard
from daleel.services.media import LocalMediaStore


def wire(text: str) -> tuple[str, dict[str, object]]:
    head, data = text.removesuffix("\n\n").split("\n")
    return head.removeprefix("event: "), json.loads(data.removeprefix("data: "))


def test_a_title_is_one_line_of_at_most_60_characters() -> None:
    assert title_of("  عاوز   شقة\nفي المرحلة الأولى ") == "عاوز شقة في المرحلة الأولى"
    long = "عاوز شقة 3 أوض " * 10
    assert len(title_of(long)) == 60 and title_of(long).endswith("…")


def test_each_event_is_one_sse_block_with_one_json_line() -> None:
    assert wire(sse_event(StatusEvent(Status("search_units", "بدوّرلك…")))) == (
        "status", {"key": "search_units", "text": "بدوّرلك…"})
    reply = ReplyOut(conversation_id=uuid.UUID(int=1), message_id=7, text="سطر\nوسطر تاني",
                     is_new_conversation=True, suggestions=["قارن بينهم"])
    event, data = wire(sse_event(ReplyEvent(reply)))
    assert event == "reply" and data["text"] == "سطر\nوسطر تاني"           # a newline in the text stays inside JSON
    assert data["cards"] == [] and data["awaiting_confirmation"] is False
    assert wire(sse_event(ErrorEvent(Conflict("مشغول")))) == ("error", {"code": "conflict", "message_ar": "مشغول"})


def _unit(price_status: QuoteStatus, price: int | None) -> UnitDetails:
    return UnitDetails(unit_code="B-418", unit_type=UnitTypeCode.APARTMENT_3BR, unit_type_ar="شقة 3 غرف", bedrooms=3,
                       phase_code="P1", phase_name_ar="المرحلة الأولى", construction_status=ConstructionStatus.READY,
                       building="B4", floor=4, area_m2=Decimal("165.5"), garden_m2=Decimal(0), view=ViewType.GARDEN,
                       finishing=Finishing.SEMI_FINISHED, delivery_date=date(2027, 6, 30), price_status=price_status,
                       price_egp=price, status=UnitStatus.AVAILABLE, bathrooms=2, construction_pct=100,
                       price_list_version="2026-Q4")


def test_a_card_says_a_price_only_when_it_may_be_said() -> None:
    store = LocalMediaStore(MediaSettings())
    card = UnitCard.of(_unit(QuoteStatus.OK, 4_350_000), ["photos/0123456789abcdef", "photos/fedcba9876543210"], store)
    assert card.price_egp == 4_350_000 and card.url == "/units/B-418" and card.area_m2 == 165.5
    assert card.finishing_ar == "نصف تشطيب" and card.view_ar == "حديقة"             # the master data's own words
    assert card.cover_url == "/media/photos/0123456789abcdef/card.webp" and card.photo_count == 2
    assert card.ready_now is True
    no_price = UnitCard.of(_unit(QuoteStatus.CONFLICTING_SOURCES, 4_350_000), [], store)
    assert no_price.price_egp is None and no_price.cover_url is None and no_price.photo_count == 0


def test_a_card_saved_before_the_new_fields_still_reads() -> None:
    old = {"code": "B-418", "type_ar": "شقة 3 غرف", "phase_ar": "المرحلة الأولى", "price_egp": 1, "area_m2": 1,
           "garden_m2": 0, "bedrooms": 3, "bathrooms": 2, "floor": 4, "view_ar": "x", "finishing_ar": "y",
           "delivery": "2027-06-30", "status": "available", "cover_url": None, "url": "/units/B-418"}
    card = UnitCard.model_validate(old)
    assert card.ready_now is False and card.photo_count == 0
