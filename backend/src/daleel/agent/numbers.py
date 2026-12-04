"""Reading the numbers in a text, with WHAT each one is — the parser behind the reply guard.

"9,125,000 جنيه" = "9.125 مليون" = "9 مليون و125 ألف" = "٩٬١٢٥٬٠٠٠" are one value: 9125000, kind `money`.
The word next to a number gives its kind (جنيه → money, % → percent, الدور → floor, الساعة → hour ...), so the
guard can say "this 10% is a discount the tools never gave", not just "10 appears somewhere".

This reads OUR texts (the model's reply, the tools' JSON). On the customer's messages it is only used to collect
the figures they wrote, so the guard knows where a figure came from — never to understand what they want.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_STRIP = "،,.؟?!:;()«»\"'*_[]"                         # punctuation / Markdown around a word

SCALES = {"مليون": 10**6, "ملايين": 10**6, "م": 10**6, "m": 10**6, "million": 10**6,
          "ألف": 10**3, "الف": 10**3, "آلاف": 10**3, "الاف": 10**3, "k": 10**3, "thousand": 10**3}
WORD_NUMBERS = {"مليون": 10**6, "مليونين": 2 * 10**6, "ألفين": 2000, "الفين": 2000}
FRACTIONS = {"ونص": Decimal("0.5"), "ونصف": Decimal("0.5"), "وربع": Decimal("0.25"), "وتلت": Decimal(1) / 3}

# a spelled-out amount ("تسعة مليون", "عشرة في المية"): the reply must use digits, so it can be checked
SPELLED = re.compile(
    r"(?<!\w)(واحد|اتنين|إثنين|اثنين|تلات[ةه]?|ثلاث[ةه]?|اربع[ةه]?|أربع[ةه]?|خمس[ةه]?|ست[ةه]?|سبع[ةه]?|"
    r"تمان[يي]?[ةه]?|ثماني[ةه]?|تسع[ةه]?|عشر[ةه]?|عشرين|تلاتين|ثلاثين|اربعين|أربعين|خمسين|ستين|سبعين|"
    r"تمانين|ثمانين|تسعين|مي[ةه]|مائ[ةه]|ميت|ميتين|تلتمي[ةه]|ربعمي[ةه]|خمسمي[ةه]|نص)"
    r"\s+(مليون|ملايين|ألف|الف|آلاف|في\s*المي[ةه]|بالمي[ةه]|%)")

COUNT_NOUNS = {"وحدات", "وحدة", "وحده", "شقق", "شقة", "شقه", "اختيارات", "خيارات", "مشاريع", "مشروع", "صور",
               "units", "options"}
KIND_AFTER = {"جنيه": "money", "ج": "money", "egp": "money", "%": "pct", "سنة": "years", "سنين": "years",
              "سنوات": "years", "متر": "area", "م2": "area", "م²": "area", "قسط": "installments",
              "أقساط": "installments", "اقساط": "installments", "أوض": "rooms", "اوض": "rooms", "غرف": "rooms",
              "أوضة": "rooms", "اوضة": "rooms", "حمام": "rooms", "حمامات": "rooms"}
KIND_BEFORE = {"الدور": "floor", "دور": "floor", "الساعة": "hour", "الساعه": "hour"}
PCT_QUALIFIER = {"خصم": "pct_discount", "الخصم": "pct_discount", "المقدم": "pct_down", "مقدم": "pct_down",
                 "الصيانة": "pct_fee", "صيانة": "pct_fee", "وديعة": "pct_fee"}
PERCENT_KINDS = ("pct_discount", "pct_down", "pct_fee", "pct")
_TOKEN = re.compile(r"\d+(?:[.,،]\d+)*|%|[^\s\d%]+")


@dataclass(frozen=True, slots=True)
class Amount:
    """One number as written in a text."""
    value: Decimal                 # 9125000
    written: str                   # "9.125 مليون" — what the guard quotes back to the model
    kind: str                      # "money" | "pct_discount" | "floor" | "hour" ... | "" (unknown)
    after: str                     # the word right after it ("وحدات" → a count, not a fact)


def normalize(text: str) -> str:
    return text.translate(_AR_DIGITS).replace("٫", ".").replace("٬", ",")


def to_decimal(raw: str) -> Decimal:
    """'9,125,000' → 9125000 · '9.125' → 9.125 · '4,5' → 4.5 (a comma before ≠3 digits is a decimal mark)."""
    s = raw.replace("،", ",")
    groups = s.split(",")
    if len(groups) > 1 and all(len(g) == 3 for g in groups[1:]):
        s = "".join(groups)
    elif len(groups) == 2:
        s = groups[0] + "." + groups[1]
    if s.count(".") > 1:                                   # 9.125.000 (dots as thousands)
        s = s.replace(".", "")
    try:
        return Decimal(s)
    except InvalidOperation:
        return Decimal(0)


def _word(token: str) -> str:
    return token.strip(_STRIP).lower()


def _bare(word: str) -> str:
    """"ومقدم" → "مقدم", "والدور" → "الدور": the conjunction glued to the qualifier."""
    return word[1:] if word.startswith("و") and len(word) > 3 else word


def amounts(text: str) -> list[Amount]:
    """Every number in a text with its scale words ("4 مليون ونص", "9 مليون و125 ألف") and its kind."""
    tokens = [m.group() for m in _TOKEN.finditer(normalize(text))]
    words = [_word(t) for t in tokens]

    def neighbour(i: int, step: int) -> str:               # the nearest real word, skipping "**" and the like
        j = i + step
        while 0 <= j < len(words) and not words[j]:
            j += step
        return words[j] if 0 <= j < len(words) else ""

    out: list[Amount] = []
    i = 0
    while i < len(tokens):
        if not tokens[i][0].isdigit():
            word = words[i]
            if word in WORD_NUMBERS and not neighbour(i, -1)[:1].isdigit() \
                    and not SPELLED.search(neighbour(i, -1) + " " + word):
                out.append(Amount(Decimal(WORD_NUMBERS[word]), word, "money", ""))
            i += 1
            continue
        value, written, j, scaled = to_decimal(tokens[i]), tokens[i], i + 1, False
        while j < len(tokens) and not words[j] and tokens[j] != "%":   # "6,300,000** جنيه"
            j += 1
        nxt = words[j] if j < len(words) else ""
        if nxt in SCALES:
            scale, scaled = SCALES[nxt], True
            value *= scale
            written += " " + tokens[j].strip(_STRIP)
            j += 1
            if j < len(tokens) and words[j] in FRACTIONS:
                value += FRACTIONS[words[j]] * scale
                written += " " + tokens[j].strip(_STRIP)
                j += 1
            if j < len(tokens) and tokens[j].startswith("و"):          # "9 مليون و125 ألف" / "و 125 ألف"
                rest, k = tokens[j][1:], j + 1
                if rest == "" and k < len(tokens) and tokens[k][0].isdigit():
                    part, k = tokens[k], k + 1
                elif rest[:1].isdigit():
                    part = rest
                else:
                    part = ""
                if part and k < len(tokens) and words[k] in SCALES and SCALES[words[k]] < scale:
                    value += to_decimal(part) * SCALES[words[k]]
                    written += f" و{part} {words[k]}"
                    j = k + 1
        after = "%" if j < len(tokens) and tokens[j] == "%" else (words[j] if j < len(words) else "")
        if after == "%":
            written += "%"
        kind = "money" if scaled else KIND_AFTER.get(after) or KIND_BEFORE.get(_bare(neighbour(i, -1)), "")
        if kind == "pct":                                  # which percent: the nearest qualifier, 3 words back
            back = [_bare(words[x]) for x in range(max(0, i - 3), i)]
            kind = next((PCT_QUALIFIER[w] for w in reversed(back) if w in PCT_QUALIFIER), "pct")
        out.append(Amount(value.normalize(), written, kind, after))
        i = j
    return out


def spelled_amounts(text: str) -> list[str]:
    return [m.group() for m in SPELLED.finditer(text)]


def is_small_count(a: Amount) -> bool:
    """"3 وحدات", "2 اختيارات": a count of things in the reply itself, not a fact to ground."""
    return a.value == a.value.to_integral() and 0 < a.value <= 10 and a.after in COUNT_NOUNS
