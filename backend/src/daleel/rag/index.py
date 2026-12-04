"""The vector index: LangChain's `QdrantVectorStore` for adding and searching, the raw Qdrant client for the few

It only SUGGESTS passages; MySQL decides which are allowed (active version, external audience).
langchain-qdrant works with the synchronous QdrantClient, so the client calls run in a worker thread (to_thread)
and never block the event loop.
"""
from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import openai
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_qdrant import QdrantVectorStore
from qdrant_client import QdrantClient, models

from daleel.core.errors import ConfigurationError, DaleelError, DependencyUnavailable

_VERSION = "metadata.document_version_id"        # langchain-qdrant stores metadata under the "metadata" key
_AUDIENCE = "metadata.audience"


@dataclass(frozen=True, slots=True)
class Hit:
    """One search result, before the MySQL check."""
    chunk_id: uuid.UUID          # = the chunk's id in MySQL (we give Qdrant the same id)
    score: float                 # cosine similarity: higher = closer
    metadata: dict[str, Any]     # document_code, document_version_id, audience, page, section


def collection_name(base: str, model_id: str) -> str:
    return f"{base}__{re.sub(r'[^a-z0-9]+', '_', model_id.lower()).strip('_')}"


def dependency_error(exc: Exception, what: str) -> DaleelError:
    """A failure of OpenAI / Qdrant → the right domain error.

    A rejected or expired API key will not fix itself by retrying, so it is a ConfigurationError with a message
    that says what to fix; everything else (timeout, 429, Qdrant down) is temporary → DependencyUnavailable.
    """
    if isinstance(exc, DaleelError):
        return exc
    if isinstance(exc, openai.AuthenticationError | openai.PermissionDeniedError):
        return ConfigurationError("مفتاح OpenAI مرفوض أو منتهي أو ملوش صلاحية — راجع LLM__API_KEY.",
                                  reason=what, error=type(exc).__name__)
    return DependencyUnavailable(reason=what, error=type(exc).__name__)


class VectorIndex:
    def __init__(self, client: QdrantClient, collection: str, embeddings: Embeddings, dims: int) -> None:
        self._c, self.collection, self._emb, self._dims = client, collection, embeddings, dims
        self._store: QdrantVectorStore | None = None

    async def ensure(self) -> QdrantVectorStore:
        """Create the collection (once) and return the LangChain vector store on top of it."""
        try:
            return await asyncio.to_thread(self._ensure)
        except Exception as exc:
            raise dependency_error(exc, "vector store unavailable") from exc

    def _ensure(self) -> QdrantVectorStore:
        if self._store is None:
            if not self._c.collection_exists(self.collection):
                self._c.create_collection(self.collection, vectors_config=models.VectorParams(
                    size=self._dims, distance=models.Distance.COSINE))
                for key in (_VERSION, _AUDIENCE):
                    self._c.create_payload_index(self.collection, key, models.PayloadSchemaType.KEYWORD)
            # no validation probe: the collection is ours and its name carries the model + dims, so a mismatch is
            # impossible — and the probe would cost one embedding request per process
            self._store = QdrantVectorStore(client=self._c, collection_name=self.collection, embedding=self._emb,
                                            validate_embeddings=False, validate_collection_config=False)
        return self._store

    async def add(self, docs: Sequence[Document], ids: Sequence[uuid.UUID]) -> None:
        """Embed + store. Same ids again → overwrite (a re-run never duplicates)."""
        if not docs:
            return
        store = await self.ensure()
        try:
            await store.aadd_documents(list(docs), ids=[str(i) for i in ids])
        except Exception as exc:                  # embedding API (key/network/quota) or Qdrant failure
            raise dependency_error(exc, "indexing failed") from exc

    # ---------------------------------------------------------------- search
    async def embed_queries(self, texts: Sequence[str]) -> list[list[float]]:
        """All query texts in ONE embedding request (the question and the customer's own words together)."""
        try:
            return await self._emb.aembed_documents(list(texts))
        except Exception as exc:
            raise dependency_error(exc, "query embedding failed") from exc

    async def search_by_vector(self, vector: list[float], k: int, audience: str = "external",
                               versions: Sequence[uuid.UUID] | None = None) -> list[Hit]:
        """The `k` closest pieces for `audience` — inside `versions` only, when given (one project's documents)."""
        store = await self.ensure()
        must = [models.FieldCondition(key=_AUDIENCE, match=models.MatchValue(value=audience))]
        if versions is not None:
            must.append(models.FieldCondition(key=_VERSION, match=models.MatchAny(any=[str(v) for v in versions])))
        flt = models.Filter(must=must)
        try:
            found = await asyncio.to_thread(store.similarity_search_with_score_by_vector, vector, k=k, filter=flt)
        except Exception as exc:
            raise dependency_error(exc, "search failed") from exc
        return [Hit(uuid.UUID(str(doc.metadata.pop("_id"))), float(score),
                    {key: val for key, val in doc.metadata.items() if not key.startswith("_")})
                for doc, score in found]

    async def search(self, query: str, k: int, audience: str = "external") -> list[Hit]:
        """Convenience: embed one text and search (scripts, tests)."""
        return await self.search_by_vector((await self.embed_queries([query]))[0], k, audience)

    async def search_version(self, query: str, version_id: uuid.UUID, k: int) -> list[Hit]:
        """Search inside ONE document version only (the admin's "جرّب سؤال" on a document's page)."""
        store = await self.ensure()
        vector = (await self.embed_queries([query]))[0]
        flt = models.Filter(must=[models.FieldCondition(key=_VERSION, match=models.MatchValue(value=str(version_id)))])
        try:
            found = await asyncio.to_thread(store.similarity_search_with_score_by_vector, vector, k=k, filter=flt)
        except Exception as exc:
            raise dependency_error(exc, "search failed") from exc
        return [Hit(uuid.UUID(str(doc.metadata.pop("_id"))), float(score),
                    {key: val for key, val in doc.metadata.items() if not key.startswith("_")})
                for doc, score in found]



    # ---------------------------------------------------------------- by filter (raw client)
    async def delete_versions(self, version_ids: Sequence[uuid.UUID]) -> None:
        if version_ids:
            flt = models.Filter(must=[models.FieldCondition(
                key=_VERSION, match=models.MatchAny(any=[str(v) for v in version_ids]))])
            await asyncio.to_thread(self._c.delete, self.collection, models.FilterSelector(filter=flt), wait=True)

    async def delete_except_versions(self, keep: Sequence[uuid.UUID]) -> int:
        """Remove every point whose version is not in `keep` (repairs leftovers of a failed cleanup)."""
        stale = models.Filter(must_not=[models.FieldCondition(
            key=_VERSION, match=models.MatchAny(any=[str(v) for v in keep] or ["-"]))])
        count = (await asyncio.to_thread(self._c.count, self.collection, count_filter=stale, exact=True)).count
        if count:
            await asyncio.to_thread(self._c.delete, self.collection, models.FilterSelector(filter=stale), wait=True)
        return count

    async def count(self, version_id: uuid.UUID | None = None) -> int:
        flt = None if version_id is None else models.Filter(must=[models.FieldCondition(
            key=_VERSION, match=models.MatchValue(value=str(version_id)))])
        return (await asyncio.to_thread(self._c.count, self.collection, count_filter=flt, exact=True)).count
