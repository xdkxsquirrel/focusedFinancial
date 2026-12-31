"""Unit tests for numeric, date, formatting, and JSON serialization helpers."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from enum import StrEnum
from pathlib import Path

import pytest

from focused_financial.engine.util import (
    cagr,
    clamp,
    days_between,
    floor_cents,
    fmt_money,
    fmt_pct,
    fmt_ratio,
    is_number,
    json_safe,
    one_year_before,
    parse_date,
    parse_iso_datetime,
    safe_div,
    utcnow,
    utcnow_iso,
)


class _SampleStatus(StrEnum):
    """Sample string Enum for json_safe serialization checks."""

    PASS = "PASS"


@dataclass(frozen=True)
class _NestedRecord:
    """Frozen dataclass used to test recursive json_safe conversion."""

    status: _SampleStatus
    as_of: date
    ratio: float
    path: Path


def test_utc_and_iso_datetime_helpers() -> None:
    """Verify UTC generation and naive vs. timezone-aware ISO parsing."""
    now = utcnow()
    assert now.tzinfo is UTC
    iso_text = utcnow_iso()
    parsed_now = parse_iso_datetime(iso_text)
    assert parsed_now is not None
    assert parsed_now.tzinfo is not None

    naive_parsed = parse_iso_datetime("2026-10-20T12:30:45")
    assert naive_parsed == datetime(2026, 10, 20, 12, 30, 45, tzinfo=UTC)

    offset = timezone(timedelta(hours=-5))
    aware_parsed = parse_iso_datetime("2026-10-20T12:30:45-05:00")
    assert aware_parsed == datetime(2026, 10, 20, 12, 30, 45, tzinfo=offset)

    assert parse_iso_datetime(None) is None
    assert parse_iso_datetime("") is None
    assert parse_iso_datetime("not-a-timestamp") is None


def test_date_helpers() -> None:
    """Verify date coercion, day difference, and 365-day lookback."""
    target = date(2026, 10, 20)
    assert parse_date(target) == target
    assert parse_date(datetime(2026, 10, 20, 9, 15, tzinfo=UTC)) == target
    assert parse_date("2026-10-20T18:00:00Z") == target
    assert parse_date(" 2026-10-20 ") == target
    assert parse_date(None) is None
    assert parse_date("") is None
    assert parse_date("invalid") is None

    assert days_between(date(2026, 1, 10), date(2026, 1, 1)) == 9
    assert days_between(date(2026, 1, 1), date(2026, 1, 10)) == 9
    assert one_year_before(date(2026, 10, 20)) == date(2025, 10, 20)


def test_is_number_safe_div_and_clamp() -> None:
    """Verify bool/NaN/Inf rejection, safe division, and interval clamping."""
    assert is_number(0) is True
    assert is_number(3.14) is True
    assert is_number(-10) is True
    assert is_number(True) is False
    assert is_number(False) is False
    assert is_number(None) is False
    assert is_number("42") is False
    assert is_number(math.nan) is False
    assert is_number(math.inf) is False
    assert is_number(-math.inf) is False

    assert safe_div(10.0, 4.0) == pytest.approx(2.5)
    assert safe_div(10.0, 0.0) is None
    assert safe_div(None, 4.0) is None
    assert safe_div(math.nan, 4.0) is None

    assert clamp(5.0, 0.0, 10.0) == 5.0
    assert clamp(-2.0, 0.0, 10.0) == 0.0
    assert clamp(15.0, 0.0, 10.0) == 10.0


def test_floor_cents_precision_boundaries() -> None:
    """Verify buy prices round strictly down to the cent without float drift."""
    assert floor_cents(10.129) == 10.12
    assert floor_cents(10.12) == 10.12
    assert floor_cents(0.29) == 0.29
    assert floor_cents(76.7799) == 76.77
    assert floor_cents(None) is None
    assert floor_cents(math.nan) is None
    assert floor_cents(math.inf) is None


def test_cagr_valid_and_invalid_endpoints() -> None:
    """Verify CAGR computes positive spans and rejects zero/negative/missing inputs."""
    rate, reason = cagr(100.0, 200.0, 10)
    assert reason is None
    assert rate == pytest.approx(2.0**0.1 - 1.0)

    assert cagr(None, 100.0, 5) == (None, "missing data")
    assert cagr(100.0, math.nan, 5) == (None, "missing data")
    assert cagr(100.0, 150.0, 0) == (None, "no span")
    assert cagr(100.0, 150.0, -3) == (None, "no span")
    assert cagr(0.0, 150.0, 5) == (None, "n/m (zero or negative value)")
    assert cagr(-10.0, 150.0, 5) == (None, "n/m (zero or negative value)")
    assert cagr(100.0, -5.0, 5) == (None, "n/m (zero or negative value)")


def test_formatting_helpers() -> None:
    """Verify USD auto/exact formatting, percentages, and multiples."""
    assert fmt_money(1_520_000_000) == "$1.520B"
    assert fmt_money(-42_500_000) == "-$42.5M"
    assert fmt_money(12_345) == "$12,345"
    assert fmt_money(12.345, unit="exact") == "$12.35"
    assert fmt_money(None) == "n/a"

    assert fmt_pct(0.1234) == "12.3%"
    assert fmt_pct(0.1234, digits=2) == "12.34%"
    assert fmt_pct(None) == "n/a"

    assert fmt_ratio(3.7496) == "3.75\u00d7"
    assert fmt_ratio(4.0, digits=1) == "4.0\u00d7"
    assert fmt_ratio(math.inf) == "n/a"


def test_json_safe_recursive_sanitization() -> None:
    """Verify dataclasses, Enums, dates, Decimals, Paths, and NaN/Inf convert cleanly."""
    payload = {
        "record": _NestedRecord(
            status=_SampleStatus.PASS,
            as_of=date(2026, 10, 20),
            ratio=math.nan,
            path=Path("data/valuation.db"),
        ),
        "values": (1, True, math.inf, Decimal("12.50")),
        "timestamp": datetime(2026, 10, 20, 8, 0, tzinfo=UTC),
    }

    safe = json_safe(payload)
    encoded = json.dumps(safe, allow_nan=False)
    decoded = json.loads(encoded)

    assert decoded["record"]["status"] == "PASS"
    assert decoded["record"]["as_of"] == "2026-10-20"
    assert decoded["record"]["ratio"] is None
    assert decoded["record"]["path"] == str(Path("data/valuation.db"))
    assert decoded["values"] == [1, True, None, 12.5]
    assert decoded["timestamp"] == "2026-10-20T08:00:00+00:00"
