"""Builds the RAG components from settings (shared by scripts, the knowledge MCP server and workers)."""
from __future__ import annotations

from langchain_core.embeddings import Embeddings
from qdrant_client import QdrantClient

from daleel.core.config import Rerank, Settings
from daleel.rag.chunker import Chunker, TokenCounter, tiktoken_counter
from daleel.rag.embeddings import model_id, openai_embeddings
from daleel.rag.extract import PdfExtractor
from daleel.rag.index import VectorIndex, collection_name
from daleel.rag.rerank import Reranker, llm_reranker


def qdrant_client(settings: Settings) -> QdrantClient:
    v = settings.vector
    if v.qdrant_path:
        return QdrantClient(path=v.qdrant_path)
    key = v.qdrant_api_key.get_secret_value() if v.qdrant_api_key else None
    return QdrantClient(url=v.qdrant_url, api_key=key or None)


def embedding_model_id(settings: Settings) -> str:
    return model_id(settings.llm.embedding_model, settings.llm.embedding_dims)


def vector_index(settings: Settings, client: QdrantClient, embeddings: Embeddings | None = None) -> VectorIndex:
    """`embeddings` overrides the model client only (e.g. a cache in front of it); the collection stays the same."""
    name = collection_name(settings.vector.collection, embedding_model_id(settings))
    return VectorIndex(client, name, embeddings or openai_embeddings(settings.llm), settings.llm.embedding_dims)


def reranker(settings: Settings) -> Reranker | None:
    """The reranker RAG__RERANK asks for, or None (the fused order is returned as it is)."""
    return llm_reranker(settings.llm, settings.rag) if settings.rag.rerank is Rerank.LLM else None


def chunker(settings: Settings, count: TokenCounter | None = None) -> Chunker:
    r = settings.rag
    return Chunker(target_tokens=r.chunk_target_tokens, max_tokens=r.chunk_max_tokens, overlap=r.chunk_overlap,
                   count=count or tiktoken_counter())


def extractor(settings: Settings) -> PdfExtractor:
    return PdfExtractor(settings.rag.poppler_bin)
