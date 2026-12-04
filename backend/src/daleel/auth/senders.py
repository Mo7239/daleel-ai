"""Who delivers codes and account notices — one sender per contact kind.

The services only know `ContactSender`. Today: `ConsoleSender` (prints to the terminal, development only).
Batch 1-b adds the email sender (Resend/Brevo, free) and an SMS sender; which kinds are LIVE comes from
`AUTH__VERIFY_CONTACTS`, so a kind without a real sender is refused up front instead of failing silently.
"""
from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING, Protocol

from daleel.auth.contacts import Contact
from daleel.core.errors import ValidationFailed
from daleel.core.logging import get_logger
from daleel.domain.enums import ContactKind

if TYPE_CHECKING:                       # email_templates imports this module: no import cycle at run time
    from daleel.auth.email_templates import Email

log = get_logger(__name__)


class CodePurpose(StrEnum):
    """Why a code is sent (part of its key: a signup code can't reset a password)."""
    SIGNUP = "signup"              # confirm the contact a new account is created with
    CONTACT = "contact"            # confirm a second contact from the dashboard
    RESET = "reset"                # reset a forgotten password


class Notice(StrEnum):
    """Account messages that carry no code."""
    ACCOUNT_EXISTS = "account_exists"        # someone signed up with a contact that already has an account
    PASSWORD_CHANGED = "password_changed"    # security notice after a reset or change


class ContactSender(Protocol):
    async def send_code(self, to: Contact, purpose: CodePurpose, code: str, minutes_valid: int) -> None: ...

    async def send_notice(self, to: Contact, notice: Notice) -> None: ...


class MailTransport(Protocol):
    """Sends one ready email (the booking confirmation uses it; ResendSender and ConsoleSender both are one)."""

    async def deliver(self, to: Contact, email: Email, kind: str) -> None: ...


class ContactNotSupported(ValidationFailed):
    code = "contact_not_supported"
    default_message_ar = "التأكيد بالموبايل مش متاح لسه، استخدم الإيميل."


class ConsoleSender:
    """Development only: the code goes to the log so you can type it in. Never wired in staging/production."""

    async def send_code(self, to: Contact, purpose: CodePurpose, code: str, minutes_valid: int) -> None:
        log.warning("dev_code", to=to.masked, kind=to.kind.value, purpose=purpose.value, code=code,
                    minutes_valid=minutes_valid)

    async def send_notice(self, to: Contact, notice: Notice) -> None:
        log.warning("dev_notice", to=to.masked, kind=to.kind.value, notice=notice.value)

    async def deliver(self, to: Contact, email: Email, kind: str) -> None:
        """Any other email (a booking confirmation ...): its subject and text go to the log."""
        log.warning("dev_email", to=to.masked, kind=kind, subject=email.subject, text=email.text)


class Senders:
    """Routes by contact kind and refuses kinds that aren't live."""

    def __init__(self, by_kind: dict[ContactKind, ContactSender], live: list[ContactKind]) -> None:
        missing = [k.value for k in live if k not in by_kind]
        if missing:
            raise ValueError(f"no sender configured for live contact kinds: {missing}")
        self._by_kind = by_kind
        self._live = frozenset(live)

    def is_live(self, kind: ContactKind) -> bool:
        return kind in self._live

    def for_contact(self, to: Contact) -> ContactSender:
        if to.kind not in self._live:
            raise ContactNotSupported(kind=to.kind.value)
        return self._by_kind[to.kind]
