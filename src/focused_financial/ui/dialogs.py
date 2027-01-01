"""Reusable dark-themed modal dialogs: Why-Decision, Custom Tickers, and Unmatched Holdings."""

from __future__ import annotations

import re
import tkinter as tk
from collections.abc import Mapping, Sequence
from tkinter import ttk
from typing import Any

from focused_financial.engine.filings import is_valid_ticker, normalize_ticker
from focused_financial.engine.util import is_number
from focused_financial.ui.theme import DARK_PALETTE, FONT_BODY, MONO_FONT_FAMILY
from focused_financial.ui.widgets import (
    ColumnSpec,
    ScrollableFrame,
    SortableTreeview,
    StatusBadge,
    TreeRow,
)

_TICKER_SPLIT_RE = re.compile(r"[\s,;]+")

_UNMATCHED_COLUMNS: tuple[ColumnSpec, ...] = (
    ColumnSpec("fund", "ETF", width=65, anchor="center"),
    ColumnSpec("name", "Issuer", width=220),
    ColumnSpec("cusip", "CUSIP", width=95, anchor="center"),
    ColumnSpec("weight", "Weight %", width=85, anchor="e", numeric=True),
    ColumnSpec("reason", "Reason", width=320),
)


def parse_ticker_list(raw_text: str) -> list[str]:
    """Split, normalize, validate, and deduplicate a free-form ticker list preserving order."""
    tokens = _TICKER_SPLIT_RE.split((raw_text or "").strip())
    valid = [sym for tok in tokens if tok and is_valid_ticker(sym := normalize_ticker(tok))]
    return list(dict.fromkeys(valid))


def configure_modal(win: tk.Toplevel, master: tk.Misc, title: str, geometry: str) -> None:
    """Apply dark background, title, geometry, and transient parent binding to a dialog."""
    win.title(title)
    win.geometry(geometry)
    win.configure(bg=DARK_PALETTE.canvas)
    if isinstance(master, (tk.Tk, tk.Toplevel)):
        win.transient(master)


class WhyDecisionDialog(tk.Toplevel):
    """Plain-English 'Why this decision?' audit modal displaying explain_decision output."""

    def __init__(self, master: tk.Misc, explanation: Mapping[str, Any]) -> None:
        super().__init__(master)
        ticker = str(explanation.get("ticker") or "Company")
        configure_modal(self, master, f"Why This Decision \u2014 {ticker}", "720x560")
        scroller = ScrollableFrame(self)
        scroller.pack(fill="both", expand=True, padx=12, pady=(12, 8))
        self._render_header(scroller.body, explanation)
        for gate in explanation.get("gates") or ():
            if isinstance(gate, Mapping):
                self._render_gate(scroller.body, gate)
        self._render_optional_sections(scroller.body, explanation)
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=12, pady=(0, 12))
        ttk.Button(bar, text="Close", command=self.destroy).pack(side="right")

    def _render_header(self, parent: ttk.Frame, exp: Mapping[str, Any]) -> None:
        """Render the decision badge, company title, summary line, and mechanical note."""
        card = ttk.Frame(parent, style="Card.TFrame", padding=12)
        card.pack(fill="x", pady=(0, 10))
        top = ttk.Frame(card, style="Card.TFrame")
        top.pack(fill="x")
        StatusBadge(
            top,
            str(exp.get("label") or exp.get("code") or "UNKNOWN"),
            str(exp.get("tone") or ""),
        ).pack(side="left")
        heading = f"{exp.get('ticker', '')} \u2014 {exp.get('name', '')}".strip(" \u2014")
        ttk.Label(top, text=heading, style="CardHeading.TLabel").pack(side="left", padx=(10, 0))
        ttk.Label(
            card, text=str(exp.get("summary") or ""), style="Card.TLabel", wraplength=640
        ).pack(anchor="w", pady=(8, 0))
        mech = exp.get("mechanical")
        if isinstance(mech, Mapping) and mech.get("label"):
            ttk.Label(
                card,
                text=f"Mechanical gate result before qualitative override: {mech['label']}",
                style="CardMuted.TLabel",
            ).pack(anchor="w", pady=(4, 0))

    def _render_gate(self, parent: ttk.Frame, gate: Mapping[str, Any]) -> None:
        """Render one ordered mandatory gate card with its headline and evidence bullets."""
        card = ttk.Frame(parent, style="Card.TFrame", padding=10)
        card.pack(fill="x", pady=(0, 8))
        row = ttk.Frame(card, style="Card.TFrame")
        row.pack(fill="x")
        status = str(gate.get("status") or "UNVERIFIED")
        StatusBadge(row, status, status).pack(side="left")
        ttk.Label(row, text=str(gate.get("name") or ""), style="CardHeading.TLabel").pack(
            side="left", padx=(8, 0)
        )
        ttk.Label(card, text=str(gate.get("text") or ""), style="Card.TLabel", wraplength=640).pack(
            anchor="w", pady=(6, 0)
        )
        for point in gate.get("points") or ():
            ttk.Label(card, text=f"\u2022 {point}", style="CardMuted.TLabel", wraplength=625).pack(
                anchor="w", padx=(12, 0), pady=(2, 0)
            )

    def _render_optional_sections(self, parent: ttk.Frame, exp: Mapping[str, Any]) -> None:
        """Render price comparison, cautions, and qualitative judgment sections when present."""
        if exp.get("price"):
            self._render_text_card(parent, "Price vs. Margin-of-Safety Policy", [str(exp["price"])])
        cautions = [str(c) for c in (exp.get("cautions") or ()) if c]
        if cautions:
            self._render_text_card(parent, "Cautions & Qualitative Checks", cautions)
        judgment = exp.get("judgment")
        if isinstance(judgment, Mapping) and judgment.get("reviewed"):
            avg, conv = judgment.get("average", "n/a"), judgment.get("conviction", "n/a")
            lines = [f"Average score: {avg} | Conviction: {conv}"]
            if judgment.get("failed"):
                lines.append(f"Failed checks: {', '.join(str(x) for x in judgment['failed'])}")
            if judgment.get("due_reasons"):
                lines.extend(f"Review due: {r}" for r in judgment["due_reasons"])
            self._render_text_card(parent, "Your Qualitative Review", lines)

    def _render_text_card(self, parent: ttk.Frame, title: str, lines: Sequence[str]) -> None:
        """Render a titled card containing bulleted explanation lines."""
        card = ttk.Frame(parent, style="Card.TFrame", padding=10)
        card.pack(fill="x", pady=(0, 8))
        ttk.Label(card, text=title, style="CardHeading.TLabel").pack(anchor="w")
        for line in lines:
            ttk.Label(card, text=f"\u2022 {line}", style="Card.TLabel", wraplength=630).pack(
                anchor="w", padx=(8, 0), pady=(3, 0)
            )


class CustomTickersDialog(tk.Toplevel):
    """Multi-line ticker input dialog for launching custom batch screens."""

    def __init__(self, master: tk.Misc, *, initial_text: str = "") -> None:
        super().__init__(master)
        configure_modal(self, master, "Screen Custom Tickers", "480x340")
        self.result: list[str] | None = None
        self.error_var = tk.StringVar(value="")
        ttk.Label(
            self,
            text="Enter US ticker symbols separated by spaces, commas, or new lines:",
            style="Heading.TLabel",
        ).pack(anchor="w", padx=12, pady=(12, 6))
        self.text = tk.Text(
            self,
            height=10,
            bg=DARK_PALETTE.surface,
            fg=DARK_PALETTE.text,
            insertbackground=DARK_PALETTE.accent,
            font=(MONO_FONT_FAMILY, 10),
            relief="flat",
            padx=8,
            pady=8,
        )
        self.text.pack(fill="both", expand=True, padx=12)
        if initial_text:
            self.text.insert("1.0", initial_text)
        self._build_footer()

    def _build_footer(self) -> None:
        """Render validation error label and Cancel / Screen Tickers buttons."""
        tk.Label(
            self,
            textvariable=self.error_var,
            bg=DARK_PALETTE.canvas,
            fg=DARK_PALETTE.fail_fg,
            font=FONT_BODY,
            anchor="w",
        ).pack(fill="x", padx=12, pady=(4, 0))
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=12, pady=12)
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(
            bar, text="Screen Tickers", style="Accent.TButton", command=self._on_submit
        ).pack(side="right", padx=(0, 8))

    def _on_submit(self) -> None:
        """Validate ticker text and close dialog on success."""
        tickers = parse_ticker_list(self.text.get("1.0", "end"))
        if not tickers:
            self.error_var.set("Enter at least one valid US ticker symbol.")
            return
        self.result = tickers
        self.destroy()

    def show_modal(self) -> list[str] | None:
        """Block until the user submits or cancels, returning parsed tickers or None."""
        self.grab_set()
        self.wait_window()
        return self.result


class UnmatchedHoldingsDialog(tk.Toplevel):
    """Read-only modal listing ETF N-PORT holdings that could not be confirmed by market price."""

    def __init__(self, master: tk.Misc, unmatched: Sequence[Mapping[str, Any]]) -> None:
        super().__init__(master)
        configure_modal(self, master, f"Unmatched ETF Holdings ({len(unmatched)})", "840x480")
        ttk.Label(
            self,
            text="Excluded holdings where market prices did not confirm a ticker:",
            style="Muted.TLabel",
        ).pack(anchor="w", padx=12, pady=(12, 6))
        self.table = SortableTreeview(self, _UNMATCHED_COLUMNS)
        self.table.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        rows = [
            TreeRow(
                row_id=f"u-{idx}",
                values={
                    "fund": item.get("fund", ""),
                    "name": item.get("name", ""),
                    "cusip": item.get("cusip", ""),
                    "weight": f"{float(w):.2f}%" if is_number(w := item.get("weight")) else "n/a",
                    "reason": item.get("reason", ""),
                },
                sort_values={"weight": item.get("weight")},
                tone="warn" if item.get("no_price") else None,
            )
            for idx, item in enumerate(unmatched)
        ]
        self.table.set_rows(rows)
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=12, pady=(0, 12))
        ttk.Button(bar, text="Close", command=self.destroy).pack(side="right")


__all__ = [
    "CustomTickersDialog",
    "UnmatchedHoldingsDialog",
    "WhyDecisionDialog",
    "configure_modal",
    "parse_ticker_list",
]
