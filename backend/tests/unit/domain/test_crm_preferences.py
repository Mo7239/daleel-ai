"""Shape checks on what the agent writes about a customer (the MODEL understands; this only validates form)."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from daleel.domain.crm import PreferenceUpdate, normalise_value
from daleel.domain.enums import PreferenceField, PreferenceStatus
from daleel.services.customer_facts import preference_ar

F, S = PreferenceField, PreferenceStatus


@pytest.mark.parametrize(("field", "raw", "stored"), [
    (F.BUDGET_TOTAL, 9_500_000, "9500000"),
    (F.BUDGET_TOTAL, "9500000.0", "9500000"),
    (F.UNIT_TYPE, "Apartment_3BR", "apartment_3br"),
    (F.READY_NOW, True, "true"),
    (F.GARDEN_REQUIRED, "FALSE", "false"),
    (F.DELIVERY_BY, "2027-06-30", "2027-06-30"),
    (F.PHASE, "p2", "P2"),
    (F.VIEW, "pool", "pool"),
    (F.PURCHASE_TIMELINE, 2, "2"),
    (F.PROJECT, "daleel", "DALEEL"),
    (F.PROJECT, " new_capital-2 ", "NEW_CAPITAL-2"),
    (F.GOVERNORATE, "Dakahlia", "dakahlia"),
    (F.GOVERNORATE, " kafr_el_sheikh ", "kafr_el_sheikh"),
])
def test_values_are_normalised(field: PreferenceField, raw: str | int | bool, stored: str) -> None:
    assert normalise_value(field, raw) == stored


@pytest.mark.parametrize(("field", "raw"), [
    (F.BUDGET_TOTAL, "cheap"), (F.BUDGET_TOTAL, -5), (F.BUDGET_TOTAL, True),
    (F.UNIT_TYPE, "villa"), (F.READY_NOW, "maybe"), (F.DELIVERY_BY, "next summer"),
    (F.PHASE, "phase two"), (F.PURCHASE_TIMELINE, 500),
    (F.GOVERNORATE, "المنصورة"), (F.GOVERNORATE, "mansoura"),       # a governorate's code, never a city
])
def test_wrong_shapes_are_rejected(field: PreferenceField, raw: str | int | bool) -> None:
    with pytest.raises(ValueError):
        normalise_value(field, raw)


def test_stated_needs_a_value_and_is_normalised() -> None:
    assert PreferenceUpdate(field=F.BUDGET_TOTAL, status=S.STATED, value="7000000").value == "7000000"
    with pytest.raises(ValidationError):
        PreferenceUpdate(field=F.BUDGET_TOTAL, status=S.STATED)


@pytest.mark.parametrize("status", [S.DONT_CARE, S.DECLINED, S.NEEDS_CHOICE])
def test_statuses_without_a_value(status: PreferenceStatus) -> None:
    assert PreferenceUpdate(field=F.VIEW, status=status).value is None
    with pytest.raises(ValidationError):
        PreferenceUpdate(field=F.VIEW, status=status, value="pool")


def test_unknown_keys_are_refused() -> None:
    with pytest.raises(ValidationError):
        PreferenceUpdate.model_validate({"field": "view", "status": "stated", "value": "pool", "mood": "happy"})


@pytest.mark.parametrize("raw", ["دليل", "D", "DALEEL PROJECT", "X" * 21])
def test_a_project_must_look_like_a_project_code(raw: str) -> None:
    """Shape only: an Arabic name or a sentence is not a code (that the project EXISTS is the service's check)."""
    with pytest.raises(ValueError, match="project code"):
        normalise_value(F.PROJECT, raw)


def test_the_team_reads_a_governorate_in_arabic() -> None:
    assert preference_ar(F.GOVERNORATE, "dakahlia", {}) == "المحافظة: الدقهلية"
