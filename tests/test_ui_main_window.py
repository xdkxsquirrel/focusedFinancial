"""Headless Tkinter tests for the MainWindow 4-tab desktop shell."""

from __future__ import annotations

import gc
import tkinter as tk
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from focused_financial.app import build_app_context
from focused_financial.engine.analysis_serialize import summarize_analysis
from focused_financial.engine.dividend_universe import INDEX_NAME as DIVIDEND_INDEX
from focused_financial.engine.dividend_universe import INFO_KEY as DIVIDEND_INFO_KEY
from focused_financial.engine.screening_store import DividendListWrite
from focused_financial.ui.main_window import MainWindow
from focused_financial.ui.services import DesktopServices, ServiceDeps


@pytest.fixture()
def tk_root() -> Iterator[tk.Tk]:
    """Provide a withdrawn Tkinter root with main-thread GC teardown."""
    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()
    gc.collect()


def _stored_analysis(ticker: str, name: str) -> dict[str, Any]:
    """Build a minimal stored analysis record for cross-tab MainWindow navigation tests."""
    return {
        "ticker": ticker,
        "cik": 320193,
        "name": name,
        "analyzed_at": "2027-01-01T12:00:00+00:00",
        "engine_version": 1,
        "profile": {"sic": "7372", "sic_description": "Software"},
        "classification": {"kind": "ordinary", "label": "Ordinary company", "sector": "Technology"},
        "basis": {"financial": "acc-10k", "governance": "acc-def"},
        "financial_gate": {
            "gate": "financial",
            "kind": "ordinary",
            "status": "PASS",
            "headline": "1.2x",
            "ratio": 1.2,
            "limit": 4.0,
        },
        "governance_gate": {
            "gate": "governance",
            "kind": "ordinary",
            "status": "PASS",
            "headline": "Single class",
            "details": {"share_classes": [], "signals": []},
        },
        "decision": {"code": "CANDIDATE", "label": "CANDIDATE", "tone": "pass", "buy_limit": 90.0},
        "price": 80.0,
        "price_source": "market",
        "valuation": {
            "model": "fcfe",
            "price": 80.0,
            "base_value": 150.0,
            "mos_price": 90.0,
            "policy": "dcf_40",
            "town": {"applicable": False, "notes": []},
            "notes": [],
            "scenarios_input": {},
            "scenarios": {},
        },
        "annual": [],
        "ttm": {},
        "big_five": [],
        "roic": [],
        "research": [],
        "manual": {},
        "ranking": {"version": 1, "score": 82.0, "tier": 1, "pillars": {}, "components": []},
    }


def test_main_window_tabs_identity_banner_cross_tab_navigation_and_shutdown(
    tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MainWindow mounts 4 tabs, toggles identity banner, navigates cross-tab, and shuts down."""
    monkeypatch.delenv("EDGAR_IDENTITY", raising=False)
    ctx = build_app_context(data_dir=tmp_path)
    acme = _stored_analysis("ACME", "Acme Cloud Corp")
    ctx.store.analyses.save_analysis(acme, summarize_analysis(acme))
    ctx.store.screening.save_dividend_list(
        DividendListWrite(
            DIVIDEND_INDEX,
            [
                {
                    "ticker": "ACME",
                    "name": "Acme Cloud Corp",
                    "weight": 3.0,
                    "data": {"funds": {"SCHD": 3.0}},
                }
            ],
            "N-PORT",
            {"ACME": {"price": 80.0, "price_date": "2027-01-01", "assessment": {"annual": 2.4}}},
            DIVIDEND_INFO_KEY,
            {"funds": [{"symbol": "SCHD", "period": "2026-09-30"}], "unmatched": []},
        )
    )
    services = DesktopServices(ctx, deps=ServiceDeps(today_fn=lambda: date(2027, 1, 1)))
    shell = MainWindow(tk_root, ctx, services=services)
    shell.pack(fill="both", expand=True)
    try:
        # All 4 top-level workstation tabs are mounted in order.
        labels = [shell.notebook.tab(tab_id, "text") for tab_id in shell.notebook.tabs()]
        assert labels == [
            "Analyze Company",
            "S&P 500 & Ranking",
            "Dividend ETFs",
            "Rules & Settings",
        ]
        assert str(ctx.paths.db_path) in shell.db_var.get()

        # Missing EDGAR identity displays clickable amber strip; saving hides it cleanly.
        assert shell.identity_warning_visible is True
        shell.open_settings_tab()
        assert shell.notebook.tab(shell.notebook.select(), "text") == "Rules & Settings"

        shell.settings_view.identity_var.set("Jane Investor jane@example.com")
        shell.settings_view.save_settings()
        assert shell.identity_warning_visible is False

        # Cross-tab activation from RankingView and DividendsView opens ACME in Tab 1.
        shell.notebook.select(shell.ranking_view)
        shell.ranking_view.table.tree.selection_set("ACME")
        shell.ranking_view.table._handle_activate(None)  # type: ignore[arg-type]
        assert shell.notebook.tab(shell.notebook.select(), "text") == "Analyze Company"
        assert "ACME" in shell.analyze_view.header.title_var.get()

        shell.notebook.select(shell.dividends_view)
        shell.dividends_view.table.tree.selection_set("ACME")
        shell.dividends_view.table._handle_activate(None)  # type: ignore[arg-type]
        assert shell.notebook.tab(shell.notebook.select(), "text") == "Analyze Company"
        assert "ACME" in shell.analyze_view.header.title_var.get()
    finally:
        shell.shutdown()
        assert shell.job_var.get() == "Idle"
