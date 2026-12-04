from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import structlog

from daleel.core.clock import Clock, FixedClock, SystemClock
from daleel.core.errors import BusinessRuleViolation, DaleelError, NotFound
from daleel.core.ids import public_code
from daleel.core.logging import configure_logging, get_logger

CAIRO = ZoneInfo("Africa/Cairo")


# ---------------------------------------------------------------- clock
def test_fixed_clock_converts_to_cairo_and_advances() -> None:
    # Friday 23:18 Cairo — the exact moment the "next Friday" booking bug happened
    clock = FixedClock(datetime(2026, 10, 9, 23, 18, tzinfo=CAIRO), CAIRO)
    assert clock.now_local().strftime("%A %H:%M") == "Friday 23:18"
    assert clock.now_utc().tzinfo is UTC
    clock.advance(timedelta(hours=1))
    assert clock.today_local().isoformat() == "2026-10-10"          # crossed midnight in Cairo


def test_clocks_satisfy_protocol() -> None:
    assert isinstance(SystemClock(CAIRO), Clock)
    assert isinstance(FixedClock(datetime.now(UTC), CAIRO), Clock)


def test_fixed_clock_rejects_naive_datetime() -> None:
    with pytest.raises(ValueError):
        FixedClock(datetime(2026, 10, 9, 12, 0), CAIRO)


# ---------------------------------------------------------------- errors
def test_error_public_shape_hides_context() -> None:
    err = NotFound("مفيش وحدة بالكود ده.", unit_code="Z-999", sql="SELECT ...")
    body = err.to_dict()
    assert body == {"ok": False, "error": "not_found", "message_ar": "مفيش وحدة بالكود ده."}
    assert err.context["unit_code"] == "Z-999"                    # kept for logs only
    assert err.http_status == 404


def test_errors_share_one_base() -> None:
    assert issubclass(BusinessRuleViolation, DaleelError)
    assert DaleelError().message_ar                                # always a safe Arabic message


# ---------------------------------------------------------------- ids
def test_public_code_is_readable() -> None:
    code = public_code("T")
    assert code.startswith("T-") and len(code) == 8
    assert not set(code[2:]) & set("01OI")


def test_public_code_validates_prefix() -> None:
    with pytest.raises(ValueError):
        public_code("t1")


# ---------------------------------------------------------------- logging
def test_logging_masks_secrets_and_keeps_arabic(make_settings: type, monkeypatch: pytest.MonkeyPatch,
                                                capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("APP__LOG_JSON", "true")
    structlog.reset_defaults()
    configure_logging(make_settings())
    get_logger("test").info("customer_registered", first_name="كريم", phone="01012345678", api_key="sk-x")
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["first_name"] == "كريم"                              # Arabic not escaped
    assert line["phone"] == "***" and line["api_key"] == "***"
    assert line["event"] == "customer_registered" and "timestamp" in line
    structlog.reset_defaults()
