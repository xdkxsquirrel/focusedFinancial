"""Headless Tkinter and pure unit tests for RankingFilter and RankingView."""

from __future__ import annotations

import gc
import threading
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
from focused_financial.engine.index_members import INDEX_NAME as SP500_INDEX
from focused_financial.engine.ranking import SCORE_VERSION
from focused_financial.ui.ranking_filters import (
    RankingFilter,
    collect_sectors,
    filter_ranked_rows,
    format_batch_status,
    format_judgment_cell,
)
from focused_financial.ui.ranking_view import RankingView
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


def _pump_until(root: tk.Tk, pred: Any, timeout_s: float = 3.0) -> None:
    """Pump Tk events until ``pred()`` returns True or fail after ``timeout_s``."""
    deadline = time.monotonic() + timeout_s
    while not pred() and time.monotonic() < deadline:
        root.update()
        time.sleep(0.01)
    root.update()
    assert pred()


def _stored_analysis(
    ticker: str,
    name: str,
    decision_code: str,
    sic: str,
    *,
    commodity: str | None = None,
) -> dict[str, Any]:
    """Build a minimal stored analysis compatible with list_ranked and rescore."""
    tone = "pass" if decision_code == "CANDIDATE" else "info"
    return {
        "ticker": ticker,
        "cik": 100,
        "name": name,
        "analyzed_at": "2027-01-01T12:00:00+00:00",
        "engine_version": 1,
        "profile": {"sic": sic, "sic_description": "Test"},
        "classification": {"kind": "ordinary", "label": "Ordinary", "commodity": commodity},
        "basis": {"financial": "acc-10k", "governance": "acc-def"},
        "financial_gate": {
            "gate": "financial",
            "status": "PASS",
            "headline": "1.0x",
            "ratio": 1.0,
            "limit": 4.0,
        },
        "governance_gate": {"gate": "governance", "status": "PASS", "headline": "Single class"},
        "decision": {"code": decision_code, "label": decision_code.replace("_", " "), "tone": tone},
        "price": 80.0,
        "valuation": {"base_value": 140.0, "mos_price": 84.0, "policy": "dcf_40"},
        "annual": [],
        "roic": [],
        "big_five": {},
        "research": [],
        "ranking": {"version": 0, "score": 65.0, "tier": 1, "pillars": {}, "commodity": commodity},
        "explanation": {"ticker": ticker, "name": name, "code": decision_code, "summary": "OK"},
    }


def test_filter_ranked_rows_covers_every_filter_dimension() -> None:
    """filter_ranked_rows filters across universe, decision, sector, search, and flags."""
    rows = [
        {
            "ticker": "ACME",
            "name": "Acme Cloud Systems",
            "in_sp500": True,
            "decision_code": "CANDIDATE",
            "sector": "Information Technology",
            "commodity": None,
            "judgment": {"reviewed": True, "average": 4.2, "due": False, "failed": []},
        },
        {
            "ticker": "XOM",
            "name": "Exxon Mobil",
            "in_sp500": True,
            "decision_code": "WATCH_LIST",
            "sector": "Energy",
            "commodity": "Oil & gas",
            "judgment": {"reviewed": True, "average": 3.5, "due": True, "failed": []},
        },
        {
            "ticker": "TINY",
            "name": "Tiny Regional",
            "in_sp500": False,
            "decision_code": "DO_NOT_INVEST",
            "sector": "Financials",
            "commodity": None,
            "judgment": {"reviewed": True, "average": 1.0, "due": False, "failed": ["B2 Moat"]},
        },
    ]
    assert collect_sectors(rows) == ["ALL", "Energy", "Financials", "Information Technology"]
    assert [r["ticker"] for r in filter_ranked_rows(rows, RankingFilter(universe="SP500"))] == [
        "ACME",
        "XOM",
    ]
    assert [r["ticker"] for r in filter_ranked_rows(rows, RankingFilter(decision="CANDIDATE"))] == [
        "ACME"
    ]
    assert [r["ticker"] for r in filter_ranked_rows(rows, RankingFilter(sector="Energy"))] == [
        "XOM"
    ]
    assert [r["ticker"] for r in filter_ranked_rows(rows, RankingFilter(query="cloud"))] == ["ACME"]
    assert [
        r["ticker"] for r in filter_ranked_rows(rows, RankingFilter(exclude_commodity=True))
    ] == ["ACME", "TINY"]
    assert [r["ticker"] for r in filter_ranked_rows(rows, RankingFilter(reviewed_only=True))] == [
        "ACME",
        "XOM",
        "TINY",
    ]
    assert [r["ticker"] for r in filter_ranked_rows(rows, RankingFilter(review_due_only=True))] == [
        "XOM"
    ]
    assert format_judgment_cell(rows[0]["judgment"]) == "4.2/5"
    assert format_judgment_cell(rows[1]["judgment"]) == "3.5/5 [DUE]"
    assert format_judgment_cell(rows[2]["judgment"]) == "FAIL (1/5)"
    assert format_judgment_cell({}) == "\u2014"

    snap = BatchProgress(total=10, done=4, analyzed=2, reused=2, failed=0, current="AAPL")
    pct, text = format_batch_status(snap)
    assert pct == pytest.approx(40.0)
    assert "AAPL" in text and "4/10" in text


def test_ranking_view_table_filters_navigation_why_and_rescore(
    tk_root: tk.Tk, tmp_path: Path
) -> None:
    """RankingView renders stored analyses, filters dynamically, activates ticker, and rescores."""
    ctx = build_app_context(data_dir=tmp_path)
    services = DesktopServices(ctx, deps=ServiceDeps(today_fn=lambda: date(2027, 1, 1)))
    acme = _stored_analysis("ACME", "Acme Cloud", "CANDIDATE", "7372")
    xom = _stored_analysis("XOM", "Exxon Oil", "WATCH_LIST", "1311", commodity="Oil & gas")
    ctx.store.analyses.save_analysis(acme, summarize_analysis(acme))
    ctx.store.analyses.save_analysis(xom, summarize_analysis(xom))
    ctx.store.screening.replace_index_members(
        SP500_INDEX,
        [{"ticker": "ACME", "name": "Acme Cloud", "sector": "Information Technology"}],
        "test",
    )

    opened: list[str] = []
    why_payloads: list[Mapping[str, Any]] = []
    worker = WorkerController(tk_root, poll_ms=5)
    try:
        view = RankingView(tk_root, services, worker, on_open_ticker=opened.append)
        view.why_dialog_launcher = lambda _p, exp: why_payloads.append(exp)
        view.pack(fill="both", expand=True)

        assert view.table.row_ids() == ["ACME", "XOM"]
        assert "2 of 2" in view.filter_bar.count_var.get()

        # Universe filter narrows cleanly to S&P 500 constituents.
        view.filter_bar.universe_var.set("S&P 500")
        view.refresh_table()
        assert view.table.row_ids() == ["ACME"]

        # Commodity exclusion hides XOM across All Stored.
        view.filter_bar.universe_var.set("All Stored")
        view.refresh_table()
        view.filter_bar.exclude_commodity_var.set(True)
        view.apply_filters()
        assert view.table.row_ids() == ["ACME"]

        # Double-click / Enter activation and Why Decision? modal wiring.
        view.table.tree.selection_set("ACME")
        view.table._handle_activate(None)  # type: ignore[arg-type]
        assert opened == ["ACME"]
        assert view.open_why_decision() is True
        assert why_payloads[0]["ticker"] == "ACME"

        # Offline rescore updates stored analyses to SCORE_VERSION.
        assert view.rescore_offline() == 2
        reloaded = ctx.store.analyses.get_analysis("ACME")
        assert reloaded is not None and reloaded["ranking"]["version"] == SCORE_VERSION
    finally:
        worker.shutdown()


def test_ranking_view_cancellable_batch_progress_and_stop(tk_root: tk.Tk, tmp_path: Path) -> None:
    """RankingView streams background BatchProgress updates and honors cooperative Stop."""
    ctx = build_app_context(data_dir=tmp_path)
    services = DesktopServices(ctx, deps=ServiceDeps(today_fn=lambda: date(2027, 1, 1)))
    started_ev = threading.Event()

    def _stub_batch(
        tickers: Sequence[str],
        options: BatchOptions | None = None,
        cancel: threading.Event | None = None,
    ) -> BatchProgress:
        opts = options or BatchOptions()
        prog = BatchProgress(total=len(tickers), done=1, analyzed=1, current=tickers[0])
        if opts.on_progress is not None:
            opts.on_progress(prog.snapshot())
        started_ev.set()
        if cancel is not None:
            cancel.wait(timeout=2.0)
        prog.cancelled = bool(cancel and cancel.is_set())
        prog.current = ""
        return prog

    services.run_batch_screen = _stub_batch  # type: ignore[method-assign]
    services.refresh_sp500 = lambda: (503, "Wikipedia")  # type: ignore[method-assign]
    worker = WorkerController(tk_root, poll_ms=5)
    try:
        view = RankingView(tk_root, services, worker, on_open_ticker=lambda _t: None)
        view.custom_tickers_launcher = lambda _p: ["AAPL", "MSFT"]
        view.pack(fill="both", expand=True)

        assert view.screen_custom_tickers() is not None
        assert started_ev.wait(timeout=2.0)
        _pump_until(tk_root, lambda: "AAPL" in view.batch_bar.status_var.get())
        assert view.batch_bar.progress_var.get() == pytest.approx(50.0)
        assert str(view.batch_bar.stop_btn.cget("state")) == "normal"

        # Cooperative Stop cancels worker cleanly and restores button states.
        assert view.stop_batch() is True
        _pump_until(tk_root, lambda: not worker.is_busy)
        assert "stopped" in view.batch_bar.status_var.get().lower()
        assert str(view.batch_bar.stop_btn.cget("state")) == "disabled"

        # Background S&P 500 constituent refresh updates status on main thread.
        assert view.refresh_sp500() is not None
        _pump_until(tk_root, lambda: not worker.is_busy)
        assert "503 S&P 500 constituents" in view.batch_bar.status_var.get()
    finally:
        worker.shutdown()
