"""Account emails and the two outside services (Resend, Turnstile), with their HTTP faked — no network."""
from __future__ import annotations

import json

import httpx
import pytest
from pydantic import SecretStr

from daleel.auth.captcha import CaptchaFailed, Turnstile
from daleel.auth.contacts import Contact
from daleel.auth.email import RESEND_URL, EmailDeliveryFailed, ResendSender
from daleel.auth.email_templates import code_email, notice_email
from daleel.auth.senders import CodePurpose, Notice
from daleel.core.config import CaptchaSettings, EmailSettings
from daleel.domain.enums import ContactKind

SARA = Contact(ContactKind.EMAIL, "sara.mostafa@gmail.com")
SETTINGS = EmailSettings(resend_api_key=SecretStr("re_test_123"), site_url="https://daleel.example")


@pytest.mark.parametrize("purpose", list(CodePurpose))
def test_every_code_email_is_arabic_rtl_with_the_code(purpose: CodePurpose) -> None:
    email = code_email(purpose, "481516", 10)
    assert email.subject.endswith(": 481516") and "دليل" in email.subject
    assert 'dir="rtl"' in email.html and "4 8 1 5 1 6" in email.html and "10 دقايق" in email.html
    assert "481516" in email.text and "<" not in email.text                 # the plain-text twin is plain


def test_notice_emails_link_to_our_site() -> None:
    exists = notice_email(Notice.ACCOUNT_EXISTS, "https://daleel.example")
    assert "https://daleel.example/login" in exists.html and "https://daleel.example/forgot-password" in exists.text
    changed = notice_email(Notice.PASSWORD_CHANGED, "https://daleel.example")
    assert changed.subject == "الباسورد بتاعك اتغير" and "forgot-password" in changed.html


async def test_resend_gets_the_right_request() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": "em_1"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await ResendSender(SETTINGS, http).send_code(SARA, CodePurpose.SIGNUP, "481516", 10)
    request = seen[0]
    body = json.loads(request.content)
    assert str(request.url) == RESEND_URL and request.headers["authorization"] == "Bearer re_test_123"
    assert body["to"] == ["sara.mostafa@gmail.com"] and body["from"] == "دليل <onboarding@resend.dev>"
    assert body["subject"].endswith("481516") and body["text"] and body["html"]


@pytest.mark.parametrize("failure", [httpx.Response(422, json={"message": "bad"}), httpx.ConnectError("down")])
async def test_a_refused_or_unreachable_resend_raises(failure: httpx.Response | Exception) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        if isinstance(failure, Exception):
            raise failure
        return failure

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(EmailDeliveryFailed):
            await ResendSender(SETTINGS, http).send_notice(SARA, Notice.ACCOUNT_EXISTS)


def test_resend_needs_a_key() -> None:
    with pytest.raises(ValueError):
        ResendSender(EmailSettings(), httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200))))


def turnstile(answer: httpx.Response | Exception, seen: list[httpx.Request] | None = None) -> Turnstile:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if isinstance(answer, Exception):
            raise answer
        return answer

    settings = CaptchaSettings(enabled=True, turnstile_secret=SecretStr("1x0000000000000000000000000000000AA"))
    return Turnstile(settings, httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_turnstile_passes_a_real_token_and_sends_secret_and_ip() -> None:
    seen: list[httpx.Request] = []
    await turnstile(httpx.Response(200, json={"success": True}), seen).verify("tok-123", "41.33.12.7")
    form = seen[0].content.decode()
    assert "secret=1x0000" in form and "response=tok-123" in form and "remoteip=41.33.12.7" in form


@pytest.mark.parametrize(("token", "answer"), [
    (None, httpx.Response(200, json={"success": True})),                      # no token at all
    ("tok", httpx.Response(200, json={"success": False})),                    # Cloudflare says no
    ("tok", httpx.ConnectError("down")),                                     # unreachable → fail closed
    ("tok", httpx.Response(200, text="not json")),
])
async def test_turnstile_refuses(token: str | None, answer: httpx.Response | Exception) -> None:
    with pytest.raises(CaptchaFailed) as err:
        await turnstile(answer).verify(token, None)
    assert err.value.code == "captcha_failed" and err.value.message_ar == "اتأكد إنك مش روبوت وجرّب تاني."