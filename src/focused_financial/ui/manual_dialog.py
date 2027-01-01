"""Filing-pinned manual gate override modal supporting Ordinary, REIT, Bank, and Governance."""

from __future__ import annotations

import math
import tkinter as tk
from collections.abc import Mapping
from dataclasses import dataclass, field
from tkinter import ttk
from typing import Any, Literal

from focused_financial.engine.errors import ValidationError
from focused_financial.engine.models import ManualSection
from focused_financial.ui.dialogs import configure_modal
from focused_financial.ui.theme import DARK_PALETTE, FONT_BODY
from focused_financial.ui.widgets import ScrollableFrame

FieldKind = Literal["float", "bool", "choice"]


@dataclass(frozen=True)
class FieldSpec:
    """Declarative input specification for one manual gate override field."""

    key: str
    label: str
    kind: FieldKind
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class ManualDialogConfig:
    """Immutable configuration describing a filing-pinned manual override dialog session."""

    ticker: str
    section: ManualSection
    basis: str = ""
    initial: Mapping[str, Any] = field(default_factory=dict)


SECTION_FIELDS: Mapping[ManualSection, tuple[FieldSpec, ...]] = {
    ManualSection.FINANCIAL: (
        FieldSpec("debt_override", "Total Debt Override ($ USD)", "float"),
        FieldSpec("fcf_override", "TTM Free Cash Flow Override ($ USD)", "float"),
        FieldSpec(
            "meaningful_confirmed",
            "Confirm Debt/FCF is meaningful (Insurer / Financial)",
            "bool",
        ),
    ),
    ManualSection.REIT: (
        FieldSpec("reit_type", "REIT Classification", "choice", ("equity", "mortgage")),
        FieldSpec("r1_net_debt_to_ebitdare", "R1: Net Debt / EBITDAre (x, <= 5.0)", "float"),
        FieldSpec("r2_fixed_charge_coverage", "R2: Fixed-Charge Coverage (x, >= 3.0)", "float"),
        FieldSpec("r3_payout_pct", "R3: Dividend / AFFO Payout (%, <= 80)", "float"),
        FieldSpec("r4_funding_coverage_pct", "R4: 12-Month Funding Coverage (%, >= 100)", "float"),
        FieldSpec("r4_stressed_coverage", "R4: Stressed Coverage (x, >= 2.0)", "float"),
        FieldSpec("r4_no_breach", "R4: No Covenant Breach Under Stress", "bool"),
    ),
    ManualSection.BANK: (
        FieldSpec("k1_cet1_pct", "K1: CET1 Ratio (%, >= 12)", "float"),
        FieldSpec("k1_cet1_requirement_pct", "K1: Regulatory CET1 Minimum (%)", "float"),
        FieldSpec("k1_tier1_leverage_pct", "K1: Tier 1 Leverage Ratio (%, >= 6)", "float"),
        FieldSpec("k1_all_requirements_met", "K1: Meets All Regulatory Capital Rules", "bool"),
        FieldSpec("k2_lcr_pct", "K2: Liquidity Coverage Ratio LCR (%, >= 120)", "float"),
        FieldSpec("k2_nsfr_pct", "K2: Net Stable Funding Ratio NSFR (%, >= 110)", "float"),
        FieldSpec("k3_npl_pct", "K3: Non-Performing Loans (%, <= 2)", "float"),
        FieldSpec("k3_allowance_to_npl_pct", "K3: Allowance / NPL Coverage (%, >= 100)", "float"),
        FieldSpec("k4_downside_pass", "K4: Passes Severe Downside Stress Scenario", "bool"),
    ),
    ManualSection.GOVERNANCE: (
        FieldSpec("determination", "Manual Determination", "choice", ("", "PASS", "FAIL")),
    ),
}

_SECTION_TITLES: Mapping[ManualSection, str] = {
    ManualSection.FINANCIAL: "Financial-Strength Override (Ordinary / Financial)",
    ManualSection.REIT: "Equity REIT Replacement Gate (R1-R4)",
    ManualSection.BANK: "Bank Replacement Gate (K1-K4)",
    ManualSection.GOVERNANCE: "Governance Gate Determination",
}


def _parse_float_field(spec: FieldSpec, raw: object) -> float | None:
    """Parse an optional finite float field, raising ValidationError on invalid input."""
    text = str(raw if raw is not None else "").strip()
    if not text:
        return None
    try:
        val = float(text.replace(",", ""))
    except ValueError as exc:
        raise ValidationError(f"Enter a valid number for '{spec.label}'.") from exc
    if not math.isfinite(val):
        raise ValidationError(f"Enter a finite number for '{spec.label}'.")
    return val


def _coerce_field(spec: FieldSpec, raw: object) -> tuple[bool, Any]:
    """Coerce a single raw dialog input according to ``spec``, returning ``(include, value)``."""
    if spec.kind == "float":
        parsed = _parse_float_field(spec, raw)
        return (parsed is not None), parsed
    if spec.kind == "bool":
        return True, bool(raw)
    choice = str(raw or "").strip()
    if choice not in spec.choices:
        raise ValidationError(f"Invalid option '{choice}' for '{spec.label}'.")
    return bool(choice), choice


def validate_manual_inputs(
    section: ManualSection, raw_values: Mapping[str, Any], note: str
) -> dict[str, Any]:
    """Validate and coerce raw dialog fields into a filing-pinned manual override payload."""
    clean_note = (note or "").strip()
    if not clean_note:
        raise ValidationError("A source note citing the filing page or table is required.")
    specs = SECTION_FIELDS.get(section)
    if specs is None:
        raise ValidationError(f"Unsupported manual override section: {section.value}")
    payload: dict[str, Any] = {"note": clean_note}
    for spec in specs:
        include, value = _coerce_field(spec, raw_values.get(spec.key))
        if include:
            payload[spec.key] = value
    _enforce_section_requirements(section, payload)
    return payload


def _enforce_section_requirements(section: ManualSection, payload: Mapping[str, Any]) -> None:
    """Ensure section-specific required inputs are supplied before persisting."""
    if section is ManualSection.GOVERNANCE and payload.get("determination") not in {"PASS", "FAIL"}:
        raise ValidationError("Select PASS or FAIL for a manual governance determination.")
    if section is ManualSection.FINANCIAL:
        has_input = (
            "debt_override" in payload
            or "fcf_override" in payload
            or bool(payload.get("meaningful_confirmed"))
        )
        if not has_input:
            raise ValidationError(
                "Enter a debt override, FCF override, or meaningfulness confirmation."
            )


class ManualOverrideDialog(tk.Toplevel):
    """Modal editor for filing-pinned Financial, REIT, Bank, and Governance manual overrides."""

    def __init__(self, master: tk.Misc, config: ManualDialogConfig) -> None:
        super().__init__(master)
        self._config = config
        self.result: dict[str, Any] | None = None
        self.cleared: bool = False
        self.error_var = tk.StringVar(value="")
        self._vars: dict[str, tk.StringVar | tk.BooleanVar] = {}
        sec_title = _SECTION_TITLES.get(config.section, config.section.value)
        configure_modal(self, master, f"{config.ticker} \u2014 {sec_title}", "560x500")
        self._build_ui()

    def _build_ui(self) -> None:
        """Build header, declarative field rows, source note box, error line, and buttons."""
        basis_txt = self._config.basis or "current filing"
        ttk.Label(
            self, text=f"Filing basis: {basis_txt} (expires on newer filings)", style="Muted.TLabel"
        ).pack(anchor="w", padx=12, pady=(10, 6))
        scroller = ScrollableFrame(self)
        scroller.pack(fill="both", expand=True, padx=12)
        for spec in SECTION_FIELDS.get(self._config.section, ()):
            self._add_field_row(scroller.body, spec)
        ttk.Label(scroller.body, text="Source Note (required):", style="Heading.TLabel").pack(
            anchor="w", pady=(10, 4)
        )
        self._note_text = tk.Text(
            scroller.body,
            height=4,
            bg=DARK_PALETTE.surface,
            fg=DARK_PALETTE.text,
            insertbackground=DARK_PALETTE.accent,
            font=FONT_BODY,
            relief="flat",
        )
        self._note_text.pack(fill="x", pady=(0, 8))
        if self._config.initial.get("note"):
            self._note_text.insert("1.0", str(self._config.initial["note"]))
        tk.Label(
            self,
            textvariable=self.error_var,
            bg=DARK_PALETTE.canvas,
            fg=DARK_PALETTE.fail_fg,
            font=FONT_BODY,
        ).pack(anchor="w", padx=12, pady=(4, 0))
        self._build_buttons()

    def _add_field_row(self, parent: ttk.Frame, spec: FieldSpec) -> None:
        """Render one labeled Entry, Combobox, or Checkbutton bound to ``self._vars``."""
        row = ttk.Frame(parent, style="Card.TFrame", padding=(10, 6))
        row.pack(fill="x", pady=3)
        initial_val = self._config.initial.get(spec.key)
        if spec.kind == "bool":
            bvar = tk.BooleanVar(value=bool(initial_val))
            self._vars[spec.key] = bvar
            ttk.Checkbutton(row, text=spec.label, variable=bvar, style="Card.TCheckbutton").pack(
                anchor="w"
            )
            return
        ttk.Label(row, text=spec.label, style="Card.TLabel").pack(side="left")
        default_str = "" if initial_val is None else str(initial_val)
        if spec.kind == "choice" and default_str not in spec.choices and spec.choices:
            default_str = spec.choices[0]
        svar = tk.StringVar(value=default_str)
        self._vars[spec.key] = svar
        if spec.kind == "choice":
            ttk.Combobox(
                row, textvariable=svar, values=list(spec.choices), state="readonly", width=16
            ).pack(side="right")
        else:
            ttk.Entry(row, textvariable=svar, width=18).pack(side="right")

    def _build_buttons(self) -> None:
        """Render Save, Clear Override, and Cancel action buttons."""
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=12, pady=12)
        ttk.Button(bar, text="Clear Override", style="Danger.TButton", command=self._on_clear).pack(
            side="left"
        )
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="Save Override", style="Accent.TButton", command=self._on_save).pack(
            side="right", padx=(0, 8)
        )

    def _on_save(self) -> None:
        """Validate current dialog values and close on success, or display inline error."""
        raw_values = {key: var.get() for key, var in self._vars.items()}
        note = self._note_text.get("1.0", "end")
        try:
            self.result = validate_manual_inputs(self._config.section, raw_values, note)
        except ValidationError as exc:
            self.error_var.set(str(exc))
            return
        self.cleared = False
        self.destroy()

    def _on_clear(self) -> None:
        """Mark the override as cleared and close the dialog."""
        self.result, self.cleared = None, True
        self.destroy()

    def show_modal(self) -> tuple[dict[str, Any] | None, bool]:
        """Block until the user saves, clears, or cancels; return ``(payload, cleared)``."""
        self.grab_set()
        self.wait_window()
        return self.result, self.cleared


__all__ = [
    "SECTION_FIELDS",
    "FieldSpec",
    "ManualDialogConfig",
    "ManualOverrideDialog",
    "validate_manual_inputs",
]
