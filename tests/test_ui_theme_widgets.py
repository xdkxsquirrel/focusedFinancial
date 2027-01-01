"""Headless Tkinter tests for dark ttk theme palette and reusable UI widgets."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Iterator

import pytest

from focused_financial.ui.theme import DARK_PALETTE, apply_dark_theme, tone_colors
from focused_financial.ui.widgets import (
    ColumnSpec,
    ScrollableFrame,
    SortableTreeview,
    StatCard,
    StatusBadge,
    TreeRow,
)


@pytest.fixture()
def tk_root() -> Iterator[tk.Tk]:
    """Provide an isolated withdrawn Tkinter root destroyed after each test."""
    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()


def test_dark_theme_and_tone_colors(tk_root: tk.Tk) -> None:
    """apply_dark_theme configures clam styles and tone_colors resolves all semantic states."""
    style = apply_dark_theme(tk_root)
    assert style.theme_use() == "clam"
    assert tk_root.cget("bg") == DARK_PALETTE.canvas
    assert style.lookup("Card.TFrame", "background") == DARK_PALETTE.card
    assert style.lookup("Treeview", "background") == DARK_PALETTE.card

    assert tone_colors("CANDIDATE") == (DARK_PALETTE.pass_fg, DARK_PALETTE.pass_bg)
    assert tone_colors("FAIL") == (DARK_PALETTE.fail_fg, DARK_PALETTE.fail_bg)
    assert tone_colors("UNVERIFIED") == (DARK_PALETTE.warn_fg, DARK_PALETTE.warn_bg)
    assert tone_colors("WATCH_LIST") == (DARK_PALETTE.info_fg, DARK_PALETTE.info_bg)
    assert tone_colors(None) == (DARK_PALETTE.text, DARK_PALETTE.surface)


def test_scrollable_frame_stat_card_and_status_badge(tk_root: tk.Tk) -> None:
    """ScrollableFrame, StatCard, and StatusBadge mount and update state cleanly."""
    apply_dark_theme(tk_root)
    scroller = ScrollableFrame(tk_root)
    scroller.pack(fill="both", expand=True)

    card = StatCard(scroller.body, "MoS Buy Limit")
    card.pack()
    card.update_value("$85.50", "DCF - 40%", tone="pass")
    assert card._value_lbl.cget("text") == "$85.50"
    assert card._value_lbl.cget("fg") == DARK_PALETTE.pass_fg

    badge = StatusBadge(scroller.body, "WATCH-LIST", tone="info")
    badge.pack()
    assert badge.cget("bg") == DARK_PALETTE.info_bg
    badge.set_status("DO NOT INVEST", tone="fail")
    assert badge.cget("text") == "DO NOT INVEST"
    assert badge.cget("fg") == DARK_PALETTE.fail_fg
    assert badge.cget("bg") == DARK_PALETTE.fail_bg


def test_sortable_treeview_sorting_missing_last_and_callbacks(tk_root: tk.Tk) -> None:
    """SortableTreeview sorts numeric/string columns with None always last and fires callbacks."""
    apply_dark_theme(tk_root)
    activated: list[str] = []
    selected: list[str | None] = []
    cols = (
        ColumnSpec("ticker", "Ticker", width=80),
        ColumnSpec("score", "Score", width=80, anchor="e", numeric=True),
        ColumnSpec("price", "Price", width=90, anchor="e", numeric=True),
    )
    table = SortableTreeview(
        tk_root,
        cols,
        on_activate=activated.append,
        on_select=selected.append,
    )
    table.pack(fill="both", expand=True)
    table.set_rows(
        [
            TreeRow("MSFT", {"ticker": "MSFT", "score": "88.5", "price": "$420.00"}, tone="pass"),
            TreeRow("AAPL", {"ticker": "AAPL", "score": None, "price": "$210.00"}, tone="info"),
            TreeRow(
                "JNJ",
                {"ticker": "JNJ", "score": "72.0", "price": "$1.5B"},
                sort_values={"price": 150.0},
                tone="warn",
            ),
            TreeRow("XOM", {"ticker": "XOM", "score": "95.0", "price": "n/a"}, tone="fail"),
        ]
    )

    # Numeric ascending puts missing score (AAPL) last.
    table.sort_by("score")
    assert table.row_ids() == ["JNJ", "MSFT", "XOM", "AAPL"]

    # Clicking again toggles to descending while keeping missing score (AAPL) last.
    table.sort_by("score")
    assert table.row_ids() == ["XOM", "MSFT", "JNJ", "AAPL"]

    # Explicit sort_values override formatted strings ($1.5B sorted as 150.0), n/a stays last.
    table.sort_by("price", descending=False)
    assert table.row_ids() == ["JNJ", "AAPL", "MSFT", "XOM"]

    # String sorting orders alphabetically.
    table.sort_by("ticker", descending=False)
    assert table.row_ids() == ["AAPL", "JNJ", "MSFT", "XOM"]

    # Selection and activation callbacks fire cleanly for the chosen row.
    table.tree.selection_set("MSFT")
    assert table.selected_id() == "MSFT"
    table._handle_select(tk.Event())
    table._handle_activate(tk.Event())
    assert selected[-1] == "MSFT"
    assert activated == ["MSFT"]
