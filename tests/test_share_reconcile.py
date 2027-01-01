"""Unit tests for no-debt corroboration, share reconciliation, and valuation bundle builder."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from focused_financial.engine.cashflow_models import AnnualCashFlow, CashFlowResult, FlowLine
from focused_financial.engine.debt_models import DebtResult
from focused_financial.engine.governance_cover import ShareClass
from focused_financial.engine.market import MarketSnapshot
from focused_financial.engine.models import CompanyKind
from focused_financial.engine.share_reconcile import (
    ShareBasis,
    ShareReconcileInput,
    ValuationInput,
    build_valuation_bundle,
    corroborate_no_debt,
    price_below_per_share,
    reconcile_share_count,
)
from focused_financial.engine.xbrl import CompanyFacts, TTMWindow


def _empty_facts(interest_val: float | None = None) -> CompanyFacts:
    """Build a minimal CompanyFacts payload with optional annual InterestExpense."""
    us_gaap: dict[str, Any] = {}
    if interest_val is not None:
        us_gaap["InterestExpense"] = {
            "units": {
                "USD": [
                    {
                        "start": "2025-01-01",
                        "end": "2025-12-31",
                        "val": interest_val,
                        "form": "10-K",
                        "filed": "2026-02-20",
                        "fy": 2025,
                        "fp": "FY",
                    }
                ]
            }
        }
    return CompanyFacts({"facts": {"us-gaap": us_gaap}})


def _sample_cf(
    *,
    cfo: float = 4_800_000_000.0,
    fcf: float = 4_000_000_000.0,
    sbc: float | None = 400_000_000.0,
    annual: tuple[AnnualCashFlow, ...] = (),
) -> CashFlowResult:
    """Build a frozen CashFlowResult for offline tests."""
    win = TTMWindow(
        fy_start=date(2025, 1, 1),
        fy_end=date(2025, 12, 31),
        is_fy_only=True,
    )
    cfo_line = FlowLine("CFO", "us-gaap:CFO", cfo, None, None, cfo)
    sbc_line = FlowLine("SBC", "us-gaap:SBC", sbc, None, None, sbc) if sbc is not None else None
    return CashFlowResult(
        fcf=fcf,
        cfo=cfo_line,
        capex_total=cfo - fcf,
        capex_lines=(),
        sbc=sbc_line,
        window=win,
        source="10-K R6",
        annual=annual,
    )


def test_corroborate_no_debt_flags_material_interest_and_confirms_debt_free() -> None:
    """Verify material interest adds a blocker while immaterial interest adds a warning."""
    zero_debt = DebtResult(
        total=0.0,
        long_term=0.0,
        as_of=date(2025, 12, 31),
        source="10-K R3",
        no_debt_found=True,
    )
    cf = _sample_cf(cfo=200_000_000.0, fcf=150_000_000.0)

    # $12M interest exceeds max($5M, 1% * $200M = $2M) -> blocker keeps gate UNVERIFIED.
    blocked = corroborate_no_debt(zero_debt, _empty_facts(), {"interest_expense": 12_000_000.0}, cf)
    assert len(blocked.blockers) == 1
    assert "$12.0M" in blocked.blockers[0]
    assert blocked.warnings == ()

    # Fallback to annual XBRL interest below $5M threshold -> confirmed debt-free warning.
    confirmed = corroborate_no_debt(zero_debt, _empty_facts(interest_val=1_500_000.0), {}, cf)
    assert confirmed.blockers == ()
    assert len(confirmed.warnings) == 1
    assert "debt-free" in confirmed.warnings[0]

    # When debt was already found (no_debt_found=False), DebtResult returns untouched.
    has_debt = DebtResult(total=100.0, long_term=100.0, as_of=date(2025, 12, 31), source="R3")
    assert corroborate_no_debt(has_debt, _empty_facts(99_000_000.0), {}, cf) == has_debt


def _cls(label: str, shares: float) -> ShareClass:
    """Construct a ShareClass fixture record for share-count reconciliation tests."""
    return ShareClass(
        label=label,
        shares=shares,
        letter=None,
        is_non_voting=False,
        raw_member=label.replace(" ", ""),
    )


def test_price_below_per_share_and_reconcile_share_count_cases() -> None:
    """Verify 1,000x XBRL fix, split restatement, irreconcilable uncertainty, and override."""
    assert price_below_per_share(50.0, 60.0, 5.0) is True
    assert price_below_per_share(50.0, 4.0, 55.0) is True
    assert price_below_per_share(50.0, 4.0, 5.0) is False
    assert price_below_per_share(None, 60.0, 55.0) is False

    # 1. Manual override wins cleanly with uncertain=False.
    manual = reconcile_share_count(
        ShareReconcileInput(ttm={"diluted_shares": 100.0}, manual_override=250_000_000.0)
    )
    assert manual == ShareBasis(250_000_000.0, "entered manually", False, ())

    # 2. 1,000x XBRL tagging error on diluted shares (711 vs 711,000) repaired via NI/EPS anchor.
    repaired = reconcile_share_count(
        ShareReconcileInput(
            ttm={"diluted_shares": 711.0, "net_income": 7_110_000.0, "eps_diluted": 10.0},
            share_classes=(_cls("Common", 711_000.0),),
        )
    )
    assert repaired.uncertain is False
    assert repaired.shares == pytest.approx(711_000.0)
    assert any("mis-scaled" in note for note in repaired.notes)

    # 3. Stock split restates pre-split cover count onto post-split diluted basis.
    split_fixed = reconcile_share_count(
        ShareReconcileInput(
            ttm={"diluted_shares": 250_000_000.0},
            share_classes=(_cls("Common", 10_000_000.0),),
            splits=((date(2026, 3, 1), 25.0),),
        )
    )
    assert split_fixed.uncertain is False
    assert split_fixed.shares == pytest.approx(250_000_000.0)

    # 4. Irreconcilable cover vs diluted without split/scale/market explanation -> uncertain=True.
    uncertain = reconcile_share_count(
        ShareReconcileInput(
            ttm={"diluted_shares": 500_000_000.0},
            share_classes=(_cls("Common", 100_000_000.0),),
        )
    )
    assert uncertain.uncertain is True
    assert uncertain.shares == pytest.approx(100_000_000.0)

    # 5. Market-implied shares resolves multi-class economic weight differences.
    market_basis = reconcile_share_count(
        ShareReconcileInput(
            ttm={"diluted_shares": 100_000_000.0},
            share_classes=(_cls("Class A", 80_000_000.0), _cls("Class B", 20_000_000.0)),
            market=MarketSnapshot(ticker="ACME", price=100.0, market_cap=10_200_000_000.0),
        )
    )
    assert market_basis.uncertain is False
    assert market_basis.shares == pytest.approx(102_000_000.0)


def test_build_valuation_bundle_ordinary_cyclicality_town_and_manual_overrides() -> None:
    """Verify FCFE valuation, cyclicality warning, Town/Reverse DCF, and manual overrides."""
    annual = [
        {
            "fiscal_year": 2025,
            "period_end": "2025-12-31",
            "diluted_shares": 100e6,
            "fcf_after_sbc": 2.0e9,
            "eps_diluted": 10.0,
        },
        {
            "fiscal_year": 2024,
            "period_end": "2024-12-31",
            "diluted_shares": 100e6,
            "fcf_after_sbc": 2.0e9,
            "eps_diluted": 9.0,
        },
        {
            "fiscal_year": 2023,
            "period_end": "2023-12-31",
            "diluted_shares": 100e6,
            "fcf_after_sbc": 2.0e9,
            "eps_diluted": 8.0,
        },
    ]
    big5 = [
        {"key": "revenue", "cells": [{"years": 10, "value": 0.12}, {"years": 5, "value": 0.10}]},
        {"key": "equity", "cells": [{"years": 10, "value": 0.11}, {"years": 5, "value": 0.11}]},
    ]
    monthly = (("2025-12-31", 180.0), ("2024-12-31", 150.0), ("2023-12-31", 120.0))
    market = MarketSnapshot(ticker="ACME", price=180.0, beta=1.0, monthly_prices=monthly)

    # TTM (FCF - SBC) = $3.6B / 100M = $36/sh vs 3-yr avg $20/sh (+80% > 25% gap -> warning!).
    val = build_valuation_bundle(
        ValuationInput(
            annual=annual,
            big_five=big5,
            cf=_sample_cf(cfo=4.8e9, fcf=4.0e9, sbc=0.4e9),
            ttm={"net_income": 1.2e9},
            share_basis=ShareBasis(100e6, "cover", False),
            market=market,
            price=180.0,
            kind=CompanyKind.ORDINARY,
        )
    )
    assert val["model"] == "fcfe"
    assert val["cf0_computed"] == pytest.approx(36.0)
    assert val["cf0_three_year_average"] == pytest.approx(20.0)
    assert any("diverges +80%" in note for note in val["notes"])
    assert val["base_value"] is not None and val["base_value"] > 0
    assert val["mos_price"] is not None
    assert val["payback_years"] is not None
    assert val["reverse_dcf_growth"] is not None
    assert val["town"]["applicable"] is True
    assert val["town"]["sticker"] > 0

    # Manual policy and scenario override take precedence.
    override_val = build_valuation_bundle(
        ValuationInput(
            annual=annual,
            big_five=big5,
            cf=_sample_cf(cfo=4.8e9, fcf=4.0e9, sbc=0.4e9),
            ttm={"net_income": 1.2e9},
            share_basis=ShareBasis(100e6, "cover", False),
            market=market,
            manual={
                "policy": "dcf_50",
                "entered_at": "2026-06-01",
                "scenarios": {
                    "bear": {"cf0": 16.0, "g1": 0.04, "g2": 0.03, "tg": 0.02, "rate": 0.11},
                    "base": {"cf0": 20.0, "g1": 0.06, "g2": 0.04, "tg": 0.025, "rate": 0.10},
                    "bull": {"cf0": 22.0, "g1": 0.08, "g2": 0.05, "tg": 0.03, "rate": 0.09},
                },
            },
            price=180.0,
        )
    )
    assert override_val["policy"] == "dcf_50"
    assert override_val["mos_price"] == pytest.approx(
        int(override_val["base_value"] * 0.50 * 100) / 100.0
    )


def test_build_valuation_bundle_reit_ddm_excludes_town_and_payback() -> None:
    """Verify REIT/Bank analyses use DDM with 5% growth cap, 9% rate floor, and no Town."""
    val = build_valuation_bundle(
        ValuationInput(
            annual=[{"fiscal_year": 2025, "dps": 3.0}],
            big_five=[{"key": "revenue", "cells": [{"years": 5, "value": 0.12}]}],
            cf=None,
            ttm={"dividend_annualized": 3.20, "dividend_quarter_end": "2026-03-31"},
            share_basis=ShareBasis(500e6, "cover", False),
            market=MarketSnapshot(ticker="O", price=55.0, beta=0.6),
            price=55.0,
            kind=CompanyKind.REIT,
        )
    )
    assert val["model"] == "ddm"
    assert val["cf0_computed"] == pytest.approx(3.20)
    assert val["scenarios_input"]["base"]["g1"] <= 0.05
    assert val["scenarios_input"]["base"]["rate"] >= 0.09
    assert val["town"]["applicable"] is False
    assert val["payback_years"] is None
    assert val["base_value"] is not None and val["base_value"] > 0
