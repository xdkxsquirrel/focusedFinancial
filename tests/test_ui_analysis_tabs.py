"""Headless Tkinter tests for Score, 10-Year History, Big Five/Red Flags, and Audit/Export tabs."""

from __future__ import annotations

import gc
import tkinter as tk
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from focused_financial.app import build_app_context
from focused_financial.engine.analysis_serialize import summarize_analysis
from focused_financial.engine.ranking import SCORE_VERSION
from focused_financial.ui.research_audit_tabs import AuditLogAndExportPanel, BigFiveAndFlagsPanel
from focused_financial.ui.score_history_tabs import FinancialHistoryPanel, ScoreBreakdownPanel
from focused_financial.ui.services import DesktopServices
from focused_financial.ui.theme import apply_dark_theme


@pytest.fixture()
def tk_root() -> Iterator[tk.Tk]:
    """Provide a themed withdrawn Tkinter root with main-thread GC teardown."""
    root = tk.Tk()
    root.withdraw()
    apply_dark_theme(root)
    yield root
    root.destroy()
    gc.collect()


def _sample_analysis() -> dict[str, Any]:
    """Build a representative analysis record spanning ranking, annual, big_five, and filings."""
    return {
        "ticker": "ACME",
        "cik": 12345,
        "name": "Acme Corp",
        "analyzed_at": "2026-06-14T10:00:00+00:00",
        "profile": {"sic": "7372", "sic_description": "Software"},
        "classification": {"kind": "ordinary", "label": "Ordinary company"},
        "basis": {"financial": "acc-k", "governance": "acc-k|acc-p"},
        "price": 100.0,
        "financial_gate": {"status": "PASS", "headline": "1.2x <= 4.0x", "ratio": 1.2},
        "governance_gate": {"status": "PASS", "headline": "Single class"},
        "decision": {"code": "CANDIDATE", "label": "CANDIDATE", "tone": "pass"},
        "filings": {
            "10-K": {
                "form": "10-K",
                "accession": "0001-26-000001",
                "filing_date": "2026-02-20",
                "report_date": "2025-12-31",
                "url": "https://www.sec.gov/Archives/edgar/data/12345/000126000001/acme-10k.htm",
            }
        },
        "annual": [
            {
                "fiscal_year": 2025,
                "period_end": "2025-12-31",
                "revenue": 1_200_000_000.0,
                "ebit": 300_000_000.0,
                "net_income": 220_000_000.0,
                "eps_diluted": 4.40,
                "operating_cashflow": 310_000_000.0,
                "capex": 40_000_000.0,
                "free_cashflow": 270_000_000.0,
                "total_debt": 324_000_000.0,
                "equity": 1_100_000_000.0,
                "bvps": 22.00,
                "roe": 0.20,
                "dps": 1.20,
            }
        ],
        "roic": [{"fiscal_year": 2025, "roic": 0.195, "meets": True}],
        "big_five": [
            {
                "key": "revenue",
                "label": "Sales",
                "cells": [
                    {"years": 10, "value": 0.12, "note": None, "meets": True},
                    {"years": 5, "value": 0.08, "note": None, "meets": False},
                    {"years": 3, "value": None, "note": "n/m: -$1M -> $2M", "meets": None},
                    {"years": 1, "value": 0.15, "note": None, "meets": True},
                ],
            }
        ],
        "research": [
            {
                "id": "sbc",
                "label": "SBC / CFO",
                "status": "investigate",
                "value": "18.0%",
                "detail": "Elevated stock-based compensation.",
            },
            {
                "id": "profit_streak",
                "label": "Consecutive profitable years",
                "status": "ok",
                "value": "10 of 10",
                "detail": "Consistent profitability.",
            },
        ],
        "valuation": {
            "model": "fcfe",
            "scenarios": [],
            "base_value": 180.0,
            "mos_price": 108.0,
            "policy": "dcf_40",
        },
        "ranking": {
            "version": SCORE_VERSION,
            "score": 84.5,
            "tier": 1,
            "tier_label": "Candidate",
            "pillars": {
                "quality": {"label": "Business quality and moat", "points": 26.0, "max": 30},
                "strength": {"label": "Financial strength", "points": 18.0, "max": 20},
                "owner": {"label": "Owner earnings and management", "points": 12.5, "max": 15},
                "growth": {"label": "Growth (Big Five)", "points": 8.0, "max": 10},
                "price": {"label": "Price and margin of safety", "points": 20.0, "max": 25},
            },
            "penalty": 2.0,
            "red_flags": ["Goodwill"],
            "commodity": "oil and gas production",
            "commodity_penalty": 5.0,
            "missing": 1,
            "components": [
                {
                    "pillar": "quality",
                    "label": "10-year ROIC median",
                    "section": "Sec 7.1",
                    "value": "19.5%",
                    "points": 12.0,
                    "max": 12,
                    "missing": False,
                    "note": "",
                }
            ],
        },
    }


def test_score_breakdown_and_financial_history_panels(tk_root: tk.Tk) -> None:
    """ScoreBreakdownPanel and FinancialHistoryPanel handle full and empty analyses cleanly."""
    sample = _sample_analysis()
    score_panel = ScoreBreakdownPanel(tk_root)
    score_panel.load_analysis(sample)
    assert "84.5 / 100" in score_panel.score_badge.cget("text")
    assert "Red flags: -2.0 pts" in score_panel.meta_lbl.cget("text")
    assert "Commodity" in score_panel.meta_lbl.cget("text")
    assert score_panel.table.row_ids() == ["c-0"]

    score_panel.load_analysis(None)
    assert score_panel.table.row_ids() == []

    hist_panel = FinancialHistoryPanel(tk_root)
    hist_panel.load_analysis(sample)
    assert hist_panel.table.row_ids() == ["fy-2025"]
    hist_panel.load_analysis({})
    assert hist_panel.table.row_ids() == []


def test_big_five_red_flags_and_audit_log_export_panels(tk_root: tk.Tk, tmp_path: Path) -> None:
    """BigFiveAndFlagsPanel renders CAGRs/flags; AuditLogAndExportPanel exports .md cleanly."""
    sample = _sample_analysis()
    b5_panel = BigFiveAndFlagsPanel(tk_root)
    b5_panel.load_analysis(sample)
    assert b5_panel.big5_table.row_ids() == ["b5-0"]
    assert "1/1 yrs" in b5_panel.roic_lbl.cget("text")
    assert b5_panel.flags_table.row_ids() == ["p-0", "p-1"]

    app_ctx = build_app_context(data_dir=tmp_path)
    services = DesktopServices(app_ctx)
    services.store.analyses.save_analysis(sample, summarize_analysis(sample))
    export_target = tmp_path / "ACME_worksheet.md"
    audit_panel = AuditLogAndExportPanel(
        tk_root,
        services,
        save_path_fn=lambda _ticker: export_target,
    )
    audit_panel.load_analysis(sample, services.history("ACME"))
    assert audit_panel.filings_table.row_ids() == ["f-10-K"]
    assert len(audit_panel.log_table.row_ids()) == 1

    # Copy selected filing URL and export Markdown worksheet offline.
    audit_panel.filings_table.tree.selection_set("f-10-K")
    assert audit_panel.copy_selected_url() == sample["filings"]["10-K"]["url"]
    written = audit_panel.export_worksheet()
    assert written == export_target
    assert export_target.is_file()
    assert "ACME" in export_target.read_text(encoding="utf-8")
