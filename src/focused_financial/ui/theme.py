"""Dark desktop color palette, semantic badge colors, and ttk Style configuration."""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk

# Windows-native sans-serif and monospace typography for dense financial tables.
FONT_FAMILY: str = "Segoe UI"
MONO_FONT_FAMILY: str = "Consolas"
FONT_BODY: tuple[str, int] = (FONT_FAMILY, 10)
FONT_SMALL: tuple[str, int] = (FONT_FAMILY, 9)
FONT_HEADING: tuple[str, int, str] = (FONT_FAMILY, 11, "bold")
FONT_TITLE: tuple[str, int, str] = (FONT_FAMILY, 15, "bold")
FONT_KPI: tuple[str, int, str] = (FONT_FAMILY, 14, "bold")
FONT_BADGE: tuple[str, int, str] = (FONT_FAMILY, 9, "bold")
# Vertical padding height (px) for readable Treeview data rows on standard and high-DPI displays.
TREE_ROW_HEIGHT: int = 26


@dataclass(frozen=True)
class Palette:
    """Immutable dark workstation color tokens shared across Tkinter widgets and charts."""

    canvas: str = "#1e1e2e"
    card: str = "#2a2a3e"
    surface: str = "#313244"
    border: str = "#45475a"
    text: str = "#cdd6f4"
    muted: str = "#a6adc8"
    pass_fg: str = "#9ece6a"
    pass_bg: str = "#1d3d2a"
    fail_fg: str = "#f7768e"
    fail_bg: str = "#4a1d2a"
    warn_fg: str = "#e0af68"
    warn_bg: str = "#4a3b1d"
    info_fg: str = "#7aa2f7"
    info_bg: str = "#1e2d4a"
    accent: str = "#7aa2f7"
    accent_active: str = "#89b4fa"
    selection_bg: str = "#3d4663"
    row_alt: str = "#242436"


DARK_PALETTE = Palette()

_PASS_TONES: frozenset[str] = frozenset({"pass", "candidate", "ok", "up"})
_FAIL_TONES: frozenset[str] = frozenset({"fail", "do_not_invest", "error", "down"})
_WARN_TONES: frozenset[str] = frozenset(
    {"warn", "warning", "unverified", "do_not_invest_yet", "investigate"}
)
_INFO_TONES: frozenset[str] = frozenset({"info", "watch_list", "accent", "note", "flat"})


def tone_colors(tone: str | None, palette: Palette = DARK_PALETTE) -> tuple[str, str]:
    """Map a semantic tone or decision code to its ``(foreground, background)`` hex pair."""
    key = (tone or "").strip().lower()
    if key in _PASS_TONES:
        return palette.pass_fg, palette.pass_bg
    if key in _FAIL_TONES:
        return palette.fail_fg, palette.fail_bg
    if key in _WARN_TONES:
        return palette.warn_fg, palette.warn_bg
    if key in _INFO_TONES:
        return palette.info_fg, palette.info_bg
    return palette.text, palette.surface


def _configure_containers(style: ttk.Style, p: Palette) -> None:
    """Configure frames, cards, labels, and labelframe styles."""
    style.configure("TFrame", background=p.canvas)
    style.configure("Card.TFrame", background=p.card, relief="flat")
    style.configure("Surface.TFrame", background=p.surface, relief="flat")
    style.configure("TSeparator", background=p.border)
    style.configure("TLabelframe", background=p.card, bordercolor=p.border, relief="solid")
    style.configure("TLabelframe.Label", background=p.card, foreground=p.accent, font=FONT_HEADING)
    style.configure("TLabel", background=p.canvas, foreground=p.text, font=FONT_BODY)
    style.configure("Card.TLabel", background=p.card, foreground=p.text, font=FONT_BODY)
    style.configure("Heading.TLabel", background=p.canvas, foreground=p.text, font=FONT_HEADING)
    style.configure("CardHeading.TLabel", background=p.card, foreground=p.text, font=FONT_HEADING)
    style.configure("Title.TLabel", background=p.canvas, foreground=p.text, font=FONT_TITLE)
    style.configure("Muted.TLabel", background=p.canvas, foreground=p.muted, font=FONT_SMALL)
    style.configure("CardMuted.TLabel", background=p.card, foreground=p.muted, font=FONT_SMALL)


def _configure_buttons(style: ttk.Style, p: Palette) -> None:
    """Configure default, primary accent, and danger button styles."""
    style.configure(
        "TButton",
        background=p.surface,
        foreground=p.text,
        bordercolor=p.border,
        padding=(10, 5),
        font=FONT_BODY,
    )
    style.map(
        "TButton",
        background=[("active", p.selection_bg), ("disabled", p.card)],
        foreground=[("disabled", p.muted)],
    )
    style.configure("Accent.TButton", background=p.accent, foreground=p.canvas, font=FONT_BADGE)
    style.map("Accent.TButton", background=[("active", p.accent_active), ("disabled", p.surface)])
    style.configure("Danger.TButton", background=p.fail_bg, foreground=p.fail_fg, font=FONT_BADGE)
    style.map(
        "Danger.TButton", background=[("active", p.fail_fg)], foreground=[("active", p.canvas)]
    )


def _configure_inputs(style: ttk.Style, p: Palette) -> None:
    """Configure entries, comboboxes, checkbuttons, scrollbars, and progressbars."""
    style.configure("TEntry", fieldbackground=p.surface, foreground=p.text, insertcolor=p.text)
    style.configure(
        "TCombobox",
        fieldbackground=p.surface,
        background=p.surface,
        foreground=p.text,
        arrowcolor=p.text,
    )
    style.map(
        "TCombobox", fieldbackground=[("readonly", p.surface)], foreground=[("readonly", p.text)]
    )
    style.configure("TCheckbutton", background=p.canvas, foreground=p.text, font=FONT_BODY)
    style.configure("Card.TCheckbutton", background=p.card, foreground=p.text, font=FONT_BODY)
    style.configure(
        "TProgressbar", troughcolor=p.surface, background=p.accent, bordercolor=p.border
    )
    style.configure("Vertical.TScrollbar", background=p.surface, troughcolor=p.canvas)
    style.configure("Horizontal.TScrollbar", background=p.surface, troughcolor=p.canvas)


def _configure_views(style: ttk.Style, p: Palette) -> None:
    """Configure Notebook tabs and Treeview data tables."""
    style.configure("TNotebook", background=p.canvas, bordercolor=p.border, tabmargins=(2, 4, 2, 0))
    style.configure(
        "TNotebook.Tab",
        background=p.card,
        foreground=p.muted,
        padding=(12, 6),
        font=FONT_BODY,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", p.surface), ("active", p.selection_bg)],
        foreground=[("selected", p.text), ("active", p.text)],
    )
    style.configure(
        "Treeview",
        background=p.card,
        fieldbackground=p.card,
        foreground=p.text,
        rowheight=TREE_ROW_HEIGHT,
        bordercolor=p.border,
        font=FONT_BODY,
    )
    style.map(
        "Treeview", background=[("selected", p.selection_bg)], foreground=[("selected", p.text)]
    )
    style.configure(
        "Treeview.Heading",
        background=p.surface,
        foreground=p.text,
        bordercolor=p.border,
        font=FONT_BADGE,
        padding=(6, 5),
    )
    style.map("Treeview.Heading", background=[("active", p.selection_bg)])


def apply_dark_theme(root: tk.Misc, palette: Palette = DARK_PALETTE) -> ttk.Style:
    """Apply Focused Financial's dark workstation theme to ``root`` and return the ``ttk.Style``."""
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    if isinstance(root, (tk.Tk, tk.Toplevel)):
        root.configure(bg=palette.canvas)
    root.option_add("*TCombobox*Listbox.background", palette.surface)
    root.option_add("*TCombobox*Listbox.foreground", palette.text)
    root.option_add("*TCombobox*Listbox.selectBackground", palette.selection_bg)
    root.option_add("*TCombobox*Listbox.selectForeground", palette.text)
    _configure_containers(style, palette)
    _configure_buttons(style, palette)
    _configure_inputs(style, palette)
    _configure_views(style, palette)
    return style


__all__ = [
    "DARK_PALETTE",
    "FONT_BADGE",
    "FONT_BODY",
    "FONT_FAMILY",
    "FONT_HEADING",
    "FONT_KPI",
    "FONT_SMALL",
    "FONT_TITLE",
    "MONO_FONT_FAMILY",
    "TREE_ROW_HEIGHT",
    "Palette",
    "apply_dark_theme",
    "tone_colors",
]
