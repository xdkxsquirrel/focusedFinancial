"""Unit tests for the Section 15 one-page Markdown screening worksheet exporter."""

from __future__ import annotations

from typing import Any

from focused_financial.engine.worksheet import render_worksheet


def _ordinary_result(**overrides: Any) -> dict[str, Any]:
    """Build a representative ordinary-company analysis dict for worksheet tests."""
    base: dict[str, Any] = {
        "ticker": "ACME",
        "name": "Acme Compounders Inc.",
        "analyzed_at": "2026-06-15T14:30:00+00:00",
        "price": 120.0,
        "price_source": "yfinance",
        "price_date": "2026-06-14",
        "classification": {"kind": "ordinary", "label": "Ordinary operating company"},
        "filings": {
            "10-K": {
                "report_date": "2025-12-31",
                "filing_date": "2026-02-20",
                "url": "https://sec.gov/acme-10k.htm",
            },
            "10-Q": {
                "report_date": "2026-03-31",
                "filing_date": "2026-05-05",
                "url": "https://sec.gov/acme-10q.htm",
            },
            "DEF 14A": {
                "filing_date": "2026-04-10",
                "url": "https://sec.gov/acme-proxy.htm",
            },
        },
        "roic": [
            {"fiscal_year": 2025, "roic": 0.24},
            {"fiscal_year": 2024, "roic": 0.22},
        ],
        "big_five": [
            {
                "key": "revenue",
                "label": "Sales",
                "cells": [
                    {"years": 10, "value": 0.14, "meets": True, "note": None},
                    {"years": 5, "value": 0.08, "meets": False, "note": None},
                    {"years": 3, "value": None, "meets": None, "note": "n/m: -$1M -> $2M"},
                ],
            }
        ],
        "financial_gate": {
            "kind": "ordinary",
            "status": "PASS",
            "ratio": 1.25,
            "debt": {
                "total": 5_000_000_000.0,
                "as_of": "2026-03-31",
                "source": "10-Q R3",
                "url": "https://sec.gov/R3.htm",
                "lines": [{"label": "Senior notes", "value": 5_000_000_000.0}],
            },
            "fcf": {
                "value": 4_000_000_000.0,
                "cfo": {"ttm": 4_800_000_000.0},
                "capex_total": 800_000_000.0,
                "window": {"description": "TTM through 2026-03-31"},
                "urls": ["https://sec.gov/R6.htm"],
            },
            "blockers": [],
        },
        "governance_gate": {
            "status": "PASS",
            "headline": "Single common share class with one vote per share.",
            "details": {
                "share_classes": [
                    {"label": "Common Stock", "shares": 100_000_000.0, "listed": True}
                ],
                "signals": [],
            },
        },
        "ttm": {"cash": 1_500_000_000.0},
        "research": [
            {"id": "town_debt", "label": "Town debt", "status": "ok", "value": "1.2x"},
            {"id": "interest_coverage", "label": "EBIT/int", "status": "ok", "value": "18.0x"},
            {"id": "sbc", "label": "SBC / CFO", "status": "investigate", "value": "18.5%"},
            {"id": "share_count", "label": "Shares", "status": "ok", "value": "-1.2%/yr"},
        ],
        "valuation": {
            "model_label": "10-year FCFE DCF",
            "policy_label": "DCF base value - 40%",
            "shares": 100_000_000.0,
            "shares_source": "10-Q cover",
            "scenarios_input": {
                "base": {"cf0": 35.0, "g1": 0.10, "g2": 0.06, "tg": 0.025, "rate": 0.10}
            },
            "scenarios": {
                "bear": {"value": 150.0},
                "base": {"value": 240.0, "terminal_share": 0.58},
                "bull": {"value": 310.0},
            },
            "town": {
                "applicable": True,
                "eps0": 10.0,
                "growth": 0.12,
                "future_pe": 22.0,
                "sticker": 168.0,
                "mos_price": 84.0,
                "payback_years": 6.5,
            },
            "discount_to_base": 0.50,
            "mos_price": 144.0,
            "reverse_dcf_growth": 0.04,
        },
        "decision": {
            "code": "CANDIDATE",
            "label": "CANDIDATE",
            "eligible": True,
            "buy_limit": 144.0,
            "reasons": ["Both mandatory gates pass and price is below MOS limit."],
            "next_steps": ["Complete B1-B12 qualitative review before sizing."],
        },
    }
    base.update(overrides)
    return base


def test_render_worksheet_ordinary_unreviewed_renders_blank_prompts_and_red_flags() -> None:
    """Verify unreviewed ordinary worksheet renders blank qualitative lines and SEC data."""
    md = render_worksheet(_ordinary_result(), reviews=None)

    assert "# Acme Compounders Inc. (ACME): screening worksheet, 2026-06-15" in md
    assert "judgment fields are blank." in md
    assert "standard nonfinancial model" in md
    assert "[ ] MEANING" in md
    assert "[ ] MOAT" in md
    assert "[ ] MGMT" in md
    assert "FY2025 24.0%, FY2024 22.0%" in md
    assert "10y 14.0% | 5y 8.0%* | 3y n/m: -$1M -> $2M" in md
    assert "[x] FINANCIAL-STRENGTH GATE (Sec 7.7): PASS" in md
    assert "= 1.2500 years (must <= 4)" in md
    assert "[x] GOVERNANCE GATE (Sec 6.1): PASS" in md
    assert "RED FLAGS (Sec 14): SBC / CFO (18.5%)" in md
    assert "Bear $150.00  Base $240.00  Bull $310.00" in md
    assert "Sticker $168.00  50% MOS $84.00  Payback 6.5y" in md
    assert "Buy limit: $144.00" in md
    assert "Reverse DCF: implies 4.0% 10y annual growth" in md
    assert "YOUR JUDGMENT" not in md
    assert "- 10-K: https://sec.gov/acme-10k.htm" in md
    assert "- Statement: https://sec.gov/R3.htm" in md


def test_render_worksheet_ordinary_reviewed_prefills_scores_arrows_triggers_and_thesis() -> None:
    """Verify newest qualitative review populates checkboxes, arrows, thesis, and triggers."""
    reviews = [
        {
            "id": 2,
            "reviewed_at": "2026-06-10T09:00:00+00:00",
            "basis": "10K:1",
            "data": {
                "ratings": {
                    "meaning": {"score": 5, "trend": "flat", "note": "Clear recurring SaaS model."},
                    "moat": {"score": 4, "trend": "up", "note": "High switching costs."},
                    "mgmt_candor": {"score": 4, "trend": "flat", "note": "Plain letters."},
                    "mgmt_capital": {"score": 4, "trend": "up", "note": "Disciplined buybacks."},
                    "mgmt_owner": {"score": 3, "trend": "flat", "note": "Modest insider stake."},
                    "ceo_direction": {"score": 4, "trend": "up", "note": "Steady execution."},
                    "business_direction": {"score": 4, "trend": "down", "note": "Macro slowdown."},
                },
                "conviction": "high",
                "thesis": "Temporary margin compression hides durable recurring cash flow.",
                "triggers": [
                    {"text": "Net retention falls below 100%", "hit": False},
                    {"text": "Leverage exceeds 3x", "hit": True},
                ],
                "next_review": "2026-11-15",
            },
        }
    ]
    md = render_worksheet(_ordinary_result(), reviews=reviews)

    assert "judgment fields come from your review of 2026-06-10." in md
    assert "[x] MEANING   2-3 sentence view: 5/5 Excellent \u2192 Clear recurring SaaS model." in md
    assert "[x] MOAT      Evidence: 4/5 Good \u2191 High switching costs." in md
    assert "[x] MGMT      Management candor and integrity: 4/5 Good \u2192" in md
    assert "Where the business is going: 4/5 Good \u2193 Macro slowdown." in md
    assert "THESIS (why mispriced): Temporary margin compression hides durable" in md
    assert "Net retention falls below 100%; [HIT] Leverage exceeds 3x" in md
    assert "NEXT FILING REVIEW DATE: 2026-11-15" in md
    assert "YOUR JUDGMENT (2026-06-10): avg 4.0/5, conviction High" in md


def test_render_worksheet_reit_and_bank_adapted_scope_and_blockers() -> None:
    """Verify REIT/Bank replacement tests, governance evidence, and NONE buy limit render."""
    reit_result = _ordinary_result(
        ticker="O",
        name="Example Equity REIT",
        classification={"kind": "reit", "label": "Equity REIT"},
        financial_gate={
            "kind": "reit",
            "status": "UNVERIFIED",
            "tests": [
                {
                    "id": "R1",
                    "label": "Net debt / EBITDAre",
                    "value": "4.6x",
                    "requirement": "<= 5.0x",
                    "status": "PASS",
                },
                {
                    "id": "R4",
                    "label": "Liquidity coverage",
                    "value": "n/a",
                    "requirement": ">= 1.0x",
                    "status": "UNVERIFIED",
                },
            ],
            "blockers": ["Enter R4 stressed liquidity coverage from supplemental filing."],
        },
        governance_gate={
            "status": "FAIL",
            "headline": "Dual-class voting structure detected.",
            "details": {
                "share_classes": [
                    {"label": "Class A", "shares": 80_000_000.0, "listed": True},
                    {"label": "Class B", "shares": 20_000_000.0, "listed": False},
                ],
                "signals": [
                    {
                        "source": "10-K",
                        "label": "10 votes per share",
                        "detail": "Class B carries 10 votes",
                        "strength": "fail",
                        "counted": True,
                    }
                ],
            },
        },
        decision={
            "code": "DO_NOT_INVEST",
            "label": "DO NOT INVEST",
            "eligible": False,
            "buy_limit": None,
            "reasons": ["Governance gate failed (dual-class control)."],
            "next_steps": [],
        },
    )
    md = render_worksheet(reit_result)

    assert "adapted model (Section 7.6)" in md
    assert "[ ] FINANCIAL-STRENGTH GATE (Sec 7.7): UNVERIFIED" in md
    assert "R1 Net debt / EBITDAre: 4.6x (req <= 5.0x) -> PASS" in md
    assert "R4 Liquidity coverage: n/a (req >= 1.0x) -> UNVERIFIED" in md
    assert "UNVERIFIED because: Enter R4 stressed liquidity coverage" in md
    assert "[ ] GOVERNANCE GATE (Sec 6.1): FAIL" in md
    assert "class: Class B — 20,000,000 shares (unlisted)" in md
    assert "evidence (10-K): 10 votes per share — Class B carries 10 votes" in md
    assert "Buy limit: NONE" in md
