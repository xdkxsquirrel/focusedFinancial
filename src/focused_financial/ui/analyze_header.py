"""Top search bar, semantic decision banner (with Part A override), and 6 KPI cards."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from tkinter import ttk
from typing import Any

from focused_financial.engine.listing import JUDGMENT_FAIL_LABEL, JUDGMENT_FAIL_TONE
from focused_financial.engine.util import fmt_pct, fmt_ratio, is_number
from focused_financial.ui.widgets import StatCard, StatusBadge


@dataclass(frozen=True)
class AnalyzeBarHandlers:
    """Action callbacks wired from AnalyzeView into AnalyzeHeader controls."""

    on_analyze: Callable[[bool], object]
    on_why: Callable[[], object]
    on_export: Callable[[], object]


def _as_map(val: object) -> Mapping[str, Any]:
    """Narrow an untyped JSON object to a Mapping, defaulting to an empty dict."""
    return val if isinstance(val, Mapping) else {}


def _fmt_price(val: object) -> str:
    """Format a USD per-share price or return an em-dash."""
    return f"${float(val):,.2f}" if is_number(val) else "\u2014"


def effective_banner_info(
    result: Mapping[str, Any], judgment_summary: Mapping[str, Any] | None
) -> tuple[str, str, str]:
    """Resolve ``(badge_text, tone, subtitle)``, enforcing Part A failing-judgment override."""
    dec = _as_map(result.get("decision"))
    mech_label = str(dec.get("label") or dec.get("code") or "UNKNOWN")
    mech_tone = str(dec.get("tone") or "info")
    cls = _as_map(result.get("classification"))
    parts = [
        str(p)
        for p in (cls.get("label"), cls.get("sector"), str(result.get("analyzed_at") or "")[:10])
        if p
    ]
    if judgment_summary and judgment_summary.get("failed"):
        failed = ", ".join(str(x) for x in judgment_summary["failed"])
        note = f"Mechanical: {mech_label} | Part A failing judgment: {failed}"
        return JUDGMENT_FAIL_LABEL, JUDGMENT_FAIL_TONE, "  |  ".join([*parts, note])
    if judgment_summary and judgment_summary.get("due"):
        parts.append("Qualitative review due")
    return mech_label, mech_tone, "  |  ".join(parts)


class AnalyzeHeader(ttk.Frame):
    """Top ticker search bar, Part A decision banner, and 6 summary KPI StatCards."""

    def __init__(self, master: tk.Misc, handlers: AnalyzeBarHandlers) -> None:
        super().__init__(master, style="TFrame")
        self.ticker_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="Enter a US ticker symbol to analyze.")
        self.title_var = tk.StringVar(value="No company selected")
        self.meta_var = tk.StringVar(value="")
        self._build_search_bar(handlers)
        self._build_banner()
        self._build_kpis()

    def _build_search_bar(self, h: AnalyzeBarHandlers) -> None:
        """Build ticker entry (Return-bound), Analyze/Refresh/Why/Export buttons, and status."""
        bar = ttk.Frame(self, style="Card.TFrame", padding=(8, 6))
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, text="Ticker:", style="CardHeading.TLabel").pack(side="left")
        entry = ttk.Entry(bar, textvariable=self.ticker_var, width=12)
        entry.pack(side="left", padx=(6, 8))
        entry.bind("<Return>", lambda _e: h.on_analyze(False))
        self.analyze_btn = ttk.Button(
            bar, text="Analyze", style="Accent.TButton", command=lambda: h.on_analyze(False)
        )
        self.refresh_btn = ttk.Button(bar, text="Force Refresh", command=lambda: h.on_analyze(True))
        self.why_btn = ttk.Button(bar, text="Why Decision?", command=h.on_why)
        self.export_btn = ttk.Button(bar, text="Export Worksheet", command=h.on_export)
        for btn in (self.analyze_btn, self.refresh_btn, self.why_btn, self.export_btn):
            btn.pack(side="left", padx=(0, 6))
        ttk.Label(bar, textvariable=self.status_var, style="CardMuted.TLabel").pack(
            side="left", padx=8
        )

    def _build_banner(self) -> None:
        """Build semantic decision StatusBadge and company scope/override header."""
        card = ttk.Frame(self, style="Card.TFrame", padding=(10, 8))
        card.pack(fill="x", pady=(0, 6))
        self.decision_badge = StatusBadge(card, "READY", "info")
        self.decision_badge.pack(side="left")
        info = ttk.Frame(card, style="Card.TFrame")
        info.pack(side="left", fill="x", expand=True, padx=(12, 0))
        ttk.Label(info, textvariable=self.title_var, style="CardHeading.TLabel").pack(anchor="w")
        ttk.Label(info, textvariable=self.meta_var, style="CardMuted.TLabel").pack(anchor="w")

    def _build_kpis(self) -> None:
        """Build the six summary KPI StatCards in a responsive single row."""
        row = ttk.Frame(self, style="TFrame")
        row.pack(fill="x", pady=(0, 6))
        self.price_card = StatCard(row, "Price")
        self.base_card = StatCard(row, "Base Value")
        self.mos_card = StatCard(row, "MoS Buy Limit")
        self.debt_fcf_card = StatCard(row, "Debt / TTM FCF")
        self.score_card = StatCard(row, "Investability Score")
        self.yield_card = StatCard(row, "Dividend Yield")
        self._cards = (
            self.price_card,
            self.base_card,
            self.mos_card,
            self.debt_fcf_card,
            self.score_card,
            self.yield_card,
        )
        for idx, card in enumerate(self._cards):
            card.grid(row=0, column=idx, sticky="ew", padx=(0 if idx == 0 else 6, 0))
            row.columnconfigure(idx, weight=1)

    def set_busy(self, busy: bool) -> None:
        """Disable Analyze and Force Refresh buttons while an SEC fetch runs."""
        state = "disabled" if busy else "normal"
        self.analyze_btn.configure(state=state)
        self.refresh_btn.configure(state=state)

    def render(
        self,
        result: Mapping[str, Any],
        judgment_summary: Mapping[str, Any] | None,
        div_yield: float | None,
    ) -> None:
        """Populate decision banner and all 6 KPI cards from ``result``."""
        badge_text, tone, subtitle = effective_banner_info(result, judgment_summary)
        self.decision_badge.set_status(badge_text, tone)
        self.title_var.set(f"{result.get('ticker', '')} \u2014 {result.get('name', '')}")
        self.meta_var.set(subtitle)
        val, fin = _as_map(result.get("valuation")), _as_map(result.get("financial_gate"))
        dec, rk = _as_map(result.get("decision")), _as_map(result.get("ranking"))
        self.price_card.update_value(
            _fmt_price(result.get("price")), str(result.get("price_source") or "")
        )
        self.base_card.update_value(
            _fmt_price(val.get("base_value")), str(val.get("model") or "").upper(), "info"
        )
        buy_lim = dec.get("buy_limit")
        self.mos_card.update_value(
            _fmt_price(buy_lim) if is_number(buy_lim) else "Withheld",
            str(val.get("policy") or ""),
            "pass" if is_number(buy_lim) else "warn",
        )
        fin_status = str(fin.get("status") or "").lower()
        self.debt_fcf_card.update_value(
            fmt_ratio(fin.get("ratio")), str(fin.get("status") or ""), fin_status or None
        )
        score = rk.get("score")
        self.score_card.update_value(
            f"{float(score):.1f} / 100" if is_number(score) else "\u2014",
            f"Tier {rk['tier']}" if rk.get("tier") else "",
            "info",
        )
        self.yield_card.update_value(
            fmt_pct(div_yield, 2) if is_number(div_yield) else "\u2014", "Annualized"
        )

    def clear(self) -> None:
        """Reset banner and KPI cards to idle placeholder state."""
        self.decision_badge.set_status("READY", "info")
        self.title_var.set("No company selected")
        self.meta_var.set("")
        for card in self._cards:
            card.update_value("\u2014", "")


__all__ = ["AnalyzeBarHandlers", "AnalyzeHeader", "effective_banner_info"]
