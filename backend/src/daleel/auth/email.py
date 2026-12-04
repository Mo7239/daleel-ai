"""Sends the account emails through Resend's HTTP API (async httpx — never block the server while mailing).

A failed delivery raises, so `VerificationCodes.send` drops the code it just stored and the customer is told to
try again — a code nobody received never stays valid. Only the masked address reaches the logs.
"""
from __future__ import annotations

import httpx

from daleel.auth.contacts import Contact
from daleel.auth.email_templates import Email, code_email, notice_email
from daleel.auth.senders import CodePurpose, Notice
from daleel.core.config import EmailSettings
from daleel.core.logging import get_logger
from daleel.domain.enums import ContactKind

log = get_logger(__name__)

RESEND_URL = "https://api.resend.com/emails"


class EmailDeliveryFailed(RuntimeError):
    """Resend refused or could not be reached (the status code is kept, never the response body)."""


class ResendSender:
    def __init__(self, settings: EmailSettings, http: httpx.AsyncClient) -> None:
        if not settings.enabled:
            raise ValueError("EMAIL__RESEND_API_KEY is empty")
        self._s = settings
        self._http = http

    async def send_code(self, to: Contact, purpose: CodePurpose, code: str, minutes_valid: int) -> None:
        await self.deliver(to, code_email(purpose, code, minutes_valid), purpose.value)

    async def send_notice(self, to: Contact, notice: Notice) -> None:
        await self.deliver(to, notice_email(notice, self._s.site_url), notice.value)

    async def deliver(self, to: Contact, email: Email, kind: str) -> None:
        """Send any of our emails (codes, notices, booking confirmations). Raises EmailDeliveryFailed."""
        if to.kind is not ContactKind.EMAIL:
            raise ValueError("ResendSender only sends email")
        payload = {"from": self._s.from_address, "to": [to.value], "subject": email.subject,
                   "html": email.html, "text": email.text}
        headers = {"Authorization": f"Bearer {self._s.resend_api_key.get_secret_value()}"}
        try:
            response = await self._http.post(RESEND_URL, json=payload, headers=headers, timeout=self._s.timeout_s)
        except httpx.HTTPError as exc:
            raise EmailDeliveryFailed(f"resend unreachable: {type(exc).__name__}") from exc
        if response.status_code >= 300:
            log.error("email_rejected", status=response.status_code, kind=kind, to=to.masked)
            raise EmailDeliveryFailed(f"resend returned {response.status_code}")
        log.info("email_sent", kind=kind, to=to.masked)
