"""Long figures laid out in parts for Daleel's voice (batches V3c, V3d): "4,200,000" → "4 مليون و200 ألف", digits
kept; "م²" after a number → "متر مربع"."""
from __future__ import annotations

import random
import re

import pytest

from daleel.domain.spoken_numbers import grouped, say_numbers


@pytest.mark.parametrize(("n", "said"), [
    (0, "0"), (356, "356"), (1000, "ألف"), (2000, "ألفين"), (3000, "3 آلاف"), (10_000, "10 آلاف"),
    (11_000, "11 ألف"), (800_000, "800 ألف"), (1_000_000, "مليون"), (1_500_000, "مليون و500 ألف"),
    (2_000_000, "مليونين"), (4_000_000, "4 مليون"), (4_200_000, "4 مليون و200 ألف"),
    (4_200_356, "4 مليون و200 ألف و356"), (5_547_299, "5 مليون و547 ألف و299"), (1_001_001, "مليون وألف و1"),
    (12_000_000, "12 مليون"), (2_500_000_000, "مليارين و500 مليون"),
])
def test_parts_in_digits(n: int, said: str) -> None:
    assert grouped(n) == said


_SIZE = {"مليار": 10**9, "مليون": 10**6, "ألف": 1000, "آلاف": 1000}
_WORD = {"مليارين": 2 * 10**9, "مليونين": 2 * 10**6, "ألفين": 2000, "مليار": 10**9, "مليون": 10**6, "ألف": 1000}


def _read_back(said: str) -> int:
    """The parts → the number again, written independently of grouped()."""
    total = 0
    for part in said.split(" و"):
        m = re.fullmatch(r"(\d+)(?: (\S+))?", part)
        total += _WORD[part] if m is None else int(m.group(1)) * _SIZE.get(m.group(2) or "", 1)
    return total


def test_every_number_reads_back_to_itself() -> None:
    rng = random.Random(2026)                    # the same numbers every run
    numbers = [*range(0, 20_001), *(rng.randrange(10**11) for _ in range(20_000))]
    assert [n for n in numbers if _read_back(grouped(n)) != n] == []
    assert all(not said.endswith("000") for said in map(grouped, numbers))   # the reason for all this


@pytest.mark.parametrize(("text", "said"), [
    ("سعرها 4,200,000 جنيه", "سعرها 4 مليون و200 ألف جنيه"),                    # never "و000"
    ("4,200,356", "4 مليون و200 ألف و356"),
    ("800000 جنيه", "800 ألف جنيه"),                                            # no commas: still a price
    ("٤٬٢٠٠٬٠٠٠ جنيه", "4 مليون و200 ألف جنيه"),                               # Arabic digits and separator
    ("9.125 مليون", "9 مليون و125 ألف"),
    ("4,5 مليون", "4 مليون و500 ألف"),                                          # a decimal comma
    ("1,500 ألف", "مليون و500 ألف"),                                            # a thousands comma
    ("500k", "500 ألف"),
    ("4 مليون و200 ألف", "4 مليون و200 ألف"),                                   # already in parts: unchanged
    ("رقمي 01012345678", "رقمي 0 1 0 1 2 3 4 5 6 7 8"),                         # a phone: digit by digit
    ("مساحتها 177 م²", "مساحتها 177 متر مربع"),                                 # not "مساءً 2"
    ("177م² · 120 م2 · 150 m²", "177 متر مربع · 120 متر مربع · 150 متر مربع"),
    ("جنينة 61 م²، وسعرها 9,125,000 جنيه", "جنينة 61 متر مربع، وسعرها 9 مليون و125 ألف جنيه"),
    ("850,000 ج.م · 1,200,000 EGP · 500 ج", "850 ألف جنيه · مليون و200 ألف جنيه · 500 جنيه"),
    ("على بعد 5 كم", "على بعد 5 كيلو"),
    ("الفيلا في الجميلة والكمبوند", "الفيلا في الجميلة والكمبوند"),                # words are never touched
    ("سنة 2027، 145 متر، مقدم 10% الساعة 11:30", "سنة 2027، 145 متر، مقدم 10% الساعة 11:30"),   # left alone
])
def test_numbers_inside_a_reply(text: str, said: str) -> None:
    assert say_numbers(text) == said
