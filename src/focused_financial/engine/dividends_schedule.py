"""Dividend payout cadence, special/minor filtering, variable-payer, and hole detectors."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from statistics import median
from typing import Any

from focused_financial.engine.util import is_number, parse_date

SOURCE: str = "Yahoo Finance dividend history (split-adjusted)"

# Upper gap bounds (days) mapping median payment spacing to (payments/year, label).
FREQUENCIES: tuple[tuple[int, int, str], ...] = (
    (45, 12, "monthly"),
    (130, 4, "quarterly"),
    (250, 2, "semiannual"),
    (500, 1, "annual"),
)
RECENT_GAPS: int = 6  # Read cadence from recent gaps so schedule changes appear within a year.
SPECIAL_MULTIPLE: float = 1.5  # Payment >= 1.5x regular (that does not persist) is a special.
FALL_BACK: float = 1.15  # Later payment <= 1.15x old regular shows an earlier jump reverted.
MINOR_SHARE: float = 0.25  # Tiny payment (< 25% of typical) beside another is an artifact.
EARLY_SHARE: float = 0.65  # Different-sized payout < 65% into the usual gap is an extra.
VARIABLE_CHANGES: int = 3  # >= 3 up-and-down >10% moves in recent payouts marks a variable payer.
LATE_DAYS: int = 60  # Payment overdue by > 60 days past usual cadence signals suspension.
SPECIALS_SHOWN_DAYS: int = 730  # Omit specials older than 2 years whose prior context is missing.
YEAR_DAYS: int = 335  # Trailing year span (< 365d) so drifting ex-dates are counted only once.
CHECK_GAP: float = 0.30  # Flag Yahoo vs 10-K fiscal-year DPS discrepancies exceeding 30%.
SEC_MAX_AGE_DAYS: int = 550  # 10-K fiscal year older than ~18 months is too stale for fallback.

# Supporting schedule/comparison tolerances with explicit rationales.
HISTORY_LOOKBACK_DAYS: int = 3 * 365 + 30  # Retain 3 years plus 1-month buffer for cadence context.
TTM_LOOKBACK_DAYS: int = 365  # Standard 365-day trailing-twelve-month sum window.
SAME_CYCLE_GAP_DAYS: int = 7  # Ignore <= 7-day gaps from adjacent artifacts in median spacing.
ADJACENT_MINOR_SHARE: float = 0.50  # Neighbor within 50% of usual gap marks minor adjacent noise.
EARLY_MINOR_SHARE: float = 0.75  # Newest small payment < 75% into usual gap is minor, not a cut.
NEW_LEVEL_LOW_RATIO: float = 0.67  # Follow-on >= 67% of elevated payout supports confirmed raise.
NEW_LEVEL_HIGH_RATIO: float = 1.50  # Follow-on <= 150% of elevated payout supports confirmed raise.
NEW_LEVEL_LOOKAHEAD: int = 4  # Check 4 follow-on payouts so alternating specials are not raises.
MOVE_THRESHOLD: float = 0.10  # Ignore <= 10% moves when testing variable or off-schedule payouts.
MOVE_EPSILON: float = 1e-9  # Floating-point tolerance on the 10% move threshold.
VARIABLE_WINDOW: int = 8  # Inspect up to the last 8 regular payments for variable-payer behavior.
HOLE_MIN_RATIO: float = 1.6  # Gap > 1.6x usual cadence indicates a missing payment or pause.
HOLE_PRIOR_MAX_RATIO: float = 1.4  # Prior gap <= 1.4x confirms the cadence already applied.
LOW_FREQ_RECENT_GAPS: int = 4  # Recent gaps considered for semiannual/annual overdue allowance.
QUARTERLY_CHECK_GAP: float = 0.15  # 15% tolerance when 10-K XBRL tags single-payment DPS.
MAX_LISTED_SPECIALS: int = 3  # Cap summary-note special dividend listings to keep notes readable.
DPS_DECIMALS: int = 4  # Round per-share dividend outputs to 4 decimal places.


def normalize_events(
    events: Sequence[tuple[str, float]],
    today: date,
) -> tuple[list[tuple[date, float]], float]:
    """Merge positive same-day payments within 3 years and compute trailing 12-month total.

    Args:
        events: Raw ``(ex_date_iso, amount_per_share)`` dividend entries.
        today: Reference valuation/assessment date.

    Returns:
        Tuple of ``(sorted_events, ttm_total)`` with ``ttm_total`` rounded to 4 decimals.
    """
    merged: dict[date, float] = {}
    for raw_date, amount in events:
        parsed = parse_date(raw_date)
        if parsed is not None and is_number(amount) and amount > 0:
            merged[parsed] = merged.get(parsed, 0.0) + float(amount)
    horizon = today - timedelta(days=HISTORY_LOOKBACK_DAYS)
    kept = sorted((dt, amt) for dt, amt in merged.items() if dt >= horizon)
    year_ago = today - timedelta(days=TTM_LOOKBACK_DAYS)
    ttm = round(sum(amt for dt, amt in kept if dt > year_ago), DPS_DECIMALS)
    return kept, ttm


def detect_frequency(days: Sequence[int]) -> tuple[int, str]:
    """Map median day spacing between payments to ``(per_year, label)``."""
    gap = median(days)
    for limit, per_year, label in FREQUENCIES:
        if gap <= limit:
            return per_year, label
    return 1, "annual"


def detect_schedule(gaps: Sequence[int]) -> tuple[int, str]:
    """Infer payment cadence from recent gaps, using an even count to handle asymmetric dates.

    An even slice prevents unevenly spaced semiannual payers (e.g., May and September)
    from being misread as quarterly while remaining robust to a single hole or extra payout.
    """
    recent = list(gaps[-RECENT_GAPS:])
    if len(recent) > 1 and len(recent) % 2 == 1:
        recent = recent[1:]
    return detect_frequency(recent)


def find_minor_payments(
    dates: Sequence[date],
    amounts: Sequence[float],
    gap_days: float,
) -> list[bool]:
    """Flag tiny adjacent payments (artifacts/odd distributions) that distort the regular rate.

    Args:
        dates: Sorted ex-dividend dates.
        amounts: Positive dividend amounts aligned with ``dates``.
        gap_days: Expected calendar days between regular payments.

    Returns:
        Boolean mask where True marks a minor payment to exclude from the rate.
    """
    typical = median(amounts)
    last_idx = len(dates) - 1
    flags: list[bool] = []
    for idx, (dt, amount) in enumerate(zip(dates, amounts, strict=False)):
        neighbors = [
            abs((dates[other] - dt).days) for other in (idx - 1, idx + 1) if 0 <= other <= last_idx
        ]
        # Newest payment has no successor: treat a tiny early payout as minor, not a 75% cut.
        early_last = (
            idx == last_idx
            and idx > 0
            and (dt - dates[idx - 1]).days < EARLY_MINOR_SHARE * gap_days
        )
        near_neighbor = any(dist < ADJACENT_MINOR_SHARE * gap_days for dist in neighbors)
        flags.append(amount < MINOR_SHARE * typical and (near_neighbor or early_last))
    return flags


def _confirms_new_level(
    amount: float,
    regular_amount: float,
    later: Sequence[float],
) -> bool:
    """Return True when follow-on payments confirm a raised regular dividend level."""
    if not later:
        return False
    within_band = NEW_LEVEL_LOW_RATIO * amount <= later[0] <= NEW_LEVEL_HIGH_RATIO * amount
    return within_band and all(val > FALL_BACK * regular_amount for val in later)


def find_special_payments(
    dates: Sequence[date],
    amounts: Sequence[float],
    gap_days: float,
) -> list[bool]:
    """Flag one-off special dividends and early off-schedule extras without masking raises.

    Args:
        dates: Sorted non-minor ex-dividend dates.
        amounts: Positive non-minor dividend amounts aligned with ``dates``.
        gap_days: Expected calendar days between regular payments.

    Returns:
        Boolean mask where True marks a special or off-schedule extra payment.
    """
    flags: list[bool] = []
    regular_amt: float | None = None
    regular_dt: date | None = None
    for idx, amount in enumerate(amounts):
        later = amounts[idx + 1 : idx + 1 + NEW_LEVEL_LOOKAHEAD]
        if regular_amt is None or regular_dt is None:
            special = bool(later) and amount >= SPECIAL_MULTIPLE * later[0]
        else:
            off_schedule = (dates[idx] - regular_dt).days < EARLY_SHARE * gap_days and abs(
                amount / regular_amt - 1.0
            ) > MOVE_THRESHOLD
            raised = _confirms_new_level(amount, regular_amt, later)
            special = off_schedule or (amount >= SPECIAL_MULTIPLE * regular_amt and not raised)
        flags.append(special)
        if not special:
            regular_amt, regular_dt = amount, dates[idx]
    return flags


def is_variable_payer(amounts: Sequence[float]) -> bool:
    """Return True when recent regular payments fluctuate both up and down by > 10%.

    A steady grower (raises only) is not variable, nor is a single cut on the newest payment
    (which represents a new lower regular rate).
    """
    recent = list(amounts[-VARIABLE_WINDOW:])
    if len(recent) >= 2 and recent[-1] < recent[-2] * (1.0 - MOVE_THRESHOLD):
        recent = recent[:-1]
    moves = [
        nxt / cur - 1.0
        for cur, nxt in zip(recent, recent[1:], strict=False)
        if cur > 0 and abs(nxt / cur - 1.0) > MOVE_THRESHOLD + MOVE_EPSILON
    ]
    return (
        len(moves) >= VARIABLE_CHANGES
        and any(move > 0 for move in moves)
        and any(move < 0 for move in moves)
    )


def year_payments_up_to(
    dates: Sequence[date],
    amounts: Sequence[float],
    last: date,
) -> tuple[float, int]:
    """Return ``(total_paid, payment_count)`` in the ``YEAR_DAYS`` window ending on ``last``."""
    start = last - timedelta(days=YEAR_DAYS)
    paid = [amt for dt, amt in zip(dates, amounts, strict=False) if start < dt <= last]
    return sum(paid), len(paid)


def find_schedule_holes(
    kept_dates: Sequence[date],
    gap_days: float,
) -> list[dict[str, Any]]:
    """Record interior gaps that exceed the established payout schedule.

    Only records holes where payments exist on both sides and the preceding gap already
    followed the current schedule, avoiding false holes across a cadence change.
    """
    holes: list[dict[str, Any]] = []
    for idx in range(1, len(kept_dates)):
        days = (kept_dates[idx] - kept_dates[idx - 1]).days
        before = (kept_dates[idx - 1] - kept_dates[idx - 2]).days if idx >= 2 else None
        if (
            days > HOLE_MIN_RATIO * gap_days
            and before is not None
            and before <= HOLE_PRIOR_MAX_RATIO * gap_days
        ):
            holes.append(
                {
                    "from": kept_dates[idx - 1].isoformat(),
                    "to": kept_dates[idx].isoformat(),
                    "payments": round(days / gap_days) - 1,
                }
            )
    return holes
