"""Headless Tkinter tests for AnalyzeView composing banner, KPIs, gates, and 7 sub-tabs."""

from __future__ import annotations

import gc
import time
import tkinter as tk
from collections.abc import Iterator, Mapping
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from focused_financial.app import build_app_context
from focused_financial.engine.analysis_serialize import summarize_analysis
from focused_financial.engine.listing import JUDGMENT_FAIL_LABEL
from focused_financial.ui.analyze_view import AnalyzeView
from focused_financial.ui.services import DesktopServices, ServiceDeps
from focused_financial.ui.theme import apply_dark_theme
from focused_financial.ui.worker import WorkerController


@pytest.fixture()
def tk_root() -> Iterator[tk.Tk]:
    """Provide a themed withdrawn Tkinter root with main-thread GC teardown."""
    root = tk.Tk()
    root.withdraw()
    apply_dark_theme(root)
    yield root
    root.destroy()
    gc.collect()


def _pump_until_idle(root: tk.Tk, worker: WorkerController, timeout_s: float = 3.0) -> None:
    """Pump Tk events until ``worker.is_busy`` clears or timeout expires."""
    deadline = time.monotonic() + timeout_s
    while worker.is_busy and time.monotonic() < deadline:
        root.update()
        time.sleep(0.01)
    root.update()
    assert not worker.is_busy


def _sample_analysis(ticker: str, name: str, price: float = 120.0) -> dict[str, Any]:
    """Build a complete stored analysis record populating all 7 AnalyzeView sub-tabs."""
    annual = [
        {
            "fiscal_year": 2025 - idx,
            "period_end": f"{2025 - idx}-12-31",
            "revenue": 1_800_000_000.0 - idx * 140_000_000.0,
            "ebit": 400_000_000.0 - idx * 30_000_000.0,
            "operating_income": 400_000_000.0 - idx * 30_000_000.0,
            "net_income": 280_000_000.0 - idx * 20_000_000.0,
            "eps_diluted": 5.6 - idx * 0.4,
            "operating_cashflow": 360_000_000.0 - idx * 25_000_000.0,
            "capex": 50_000_000.0,
            "free_cashflow": 310_000_000.0 - idx * 25_000_000.0,
            "fcf_after_sbc": 290_000_000.0 - idx * 22_000_000.0,
            "fcf_per_share": 5.8 - idx * 0.44,
            "total_debt": 300_000_000.0,
            "cash": 220_000_000.0,
            "diluted_shares": 50_000_000.0,
            "equity": 1_400_000_000.0 - idx * 100_000_000.0,
            "bvps": 28.0 - idx * 2.0,
            "roe": 0.20,
            "dps": 1.20,
        }
        for idx in range(6)
    ]
    return {
        "ticker": ticker,
        "cik": 10001,
        "name": name,
        "analyzed_at": "2027-01-01T12:00:00+00:00",
        "engine_version": 1,
        "profile": {"sic": "7372", "sic_description": "Software"},
        "classification": {"kind": "ordinary", "label": "Ordinary company", "sector": "Technology"},
        "filings": {
            "10-K": {
                "form": "10-K",
                "filing_date": "2026-02-15",
                "report_date": "2025-12-31",
                "accession": "acc-10k-2025",
                "url": "https://www.sec.gov/Archives/edgar/data/10001/10k.htm",
            }
        },
        "latest_filing": {"form": "10-K", "report_date": "2025-12-31"},
        "basis": {"financial": "acc-10k-2025", "governance": "acc-def-2025"},
        "market": {"price": price, "price_date": "2027-01-01", "market_cap": price * 50_000_000.0},
        "price": price,
        "price_source": "market",
        "price_date": "2027-01-01",
        "price_history": [["2024-12-31", 95.0], ["2025-12-31", price]],
        "financial_gate": {
            "gate": "financial",
            "kind": "ordinary",
            "status": "PASS",
            "headline": "Debt / TTM FCF = 1.0x (<= 4.0x)",
            "ratio": 1.0,
            "limit": 4.0,
            "debt": {"total": 300_000_000.0, "source": "balance_sheet", "lines": []},
            "fcf": {
                "value": 310_000_000.0,
                "fcf": 310_000_000.0,
                "capex_total": 50_000_000.0,
                "sbc": {"ttm": 20_000_000.0},
                "window": {"fy_end": "2025-12-31", "is_fy_only": True},
                "source": "statements",
                "annual": [],
            },
            "blockers": [],
            "warnings": [],
            "notes": [],
            "not_automated": [],
        },
        "governance_gate": {
            "gate": "governance",
            "kind": "ordinary",
            "status": "PASS",
            "headline": "Single common share class",
            "details": {"share_classes": [], "signals": []},
            "blockers": [],
            "warnings": [],
            "notes": [],
            "not_automated": [],
        },
        "decision": {
            "code": "WATCH_LIST",
            "label": "WATCH LIST",
            "tone": "info",
            "buy_limit": 84.0,
        },
        "annual": annual,
        "ttm": {"net_income": 280_000_000.0, "diluted_shares": 50_000_000.0},
        "big_five": [
            {
                "key": "revenue",
                "label": "Sales",
                "cells": [{"years": 5, "value": 0.11, "meets": True}],
            },
            {
                "key": "equity",
                "label": "Equity",
                "cells": [{"years": 5, "value": 0.12, "meets": True}],
            },
        ],
        "roic": [{"fiscal_year": 2025 - idx, "roic": 0.19, "meets": True} for idx in range(6)],
        "research": [
            {"status": "ok", "label": "Interest coverage", "value": "20x", "detail": "Strong"}
        ],
        "valuation": {
            "model": "fcfe",
            "price": price,
            "price_source": "market",
            "shares": 50_000_000.0,
            "shares_source": "10-K cover",
            "shares_uncertain": False,
            "policy": "dcf_40",
            "base_value": 140.0,
            "mos_price": 84.0,
            "payback_years": 8.5,
            "reverse_dcf_growth": 0.08,
            "town": {"applicable": True, "sticker": 165.0, "mos": 82.5, "notes": []},
            "notes": [],
            "scenarios_input": {
                "bear": {"cf0": 4.6, "g1": 0.04, "g2": 0.02, "tg": 0.02, "rate": 0.11},
                "base": {"cf0": 5.8, "g1": 0.08, "g2": 0.04, "tg": 0.025, "rate": 0.10},
                "bull": {"cf0": 5.8, "g1": 0.10, "g2": 0.05, "tg": 0.03, "rate": 0.09},
            },
            "scenarios": {
                "bear": {"value": 90.0},
                "base": {"value": 140.0},
                "bull": {"value": 195.0},
            },
        },
        "manual": {},
        "ranking": {
            "version": 1,
            "score": 76.5,
            "tier": 2,
            "tier_label": "Tier 2",
            "pillars": {"quality": {"points": 24.0}},
            "components": [],
        },
    }


def test_analyze_view_seven_tabs_stored_load_judgment_override_and_recalc(
    tk_root: tk.Tk, tmp_path: Path
) -> None:
    """AnalyzeView mounts all 7 tabs, handles Part A judgment override, and recalculates live."""
    ctx = build_app_context(data_dir=tmp_path)
    services = DesktopServices(ctx, deps=ServiceDeps(today_fn=lambda: date(2027, 1, 1)))
    acme = _sample_analysis("ACME", "Acme Cloud Corp", price=120.0)
    ctx.store.analyses.save_analysis(acme, summarize_analysis(acme))

    data_changed: list[int] = []
    why_seen: list[Mapping[str, Any]] = []
    worker = WorkerController(tk_root, poll_ms=5)
    try:
        view = AnalyzeView(
            tk_root, services, worker, on_data_changed=lambda: data_changed.append(1)
        )
        view.why_dialog_launcher = lambda _p, exp: why_seen.append(exp)
        md_dest = tmp_path / "ACME_worksheet.md"
        view.audit_panel._save_path_fn = lambda _t: md_dest
        view.pack(fill="both", expand=True)

        # Verify all 7 expected Company Detail sub-tabs exist in exact order.
        tab_labels = [view.notebook.tab(tab_id, "text") for tab_id in view.notebook.tabs()]
        assert tab_labels == [
            "Valuation",
            "Score Breakdown",
            "Judgment & Management",
            "Big Five & Red Flags",
            "10-Year History",
            "Charts",
            "Audit Log & Export",
        ]

        # open_ticker loads stored ACME immediately across header, gates, and all 7 sub-tabs.
        view.open_ticker("acme")
        assert view.header.decision_badge.cget("text") == "WATCH LIST"
        assert "ACME" in view.header.title_var.get()
        assert len(view.history_panel.table.row_ids()) == 6
        assert len(view.charts_panel.figure.axes) == 6
        assert len(view.audit_panel.filings_table.row_ids()) == 1

        # Part A failing 1/5 review overrides Analyze banner while preserving mechanical verdict.
        view.judgment_panel.dim_vars["moat"][0].set("1 - Fails: do not invest")
        rev_id = view.judgment_panel.save_review()
        assert rev_id is not None
        assert view.header.decision_badge.cget("text") == JUDGMENT_FAIL_LABEL
        assert "Mechanical: WATCH LIST" in view.header.meta_var.get()
        assert len(data_changed) == 1

        # Why Decision and Export Worksheet work cleanly with live judgment context.
        assert view.open_why_decision() is True
        assert why_seen[0]["code"] == "DO_NOT_INVEST"
        assert view.export_worksheet() == md_dest
        assert md_dest.is_file() and "ACME" in md_dest.read_text(encoding="utf-8")

        # Delete failing review, then recalculate offline at $50 -> banner flips to CANDIDATE!
        view.judgment_panel.history_tree.tree.selection_set(str(rev_id))
        assert view.judgment_panel.delete_selected_review() is True
        assert view.header.decision_badge.cget("text") == "WATCH LIST"

        view.valuation_panel.price_var.set("50.00")
        updated = view.valuation_panel.recalculate()
        assert updated is not None
        assert updated["decision"]["code"] == "CANDIDATE"
        assert "CANDIDATE" in str(view.header.decision_badge.cget("text"))
        assert len(view.audit_panel.log_table.row_ids()) >= 2
    finally:
        worker.shutdown()


def test_analyze_view_background_open_ticker_fetches_uncached_company(
    tk_root: tk.Tk, tmp_path: Path
) -> None:
    """open_ticker fetches an unstored ticker in background via WorkerController."""
    ctx = build_app_context(data_dir=tmp_path)
    services = DesktopServices(ctx, deps=ServiceDeps(today_fn=lambda: date(2027, 1, 1)))
    msft = _sample_analysis("MSFT", "Microsoft Corp", price=310.0)
    calls: list[tuple[str, bool]] = []

    def _stub_analyze(
        ticker: str, *, force: bool = False, progress_cb: Any = None
    ) -> dict[str, Any]:
        calls.append((ticker, force))
        if progress_cb:
            progress_cb(f"Fetching {ticker} XBRL...")
        ctx.store.analyses.save_analysis(msft, summarize_analysis(msft))
        return msft

    services.analyze = _stub_analyze  # type: ignore[method-assign]
    changed: list[int] = []
    worker = WorkerController(tk_root, poll_ms=5)
    try:
        view = AnalyzeView(tk_root, services, worker, on_data_changed=lambda: changed.append(1))
        view.pack(fill="both", expand=True)

        view.open_ticker("msft", auto_analyze=True)
        _pump_until_idle(tk_root, worker)
        assert calls == [("MSFT", False)]
        assert "MSFT" in view.header.title_var.get()
        assert view.header.decision_badge.cget("text") == "WATCH LIST"
        assert len(changed) == 1
    finally:
        worker.shutdown()
