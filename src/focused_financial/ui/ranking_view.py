"""S&P 500 and custom batch Ranking & Screener view with filters and async progress."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Mapping, Sequence
from tkinter import ttk
from typing import Any

from focused_financial.engine.batch import BatchOptions, BatchProgress
from focused_financial.engine.explain import explain_decision
from focused_financial.engine.index_members import INDEX_NAME as SP500_INDEX
from focused_financial.ui import ranking_filters as rf
from focused_financial.ui.dialogs import CustomTickersDialog, WhyDecisionDialog
from focused_financial.ui.ranking_bars import BatchBarHandlers, BatchControlBar, RankingFilterBar
from focused_financial.ui.services import DesktopServices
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

CustomTickersLauncher = Callable[[tk.Misc], list[str] | None]
WhyDialogLauncher = Callable[[tk.Misc, Mapping[str, Any]], Any]


class RankingView(ttk.Frame):
    """Desktop tab for S&P 500 / custom batch screening, multi-criteria filtering, and ranking."""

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
        self.custom_tickers_launcher: CustomTickersLauncher = lambda parent: CustomTickersDialog(
            parent
        ).show_modal()
        self.why_dialog_launcher: WhyDialogLauncher = WhyDecisionDialog
        self._all_rows: list[dict[str, Any]] = []
        self.batch_bar = BatchControlBar(
            self,
            BatchBarHandlers(
                on_refresh_sp500=self.refresh_sp500,
                on_screen_sp500=self.screen_sp500,
                on_screen_custom=self.screen_custom_tickers,
                on_rescore=self.rescore_offline,
                on_why=self.open_why_decision,
                on_stop=self.stop_batch,
            ),
        )
        self.batch_bar.pack(fill="x", pady=(0, 6))
        self.filter_bar = RankingFilterBar(
            self,
            on_universe_change=self.refresh_table,
            on_filter_change=self.apply_filters,
        )
        self.filter_bar.pack(fill="x", pady=(0, 6))
        self.table = SortableTreeview(self, rf.RANKING_COLS, on_activate=self._on_open_ticker)
        self.table.pack(fill="both", expand=True)
        self.refresh_table()

    def refresh_table(self) -> list[dict[str, Any]]:
        """Reload ranked summaries from ``DesktopServices`` and re-apply UI filters."""
        idx_name = SP500_INDEX if self.filter_bar.universe_var.get() == "S&P 500" else None
        self._all_rows = self._services.list_ranked(index_name=idx_name)
        self.filter_bar.set_sectors(rf.collect_sectors(self._all_rows))
        return self.apply_filters()

    def apply_filters(self) -> list[dict[str, Any]]:
        """Filter cached summary rows via ``filter_ranked_rows`` and refresh the Treeview."""
        filtered = rf.filter_ranked_rows(self._all_rows, self.filter_bar.to_filter())
        self.table.set_rows(rf.ranked_tree_rows(filtered))
        self.filter_bar.count_var.set(f"Showing {len(filtered)} of {len(self._all_rows)} companies")
        return filtered

    def refresh_sp500(self) -> int | None:
        """Fetch S&P 500 constituents in the background without blocking Tk."""
        self.batch_bar.set_running(True)
        self.batch_bar.progress_var.set(0.0)
        self.batch_bar.status_var.set("Refreshing S&P 500 constituent list\u2026")
        callbacks = WorkerCallbacks(
            on_complete=self._on_sp500_refreshed,
            on_error=self._on_worker_error,
            on_cancel=self._on_batch_cancelled,
        )
        job_id = self._worker.submit(lambda _ctx: self._services.refresh_sp500(), callbacks)
        if job_id is None:
            self.batch_bar.set_running(False)
            self.batch_bar.status_var.set("Another background task is already running.")
        return job_id

    def _on_sp500_refreshed(self, event: CompletedEvent) -> None:
        """Handle S&P 500 constituent refresh completion on the main thread."""
        self.batch_bar.set_running(False)
        self.batch_bar.progress_var.set(rf.PCT_MAX)
        count, source = event.value
        self.batch_bar.status_var.set(f"Loaded {count} S&P 500 constituents from {source}.")
        self.refresh_table()

    def start_batch(self, tickers: Sequence[str]) -> int | None:
        """Start an asynchronous, cancellable chunked batch screen via ``WorkerController``."""
        clean = [t.strip() for t in tickers if t and t.strip()]
        if not clean:
            self.batch_bar.status_var.set("No tickers provided for batch screening.")
            return None
        reanalyze = bool(self.batch_bar.reanalyze_var.get())
        self.batch_bar.set_running(True)
        self.batch_bar.progress_var.set(0.0)
        self.batch_bar.status_var.set(f"Starting batch screen for {len(clean)} tickers\u2026")

        def _task(ctx: TaskContext) -> BatchProgress:
            opts = BatchOptions(reanalyze=reanalyze, on_progress=lambda s: ctx.report("", s))
            return self._services.run_batch_screen(clean, options=opts, cancel=ctx.cancel)

        callbacks = WorkerCallbacks(
            on_progress=self._on_batch_progress,
            on_complete=self._on_batch_complete,
            on_error=self._on_worker_error,
            on_cancel=self._on_batch_cancelled,
        )
        job_id = self._worker.submit(_task, callbacks)
        if job_id is None:
            self.batch_bar.set_running(False)
            self.batch_bar.status_var.set("Another background task is already running.")
        return job_id

    def screen_sp500(self) -> int | None:
        """Launch a batch screen across all stored S&P 500 tickers."""
        tickers = self._services.sp500_tickers()
        if not tickers:
            msg = "No S&P 500 constituents saved yet \u2014 click Refresh S&P 500 List."
            self.batch_bar.status_var.set(msg)
            return None
        return self.start_batch(tickers)

    def screen_custom_tickers(self) -> int | None:
        """Prompt for custom tickers via ``CustomTickersDialog`` and start a batch screen."""
        tickers = self.custom_tickers_launcher(self)
        return self.start_batch(tickers) if tickers else None

    def stop_batch(self) -> bool:
        """Signal cooperative cancellation to the running batch worker."""
        stopped = self._worker.cancel()
        if stopped:
            self.batch_bar.status_var.set("Stopping batch after in-flight tickers complete\u2026")
        return stopped

    def rescore_offline(self) -> int:
        """Recompute stored investability scores offline and refresh the ranked table."""
        count = self._services.rescore(only_outdated=False)
        self.refresh_table()
        self.batch_bar.status_var.set(f"Rescored {count} stored analyses offline.")
        return count

    def open_why_decision(self) -> bool:
        """Open ``WhyDecisionDialog`` for the currently selected table row."""
        ticker = self.table.selected_id()
        if not ticker:
            self.batch_bar.status_var.set("Select a company row to inspect its decision.")
            return False
        analysis = self._services.get_analysis(ticker)
        if analysis is None:
            self.batch_bar.status_var.set(f"No stored analysis found for {ticker}.")
            return False
        exp = analysis.get("explanation") or explain_decision(analysis)
        self.why_dialog_launcher(self, exp)
        return True

    def _on_batch_progress(self, event: ProgressEvent) -> None:
        """Update progressbar and ETA status line from a BatchProgress snapshot."""
        if isinstance(event.payload, BatchProgress):
            pct, text = rf.format_batch_status(event.payload)
            self.batch_bar.progress_var.set(pct)
            self.batch_bar.status_var.set(text)

    def _on_batch_complete(self, event: CompletedEvent) -> None:
        """Finalize UI state and reload ranked table after batch completion."""
        self.batch_bar.set_running(False)
        if isinstance(event.value, BatchProgress):
            pct, text = rf.format_batch_status(event.value)
            self.batch_bar.progress_var.set(pct)
            self.batch_bar.status_var.set(text)
        self.refresh_table()

    def _on_batch_cancelled(self, event: CancelledEvent) -> None:
        """Finalize UI state and reload partial results after cooperative Stop."""
        self.batch_bar.set_running(False)
        if isinstance(event.value, BatchProgress):
            pct, text = rf.format_batch_status(event.value)
            self.batch_bar.progress_var.set(pct)
            self.batch_bar.status_var.set(text)
        else:
            self.batch_bar.status_var.set("Batch screening stopped.")
        self.refresh_table()

    def _on_worker_error(self, event: ErrorEvent) -> None:
        """Surface background worker error messages cleanly without blocking dialogs."""
        self.batch_bar.set_running(False)
        self.batch_bar.status_var.set(f"Error: {event.message}")


__all__ = ["CustomTickersLauncher", "RankingView", "WhyDialogLauncher"]
