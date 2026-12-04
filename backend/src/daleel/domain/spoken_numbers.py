"""Big numbers laid out the way an Egyptian says them, still in digits — what Daleel's voice reads (batch V3c).

VoiceTut reads digits well ("4 مليون", "200 ألف", "356"), but a long figure in one piece confuses it: "4,200,000" comes
out as "... و000". So only the long figures change: each one is split into its millions / thousands / the rest, the
empty parts dropped, the digits kept. Small numbers, times, percents and dates stay exactly as Daleel wrote them.

    4,200,000 جنيه      → 4 مليون و200 ألف جنيه              4,200,356   → 4 مليون و200 ألف و356
    800,000 · 800000    → 800 ألف                            4,000,000   → 4 مليون
    1,500,000           → مليون و500 ألف                     2,000,000   → مليونين
    9.125 مليون         → 9 مليون و125 ألف                   4,5 مليون   → 4 مليون و500 ألف
    500k                → 500 ألف                            3,000       → 3 آلاف
    01012345678         → 0 1 0 1 2 3 4 5 6 7 8 (a phone number, digit by digit)

Short unit signs after a number are written out, or the voice guesses ("177 م²" came out as "مساءً 2"):
    177 م² · م2 · m²    → 177 متر مربع                       850 ألف ج.م · EGP · ج → 850 ألف جنيه
    5 كم                → 5 كيلو

A number of 4 digits written without a comma (a year: 2027) is left alone. Only Daleel's own replies go through here.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")

# (size, one of it, two of it, 3-10 of it, more of it)
_SCALES = ((10**9, "مليار", "مليارين", "مليار", "مليار"),
           (10**6, "مليون", "مليونين", "مليون", "مليون"),
           (10**3, "ألف", "ألفين", "آلاف", "ألف"))
_SCALE_WORDS = {"مليار": 10**9, "مليون": 10**6, "ملايين": 10**6, "ألف": 10**3, "الف": 10**3, "آلاف": 10**3,
                "الاف": 10**3, "k": 10**3, "K": 10**3}

# a sign right after a number (spaces allowed), never inside a word: "177 م²", "850,000 ج.م"
_UNITS = ((re.compile(r"(?<=\d)(\s*)(?:م²|م2|m²|m2|متر²)(?![\w²])"), r"\1 متر مربع"),
          (re.compile(r"(?<=\d)(\s*)(?:ج\.\s?م\.?|EGP|L\.?E\.?|ج)(?![\w.])"), r"\1 جنيه"),
          (re.compile(r"(?<=\d)(\s*)كم(?![\w²])"), r"\1 كيلو"))

_N = r"(?<![\d.,])"                                      # a number starts here (not in the middle of another)
_E = r"(?!\d)"
_SCALED = re.compile(_N + r"(\d+(?:[.,]\d+)*)\s*(" + "|".join(_SCALE_WORDS) + r")(?!\w)")
_PHONE = re.compile(r"(?<![\d.,])\+?(0\d{3,}|(?<=\+)\d{8,})" + _E)
_GROUPED = re.compile(_N + r"(\d{1,3}(?:,\d{3})+)" + r"(?![\d,])")
_LONG = re.compile(_N + r"([1-9]\d{4,})" + _E)            # 5 digits or more without commas: a price, not a year


def grouped(n: int) -> str:
    """Input: a whole number. Output: its parts in digits, the empty ones dropped
    (4200356 → "4 مليون و200 ألف و356", 4200000 → "4 مليون و200 ألف")."""
    parts: list[str] = []
    for size, one, two, few, many in _SCALES:
        count, n = divmod(n, size)
        if count == 1:
            parts.append(one)
        elif count == 2:
            parts.append(two)
        elif 3 <= count <= 10:
            parts.append(f"{count} {few}")
        elif count:
            parts.append(f"{count} {many}")
    if n or not parts:
        parts.append(str(n))
    return " و".join(parts)


def _scaled(m: re.Match[str]) -> str:
    raw = m.group(1)
    commas = raw.split(",")
    grouping = len(commas) > 1 and all(len(g) == 3 for g in commas[1:])     # "1,500 ألف": thousands
    raw = "".join(commas) if grouping else raw.replace(",", ".")            # "4,5 مليون": a decimal comma
    try:
        return grouped(int(Decimal(raw) * _SCALE_WORDS[m.group(2)]))
    except InvalidOperation:
        return m.group(0)


def say_numbers(text: str) -> str:
    """Input: a reply with digits (Arabic or Latin). Output: the same reply, its long figures laid out in parts."""
    text = text.translate(_AR_DIGITS)
    for sign, words in _UNITS:
        text = sign.sub(words, text)
    text = re.sub(r"(?<=\d) {2,}(?=متر مربع|جنيه|كيلو)", " ", text)       # "177 م²" → "177 متر مربع", one space
    text = _SCALED.sub(_scaled, text)
    text = _PHONE.sub(lambda m: " ".join(m.group(1)), text)
    text = _GROUPED.sub(lambda m: grouped(int(m.group(1).replace(",", ""))), text)
    return _LONG.sub(lambda m: grouped(int(m.group(1))), text)
