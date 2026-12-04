"""Section Documents → chunks, using LangChain's RecursiveCharacterTextSplitter for the splitting.

Rule: a section that fits in `max_tokens` stays ONE chunk (a question never gets cut from its answer). Only longer
sections are split by the LangChain splitter into ~`target_tokens` pieces with `overlap` repeated between pieces,
cutting at line breaks first, then Arabic commas, then spaces.
Every chunk is embedded with its location in front: "[document › section › sub-section]\\n<text>".
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

TokenCounter = Callable[[str], int]          # text → number of tokens


def approx_tokens(text: str) -> int:
    """Offline estimate for Arabic with cl100k (~2.5 chars per token). Used in tests (no download needed)."""
    return max(1, math.ceil(len(text) / 2.5))


def tiktoken_counter(encoding: str = "cl100k_base") -> TokenCounter:
    """Exact counts with the tokenizer of OpenAI's embedding models (downloads its table once, then cached)."""
    import tiktoken

    enc = tiktoken.get_encoding(encoding)
    return lambda text: len(enc.encode(text))


@dataclass(frozen=True, slots=True)
class ChunkDraft:
    """One chunk, ready to be stored (MySQL row) and embedded (vector store)."""
    ordinal: int               # position inside the document: 0, 1, 2 ...
    page: int                  # page the chunk's section starts on (for citations)
    section_ar: str | None     # "أولا: الحجز" or "خطط السداد المعتمدة › دفع كاش"
    text: str                  # what the agent reads and quotes (no location header)
    embed_text: str            # what gets embedded: "[location]\n" + text — gives the vector its context
    token_count: int           # tokens of embed_text


class Chunker:
    def __init__(self, *, target_tokens: int, max_tokens: int, overlap: float, count: TokenCounter) -> None:
        self._max, self._count = max_tokens, count
        self._splitter = RecursiveCharacterTextSplitter(
            chunk_size=target_tokens,
            chunk_overlap=int(target_tokens * overlap),
            length_function=count,                 # sizes are measured in TOKENS, not characters
            separators=["\n", "، ", ". ", " ", ""],
            keep_separator=False,
        )

    def chunk(self, sections: list[Document]) -> list[ChunkDraft]:
        """Input: section Documents from DaleelPdfLoader. Output: chunks in document order."""
        drafts: list[ChunkDraft] = []
        for sec in sections:
            meta = sec.metadata
            header = "[" + " › ".join(p for p in (meta.get("title"), meta.get("section")) if p) + "]"
            whole = f"{header}\n{sec.page_content}"
            pieces = [sec.page_content] if self._count(whole) <= self._max else \
                self._splitter.split_text(sec.page_content)
            for text in pieces:
                embed_text = f"{header}\n{text}"
                drafts.append(ChunkDraft(ordinal=len(drafts), page=int(meta["page"]), section_ar=meta.get("section"),
                                         text=text, embed_text=embed_text, token_count=self._count(embed_text)))
        return drafts
