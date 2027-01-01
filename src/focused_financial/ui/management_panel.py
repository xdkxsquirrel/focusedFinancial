"""On-demand SEC management evidence panel (8-K events, Form 4 trades, DEF 14A PvP)."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Mapping, Sequence
from tkinter import ttk
from typing import Any

from focused_financial.engine.util import fmt_money
from focused_financial.ui.judgment_management_rows import (
    EVENT_COLS,
    PVP_COLS,
    TRADE_COLS,
    event_rows,
    pvp_rows,
    trade_rows,
)
from focused_financial.ui.services import DesktopServices
from focused_financial.ui.widgets import ColumnSpec, ScrollableFrame, SortableTreeview, StatCard
from focused_financial.ui.worker import (
    CompletedEvent,
    ErrorEvent,
    WorkerCallbacks,
    WorkerController,
)

TABLE_HEIGHT: int = 6  # Visible rows per SEC management evidence table.


class ManagementPanel(ttk.Frame):
    """On-demand SEC 8-K, Form 4 insider trading, and DEF 14A PvP viewer."""

    def __init__(
        self,
        master: tk.Misc,
        services: DesktopServices,
        worker: WorkerController,
        *,
        on_loaded: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        super().__init__(master, style="TFrame")
        self._services = services
        self._worker = worker
        self._on_loaded = on_loaded
        self._ticker: str | None = None
        self.status_var = tk.StringVar(value="")
        self.errors_var = tk.StringVar(value="")
        scroll = ScrollableFrame(self)
        scroll.pack(fill="both", expand=True)
        body = scroll.body
        self._build_header(body)
        self._build_kpis(body)
        self._build_tables(body)
        self.clear()

    def _build_header(self, parent: ttk.Frame) -> None:
        """Build on-demand Load / Force Refresh controls and partial-error note strip."""
        bar = ttk.Frame(parent, style="TFrame", padding=(6, 6, 6, 2))
        bar.pack(fill="x")
        ttk.Label(bar, text="SEC Management Evidence", style="Heading.TLabel").pack(side="left")
        self.refresh_btn = ttk.Button(
            bar, text="Force Refresh", command=lambda: self.load_from_sec(force=True)
        )
        self.refresh_btn.pack(side="right")
        self.load_btn = ttk.Button(
            bar,
            text="Load SEC 8-K / Form 4 / Proxy PvP",
            style="Accent.TButton",
            command=lambda: self.load_from_sec(force=False),
        )
        self.load_btn.pack(side="right", padx=(0, 6))
        ttk.Label(parent, textvariable=self.status_var, style="Muted.TLabel").pack(
            anchor="w", padx=6
        )
        ttk.Label(parent, textvariable=self.errors_var, style="Muted.TLabel").pack(
            anchor="w", padx=6, pady=(0, 4)
        )

    def _build_kpis(self, parent: ttk.Frame) -> None:
        """Build 4 Form 4 insider trading summary KPI cards."""
        row = ttk.Frame(parent, style="TFrame", padding=(6, 2))
        row.pack(fill="x")
        self.buys_card = StatCard(row, "Open-Market Buys (12m)")
        self.planned_card = StatCard(row, "Planned 10b5-1 Sales")
        self.discretionary_card = StatCard(row, "Discretionary Sales")
        self.ceo_net_card = StatCard(row, "CEO Net (12m)")
        cards = (self.buys_card, self.planned_card, self.discretionary_card, self.ceo_net_card)
        for idx, card in enumerate(cards):
            card.grid(row=0, column=idx, sticky="ew", padx=(0 if idx == 0 else 6, 0))
            row.columnconfigure(idx, weight=1)

    def _build_tables(self, parent: ttk.Frame) -> None:
        """Build 8-K Events, Form 4 Trades, and DEF 14A Pay-vs-Performance tables."""
        self.events_tree = self._table_box(parent, "5-Year SEC Form 8-K Events", EVENT_COLS)
        self.trades_tree = self._table_box(parent, "12-Month Form 4 Open-Market Trades", TRADE_COLS)
        self.pvp_tree = self._table_box(parent, "DEF 14A Pay-versus-Performance", PVP_COLS)

    def _table_box(
        self, parent: ttk.Frame, title: str, cols: Sequence[ColumnSpec]
    ) -> SortableTreeview:
        """Create one titled LabelFrame wrapping a dark SortableTreeview."""
        box = ttk.LabelFrame(parent, text=title, padding=6)
        box.pack(fill="x", padx=6, pady=4)
        tree = SortableTreeview(box, cols)
        tree.tree.configure(height=TABLE_HEIGHT)
        tree.pack(fill="x")
        return tree

    def _set_busy(self, busy: bool) -> None:
        """Toggle SEC fetch buttons while a background load is active."""
        state = "disabled" if busy else "normal"
        self.load_btn.configure(state=state)
        self.refresh_btn.configure(state=state)

    def set_ticker(self, ticker: str | None) -> None:
        """Switch active company and immediately display cached ``MGMT:<ticker>`` if stored."""
        self._ticker = ticker.strip().upper() if ticker else None
        if not self._ticker:
            self.clear()
            return
        cached = self._services.cached_management(self._ticker)
        if cached is not None:
            self.render_record(cached)
        else:
            self.render_record(None)
            self.status_var.set(f"{self._ticker}: not loaded yet \u2014 click Load to fetch SEC.")

    def load_from_sec(self, *, force: bool = False) -> int | None:
        """Fetch 8-K, Form 4, and DEF 14A PvP data on a background worker thread."""
        if not self._ticker:
            self.status_var.set("Analyze a company before loading SEC management evidence.")
            return None
        sym = self._ticker
        self._set_busy(True)
        self.status_var.set(f"Loading SEC management evidence for {sym}\u2026")
        callbacks = WorkerCallbacks(
            on_complete=lambda ev: self._handle_complete(sym, ev),
            on_error=self._handle_error,
            on_cancel=lambda _ev: self._set_busy(False),
        )
        job_id = self._worker.submit(
            lambda _ctx: self._services.load_management(sym, force=force), callbacks
        )
        if job_id is None:
            self._set_busy(False)
            self.status_var.set("Another background task is already running.")
        return job_id

    def _handle_complete(self, sym: str, event: CompletedEvent) -> None:
        """Render fetched management payload on the Tk main thread if ticker is still active."""
        self._set_busy(False)
        if isinstance(event.value, Mapping):
            if sym == self._ticker:
                self.render_record(event.value)
            if self._on_loaded is not None:
                self._on_loaded(dict(event.value))

    def _handle_error(self, event: ErrorEvent) -> None:
        """Surface background SEC fetch errors cleanly on the Tk main thread."""
        self._set_busy(False)
        self.status_var.set(f"SEC management load failed: {event.message}")

    def _render_insiders(self, insiders: Mapping[str, Any] | None) -> None:
        """Update the four Form 4 KPI cards and insider trades table."""
        cards = (self.buys_card, self.planned_card, self.discretionary_card, self.ceo_net_card)
        if not isinstance(insiders, Mapping):
            for card in cards:
                card.update_value("\u2014", "")
            self.trades_tree.set_rows([])
            return
        self.buys_card.update_value(
            fmt_money(insiders.get("buy_value")), f"{insiders.get('buyers', 0)} buyers", "pass"
        )
        self.planned_card.update_value(
            fmt_money(insiders.get("planned_sell_value")), "Rule 10b5-1", "info"
        )
        self.discretionary_card.update_value(
            fmt_money(insiders.get("discretionary_sell_value")),
            f"{insiders.get('sellers', 0)} sellers",
            "warn",
        )
        ceo_buy = float(insiders.get("ceo_buy_value") or 0.0)
        ceo_sell = float(insiders.get("ceo_sell_value") or 0.0)
        ceo_net = ceo_buy - ceo_sell
        ceo_tone = "pass" if ceo_net > 0 else ("fail" if ceo_net < 0 else "info")
        self.ceo_net_card.update_value(fmt_money(ceo_net), "Buy minus sell", ceo_tone)
        self.trades_tree.set_rows(trade_rows(insiders))

    def render_record(self, record: Mapping[str, Any] | None) -> None:
        """Render a complete or empty management evidence payload across all tables."""
        if not record:
            self._render_insiders(None)
            self.events_tree.set_rows([])
            self.pvp_tree.set_rows([])
            self.errors_var.set("")
            return
        fetched = str(record.get("fetched_at") or "")[:19].replace("T", " ")
        self.status_var.set(f"{self._ticker or ''} SEC management evidence loaded ({fetched} UTC).")
        errors = [str(err) for err in (record.get("errors") or ())]
        self.errors_var.set("Partial SEC warnings: " + " | ".join(errors) if errors else "")
        self.events_tree.set_rows(event_rows(record.get("events") or ()))
        self._render_insiders(record.get("insiders"))
        self.pvp_tree.set_rows(pvp_rows(record.get("pvp") or ()))

    def clear(self) -> None:
        """Clear active ticker, KPI cards, tables, and status messages."""
        self._ticker = None
        self.status_var.set("No company selected.")
        self.render_record(None)


__all__ = ["ManagementPanel"]
