"""PDF extraction (visual → logical Arabic), sections (the LangChain loader) and chunking (LangChain splitter)."""
from __future__ import annotations

import shutil

import pytest
from langchain_core.documents import Document

from daleel.core.config import BACKEND_DIR
from daleel.rag.chunker import Chunker, approx_tokens
from daleel.rag.extract import Line, PdfExtractor, Role, normalise, visual_to_logical
from daleel.rag.loader import DaleelPdfLoader, sections

EXTERNAL = BACKEND_DIR.parent / "data" / "documents" / "external"
needs_docs = pytest.mark.skipif(shutil.which("pdftohtml") is None or not EXTERNAL.exists(),
                                reason="poppler or documents not available")


def chunker(target: int = 400, maximum: int = 600) -> Chunker:
    return Chunker(target_tokens=target, max_tokens=maximum, overlap=0.15, count=approx_tokens)


# ---------------------------------------------------------------- text repair
def test_visual_order_is_restored_with_numbers_and_codes_intact() -> None:
    visual = ".هينج 100,000 اهردق زجح"                    # how the PDF draws "حجز قدرها 100,000 جنيه."
    assert visual_to_logical(visual) == "حجز قدرها 100,000 جنيه."
    assert visual_to_logical("EXT-04 :دنتسملا زمر") == "رمز المستند: EXT-04"
    assert visual_to_logical("(يناثلا رادصإلا)") == "(الإصدار الثاني)"           # PDF stores mirrored brackets


def test_normalise_moves_percent_and_drops_bidi_marks() -> None:
    assert normalise("\u202bيخصم  %10 من\u202c") == "يخصم 10% من"


def test_ligature_split_is_rejoined_only_when_the_document_says_so() -> None:
    vocab = {"دوبلكس", "إرسال", "كلمة"}
    assert PdfExtractor._fix_ligatures("وحدات دوبل كس", vocab) == "وحدات دوبلكس"
    assert PdfExtractor._fix_ligatures("إرسال كلمة", vocab) == "إرسال كلمة"      # two real words stay apart


# ---------------------------------------------------------------- sections + chunking
FEES = [Line(1, Role.TITLE, "الرسوم"), Line(1, Role.HEADING, "رسوم إضافية"), Line(1, Role.SUBHEADING, "الجراج"),
        Line(1, Role.BODY, "القيمة: 350,000 جنيه"), Line(2, Role.SUBHEADING, "النادي"),
        Line(2, Role.BODY, "القيمة: 60,000 جنيه")]


def test_sections_become_documents_with_their_location() -> None:
    docs = sections(FEES)
    assert [d.page_content for d in docs] == ["القيمة: 350,000 جنيه", "القيمة: 60,000 جنيه"]
    assert docs[1].metadata == {"title": "الرسوم", "section": "رسوم إضافية › النادي", "page": 2}


def test_short_section_is_one_chunk_with_a_location_header() -> None:
    chunks = chunker().chunk(sections(FEES))
    assert [(c.ordinal, c.section_ar, c.page) for c in chunks] == [(0, "رسوم إضافية › الجراج", 1),
                                                                   (1, "رسوم إضافية › النادي", 2)]
    assert chunks[0].text == "القيمة: 350,000 جنيه"
    assert chunks[0].embed_text == "[الرسوم › رسوم إضافية › الجراج]\nالقيمة: 350,000 جنيه"


def test_long_section_is_split_by_the_langchain_splitter_with_overlap() -> None:
    body = "\n".join(f"بند رقم {i} كلام كلام كلام" for i in range(60))
    doc = Document(page_content=body, metadata={"title": "شروط", "section": "الإلغاء", "page": 3})
    chunks = chunker(target=120, maximum=150).chunk([doc])
    assert len(chunks) > 1
    assert all(c.section_ar == "الإلغاء" and c.page == 3 for c in chunks)
    assert all(c.token_count <= 150 for c in chunks)
    first, second = chunks[0].text.split("\n"), chunks[1].text.split("\n")
    assert second[0] in first                                                   # the overlap is repeated
    assert chunks[-1].text.endswith("بند رقم 59 كلام كلام كلام")                  # nothing lost at the end


# ---------------------------------------------------------------- the real documents
@needs_docs
def test_faq_becomes_one_chunk_per_question() -> None:
    docs = DaleelPdfLoader(next(EXTERNAL.glob("03_*.pdf")), PdfExtractor()).load()
    chunks = chunker().chunk(docs)
    assert len(docs) == len(chunks) == 40
    assert docs[0].metadata["title"] == "الأسئلة الشائعة" and docs[0].metadata["source"].startswith("03_")
    assert all(c.section_ar and c.section_ar.endswith("؟") for c in chunks)
    assert any("الحيوانات الأليفة" in c.text for c in chunks)


@needs_docs
def test_booking_terms_keep_numbers_and_skip_the_header() -> None:
    lines = PdfExtractor().extract(next(EXTERNAL.glob("04_*.pdf")))
    text = "\n".join(ln.text for ln in lines)
    assert "حجز قدرها 100,000 جنيه" in text and "يخصم 10% من" in text
    assert "رمز المستند" not in text and "مسموح بمشاركته" not in text            # header block dropped
    assert [ln.text for ln in lines if ln.role is Role.HEADING][:2] == ["أولا: الحجز", "ثانيا: الإلغاء قبل التعاقد"]


@needs_docs
def test_tables_read_right_to_left() -> None:
    lines = PdfExtractor().extract(next(EXTERNAL.glob("05_*.pdf")))
    assert "المرحلة الثانية | تحت الإنشاء | 65% | 31 ديسمبر 2027" in [ln.text for ln in lines]
