"""Smart annual dividend rate, special/variable/suspended classification, and 10-K cross-check."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from focused_financial.engine.dividends_check import (
    assess_missing_history,
    empty_assessment,
    finalize_assessment,
    record_recent_specials,
    sec_dividend_facts,
)
from focused_financial.engine.dividends_schedule import (
    CHECK_GAP,
    DPS_DECIMALS,
    EARLY_SHARE,
    FALL_BACK,
    FREQUENCIES,
    LATE_DAYS,
    LOW_FREQ_RECENT_GAPS,
    MINOR_SHARE,
    RECENT_GAPS,
    SAME_CYCLE_GAP_DAYS,
    SEC_MAX_AGE_DAYS,
    SOURCE,
    SPECIAL_MULTIPLE,
    SPECIALS_SHOWN_DAYS,
    TTM_LOOKBACK_DAYS,
    VARIABLE_CHANGES,
    YEAR_DAYS,
    detect_schedule,
    find_minor_payments,
    find_schedule_holes,
    find_special_payments,
    is_variable_payer,
    normalize_events,
    year_payments_up_to,
)
from focused_financial.engine.util import is_number


@dataclass(frozen=True)
class _PaymentSeries:
    """Non-minor dividend payment dates, amounts, and inferred cadence."""

    dates: tuple[date, ...]
    amounts: tuple[float, ...]
    per_year: int
    label: str
    gap_days: float


def _assess_low_frequency(
    out: dict[str, Any],
    series: _PaymentSeries,
    today: date,
) -> None:
    """Assess semiannual and annual payers by summing the year up to the latest payment."""
    newest = series.dates[-1]
    out["latest"] = {"date": newest.isoformat(), "amount": round(series.amounts[-1], DPS_DECIMALS)}
    gaps = [(nxt - cur).days for cur, nxt in zip(series.dates, series.dates[1:], strict=False)]
    allowance = max(gaps[-LOW_FREQ_RECENT_GAPS:] or [TTM_LOOKBACK_DAYS]) + LATE_DAYS
    if (today - newest).days > allowance:
        out.update(annual=0.0, basis="suspended")
        out["notes"].append(
            f"No dividend since {newest.isoformat()}: more than {LATE_DAYS} days past the longest "
            "recent gap between payments, so it is treated as suspended or ended."
        )
        return
    year_total, count = year_payments_up_to(series.dates, series.amounts, newest)
    out.update(
        annual=round(year_total, DPS_DECIMALS), basis="latest year of payments", per_year=count
    )
    suffix = "s" if count != 1 else ""
    out["notes"].append(
        f"A {series.label} payer: the annual figure is everything paid in the year up to the "
        f"latest payment ({count} payment{suffix})."
    )


def _apply_late_high_frequency(
    out: dict[str, Any],
    series: _PaymentSeries,
    newest: date,
    *,
    variable: bool,
) -> None:
    """Handle overdue monthly/quarterly payers as suspended or variable trailing-12-month."""
    ttm = out["ttm"] if is_number(out.get("ttm")) else 0.0
    if variable and ttm > 0.0:
        out.update(annual=ttm, basis="trailing 12 months (variable dividend)")
        out["notes"].append(
            f"No payment since {newest.isoformat()}, more than {LATE_DAYS} days past the usual "
            "schedule; for a variable dividend that means a smaller dividend, so the annual figure "
            "is everything paid in the last twelve months."
        )
        return
    out.update(annual=0.0, basis="suspended")
    out["notes"].append(
        f"No dividend since {newest.isoformat()}: the next {series.label} payment is more than "
        f"{LATE_DAYS} days late, so it is treated as suspended or ended."
    )


def _assess_high_frequency(
    out: dict[str, Any],
    series: _PaymentSeries,
    today: date,
) -> None:
    """Assess monthly and quarterly payers, separating specials, variable payouts, and cuts."""
    special_flags = find_special_payments(series.dates, series.amounts, series.gap_days)
    regular_idx = [idx for idx, is_spec in enumerate(special_flags) if not is_spec]
    out["missing"] = find_schedule_holes(series.dates, series.gap_days)
    last_reg = regular_idx[-1]
    out["latest"] = {
        "date": series.dates[last_reg].isoformat(),
        "amount": round(series.amounts[last_reg], DPS_DECIMALS),
    }
    newest = series.dates[-1]
    late = (today - newest).days > series.gap_days + LATE_DAYS
    variable = is_variable_payer([series.amounts[idx] for idx in regular_idx])
    if late:
        _apply_late_high_frequency(out, series, newest, variable=variable)
    elif variable:
        year_total, _ = year_payments_up_to(series.dates, series.amounts, newest)
        out.update(
            annual=round(year_total, DPS_DECIMALS),
            basis="latest year of payments (variable dividend)",
        )
        out["notes"].append(
            "The payment changes with earnings, so the annual figure is everything paid in the "
            "year up to the latest payment rather than the latest payment annualized."
        )
    else:
        out.update(
            annual=round(series.amounts[last_reg] * series.per_year, DPS_DECIMALS),
            basis=f"latest payment \u00d7 {series.per_year}",
        )
        record_recent_specials(out, series.dates, series.amounts, special_flags, today)


def _filter_minor_series(
    out: dict[str, Any],
    dates: Sequence[date],
    amounts: Sequence[float],
    per_year: int,
    label: str,
) -> _PaymentSeries:
    """Exclude adjacent minor artifacts, log a note when present, and return _PaymentSeries."""
    gap_days = TTM_LOOKBACK_DAYS / per_year
    minor_flags = find_minor_payments(dates, amounts, gap_days)
    if any(minor_flags):
        dropped = ", ".join(
            f"${amt:.3f} on {dt.isoformat()}"
            for dt, amt, is_minor in zip(dates, amounts, minor_flags, strict=False)
            if is_minor
        )
        out["notes"].append(f"Small payments next to another were left out of the rate: {dropped}.")
    kept = [
        (dt, amt)
        for dt, amt, is_minor in zip(dates, amounts, minor_flags, strict=False)
        if not is_minor
    ]
    return _PaymentSeries(
        dates=tuple(dt for dt, _ in kept),
        amounts=tuple(amt for _, amt in kept),
        per_year=per_year,
        label=label,
        gap_days=gap_days,
    )


def _apply_single_payment(out: dict[str, Any], dt: date, amount: float, ttm: float) -> None:
    """Populate assessment fields when fewer than two spaced payment dates exist."""
    out.update(
        annual=ttm,
        basis="trailing 12 months",
        frequency="unknown",
        latest={"date": dt.isoformat(), "amount": round(amount, DPS_DECIMALS)},
    )
    out["notes"].append(
        "Only one payment date in three years, so the schedule is unknown; "
        "the annual figure is the last twelve months' total."
    )


def assess_dividends(
    events: Sequence[tuple[str, float]],
    today: date,
    *,
    sec: Mapping[str, Any] | None = None,
    have_history: bool = True,
    splits: Sequence[tuple[str, float]] = (),
) -> dict[str, Any]:
    """Assess indicated annual dividend per share from split-adjusted ex-dividend history.

    Args:
        events: Sequence of ``(ex_date_iso, amount_per_share)`` entries, split-adjusted.
        today: Reference assessment date.
        sec: Optional 10-K facts dict (``fy_dps``, ``fy``, ``fy_end``) for cross-check/fallback.
        have_history: False when Yahoo returned no history at all (distinguished from zero payouts).
        splits: Optional ``(split_date_iso, ratio)`` entries used to skip post-split 10-K checks.

    Returns:
        Dictionary containing ``annual``, ``basis``, ``frequency``, ``per_year``, ``latest``,
        ``ttm``, ``specials``, ``missing``, ``notes``, ``check``, ``source``, and ``sec``.
    """
    sec_map: Mapping[str, Any] = sec or {}
    out = empty_assessment(sec_map)
    if not have_history:
        return assess_missing_history(out, sec_map, today)
    norm_events, ttm = normalize_events(events, today)
    out["ttm"] = ttm
    if not norm_events:
        out.update(annual=0.0, basis="no dividends")
        out["notes"].append("No dividends in the last three years.")
        return finalize_assessment(out, norm_events, sec_map, splits, today)
    dates, amounts = [dt for dt, _ in norm_events], [amt for _, amt in norm_events]
    gaps = [
        (nxt - cur).days
        for cur, nxt in zip(dates, dates[1:], strict=False)
        if (nxt - cur).days > SAME_CYCLE_GAP_DAYS
    ]
    if not gaps:
        _apply_single_payment(out, dates[-1], amounts[-1], ttm)
        return finalize_assessment(out, norm_events, sec_map, splits, today)
    per_year, label = detect_schedule(gaps)
    out.update(frequency=label, per_year=per_year)
    series = _filter_minor_series(out, dates, amounts, per_year, label)
    if per_year <= 2:
        _assess_low_frequency(out, series, today)
    else:
        _assess_high_frequency(out, series, today)
    return finalize_assessment(out, norm_events, sec_map, splits, today)


def dividend_yield(annual_dps: float | None, price: float | None) -> float | None:
    """Return annualized dividend yield ``annual_dps / price`` for valid inputs.

    Args:
        annual_dps: Indicated or trailing annual dividend per share (must be >= 0).
        price: Share price (must be > 0).

    Returns:
        Decimal yield fraction, or None when either input is missing or out of bounds.
    """
    if not is_number(annual_dps) or not is_number(price):
        return None
    if price <= 0 or annual_dps < 0:
        return None
    return float(annual_dps) / float(price)


__all__ = [
    "CHECK_GAP",
    "EARLY_SHARE",
    "FALL_BACK",
    "FREQUENCIES",
    "LATE_DAYS",
    "MINOR_SHARE",
    "RECENT_GAPS",
    "SEC_MAX_AGE_DAYS",
    "SOURCE",
    "SPECIALS_SHOWN_DAYS",
    "SPECIAL_MULTIPLE",
    "VARIABLE_CHANGES",
    "YEAR_DAYS",
    "assess_dividends",
    "dividend_yield",
    "sec_dividend_facts",
]
