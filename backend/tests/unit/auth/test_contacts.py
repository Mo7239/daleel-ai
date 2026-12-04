"""Contacts: every way of writing a number or an email ends as ONE string, and masking hides enough."""
from __future__ import annotations

import pytest

from daleel.auth.contacts import (
    InvalidContact,
    login_identifier,
    mask_email,
    mask_phone,
    normalize_email,
    normalize_phone,
)
from daleel.domain.enums import ContactKind


@pytest.mark.parametrize("raw", ["01012345678", "+20 10 1234 5678", "0020-101-234-5678", "٠١٠١٢٣٤٥٦٧٨",
                                 " 010 1234 5678 "])
def test_an_egyptian_mobile_has_one_form(raw: str) -> None:
    assert normalize_phone(raw) == "+201012345678"


def test_a_foreign_mobile_keeps_its_country() -> None:
    assert normalize_phone("+44 7911 123456") == "+447911123456"


@pytest.mark.parametrize("raw", ["0101234567", "0223456789", "abc", "", "+20 10"])
def test_not_a_mobile_is_refused(raw: str) -> None:            # too short, a landline, not a number
    with pytest.raises(InvalidContact):
        normalize_phone(raw)


@pytest.mark.parametrize(("raw", "norm"), [(" Sara.Mostafa@Gmail.COM ", "sara.mostafa@gmail.com"),
                                           ("karim@example.com", "karim@example.com")])
def test_an_email_is_lower_cased(raw: str, norm: str) -> None:
    assert normalize_email(raw) == norm


@pytest.mark.parametrize("raw", ["sara@", "sara.gmail.com", "sara@@gmail.com", ""])
def test_a_broken_email_is_refused(raw: str) -> None:
    with pytest.raises(InvalidContact):
        normalize_email(raw)


def test_the_login_box_takes_either() -> None:
    assert login_identifier("Sara@Gmail.com").kind is ContactKind.EMAIL
    phone = login_identifier("01012345678")
    assert (phone.kind, phone.value, phone.masked) == (ContactKind.PHONE, "+201012345678", "010*****678")


def test_masks() -> None:
    assert mask_email("sara.mostafa@gmail.com") == "s***@gmail.com"
    assert mask_phone("+201012345678") == "010*****678"
    assert mask_phone("+447911123456") == "+44 ***456"