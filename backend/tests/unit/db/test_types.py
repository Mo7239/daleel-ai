from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.dialects import mysql

from daleel.db.types import UTCDateTime

CAIRO = ZoneInfo("Africa/Cairo")
DIALECT = mysql.dialect()


def test_aware_datetime_is_stored_as_naive_utc() -> None:
    cairo_noon = datetime(2026, 10, 10, 12, 0, tzinfo=CAIRO)           # Cairo is UTC+3 in October
    stored = UTCDateTime().process_bind_param(cairo_noon, DIALECT)
    assert stored == datetime(2026, 10, 10, 9, 0)
    assert stored is not None and stored.tzinfo is None


def test_naive_datetime_is_rejected() -> None:
    with pytest.raises(ValueError, match="naive datetime"):
        UTCDateTime().process_bind_param(datetime(2026, 10, 10, 12, 0), DIALECT)


def test_value_comes_back_aware_utc() -> None:
    loaded = UTCDateTime().process_result_value(datetime(2026, 10, 10, 9, 0), DIALECT)
    assert loaded == datetime(2026, 10, 10, 9, 0, tzinfo=UTC)
    assert loaded is not None and loaded.astimezone(CAIRO).hour == 12


def test_none_passes_through() -> None:
    assert UTCDateTime().process_bind_param(None, DIALECT) is None
    assert UTCDateTime().process_result_value(None, DIALECT) is None
