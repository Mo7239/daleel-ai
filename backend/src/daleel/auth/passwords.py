"""Passwords: argon2id hashes and the strength rule.

Why argon2id: a password is a LOW-entropy secret a human chose, so a leaked hash must be slow and memory-hungry to
guess offline. argon2id (the library's RFC 9106 profile: 64 MiB, 3 passes) makes every guess cost real memory.

Timing: checking a login for an account that does not exist still runs one argon2 verify (against a dummy hash),
so "no such email" and "wrong password" take the same time and look the same — nobody learns who is registered.
"""
from __future__ import annotations

import secrets
import string

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from daleel.core.errors import ValidationFailed

MIN_LENGTH = 8
MAX_LENGTH = 128                      # argon2 has no limit, but a 1 MB "password" is a cheap DoS


class WeakPassword(ValidationFailed):
    code = "weak_password"
    default_message_ar = "الباسورد ضعيف."


def check_strength(password: str) -> None:
    """The rule for passwords people CHOOSE (signup, reset, change). Raises WeakPassword with the reason."""
    if not MIN_LENGTH <= len(password) <= MAX_LENGTH:
        raise WeakPassword(f"الباسورد لازم يكون من {MIN_LENGTH} لـ {MAX_LENGTH} حرف.")
    if not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        raise WeakPassword("الباسورد لازم يكون فيه حرف ورقم على الأقل.")


def temporary_password(length: int = 12) -> str:
    """A password an admin hands to a new staff member (must be changed at first login). Always passes the rule.
    No look-alike characters (0/O, 1/l/I): it is read out or copied by hand."""
    alphabet = "".join(c for c in string.ascii_letters + string.digits if c not in "0O1lI")
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(length))
        if any(c.isalpha() for c in pw) and any(c.isdigit() for c in pw):
            return pw


class Passwords:
    """Hash and verify. Inject a cheaper `PasswordHasher` in tests only."""

    def __init__(self, hasher: PasswordHasher | None = None) -> None:
        self._hasher = hasher or PasswordHasher()
        self._dummy = self._hasher.hash("not-a-real-password-0")   # verified when the account doesn't exist

    def hash(self, password: str) -> str:
        if len(password) > MAX_LENGTH:
            raise WeakPassword(f"الباسورد لازم يكون من {MIN_LENGTH} لـ {MAX_LENGTH} حرف.")
        return self._hasher.hash(password)

    def verify(self, stored_hash: str | None, password: str) -> bool:
        """True only for a real account whose hash matches. `None` (no account) costs the same and is False."""
        if len(password) > MAX_LENGTH:
            password = password[:MAX_LENGTH]        # still spend the same time; the hash can't match anyway
        try:
            matched = self._hasher.verify(stored_hash or self._dummy, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False
        return matched and stored_hash is not None

    def needs_rehash(self, stored_hash: str) -> bool:
        """The hash was made with older parameters → re-hash it on the next successful login."""
        return self._hasher.check_needs_rehash(stored_hash)
