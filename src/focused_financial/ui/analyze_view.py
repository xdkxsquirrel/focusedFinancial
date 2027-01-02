"""Analyze Company view composing banner, KPIs, gate audits, and 7 detail sub-tabs."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Mapping
from pathlib import Path
from tkinter import ttk
from typing import Any

from focused_financial.engine.dividend_screen import dividend_row_fields
from focused_financial.engine.explain import explain_decision
from focused_financial.engine.filings import normalize_ticker
from focused_financial.engine.judgment import summarize_reviews
from focused_financial.ui.analyze_header import AnalyzeBarHandlers, AnalyzeHeader
from focused_financial.ui.charts_panel import ChartsPanel
from focused_financial.ui.dialogs import WhyDecisionDialog
from focused_financial.ui.gate_panels import GateAuditPanels
from focused_financial.ui.judgment_management_rows import analysis_basis
from focused_financial.ui.judgment_panel import JudgmentPanel
from focused_financial.ui.management_panel import ManagementPanel
from focused_financial.ui.research_audit_tabs import AuditLogAndExportPanel, BigFiveAndFlagsPanel
from focused_financial.ui.score_history_tabs import FinancialHistoryPanel, ScoreBreakdownPanel
from focused_financial.ui.services import DesktopServices
from focused_financial.ui.valuation_panel import ValuationPanel
from focused_financial.ui.worker import (
    CompletedEvent,
    ErrorEvent,
    ProgressEvent,
    WorkerCallbacks,
    WorkerController,
)

WhyDialogLauncher = Callable[[tk.Misc, Mapping[str, Any]], Any]


class AnalyzeView(ttk.Frame):
    """Unified single-company workstation composing header, gates, and 7 detail sub-tabs."""

    def __init__(
        self,
        master: tk.Misc,
        services: DesktopServices,
        worker: WorkerController,
        *,
        on_data_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master, style="TFrame", padding=8)
        self._services = services
        self._worker = worker
        self._on_data_changed = on_data_changed
        self.why_dialog_launcher: WhyDialogLauncher = WhyDecisionDialog
        self._result: dict[str, Any] | None = None
        self.header = AnalyzeHeader(
            self,
            AnalyzeBarHandlers(
                on_analyze=lambda force: self.analyze_ticker(force=force),
                on_why=self.open_why_decision,
                on_export=self.export_worksheet,
            ),
        )
        self.header.pack(fill="x")
        self.gate_panels = GateAuditPanels(
            self, services, on_manual_changed=self._on_manual_changed
        )
        self.gate_panels.pack(fill="x", pady=(0, 6))
        self._build_detail_tabs()
        self.clear()

    def _build_detail_tabs(self) -> None:
        """Build the 7-tab Company Detail ttk.Notebook wiring all sub-panels."""
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)
        self.valuation_panel = ValuationPanel(
            self.notebook, self._services, on_recalculated=self._on_recalculated
        )
        self.score_panel = ScoreBreakdownPanel(self.notebook)
        self.jm_notebook = ttk.Notebook(self.notebook)
        self.judgment_panel = JudgmentPanel(
            self.jm_notebook, self._services, on_changed=self._on_judgment_changed
        )
        self.management_panel = ManagementPanel(
            self.jm_notebook, self._services, self._worker, on_loaded=self._on_management_loaded
        )
        self.jm_notebook.add(self.judgment_panel, text="Qualitative Judgment")
        self.jm_notebook.add(self.management_panel, text="SEC Management (8-K / Form 4 / PvP)")
        self.big5_panel = BigFiveAndFlagsPanel(self.notebook)
        self.history_panel = FinancialHistoryPanel(self.notebook)
        self.charts_panel = ChartsPanel(self.notebook)
        self.audit_panel = AuditLogAndExportPanel(self.notebook, self._services)
        tabs = (
            (self.valuation_panel, "Valuation"),
            (self.score_panel, "Score Breakdown"),
            (self.jm_notebook, "Judgment & Management"),
            (self.big5_panel, "Big Five & Red Flags"),
            (self.history_panel, "10-Year History"),
            (self.charts_panel, "Charts"),
            (self.audit_panel, "Audit Log & Export"),
        )
        for widget, label in tabs:
            self.notebook.add(widget, text=label)

    def _judgment_summary(self, result: Mapping[str, Any]) -> dict[str, Any] | None:
        """Summarize stored qualitative reviews + cached 8-K events for ``result``."""
        ticker = str(result.get("ticker") or "")
        if not ticker:
            return None
        reviews = self._services.list_judgments(ticker)
        if not reviews:
            return None
        cached = self._services.cached_management(ticker)
        events = cached.get("events") if isinstance(cached, Mapping) else ()
        return summarize_reviews(reviews, current_basis=analysis_basis(result), events=events or ())

    def _dividend_yield_for(self, result: Mapping[str, Any]) -> float | None:
        """Resolve stored smart dividend yield for ``result`` without duplicating math."""
        ticker = str(result.get("ticker") or "")
        if not ticker:
            return None
        div_rec = self._services.store.screening.dividends().get(ticker)
        price = result.get("price")
        px = float(price) if isinstance(price, (int, float)) else None
        fields = dividend_row_fields(div_rec, px, str(result.get("analyzed_at") or "") or None)
        yld = fields.get("dividend_yield")
        return float(yld) if isinstance(yld, (int, float)) else None

    def open_ticker(self, ticker: str, *, auto_analyze: bool = True) -> None:
        """Load stored analysis for ``ticker`` or launch background SEC analysis."""
        sym = normalize_ticker(ticker)
        if not sym:
            return
        self.header.ticker_var.set(sym)
        stored = self._services.get_analysis(sym)
        if stored is not None:
            self.display_analysis(stored)
            self.header.status_var.set(f"Loaded stored analysis for {sym}.")
            return
        if auto_analyze:
            self.analyze_ticker(sym, force=False)
        else:
            self.clear()
            self.header.ticker_var.set(sym)
            self.header.status_var.set(f"No stored analysis for {sym}.")

    def analyze_ticker(self, ticker: str | None = None, *, force: bool = False) -> int | None:
        """Run end-to-end SEC analysis for ``ticker`` on a background worker thread."""
        sym = normalize_ticker(ticker if ticker is not None else self.header.ticker_var.get())
        if not sym:
            self.header.status_var.set("Enter a valid ticker symbol to analyze.")
            return None
        self.header.ticker_var.set(sym)
        self.header.set_busy(True)
        self.header.status_var.set(f"Analyzing {sym} from SEC EDGAR\u2026")
        callbacks = WorkerCallbacks(
            on_progress=self._on_progress,
            on_complete=self._on_analyze_complete,
            on_error=self._on_analyze_error,
            on_cancel=lambda _ev: self.header.set_busy(False),
        )
        job_id = self._worker.submit(
            lambda ctx: self._services.analyze(sym, force=force, progress_cb=ctx.report), callbacks
        )
        if job_id is None:
            self.header.set_busy(False)
            self.header.status_var.set("Another background task is already running.")
        return job_id

    def refresh_banner(self) -> None:
        """Re-render decision banner & KPIs incorporating latest Part A qualitative judgment."""
        if not self._result:
            self.header.clear()
            return
        summary = self._judgment_summary(self._result)
        self.header.render(self._result, summary, self._dividend_yield_for(self._result))

    def display_analysis(self, result: Mapping[str, Any]) -> None:
        """Populate banner, KPIs, gate cards, and all 7 detail sub-tabs from ``result``."""
        self._result = dict(result)
        ticker = str(self._result.get("ticker") or "")
        self.header.ticker_var.set(ticker)
        self.refresh_banner()
        self.gate_panels.load_analysis(self._result)
        self.valuation_panel.load_analysis(self._result)
        self.score_panel.load_analysis(self._result)
        self.judgment_panel.load_analysis(self._result)
        self.management_panel.set_ticker(ticker)
        self.big5_panel.load_analysis(self._result)
        self.history_panel.load_analysis(self._result)
        self.charts_panel.load_analysis(self._result)
        self.audit_panel.load_analysis(
            self._result, self._services.history(ticker) if ticker else ()
        )

    def open_why_decision(self) -> bool:
        """Open ``WhyDecisionDialog`` with live plain-English explanation (incl. judgment)."""
        if not self._result:
            self.header.status_var.set("Analyze a company before viewing decision explanation.")
            return False
        exp = explain_decision(self._result, judgment=self._judgment_summary(self._result))
        self.why_dialog_launcher(self, exp)
        return True

    def export_worksheet(self) -> Path | None:
        """Export the active company's Section 15 Markdown worksheet."""
        dest = self.audit_panel.export_worksheet()
        if self.audit_panel.status_var.get():
            self.header.status_var.set(self.audit_panel.status_var.get())
        return dest

    def _notify_changed(self) -> None:
        """Notify parent MainWindow tabs (Ranking/Dividends) to refresh after edits."""
        if self._on_data_changed is not None:
            self._on_data_changed()

    def _on_progress(self, event: ProgressEvent) -> None:
        """Display background SEC analysis progress messages on the main Tk thread."""
        if event.message:
            self.header.status_var.set(event.message)

    def _on_analyze_complete(self, event: CompletedEvent) -> None:
        """Render completed analysis across all panels and notify sibling views."""
        self.header.set_busy(False)
        if isinstance(event.value, Mapping):
            self.display_analysis(event.value)
            self.header.status_var.set(f"Analysis complete for {event.value.get('ticker', '')}.")
            self._notify_changed()

    def _on_analyze_error(self, event: ErrorEvent) -> None:
        """Re-enable controls and surface SEC/analysis errors inline."""
        self.header.set_busy(False)
        self.header.status_var.set(f"Analysis error: {event.message}")

    def _on_recalculated(self, updated: dict[str, Any]) -> None:
        """Refresh banner, KPIs, score, charts, and audit log live after offline recalculation."""
        self._result = dict(updated)
        ticker = str(self._result.get("ticker") or "")
        self.refresh_banner()
        self.score_panel.load_analysis(self._result)
        self.charts_panel.load_analysis(self._result)
        self.audit_panel.load_analysis(
            self._result, self._services.history(ticker) if ticker else ()
        )
        self.header.status_var.set(f"Recalculated {ticker} offline.")
        self._notify_changed()

    def _on_judgment_changed(self) -> None:
        """Refresh effective Part A decision banner immediately after saving/deleting a review."""
        self.refresh_banner()
        self._notify_changed()

    def _on_management_loaded(self, _record: dict[str, Any]) -> None:
        """Refresh JudgmentPanel review-due 8-K indicators and banner after SEC management load."""
        self.judgment_panel.refresh_reviews()
        self.refresh_banner()

    def _on_manual_changed(self) -> None:
        """Re-run background analysis after saving or clearing a manual gate override."""
        if self._result and self._result.get("ticker"):
            self.analyze_ticker(str(self._result["ticker"]), force=True)

    def clear(self) -> None:
        """Reset header, gate cards, and all 7 detail sub-tabs to an empty idle state."""
        self._result = None
        self.header.clear()
        self.gate_panels.clear()
        self.valuation_panel.clear()
        self.score_panel.load_analysis(None)
        self.judgment_panel.clear()
        self.management_panel.clear()
        self.big5_panel.load_analysis(None)
        self.history_panel.load_analysis(None)
        self.charts_panel.clear()
        self.audit_panel.load_analysis(None)


__all__ = ["AnalyzeView", "WhyDialogLauncher"]
