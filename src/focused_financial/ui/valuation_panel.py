"""Interactive offline DCF/DDM Valuation Workbench and Margin-of-Safety panel."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Mapping
from tkinter import ttk
from typing import Any

from focused_financial.engine.config import DEFAULT_MOS_POLICY, MOS_POLICIES
from focused_financial.engine.errors import AnalysisError, ValidationError
from focused_financial.engine.models import ManualSection
from focused_financial.engine.util import fmt_pct, is_number
from focused_financial.ui import gate_valuation_rows as gv
from focused_financial.ui.services import DesktopServices
from focused_financial.ui.widgets import ScrollableFrame, SortableTreeview, StatCard, StatusBadge

SCENARIO_HEIGHT: int = 4  # Bear / Base / Bull scenario rows with clean vertical padding.


def _fmt_input_num(val: object, *, is_pct: bool = False) -> str:
    """Format an optional numeric field for pre-filling valuation Entry boxes."""
    if not is_number(val):
        return ""
    num = float(val) * gv.PCT_SCALE if is_pct else float(val)
    return f"{num:.2f}"


class ValuationPanel(ttk.Frame):
    """Displays DCF/DDM scenarios, Town cross-checks, and live offline override controls."""

    def __init__(
        self,
        master: tk.Misc,
        services: DesktopServices,
        *,
        on_recalculated: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        super().__init__(master, style="TFrame")
        self._services = services
        self._on_recalculated = on_recalculated
        self._ticker: str | None = None
        self._scenarios_input: dict[str, dict[str, Any]] = {}
        self.checks_var = tk.StringVar(value="")
        self.warnings_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="")
        self.policy_var = tk.StringVar(value="")
        self.price_var = tk.StringVar(value="")
        self.shares_var = tk.StringVar(value="")
        self.cf0_var = tk.StringVar(value="")
        self.g1_var = tk.StringVar(value="")
        self.g2_var = tk.StringVar(value="")
        self.tg_var = tk.StringVar(value="")
        self.rate_var = tk.StringVar(value="")
        scroll = ScrollableFrame(self)
        scroll.pack(fill="both", expand=True)
        self._build_summary(scroll.body)
        self._build_scenarios_table(scroll.body)
        self._build_overrides_form(scroll.body)
        self.clear()

    def _build_summary(self, parent: ttk.Frame) -> None:
        """Build model badge, valuation KPI cards, Town cross-checks, and warning banner."""
        top = ttk.Frame(parent, style="TFrame", padding=(6, 6, 6, 2))
        top.pack(fill="x")
        ttk.Label(top, text="Valuation Workbench & Cross-Checks", style="Heading.TLabel").pack(
            side="left"
        )
        self.model_badge = StatusBadge(top, "FCFE DCF", "info")
        self.model_badge.pack(side="right")
        kpis = ttk.Frame(parent, style="TFrame", padding=(6, 4))
        kpis.pack(fill="x")
        self.price_card = StatCard(kpis, "Current Price")
        self.base_card = StatCard(kpis, "Base Intrinsic Value")
        self.mos_card = StatCard(kpis, "MoS Buy Limit")
        self.rev_card = StatCard(kpis, "Reverse DCF Growth")
        for idx, card in enumerate((self.price_card, self.base_card, self.mos_card, self.rev_card)):
            card.grid(row=0, column=idx, sticky="ew", padx=(0 if idx == 0 else 6, 0))
            kpis.columnconfigure(idx, weight=1)
        ttk.Label(parent, textvariable=self.checks_var, style="TLabel").pack(
            anchor="w", padx=8, pady=(2, 0)
        )
        ttk.Label(parent, textvariable=self.warnings_var, style="Muted.TLabel").pack(
            anchor="w", padx=8, pady=(0, 4)
        )

    def _build_scenarios_table(self, parent: ttk.Frame) -> None:
        """Build Bear / Base / Bull scenario comparison Treeview."""
        box = ttk.LabelFrame(parent, text="Bear / Base / Bull Valuation Scenarios", padding=6)
        box.pack(fill="x", padx=6, pady=4)
        self.scenarios_tree = SortableTreeview(box, gv.SCENARIO_COLS)
        self.scenarios_tree.tree.configure(height=SCENARIO_HEIGHT)
        self.scenarios_tree.pack(fill="x")

    def _build_override_fields(self, box: ttk.LabelFrame) -> None:
        """Build 2-row grid of numeric override Entry controls."""
        grid = ttk.Frame(box, style="Card.TFrame")
        grid.pack(fill="x")
        fields = (
            ("Price Override ($):", self.price_var),
            ("Shares Override:", self.shares_var),
            ("Base CF0 / DPS ($):", self.cf0_var),
            ("g1 Yrs 1-5 (%):", self.g1_var),
            ("g2 Yrs 6-10 (%):", self.g2_var),
            ("Terminal g (%):", self.tg_var),
            ("Cost of Equity (%):", self.rate_var),
        )
        for idx, (label, var) in enumerate(fields):
            r, c = divmod(idx, 4)
            ttk.Label(grid, text=label, style="CardMuted.TLabel").grid(
                row=r * 2, column=c, sticky="w", padx=4
            )
            ttk.Entry(grid, textvariable=var, width=16).grid(
                row=r * 2 + 1, column=c, sticky="ew", padx=4, pady=(0, 6)
            )
            grid.columnconfigure(c, weight=1)

    def _build_overrides_form(self, parent: ttk.Frame) -> None:
        """Build editable offline override controls and Recalculate / Reset action buttons."""
        box = ttk.LabelFrame(parent, text="Offline Assumption & MoS Policy Overrides", padding=8)
        box.pack(fill="x", padx=6, pady=(4, 8))
        pol_row = ttk.Frame(box, style="Card.TFrame")
        pol_row.pack(fill="x", pady=(0, 6))
        ttk.Label(pol_row, text="Margin-of-Safety Policy:", style="Card.TLabel").pack(side="left")
        ttk.Combobox(
            pol_row,
            textvariable=self.policy_var,
            values=gv.POLICY_OPTIONS,
            state="readonly",
            width=48,
        ).pack(side="left", padx=8)
        self._build_override_fields(box)
        bar = ttk.Frame(box, style="Card.TFrame")
        bar.pack(fill="x", pady=(4, 0))
        ttk.Button(
            bar, text="Recalculate (Offline)", style="Accent.TButton", command=self.recalculate
        ).pack(side="left")
        ttk.Button(bar, text="Reset Overrides", command=self.reset_overrides).pack(
            side="left", padx=6
        )
        ttk.Label(bar, textvariable=self.status_var, style="CardMuted.TLabel").pack(
            side="left", padx=8
        )

    def _populate_inputs(self, val: Mapping[str, Any], manual: Mapping[str, Any]) -> None:
        """Populate editable override controls from the loaded valuation payload."""
        pol = str(val.get("policy") or DEFAULT_MOS_POLICY)
        pol_obj = MOS_POLICIES.get(pol) or MOS_POLICIES[DEFAULT_MOS_POLICY]
        self.policy_var.set(f"{pol_obj.key} - {pol_obj.label}")
        mval = manual.get(ManualSection.VALUATION.value)
        mval_map: Mapping[str, Any] = mval if isinstance(mval, Mapping) else {}
        self.price_var.set(_fmt_input_num(mval_map.get("price")))
        raw_sh = mval_map.get("shares")
        self.shares_var.set(f"{float(raw_sh):.0f}" if is_number(raw_sh) else "")
        raw_sc = val.get("scenarios_input")
        sc_map: Mapping[str, Any] = raw_sc if isinstance(raw_sc, Mapping) else {}
        self._scenarios_input = {k: dict(v) for k, v in sc_map.items() if isinstance(v, Mapping)}
        base = self._scenarios_input.get("base") or {}
        self.cf0_var.set(_fmt_input_num(base.get("cf0")))
        self.g1_var.set(_fmt_input_num(base.get("g1"), is_pct=True))
        self.g2_var.set(_fmt_input_num(base.get("g2"), is_pct=True))
        self.tg_var.set(_fmt_input_num(base.get("tg"), is_pct=True))
        self.rate_var.set(_fmt_input_num(base.get("rate"), is_pct=True))

    def load_analysis(self, result: Mapping[str, Any] | None) -> None:
        """Render DCF/DDM scenarios, Town cross-checks, KPIs, and inputs for ``result``."""
        if not result:
            self.clear()
            return
        self._ticker = str(result.get("ticker") or "")
        self.status_var.set("")
        raw_val = result.get("valuation")
        val: Mapping[str, Any] = raw_val if isinstance(raw_val, Mapping) else {}
        raw_man = result.get("manual")
        man: Mapping[str, Any] = raw_man if isinstance(raw_man, Mapping) else {}
        badge, checks, warns = gv.valuation_summary_texts(val)
        self.model_badge.set_status(badge, "info")
        self.checks_var.set(checks)
        self.warnings_var.set(warns)
        px, base_v, mos_v = val.get("price"), val.get("base_value"), val.get("mos_price")
        self.price_card.update_value(
            f"${float(px):,.2f}" if is_number(px) else "\u2014",
            str(val.get("price_source") or ""),
        )
        self.base_card.update_value(
            f"${float(base_v):,.2f}" if is_number(base_v) else "\u2014",
            str(val.get("shares_source") or "")[:36],
            "info",
        )
        dec = result.get("decision") if isinstance(result.get("decision"), Mapping) else {}
        buy_lim = dec.get("buy_limit") if isinstance(dec, Mapping) else mos_v
        mos_tone = "pass" if is_number(buy_lim) else "warn"
        self.mos_card.update_value(
            f"${float(buy_lim):,.2f}" if is_number(buy_lim) else "Withheld",
            str(val.get("policy") or ""),
            mos_tone,
        )
        rev = val.get("reverse_dcf_growth")
        self.rev_card.update_value(fmt_pct(rev, 1) if is_number(rev) else "N/A", "Implied 10y g")
        self.scenarios_tree.set_rows(gv.scenario_rows(val))
        self._populate_inputs(val, man)

    def recalculate(self) -> dict[str, Any] | None:
        """Validate editable inputs and run zero-network ``DesktopServices.recalculate``."""
        if not self._ticker:
            self.status_var.set("Analyze a company before recalculating.")
            return None
        raw = gv.ValuationFormRaw(
            policy=self.policy_var.get(),
            price=self.price_var.get(),
            shares=self.shares_var.get(),
            cf0=self.cf0_var.get(),
            g1_pct=self.g1_var.get(),
            g2_pct=self.g2_var.get(),
            tg_pct=self.tg_var.get(),
            rate_pct=self.rate_var.get(),
        )
        try:
            overrides = gv.build_valuation_overrides(raw, self._scenarios_input)
            updated = self._services.recalculate(self._ticker, overrides)
        except (ValidationError, AnalysisError) as exc:
            self.status_var.set(f"Recalculate error: {exc}")
            return None
        self.load_analysis(updated)
        self.status_var.set("Recalculated valuation and decision offline.")
        if self._on_recalculated is not None:
            self._on_recalculated(updated)
        return updated

    def reset_overrides(self) -> dict[str, Any] | None:
        """Clear saved valuation overrides and recalculate pure mechanical defaults offline."""
        if not self._ticker:
            self.status_var.set("Analyze a company before resetting overrides.")
            return None
        self._services.clear_manual(self._ticker, ManualSection.VALUATION)
        try:
            updated = self._services.recalculate(self._ticker, {})
        except AnalysisError as exc:
            self.status_var.set(f"Reset failed: {exc}")
            return None
        self.load_analysis(updated)
        self.status_var.set("Reset to mechanical default valuation assumptions.")
        if self._on_recalculated is not None:
            self._on_recalculated(updated)
        return updated

    def clear(self) -> None:
        """Reset valuation panel KPIs, scenario table, and override fields."""
        self._ticker = None
        self._scenarios_input = {}
        self.model_badge.set_status("FCFE DCF", "info")
        for card in (self.price_card, self.base_card, self.mos_card, self.rev_card):
            card.update_value("\u2014", "")
        self.checks_var.set("")
        self.warnings_var.set("")
        self.status_var.set("")
        self.scenarios_tree.set_rows([])
        for var in (
            self.price_var,
            self.shares_var,
            self.cf0_var,
            self.g1_var,
            self.g2_var,
            self.tg_var,
            self.rate_var,
        ):
            var.set("")


__all__ = ["ValuationPanel"]
