"""DaleelPdfLoader — a LangChain document loader for OUR Arabic PDFs.

LangChain's own PDF loaders (PyPDF, PyMuPDF, Unstructured) return Arabic in visual order ("زجحلا" for "الحجز") and
scramble tables, so the reading itself is done by `PdfExtractor`. This class only turns its structured lines into
LangChain `Document`s: ONE Document per smallest section (a FAQ question + its answer, one fee, one terms clause),
carrying the section path and page so every chunk can be cited.
"""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from langchain_core.document_loaders import BaseLoader
from langchain_core.documents import Document

from daleel.rag.extract import Line, PdfExtractor, Role


@dataclass
class _Section:                                   # internal: lines collected under one heading path
    path: tuple[str, ...]                         # ("أولا: الحجز",) or ("الرسوم", "الجراج")
    page: int                                     # page where the section starts
    lines: list[str] = field(default_factory=list)


def sections(lines: list[Line]) -> list[Document]:
    """Structured lines → one Document per section.

    Output Document:
        page_content  the section body (headings removed — they live in metadata)
        metadata      {"title": doc title, "section": "heading › sub-heading" | None, "page": int}
    """
    title = next((ln.text for ln in lines if ln.role is Role.TITLE), "")
    found: list[_Section] = []
    heading: str | None = None
    current: _Section | None = None
    for ln in lines:
        if ln.role is Role.TITLE:
            continue
        if ln.role is Role.HEADING:
            heading, current = ln.text, None
        elif ln.role is Role.SUBHEADING:
            current = _Section(tuple(p for p in (heading, ln.text) if p), ln.page)
            found.append(current)
        else:
            if current is None:                   # body text directly under a heading
                current = _Section((heading,) if heading else (), ln.page)
                found.append(current)
            current.lines.append(ln.text)
    return [Document(page_content="\n".join(s.lines),
                     metadata={"title": title, "section": " › ".join(s.path) or None, "page": s.page})
            for s in found if s.lines]            # a heading directly followed by sub-headings has no body


class DaleelPdfLoader(BaseLoader):
    """`DaleelPdfLoader(path, extractor).load()` → list of section Documents (see `sections`)."""

    def __init__(self, path: Path, extractor: PdfExtractor) -> None:
        self._path, self._extractor = path, extractor

    def lazy_load(self) -> Iterator[Document]:
        for doc in sections(self._extractor.extract(self._path)):
            doc.metadata["source"] = self._path.name
            yield doc
