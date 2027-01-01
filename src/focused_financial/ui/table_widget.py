"""Dark-themed sortable ttk.Treeview widget with numeric/string/missing-last sorting."""

from __future__ import annotations

import math
import re
import tkinter as tk
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from tkinter import ttk
from typing import Any, Literal

from focused_financial.ui.theme import DARK_PALETTE, tone_colors

Anchor = Literal["nw", "n", "ne", "w", "center", "e", "sw", "s", "se"]

# Default visible row count for reusable SortableTreeview tables.
DEFAULT_TREE_HEIGHT: int = 12
_NUM_CLEAN_RE = re.compile(r"[\$,%x\u00d7,\s]+", re.IGNORECASE)
_NUM_SUFFIXES: Mapping[str, float] = {"k": 1e3, "m": 1e6, "b": 1e9, "t": 1e12}


@dataclass(frozen=True)
class ColumnSpec:
    """Declarative column definition for SortableTreeview."""

    key: str
    heading: str
    width: int = 100
    anchor: Anchor = "w"
    numeric: bool = False


@dataclass(frozen=True)
class TreeRow:
    """Immutable row payload displayed and sorted by SortableTreeview."""

    row_id: str
    values: Mapping[str, object]
    sort_values: Mapping[str, object] = field(default_factory=dict)
    tone: str | None = None


def _coerce_numeric(raw: object) -> float | None:
    """Parse finite floats or formatted currency/percent strings for numeric column sorting."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw) if math.isfinite(raw) else None
    text = str(raw).strip()
    if not text or text.lower() in {"n/a", "n/m", "none", "-", "\u2014"}:
        return None
    cleaned = _NUM_CLEAN_RE.sub("", text)
    mult = 1.0
    if cleaned and cleaned[-1].lower() in _NUM_SUFFIXES:
        mult = _NUM_SUFFIXES[cleaned[-1].lower()]
        cleaned = cleaned[:-1]
    try:
        val = float(cleaned) * mult
    except ValueError:
        return None
    return val if math.isfinite(val) else None


def _extract_sort_value(row: TreeRow, spec: ColumnSpec) -> tuple[bool, float | str]:
    """Return ``(is_present, key)`` so missing/blank cells always sort after populated values."""
    raw = row.sort_values.get(spec.key, row.values.get(spec.key))
    if spec.numeric:
        num = _coerce_numeric(raw)
        return (True, num) if num is not None else (False, "")
    if raw is None:
        return False, ""
    text = str(raw).strip().lower()
    return (True, text) if text and text not in {"n/a", "-", "\u2014"} else (False, "")


class SortableTreeview(ttk.Frame):
    """Dark-themed ttk.Treeview with scrollbars, semantic row tags, and click-to-sort."""

    def __init__(
        self,
        master: tk.Misc,
        columns: Sequence[ColumnSpec],
        *,
        on_activate: Callable[[str], None] | None = None,
        on_select: Callable[[str | None], None] | None = None,
    ) -> None:
        super().__init__(master, style="TFrame")
        self._specs: dict[str, ColumnSpec] = {spec.key: spec for spec in columns}
        self._order: tuple[ColumnSpec, ...] = tuple(columns)
        self._rows: list[TreeRow] = []
        self._sort_col: str | None = None
        self._sort_desc: bool = False
        self._on_activate = on_activate
        self._on_select = on_select
        self.tree = ttk.Treeview(
            self,
            columns=[spec.key for spec in self._order],
            show="headings",
            selectmode="browse",
            height=DEFAULT_TREE_HEIGHT,
        )
        self._setup_layout()
        self._configure_columns_and_tags()
        self.tree.bind("<Double-1>", self._handle_activate)
        self.tree.bind("<Return>", self._handle_activate)
        self.tree.bind("<<TreeviewSelect>>", self._handle_select)

    def _setup_layout(self) -> None:
        """Grid treeview with paired vertical and horizontal scrollbars."""
        vbar = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        hbar = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vbar.set, xscrollcommand=hbar.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vbar.grid(row=0, column=1, sticky="ns")
        hbar.grid(row=1, column=0, sticky="ew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

    def _configure_columns_and_tags(self) -> None:
        """Configure column widths, sort click commands, and semantic row color tags."""
        for spec in self._order:
            self.tree.heading(
                spec.key,
                text=spec.heading,
                anchor=spec.anchor,
                command=lambda key=spec.key: self.sort_by(key),
            )
            self.tree.column(spec.key, width=spec.width, anchor=spec.anchor, stretch=True)
        for tone in ("pass", "fail", "warn", "info"):
            fg, bg = tone_colors(tone)
            self.tree.tag_configure(tone, foreground=fg, background=bg)
        self.tree.tag_configure("alt", background=DARK_PALETTE.row_alt)

    def _render_rows(self, rows: Sequence[TreeRow]) -> None:
        """Clear and repopulate visible treeview items in the exact order of ``rows``."""
        existing = self.tree.get_children()
        if existing:
            self.tree.delete(*existing)
        for idx, row in enumerate(rows):
            vals = [
                "" if row.values.get(s.key) is None else str(row.values.get(s.key))
                for s in self._order
            ]
            tag = (
                row.tone
                if row.tone in {"pass", "fail", "warn", "info"}
                else ("alt" if idx % 2 else "")
            )
            self.tree.insert("", "end", iid=row.row_id, values=vals, tags=(tag,) if tag else ())

    def set_rows(self, rows: Sequence[TreeRow]) -> None:
        """Replace displayed rows, re-applying any active column sort order."""
        self._rows = list(rows)
        if self._sort_col and self._sort_col in self._specs:
            self.sort_by(self._sort_col, descending=self._sort_desc)
        else:
            self._render_rows(self._rows)

    def sort_by(self, col_key: str, *, descending: bool | None = None) -> None:
        """Sort rows by ``col_key``, keeping missing/blank cells after populated values."""
        spec = self._specs.get(col_key)
        if spec is None:
            return
        if descending is None:
            descending = (not self._sort_desc) if self._sort_col == col_key else False
        self._sort_col, self._sort_desc = col_key, descending
        present: list[tuple[float | str, TreeRow]] = []
        missing: list[TreeRow] = []
        for row in self._rows:
            ok, key = _extract_sort_value(row, spec)
            if ok:
                present.append((key, row))
            else:
                missing.append(row)
        present.sort(key=lambda pair: pair[0], reverse=descending)
        self._render_rows([row for _, row in present] + missing)
        arrow = " \u25bc" if descending else " \u25b2"
        for col in self._order:
            suffix = arrow if col.key == col_key else ""
            self.tree.heading(col.key, text=f"{col.heading}{suffix}")

    def selected_id(self) -> str | None:
        """Return the currently selected item ID, or None if no row is selected."""
        selection = self.tree.selection()
        return str(selection[0]) if selection else None

    def row_ids(self) -> list[str]:
        """Return the ordered list of displayed row IDs."""
        return [str(iid) for iid in self.tree.get_children()]

    def _handle_activate(self, _event: tk.Event[Any]) -> None:
        """Invoke ``on_activate`` for the currently selected row."""
        row_id = self.selected_id()
        if row_id is not None and self._on_activate is not None:
            self._on_activate(row_id)

    def _handle_select(self, _event: tk.Event[Any]) -> None:
        """Invoke ``on_select`` whenever row selection changes."""
        if self._on_select is not None:
            self._on_select(self.selected_id())
