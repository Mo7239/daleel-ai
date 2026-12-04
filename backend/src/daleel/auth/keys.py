"""Keyed digests — one server secret, a separate key per purpose.

Why keyed (HMAC) and not a plain sha256: a verification code has only 1,000,000 values, and an email is guessable.
A plain hash of either is reversed in seconds by trying them all; an HMAC can't be computed without the server key,
so a Redis dump reveals neither the codes nor who requested them.

Why a key per purpose: the same secret signs the JWTs. Deriving `HMAC(secret, purpose)` gives each use its own key,
so a digest made for one purpose can never be replayed as another.
"""
from __future__ import annotations

import hashlib
import hmac


class Keys:
    def __init__(self, secret: str) -> None:
        if len(secret) < 32:
            raise ValueError("AUTH__JWT_SECRET must be at least 32 characters")
        self._root = secret.encode()
        self._derived: dict[str, bytes] = {}

    def _key(self, purpose: str) -> bytes:
        if purpose not in self._derived:
            self._derived[purpose] = hmac.new(self._root, b"daleel/" + purpose.encode(), hashlib.sha256).digest()
        return self._derived[purpose]

    def digest(self, purpose: str, *parts: str) -> str:
        """Hex HMAC of the parts (joined unambiguously). Same inputs → same digest; compare with `same`."""
        message = "\x1f".join(parts).encode()                 # unit separator: ("ab","c") ≠ ("a","bc")
        return hmac.new(self._key(purpose), message, hashlib.sha256).hexdigest()


def same(a: str, b: str) -> bool:
    """Constant-time comparison (a normal == leaks how many leading characters matched)."""
    return hmac.compare_digest(a.encode(), b.encode())