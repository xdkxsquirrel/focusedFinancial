"""Headless Tkinter tests for Why-Decision, Custom Tickers, Unmatched, and Manual dialogs."""

from __future__ import annotations

import gc
import tkinter as tk
from collections.abc import Iterator

import pytest

from focused_financial.engine.errors import ValidationError
from focused_financial.engine.models import ManualSection
from focused_financial.ui.dialogs import (
    CustomTickersDialog,
    UnmatchedHoldingsDialog,
    WhyDecisionDialog,
    parse_ticker_list,
)
from focused_financial.ui.manual_dialog import (
    ManualDialogConfig,
    ManualOverrideDialog,
    validate_manual_inputs,
)
from focused_financial.ui.theme import apply_dark_theme


@pytest.fixture()
def tk_root() -> Iterator[tk.Tk]:
    """Provide a themed withdrawn Tkinter root destroyed after each test."""
    root = tk.Tk()
    root.withdraw()
    apply_dark_theme(root)
    yield root
    root.destroy()
    gc.collect()


def test_parse_ticker_list_normalizes_and_deduplicates() -> None:
    """parse_ticker_list splits whitespace/commas/newlines, normalizes, and drops invalid tokens."""
    raw = "aapl, brk.b; MSFT\nAAPL  bad!sym  jnj"
    assert parse_ticker_list(raw) == ["AAPL", "BRK-B", "MSFT", "JNJ"]
    assert parse_ticker_list("   , ;  ") == []


def test_why_decision_custom_tickers_and_unmatched_dialogs(tk_root: tk.Tk) -> None:
    """WhyDecisionDialog, CustomTickersDialog, and UnmatchedHoldingsDialog mount cleanly."""
    explanation = {
        "ticker": "ACME",
        "name": "Acme Corp",
        "code": "DO_NOT_INVEST",
        "label": "DO NOT INVEST - YOUR JUDGMENT",
        "tone": "fail",
        "summary": "Your review fails B2 Moat: decline investment.",
        "mechanical": {"code": "CANDIDATE", "label": "CANDIDATE"},
        "gates": [
            {
                "name": "Debt / free cash flow <= 4.0x (Section 7.7)",
                "status": "PASS",
                "text": "Ratio is 1.2x.",
                "points": [],
            },
            {
                "name": "No dual-class or controlled company (Section 6.1)",
                "status": "PASS",
                "text": "Single class.",
                "points": [],
            },
        ],
        "price": "Price $80.00 is below MOS $90.00.",
        "cautions": ["Not a buy signal alone."],
        "judgment": {
            "reviewed": True,
            "average": 2.5,
            "conviction": "low",
            "failed": ["B2 Moat"],
            "due_reasons": ["Scheduled review date arrived."],
        },
    }
    why_dlg = WhyDecisionDialog(tk_root, explanation)
    tk_root.update_idletasks()
    assert "ACME" in why_dlg.title()
    why_dlg.destroy()

    # Empty custom ticker submission shows inline validation error; valid text closes with result.
    custom = CustomTickersDialog(tk_root)
    custom._on_submit()
    assert "valid US ticker" in custom.error_var.get()
    assert custom.result is None
    custom.text.insert("1.0", "msft, brk.b\nAAPL")
    custom._on_submit()
    assert custom.result == ["MSFT", "BRK-B", "AAPL"]

    unmatched_dlg = UnmatchedHoldingsDialog(
        tk_root,
        [
            {
                "fund": "SCHD",
                "name": "Target Corp",
                "cusip": "87612E106",
                "weight": 1.25,
                "reason": "price mismatch",
                "no_price": False,
            }
        ],
    )
    assert unmatched_dlg.table.row_ids() == ["u-0"]
    unmatched_dlg.destroy()


def test_manual_override_validation_and_dialog_all_four_sections(tk_root: tk.Tk) -> None:
    """ManualOverrideDialog validates and saves/clears across Financial, REIT, Bank, Governance."""
    with pytest.raises(ValidationError, match="source note"):
        validate_manual_inputs(ManualSection.FINANCIAL, {"debt_override": "100"}, "  ")
    with pytest.raises(ValidationError, match="valid number"):
        validate_manual_inputs(ManualSection.FINANCIAL, {"debt_override": "abc"}, "10-K note 8")
    with pytest.raises(ValidationError, match="PASS or FAIL"):
        validate_manual_inputs(ManualSection.GOVERNANCE, {"determination": ""}, "DEF 14A p.12")

    # Financial section: save valid override + verify inline error when note missing.
    fin_dlg = ManualOverrideDialog(
        tk_root,
        ManualDialogConfig(
            ticker="ACME",
            section=ManualSection.FINANCIAL,
            basis="acc-1",
            initial={"debt_override": 250.0},
        ),
    )
    fin_dlg._on_save()
    assert "source note" in fin_dlg.error_var.get()
    fin_dlg._note_text.insert("1.0", "10-K Note 9 long-term debt table")
    fin_dlg._on_save()
    assert fin_dlg.result == {
        "note": "10-K Note 9 long-term debt table",
        "debt_override": 250.0,
        "meaningful_confirmed": False,
    }
    assert fin_dlg.cleared is False

    # REIT section populates R1-R4 fields and supports Clear Override cleanly.
    reit_dlg = ManualOverrideDialog(
        tk_root,
        ManualDialogConfig(
            ticker="O",
            section=ManualSection.REIT,
            basis="acc-2",
            initial={
                "reit_type": "equity",
                "r1_net_debt_to_ebitdare": 4.5,
                "r2_fixed_charge_coverage": 4.0,
                "r3_payout_pct": 75.0,
                "r4_funding_coverage_pct": 120.0,
                "r4_stressed_coverage": 2.6,
                "r4_no_breach": True,
                "note": "10-K supplemental",
            },
        ),
    )
    reit_dlg._on_save()
    assert reit_dlg.result is not None
    assert reit_dlg.result["r1_net_debt_to_ebitdare"] == 4.5
    assert reit_dlg.result["r4_no_breach"] is True

    # Bank section mounts all K1-K4 fields and Clear sets cleared=True.
    bank_dlg = ManualOverrideDialog(
        tk_root,
        ManualDialogConfig(ticker="JPM", section=ManualSection.BANK, basis="acc-3"),
    )
    bank_dlg._on_clear()
    assert bank_dlg.cleared is True
    assert bank_dlg.result is None

    # Governance section saves PASS with source note.
    gov_dlg = ManualOverrideDialog(
        tk_root,
        ManualDialogConfig(
            ticker="ACME",
            section=ManualSection.GOVERNANCE,
            basis="k|p",
            initial={"determination": "PASS", "note": "DEF 14A p.8 single vote per share"},
        ),
    )
    gov_dlg._on_save()
    assert gov_dlg.result == {
        "determination": "PASS",
        "note": "DEF 14A p.8 single vote per share",
    }
