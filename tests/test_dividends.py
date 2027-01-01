"""Offline unit tests for smart annual dividend assessment and 10-K cross-checks."""

from __future__ import annotations

import math
from datetime import date

import pytest

from focused_financial.engine.dividends import (
    CHECK_GAP,
    EARLY_SHARE,
    FALL_BACK,
    FREQUENCIES,
    LATE_DAYS,
    MINOR_SHARE,
    RECENT_GAPS,
    SEC_MAX_AGE_DAYS,
    SPECIAL_MULTIPLE,
    VARIABLE_CHANGES,
    YEAR_DAYS,
    assess_dividends,
    dividend_yield,
    sec_dividend_facts,
)

TODAY = date(2026, 6, 15)


def test_exported_policy_constants() -> None:
    """Verify required dividend schedule constants are exported with expected values."""
    assert FREQUENCIES == (
        (45, 12, "monthly"),
        (130, 4, "quarterly"),
        (250, 2, "semiannual"),
        (500, 1, "annual"),
    )
    assert RECENT_GAPS == 6
    assert SPECIAL_MULTIPLE == 1.5
    assert FALL_BACK == 1.15
    assert MINOR_SHARE == 0.25
    assert EARLY_SHARE == 0.65
    assert VARIABLE_CHANGES == 3
    assert LATE_DAYS == 60
    assert YEAR_DAYS == 335
    assert CHECK_GAP == 0.30
    assert SEC_MAX_AGE_DAYS == 550


def test_monthly_and_quarterly_regular_rates_and_raises() -> None:
    """Monthly and quarterly payers annualize the latest regular payout, capturing raises."""
    monthly = [
        ("2026-01-15", 0.25),
        ("2026-02-15", 0.25),
        ("2026-03-15", 0.25),
        ("2026-04-15", 0.25),
        ("2026-05-15", 0.27),
        ("2026-06-15", 0.27),
    ]
    res_m = assess_dividends(monthly, TODAY)
    assert res_m["frequency"] == "monthly"
    assert res_m["per_year"] == 12
    assert res_m["annual"] == pytest.approx(3.24)
    assert res_m["basis"] == "latest payment \u00d7 12"
    assert res_m["latest"] == {"date": "2026-06-15", "amount": 0.27}

    # A large (>= 1.5x) raise confirmed by subsequent payments establishes a new regular level.
    confirmed_raise = [
        ("2025-03-15", 0.50),
        ("2025-06-15", 0.50),
        ("2025-09-15", 0.50),
        ("2025-12-15", 0.85),
        ("2026-03-15", 0.85),
        ("2026-06-01", 0.85),
    ]
    res_q = assess_dividends(confirmed_raise, TODAY)
    assert res_q["frequency"] == "quarterly"
    assert res_q["per_year"] == 4
    assert res_q["annual"] == pytest.approx(3.40)
    assert res_q["specials"] == []


def test_special_dividends_excluded_including_unconfirmed_and_early_extras() -> None:
    """Reverting specials, unconfirmed latest jumps, and early extras do not inflate annual DPS."""
    with_reverting_special = [
        ("2025-03-15", 0.50),
        ("2025-06-15", 0.50),
        ("2025-09-15", 1.50),
        ("2025-12-15", 0.50),
        ("2026-03-15", 0.50),
        ("2026-06-01", 0.50),
    ]
    res = assess_dividends(with_reverting_special, TODAY)
    assert res["annual"] == pytest.approx(2.00)
    assert res["specials"] == [{"date": "2025-09-15", "amount": 1.50}]
    assert any("Special dividends left out" in note for note in res["notes"])

    # Unconfirmed >= 1.5x jump on the newest payment stays excluded until confirmed.
    unconfirmed = [
        ("2025-06-15", 0.50),
        ("2025-09-15", 0.50),
        ("2025-12-15", 0.50),
        ("2026-03-15", 0.50),
        ("2026-06-01", 0.75),
    ]
    res_unconfirmed = assess_dividends(unconfirmed, TODAY)
    assert res_unconfirmed["annual"] == pytest.approx(2.00)
    assert res_unconfirmed["specials"] == [{"date": "2026-06-01", "amount": 0.75}]

    # Early off-schedule extra paid well before next quarterly due date is excluded even if smaller.
    early_extra = [
        ("2025-06-15", 0.50),
        ("2025-09-15", 0.50),
        ("2025-12-15", 0.50),
        ("2026-01-10", 0.30),
        ("2026-03-15", 0.50),
        ("2026-06-01", 0.50),
    ]
    res_early = assess_dividends(early_extra, TODAY)
    assert res_early["annual"] == pytest.approx(2.00)
    assert res_early["specials"] == [{"date": "2026-01-10", "amount": 0.30}]

    # Alternating specials every other quarter must not be mistaken for a confirmed raise.
    alternating = [
        ("2024-12-15", 0.50),
        ("2025-03-15", 1.00),
        ("2025-06-15", 0.50),
        ("2025-09-15", 1.00),
        ("2025-12-15", 0.50),
        ("2026-03-15", 1.00),
        ("2026-06-01", 0.50),
    ]
    res_alt = assess_dividends(alternating, TODAY)
    assert res_alt["annual"] == pytest.approx(2.00)
    assert len(res_alt["specials"]) == 3


def test_minor_adjacent_artifacts_and_newest_early_minor_filtered() -> None:
    """Tiny adjacent artifacts and tiny early newest payouts are stripped from the rate."""
    adjacent = [
        ("2025-06-15", 0.50),
        ("2025-09-15", 0.50),
        ("2025-12-15", 0.50),
        ("2026-03-15", 0.50),
        ("2026-06-01", 0.50),
        ("2026-06-04", 0.02),
    ]
    res = assess_dividends(adjacent, TODAY)
    assert res["annual"] == pytest.approx(2.00)
    assert any("Small payments next to another" in note for note in res["notes"])

    # Tiny newest payout arriving < 75% into quarterly cycle is filtered rather than a 96% cut.
    early_tiny = [
        ("2025-06-15", 0.50),
        ("2025-09-15", 0.50),
        ("2025-12-15", 0.50),
        ("2026-03-15", 0.50),
        ("2026-05-01", 0.02),
    ]
    res_early_tiny = assess_dividends(early_tiny, TODAY)
    assert res_early_tiny["annual"] == pytest.approx(2.00)
    assert res_early_tiny["latest"] == {"date": "2026-03-15", "amount": 0.50}


def test_semiannual_interim_final_and_annual_payers() -> None:
    """Semiannual payers sum interim+final over YEAR_DAYS even with asymmetric ex-dates."""
    semiannual = [
        ("2024-05-10", 0.40),
        ("2024-09-20", 1.00),
        ("2025-05-12", 0.45),
        ("2025-09-18", 1.15),
        ("2026-05-11", 0.50),
    ]
    res = assess_dividends(semiannual, TODAY)
    assert res["frequency"] == "semiannual"
    assert res["basis"] == "latest year of payments"
    assert res["per_year"] == 2
    assert res["annual"] == pytest.approx(1.65)

    # Semiannual payer past longest recent gap + LATE_DAYS is suspended.
    stale_semi = [
        ("2024-05-10", 0.40),
        ("2024-11-10", 0.80),
        ("2025-05-10", 0.45),
    ]
    res_stale = assess_dividends(stale_semi, date(2026, 6, 15))
    assert res_stale["annual"] == 0.0
    assert res_stale["basis"] == "suspended"


def test_variable_payer_detection_and_late_ttm_behavior() -> None:
    """Variable payers sum trailing year on-time and TTM when late; steady growers stay regular."""
    variable_events = [
        ("2025-03-15", 0.40),
        ("2025-06-15", 0.55),
        ("2025-09-15", 0.35),
        ("2025-12-15", 0.50),
        ("2026-03-15", 0.30),
        ("2026-06-01", 0.42),
    ]
    res = assess_dividends(variable_events, TODAY)
    assert res["basis"] == "latest year of payments (variable dividend)"
    assert res["annual"] == pytest.approx(1.57)

    # Overdue variable payer with positive TTM reports trailing 12 months rather than 0.0.
    late_today = date(2026, 11, 20)
    res_late = assess_dividends(variable_events, late_today)
    assert res_late["basis"] == "trailing 12 months (variable dividend)"
    assert res_late["annual"] == pytest.approx(1.22)

    # A single cut on the newest regular payment is a new lower rate, not a variable payer.
    recent_cut = [
        ("2025-03-15", 0.50),
        ("2025-06-15", 0.50),
        ("2025-09-15", 0.50),
        ("2025-12-15", 0.50),
        ("2026-03-15", 0.50),
        ("2026-06-01", 0.25),
    ]
    res_cut = assess_dividends(recent_cut, TODAY)
    assert res_cut["basis"] == "latest payment \u00d7 4"
    assert res_cut["annual"] == pytest.approx(1.00)


def test_suspended_no_dividends_and_single_payment() -> None:
    """Overdue quarterly payers return 0.0; empty and single-payment histories degrade cleanly."""
    overdue = [
        ("2025-03-15", 0.50),
        ("2025-06-15", 0.50),
        ("2025-09-15", 0.50),
        ("2025-12-15", 0.50),
    ]
    res_susp = assess_dividends(overdue, TODAY)
    assert res_susp["annual"] == 0.0
    assert res_susp["basis"] == "suspended"

    res_none = assess_dividends([], TODAY)
    assert res_none["annual"] == 0.0
    assert res_none["basis"] == "no dividends"
    assert res_none["ttm"] == 0.0

    res_one = assess_dividends([("2026-02-01", 0.75)], TODAY)
    assert res_one["frequency"] == "unknown"
    assert res_one["basis"] == "trailing 12 months"
    assert res_one["annual"] == pytest.approx(0.75)


def test_missing_history_falls_back_to_recent_10k_only() -> None:
    """When have_history=False, recent 10-K fy_dps is used while stale 10-K yields None."""
    recent_sec = {"fy_dps": 2.40, "fy": 2025, "fy_end": "2025-12-31"}
    res_fb = assess_dividends([], TODAY, sec=recent_sec, have_history=False)
    assert res_fb["annual"] == pytest.approx(2.40)
    assert res_fb["basis"] == "10-K, fiscal 2025"
    assert "10-K" in res_fb["source"]

    stale_sec = {"fy_dps": 2.40, "fy": 2024, "fy_end": "2024-06-30"}
    res_stale = assess_dividends([], TODAY, sec=stale_sec, have_history=False)
    assert res_stale["annual"] is None
    assert res_stale["basis"] is None


def test_10k_cross_check_warning_split_skip_and_missing_hole() -> None:
    """Cross-check flags >30% gaps, skips across splits, and reconciles Yahoo holes."""
    events = [
        ("2025-03-15", 0.50),
        ("2025-06-15", 0.50),
        ("2025-09-15", 0.50),
        ("2025-12-15", 0.50),
        ("2026-03-15", 0.50),
        ("2026-06-01", 0.50),
    ]
    sec_match = {"fy_dps": 2.00, "fy": 2025, "fy_end": "2025-12-31"}
    assert assess_dividends(events, TODAY, sec=sec_match)["check"] is None

    # 10-K tagged single-quarter DPS ($0.50) also passes cross-check against $2.00 annual.
    sec_quarter_tag = {"fy_dps": 0.50, "fy": 2025, "fy_end": "2025-12-31"}
    assert assess_dividends(events, TODAY, sec=sec_quarter_tag)["check"] is None

    # > 30% mismatch ($2.00 paid vs $3.20 declared) raises a check warning.
    sec_gap = {"fy_dps": 3.20, "fy": 2025, "fy_end": "2025-12-31"}
    res_warn = assess_dividends(events, TODAY, sec=sec_gap)
    assert res_warn["check"] is not None
    assert "$2.00" in res_warn["check"]
    assert "$3.20" in res_warn["check"]

    # Stock split after fy_end skips the cross-check to avoid post-split vs pre-split noise.
    res_split = assess_dividends(events, TODAY, sec=sec_gap, splits=[("2026-02-01", 2.0)])
    assert res_split["check"] is None

    # Missing Yahoo payment hole with matching latest regular rate notes missing data cleanly.
    with_hole = [
        ("2024-09-15", 0.50),
        ("2024-12-15", 0.50),
        ("2025-03-15", 0.50),
        ("2025-12-15", 0.50),
        ("2026-03-15", 0.50),
        ("2026-06-01", 0.50),
    ]
    res_hole = assess_dividends(with_hole, TODAY, sec=sec_match)
    assert len(res_hole["missing"]) == 1
    assert res_hole["missing"][0]["payments"] == 2
    assert res_hole["check"] is None
    assert any("missing payments, not a pause" in note for note in res_hole["notes"])


def test_sec_dividend_facts_and_dividend_yield() -> None:
    """sec_dividend_facts extracts latest annual DPS; dividend_yield validates bounds."""
    analysis = {
        "annual": [
            {"fiscal_year": 2025, "period_end": "2025-12-31", "dps": None},
            {"fiscal_year": 2024, "period_end": "2024-12-31", "dps": 1.84},
        ]
    }
    assert sec_dividend_facts(analysis) == {
        "fy_dps": 1.84,
        "fy": 2024,
        "fy_end": "2024-12-31",
    }
    assert sec_dividend_facts(None) is None
    assert sec_dividend_facts({"annual": []}) is None
    assert sec_dividend_facts({"annual": [{"fiscal_year": 2025, "dps": None}]}) is None

    assert dividend_yield(2.0, 50.0) == pytest.approx(0.04)
    assert dividend_yield(0.0, 50.0) == 0.0
    assert dividend_yield(-0.5, 50.0) is None
    assert dividend_yield(2.0, 0.0) is None
    assert dividend_yield(2.0, -10.0) is None
    assert dividend_yield(None, 50.0) is None
    assert dividend_yield(math.nan, 50.0) is None
