"""Big Five & Section 14 Red Flags and Decision Audit Log / Worksheet Export sub-tab panels."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Any

from focused_financial.engine.errors import AnalysisError
from focused_financial.engine.util import fmt_pct, fmt_ratio, is_number
from focused_financial.ui.services import DesktopServices
from focused_financial.ui.widgets import ColumnSpec, SortableTreeview, TreeRow

SavePathFn = Callable[[str], Path | None]

_BIG5_COLUMNS: tuple[ColumnSpec, ...] = (
    ColumnSpec("label", "Metric (Target >= 10%)", width=190),
    ColumnSpec("y10", "10-Yr CAGR", width=125, anchor="e", numeric=True),
    ColumnSpec("y5", "5-Yr CAGR", width=125, anchor="e", numeric=True),
    ColumnSpec("y3", "3-Yr CAGR", width=125, anchor="e", numeric=True),
    ColumnSpec("y1", "1-Yr CAGR", width=125, anchor="e", numeric=True),
)
_PROMPT_COLUMNS: tuple[ColumnSpec, ...] = (
    ColumnSpec("status", "Status", width=95, anchor="center"),
    ColumnSpec("label", "Section 7 / 14 Prompt", width=260),
    ColumnSpec("value", "Value", width=170),
    ColumnSpec("detail", "Research Note", width=320),
)
_FILING_COLUMNS: tuple[ColumnSpec, ...] = (
    ColumnSpec("form", "Form", width=80, anchor="center"),
    ColumnSpec("filing_date", "Filed", width=95, anchor="center"),
    ColumnSpec("report_date", "Period End", width=95, anchor="center"),
    ColumnSpec("accession", "Accession", width=165),
    ColumnSpec("url", "SEC EDGAR URL", width=360),
)
_LOG_COLUMNS: tuple[ColumnSpec, ...] = (
    ColumnSpec("analyzed_at", "Analyzed At", width=155),
    ColumnSpec("decision", "Decision", width=145),
    ColumnSpec("financial_status", "Fin Gate", width=85, anchor="center"),
    ColumnSpec("governance_status", "Gov Gate", width=85, anchor="center"),
    ColumnSpec("debt_to_fcf", "Debt/FCF", width=80, anchor="e", numeric=True),
    ColumnSpec("price", "Price", width=80, anchor="e", numeric=True),
    ColumnSpec("base_value", "Base", width=80, anchor="e", numeric=True),
    ColumnSpec("mos_price", "MoS Limit", width=85, anchor="e", numeric=True),
    ColumnSpec("policy", "Policy", width=75, anchor="center"),
)
_PROMPT_TONES: Mapping[str, str] = {"investigate": "warn", "ok": "pass", "note": "info"}
_DECISION_TONES: Mapping[str, str] = {
    "CANDIDATE": "pass",
    "WATCH_LIST": "info",
    "DO_NOT_INVEST_YET": "warn",
    "DO_NOT_INVEST": "fail",
}
_MAX_ROIC_SUMMARY_YEARS: int = 6  # Display up to 6 recent ROIC years in the summary strip.


def _fmt_price(val: object) -> str:
    """Format a USD per-share price or 'n/a'."""
    return f"${float(val):,.2f}" if is_number(val) else "n/a"


def _format_cell(cell: Mapping[str, Any] | None) -> tuple[str, float | None]:
    """Format one Big Five horizon cell, flagging sub-10% values with '*' and preserving n/m."""
    if not cell:
        return "n/a", None
    val = cell.get("value")
    if is_number(val):
        return f"{fmt_pct(val)}{'*' if cell.get('meets') is False else ''}", float(val)
    return str(cell.get("note") or "n/a"), None


def _roic_strip_text(roic_items: Sequence[Mapping[str, Any]]) -> str:
    """Summarize recent annual ROIC values and years meeting the 10% benchmark."""
    valid = [x for x in roic_items if isinstance(x, Mapping) and is_number(x.get("roic"))]
    if not valid:
        return "ROIC History: unavailable"
    meets = sum(1 for item in valid if item.get("meets"))
    recent = ", ".join(
        f"{x.get('fiscal_year')}: {fmt_pct(x.get('roic'))}" for x in valid[:_MAX_ROIC_SUMMARY_YEARS]
    )
    return f"ROIC >= 10%: {meets}/{len(valid)} yrs  |  Recent: {recent}"


def _default_save_path(ticker: str) -> Path | None:
    """Open native Windows Save File dialog for exporting a Markdown screening worksheet."""
    chosen = filedialog.asksaveasfilename(
        title=f"Export {ticker} Screening Worksheet",
        defaultextension=".md",
        initialfile=f"{ticker}_worksheet.md",
        filetypes=[("Markdown Worksheet", "*.md"), ("All Files", "*.*")],
    )
    return Path(chosen) if chosen else None


class BigFiveAndFlagsPanel(ttk.Frame):
    """Displays Big Five 10/5/3/1-yr CAGRs, ROIC summary, and Section 14 red flags."""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master, style="TFrame", padding=8)
        ttk.Label(
            self, text="Phil Town Big Five Growth (* marks CAGR below 10%)", style="Heading.TLabel"
        ).pack(anchor="w")
        self.big5_table = SortableTreeview(self, _BIG5_COLUMNS)
        self.big5_table.tree.configure(height=6)
        self.big5_table.pack(fill="x", pady=(4, 6))
        self.roic_lbl = ttk.Label(self, text="ROIC History: unavailable", style="Muted.TLabel")
        self.roic_lbl.pack(anchor="w", pady=(0, 8))
        ttk.Label(
            self, text="Non-Binding Research Prompts & Section 14 Red Flags", style="Heading.TLabel"
        ).pack(anchor="w")
        self.flags_table = SortableTreeview(self, _PROMPT_COLUMNS)
        self.flags_table.pack(fill="both", expand=True, pady=(4, 0))

    def load_analysis(self, result: Mapping[str, Any] | None) -> None:
        """Populate Big Five table, ROIC strip, and Section 14 prompts from ``result``."""
        src = result or {}
        self.big5_table.set_rows(
            [
                self._big5_row(i, r)
                for i, r in enumerate(src.get("big_five") or ())
                if isinstance(r, Mapping)
            ]
        )
        self.roic_lbl.configure(text=_roic_strip_text(src.get("roic") or ()))
        self.flags_table.set_rows(
            [
                TreeRow(
                    row_id=f"p-{idx}",
                    values={
                        "status": str(item.get("status") or "n/a").upper(),
                        "label": str(item.get("label") or ""),
                        "value": str(item.get("value") or "n/a"),
                        "detail": str(item.get("detail") or ""),
                    },
                    tone=_PROMPT_TONES.get(str(item.get("status") or "").lower()),
                )
                for idx, item in enumerate(src.get("research") or ())
                if isinstance(item, Mapping)
            ]
        )

    def _big5_row(self, idx: int, item: Mapping[str, Any]) -> TreeRow:
        """Build one Big Five row with per-span display strings and raw float sort keys."""
        by_span = {
            int(c["years"]): c
            for c in (item.get("cells") or ())
            if isinstance(c, Mapping) and is_number(c.get("years"))
        }
        vals: dict[str, object] = {"label": str(item.get("label") or item.get("key") or "")}
        sorts: dict[str, object] = {}
        meets_flags: list[bool] = []
        for span in (10, 5, 3, 1):
            cell = by_span.get(span)
            vals[f"y{span}"], sorts[f"y{span}"] = _format_cell(cell)
            if cell and isinstance(cell.get("meets"), bool):
                meets_flags.append(bool(cell["meets"]))
        tone = "pass" if meets_flags and all(meets_flags) else ("warn" if meets_flags else None)
        return TreeRow(row_id=f"b5-{idx}", values=vals, sort_values=sorts, tone=tone)


class AuditLogAndExportPanel(ttk.Frame):
    """Displays SEC source filings, decision audit log history, and Markdown worksheet export."""

    def __init__(
        self, master: tk.Misc, services: DesktopServices, *, save_path_fn: SavePathFn | None = None
    ) -> None:
        super().__init__(master, style="TFrame", padding=8)
        self._services = services
        self._save_path_fn: SavePathFn = save_path_fn or _default_save_path
        self._ticker: str | None = None
        self._filing_urls: dict[str, str] = {}
        self.status_var = tk.StringVar(value="")
        self._build_layout()

    def _build_layout(self) -> None:
        """Build export toolbar, SEC source filings table, and decision log table."""
        bar = ttk.Frame(self, style="TFrame")
        bar.pack(fill="x", pady=(0, 8))
        ttk.Button(
            bar,
            text="Export Markdown Worksheet (.md)",
            style="Accent.TButton",
            command=self.export_worksheet,
        ).pack(side="left")
        ttk.Button(bar, text="Copy Selected Filing URL", command=self.copy_selected_url).pack(
            side="left", padx=(8, 0)
        )
        ttk.Label(bar, textvariable=self.status_var, style="Muted.TLabel").pack(
            side="left", padx=(12, 0)
        )
        ttk.Label(self, text="SEC EDGAR Source Filings", style="Heading.TLabel").pack(anchor="w")
        self.filings_table = SortableTreeview(self, _FILING_COLUMNS)
        self.filings_table.tree.configure(height=4)
        self.filings_table.pack(fill="x", pady=(4, 8))
        ttk.Label(self, text="Decision Audit Log (State Transitions)", style="Heading.TLabel").pack(
            anchor="w"
        )
        self.log_table = SortableTreeview(self, _LOG_COLUMNS)
        self.log_table.pack(fill="both", expand=True, pady=(4, 0))

    def load_analysis(
        self, result: Mapping[str, Any] | None, history_rows: Sequence[Mapping[str, Any]] = ()
    ) -> None:
        """Populate source filings and decision-log transition rows for ``result``."""
        self._ticker = str(result["ticker"]) if result and result.get("ticker") else None
        self._filing_urls.clear()
        self.status_var.set("")
        filings = (result or {}).get("filings")
        f_rows: list[TreeRow] = []
        if isinstance(filings, Mapping):
            for slot, ref in filings.items():
                if isinstance(ref, Mapping):
                    url = str(ref.get("url") or "")
                    rid = f"f-{slot}"
                    self._filing_urls[rid] = url
                    f_rows.append(
                        TreeRow(
                            rid,
                            {
                                "form": str(ref.get("form") or slot),
                                "filing_date": str(ref.get("filing_date") or ""),
                                "report_date": str(ref.get("report_date") or ""),
                                "accession": str(ref.get("accession") or ""),
                                "url": url,
                            },
                        )
                    )
        self.filings_table.set_rows(f_rows)
        self.log_table.set_rows([self._log_row(i, item) for i, item in enumerate(history_rows)])

    def _log_row(self, idx: int, item: Mapping[str, Any]) -> TreeRow:
        """Format one ``analysis_log`` row into a SortableTreeview TreeRow."""
        dec = str(item.get("decision") or "")
        return TreeRow(
            row_id=f"log-{idx}",
            values={
                "analyzed_at": str(item.get("analyzed_at") or "")[:19].replace("T", " "),
                "decision": dec,
                "financial_status": str(item.get("financial_status") or ""),
                "governance_status": str(item.get("governance_status") or ""),
                "debt_to_fcf": fmt_ratio(item.get("debt_to_fcf")),
                "price": _fmt_price(item.get("price")),
                "base_value": _fmt_price(item.get("base_value")),
                "mos_price": _fmt_price(item.get("mos_price")),
                "policy": str(item.get("policy") or ""),
            },
            sort_values=item,
            tone=_DECISION_TONES.get(dec),
        )

    def copy_selected_url(self) -> str | None:
        """Copy the selected SEC filing URL to the system clipboard and return it."""
        url = self._filing_urls.get(self.filings_table.selected_id() or "")
        if not url:
            self.status_var.set("Select a filing row to copy its URL.")
            return None
        self.clipboard_clear()
        self.clipboard_append(url)
        self.status_var.set("Copied SEC filing URL to clipboard.")
        return url

    def export_worksheet(self) -> Path | None:
        """Export the active ticker's Section 15 Markdown worksheet to a user-selected path."""
        if not self._ticker:
            self.status_var.set("Analyze a company before exporting a worksheet.")
            return None
        try:
            markdown = self._services.export_worksheet(self._ticker)
        except AnalysisError as exc:
            self.status_var.set(str(exc))
            return None
        dest = self._save_path_fn(self._ticker)
        if dest is None:
            return None
        dest.write_text(markdown, encoding="utf-8")
        self.status_var.set(f"Exported worksheet to {dest.name}.")
        return dest


__all__ = ["AuditLogAndExportPanel", "BigFiveAndFlagsPanel", "SavePathFn"]
