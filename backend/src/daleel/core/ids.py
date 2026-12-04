"""Identifiers.

Internal primary keys are UUIDs. Human-facing references (tickets, bookings) get a short prefixed code that a
sales rep can read over the phone ("T-7F3K9Q") — never a database id.
"""
from __future__ import annotations

import secrets
import uuid

_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"     # no 0/O/1/I: easy to read aloud


def new_id() -> uuid.UUID:
    return uuid.uuid4()


def public_code(prefix: str, length: int = 6) -> str:
    """e.g. public_code('T') → 'T-7F3K9Q'."""
    if not prefix.isalpha() or not prefix.isupper():
        raise ValueError("prefix must be uppercase letters")
    return f"{prefix}-" + "".join(secrets.choice(_ALPHABET) for _ in range(length))
