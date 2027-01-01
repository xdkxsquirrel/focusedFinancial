"""Unit tests for Big Five growth table, ROIC series, and Section 14 research prompts."""

from __future__ import annotations

from typing import Any

import pytest

from focused_financial.engine.metrics import growth_table, research_prompts, roic_series


def _year_row(fy: int, **overrides: float) -> dict[str, Any]:
    """Build a synthetic newest-first annual_history row with optional field overrides."""
    base: dict[str, float] = {
        "revenue": 1000.0,
        "ebit": 200.0,
        "pretax": 190.0,
        "tax": 38.0,
        "net_income": 152.0,
        "eps": 2.0,
        "cfo": 220.0,
        "capex": 40.0,
        "equity": 800.0,
        "debt": 200.0,
        "cash": 100.0,
        "shares": 100.0,
        "goodwill": 50.0,
        "receivables": 100.0,
        "inventory": 80.0,
        "dividends": 30.0,
        "buybacks": 20.0,
    }
    base.update(overrides)
    return {
        "fiscal_year": fy,
        "revenue": base["revenue"],
        "ebit": base["ebit"],
        "operating_income": base["ebit"],
        "pretax_income": base["pretax"],
        "income_tax": base["tax"],
        "net_income": base["net_income"],
        "interest_expense": 10.0,
        "eps_diluted": base["eps"],
        "operating_cashflow": base["cfo"],
        "capex": base["capex"],
        "free_cashflow": base["cfo"] - base["capex"],
        "equity": base["equity"],
        "bvps": base["equity"] / base["shares"],
        "total_assets": 1500.0,
        "total_debt": base["debt"],
        "long_term_debt": base["debt"],
        "cash": base["cash"],
        "diluted_shares": base["shares"],
        "goodwill": base["goodwill"],
        "receivables": base["receivables"],
        "inventory": base["inventory"],
        "dividends_paid": base["dividends"],
        "buybacks": base["buybacks"],
        "roe": base["net_income"] / base["equity"] if base["equity"] > 0 else None,
    }


def test_growth_table_cagrs_nonpositive_endpoints_and_insufficient_history() -> None:
    """Verify Big Five CAGRs flag >=10% meets, n/m non-positive values, and missing spans."""
    rows = [
        _year_row(2025, revenue=1331.0, eps=3.0, cfo=200.0, capex=250.0),
        _year_row(2024, revenue=1210.0, eps=2.5, cfo=200.0, capex=50.0),
        _year_row(2022, revenue=1000.0, eps=2.0, cfo=180.0, capex=40.0),
    ]
    table = {entry["key"]: {c["years"]: c for c in entry["cells"]} for entry in growth_table(rows)}

    # 3-year revenue CAGR from 1000 -> 1331 = exactly 10.0% -> meets=True.
    assert table["revenue"][3]["value"] == pytest.approx(0.10)
    assert table["revenue"][3]["meets"] is True
    assert table["revenue"][10]["value"] is None
    assert table["revenue"][10]["note"] == "insufficient history"
    assert table["free_cashflow"][1]["value"] is None
    assert table["free_cashflow"][1]["note"].startswith("n/m:")


def test_roic_series_average_invested_capital_and_tax_rate_fallback() -> None:
    """Verify ROIC uses average invested capital, clamps bad tax rates to 25%, handles IC<=0."""
    rows = [
        # Tax rate 80% (>50%) -> 25% fallback; NOPAT=150; IC=1000; avg IC=(1000+800)/2=900.
        _year_row(2025, ebit=200.0, pretax=100.0, tax=80.0, equity=900.0, debt=200.0, cash=100.0),
        # Valid 20% tax rate -> NOPAT=160; closing IC=800 -> ROIC=20%.
        _year_row(2024, ebit=200.0, pretax=200.0, tax=40.0, equity=800.0, debt=100.0, cash=100.0),
        # Negative invested capital (cash > debt + equity) -> roic=None with n/m note.
        _year_row(2023, ebit=100.0, equity=100.0, debt=0.0, cash=500.0),
    ]
    series = roic_series(rows)
    assert series[0]["tax_rate"] == pytest.approx(0.25)
    assert series[0]["roic"] == pytest.approx(150.0 / 900.0)
    assert series[0]["meets"] is True
    assert series[1]["tax_rate"] == pytest.approx(0.20)
    assert series[2]["roic"] is None and "invested capital <= 0" in series[2]["note"]


def test_research_prompts_flags_every_section_14_red_flag() -> None:
    """Verify Town debt, coverage, dilution, SBC, goodwill, accruals, WC, capex, and payouts."""
    rows = [
        _year_row(
            2025,
            revenue=1100.0,
            ebit=50.0,
            net_income=200.0,
            cfo=120.0,
            capex=90.0,
            equity=1000.0,
            debt=400.0,
            shares=115.0,
            goodwill=700.0,
            receivables=200.0,
            inventory=180.0,
            dividends=60.0,
            buybacks=40.0,
        ),
        _year_row(
            2024, revenue=1080.0, ebit=150.0, cfo=120.0, capex=80.0, dividends=60.0, buybacks=40.0
        ),
        _year_row(
            2023, revenue=1050.0, ebit=160.0, cfo=120.0, capex=80.0, dividends=60.0, buybacks=40.0
        ),
        _year_row(
            2022,
            revenue=1000.0,
            ebit=180.0,
            net_income=100.0,
            cfo=120.0,
            capex=40.0,
            debt=250.0,
            receivables=100.0,
            inventory=80.0,
        ),
        _year_row(2020, shares=100.0),
    ]
    prompts = {
        p["id"]: p
        for p in research_prompts(
            rows,
            ttm={"operating_income": 50.0, "interest_expense": 10.0},
            gate_debt={"long_term": 400.0},
            gate_fcf={"sbc": {"ttm": 30.0}, "cfo": {"ttm": 120.0}},
        )
    }

    for flag_id in (
        "town_debt",
        "interest_coverage",
        "share_count",
        "sbc",
        "goodwill",
        "accruals",
        "receivables",
        "inventory",
        "debt_funded_distributions",
        "capex_intensity",
        "margins",
    ):
        assert prompts[flag_id]["status"] == "investigate", f"Expected {flag_id} to be investigate"
    assert prompts["profit_streak"]["status"] == "ok"
