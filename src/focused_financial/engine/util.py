"""Small numeric, date, formatting, and JSON serialization helpers for the engine."""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from enum import Enum
from typing import Any, TypeGuard

# Standard calendar-year lookback span used for trailing twelve-month date checks.
DAYS_PER_YEAR = 365
# Currency conversion factor for rounding conditional buy limits down to the cent.
CENTS_PER_DOLLAR = 100
# Decimal digits rounded prior to floor to avoid IEEE-754 drift (e.g. 0.29 * 100).
FLOOR_CENTS_PRECISION_DIGITS = 6
# Magnitude cutoffs for auto-scaled human-readable USD formatting.
BILLION_THRESHOLD = 1e9
MILLION_THRESHOLD = 1e6


def utcnow() -> datetime:
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(UTC)


def utcnow_iso() -> str:
    """Return the current UTC timestamp formatted as ISO-8601 at seconds precision."""
    return utcnow().isoformat(timespec="seconds")


def parse_iso_datetime(value: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp string, treating naive timestamps as UTC.

    Args:
        value: ISO-8601 datetime string or None.

    Returns:
        Timezone-aware datetime, or None if missing or invalid.
    """
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    # Legacy or naive stored timestamps are normalized to UTC for safe comparison.
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def parse_date(value: object) -> date | None:
    """Coerce a date, datetime, or ISO date string prefix into a date object.

    Args:
        value: Date-like value to parse.

    Returns:
        Parsed date instance, or None if blank or unparseable.
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def days_between(a: date, b: date) -> int:
    """Return the absolute number of calendar days between two dates."""
    return abs((a - b).days)


def one_year_before(target_date: date) -> date:
    """Return the calendar date 365 days prior to target_date."""
    return target_date - timedelta(days=DAYS_PER_YEAR)


def is_number(value: object) -> TypeGuard[int | float]:
    """Return True only for finite real numbers, explicitly excluding bool."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def safe_div(num: float | None, den: float | None) -> float | None:
    """Divide num by den, returning None for non-numbers or zero denominators."""
    if not is_number(num) or not is_number(den) or den == 0:
        return None
    return float(num) / float(den)


def clamp(value: float, low: float, high: float) -> float:
    """Clamp value into the closed interval [low, high]."""
    return max(low, min(high, value))


def floor_cents(value: float | None) -> float | None:
    """Round a conditional buy price strictly DOWN to the nearest cent.

    Args:
        value: Computed price per share or None.

    Returns:
        Price floored to two decimal places, or None when input is not finite.
    """
    if not is_number(value):
        return None
    scaled = round(float(value) * CENTS_PER_DOLLAR, FLOOR_CENTS_PRECISION_DIGITS)
    return math.floor(scaled) / CENTS_PER_DOLLAR


def cagr(
    start: float | None,
    end: float | None,
    years: float,
) -> tuple[float | None, str | None]:
    """Compute compound annual growth rate for strictly positive endpoints.

    Zero, negative, or sign-crossing endpoints return (None, reason) so callers
    report raw figures instead of misleading growth percentages.

    Args:
        start: Starting period value.
        end: Ending period value.
        years: Positive elapsed span in years.

    Returns:
        Tuple of (growth_rate, None) on success or (None, reason) when invalid.
    """
    if not is_number(start) or not is_number(end):
        return None, "missing data"
    if not is_number(years) or years <= 0:
        return None, "no span"
    if start <= 0 or end <= 0:
        return None, "n/m (zero or negative value)"
    rate = (float(end) / float(start)) ** (1.0 / float(years)) - 1.0
    return rate, None


def fmt_money(value: float | None, unit: str = "auto") -> str:
    """Format a USD amount for audit trails, tables, and Markdown worksheets.

    Args:
        value: Dollar figure or None.
        unit: "auto" for B/M/whole-dollar scaling, or any other value for exact cents.

    Returns:
        Formatted currency string or "n/a".
    """
    if not is_number(value):
        return "n/a"
    magnitude = abs(float(value))
    sign = "-" if value < 0 else ""
    if unit == "auto":
        if magnitude >= BILLION_THRESHOLD:
            return f"{sign}${magnitude / BILLION_THRESHOLD:,.3f}B"
        if magnitude >= MILLION_THRESHOLD:
            return f"{sign}${magnitude / MILLION_THRESHOLD:,.1f}M"
        return f"{sign}${magnitude:,.0f}"
    return f"{sign}${magnitude:,.2f}"


def fmt_pct(value: float | None, digits: int = 1) -> str:
    """Format a decimal fraction (e.g. 0.125) as a percentage string."""
    if not is_number(value):
        return "n/a"
    return f"{float(value) * 100:.{digits}f}%"


def fmt_ratio(value: float | None, digits: int = 2) -> str:
    """Format a numeric multiple (e.g. 3.75) with a trailing multiplication sign."""
    if not is_number(value):
        return "n/a"
    return f"{float(value):.{digits}f}\u00d7"


def _json_safe_scalar(obj: Any) -> Any:
    """Convert scalar values (Enums, dates, floats, number-likes) to JSON types."""
    if isinstance(obj, Enum):
        return json_safe(obj.value)
    if obj is None or isinstance(obj, (bool, str, int)):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    try:
        coerced = float(obj)
        return coerced if math.isfinite(coerced) else None
    except (TypeError, ValueError):
        return str(obj)


def json_safe(obj: Any) -> Any:
    """Recursively convert domain objects into JSON-serializable primitives.

    Converts dataclasses, mappings, sequences, sets, Enums, and dates while
    sanitizing non-finite floats (NaN/Inf) to None.

    Args:
        obj: Arbitrary Python value or domain dataclass.

    Returns:
        JSON-safe primitive structure.
    """
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: json_safe(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if isinstance(obj, Mapping):
        return {str(key): json_safe(val) for key, val in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [json_safe(item) for item in obj]
    return _json_safe_scalar(obj)
