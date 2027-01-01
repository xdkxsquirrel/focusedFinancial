"""Unit tests for the 0-100 investability ranking scorer and tier comparator."""

from __future__ import annotations

from typing import Any

import pytest

from focused_financial.engine.ranking import (
    COMMODITY_PENALTY,
    MAX_PENALTY,
    MISSING_SCORE,
    PENALTY_FLAGS,
    PILLARS,
    SCORE_VERSION,
    assign_ranks,
    interp,
    ranking_sort_key,
    score_analysis,
    tier_of,
)


def _strong_annual_rows() -> list[dict[str, Any]]:
    """Build 10 newest-first annual rows for a high-ROIC, low-debt compounder."""
    rows: list[dict[str, Any]] = []
    for offset in range(10):
        fy = 2025 - offset
        scale = 0.90**offset
        rows.append(
            {
                "fiscal_year": fy,
                "revenue": 10_000.0 * scale,
                "ebit": 3_000.0 * scale,
                "interest_expense": 50.0,
                "net_income": 2_200.0 * scale,
                "operating_cashflow": 2_600.0 * scale,
                "capex": 260.0 * scale,
                "free_cashflow": 2_340.0 * scale,
                "long_term_debt": 1_000.0,
                "diluted_shares": 100.0 + offset * 2.5,
                "roe": 0.20,
            }
        )
    return rows


def _strong_analysis(**overrides: Any) -> dict[str, Any]:
    """Build a complete high-scoring ordinary-company analysis dict for tests."""
    annual = _strong_annual_rows()
    base: dict[str, Any] = {
        "classification": {"kind": "ordinary"},
        "profile": {"sic": "7372"},
        "decision": {"code": "CANDIDATE"},
        "price": 100.0,
        "annual": annual,
        "roic": [{"fiscal_year": row["fiscal_year"], "roic": 0.26} for row in annual],
        "ttm": {"operating_income": 3_000.0, "interest_expense": 50.0},
        "financial_gate": {
            "status": "PASS",
            "ratio": 0.5,
            "debt": {"total": 1_000.0, "long_term": 1_000.0},
            "fcf": {"cfo": {"ttm": 2_600.0}, "sbc": {"ttm": 40.0}},
        },
        "big_five": [
            {
                "key": key,
                "cells": [
                    {"years": 10, "value": 0.16, "note": None},
                    {"years": 5, "value": 0.15, "note": None},
                    {"years": 3, "value": 0.15, "note": None},
                    {"years": 1, "value": 0.15, "note": None},
                ],
            }
            for key in ("revenue", "eps_diluted", "bvps", "free_cashflow")
        ],
        "valuation": {
            "model": "fcfe",
            "shares_uncertain": False,
            "discount_to_base": 0.45,
            "cf0_computed": 11.0,
            "reverse_dcf_growth": 0.08,
        },
        "research": [],
    }
    base.update(overrides)
    return base


def test_interp_piecewise_linear_clamping_and_missing() -> None:
    """Verify interp clamps both endpoints, interpolates segments, and handles None/NaN."""
    anchors = ((0.05, 0.0), (0.10, 0.5), (0.25, 1.0))
    assert interp(None, anchors) is None
    assert interp(float("nan"), anchors) is None
    assert interp(0.01, anchors) == pytest.approx(0.0)
    assert interp(0.075, anchors) == pytest.approx(0.25)
    assert interp(0.10, anchors) == pytest.approx(0.5)
    assert interp(0.175, anchors) == pytest.approx(0.75)
    assert interp(0.40, anchors) == pytest.approx(1.0)
    # Descending anchors (e.g. debt/FCF headroom).
    assert interp(2.0, ((0.0, 1.0), (4.0, 0.0))) == pytest.approx(0.5)


def test_missing_evidence_scores_0_3_uncertainty_cost() -> None:
    """Verify an empty analysis receives exactly 0.3 * 100 = 30.0 (never neutral 50)."""
    result = score_analysis({"decision": {"code": "DO_NOT_INVEST_YET"}})
    assert result["version"] == SCORE_VERSION
    assert result["tier"] == 3
    assert result["score"] == pytest.approx(100.0 * MISSING_SCORE)
    assert result["missing"] == len(result["components"])
    assert sum(p["max"] for p in result["pillars"].values()) == 100
    assert set(result["pillars"]) == set(PILLARS)


def test_financial_company_uses_roe_and_replacement_gate_pass_credit() -> None:
    """Verify banks substitute ROE for ROIC and receive 0.6 credit on replacement PASS."""
    annual = [{"fiscal_year": 2025 - i, "roe": 0.16, "net_income": 500.0} for i in range(6)]
    scored = score_analysis(
        {
            "classification": {"kind": "bank"},
            "decision": {"code": "WATCH_LIST"},
            "annual": annual,
            "roic": [{"fiscal_year": 2025 - i, "roic": 0.01} for i in range(6)],
            "financial_gate": {"status": "PASS"},
        }
    )
    by_id = {c["id"]: c for c in scored["components"]}
    assert "ROE" in by_id["return_level"]["label"]
    assert by_id["return_level"]["score"] == pytest.approx(1.0)
    assert by_id["return_consistency"]["score"] == pytest.approx(1.0)
    assert by_id["debt_fcf"]["score"] == pytest.approx(0.6)
    assert by_id["debt_fcf"]["points"] == pytest.approx(7.2)


def test_red_flag_cap_and_commodity_penalties_apply_correctly() -> None:
    """Verify -2 per red flag (capped at -10) and -5 for commodity SIC producers."""
    baseline = score_analysis(_strong_analysis())
    assert baseline["score"] > 95.0
    assert baseline["penalty"] == 0.0
    assert baseline["commodity_penalty"] == 0.0

    # 6 triggered flags (5 unique + 1 duplicate) must still cap at MAX_PENALTY (10.0).
    all_flags = [
        {"id": flag_id, "label": flag_id, "status": "investigate"}
        for flag_id in (*PENALTY_FLAGS, "accruals")
    ]
    penalized = score_analysis(
        _strong_analysis(
            profile={"sic": "1311"},
            research=all_flags,
        )
    )
    assert penalized["penalty"] == pytest.approx(MAX_PENALTY)
    assert penalized["commodity"] == "oil and gas production"
    assert penalized["commodity_penalty"] == pytest.approx(COMMODITY_PENALTY)
    assert penalized["score"] == pytest.approx(
        baseline["score"] - MAX_PENALTY - COMMODITY_PENALTY,
        abs=0.1,
    )


def test_uncertain_shares_penalize_all_price_components() -> None:
    """Verify shares_uncertain=True marks all three price components missing (0.3)."""
    scored = score_analysis(
        _strong_analysis(
            valuation={
                "model": "fcfe",
                "shares_uncertain": True,
                "discount_to_base": 0.50,
                "cf0_computed": 15.0,
                "reverse_dcf_growth": 0.05,
            }
        )
    )
    price_parts = [c for c in scored["components"] if c["pillar"] == "price"]
    assert len(price_parts) == 3
    assert all(part["missing"] is True for part in price_parts)
    assert scored["pillars"]["price"]["points"] == pytest.approx(25.0 * MISSING_SCORE)


def test_decision_tier_strictly_outranks_higher_numeric_score() -> None:
    """Verify tier-first sorting prevents high-scoring lower tiers from leaping ahead."""
    assert tier_of("CANDIDATE") == 1
    assert tier_of("WATCH_LIST") == 2
    assert tier_of("DO_NOT_INVEST_YET") == 3
    assert tier_of("DO_NOT_INVEST") == 4
    assert tier_of("UNKNOWN") == 4

    assert ranking_sort_key("CANDIDATE", 55.0) < ranking_sort_key("WATCH_LIST", 98.0)
    assert ranking_sort_key("WATCH_LIST", 40.0) < ranking_sort_key("DO_NOT_INVEST_YET", 99.0)
    assert ranking_sort_key("DO_NOT_INVEST_YET", 10.0) < ranking_sort_key("DO_NOT_INVEST", 100.0)
    assert ranking_sort_key("WATCH_LIST", 0.0) < ranking_sort_key("WATCH_LIST", None)

    ranked = assign_ranks(
        [
            {"ticker": "FAIL", "decision_code": "DO_NOT_INVEST", "score": 99.0},
            {"ticker": "WAIT", "decision_code": "WATCH_LIST", "score": 92.0},
            {"ticker": "BUY_LO", "decision_code": "CANDIDATE", "score": 68.0},
            {"ticker": "BUY_HI", "decision_code": "CANDIDATE", "score": 84.5},
            {"ticker": "UNVER", "decision_code": "DO_NOT_INVEST_YET", "score": 95.0},
        ]
    )
    assert [r["ticker"] for r in ranked] == ["BUY_HI", "BUY_LO", "WAIT", "UNVER", "FAIL"]
    assert [r["rank"] for r in ranked] == [1, 2, 3, 4, 5]
