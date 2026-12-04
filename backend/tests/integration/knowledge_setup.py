"""Shared setup for knowledge tests: the real FAQ and booking-terms PDFs ingested into an in-memory Qdrant."""
from __future__ import annotations

import shutil
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from qdrant_client import QdrantClient

from daleel.core.clock import FixedClock
from daleel.core.config import BACKEND_DIR, RagSettings
from daleel.db.session import Database
from daleel.domain.enums import DocumentAudience
from daleel.rag.chunker import Chunker, approx_tokens
from daleel.rag.embeddings import HashingEmbeddings
from daleel.rag.extract import PdfExtractor
from daleel.rag.index import VectorIndex
from daleel.services.catalog import CatalogService
from daleel.services.documents import DocumentRegistry
from daleel.services.ingestion import IngestionService
from daleel.services.knowledge import KnowledgeService
from daleel.services.leads import ProjectDirectory
from daleel.services.pricing import PricingService
from daleel.services.project_knowledge import ProjectKnowledge

CAIRO = ZoneInfo("Africa/Cairo")
EXTERNAL = BACKEND_DIR.parent / "data" / "documents" / "external"
CLOCK = FixedClock(datetime(2026, 10, 30, 12, 0, tzinfo=CAIRO), CAIRO)
DOCS = {"EXT-03": ("الأسئلة الشائعة", "03_*.pdf"), "EXT-04": ("شروط الحجز والإلغاء والتنازل", "04_*.pdf")}


def index(qdrant: QdrantClient) -> VectorIndex:
    return VectorIndex(qdrant, "test_chunks", HashingEmbeddings(256), 256)


async def ingest_docs(db: Database, root: Path, idx: VectorIndex, *, valid_until: date | None = None,
                      chunk_tokens: tuple[int, int] = (400, 600)) -> None:
    """Register, approve and ingest EXT-03 + EXT-04 exactly like production (only the embeddings are fake).

    `chunk_tokens` = (target, max). Small sizes force sections to split, to test small-to-big retrieval.
    """
    projects = ProjectDirectory(db, "DALEEL")
    registry = DocumentRegistry(db, CLOCK, projects, root)
    ingestion = IngestionService(db, CLOCK, projects, root, PdfExtractor(),
                                 Chunker(target_tokens=chunk_tokens[0], max_tokens=chunk_tokens[1], overlap=0.15,
                                         count=approx_tokens), idx)
    for code, (title, pattern) in DOCS.items():
        name = f"{code}.pdf"
        shutil.copy(next(EXTERNAL.glob(pattern)), root / name)
        await registry.register(code=code, title_ar=title, audience=DocumentAudience.EXTERNAL, file=name,
                                label="1.0", valid_until=valid_until)
        await registry.approve(code)
        await ingestion.ingest(code)


def knowledge(db: Database, idx: VectorIndex, **rag: float | int) -> KnowledgeService:
    return KnowledgeService(db, CLOCK, ProjectDirectory(db, "DALEEL"), idx, RagSettings.model_validate(rag))


def scoped(db: Database, idx: VectorIndex, **rag: float | int) -> ProjectKnowledge:
    """What the knowledge MCP server serves: the question answered per project (the agent phase)."""
    projects = ProjectDirectory(db, "DALEEL")
    catalog = CatalogService(db, PricingService(db, CLOCK), projects)
    return ProjectKnowledge(db, CLOCK, knowledge(db, idx, **rag), catalog)
