"""The test embeddings must be deterministic and put related texts closer than unrelated ones."""
from __future__ import annotations

from langchain_core.embeddings import Embeddings

from daleel.rag.embeddings import HashingEmbeddings, model_id
from daleel.rag.index import collection_name


def cos(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


async def test_hashing_embeddings_are_deterministic_and_normalised() -> None:
    emb = HashingEmbeddings(64)
    assert isinstance(emb, Embeddings)                       # a real LangChain Embeddings
    a1, a2 = emb.embed_documents(["مقدم الحجز كام", "مقدم الحجز كام"])
    assert a1 == a2 == await emb.aembed_query("مقدم الحجز كام")
    assert abs(cos(a1, a1) - 1.0) < 1e-9


def test_shared_words_mean_closer_vectors() -> None:
    q, near, far = HashingEmbeddings().embed_documents(["رسوم الجراج", "قيمة رسوم الجراج 350,000", "مواعيد التسليم"])
    assert cos(q, near) > cos(q, far)


def test_collection_name_is_per_model_and_size() -> None:
    assert collection_name("daleel_chunks", model_id("text-embedding-3-large", 1024)) == \
        "daleel_chunks__text_embedding_3_large_1024"
