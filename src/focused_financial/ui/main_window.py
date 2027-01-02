"""MainWindow desktop workstation shell hosting all four tabs and live Tk startup."""

from __future__ import annotations

import contextlib
import tkinter as tk
from tkinter import ttk
from typing import Any

from focused_financial import __version__
from focused_financial.app import AppContext
from focused_financial.engine.assets import app_icon_path, app_png_icon_path
from focused_financial.engine.config import AppConfig
from focused_financial.engine.paths import RuntimePaths
from focused_financial.ui.analyze_view import AnalyzeView
from focused_financial.ui.dividends_view import DividendsView
from focused_financial.ui.ranking_view import RankingView
from focused_financial.ui.rules_settings_view import RulesSettingsView
from focused_financial.ui.services import DesktopServices
from focused_financial.ui.theme import DARK_PALETTE, FONT_BADGE, apply_dark_theme
from focused_financial.ui.widgets import StatusBadge
from focused_financial.ui.worker import WorkerController

DEFAULT_WINDOW_TITLE: str = "Focused Financial"
DEFAULT_GEOMETRY: str = "1360x860"  # Widescreen layout fitting 6 KPI cards & side-by-side gates.
MIN_WIDTH: int = 1024  # Minimum desktop width preventing KPI and Treeview column clipping.
MIN_HEIGHT: int = 680  # Minimum desktop height keeping gates and 7 detail tabs usable.


class MainWindow(ttk.Frame):
    """Top-level desktop workstation shell wiring all four views, worker, and status bars."""

    def __init__(
        self,
        master: tk.Misc,
        context: AppContext,
        *,
        services: DesktopServices | None = None,
    ) -> None:
        super().__init__(master, style="TFrame")
        apply_dark_theme(master)
        self._context = context
        self.services = services or DesktopServices(context)
        self.worker = WorkerController(master)
        self.db_var = tk.StringVar(value=f"Database: {context.paths.db_path}")
        self.job_var = tk.StringVar(value="Idle")
        self._identity_warning_visible: bool = False
        self._build_header()
        self._build_tabs()
        self._build_status_bar()
        self.refresh_identity_banner()
        self.refresh_status()

    @property
    def identity_warning_visible(self) -> bool:
        """Return True when the missing-SEC-identity amber warning strip is currently shown."""
        return self._identity_warning_visible

    def _build_header(self) -> None:
        """Build top application banner with version badge and clickable missing-identity alert."""
        bar = ttk.Frame(self, style="Card.TFrame", padding=(12, 8))
        bar.pack(fill="x")
        ttk.Label(bar, text=DEFAULT_WINDOW_TITLE, style="Title.TLabel").pack(side="left")
        StatusBadge(bar, f"v{__version__}", "info").pack(side="left", padx=(10, 0))
        self.identity_warning = tk.Button(
            bar,
            text="SEC EDGAR identity not set \u2014 click to configure in Rules & Settings",
            bg=DARK_PALETTE.warn_bg,
            fg=DARK_PALETTE.warn_fg,
            activebackground=DARK_PALETTE.warn_fg,
            activeforeground=DARK_PALETTE.canvas,
            font=FONT_BADGE,
            relief="flat",
            padx=10,
            pady=4,
            cursor="hand2",
            command=self.open_settings_tab,
        )

    def _build_tabs(self) -> None:
        """Build the primary 4-tab ttk.Notebook and wire cross-tab navigation and refresh hooks."""
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=6, pady=(6, 4))
        self.analyze_view = AnalyzeView(
            self.notebook,
            self.services,
            self.worker,
            on_data_changed=self._on_data_changed,
        )
        self.ranking_view = RankingView(
            self.notebook, self.services, self.worker, on_open_ticker=self.open_ticker
        )
        self.dividends_view = DividendsView(
            self.notebook, self.services, self.worker, on_open_ticker=self.open_ticker
        )
        self.settings_view = RulesSettingsView(
            self.notebook, self.services, on_settings_saved=self._on_settings_saved
        )
        for widget, label in (
            (self.analyze_view, "Analyze Company"),
            (self.ranking_view, "S&P 500 & Ranking"),
            (self.dividends_view, "Dividend ETFs"),
            (self.settings_view, "Rules & Settings"),
        ):
            self.notebook.add(widget, text=label)
        self.notebook.bind("<<NotebookTabChanged>>", lambda _e: self.refresh_status())

    def _build_status_bar(self) -> None:
        """Build bottom status strip showing active SQLite DB path and worker state."""
        bar = ttk.Frame(self, style="Surface.TFrame", padding=(10, 4))
        bar.pack(fill="x")
        ttk.Label(bar, textvariable=self.db_var, style="Muted.TLabel").pack(side="left")
        ttk.Label(bar, textvariable=self.job_var, style="Muted.TLabel").pack(side="right")

    def _select_tab(self, tab: ttk.Frame) -> None:
        """Select a top-level Notebook tab while shielding strict mypy from untyped Tk stubs."""
        nb: Any = self.notebook
        nb.select(tab)

    def open_ticker(self, ticker: str, *, auto_analyze: bool = True) -> None:
        """Switch to Tab 1 (Analyze Company) and open ``ticker``."""
        self._select_tab(self.analyze_view)
        self.analyze_view.open_ticker(ticker, auto_analyze=auto_analyze)
        self.refresh_status()

    def open_settings_tab(self) -> None:
        """Switch directly to Tab 4 (Rules & Settings)."""
        self._select_tab(self.settings_view)
        self.refresh_status()

    def refresh_identity_banner(self) -> bool:
        """Show amber warning strip when SEC identity is unset; return True when configured."""
        configured = bool((self.services.config.edgar_identity or "").strip())
        if configured:
            if self._identity_warning_visible:
                self.identity_warning.pack_forget()
                self._identity_warning_visible = False
        elif not self._identity_warning_visible:
            self.identity_warning.pack(side="right")
            self._identity_warning_visible = True
        return configured

    def refresh_status(self) -> None:
        """Update bottom status bar indicator for active background worker state."""
        self.job_var.set("Background task running\u2026" if self.worker.is_busy else "Idle")

    def _on_data_changed(self) -> None:
        """Refresh sibling Ranking, Dividend, and Settings views after analysis or review edits."""
        self.ranking_view.refresh_table()
        self.dividends_view.refresh_table()
        self.settings_view.refresh_stats()
        self.refresh_status()

    def _on_settings_saved(self, _cfg: AppConfig) -> None:
        """Refresh identity warning banner and tables after saving Rules & Settings."""
        self.refresh_identity_banner()
        self.ranking_view.refresh_table()
        self.dividends_view.refresh_table()
        self.refresh_status()

    def shutdown(self) -> None:
        """Cancel any active background job and clean up Tk polling callbacks."""
        self.worker.shutdown()
        self.refresh_status()


def _apply_window_icon(root: tk.Tk, paths: RuntimePaths) -> tk.PhotoImage | None:
    """Attach the bundled .ico (or PNG fallback) window icon gracefully when available."""
    win: Any = root
    ico = app_icon_path(paths)
    if ico is not None:
        with contextlib.suppress(tk.TclError):
            win.iconbitmap(default=str(ico))
            return None
    png = app_png_icon_path(paths)
    if png is not None:
        with contextlib.suppress(tk.TclError):
            img = tk.PhotoImage(file=str(png))
            win.iconphoto(True, img)
            return img
    return None


def launch_desktop_app(context: AppContext) -> int:
    """Create the native Tkinter root window, mount MainWindow, and run the UI event loop."""
    root = tk.Tk()
    root.title(f"{DEFAULT_WINDOW_TITLE} v{__version__}")
    root.geometry(DEFAULT_GEOMETRY)
    root.minsize(MIN_WIDTH, MIN_HEIGHT)
    # Keep a local reference alive across mainloop() when PNG fallback iconphoto is used.
    _icon_ref = _apply_window_icon(root, context.paths)
    shell = MainWindow(root, context)
    shell.pack(fill="both", expand=True)

    def _on_close() -> None:
        shell.shutdown()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", _on_close)
    root.mainloop()
    return 0


__all__ = [
    "DEFAULT_GEOMETRY",
    "DEFAULT_WINDOW_TITLE",
    "MIN_HEIGHT",
    "MIN_WIDTH",
    "MainWindow",
    "launch_desktop_app",
]
