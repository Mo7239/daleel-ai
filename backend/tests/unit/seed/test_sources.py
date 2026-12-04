"""The master-data reader validates BEFORE anything touches the database."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from daleel.core.config import BACKEND_DIR
from daleel.core.errors import ValidationFailed
from daleel.domain.enums import ApprovalStatus, UnitStatus
from daleel.seed.sources import MasterData

MASTER_DIR = BACKEND_DIR.parent / "data" / "master"
pytestmark = pytest.mark.skipif(not (MASTER_DIR / "units.csv").exists(), reason="master data not present")


@pytest.fixture
def data() -> MasterData:
    return MasterData.from_dir(MASTER_DIR)


def test_real_master_data_is_valid_and_complete(data: MasterData) -> None:
    assert len(data.units) == 200
    assert [p.phase_id for p in data.facts.phases] == ["P1", "P2", "P3"]
    assert {pl.version: pl.approval_status for pl in data.facts.price_lists} == {
        "v1": ApprovalStatus.EXPIRED, "v2": ApprovalStatus.ACTIVE, "v2-addendum": ApprovalStatus.UNVERIFIED}
    assert sum(u.status is UnitStatus.AVAILABLE for u in data.units) == 100


def _copy(tmp_path: Path) -> Path:
    for name in ("master_facts.json", "units.csv"):
        shutil.copy(MASTER_DIR / name, tmp_path / name)
    return tmp_path


def _edit_csv(path: Path, old: str, new: str) -> None:
    csv_file = path / "units.csv"
    csv_file.write_text(csv_file.read_text(encoding="utf-8-sig").replace(old, new, 1), encoding="utf-8")


def test_bad_row_reports_its_line_number(tmp_path: Path) -> None:
    d = _copy(tmp_path)
    _edit_csv(d, "A-001,P1,المرحلة الأولى,A,0,apartment_2br,شقة غرفتين,2,2,118",
              "A-001,P1,المرحلة الأولى,A,0,apartment_2br,شقة غرفتين,2,2,-5")
    with pytest.raises(ValidationFailed, match="سطر 2"):
        MasterData.from_dir(d)


def test_duplicate_unit_codes_are_rejected(tmp_path: Path) -> None:
    d = _copy(tmp_path)
    _edit_csv(d, "A-019,", "A-001,")
    with pytest.raises(ValidationFailed, match="duplicate unit codes"):
        MasterData.from_dir(d)


def test_unit_in_the_wrong_building_is_rejected(tmp_path: Path) -> None:
    d = _copy(tmp_path)
    _edit_csv(d, "A-019,P1,المرحلة الأولى,A,", "A-019,P1,المرحلة الأولى,B,")
    with pytest.raises(ValidationFailed, match="not in building"):
        MasterData.from_dir(d)


def test_missing_files_are_reported(tmp_path: Path) -> None:
    with pytest.raises(ValidationFailed, match="مش موجود"):
        MasterData.from_dir(tmp_path)
