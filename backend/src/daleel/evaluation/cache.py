"""File caches in front of the paid models, for evaluation runs only.

Every experiment re-asks the same questions; with the caches each distinct request is paid for once, across runs,
and a rerun gives exactly the same answers (an LLM at temperature 0 is not guaranteed to).
Keys include the model id (and, for the reranker, the prompt version), so nothing is reused across models.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path

from langchain_core.embeddings import Embeddings

from daleel.domain.knowledge import Passage
from daleel.rag.rerank import PROMPT_VERSION, Reranker


class CachedEmbeddings(Embeddings):
    def __init__(self, inner: Embeddings, model_id: str, path: Path) -> None:
        self._inner, self._model, self._path = inner, model_id, path
        self._store: dict[str, list[float]] = json.loads(path.read_text("utf-8")) if path.exists() else {}
        self.misses = 0                                  # texts actually sent to the model (cost)

    def _key(self, text: str) -> str:
        return hashlib.sha256(f"{self._model}\n{text}".encode()).hexdigest()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        todo = [t for t in dict.fromkeys(texts) if self._key(t) not in self._store]
        if todo:
            for text, vec in zip(todo, self._inner.embed_documents(todo), strict=True):
                self._store[self._key(text)] = vec
            self.misses += len(todo)
        return [self._store[self._key(t)] for t in texts]

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        todo = [t for t in dict.fromkeys(texts) if self._key(t) not in self._store]
        if todo:
            for text, vec in zip(todo, await self._inner.aembed_documents(todo), strict=True):
                self._store[self._key(text)] = vec
            self.misses += len(todo)
        return [self._store[self._key(t)] for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]

    async def aembed_query(self, text: str) -> list[float]:
        return (await self.aembed_documents([text]))[0]

    def flush(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self._store), "utf-8")


class CachedReranker:
    """Reranker grades cached by (model, prompt version, query texts, passages). Failures are never cached."""

    def __init__(self, inner: Reranker, model_id: str, path: Path) -> None:
        self._inner, self._model, self._path = inner, model_id, path
        self._store: dict[str, list[int]] = json.loads(path.read_text("utf-8")) if path.exists() else {}
        self.misses = 0                                  # grading calls actually sent to the model (cost)

    def _key(self, query: Sequence[str], passages: Sequence[Passage]) -> str:
        material = [self._model, PROMPT_VERSION, list(query),
                    [[p.citation.document_code, p.citation.section, p.text] for p in passages]]
        return hashlib.sha256(json.dumps(material, ensure_ascii=False).encode()).hexdigest()

    async def relevance(self, query: Sequence[str], passages: Sequence[Passage]) -> list[int] | None:
        key = self._key(query, passages)
        if key not in self._store:
            grades = await self._inner.relevance(query, passages)
            self.misses += 1
            if grades is None:
                return None                              # a failure is not an answer: retry it next run
            self._store[key] = grades
        return self._store[key]

    def flush(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self._store), "utf-8")
