"""Toolbar components (DividendActionBar and DividendFilterBar) for DividendsView."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from tkinter import ttk

from focused_financial.ui import dividends_format as df
from focused_financial.ui.ranking_filters import DECISION_OPTIONS


@dataclass(frozen=True)
class DividendBarHandlers:
    """Action callbacks wired from DividendsView into DividendActionBar."""

    on_refresh: Callable[[], object]
    on_analyze: Callable[[], object]
    on_unmatched: Callable[[], object]
    on_stop: Callable[[], object]


class DividendActionBar(ttk.Frame):
    """Top N-PORT refresh, batch analysis, unmatched holdings, Stop, and progress bar."""

    def __init__(self, master: tk.Misc, handlers: DividendBarHandlers) -> None:
        super().__init__(master, style="Card.TFrame", padding=8)
        self.progress_var = tk.DoubleVar(value=0.0)
        self.status_var = tk.StringVar(value="Ready.")
        top = ttk.Frame(self, style="Card.TFrame")
        top.pack(fill="x")
        self.refresh_btn = ttk.Button(
            top,
            text="Refresh SCHD / VIG / VYM (N-PORT)",
            style="Accent.TButton",
            command=handlers.on_refresh,
        )
        self.analyze_btn = ttk.Button(
            top, text="Analyze Qualifying Holdings", command=handlers.on_analyze
        )
        self.unmatched_btn = ttk.Button(
            top, text="View Unmatched Holdings (0)", command=handlers.on_unmatched
        )
        self.stop_btn = ttk.Button(
            top, text="Stop", style="Danger.TButton", command=handlers.on_stop, state="disabled"
        )
        self._action_btns = (self.refresh_btn, self.analyze_btn)
        self.refresh_btn.pack(side="left", padx=(0, 6))
        self.analyze_btn.pack(side="left", padx=(0, 6))
        self.unmatched_btn.pack(side="left", padx=(0, 6))
        self.stop_btn.pack(side="right")
        prog = ttk.Frame(self, style="Card.TFrame")
        prog.pack(fill="x", pady=(6, 0))
        ttk.Progressbar(
            prog, mode="determinate", maximum=df.PCT_SCALE, variable=self.progress_var, length=220
        ).pack(side="left")
        ttk.Label(prog, textvariable=self.status_var, style="CardMuted.TLabel").pack(
            side="left", padx=10
        )

    def set_running(self, running: bool) -> None:
        """Disable refresh/analyze launchers and enable Stop while background work runs."""
        state = "disabled" if running else "normal"
        for btn in self._action_btns:
            btn.configure(state=state)
        self.stop_btn.configure(state="normal" if running else "disabled")

    def set_unmatched_count(self, count: int) -> None:
        """Update the unmatched-holdings modal button label with live count."""
        self.unmatched_btn.configure(text=f"View Unmatched Holdings ({count})")


class DividendFilterBar(ttk.Frame):
    """N-PORT report date metadata strip plus Min Yield %, ETF, Decision, and Search filters."""

    def __init__(self, master: tk.Misc, *, on_filter_change: Callable[[], object]) -> None:
        super().__init__(master, style="TFrame")
        self.meta_var = tk.StringVar(value="")
        self.count_var = tk.StringVar(value="")
        self.min_yield_var = tk.StringVar(value=f"{df.DEFAULT_MIN_YIELD_PCT:.1f}")
        self.fund_var = tk.StringVar(value="ALL")
        self.decision_var = tk.StringVar(value="ALL")
        self.query_var = tk.StringVar(value="")
        ttk.Label(self, textvariable=self.meta_var, style="Muted.TLabel").pack(
            anchor="w", pady=(0, 4)
        )
        self._build_controls(on_filter_change)

    def _build_controls(self, on_filter_change: Callable[[], object]) -> None:
        """Build Min Yield %, ETF selector, Decision dropdown, Search box, and count label."""
        bar = ttk.Frame(self, style="TFrame")
        bar.pack(fill="x")
        ttk.Label(bar, text="Min Yield %:", style="Muted.TLabel").pack(side="left", padx=(0, 4))
        spin = ttk.Spinbox(
            bar,
            from_=0.0,
            to=20.0,
            increment=0.5,
            textvariable=self.min_yield_var,
            width=6,
            command=on_filter_change,
        )
        spin.pack(side="left", padx=(0, 8))
        spin.bind("<KeyRelease>", lambda _e: on_filter_change())
        f_box = ttk.Combobox(
            bar, textvariable=self.fund_var, values=df.FUND_OPTIONS, state="readonly", width=8
        )
        f_box.pack(side="left", padx=(0, 6))
        f_box.bind("<<ComboboxSelected>>", lambda _e: on_filter_change())
        d_box = ttk.Combobox(
            bar, textvariable=self.decision_var, values=DECISION_OPTIONS, state="readonly", width=18
        )
        d_box.pack(side="left", padx=(0, 6))
        d_box.bind("<<ComboboxSelected>>", lambda _e: on_filter_change())
        ttk.Label(bar, text="Search:", style="Muted.TLabel").pack(side="left", padx=(4, 4))
        search = ttk.Entry(bar, textvariable=self.query_var, width=16)
        search.pack(side="left", padx=(0, 8))
        search.bind("<KeyRelease>", lambda _e: on_filter_change())
        ttk.Label(bar, textvariable=self.count_var, style="Muted.TLabel").pack(side="right")


__all__ = ["DividendActionBar", "DividendBarHandlers", "DividendFilterBar"]
