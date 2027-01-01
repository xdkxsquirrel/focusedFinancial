"""Side-by-side Financial-Strength and Governance gate audit panels with manual overrides."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Mapping, Sequence
from tkinter import ttk
from typing import Any

from focused_financial.engine.models import ManualSection
from focused_financial.ui.gate_valuation_rows import (
    financial_section_for_kind,
    format_financial_gate_lines,
    format_governance_gate_lines,
    gate_manual_tag,
)
from focused_financial.ui.manual_dialog import ManualDialogConfig, ManualOverrideDialog
from focused_financial.ui.services import DesktopServices
from focused_financial.ui.theme import DARK_PALETTE, FONT_BODY
from focused_financial.ui.widgets import StatusBadge

ManualDialogLauncher = Callable[[tk.Misc, ManualDialogConfig], tuple[dict[str, Any] | None, bool]]

GATE_TEXT_HEIGHT: int = 11  # Compact line height keeping both audit cards balanced side-by-side.


def _default_dialog_launcher(
    parent: tk.Misc, config: ManualDialogConfig
) -> tuple[dict[str, Any] | None, bool]:
    """Open ManualOverrideDialog modally and return ``(payload, cleared)``."""
    return ManualOverrideDialog(parent, config).show_modal()


class _GateCard(ttk.LabelFrame):
    """Single dark-themed gate audit card with status badge, manual button, and detail text."""

    def __init__(self, master: tk.Misc, title: str, on_override: Callable[[], object]) -> None:
        super().__init__(master, text=title, padding=8)
        top = ttk.Frame(self, style="Card.TFrame")
        top.pack(fill="x")
        self.badge = StatusBadge(top, "UNVERIFIED", "warn")
        self.badge.pack(side="left")
        self.override_btn = ttk.Button(top, text="Manual Override\u2026", command=on_override)
        self.override_btn.pack(side="right")
        self.headline_var = tk.StringVar(value="")
        self.manual_var = tk.StringVar(value="")
        ttk.Label(
            self, textvariable=self.headline_var, style="CardHeading.TLabel", wraplength=420
        ).pack(anchor="w", pady=(6, 2))
        ttk.Label(self, textvariable=self.manual_var, style="CardMuted.TLabel").pack(
            anchor="w", pady=(0, 4)
        )
        self.detail_text = tk.Text(
            self,
            height=GATE_TEXT_HEIGHT,
            wrap="word",
            bg=DARK_PALETTE.surface,
            fg=DARK_PALETTE.text,
            font=FONT_BODY,
            relief="flat",
            state="disabled",
        )
        self.detail_text.pack(fill="both", expand=True)

    def render(self, status: str, headline: str, manual_note: str, lines: Sequence[str]) -> None:
        """Populate badge, headline, manual status note, and read-only detail lines."""
        self.badge.set_status(status, status.lower())
        self.headline_var.set(headline)
        self.manual_var.set(manual_note)
        self.detail_text.configure(state="normal")
        self.detail_text.delete("1.0", "end")
        self.detail_text.insert("1.0", "\n".join(lines))
        self.detail_text.configure(state="disabled")


class GateAuditPanels(ttk.Frame):
    """Side-by-side Financial-Strength and Governance gate audit cards with override modals."""

    def __init__(
        self,
        master: tk.Misc,
        services: DesktopServices,
        *,
        on_manual_changed: Callable[[], None] | None = None,
        dialog_launcher: ManualDialogLauncher | None = None,
    ) -> None:
        super().__init__(master, style="TFrame")
        self._services = services
        self._on_manual_changed = on_manual_changed
        self._launcher: ManualDialogLauncher = dialog_launcher or _default_dialog_launcher
        self._result: Mapping[str, Any] | None = None
        self.financial_card = _GateCard(
            self, "Gate 1: Financial Strength", self.open_financial_override
        )
        self.governance_card = _GateCard(
            self, "Gate 2: Governance & Voting Rights", self.open_governance_override
        )
        self.financial_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.governance_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)
        self.clear()

    def load_analysis(self, result: Mapping[str, Any] | None) -> None:
        """Render Gate 1 (Ordinary/REIT/Bank) and Gate 2 (Governance) audit details."""
        if not result:
            self.clear()
            return
        self._result = result
        fin = result.get("financial_gate")
        gov = result.get("governance_gate")
        fin_map: Mapping[str, Any] = fin if isinstance(fin, Mapping) else {}
        gov_map: Mapping[str, Any] = gov if isinstance(gov, Mapping) else {}
        self.financial_card.render(
            str(fin_map.get("status") or "UNVERIFIED"),
            str(fin_map.get("headline") or "No financial verdict"),
            gate_manual_tag(fin_map),
            format_financial_gate_lines(result),
        )
        self.governance_card.render(
            str(gov_map.get("status") or "UNVERIFIED"),
            str(gov_map.get("headline") or "No governance verdict"),
            gate_manual_tag(gov_map),
            format_governance_gate_lines(result),
        )
        self.financial_card.override_btn.configure(state="normal")
        self.governance_card.override_btn.configure(state="normal")

    def _run_override_dialog(self, section: ManualSection, basis_key: str) -> bool:
        """Launch filing-pinned ManualOverrideDialog and persist or clear via DesktopServices."""
        if not self._result:
            return False
        ticker = str(self._result.get("ticker") or "")
        if not ticker:
            return False
        raw_basis = self._result.get("basis")
        basis_map: Mapping[str, Any] = raw_basis if isinstance(raw_basis, Mapping) else {}
        basis = str(basis_map.get(basis_key) or "")
        raw_manual = self._result.get("manual")
        manual_map: Mapping[str, Any] = raw_manual if isinstance(raw_manual, Mapping) else {}
        raw_init = manual_map.get(section.value)
        initial: Mapping[str, Any] = raw_init if isinstance(raw_init, Mapping) else {}
        cfg = ManualDialogConfig(ticker=ticker, section=section, basis=basis, initial=initial)
        payload, cleared = self._launcher(self, cfg)
        if cleared:
            self._services.clear_manual(ticker, section)
        elif payload is not None:
            self._services.save_manual(ticker, section, payload, basis)
        else:
            return False
        if self._on_manual_changed is not None:
            self._on_manual_changed()
        return True

    def open_financial_override(self) -> bool:
        """Open the scope-appropriate Gate 1 override modal (Financial, REIT, or Bank)."""
        if not self._result:
            return False
        cls = self._result.get("classification")
        kind = str(cls.get("kind")) if isinstance(cls, Mapping) and cls.get("kind") else None
        return self._run_override_dialog(financial_section_for_kind(kind), "financial")

    def open_governance_override(self) -> bool:
        """Open the Gate 2 Governance override modal."""
        return self._run_override_dialog(ManualSection.GOVERNANCE, "governance")

    def clear(self) -> None:
        """Reset both gate audit cards to an idle placeholder state."""
        self._result = None
        self.financial_card.render("UNVERIFIED", "No company loaded", "", ["Analyze a ticker."])
        self.governance_card.render("UNVERIFIED", "No company loaded", "", ["Analyze a ticker."])
        self.financial_card.override_btn.configure(state="disabled")
        self.governance_card.override_btn.configure(state="disabled")


__all__ = ["GateAuditPanels", "ManualDialogLauncher", "financial_section_for_kind"]
