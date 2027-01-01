"""Investability Score Breakdown and 10-Year Financial History Analyze sub-tab panels."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Mapping
from tkinter import ttk
from typing import Any

from focused_financial.engine.ranking import PILLARS
from focused_financial.engine.util import fmt_money, fmt_pct, is_number
from focused_financial.ui.widgets import ColumnSpec, SortableTreeview, StatusBadge, TreeRow

_SCORE_COLUMNS: tuple[ColumnSpec, ...] = (
    ColumnSpec("pillar", "Pillar", width=95),
    ColumnSpec("label", "Component Check", width=270),
    ColumnSpec("value", "Observed", width=180),
    ColumnSpec("points", "Pts", width=65, anchor="e", numeric=True),
    ColumnSpec("max", "Max", width=60, anchor="e", numeric=True),
    ColumnSpec("note", "Section / Note", width=210),
)

_HISTORY_COLUMNS: tuple[ColumnSpec, ...] = (
    ColumnSpec("fy", "FY", width=55, anchor="center", numeric=True),
    ColumnSpec("period_end", "Period End", width=90, anchor="center"),
    ColumnSpec("revenue", "Revenue", width=95, anchor="e", numeric=True),
    ColumnSpec("ebit", "EBIT", width=90, anchor="e", numeric=True),
    ColumnSpec("net_income", "Net Income", width=95, anchor="e", numeric=True),
    ColumnSpec("eps_diluted", "EPS", width=70, anchor="e", numeric=True),
    ColumnSpec("operating_cashflow", "CFO", width=90, anchor="e", numeric=True),
    ColumnSpec("capex", "Capex", width=85, anchor="e", numeric=True),
    ColumnSpec("free_cashflow", "FCF", width=90, anchor="e", numeric=True),
    ColumnSpec("total_debt", "Total Debt", width=95, anchor="e", numeric=True),
    ColumnSpec("equity", "Equity", width=95, anchor="e", numeric=True),
    ColumnSpec("bvps", "BVPS", width=70, anchor="e", numeric=True),
    ColumnSpec("roic", "ROIC", width=70, anchor="e", numeric=True),
    ColumnSpec("roe", "ROE", width=70, anchor="e", numeric=True),
    ColumnSpec("dps", "DPS", width=65, anchor="e", numeric=True),
)

_STRONG_COMPONENT_SHARE: float = 0.75  # Highlight components scoring >= 75% of max in green.


def _fmt_per_share(value: object) -> str:
    """Format a per-share USD value (EPS, BVPS, DPS) cleanly, or 'n/a'."""
    return f"${float(value):,.2f}" if is_number(value) else "n/a"


def _component_tone(comp: Mapping[str, Any]) -> str | None:
    """Choose semantic row tone for one investability score component."""
    if comp.get("missing"):
        return "warn"
    pts, max_pts = comp.get("points"), comp.get("max")
    if is_number(pts) and is_number(max_pts) and max_pts > 0:
        if float(pts) / float(max_pts) >= _STRONG_COMPONENT_SHARE:
            return "pass"
        if float(pts) <= 0.0:
            return "fail"
    return None


def _penalty_summary(ranking: Mapping[str, Any]) -> str:
    """Format red-flag, commodity-producer, and missing-evidence deduction summary."""
    parts: list[str] = []
    penalty = ranking.get("penalty")
    flags = ranking.get("red_flags") or ()
    if is_number(penalty) and float(penalty) > 0:
        parts.append(f"Red flags: -{float(penalty):.1f} pts ({len(flags)} triggered)")
    comm = ranking.get("commodity")
    comm_pen = ranking.get("commodity_penalty")
    if comm and is_number(comm_pen) and float(comm_pen) > 0:
        parts.append(f"Commodity ({comm}): -{float(comm_pen):.1f} pts")
    missing = int(ranking.get("missing") or 0)
    if missing > 0:
        parts.append(f"Missing inputs: {missing} (0.3x weight)")
    return "  |  ".join(parts) if parts else "No red-flag or commodity deductions."


class ScoreBreakdownPanel(ttk.Frame):
    """Displays 0-100 investability score, 5 pillar bars, deductions, and component table."""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master, style="TFrame", padding=8)
        self._pillar_bars: dict[str, tuple[ttk.Progressbar, ttk.Label]] = {}
        self._build_header()
        self._build_pillar_bars()
        self.table = SortableTreeview(self, _SCORE_COLUMNS)
        self.table.pack(fill="both", expand=True, pady=(8, 0))

    def _build_header(self) -> None:
        """Build top overall score badge and red-flag/commodity deduction banner."""
        top = ttk.Frame(self, style="Card.TFrame", padding=10)
        top.pack(fill="x")
        self.score_badge = StatusBadge(top, "No Score", "info")
        self.score_badge.pack(side="left")
        self.meta_lbl = ttk.Label(
            top, text="Load a company to view scoring.", style="CardMuted.TLabel"
        )
        self.meta_lbl.pack(side="left", padx=(12, 0))

    def _build_pillar_bars(self) -> None:
        """Build the five 100-point investability pillar progress indicators."""
        grid = ttk.Frame(self, style="Card.TFrame", padding=(10, 8))
        grid.pack(fill="x", pady=(8, 0))
        for idx, (key, (label, max_pts)) in enumerate(PILLARS.items()):
            grid.columnconfigure(idx, weight=1)
            col = ttk.Frame(grid, style="Card.TFrame")
            col.grid(row=0, column=idx, sticky="ew", padx=6)
            lbl = ttk.Label(col, text=f"{label}: 0.0/{max_pts}", style="CardMuted.TLabel")
            lbl.pack(anchor="w")
            bar = ttk.Progressbar(col, maximum=float(max_pts), mode="determinate")
            bar.pack(fill="x", pady=(3, 0))
            self._pillar_bars[key] = (bar, lbl)

    def _reset_pillars(self) -> None:
        """Reset all five pillar progress bars to zero."""
        for key, (label, max_pts) in PILLARS.items():
            bar, lbl = self._pillar_bars[key]
            bar["value"] = 0.0
            lbl.configure(text=f"{label}: 0.0/{max_pts}")

    def load_analysis(self, result: Mapping[str, Any] | None) -> None:
        """Populate score badge, pillar bars, deductions, and component table from ``result``."""
        ranking = (result or {}).get("ranking")
        if not isinstance(ranking, Mapping) or not is_number(ranking.get("score")):
            self.score_badge.set_status("Score Unavailable", "info")
            self.meta_lbl.configure(text="No ranking data available.")
            self._reset_pillars()
            self.table.set_rows([])
            return
        tier = int(ranking.get("tier") or 4)
        tone = {1: "pass", 2: "info", 3: "warn"}.get(tier, "fail")
        tier_label = str(ranking.get("tier_label") or f"Tier {tier}")
        self.score_badge.set_status(f"{float(ranking['score']):.1f} / 100  ({tier_label})", tone)
        self.meta_lbl.configure(text=_penalty_summary(ranking))
        pillars_data = ranking.get("pillars") or {}
        for key, (label, max_pts) in PILLARS.items():
            entry = pillars_data.get(key) if isinstance(pillars_data, Mapping) else None
            pts = (
                float(entry["points"])
                if isinstance(entry, Mapping) and is_number(entry.get("points"))
                else 0.0
            )
            bar, lbl = self._pillar_bars[key]
            bar["value"] = min(float(max_pts), max(0.0, pts))
            lbl.configure(text=f"{label}: {pts:.1f}/{max_pts}")
        rows = [
            self._component_row(idx, comp)
            for idx, comp in enumerate(ranking.get("components") or ())
            if isinstance(comp, Mapping)
        ]
        self.table.set_rows(rows)

    def _component_row(self, idx: int, comp: Mapping[str, Any]) -> TreeRow:
        """Build one SortableTreeview row for a score component dict."""
        note_parts = [str(comp.get("section") or ""), str(comp.get("note") or "")]
        note = " — ".join(p for p in note_parts if p)
        pts = comp.get("points")
        max_pts = comp.get("max")
        return TreeRow(
            row_id=f"c-{idx}",
            values={
                "pillar": str(comp.get("pillar") or "").title(),
                "label": str(comp.get("label") or ""),
                "value": str(comp.get("value") or "n/a"),
                "points": f"{float(pts):.1f}" if is_number(pts) else "n/a",
                "max": f"{float(max_pts):.0f}" if is_number(max_pts) else "n/a",
                "note": note,
            },
            sort_values={"points": pts, "max": max_pts},
            tone=_component_tone(comp),
        )


def _history_row(idx: int, item: Mapping[str, Any], roic_val: object) -> TreeRow:
    """Format one annual history record into a sortable TreeRow."""
    fy = item.get("fiscal_year")
    equity = item.get("equity", item.get("total_equity"))
    bvps = item.get("bvps", item.get("book_value_per_share"))
    return TreeRow(
        row_id=f"fy-{fy if fy is not None else idx}",
        values={
            "fy": str(fy) if fy is not None else "n/a",
            "period_end": str(item.get("period_end") or ""),
            "revenue": fmt_money(item.get("revenue")),
            "ebit": fmt_money(item.get("ebit")),
            "net_income": fmt_money(item.get("net_income")),
            "eps_diluted": _fmt_per_share(item.get("eps_diluted")),
            "operating_cashflow": fmt_money(item.get("operating_cashflow")),
            "capex": fmt_money(item.get("capex")),
            "free_cashflow": fmt_money(item.get("free_cashflow")),
            "total_debt": fmt_money(item.get("total_debt")),
            "equity": fmt_money(equity),
            "bvps": _fmt_per_share(bvps),
            "roic": fmt_pct(roic_val if is_number(roic_val) else None),
            "roe": fmt_pct(item.get("roe")),
            "dps": _fmt_per_share(item.get("dps")),
        },
        sort_values={**item, "fy": fy, "equity": equity, "bvps": bvps, "roic": roic_val},
    )


class FinancialHistoryPanel(ttk.Frame):
    """Displays newest-first 10-year annual income, cash flow, balance sheet, and return rows."""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master, style="TFrame", padding=8)
        ttk.Label(
            self,
            text="Split-Adjusted Annual Financial History (Newest First)",
            style="Heading.TLabel",
        ).pack(anchor="w", pady=(0, 6))
        self.table = SortableTreeview(self, _HISTORY_COLUMNS)
        self.table.pack(fill="both", expand=True)

    def load_analysis(self, result: Mapping[str, Any] | None) -> None:
        """Populate the 10-year financial history table from ``result['annual']`` and ``roic``."""
        annual = (result or {}).get("annual") or ()
        roic_map = {
            int(item["fiscal_year"]): item.get("roic")
            for item in ((result or {}).get("roic") or ())
            if isinstance(item, Mapping) and is_number(item.get("fiscal_year"))
        }
        rows = [
            _history_row(
                idx,
                item,
                roic_map.get(int(fy)) if is_number(fy := item.get("fiscal_year")) else None,
            )
            for idx, item in enumerate(annual)
            if isinstance(item, Mapping)
        ]
        self.table.set_rows(rows)


__all__ = ["FinancialHistoryPanel", "ScoreBreakdownPanel"]
