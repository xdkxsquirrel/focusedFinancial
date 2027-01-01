"""Unit tests for 10-year FCFE DCF, DDM, Town cross-checks, and MOS policy pricing."""

from __future__ import annotations

import pytest

from focused_financial.engine.dcf import (
    cost_of_equity,
    default_scenarios,
    evaluate_scenarios,
    fcfe_value,
    fy_end_pes,
    median_or_none,
    payback_years,
    policy_price,
    representative_high_pe,
    reverse_dcf_growth,
    town_sticker,
)
from focused_financial.engine.errors import ValuationError


def test_fcfe_value_math_and_invalid_rate_errors() -> None:
    """Verify worked 10-year constant-growth DCF identity and ValuationError guards."""
    # Constant growth g = tg = 0.03, rate = 0.10, cf0 = 10 -> Gordon Growth = 10*(1.03)/(0.07).
    res = fcfe_value(10.0, 0.03, 0.03, 0.03, 0.10)
    expected = 10.0 * 1.03 / (0.10 - 0.03)
    assert res["value"] == pytest.approx(expected, rel=1e-9)
    assert len(res["rows"]) == 10
    assert res["pv_explicit"] + res["pv_terminal"] == pytest.approx(res["value"])

    with pytest.raises(ValuationError):
        fcfe_value(10.0, 0.05, 0.05, 0.10, 0.10)
    with pytest.raises(ValuationError):
        fcfe_value(float("nan"), 0.05, 0.05, 0.02, 0.10)
    with pytest.raises(ValuationError):
        fcfe_value(10.0, -1.0, 0.05, 0.02, 0.10)


def test_reverse_dcf_growth_roundtrip_and_out_of_bounds() -> None:
    """Verify reverse_dcf_growth recovers exact constant growth and returns None out of bounds."""
    model_price = float(fcfe_value(5.0, 0.12, 0.12, 0.025, 0.10)["value"])
    implied = reverse_dcf_growth(model_price, 5.0, 0.025, 0.10)
    assert implied == pytest.approx(0.12, abs=1e-6)
    assert reverse_dcf_growth(-10.0, 5.0, 0.025, 0.10) is None
    assert reverse_dcf_growth(1e9, 5.0, 0.025, 0.10) is None


def test_town_sticker_payback_and_high_pe() -> None:
    """Verify Rule #1 Sticker Price, cent-floored MOS, Payback Time, and 80th-pct P/E."""
    # eps0=2, g=15%, 10 yrs, PE=20, MARR=15% -> sticker = 2 * 20 = 40.00; 50% MOS = 20.00.
    st = town_sticker(2.0, 0.15, 20.0)
    assert st["sticker"] == pytest.approx(40.0)
    assert st["mos_price"] == pytest.approx(20.0)

    # Undiscounted payback: $10/yr at 0% growth recoups $75 in year 8.
    assert payback_years(75.0, 10.0, 0.0, 0.0) == 8
    assert payback_years(500.0, 1.0, 0.0, 0.0, cap=30) is None
    assert payback_years(50.0, -1.0, 0.05, 0.05) is None

    # Filters <3x and >100x anomalies; 80th percentile of [10, 15, 20, 25, 30] = 26.0.
    assert representative_high_pe([1.5, 10.0, 15.0, 20.0, 25.0, 30.0, 250.0]) == pytest.approx(26.0)
    assert representative_high_pe([12.0, 15.0]) is None

    pes = fy_end_pes(
        [
            {"period_end": "2025-12-31", "eps_diluted": 5.0},
            {"period_end": "2024-12-31", "eps_diluted": 0.0},
        ],
        [("2025-12-31", 100.0), ("2024-12-31", 80.0)],
    )
    assert pes == [pytest.approx(20.0)]
    assert median_or_none([10.0, None, 30.0, 20.0]) == pytest.approx(20.0)
    assert median_or_none([None]) is None


def test_capm_ddm_scenarios_and_mos_policy_price() -> None:
    """Verify CAPM/DDM floors, Bear/Base/Bull evaluation, warnings, and cent-floored MOS."""
    # Low beta 0.2 clamps to 0.5 -> 4.5% + 0.5*5.5% = 7.25%, floored at 8.0%.
    rate_low, note_low = cost_of_equity(0.2)
    assert rate_low == pytest.approx(0.08)
    assert "floored" in note_low

    # DDM caps growth at 5% and raises cost of equity floor to 9%.
    ddm_scens, _ = default_scenarios(4.0, [("sales", 0.12), ("dps", 0.08)], 0.5, model="ddm")
    assert ddm_scens["base"]["g1"] == pytest.approx(0.05)
    assert ddm_scens["base"]["rate"] == pytest.approx(0.09)
    assert ddm_scens["bear"]["cf0"] == pytest.approx(3.2)

    evaluated = evaluate_scenarios(ddm_scens)
    assert evaluated["bear"]["value"] < evaluated["base"]["value"] < evaluated["bull"]["value"]

    # Non-positive CF0 records error cleanly; high terminal growth emits warning.
    bad_ev = evaluate_scenarios(
        {
            "bear": {"cf0": -1.0, "g1": 0.05, "g2": 0.03, "tg": 0.02, "rate": 0.09},
            "base": {"cf0": 5.0, "g1": 0.20, "g2": 0.10, "tg": 0.05, "rate": 0.10},
            "bull": {},
        }
    )
    assert "error" in bad_ev["bear"] and "error" in bad_ev["bull"]
    assert len(bad_ev["base"]["warnings"]) == 2

    # Policy pricing floors down to the cent ($100.015 * 0.60 = $60.009 -> $60.00).
    mos_dcf, _ = policy_price("dcf_40", 100.015, None)
    assert mos_dcf == pytest.approx(60.00)

    mos_town, _ = policy_price("town_50", 100.0, {"sticker": 80.0, "mos_price": 40.0})
    assert mos_town == pytest.approx(40.0)
    assert policy_price("town_50", 100.0, None)[0] is None
