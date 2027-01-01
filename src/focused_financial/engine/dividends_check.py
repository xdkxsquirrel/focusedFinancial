"""10-K dividend fallback, schedule-hole commentary, and fiscal-year cross-check helpers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Any

from focused_financial.engine.dividends_schedule import (
    CHECK_GAP,
    DPS_DECIMALS,
    MAX_LISTED_SPECIALS,
    QUARTERLY_CHECK_GAP,
    SEC_MAX_AGE_DAYS,
    SOURCE,
    SPECIALS_SHOWN_DAYS,
    TTM_LOOKBACK_DAYS,
)
from focused_financial.engine.util import is_number, parse_date


def empty_assessment(sec: Mapping[str, Any]) -> dict[str, Any]:
    """Build the default dividend assessment response structure."""
    clean_sec = {str(k): v for k, v in sec.items() if v is not None} or None
    return {
        "annual": None,
        "basis": None,
        "frequency": None,
        "per_year": None,
        "latest": None,
        "ttm": None,
        "specials": [],
        "missing": [],
        "notes": [],
        "check": None,
        "source": SOURCE,
        "sec": clean_sec,
    }


def record_recent_specials(
    out: dict[str, Any],
    dates: Sequence[date],
    amounts: Sequence[float],
    special_flags: Sequence[bool],
    today: date,
) -> None:
    """Record special dividends from the last two years and summarize up to three in notes."""
    shown_from = today - timedelta(days=SPECIALS_SHOWN_DAYS)
    specials = [
        {"date": dt.isoformat(), "amount": round(amt, DPS_DECIMALS)}
        for dt, amt, is_spec in zip(dates, amounts, special_flags, strict=False)
        if is_spec and dt >= shown_from
    ]
    out["specials"] = specials
    if specials:
        listed = ", ".join(
            f"${item['amount']:.2f} on {item['date']}" for item in specials[-MAX_LISTED_SPECIALS:]
        )
        out["notes"].append(f"Special dividends left out of the annual figure: {listed}.")


def is_recent_fy(sec: Mapping[str, Any], today: date) -> bool:
    """Return True when 10-K dividend facts contain a finite DPS within SEC_MAX_AGE_DAYS."""
    end = parse_date(sec.get("fy_end"))
    if end is None or not is_number(sec.get("fy_dps")):
        return False
    return 0 <= (today - end).days <= SEC_MAX_AGE_DAYS


def is_close(left: float, right: float, gap: float = CHECK_GAP) -> bool:
    """Return True when left and right agree within relative tolerance gap."""
    base = max(left, right)
    return base <= 0.0 or abs(left - right) / base <= gap


def assess_missing_history(
    out: dict[str, Any],
    sec: Mapping[str, Any],
    today: date,
) -> dict[str, Any]:
    """Fall back to recent 10-K declared DPS when Yahoo dividend history is unavailable."""
    fy_dps = sec.get("fy_dps")
    if is_recent_fy(sec, today) and is_number(fy_dps) and fy_dps > 0:
        fy = sec.get("fy")
        out.update(
            annual=round(float(fy_dps), DPS_DECIMALS),
            basis=f"10-K, fiscal {fy}",
            source=f"Company 10-K (XBRL): dividends declared per share in fiscal {fy}",
        )
        out["notes"].append(
            "No dividend history from Yahoo Finance; the figure is last fiscal year's, "
            "from the 10-K."
        )
    else:
        out["notes"].append("No dividend data from Yahoo Finance or a recent 10-K.")
    return out


def note_missing_holes(out: dict[str, Any]) -> None:
    """Append an explanation note for any detected schedule holes once the basis is known."""
    if not out["missing"]:
        return
    holes = "; ".join(
        f"between {hole['from']} and {hole['to']} (about {hole['payments']} at the usual schedule)"
        for hole in out["missing"]
    )
    basis = str(out.get("basis") or "")
    if basis == "suspended":
        effect = ""
    elif basis.startswith(("latest year", "trailing")):
        effect = " As a result the annual figure is a year's total, so it may be understated."
    else:
        effect = (
            " As a result the annual rate rests on the latest payment, "
            "but the twelve-month total may be understated."
        )
    out["notes"].append(
        f"No payment recorded {holes}: missing from Yahoo's data, or a pause.{effect}"
    )


def _has_split_after(splits: Sequence[tuple[str, float]], cutoff: date) -> bool:
    """Return True if any recorded stock split occurred strictly after cutoff."""
    for entry in splits:
        split_date = parse_date(entry[0]) if entry else None
        if split_date is not None and split_date > cutoff:
            return True
    return False


def _matches_declared_dps(paid: float, declared: float, per_year: int) -> bool:
    """Return True when paid matches annual 10-K DPS or a single-period XBRL tag."""
    if is_close(paid, declared):
        return True
    return per_year > 1 and is_close(paid, declared * per_year, QUARTERLY_CHECK_GAP)


def _has_matching_hole(
    out: Mapping[str, Any],
    start: date,
    end: date,
) -> bool:
    """Return True when any detected schedule hole overlaps the fiscal-year window."""
    start_iso, end_iso = start.isoformat(), end.isoformat()
    for hole in out.get("missing") or ():
        if isinstance(hole, Mapping) and hole["to"] > start_iso and hole["from"] <= end_iso:
            return True
    return False


def cross_check_sec(
    out: dict[str, Any],
    events: Sequence[tuple[date, float]],
    sec: Mapping[str, Any],
    splits: Sequence[tuple[str, float]],
    today: date,
) -> dict[str, Any]:
    """Compare same-fiscal-year ex-date payments against 10-K declared dividends per share."""
    if not sec or not is_recent_fy(sec, today):
        return out
    end = parse_date(sec.get("fy_end"))
    raw_declared = sec.get("fy_dps")
    if end is None or not is_number(raw_declared) or _has_split_after(splits, end):
        # Yahoo history is post-split adjusted while an older 10-K declared DPS is pre-split.
        return out
    declared = float(raw_declared)
    start = end - timedelta(days=TTM_LOOKBACK_DAYS)
    paid = sum(amt for dt, amt in events if start < dt <= end)
    per_year = int(out.get("per_year") or 1)
    if _matches_declared_dps(paid, declared, per_year):
        return out
    fy = sec.get("fy")
    if _has_matching_hole(out, start, end) and paid < declared:
        out["notes"].append(
            f"The 10-K shows ${declared:.2f} declared per share for fiscal {fy}, "
            "so the hole in the data is missing payments, not a pause."
        )
        if str(out.get("basis") or "").startswith("latest payment"):
            return out
    out["check"] = (
        f"The payments with ex-dividend dates in fiscal {fy} add up to ${paid:.2f} here, "
        f"but the 10-K shows ${declared:.2f} declared per share. One of the two is off: "
        "check the company's dividend history (missing payments, a special dividend, "
        "a split or a new schedule)."
    )
    return out


def finalize_assessment(
    out: dict[str, Any],
    events: Sequence[tuple[date, float]],
    sec: Mapping[str, Any],
    splits: Sequence[tuple[str, float]],
    today: date,
) -> dict[str, Any]:
    """Attach schedule-hole commentary and run the 10-K fiscal-year cross-check."""
    note_missing_holes(out)
    return cross_check_sec(out, events, sec, splits, today)


def sec_dividend_facts(analysis_result: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Extract the latest fiscal year's 10-K declared dividends per share from an analysis dict.

    Args:
        analysis_result: Stored or freshly generated company analysis mapping, or None.

    Returns:
        Dictionary with ``fy_dps``, ``fy``, and ``fy_end``, or None if no annual DPS exists.
    """
    if not analysis_result:
        return None
    annual_rows = analysis_result.get("annual")
    if not isinstance(annual_rows, Sequence) or isinstance(annual_rows, (str, bytes)):
        return None
    latest = next(
        (row for row in annual_rows if isinstance(row, Mapping) and is_number(row.get("dps"))),
        None,
    )
    if latest is None:
        return None
    return {
        "fy_dps": float(latest["dps"]),
        "fy": latest.get("fiscal_year"),
        "fy_end": latest.get("period_end"),
    }
