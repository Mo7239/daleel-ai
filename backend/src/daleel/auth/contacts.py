"""Phone and email: one canonical form each, so the same contact is always the same string.

Phones go through Google's libphonenumber with Egypt as the default region: "01012345678", "+20 10 1234 5678" and
"٠١٠١٢٣٤٥٦٧٨" are all "+201012345678". Only numbers that can receive a text count (mobile).
Emails are syntax-checked (no DNS lookup — no network on signup) and lower-cased whole.

This validates a FORM FIELD (a contact), it is not reading what a customer means — that stays the LLM's job.
"""
from __future__ import annotations

from dataclasses import dataclass

import phonenumbers
from email_validator import EmailNotValidError, validate_email
from phonenumbers import NumberParseException, PhoneNumberFormat, PhoneNumberType

from daleel.core.errors import ValidationFailed
from daleel.domain.enums import ContactKind

DEFAULT_REGION = "EG"
_TEXTABLE = {PhoneNumberType.MOBILE, PhoneNumberType.FIXED_LINE_OR_MOBILE}


class InvalidContact(ValidationFailed):
    code = "invalid_contact"
    default_message_ar = "وسيلة التواصل مش مظبوطة."


@dataclass(frozen=True, slots=True)
class Contact:
    """A normalized contact. `value` is what we store and compare; `masked` is what we show back."""
    kind: ContactKind
    value: str

    @property
    def masked(self) -> str:
        return mask_email(self.value) if self.kind is ContactKind.EMAIL else mask_phone(self.value)


def normalize_phone(raw: str, region: str = DEFAULT_REGION) -> str:
    try:
        number = phonenumbers.parse(raw.strip(), region)
    except NumberParseException as exc:
        raise InvalidContact("رقم الموبايل مش مظبوط.", reason=str(exc)) from exc
    if not phonenumbers.is_valid_number(number) or phonenumbers.number_type(number) not in _TEXTABLE:
        raise InvalidContact("اكتب رقم موبايل صحيح، مثلًا 01012345678.")
    return phonenumbers.format_number(number, PhoneNumberFormat.E164)


def normalize_email(raw: str) -> str:
    try:
        checked = validate_email(raw.strip(), check_deliverability=False)
    except EmailNotValidError as exc:
        raise InvalidContact("الإيميل مش مظبوط.", reason=str(exc)) from exc
    return checked.normalized.lower()


def contact(kind: ContactKind, raw: str) -> Contact:
    value = normalize_email(raw) if kind is ContactKind.EMAIL else normalize_phone(raw)
    return Contact(kind, value)


def login_identifier(raw: str) -> Contact:
    """The login box takes an email OR a phone: an "@" decides which (a phone never has one)."""
    return contact(ContactKind.EMAIL if "@" in raw else ContactKind.PHONE, raw)


def mask_email(email: str) -> str:
    """"sara.mostafa@gmail.com" → "s***@gmail.com" (enough to recognise, not enough to harvest)."""
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}"


def mask_phone(e164: str) -> str:
    """Egyptian numbers in the local form people know ("010*****678"); others keep the country code."""
    number = phonenumbers.parse(e164, None)
    if phonenumbers.region_code_for_number(number) == DEFAULT_REGION:
        digits = "0" + str(number.national_number)
        return f"{digits[:3]}*****{digits[-3:]}"
    return f"+{number.country_code} ***{str(number.national_number)[-3:]}"