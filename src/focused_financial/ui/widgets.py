"""Reusable Tkinter primitives: ScrollableFrame, StatCard, StatusBadge, and SortableTreeview."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any

from focused_financial.ui.table_widget import Anchor, ColumnSpec, SortableTreeview, TreeRow
from focused_financial.ui.theme import (
    DARK_PALETTE,
    FONT_BADGE,
    FONT_KPI,
    Palette,
    tone_colors,
)

# Windows standard mousewheel delta step per scroll detent (120 units).
MOUSEWHEEL_DETENT: int = 120


class ScrollableFrame(ttk.Frame):
    """Vertically scrollable container hosting an inner ``body`` ttk.Frame."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        palette: Palette = DARK_PALETTE,
        body_style: str = "TFrame",
    ) -> None:
        super().__init__(master, style="TFrame")
        self._canvas = tk.Canvas(self, bg=palette.canvas, highlightthickness=0, bd=0)
        self._vbar = ttk.Scrollbar(self, orient="vertical", command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=self._vbar.set)
        self.body = ttk.Frame(self._canvas, style=body_style)
        self._window_id = self._canvas.create_window((0, 0), window=self.body, anchor="nw")
        self._canvas.pack(side="left", fill="both", expand=True)
        self._vbar.pack(side="right", fill="y")
        self.body.bind("<Configure>", self._on_body_configure)
        self._canvas.bind("<Configure>", self._on_canvas_configure)
        self._canvas.bind("<Enter>", self._bind_wheel)
        self._canvas.bind("<Leave>", self._unbind_wheel)

    def _on_body_configure(self, _event: tk.Event[Any]) -> None:
        """Update canvas scrollregion when inner content resizes."""
        self._canvas.configure(scrollregion=self._canvas.bbox("all"))

    def _on_canvas_configure(self, event: tk.Event[Any]) -> None:
        """Keep inner body width aligned with the visible canvas viewport."""
        self._canvas.itemconfigure(self._window_id, width=event.width)

    def _on_mousewheel(self, event: tk.Event[Any]) -> None:
        """Scroll vertically on Windows mousewheel events when content overflows."""
        bbox = self._canvas.bbox("all")
        if bbox and (bbox[3] - bbox[1]) > self._canvas.winfo_height():
            units = int(-event.delta / MOUSEWHEEL_DETENT)
            self._canvas.yview_scroll(units or (-1 if event.delta > 0 else 1), "units")

    def _bind_wheel(self, _event: tk.Event[Any]) -> None:
        """Activate mousewheel scrolling while pointer hovers inside this frame."""
        self._canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    def _unbind_wheel(self, _event: tk.Event[Any]) -> None:
        """Release mousewheel hook when pointer leaves this frame."""
        self._canvas.unbind_all("<MouseWheel>")


class StatCard(ttk.Frame):
    """Compact dark KPI card displaying a title, prominent value, and optional subtitle."""

    def __init__(self, master: tk.Misc, title: str, initial_value: str = "\u2014") -> None:
        super().__init__(master, style="Card.TFrame", padding=(12, 8))
        self._title_lbl = ttk.Label(self, text=title, style="CardMuted.TLabel")
        self._value_lbl = tk.Label(
            self,
            text=initial_value,
            bg=DARK_PALETTE.card,
            fg=DARK_PALETTE.text,
            font=FONT_KPI,
            anchor="w",
        )
        self._sub_lbl = ttk.Label(self, text="", style="CardMuted.TLabel")
        self._title_lbl.pack(anchor="w")
        self._value_lbl.pack(anchor="w", pady=(2, 0))
        self._sub_lbl.pack(anchor="w")

    def update_value(self, value: str, subtitle: str = "", tone: str | None = None) -> None:
        """Update displayed KPI value, subtitle, and optional semantic foreground color."""
        fg = tone_colors(tone)[0] if tone else DARK_PALETTE.text
        self._value_lbl.configure(text=value, fg=fg)
        self._sub_lbl.configure(text=subtitle)


class StatusBadge(tk.Label):
    """Semantic pill badge styled with dark-theme foreground and background tone colors."""

    def __init__(self, master: tk.Misc, text: str = "", tone: str | None = None) -> None:
        fg, bg = tone_colors(tone)
        super().__init__(
            master,
            text=text,
            fg=fg,
            bg=bg,
            font=FONT_BADGE,
            padx=10,
            pady=3,
            bd=0,
        )

    def set_status(self, text: str, tone: str | None = None) -> None:
        """Update badge label text and semantic foreground/background colors."""
        fg, bg = tone_colors(tone)
        self.configure(text=text, fg=fg, bg=bg)


__all__ = [
    "Anchor",
    "ColumnSpec",
    "ScrollableFrame",
    "SortableTreeview",
    "StatCard",
    "StatusBadge",
    "TreeRow",
]
