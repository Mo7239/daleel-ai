"""Cloudflare Turnstile: a bot check with no puzzles — most people never see it, bots don't get through.

The page gets a one-time token from the Turnstile widget and sends it in the `X-Captcha-Token` header; we ask
Cloudflare whether it is real (with our secret and the visitor's IP). Every endpoint that sends a code or checks
a password requires it, so bots can't pump codes or guess passwords even before the per-IP limits kick in.
If Cloudflare can't be reached we fail CLOSED (refuse): an attacker must not be able to switch the check off.
"""
from __future__ import annotations

from typing import Protocol

import httpx

from daleel.core.config import CaptchaSettings
from daleel.core.errors import Forbidden
from daleel.core.logging import get_logger

log = get_logger(__name__)

SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


class CaptchaFailed(Forbidden):
    code = "captcha_failed"
    default_message_ar = "اتأكد إنك مش روبوت وجرّب تاني."


class CaptchaVerifier(Protocol):
    async def verify(self, token: str | None, ip: str | None) -> None: ...


class NoCaptcha:
    """CAPTCHA__ENABLED=false (local development and tests): everything passes."""

    async def verify(self, token: str | None, ip: str | None) -> None:
        return None


class Turnstile:
    def __init__(self, settings: CaptchaSettings, http: httpx.AsyncClient) -> None:
        self._secret = settings.turnstile_secret.get_secret_value()
        self._timeout = settings.timeout_s
        self._http = http

    async def verify(self, token: str | None, ip: str | None) -> None:
        if not token or len(token) > 2048:
            raise CaptchaFailed(reason="no captcha token")
        form = {"secret": self._secret, "response": token}
        if ip:
            form["remoteip"] = ip
        try:
            response = await self._http.post(SITEVERIFY_URL, data=form, timeout=self._timeout)
            ok = response.status_code == 200 and response.json().get("success") is True
        except (httpx.HTTPError, ValueError) as exc:
            log.error("captcha_unreachable", error=type(exc).__name__)
            raise CaptchaFailed(reason="turnstile unreachable") from exc
        if not ok:
            raise CaptchaFailed(reason="turnstile said no")