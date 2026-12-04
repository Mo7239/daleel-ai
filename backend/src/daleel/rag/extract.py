"""PDF → ordered lines with a structural role (title / heading / sub-heading / body).

Why poppler's `pdftohtml -xml`: it gives every text fragment with its position, font size and bold flag, which is
what tells a heading from a sentence. Its text is in VISUAL order (right-to-left drawn left-to-right), so each
fragment is turned back into logical order: reverse the string, then re-reverse the left-to-right runs (numbers,
Latin codes). `pdftotext` (logical order, correct ligatures) of the same file is used as a vocabulary to re-join
words that pdftohtml split inside a ligature ("دوبل كس" → "دوبلكس").

This parses OUR documents' fixed layout — it never touches customer text.
"""
from __future__ import annotations

import html
import re
import shutil
import subprocess
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from daleel.core.errors import ConfigurationError

_BIDI_MARKS = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]") # امسك من اليمين للشمال
_LTR_RUN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.,:/%\-+]*[A-Za-z0-9%]|[A-Za-z0-9]")
_FRAGMENT = re.compile(r'<text top="(\d+)" left="(\d+)" width="(\d+)" height="\d+" font="(\d+)">(.*?)</text>', re.S)
_PAGE = re.compile(r'<page number="(\d+)"')
_FONT = re.compile(r'<fontspec id="(\d+)" size="(\d+)"')
_FOOTER = re.compile(r"^\d+\s*/\s*\d+$")
_PERCENT_FIRST = re.compile(r"%(\d+(?:\.\d+)?)")
_ARABIC_WORD = re.compile(r"[ء-ي]+")


class Role(StrEnum):
    """What a line IS in the document — decided from font size + bold, not from the words."""
    TITLE = "title"                # the document name (largest font, page 1)
    HEADING = "heading"            # a section ("أولا: الحجز")
    SUBHEADING = "subheading"      # a sub-section, a FAQ question, a named item (plan, fee)
    BODY = "body"                  # normal text, table rows, "label: value" lines


@dataclass(frozen=True, slots=True)
class Line:
    """Output of the extractor: one readable line, in reading order."""
    page: int                      # 1-based page number
    role: Role
    text: str                      # logical-order Arabic; table cells joined with " | "


@dataclass(frozen=True, slots=True)
class _Frag:
    """Internal: one text piece as pdftohtml reports it."""
    page: int
    top: int                       # pixels from the top of the page (same row ≈ same top)
    left: int                      # pixels from the left (Arabic reads from the largest `left`)
    size: int                      # font size → role
    bold: bool
    text: str                      # already turned into logical order


_MIRROR = str.maketrans("()[]{}<>«»", ")(][}{><»«")


def visual_to_logical(visual: str) -> str:
    """Reverse the visual string, re-reverse number/Latin runs, and mirror brackets (bidi mirroring)."""
    return _LTR_RUN.sub(lambda m: m.group(0)[::-1], visual[::-1].translate(_MIRROR))


def normalise(text: str) -> str:
    text = _BIDI_MARKS.sub("", text)
    text = _PERCENT_FIRST.sub(r"\1%", text)                   # "%10" (visual) → "10%"
    return re.sub(r"\s+", " ", text).strip()


class PdfExtractor:
    def __init__(self, poppler_bin: str = "") -> None:
        self._pdftohtml = self._tool("pdftohtml", poppler_bin)
        self._pdftotext = self._tool("pdftotext", poppler_bin)

    @staticmethod
    def _tool(name: str, folder: str) -> str:
        found = shutil.which(name, path=folder or None)
        if found is None:
            raise ConfigurationError(reason=f"{name} not found — install poppler or set RAG__POPPLER_BIN")
        return found

    def extract(self, pdf: Path) -> list[Line]:
        frags = self._fragments(pdf)
        vocab = self._vocabulary(pdf)
        if not frags:
            return []
        body = self._body_size(frags)
        title = max(f.size for f in frags)
        lines: list[Line] = []
        seen_title = content_started = False
        for row in self._rows(frags):
            text = normalise(self._join(row, vocab))
            if not text or _FOOTER.match(text):
                continue
            first, size = row[0], max(f.size for f in row)
            if first.page == 1 and not content_started:
                # page-1 header block: anything above the title (running header), the title itself, then the
                # small print under it (document code / version / date / audience) until real content starts
                if size == title:
                    seen_title = True
                    lines.append(Line(first.page, Role.TITLE, text))
                    continue
                if not seen_title or size < body:
                    continue
                content_started = True
            lines.append(Line(first.page, self._role(row, size, body), text))
        return lines

    # ---------------------------------------------------------------- parsing
    def _fragments(self, pdf: Path) -> list[_Frag]:
        xml = subprocess.run([self._pdftohtml, "-xml", "-i", "-q", "-stdout", str(pdf)], capture_output=True,
                             text=True, encoding="utf-8", check=True).stdout
        fonts = {fid: int(size) for fid, size in _FONT.findall(xml)}
        out: list[_Frag] = []
        page = 0
        for m in re.finditer(f"{_PAGE.pattern}|{_FRAGMENT.pattern}", xml, re.S): #re.s = match newline
            if m.group(1):
                page = int(m.group(1))
                continue
            raw = m.group(6)
            text = visual_to_logical(html.unescape(re.sub(r"<[^>]+>", "", raw)))
            if text.strip():
                out.append(_Frag(page, int(m.group(2)), int(m.group(3)), fonts.get(m.group(5), 0), "<b>" in raw,
                                 text))
        return out

    def _vocabulary(self, pdf: Path) -> set[str]:
        text = subprocess.run([self._pdftotext, str(pdf), "-"], capture_output=True, text=True, encoding="utf-8",
                              check=True).stdout
        return set(_ARABIC_WORD.findall(_BIDI_MARKS.sub("", text)))

    @staticmethod
    def _body_size(frags: list[_Frag]) -> int:
        """The size most running text is written in (weighted by characters, so short table cells don't win)."""
        weight: Counter[int] = Counter()
        for f in frags:
            if not f.bold:
                weight[f.size] += len(f.text)
        return weight.most_common(1)[0][0] if weight else Counter(f.size for f in frags).most_common(1)[0][0]

    @staticmethod
    def _rows(frags: list[_Frag]) -> list[list[_Frag]]:
        """Fragments on the same visual line, ordered right-to-left (Arabic reading order)."""
        rows: list[list[_Frag]] = []
        for f in sorted(frags, key=lambda f: (f.page, f.top, -f.left)):
            if rows and rows[-1][0].page == f.page and abs(rows[-1][0].top - f.top) <= 3:
                rows[-1].append(f)
            else:
                rows.append([f])
        return [sorted(r, key=lambda f: -f.left) for r in rows]

    @staticmethod
    def _join(row: list[_Frag], vocab: set[str]) -> str:
        parts = [PdfExtractor._fix_ligatures(f.text, vocab) for f in row]
        if len(parts) == 1:
            return parts[0]
        if parts[0].rstrip().endswith(":"):                        # "label: value"
            return " ".join(parts)
        return " | ".join(parts)                                   # a table row

    @staticmethod
    def _fix_ligatures(text: str, vocab: set[str]) -> str: # المشكلة بتاعت دوبل كس
        words = text.split(" ")
        out: list[str] = []
        for w in words:
            if out:
                a, b = _ARABIC_WORD.findall(out[-1]), _ARABIC_WORD.findall(w)
                if a and b and (a[-1] + b[0]) in vocab and not (a[-1] in vocab and b[0] in vocab):
                    out[-1] += w
                    continue
            out.append(w)
        return " ".join(out)

    @staticmethod
    def _role(row: list[_Frag], size: int, body: int) -> Role: # عنوان رئيسي ولا فرعي ولا نص عادي
        bold = all(f.bold for f in row)
        if len(row) == 1 and bold:
            if size >= body + 3:
                return Role.HEADING
            if size >= body:
                return Role.SUBHEADING
        return Role.BODY
