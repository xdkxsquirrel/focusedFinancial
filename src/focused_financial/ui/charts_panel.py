"""Dark-themed 6-panel embedded Matplotlib financial and valuation dashboard."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Mapping
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Any

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from focused_financial.engine.util import is_number
from focused_financial.ui.charts_plots import (
    EMPTY_TITLES,
    draw_empty,
    plot_cashflow,
    plot_debt_cash,
    plot_per_share,
    plot_price_bands,
    plot_revenue_ebit,
    plot_roic_roe,
)
from focused_financial.ui.theme import DARK_PALETTE

SavePngFn = Callable[[str], Path | None]

FIGURE_SIZE: tuple[float, float] = (12.0, 6.8)  # 2x3 widescreen aspect fitting desktop main panes.
FIGURE_DPI: int = 96  # Crisp default screen DPI for embedded Tkinter canvas rendering.
EXPORT_DPI: int = 150  # Higher resolution DPI when saving dashboard snapshots to PNG.


def _default_png_path(ticker: str) -> Path | None:
    """Open native Save File dialog for exporting the 6-panel chart image."""
    chosen = filedialog.asksaveasfilename(
        title=f"Save {ticker} Financial Charts",
        defaultextension=".png",
        initialfile=f"{ticker}_charts.png",
        filetypes=[("PNG Image", "*.png"), ("All Files", "*.*")],
    )
    return Path(chosen) if chosen else None


class ChartsPanel(ttk.Frame):
    """Embeds a dark-themed 2x3 Matplotlib financial dashboard via the OO Figure API."""

    def __init__(self, master: tk.Misc, *, save_path_fn: SavePngFn | None = None) -> None:
        super().__init__(master, style="TFrame", padding=6)
        self._save_path_fn: SavePngFn = save_path_fn or _default_png_path
        self._ticker: str | None = None
        self.status_var = tk.StringVar(value="")
        bar = ttk.Frame(self, style="TFrame")
        bar.pack(fill="x", pady=(0, 4))
        ttk.Label(bar, text="Financial & Valuation Charts", style="Heading.TLabel").pack(
            side="left"
        )
        ttk.Button(bar, text="Save Charts PNG", command=self.save_png_interactive).pack(
            side="right"
        )
        ttk.Label(bar, textvariable=self.status_var, style="Muted.TLabel").pack(
            side="right", padx=(0, 10)
        )
        self.figure = Figure(figsize=FIGURE_SIZE, dpi=FIGURE_DPI, facecolor=DARK_PALETTE.canvas)
        canvas_cls: Any = FigureCanvasTkAgg
        self.canvas: Any = canvas_cls(self.figure, master=self)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        self.clear()

    def load_analysis(self, result: Mapping[str, Any] | None) -> None:
        """Render all 6 financial and valuation charts from ``result`` without pyplot globals."""
        self.figure.clear()
        self.status_var.set("")
        if not result:
            self._ticker = None
            axes = self.figure.subplots(2, 3)
            for ax, title in zip(axes.flat, EMPTY_TITLES, strict=True):
                draw_empty(ax, title)
            self.figure.tight_layout(pad=1.6)
            self.canvas.draw_idle()
            return
        self._ticker = str(result.get("ticker") or "company")
        annual = sorted(
            (
                r
                for r in (result.get("annual") or ())
                if isinstance(r, Mapping) and is_number(r.get("fiscal_year"))
            ),
            key=lambda r: int(r["fiscal_year"]),
        )
        axes = self.figure.subplots(2, 3)
        plot_revenue_ebit(axes[0, 0], annual)
        plot_cashflow(axes[0, 1], annual)
        plot_debt_cash(axes[0, 2], annual)
        plot_roic_roe(axes[1, 0], annual, result.get("roic") or ())
        plot_per_share(axes[1, 1], annual)
        plot_price_bands(axes[1, 2], result)
        self.figure.tight_layout(pad=1.6)
        self.canvas.draw_idle()

    def clear(self) -> None:
        """Reset dashboard to six clean empty dark panels."""
        self.load_analysis(None)

    def export_png(self, path: Path) -> Path:
        """Render and save the current 6-panel figure as a high-DPI dark PNG image."""
        self.figure.savefig(path, dpi=EXPORT_DPI, facecolor=DARK_PALETTE.canvas)
        self.status_var.set(f"Saved charts to {path.name}.")
        return path

    def save_png_interactive(self) -> Path | None:
        """Prompt for a PNG destination via ``save_path_fn`` and export the current figure."""
        if not self._ticker:
            self.status_var.set("Analyze a company before saving charts.")
            return None
        dest = self._save_path_fn(self._ticker)
        return self.export_png(dest) if dest is not None else None


__all__ = ["EXPORT_DPI", "FIGURE_DPI", "FIGURE_SIZE", "ChartsPanel", "SavePngFn"]
