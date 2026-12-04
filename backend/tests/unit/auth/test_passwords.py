"""Passwords: the strength rule, argon2id round-trips, and the same answer for "no account" and "wrong password"."""
from __future__ import annotations

import pytest
from argon2 import PasswordHasher

from daleel.auth.passwords import Passwords, WeakPassword, check_strength, temporary_password

FAST = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)        # tests only: real cost is 64 MiB × 3


@pytest.mark.parametrize("pw", ["Daleel2026", "سارة2026مصطفى", "a1234567", "x" * 127 + "1"])
def test_good_passwords_pass(pw: str) -> None:
    check_strength(pw)


@pytest.mark.parametrize(("pw", "reason"), [
    ("abc123", "من 8"),                       # short
    ("abcdefgh", "حرف ورقم"),                 # no digit
    ("12345678", "حرف ورقم"),                 # no letter
    ("a1" * 65, "من 8"),                      # 130 chars: too long
])
def test_weak_passwords_say_why(pw: str, reason: str) -> None:
    with pytest.raises(WeakPassword) as err:
        check_strength(pw)
    assert reason in err.value.message_ar and err.value.code == "weak_password"


def test_hash_and_verify() -> None:
    pwds = Passwords(FAST)
    stored = pwds.hash("Daleel2026")
    assert stored.startswith("$argon2id$") and "Daleel2026" not in stored
    assert pwds.verify(stored, "Daleel2026")
    assert not pwds.verify(stored, "daleel2026")
    assert pwds.hash("Daleel2026") != stored                         # a fresh salt every time


def test_no_account_is_just_false() -> None:
    pwds = Passwords(FAST)
    assert pwds.verify(None, "not-a-real-password-0") is False      # even the dummy's own password
    assert pwds.verify("garbage-not-a-hash", "Daleel2026") is False


def test_old_parameters_need_a_rehash() -> None:
    old = Passwords(FAST).hash("Daleel2026")
    assert Passwords(PasswordHasher(time_cost=2, memory_cost=16, parallelism=1)).needs_rehash(old)
    assert not Passwords(FAST).needs_rehash(old)


def test_temporary_passwords_pass_the_rule_and_differ() -> None:
    made = {temporary_password() for _ in range(50)}
    assert len(made) == 50
    for pw in made:
        check_strength(pw)