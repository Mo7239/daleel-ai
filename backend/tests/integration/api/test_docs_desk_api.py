"""The admin dashboard's "المستندات" over HTTP: checking a PDF before it becomes a version, a new searchable
document prepared in the background, trying a question, a new version replacing the old one only once it is ready,
a failed preparation leaving the old version live (then retried or discarded), stopping a document, reference and
internal documents (never searched), a scanned PDF refused, and admins only.
Real MySQL + Redis; the vector store is an in-memory Qdrant with offline embeddings."""
from __future__ import annotations

import io
import shutil
import uuid
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from langchain_core.documents import Document
from PIL import Image
from pydantic import SecretStr
from qdrant_client import QdrantClient
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import text

from daleel.api.app import create_app
from daleel.api.container import build_container
from daleel.core.config import BACKEND_DIR, ApiSettings, AuthSettings, MediaSettings, get_settings
from daleel.core.errors import DependencyUnavailable
from daleel.db.session import Database
from daleel.rag.chunker import Chunker, approx_tokens
from daleel.rag.embeddings import HashingEmbeddings
from daleel.rag.extract import PdfExtractor
from daleel.rag.index import VectorIndex
from daleel.services.docs_desk import RagParts
from tests.integration.api.test_bookings_api import Api, Mailbox
from tests.integration.api.test_customers_desk_api import rep

pytestmark = pytest.mark.skipif(shutil.which("pdftohtml") is None, reason="poppler not installed")

DOCS = "/api/v1/staff/docs"
EXTERNAL = BACKEND_DIR.parent / "data" / "documents" / "external"
FAQ = next(EXTERNAL.glob("03_*.pdf")).read_bytes()
TERMS = next(EXTERNAL.glob("04_*.pdf")).read_bytes()
FEES = next(EXTERNAL.glob("12_*.pdf")).read_bytes()


class SwitchableIndex(VectorIndex):
    """Fails on add while `broken` is set — the embedding API going down in the middle of a preparation."""
    broken = False

    async def add(self, docs: Sequence[Document], ids: Sequence[uuid.UUID]) -> None:
        if self.broken:
            raise DependencyUnavailable(reason="indexing failed")
        await super().add(docs, ids)


@pytest.fixture
async def docs_api(seeded_db: Database, tmp_path: Path) -> AsyncIterator[tuple[Api, SwitchableIndex]]:
    base = get_settings()
    settings = base.model_copy(update={
        "auth": AuthSettings(jwt_secret=SecretStr("t" * 48)),
        "api": ApiSettings(allowed_origins=["http://localhost:5173"], cookie_secure=False),
        "media": MediaSettings(local_dir=tmp_path / "media"),
        "app": base.app.model_copy(update={"data_dir": tmp_path / "data"})})
    redis = Redis.from_url(settings.redis.url(settings.redis.cache_db))
    try:
        await redis.ping()
    except (RedisConnectionError, OSError):
        await redis.aclose()
        pytest.skip("Redis is not running")
    qdrant = QdrantClient(location=":memory:")
    index = SwitchableIndex(qdrant, "test_chunks", HashingEmbeddings(256), 256)
    rag = RagParts(index=index, extractor=PdfExtractor(),
                   chunker=Chunker(target_tokens=400, max_tokens=600, overlap=0.15, count=approx_tokens))
    ns = f"test-docs-{uuid.uuid4().hex[:8]}"
    mail = Mailbox()
    container = build_container(settings, db=seeded_db, redis=redis, mail=mail, namespace=ns, rag=rag)
    async with AsyncClient(transport=ASGITransport(app=create_app(settings, container)),
                           base_url="http://test") as client:
        yield Api(client, container, seeded_db, mail), index
    async for key in redis.scan_iter(f"{ns}:*"):
        await redis.delete(key)
    await container.http.aclose()
    await redis.aclose()
    qdrant.close()


async def inspect(api: Api, headers: dict[str, str], data: bytes, name: str = "file.pdf") -> dict[str, object]:
    r = await api.http.post(f"{DOCS}/inspect", headers=headers, files={"file": (name, data, "application/pdf")})
    assert r.status_code == 200, r.text
    body: dict[str, object] = r.json()
    return body


def scanned_pdf() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (800, 1100), (240, 240, 240)).save(out, "PDF")
    return out.getvalue()


async def test_a_document_from_upload_to_search_then_a_new_version(docs_api: tuple[Api, SwitchableIndex]) -> None:
    api, _ = docs_api
    _, nour = await rep(api, "نور حسن", "01011111111")
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    assert (await api.http.get(DOCS, headers=nour)).status_code == 403

    board = (await api.http.get(DOCS, headers=admin)).json()
    assert board["rows"] == [] and board["project_ar"]

    bad = await api.http.post(f"{DOCS}/inspect", headers=admin, files={"file": ("x.pdf", b"hello", "text/plain")})
    assert bad.status_code == 422
    faq = await inspect(api, admin, FAQ, "03_faq.pdf")
    assert faq["has_text"] and faq["arabic"] and faq["duplicate_ar"] is None and int(str(faq["pages"])) > 0
    assert faq["file_name"] == "03_faq.pdf" and faq["snippet"]

    new = {"upload_id": faq["upload_id"], "file_name": "03_faq.pdf", "title": "الأسئلة الشائعة", "kind": "searchable",
           "label": "1.0"}
    assert (await api.http.post(DOCS, headers=admin, json=new)).status_code == 422          # not confirmed
    r = await api.http.post(DOCS, headers=admin, json={**new, "confirmed": True})
    assert r.status_code == 201, r.text
    assert r.json() == {"code": "EXT-01", "version_no": 1, "ingest": True}

    row = (await api.http.get(DOCS, headers=admin)).json()["rows"][0]           # prepared in the background
    assert row["kind"] == "searchable" and row["pending"] is None and row["live"]["label"] == "1.0"
    assert row["live"]["chunks"] > 0

    hits = (await api.http.post(f"{DOCS}/EXT-01/search", headers=admin, json={"q": "إلغاء الحجز"})).json()["hits"]
    assert hits and all(h["page"] for h in hits) and hits[0]["score"] >= hits[-1]["score"]
    pdf = await api.http.get(f"{DOCS}/EXT-01/versions/1/file", headers=admin)
    assert pdf.status_code == 200 and pdf.content == FAQ

    again = await inspect(api, admin, FAQ)                                      # the same file twice
    assert again["duplicate_ar"] and "EXT-01" in str(again["duplicate_ar"])
    dup = await api.http.post(DOCS, headers=admin, json={**new, "title": "تاني", "confirmed": True})
    assert dup.status_code == 409

    terms = await inspect(api, admin, TERMS)
    version = {"upload_id": terms["upload_id"], "file_name": "v2.pdf", "code": "ext-01", "label": "1.0",
               "confirmed": True}
    assert (await api.http.post(DOCS, headers=admin, json=version)).status_code == 409    # label already used
    r = await api.http.post(DOCS, headers=admin, json={**version, "label": "1.1"})
    assert r.status_code == 201 and r.json()["version_no"] == 2
    doc = (await api.http.get(f"{DOCS}/EXT-01", headers=admin)).json()
    assert [(v["label"], v["state"]) for v in doc["versions"]] == [("1.1", "live"), ("1.0", "ended")]
    assert doc["versions"][0]["uploaded_by"] == "محمد واصف" and doc["can_search"] and doc["can_stop"]


async def test_a_failed_preparation_keeps_the_old_version_then_retry_discard_stop(
        docs_api: tuple[Api, SwitchableIndex]) -> None:
    api, index = docs_api
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    faq = await inspect(api, admin, FAQ)
    await api.http.post(DOCS, headers=admin, json={"upload_id": faq["upload_id"], "file_name": "f.pdf",
                                                   "title": "الأسئلة الشائعة", "kind": "searchable", "label": "1.0",
                                                   "confirmed": True})
    index.broken = True
    terms = await inspect(api, admin, TERMS)
    r = await api.http.post(DOCS, headers=admin, json={"upload_id": terms["upload_id"], "file_name": "t.pdf",
                                                       "code": "EXT-01", "label": "2.0", "confirmed": True})
    assert r.status_code == 201
    row = (await api.http.get(DOCS, headers=admin)).json()["rows"][0]
    assert row["live"]["label"] == "1.0" and row["pending"]["state"] == "failed" and row["pending"]["error_ar"]

    index.broken = False
    assert (await api.http.post(f"{DOCS}/EXT-01/versions/2/retry", headers=admin)).status_code == 202
    assert (await api.http.get(DOCS, headers=admin)).json()["rows"][0]["live"]["label"] == "2.0"
    assert (await api.http.post(f"{DOCS}/EXT-01/versions/2/retry", headers=admin)).status_code == 409

    fees = await inspect(api, admin, FEES)
    index.broken = True
    await api.http.post(DOCS, headers=admin, json={"upload_id": fees["upload_id"], "file_name": "x.pdf",
                                                   "code": "EXT-01", "label": "3.0", "confirmed": True})
    index.broken = False
    doc = (await api.http.post(f"{DOCS}/EXT-01/versions/3/discard", headers=admin)).json()
    assert doc["versions"][0]["state"] == "rejected" and doc["versions"][1]["state"] == "live"

    wrong = await api.http.post(f"{DOCS}/EXT-01/stop", headers=admin, json={"confirm": "EXT-02"})
    assert wrong.status_code == 422
    doc = (await api.http.post(f"{DOCS}/EXT-01/stop", headers=admin, json={"confirm": "ext-01"})).json()
    assert not doc["can_search"] and all(v["state"] != "live" for v in doc["versions"])
    row = (await api.http.get(DOCS, headers=admin)).json()["rows"][0]
    assert row["stopped"] and row["live"] is None
    assert (await api.http.post(f"{DOCS}/EXT-01/search", headers=admin, json={"q": "الحجز"})).status_code == 409

    # deleted for good: gone from the board, and the very same file can be uploaded again
    assert (await api.http.post(f"{DOCS}/EXT-01/delete", headers=admin, json={"confirm": "x"})).status_code == 422
    assert (await api.http.post(f"{DOCS}/EXT-01/delete", headers=admin, json={"confirm": "EXT-01"})).status_code == 204
    assert (await api.http.get(DOCS, headers=admin)).json()["rows"] == []
    assert (await api.http.get(f"{DOCS}/EXT-01", headers=admin)).status_code == 404
    assert await index.count() == 0
    again = await inspect(api, admin, FAQ)
    assert again["duplicate_ar"] is None
    r = await api.http.post(DOCS, headers=admin, json={"upload_id": again["upload_id"], "file_name": "f.pdf",
                                                       "title": "الأسئلة الشائعة", "kind": "searchable",
                                                       "label": "1.0", "confirmed": True})
    assert r.status_code == 201 and r.json()["code"] == "EXT-01"
    async with api.db.session() as s:                    # a document a price list came from can't be deleted
        await s.execute(text("UPDATE price_list SET source_document_version_id = "
                             "(SELECT id FROM document_version LIMIT 1) WHERE version = 'v1'"))
        await s.commit()
    assert (await api.http.post(f"{DOCS}/EXT-01/delete", headers=admin, json={"confirm": "EXT-01"})).status_code == 409


async def test_reference_internal_and_scanned(docs_api: tuple[Api, SwitchableIndex]) -> None:
    api, _ = docs_api
    _, admin = await rep(api, "محمد واصف", "01000000002", admin=True)
    fees = await inspect(api, admin, FEES)
    r = await api.http.post(DOCS, headers=admin, json={"upload_id": fees["upload_id"], "file_name": "p.pdf",
                                                       "title": "قايمة أسعار ديسمبر", "kind": "reference",
                                                       "label": "1.0", "confirmed": True})
    assert r.json() == {"code": "EXT-01", "version_no": 1, "ingest": False}
    terms = await inspect(api, admin, TERMS)
    r = await api.http.post(DOCS, headers=admin, json={"upload_id": terms["upload_id"], "file_name": "i.pdf",
                                                       "title": "سياسة الخصومات", "kind": "internal",
                                                       "label": "1.0", "confirmed": True})
    assert r.json()["code"] == "INT-02"
    board = (await api.http.get(DOCS, headers=admin)).json()
    assert board["counts"] == {"searchable": 0, "reference": 1, "internal": 1}
    assert all(row["live"] and row["live"]["chunks"] == 0 for row in board["rows"])        # live, never searched

    scan = await inspect(api, admin, scanned_pdf(), "scan.pdf")
    assert scan["has_text"] is False
    r = await api.http.post(DOCS, headers=admin, json={"upload_id": scan["upload_id"], "file_name": "scan.pdf",
                                                       "title": "بروشور مصوّر", "kind": "searchable",
                                                       "label": "1.0", "confirmed": True})
    assert r.status_code == 422 and "OCR" in r.text
