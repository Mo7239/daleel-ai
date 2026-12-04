"""Wrong-password lockout, shared by customers and staff (both tables carry the same three columns).

Race-free by construction: the caller loads the account row `SELECT ... FOR UPDATE` inside its transaction, so two
guesses arriving together are handled one after the other — the second sees the first's count. Without the row lock
both would read "4 failures", both write "5", and an attacker would get extra tries for free.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from http import HTTPStatus
from typing import Protocol

from daleel.core.config import AuthSettings
from daleel.core.errors import DaleelError


class Lockable(Protocol):
    failed_login_count: int
    locked_until: datetime | None
    last_login_at: datetime | None


class BadCredentials(DaleelError):
    """ONE answer for "no such account" and "wrong password" — nobody learns who is registered."""
    code = "bad_credentials"
    http_status = HTTPStatus.UNAUTHORIZED
    default_message_ar = "بيانات الدخول غلط."


class AccountLocked(DaleelError):
    code = "account_locked"
    http_status = HTTPStatus.TOO_MANY_REQUESTS
    default_message_ar = "الحساب اتقفل مؤقتًا بعد محاولات غلط كتير."


def ensure_not_locked(account: Lockable, now: datetime) -> None:
    if account.locked_until is not None and now < account.locked_until:
        wait = int((account.locked_until - now).total_seconds())
        minutes = max(-(-wait // 60), 1)
        raise AccountLocked(f"الحساب اتقفل مؤقتًا بعد محاولات غلط كتير. جرّب بعد {minutes} دقيقة، أو غيّر الباسورد.",
                            retry_after_s=wait)


def record_failure(account: Lockable, now: datetime, settings: AuthSettings) -> bool:
    """Count one wrong password. Returns True when this one locked the account (the count then starts over)."""
    if account.locked_until is not None and account.locked_until <= now:   # an old lock ran out: fresh start
        account.locked_until = None
        account.failed_login_count = 0
    account.failed_login_count += 1
    if account.failed_login_count >= settings.max_login_attempts:
        account.locked_until = now + timedelta(minutes=settings.lockout_minutes)
        account.failed_login_count = 0
        return True
    return False


def record_success(account: Lockable, now: datetime) -> None:
    account.failed_login_count = 0
    account.locked_until = None
    account.last_login_at = now