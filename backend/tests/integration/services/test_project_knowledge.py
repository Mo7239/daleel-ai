"""Knowledge per project (batch A1): a question is answered from the documents of the project it is about, never
another's — even when two projects hold the SAME text (here: the same booking terms PDF in دليل and in ريحانة).

The model names the units; the server finds their projects and answers once per project, each answer named by its
project and the units it applies to. Two locks: the vector search looks only in the project's versions (so
another project's passages never take its places), and MySQL checks every hit against the project again."""
from __future__ import annotations

import shutil
import uuid
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from daleel.core.config import CrmSettings, RagSettings
from daleel.core.errors import NotFound, ValidationFailed
from daleel.db.models import Building, Customer, Phase, Project, Unit
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.crm import PreferenceUpdate
from daleel.domain.enums import (
    ActorType,
    ConstructionStatus,
    DocumentAudience,
    Finishing,
    Governorate,
    Market,
    PreferenceField,
    PreferenceStatus,
    UnitTypeCode,
    ViewType,
)
from daleel.domain.knowledge import KnowledgeQuery, KnowledgeScope, KnowledgeStatus
from daleel.rag.chunker import Chunker, approx_tokens
from daleel.rag.extract import PdfExtractor
from daleel.rag.index import VectorIndex
from daleel.services.catalog import CatalogService
from daleel.services.crm import CrmService
from daleel.services.documents import DocumentRegistry
from daleel.services.hot_lead import HotLeadEvaluator
from daleel.services.ingestion import IngestionService
from daleel.services.knowledge import KnowledgeService
from daleel.services.leads import ProjectDirectory
from daleel.services.pricing import PricingService
from daleel.services.project_knowledge import ProjectKnowledge
from daleel.services.tickets import TicketDesk
from tests.integration.knowledge_setup import CLOCK, EXTERNAL, index, ingest_docs

pytestmark = pytest.mark.skipif(shutil.which("pdftohtml") is None, reason="poppler not installed")

PETS = KnowledgeQuery(question="هل مسموح بالحيوانات الأليفة في المشروع؟")
REFUND = KnowledgeQuery(question="لو لغيت الحجز هسترد مبلغ الحجز إمتى؟")


@pytest.fixture
def qdrant() -> Iterator[QdrantClient]:
    client = QdrantClient(location=":memory:")
    yield client
    client.close()


async def _rihana(db: Database) -> uuid.UUID:
    """ريحانة (rent, المنصورة) with one flat RH-004, and a project with no documents at all (EMPTY)."""
    async with UnitOfWork(db) as uow:
        rihana = Project(code="RH", name_ar="ريحانة", developer_ar="الريحان", city_ar="المنصورة",
                         district_ar="حي الجامعة", governorate=Governorate.DAKAHLIA, market=Market.RENT)
        phase = Phase(project=rihana, code="P1", name_ar="المشروع", construction_status=ConstructionStatus.READY,
                      construction_pct=100, delivery_date=date(2026, 1, 1))
        building = Building(phase=phase, code="A")
        empty = Project(code="EMPTY", name_ar="فاضي", developer_ar="مطور", city_ar="طنطا", district_ar="الوسط",
                        governorate=Governorate.GHARBIA, market=Market.SALE)
        uow.session.add_all([rihana, phase, building, empty, Unit(
            code="RH-004", building=building, unit_type_code=UnitTypeCode.APARTMENT_2BR, floor=1,
            area_m2=Decimal(120), view=ViewType.STREET, finishing=Finishing.FULLY_FINISHED,
            delivery_date=date(2026, 1, 1))])
        await uow.commit()
        return rihana.id


@pytest.fixture
async def idx(seeded_db: Database, tmp_path: Path, qdrant: QdrantClient) -> VectorIndex:
    """دليل: the FAQ (EXT-03) + the booking terms (EXT-04). ريحانة: the SAME booking terms, as its EXT-01."""
    i = index(qdrant)
    await ingest_docs(seeded_db, tmp_path, i)
    rihana = await _rihana(seeded_db)
    projects = ProjectDirectory(seeded_db, "DALEEL")
    shutil.copy(next(EXTERNAL.glob("04_*.pdf")), tmp_path / "RH-01.pdf")
    await DocumentRegistry(seeded_db, CLOCK, projects, tmp_path).register(
        code="EXT-01", title_ar="شروط حجز ريحانة", audience=DocumentAudience.EXTERNAL, file="RH-01.pdf", label="1.0",
        project_id=rihana)
    await DocumentRegistry(seeded_db, CLOCK, projects, tmp_path).approve("EXT-01", project_id=rihana)
    await IngestionService(seeded_db, CLOCK, projects, tmp_path, PdfExtractor(),
                           Chunker(target_tokens=400, max_tokens=600, overlap=0.15, count=approx_tokens),
                           i).ingest("EXT-01", project_id=rihana)
    return i


def _services(db: Database, idx: VectorIndex, **rag: int) -> tuple[KnowledgeService, ProjectKnowledge]:
    projects = ProjectDirectory(db, "DALEEL")
    knowledge = KnowledgeService(db, CLOCK, projects, idx, RagSettings.model_validate(rag))
    catalog = CatalogService(db, PricingService(db, CLOCK), projects)
    return knowledge, ProjectKnowledge(db, CLOCK, knowledge, catalog)


def _codes(answer_passages: tuple) -> set[str]:  # type: ignore[type-arg]
    return {p.citation.document_code for p in answer_passages}


async def test_one_answer_per_project_named_by_it_never_mixed(seeded_db: Database, idx: VectorIndex) -> None:
    _, scoped = _services(seeded_db, idx)
    r = await scoped.search(PETS, unit_codes=["a-019", "RH-004"])
    assert r.choose_from == ()
    daleel, rihana = r.answers                                           # in the order the units were named
    assert (daleel.project_code, daleel.project_name_ar, daleel.market, daleel.applies_to) == \
        ("DALEEL", "دليل", "sale", ("A-019",))
    assert (rihana.project_code, rihana.project_name_ar, rihana.market, rihana.applies_to) == \
        ("RH", "ريحانة", "rent", ("RH-004",))
    assert daleel.result.status is KnowledgeStatus.FOUND
    assert "الحيوانات الأليفة" in (daleel.result.passages[0].citation.section or "")      # دليل's FAQ
    assert _codes(rihana.result.passages) <= {"EXT-01"}                  # ريحانة has no FAQ: never دليل's
    assert all(p.citation.document == "شروط حجز ريحانة" for p in rihana.result.passages)

    two = await scoped.search(REFUND, unit_codes=["A-019", "A-116"])     # two units, one project: one answer
    assert [(a.project_code, a.applies_to) for a in two.answers] == [("DALEEL", ("A-019", "A-116"))]


async def test_lock_one_a_project_keeps_its_places_in_the_vector_search(seeded_db: Database,
                                                                      idx: VectorIndex) -> None:
    """The same text sits in both projects: with 2 candidates only, a search across everything could fill both
    places with دليل's copy and leave ريحانة nothing. Inside ريحانة's versions, its own copy is found."""
    knowledge, scoped = _services(seeded_db, idx, retrieve_k=2, return_k=2, rerank_pool=2)
    everywhere = {h.metadata["document_code"] for h in await idx.search(REFUND.question, 2)}
    assert "EXT-04" in everywhere                                        # دليل's copy took a place
    for _ in range(3):
        [answer] = (await scoped.search(REFUND, project="rh")).answers
        assert answer.result.status is KnowledgeStatus.FOUND and _codes(answer.result.passages) == {"EXT-01"}
    main = await knowledge.search(REFUND)                                # no project → the main one, as before
    assert main.status is KnowledgeStatus.FOUND and _codes(main.passages) <= {"EXT-03", "EXT-04"}


async def test_which_project_when_no_unit_is_named(seeded_db: Database, idx: VectorIndex) -> None:
    _, scoped = _services(seeded_db, idx)
    unsure = await scoped.search(PETS)                    # no unit, no project: each project answers, apart
    assert unsure.scope is KnowledgeScope.OVERVIEW and unsure.choose_from == ()
    assert [(a.project_code, a.applies_to) for a in unsure.answers] == [("DALEEL", ()), ("RH", ())]
    assert _codes(unsure.answers[1].result.passages) <= {"EXT-01"}

    with pytest.MonkeyPatch.context() as mp:                         # too many projects to answer for: ask
        mp.setattr("daleel.services.project_knowledge.MAX_OVERVIEW", 1)
        asked = await scoped.search(PETS)
    assert asked.scope is KnowledgeScope.ASK and asked.answers == ()
    assert [(c.project_code, c.project_name_ar, c.market, c.place_ar) for c in asked.choose_from] == \
        [("DALEEL", "دليل", "sale", "القاهرة الجديدة، القاهرة"), ("RH", "ريحانة", "rent", "المنصورة، الدقهلية")]

    customer = await _customer(seeded_db)
    desk = TicketDesk(CLOCK, CrmSettings())
    crm = CrmService(seeded_db, CLOCK, ProjectDirectory(seeded_db, "DALEEL"), desk,
                     HotLeadEvaluator(seeded_db, CLOCK, CrmSettings(), desk))
    await crm.save_preferences(customer, [PreferenceUpdate(field=PreferenceField.PROJECT,
                                                           status=PreferenceStatus.STATED, value="RH")],
                               actor=ActorType.AGENT)
    [mine] = (await scoped.search(PETS, customer_id=customer)).answers   # the project the customer chose
    assert mine.project_code == "RH" and _codes(mine.result.passages) <= {"EXT-01"}

    [empty] = (await scoped.search(PETS, project="EMPTY")).answers       # no documents: nothing to say
    assert empty.result.status is KnowledgeStatus.NO_SOURCE
    with pytest.raises(NotFound):
        await scoped.search(PETS, project="NOPE")
    with pytest.raises(NotFound, match="RH-999"):
        await scoped.search(PETS, unit_codes=["A-019", "RH-999"])
    with pytest.raises(ValidationFailed):
        await scoped.search(PETS, unit_codes=["A-019", "A-116", "A-201", "A-202", "A-203"])


async def _customer(db: Database) -> uuid.UUID:
    async with UnitOfWork(db) as uow:
        c = Customer(full_name="سلمى أحمد", first_name="سلمى", phone_e164="+201055544433", email="s@example.com",
                     password_hash="x")
        uow.session.add(c)
        await uow.commit()
        return c.id
