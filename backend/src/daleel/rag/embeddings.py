"""Embedding models, as LangChain `Embeddings`.

Production: LangChain's `OpenAIEmbeddings` (text-embedding-3-large, shortened to `dims`).
Tests: `HashingEmbeddings` — deterministic, offline, and texts sharing words get similar vectors (LangChain's
`FakeEmbeddings` is random, so it can't tell whether search finds the right passage).
"""
from __future__ import annotations

import hashlib
import math
import re

from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings

from daleel.core.config import LLMSettings


def openai_embeddings(settings: LLMSettings) -> OpenAIEmbeddings:
    return OpenAIEmbeddings(model=settings.embedding_model, dimensions=settings.embedding_dims,
                            openai_api_key=settings.api_key, request_timeout=settings.timeout_s,
                            max_retries=settings.max_retries, chunk_size=64)        # chunk_size = texts per request


def model_id(model: str, dims: int) -> str:
    """Part of the collection name: a different model or size → a different collection, never mixed vectors."""
    return f"{model}-{dims}"


_WORD = re.compile(r"[ء-ي]+|[A-Za-z0-9]+")


class HashingEmbeddings(Embeddings):
    """Bag-of-words hashed into a fixed-size unit vector. Tests only."""

    def __init__(self, dims: int = 256) -> None:
        self.dims = dims

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._one(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._one(text)

    def _one(self, text: str) -> list[float]:
        vec = [0.0] * self.dims
        for word in _WORD.findall(text):
            word = word.removeprefix("ال") if len(word) > 4 else word      # crude: "الحجز" ≈ "حجز"
            h = int.from_bytes(hashlib.blake2b(word.encode(), digest_size=8).digest(), "big")
            vec[h % self.dims] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]
