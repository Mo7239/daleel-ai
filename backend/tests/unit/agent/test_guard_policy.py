"""The agent phase: a reply names the unit with its project's policy ("جدية حجز RM-001 100,000"). A figure from
the documents of THAT unit's project may sit next to its code; the same figure next to a unit of another project
is still another unit's fact."""
from __future__ import annotations

from typing import Any

from daleel.agent.guard import Sources, check

LAND = {"unit_code": "RM-001", "area_m2": 500.0, "price_egp": 5_400_000, "price_per_m2_egp": 10_800}
FLAT = {"unit_code": "A-403", "area_m2": 116.0, "price_egp": 5_570_000}
ANSWERS = {"scope": "units", "answers": [
    {"project_code": "RM", "project_name_ar": "المنصورة الجديدة", "market": "land", "applies_to": ["RM-001"],
     "result": {"status": "found", "passages": [{"text": "تدفع جدية حجز قدرها 100,000 جنيه وتحجز القطعة لمدة 10 أيام",
                                                 "citation": {"document": "دليل البيع", "document_code": "EXT-01",
                                                              "section": None, "page": 1, "version": "1.0"},
                                                 "score": 0.8}]}}]}


def _src(*results: Any) -> Sources:
    src = Sources()
    for r in results:
        src.add_json(r)
    return src


def test_its_own_projects_policy_may_name_the_unit() -> None:
    src = _src({"unit": LAND}, {"unit": FLAT}, ANSWERS)
    assert check("جدية حجز RM-001 في المنصورة الجديدة 100,000 جنيه.", src, set()) == []


def test_the_same_figure_next_to_a_unit_of_another_project_is_still_misattributed() -> None:
    src = _src({"unit": LAND}, {"unit": FLAT}, ANSWERS)
    found = check("جدية حجز A-403 في دليل 100,000 جنيه.", src, set())
    assert [f.kind for f in found] == ["misattributed_number"]
