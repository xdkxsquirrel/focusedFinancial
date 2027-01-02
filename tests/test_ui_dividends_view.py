"""Headless Tkinter and pure unit tests for DividendsView and dividend formatters."""

from __future__ import annotations

import gc
import time
import tkinter as tk
from collections.abc import Iterator, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from focused_financial.app import build_app_context
from focused_financial.engine.analysis_serialize import summarize_analysis
from focused_financial.engine.batch import BatchOptions, BatchProgress
from focused_financial.engine.dividend_universe import INDEX_NAME as DIVIDEND_INDEX
from focused_financial.engine.dividend_universe import INFO_KEY as DIVIDEND_INFO_KEY
from focused_financial.engine.screening_store import DividendListWrite
from focused_financial.ui.dividends_format import (
    filter_dividend_rows,
    format_dividend_detail,
    format_funds_cell,
    format_universe_meta,
)
from focused_financial.ui.dividends_view import DividendsView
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


def _stored_analysis(ticker: str, name: str, decision_code: str, price: float) -> dict[str, Any]:
    """Build a minimal stored analysis record for Dividend ETF screener tests."""
    tone = "pass" if decision_code == "CANDIDATE" else "info"
    return {
        "ticker": ticker,
        "cik": 200,
        "name": name,
        "analyzed_at": "2027-01-01T12:00:00+00:00",
        "engine_version": 1,
        "profile": {"sic": "2086", "sic_description": "Beverages"},
        "classification": {"kind": "ordinary", "label": "Ordinary"},
        "basis": {"financial": "acc-10k", "governance": "acc-def"},
        "financial_gate": {
            "gate": "financial",
            "status": "PASS",
            "headline": "2.0x",
            "ratio": 2.0,
            "limit": 4.0,
        },
        "governance_gate": {"gate": "governance", "status": "PASS", "headline": "Single class"},
        "decision": {"code": decision_code, "label": decision_code.replace("_", " "), "tone": tone},
        "price": price,
        "valuation": {"base_value": price * 1.4, "mos_price": price * 0.9, "policy": "dcf_40"},
        "annual": [],
        "roic": [],
        "big_five": {},
        "research": [],
        "ranking": {"version": 1, "score": 74.0, "tier": 1, "pillars": {}},
    }


def test_filter_dividend_rows_and_formatters() -> None:
    """filter_dividend_rows and formatters handle yield, ETF, decision, query, and 10-K details."""
    rows = [
        {
            "ticker": "KO",
            "name": "Coca-Cola Co",
            "decision_code": "CANDIDATE",
            "dividend_yield": 0.031,
            "dividend_annual": 2.04,
            "dividend_funds": {"SCHD": 4.1, "VYM": 1.6},
            "dividend_weight": 4.1,
            "dividend": {
                "frequency": "quarterly",
                "basis": "latest payment x 4",
                "check": "10-K declared $2.10 vs $2.04 paid.",
                "price_note": "Yield on recent close.",
                "specials": [{"date": "2026-06-15", "amount": 0.50}],
                "notes": ["Special excluded from annual rate."],
            },
        },
        {
            "ticker": "LOWY",
            "name": "Low Yield Tech",
            "decision_code": "WATCH_LIST",
            "dividend_yield": 0.005,
            "dividend_annual": 0.50,
            "dividend_funds": {"VIG": 2.0},
            "dividend_weight": 2.0,
            "dividend": {},
        },
    ]
    assert [r["ticker"] for r in filter_dividend_rows(rows)] == ["KO"]
    assert [r["ticker"] for r in filter_dividend_rows(rows, min_yield=0.0)] == ["KO", "LOWY"]
    assert [r["ticker"] for r in filter_dividend_rows(rows, min_yield=0.0, fund="VIG")] == ["LOWY"]
    assert [
        r["ticker"] for r in filter_dividend_rows(rows, min_yield=0.0, decision="CANDIDATE")
    ] == ["KO"]
    assert [r["ticker"] for r in filter_dividend_rows(rows, min_yield=0.0, query="cola")] == ["KO"]

    assert format_funds_cell({"SCHD": 4.1, "VYM": 1.6}, 4.1) == "SCHD, VYM (4.1%)"
    detail = format_dividend_detail(rows[0])
    assert "10-K Cross-Check Warning:" in detail
    assert "Yield Price Note:" in detail
    assert "$0.50 (2026-06-15)" in detail
    assert "Special excluded" in detail

    meta, unmatched = format_universe_meta(
        {
            "funds": [{"symbol": "SCHD", "period": "2026-09-30"}],
            "refreshed_at": "2027-01-01T10:00:00+00:00",
            "unmatched": [{"fund": "SCHD", "name": "Missing Co", "reason": "no price"}],
        }
    )
    assert "SCHD (2026-09-30)" in meta
    assert len(unmatched) == 1


def test_dividends_view_rendering_selection_unmatched_and_navigation(
    tk_root: tk.Tk, tmp_path: Path
) -> None:
    """DividendsView renders stored holdings, updates detail strip, opens unmatched & ticker."""
    ctx = build_app_context(data_dir=tmp_path)
    services = DesktopServices(ctx, deps=ServiceDeps(today_fn=lambda: date(2027, 1, 1)))
    ko = _stored_analysis("KO", "Coca-Cola Co", "CANDIDATE", 65.0)
    lowy = _stored_analysis("LOWY", "Low Yield Corp", "WATCH_LIST", 100.0)
    ctx.store.analyses.save_analysis(ko, summarize_analysis(ko))
    ctx.store.analyses.save_analysis(lowy, summarize_analysis(lowy))

    members = [
        {
            "ticker": "KO",
            "name": "Coca-Cola Co",
            "weight": 4.1,
            "data": {"funds": {"SCHD": 4.1, "VYM": 1.6}},
        },
        {
            "ticker": "LOWY",
            "name": "Low Yield Corp",
            "weight": 2.0,
            "data": {"funds": {"VIG": 2.0}},
        },
    ]
    div_records = {
        "KO": {
            "price": 65.0,
            "price_date": "2027-01-01",
            "assessment": {
                "annual": 2.04,
                "frequency": "quarterly",
                "basis": "latest payment x 4",
                "check": "10-K mismatch check warning.",
                "specials": [{"date": "2026-05-01", "amount": 0.40}],
                "notes": ["Raised quarterly dividend."],
                "sec": {"fy": 2025, "fy_dps": 1.94},
            },
        },
        "LOWY": {
            "price": 100.0,
            "price_date": "2027-01-01",
            "assessment": {"annual": 0.50, "frequency": "quarterly", "basis": "latest payment x 4"},
        },
    }
    info = {
        "funds": [
            {"symbol": "SCHD", "period": "2026-09-30"},
            {"symbol": "VIG", "period": "2026-09-30"},
            {"symbol": "VYM", "period": "2026-09-30"},
        ],
        "refreshed_at": "2027-01-01T12:00:00+00:00",
        "unmatched": [
            {"fund": "SCHD", "name": "Unmatched A", "reason": "no close"},
            {"fund": "VYM", "name": "Unmatched B", "reason": "no match"},
        ],
    }
    ctx.store.screening.save_dividend_list(
        DividendListWrite(DIVIDEND_INDEX, members, "N-PORT", div_records, DIVIDEND_INFO_KEY, info)
    )

    opened: list[str] = []
    unmatched_seen: list[Sequence[Mapping[str, Any]]] = []
    worker = WorkerController(tk_root, poll_ms=5)
    try:
        view = DividendsView(tk_root, services, worker, on_open_ticker=opened.append)
        view.unmatched_launcher = lambda _p, items: unmatched_seen.append(items)
        view.pack(fill="both", expand=True)

        assert "SCHD (2026-09-30)" in view.filter_bar.meta_var.get()
        assert "View Unmatched Holdings (2)" in str(view.action_bar.unmatched_btn.cget("text"))
        assert view.table.row_ids() == ["KO"]

        # Lowering min yield to 0% surfaces LOWY; ETF filter VIG narrows to LOWY.
        view.filter_bar.min_yield_var.set("0.0")
        view.apply_filters()
        assert view.table.row_ids() == ["KO", "LOWY"]
        view.filter_bar.fund_var.set("VIG")
        view.apply_filters()
        assert view.table.row_ids() == ["LOWY"]

        # Selecting KO populates detail strip; double-click navigates to KO.
        view.filter_bar.fund_var.set("ALL")
        view.apply_filters()
        view.table.tree.selection_set("KO")
        view._on_select_ticker("KO")
        detail = view.detail_text.get("1.0", "end")
        assert "10-K mismatch check warning." in detail
        assert "$0.40 (2026-05-01)" in detail
        assert "Raised quarterly dividend." in detail

        view.table._handle_activate(None)  # type: ignore[arg-type]
        assert opened == ["KO"]
        assert view.open_unmatched_dialog() is True
        assert len(unmatched_seen[0]) == 2
    finally:
        worker.shutdown()


def test_dividends_view_background_refresh_and_analyze_finish(
    tk_root: tk.Tk, tmp_path: Path
) -> None:
    """DividendsView runs N-PORT refresh and batch analyze + 10-K finish asynchronously."""
    ctx = build_app_context(data_dir=tmp_path)
    services = DesktopServices(ctx, deps=ServiceDeps(today_fn=lambda: date(2027, 1, 1)))
    finished_calls: list[Sequence[str] | None] = []

    def _stub_refresh(progress_cb: Any = None) -> tuple[list[str], dict[str, Any]]:
        if progress_cb:
            progress_cb("Reading SCHD N-PORT...")
        return ["KO", "PEP"], {"funds": [], "unmatched": [{"fund": "VYM", "name": "X"}]}

    def _stub_batch(
        tickers: Sequence[str],
        options: BatchOptions | None = None,
        cancel: Any = None,
    ) -> BatchProgress:
        prog = BatchProgress(total=len(tickers), done=len(tickers), analyzed=len(tickers))
        if options and options.on_progress:
            options.on_progress(prog.snapshot())
        return prog

    def _stub_finish(tickers: Sequence[str] | None = None) -> int:
        finished_calls.append(tickers)
        return len(tickers or ())

    services.refresh_dividends = _stub_refresh  # type: ignore[method-assign]
    services.saved_dividends = lambda: ["KO", "PEP"]  # type: ignore[method-assign]
    services.run_batch_screen = _stub_batch  # type: ignore[method-assign]
    services.finish_dividends = _stub_finish  # type: ignore[method-assign]

    worker = WorkerController(tk_root, poll_ms=5)
    try:
        view = DividendsView(tk_root, services, worker, on_open_ticker=lambda _t: None)
        view.pack(fill="both", expand=True)

        assert view.refresh_universe() is not None
        _pump_until_idle(tk_root, worker)
        assert "2 qualifying (1 unmatched)" in view.action_bar.status_var.get()

        assert view.analyze_holdings() is not None
        _pump_until_idle(tk_root, worker)
        assert finished_calls == [["KO", "PEP"]]
        assert "Cross-checked 2 with 10-K filings." in view.action_bar.status_var.get()
    finally:
        worker.shutdown()
