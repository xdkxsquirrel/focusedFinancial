"""Dividend ETFs (SCHD/VIG/VYM) desktop screener view with N-PORT refresh and detail strip."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Mapping, Sequence
from tkinter import ttk
from typing import Any

from focused_financial.engine.batch import BatchOptions, BatchProgress
from focused_financial.engine.dividend_universe import INDEX_NAME as DIVIDEND_INDEX
from focused_financial.ui import dividends_format as df
from focused_financial.ui.dialogs import UnmatchedHoldingsDialog
from focused_financial.ui.dividends_bars import (
    DividendActionBar,
    DividendBarHandlers,
    DividendFilterBar,
)
from focused_financial.ui.ranking_filters import format_batch_status
from focused_financial.ui.services import DesktopServices
from focused_financial.ui.theme import DARK_PALETTE, FONT_BODY
from focused_financial.ui.widgets import SortableTreeview
from focused_financial.ui.worker import (
    CancelledEvent,
    CompletedEvent,
    ErrorEvent,
    ProgressEvent,
    TaskContext,
    WorkerCallbacks,
    WorkerController,
)

UnmatchedLauncher = Callable[[tk.Misc, Sequence[Mapping[str, Any]]], Any]

DETAIL_HEIGHT: int = 4  # Compact bottom detail strip height for dividend notes & 10-K checks.


class DividendsView(ttk.Frame):
    """SCHD/VIG/VYM dividend ETF screener with N-PORT refresh, filters, and cross-check strip."""

    def __init__(
        self,
        master: tk.Misc,
        services: DesktopServices,
        worker: WorkerController,
        on_open_ticker: Callable[[str], None],
    ) -> None:
        super().__init__(master, style="TFrame", padding=8)
        self._services = services
        self._worker = worker
        self._on_open_ticker = on_open_ticker
        self.unmatched_launcher: UnmatchedLauncher = UnmatchedHoldingsDialog
        self._all_rows: list[dict[str, Any]] = []
        self._row_by_ticker: dict[str, dict[str, Any]] = {}
        self._unmatched: list[dict[str, Any]] = []
        self.action_bar = DividendActionBar(
            self,
            DividendBarHandlers(
                on_refresh=self.refresh_universe,
                on_analyze=self.analyze_holdings,
                on_unmatched=self.open_unmatched_dialog,
                on_stop=self.stop_task,
            ),
        )
        self.action_bar.pack(fill="x", pady=(0, 6))
        self.filter_bar = DividendFilterBar(self, on_filter_change=self.apply_filters)
        self.filter_bar.pack(fill="x", pady=(0, 6))
        self._build_table_and_detail()
        self.refresh_table()

    def _build_table_and_detail(self) -> None:
        """Build the main sortable dividend table and bottom dividend detail strip."""
        self.table = SortableTreeview(
            self,
            df.DIVIDEND_COLS,
            on_activate=self._on_open_ticker,
            on_select=self._on_select_ticker,
        )
        self.table.pack(fill="both", expand=True)
        box = ttk.LabelFrame(self, text="Selected Holding Dividend Details & 10-K Check", padding=6)
        box.pack(fill="x", pady=(6, 0))
        self.detail_text = tk.Text(
            box,
            height=DETAIL_HEIGHT,
            wrap="word",
            bg=DARK_PALETTE.surface,
            fg=DARK_PALETTE.text,
            font=FONT_BODY,
            relief="flat",
            state="disabled",
        )
        self.detail_text.pack(fill="x")

    def _set_detail(self, text: str) -> None:
        """Replace read-only text in the bottom dividend detail strip."""
        self.detail_text.configure(state="normal")
        self.detail_text.delete("1.0", "end")
        self.detail_text.insert("1.0", text)
        self.detail_text.configure(state="disabled")

    def _on_select_ticker(self, ticker: str | None) -> None:
        """Update bottom detail strip when a dividend table row is selected."""
        row = self._row_by_ticker.get(ticker) if ticker else None
        self._set_detail(df.format_dividend_detail(row))

    def refresh_table(self) -> list[dict[str, Any]]:
        """Reload stored N-PORT metadata and ranked DIVIDEND holdings from DesktopServices."""
        meta_text, self._unmatched = df.format_universe_meta(
            self._services.dividend_universe_info()
        )
        self.filter_bar.meta_var.set(meta_text)
        self.action_bar.set_unmatched_count(len(self._unmatched))
        self._all_rows = self._services.list_ranked(index_name=DIVIDEND_INDEX)
        self._row_by_ticker = {str(r.get("ticker") or ""): r for r in self._all_rows}
        return self.apply_filters()

    def apply_filters(self) -> list[dict[str, Any]]:
        """Filter stored DIVIDEND holdings by yield, ETF, decision, and search text."""
        filtered = df.filter_dividend_rows(
            self._all_rows,
            min_yield=df.parse_min_yield_pct(self.filter_bar.min_yield_var.get()),
            fund=self.filter_bar.fund_var.get(),
            query=self.filter_bar.query_var.get(),
            decision=self.filter_bar.decision_var.get(),
        )
        self.table.set_rows(df.dividend_tree_rows(filtered))
        self.filter_bar.count_var.set(
            f"Showing {len(filtered)} of {len(self._all_rows)} dividend holdings"
        )
        self._on_select_ticker(self.table.selected_id())
        return filtered

    def open_unmatched_dialog(self) -> bool:
        """Open ``UnmatchedHoldingsDialog`` showing unconfirmed N-PORT ETF holdings."""
        self.unmatched_launcher(self, self._unmatched)
        return True

    def refresh_universe(self) -> int | None:
        """Refresh SCHD/VIG/VYM N-PORT holdings and dividend assessments in the background."""
        self.action_bar.set_running(True)
        self.action_bar.progress_var.set(0.0)
        self.action_bar.status_var.set("Refreshing SCHD / VIG / VYM N-PORT holdings\u2026")
        callbacks = WorkerCallbacks(
            on_progress=self._on_progress,
            on_complete=self._on_refresh_complete,
            on_error=self._on_error,
            on_cancel=self._on_cancelled,
        )
        job_id = self._worker.submit(
            lambda ctx: self._services.refresh_dividends(progress_cb=ctx.report), callbacks
        )
        if job_id is None:
            self.action_bar.set_running(False)
            self.action_bar.status_var.set("Another background task is already running.")
        return job_id

    def analyze_holdings(self) -> int | None:
        """Analyze qualifying saved dividend holdings and run 10-K cross-check finish."""
        tickers = self._services.saved_dividends()
        if not tickers:
            msg = "No qualifying dividend holdings saved \u2014 click Refresh first."
            self.action_bar.status_var.set(msg)
            return None
        self.action_bar.set_running(True)
        self.action_bar.progress_var.set(0.0)
        self.action_bar.status_var.set(
            f"Analyzing {len(tickers)} qualifying dividend holdings\u2026"
        )

        def _task(ctx: TaskContext) -> tuple[BatchProgress, int]:
            opts = BatchOptions(on_progress=lambda s: ctx.report("", s))
            prog = self._services.run_batch_screen(tickers, options=opts, cancel=ctx.cancel)
            finished = self._services.finish_dividends(tickers)
            return prog, finished

        callbacks = WorkerCallbacks(
            on_progress=self._on_progress,
            on_complete=self._on_analyze_complete,
            on_error=self._on_error,
            on_cancel=self._on_cancelled,
        )
        job_id = self._worker.submit(_task, callbacks)
        if job_id is None:
            self.action_bar.set_running(False)
            self.action_bar.status_var.set("Another background task is already running.")
        return job_id

    def stop_task(self) -> bool:
        """Signal cooperative cancellation to the running dividend worker."""
        stopped = self._worker.cancel()
        if stopped:
            self.action_bar.status_var.set("Stopping dividend screen\u2026")
        return stopped

    def _on_progress(self, event: ProgressEvent) -> None:
        """Render either text status or BatchProgress snapshots on the main Tk thread."""
        if isinstance(event.payload, BatchProgress):
            pct, text = format_batch_status(event.payload)
            self.action_bar.progress_var.set(pct)
            self.action_bar.status_var.set(text)
        elif event.message:
            self.action_bar.status_var.set(event.message)

    def _on_refresh_complete(self, event: CompletedEvent) -> None:
        """Handle N-PORT refresh completion and reload table & unmatched count."""
        self.action_bar.set_running(False)
        self.action_bar.progress_var.set(df.PCT_SCALE)
        todo, info = event.value
        unmatched_n = len(info.get("unmatched") or ())
        self.action_bar.status_var.set(
            f"Refreshed ETF holdings: {len(todo)} qualifying ({unmatched_n} unmatched)."
        )
        self.refresh_table()

    def _on_analyze_complete(self, event: CompletedEvent) -> None:
        """Handle batch analysis + 10-K cross-check completion."""
        self.action_bar.set_running(False)
        prog, finished = event.value
        pct, text = format_batch_status(prog)
        self.action_bar.progress_var.set(pct)
        self.action_bar.status_var.set(f"{text} Cross-checked {finished} with 10-K filings.")
        self.refresh_table()

    def _on_cancelled(self, _event: CancelledEvent) -> None:
        """Handle cooperative Stop cancellation and reload partial results."""
        self.action_bar.set_running(False)
        self.action_bar.status_var.set("Dividend task stopped.")
        self.refresh_table()

    def _on_error(self, event: ErrorEvent) -> None:
        """Surface background errors cleanly without blocking dialogs."""
        self.action_bar.set_running(False)
        self.action_bar.status_var.set(f"Error: {event.message}")


__all__ = ["DividendsView", "UnmatchedLauncher"]
