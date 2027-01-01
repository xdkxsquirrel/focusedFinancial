"""Headless Tkinter tests for JudgmentPanel and ManagementPanel."""

from __future__ import annotations

import gc
import time
import tkinter as tk
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from focused_financial.app import build_app_context
from focused_financial.engine.errors import SecClientError
from focused_financial.engine.listing import JUDGMENT_FAIL_LABEL
from focused_financial.ui.judgment_panel import JudgmentPanel, parse_triggers_text
from focused_financial.ui.management_panel import ManagementPanel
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


def _sample_analysis() -> dict[str, Any]:
    """Build a 6-year offline analysis fixture powering direction indicators and one-dollar test."""
    annual = [
        {
            "fiscal_year": 2025 - idx,
            "revenue": 2_000_000_000.0 - idx * 180_000_000.0,
            "operating_income": 460_000_000.0 - idx * 40_000_000.0,
            "gross_profit": 1_200_000_000.0 - idx * 100_000_000.0,
            "free_cashflow": 400_000_000.0 - idx * 35_000_000.0,
            "net_income": 320_000_000.0 - idx * 25_000_000.0,
            "dividends_paid": 40_000_000.0,
            "buybacks": 30_000_000.0,
            "diluted_shares": 100_000_000.0 + idx * 1_500_000.0,
            "total_debt": 300_000_000.0 + idx * 20_000_000.0,
            "goodwill": 150_000_000.0,
            "total_assets": 2_500_000_000.0,
            "roe": 0.22 - idx * 0.01,
        }
        for idx in range(6)
    ]
    return {
        "ticker": "ACME",
        "basis": {"financial": "acc-10k-2025", "governance": "acc-def-2025"},
        "price": 120.0,
        "market": {"market_cap": 12_000_000_000.0},
        "price_history": [["2020-01-01", 60.0], ["2025-12-01", 120.0]],
        "annual": annual,
        "roic": [{"fiscal_year": 2025 - idx, "roic": 0.21 - idx * 0.01} for idx in range(6)],
        "ttm": {"revenue_ytd": 1_100_000_000.0, "revenue_prior_ytd": 950_000_000.0},
    }


def _sample_management(ticker: str) -> dict[str, Any]:
    """Build an offline SEC management payload covering 8-K, Form 4, PvP, and warnings."""
    return {
        "version": 1,
        "fetched_at": "2027-01-01T15:00:00+00:00",
        "events": [
            {
                "date": "2026-10-15",
                "form": "8-K",
                "items": ["5.02"],
                "tags": ["CEO"],
                "summary": f"{ticker} appointed a new Chief Executive Officer.",
            },
            {
                "date": "2026-03-01",
                "form": "8-K",
                "items": ["4.01"],
                "tags": ["Auditor change"],
                "summary": "Changed independent registered public accounting firm.",
            },
        ],
        "insiders": {
            "buy_value": 2_500_000.0,
            "planned_sell_value": 1_200_000.0,
            "discretionary_sell_value": 400_000.0,
            "buyers": 2,
            "sellers": 1,
            "ceo_buy_value": 2_000_000.0,
            "ceo_sell_value": 0.0,
            "purchases": [
                {
                    "date": "2026-11-10",
                    "name": "Jane Doe",
                    "role": "CEO",
                    "shares": 20_000.0,
                    "price": 100.0,
                    "value": 2_000_000.0,
                    "plan": False,
                }
            ],
            "sales": [
                {
                    "date": "2026-09-05",
                    "name": "John Smith",
                    "role": "CFO",
                    "shares": 10_000.0,
                    "price": 120.0,
                    "value": 1_200_000.0,
                    "plan": True,
                }
            ],
        },
        "pvp": [
            {
                "year_end": "2025-12-31",
                "peos": [{"name": "Jane Doe", "total": 14_000_000.0, "paid": 18_500_000.0}],
                "neo_paid": 6_200_000.0,
                "tsr": 145.5,
                "peer_tsr": 122.0,
                "net_income": 320_000_000.0,
            }
        ],
        "errors": ["Form 4 truncated at 150 filings."],
    }


def test_parse_triggers_text_handles_checked_unchecked_and_plain_lines() -> None:
    """Trigger parser preserves [x] hit markers, strips [ ], and skips blank lines."""
    parsed = parse_triggers_text("\n[x] Gross margin < 40%\n[ ] Debt rises > 3x\nPlain risk\n")
    assert parsed == [
        {"text": "Gross margin < 40%", "hit": True},
        {"text": "Debt rises > 3x", "hit": False},
        {"text": "Plain risk", "hit": False},
    ]


def test_judgment_panel_validation_part_a_fail_due_and_history_delete(
    tk_root: tk.Tk, tmp_path: Path
) -> None:
    """JudgmentPanel validates inline, persists Part A score-1 reviews, and deletes history."""
    ctx = build_app_context(data_dir=tmp_path)
    services = DesktopServices(ctx, deps=ServiceDeps(today_fn=lambda: date(2027, 1, 1)))
    changes: list[int] = []
    panel = JudgmentPanel(tk_root, services, on_changed=lambda: changes.append(1))
    panel.pack(fill="both", expand=True)

    panel.load_analysis(_sample_analysis())
    assert len(panel.indicators_tree.row_ids()) >= 4
    assert "per $1 retained" in panel.one_dollar_var.get()
    assert panel.banner_badge.cget("text") == "UNREVIEWED"

    # Empty form and bad ISO date surface inline ValidationError cleanly.
    assert panel.save_review() is None
    assert "Validation error:" in panel.error_var.get()
    panel.dim_vars["meaning"][0].set("4 - Good")
    panel.next_review_var.set("bad-date")
    assert panel.save_review() is None
    assert "YYYY-MM-DD" in panel.error_var.get()

    # Save a failing 1/5 Part A review with a hit thesis trigger.
    panel.reset_form()
    panel.dim_vars["moat"][0].set("1 - Fails: do not invest")
    panel.dim_vars["business_direction"][1].set("down")
    panel.conviction_var.set("low")
    panel.ceo_var.set("Jane Doe")
    panel.next_review_var.set("2027-06-01")
    panel.thesis_text.insert("1.0", "Core moat eroding.")
    panel.triggers_text.insert("1.0", "[x] Gross margin dropped\n[ ] Customer churn")
    rev1_id = panel.save_review()
    assert rev1_id is not None
    assert len(changes) == 1
    assert panel.banner_badge.cget("text") == JUDGMENT_FAIL_LABEL
    assert panel.history_tree.row_ids() == [str(rev1_id)]

    # Save a newer passing review whose next_review date has passed -> REVIEW DUE.
    panel.dim_vars["moat"][0].set("4 - Good")
    panel.next_review_var.set("2026-12-01")
    rev2_id = panel.save_review()
    assert rev2_id is not None
    assert panel.banner_badge.cget("text") == "REVIEW DUE"
    assert "2026-12-01" in panel.banner_detail_var.get()
    assert len(panel.history_tree.row_ids()) == 2

    # Deleting the newest review restores the earlier Part A fail status.
    panel.history_tree.tree.selection_set(str(rev2_id))
    assert panel.delete_selected_review() is True
    assert len(changes) == 3
    assert panel.banner_badge.cget("text") == JUDGMENT_FAIL_LABEL
    assert panel.history_tree.row_ids() == [str(rev1_id)]
    panel.clear()
    assert panel.banner_badge.cget("text") == "UNREVIEWED"


def test_management_panel_cached_background_fetch_and_error_surface(
    tk_root: tk.Tk, tmp_path: Path
) -> None:
    """ManagementPanel displays cached data immediately and loads SEC filings in background."""
    ctx = build_app_context(data_dir=tmp_path)
    services = DesktopServices(ctx, deps=ServiceDeps(today_fn=lambda: date(2027, 1, 1)))
    ctx.store.analyses.set_filing_cache("MGMT:ACME", _sample_management("ACME"))

    calls: list[tuple[str, bool]] = []

    def _stub_load_management(ticker: str, *, force: bool = False) -> dict[str, Any]:
        calls.append((ticker, force))
        if ticker == "FAIL":
            raise SecClientError("SEC 503 busy")
        rec = _sample_management(ticker)
        ctx.store.analyses.set_filing_cache(f"MGMT:{ticker}", rec)
        return rec

    services.load_management = _stub_load_management  # type: ignore[method-assign]
    worker = WorkerController(tk_root, poll_ms=5)
    loaded_records: list[dict[str, Any]] = []
    try:
        panel = ManagementPanel(
            tk_root, services, worker, on_loaded=lambda rec: loaded_records.append(rec)
        )
        panel.pack(fill="both", expand=True)

        # Cached MGMT:ACME loads immediately on ticker switch with zero background call.
        panel.set_ticker("ACME")
        assert calls == []
        assert len(panel.events_tree.row_ids()) == 2
        assert len(panel.trades_tree.row_ids()) == 2
        assert len(panel.pvp_tree.row_ids()) == 1
        assert "Form 4 truncated" in panel.errors_var.get()

        # Uncached ticker fetches on background worker and renders on main thread.
        panel.set_ticker("MSFT")
        assert "not loaded yet" in panel.status_var.get()
        assert panel.events_tree.row_ids() == []
        assert panel.load_from_sec(force=True) is not None
        _pump_until_idle(tk_root, worker)
        assert calls == [("MSFT", True)]
        assert len(loaded_records) == 1
        assert len(panel.events_tree.row_ids()) == 2
        assert len(panel.pvp_tree.row_ids()) == 1

        # Background SEC errors re-enable buttons and surface cleanly in status_var.
        panel.set_ticker("FAIL")
        assert panel.load_from_sec(force=False) is not None
        _pump_until_idle(tk_root, worker)
        assert "SEC 503 busy" in panel.status_var.get()
        assert str(panel.load_btn.cget("state")) == "normal"
    finally:
        worker.shutdown()
