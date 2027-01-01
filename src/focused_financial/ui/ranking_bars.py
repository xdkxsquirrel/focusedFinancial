"""Toolbar components (BatchControlBar and RankingFilterBar) for RankingView."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from tkinter import ttk

from focused_financial.ui import ranking_filters as rf


@dataclass(frozen=True)
class BatchBarHandlers:
    """Action callbacks wired from RankingView into BatchControlBar buttons."""

    on_refresh_sp500: Callable[[], object]
    on_screen_sp500: Callable[[], object]
    on_screen_custom: Callable[[], object]
    on_rescore: Callable[[], object]
    on_why: Callable[[], object]
    on_stop: Callable[[], object]


class BatchControlBar(ttk.Frame):
    """Top batch-action toolbar with S&P 500/custom buttons, Stop button, and progress strip."""

    def __init__(self, master: tk.Misc, handlers: BatchBarHandlers) -> None:
        super().__init__(master, style="Card.TFrame", padding=8)
        self.reanalyze_var = tk.BooleanVar(value=False)
        self.progress_var = tk.DoubleVar(value=0.0)
        self.status_var = tk.StringVar(value="Ready.")
        self._build_buttons(handlers)
        self._build_progress()

    def _build_buttons(self, h: BatchBarHandlers) -> None:
        """Create action buttons, Reanalyze All toggle, and Stop button."""
        row = ttk.Frame(self, style="Card.TFrame")
        row.pack(fill="x")
        self.refresh_sp_btn = ttk.Button(
            row, text="Refresh S&P 500 List", command=h.on_refresh_sp500
        )
        self.screen_sp_btn = ttk.Button(
            row, text="Screen S&P 500", style="Accent.TButton", command=h.on_screen_sp500
        )
        self.custom_btn = ttk.Button(
            row, text="Screen Custom Tickers\u2026", command=h.on_screen_custom
        )
        self.rescore_btn = ttk.Button(row, text="Rescore Offline", command=h.on_rescore)
        self.why_btn = ttk.Button(row, text="Why Decision?", command=h.on_why)
        self.stop_btn = ttk.Button(
            row, text="Stop", style="Danger.TButton", command=h.on_stop, state="disabled"
        )
        self._action_btns = (
            self.refresh_sp_btn,
            self.screen_sp_btn,
            self.custom_btn,
            self.rescore_btn,
        )
        for btn in (*self._action_btns, self.why_btn):
            btn.pack(side="left", padx=(0, 6))
        ttk.Checkbutton(
            row, text="Reanalyze All", variable=self.reanalyze_var, style="Card.TCheckbutton"
        ).pack(side="left", padx=4)
        self.stop_btn.pack(side="right")

    def _build_progress(self) -> None:
        """Create determinate progress bar and live ETA/status readout."""
        prog = ttk.Frame(self, style="Card.TFrame")
        prog.pack(fill="x", pady=(6, 0))
        self.progressbar = ttk.Progressbar(
            prog, mode="determinate", maximum=rf.PCT_MAX, variable=self.progress_var, length=240
        )
        self.progressbar.pack(side="left")
        ttk.Label(prog, textvariable=self.status_var, style="CardMuted.TLabel").pack(
            side="left", padx=10
        )

    def set_running(self, running: bool) -> None:
        """Disable batch launchers and enable Stop while a background job is active."""
        state = "disabled" if running else "normal"
        for btn in self._action_btns:
            btn.configure(state=state)
        self.stop_btn.configure(state="normal" if running else "disabled")


class RankingFilterBar(ttk.Frame):
    """Multi-criteria filter bar controlling Universe, Decision, Sector, search, and flags."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        on_universe_change: Callable[[], object],
        on_filter_change: Callable[[], object],
    ) -> None:
        super().__init__(master, style="TFrame")
        self.universe_var = tk.StringVar(value=rf.UNIVERSE_OPTIONS[0])
        self.decision_var = tk.StringVar(value="ALL")
        self.sector_var = tk.StringVar(value="ALL")
        self.query_var = tk.StringVar(value="")
        self.exclude_commodity_var = tk.BooleanVar(value=False)
        self.reviewed_only_var = tk.BooleanVar(value=False)
        self.review_due_only_var = tk.BooleanVar(value=False)
        self.count_var = tk.StringVar(value="")
        self._build_dropdowns(on_universe_change, on_filter_change)
        self._build_search_and_flags(on_filter_change)

    def _build_dropdowns(
        self, on_universe: Callable[[], object], on_filter: Callable[[], object]
    ) -> None:
        """Build Universe, Decision, and dynamic Sector comboboxes."""
        u_box = ttk.Combobox(
            self,
            textvariable=self.universe_var,
            values=rf.UNIVERSE_OPTIONS,
            state="readonly",
            width=11,
        )
        u_box.pack(side="left", padx=(0, 6))
        u_box.bind("<<ComboboxSelected>>", lambda _e: on_universe())
        d_box = ttk.Combobox(
            self,
            textvariable=self.decision_var,
            values=rf.DECISION_OPTIONS,
            state="readonly",
            width=18,
        )
        d_box.pack(side="left", padx=(0, 6))
        d_box.bind("<<ComboboxSelected>>", lambda _e: on_filter())
        self.sector_combo = ttk.Combobox(
            self, textvariable=self.sector_var, values=["ALL"], state="readonly", width=18
        )
        self.sector_combo.pack(side="left", padx=(0, 6))
        self.sector_combo.bind("<<ComboboxSelected>>", lambda _e: on_filter())

    def _build_search_and_flags(self, on_filter: Callable[[], object]) -> None:
        """Build ticker/name search Entry, boolean filter toggles, and row-count readout."""
        ttk.Label(self, text="Search:", style="Muted.TLabel").pack(side="left", padx=(4, 4))
        search = ttk.Entry(self, textvariable=self.query_var, width=16)
        search.pack(side="left", padx=(0, 8))
        search.bind("<KeyRelease>", lambda _e: on_filter())
        for label, var in (
            ("Hide Commodity", self.exclude_commodity_var),
            ("Reviewed Only", self.reviewed_only_var),
            ("Review Due Only", self.review_due_only_var),
        ):
            ttk.Checkbutton(self, text=label, variable=var, command=on_filter).pack(
                side="left", padx=4
            )
        ttk.Label(self, textvariable=self.count_var, style="Muted.TLabel").pack(side="right")

    def set_sectors(self, sectors: Sequence[str]) -> None:
        """Update dynamic sector options while keeping selection valid."""
        self.sector_combo.configure(values=list(sectors))
        if self.sector_var.get() not in sectors:
            self.sector_var.set("ALL")

    def to_filter(self) -> rf.RankingFilter:
        """Build an immutable ``RankingFilter`` from active widget values."""
        universe = "SP500" if self.universe_var.get() == "S&P 500" else "ALL"
        return rf.RankingFilter(
            query=self.query_var.get(),
            universe=universe,
            decision=self.decision_var.get() or "ALL",
            sector=self.sector_var.get() or "ALL",
            exclude_commodity=bool(self.exclude_commodity_var.get()),
            reviewed_only=bool(self.reviewed_only_var.get()),
            review_due_only=bool(self.review_due_only_var.get()),
        )


__all__ = ["BatchBarHandlers", "BatchControlBar", "RankingFilterBar"]
