"""The private question set must point at sections that really exist, with facts that really are there.

A typo in a section name would silently score a correct retrieval as a miss, so every evidence reference and
every must_contain phrase is checked against the documents as the extractor reads them.
Skipped when the private set, the documents or poppler are not on this machine.
"""
from __future__ import annotations

import shutil
from collections import Counter

import pytest

from daleel.core.config import BACKEND_DIR
from daleel.domain.knowledge import KnowledgeStatus
from daleel.evaluation.dataset import Split, load_eval_set
from daleel.rag.extract import PdfExtractor
from daleel.rag.loader import DaleelPdfLoader

DATA = BACKEND_DIR.parent / "data"
EVAL = DATA / "private" / "evaluation" / "knowledge_eval.json"
EXTERNAL = DATA / "documents" / "external"
CODES = {"01": "EXT-01", "02": "EXT-02", "03": "EXT-03", "04": "EXT-04", "05": "EXT-05", "06": "EXT-06",
         "10": "EXT-10", "12": "EXT-12", "13": "EXT-13"}

pytestmark = pytest.mark.skipif(not EVAL.exists() or not EXTERNAL.exists() or shutil.which("pdftohtml") is None,
                                reason="private evaluation set, documents or poppler not available")


def test_every_reference_and_fact_exists_in_the_documents() -> None:
    eval_set, _ = load_eval_set(EVAL)
    extractor, sections = PdfExtractor(), {}
    for pdf in sorted(EXTERNAL.glob("*.pdf")):
        if code := CODES.get(pdf.name[:2]):
            for doc in DaleelPdfLoader(pdf, extractor).load():
                sections[(code, doc.metadata["section"])] = doc.page_content
    for it in eval_set.items:
        refs = [r for group in it.evidence for r in group]
        missing = [r for r in refs if (r.document_code, r.section) not in sections]
        assert not missing, f"{it.id}: unknown sections {missing}"
        text = "\n".join(sections[(r.document_code, r.section)] for r in refs)
        absent = [m for m in it.must_contain if m not in text]
        assert not absent, f"{it.id}: phrases not in its evidence {absent}"


def test_the_set_is_balanced_and_the_test_split_is_held_out() -> None:
    eval_set, _ = load_eval_set(EVAL)
    splits = Counter(i.split for i in eval_set.items)
    assert splits[Split.CALIBRATION] == 40 and splits[Split.TEST] == 20
    for split in Split:
        part = eval_set.select(split)
        assert any(i.expected is KnowledgeStatus.NO_SOURCE for i in part)      # both splits test abstention
        assert any(i.is_follow_up for i in part)                               # and follow-ups
