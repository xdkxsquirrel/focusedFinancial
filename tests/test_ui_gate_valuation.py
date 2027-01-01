"""Headless Tkinter tests for GateAuditPanels and ValuationPanel."""

from __future__ import annotations

import gc
import tkinter as tk
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from focused_financial.app import build_app_context
from focused_financial.engine.analysis_serialize import summarize_analysis
from focused_financial.engine.models import ManualSection
from focused_financial.ui.gate_panels import GateAuditPanels
from focused_financial.ui.manual_dialog import ManualDialogConfig
from focused_financial.ui.services import DesktopServices, ServiceDeps
from focused_financial.ui.theme import apply_dark_theme
from focused_financial.ui.valuation_panel import ValuationPanel


@pytest.fixture()
def tk_root() -> Iterator[tk.Tk]:
    """Provide a themed withdrawn Tkinter root with main-thread GC teardown."""
    root = tk.Tk()
    root.withdraw()
    apply_dark_theme(root)
    yield root
    root.destroy()
    gc.collect()


def _stored_ordinary_analysis() -> dict[str, Any]:
    """Build a complete stored ordinary analysis compatible with offline recalculate_valuation."""
    annual = [
        {
            "fiscal_year": 2025 - idx,
            "period_end": f"{2025 - idx}-12-31",
            "revenue": 1_500_000_000.0 - idx * 120_000_000.0,
            "net_income": 250_000_000.0 - idx * 20_000_000.0,
            "eps_diluted": 5.0 - idx * 0.4,
            "fcf_after_sbc": 260_000_000.0 - idx * 18_000_000.0,
            "fcf_per_share": 5.2 - idx * 0.36,
            "diluted_shares": 50_000_000.0,
            "equity": 1_200_000_000.0 - idx * 110_000_000.0,
        }
        for idx in range(6)
    ]
    return {
        "ticker": "ACME",
        "cik": 10001,
        "name": "Acme Software Corp",
        "analyzed_at": "2027-01-01T12:00:00+00:00",
        "engine_version": 1,
        "profile": {"sic": "7372", "sic_description": "Software"},
        "classification": {"kind": "ordinary", "label": "Ordinary company"},
        "latest_filing": {"form": "10-K", "report_date": "2025-12-31"},
        "basis": {"financial": "acc-10k-2025", "governance": "acc-def-2025"},
        "market": {
            "price": 120.0,
            "price_date": "2027-01-01",
            "market_cap": 6_000_000_000.0,
            "beta": 1.0,
        },
        "price": 120.0,
        "price_source": "market",
        "price_date": "2027-01-01",
        "price_history": [["2024-12-31", 100.0], ["2025-12-31", 120.0]],
        "financial_gate": {
            "gate": "financial",
            "kind": "ordinary",
            "status": "PASS",
            "headline": "Debt / TTM FCF = 1.1x (<= 4.0x)",
            "ratio": 1.1,
            "limit": 4.0,
            "debt": {
                "total": 300_000_000.0,
                "source": "balance_sheet",
                "lines": [{"label": "Long-term debt", "amount": 300_000_000.0}],
            },
            "fcf": {
                "value": 280_000_000.0,
                "fcf": 280_000_000.0,
                "capex_total": 40_000_000.0,
                "sbc": {"ttm": 20_000_000.0},
                "window": {"fy_end": "2025-12-31", "is_fy_only": True},
                "source": "statements",
                "annual": [],
            },
            "blockers": [],
            "warnings": ["Verify debt footnote maturity schedule."],
            "notes": [],
            "not_automated": ["Off-balance-sheet guarantees"],
            "manual_applied": False,
            "manual_stale": False,
        },
        "governance_gate": {
            "gate": "governance",
            "kind": "ordinary",
            "status": "PASS",
            "headline": "Single common share class",
            "details": {
                "share_classes": [
                    {
                        "member": "CommonStock",
                        "label": "Common Stock",
                        "shares": 50_000_000.0,
                        "non_voting": False,
                    }
                ],
                "signals": [
                    {"kind": "single_class", "source": "10-K", "excerpt": "One vote per share."}
                ],
            },
            "blockers": [],
            "warnings": [],
            "notes": [],
            "not_automated": ["Dual-class sunset amendments"],
            "manual_applied": False,
            "manual_stale": False,
        },
        "decision": {
            "code": "WATCH_LIST",
            "label": "WATCH LIST",
            "tone": "info",
            "buy_limit": 84.0,
        },
        "annual": annual,
        "ttm": {"net_income": 250_000_000.0, "diluted_shares": 50_000_000.0},
        "big_five": [
            {"key": "revenue", "cells": [{"years": 5, "value": 0.10}]},
            {"key": "equity", "cells": [{"years": 5, "value": 0.12}]},
        ],
        "roic": [{"fiscal_year": 2025, "roic": 0.18}],
        "research": [],
        "valuation": {
            "model": "fcfe",
            "price": 120.0,
            "price_source": "market",
            "shares": 50_000_000.0,
            "shares_source": "10-K cover",
            "shares_uncertain": False,
            "policy": "dcf_40",
            "base_value": 140.0,
            "mos_price": 84.0,
            "payback_years": 9.2,
            "reverse_dcf_growth": 0.085,
            "town": {"applicable": True, "sticker": 160.0, "mos": 80.0, "notes": []},
            "notes": [],
            "scenarios_input": {
                "bear": {"cf0": 4.16, "g1": 0.04, "g2": 0.02, "tg": 0.02, "rate": 0.11},
                "base": {"cf0": 5.20, "g1": 0.08, "g2": 0.04, "tg": 0.025, "rate": 0.10},
                "bull": {"cf0": 5.20, "g1": 0.10, "g2": 0.05, "tg": 0.03, "rate": 0.09},
            },
            "scenarios": {
                "bear": {"value": 85.0},
                "base": {"value": 140.0},
                "bull": {"value": 190.0},
            },
        },
        "manual": {},
        "ranking": {"version": 1, "score": 72.0, "tier": 2, "pillars": {}},
    }


def test_gate_audit_panels_ordinary_reit_bank_and_override_wiring(
    tk_root: tk.Tk, tmp_path: Path
) -> None:
    """GateAuditPanels renders scope-specific gates and routes ManualOverrideDialog actions."""
    ctx = build_app_context(data_dir=tmp_path)
    services = DesktopServices(ctx, deps=ServiceDeps(today_fn=lambda: date(2027, 1, 1)))
    launched: list[ManualDialogConfig] = []
    responses: list[tuple[dict[str, Any] | None, bool]] = [
        ({"debt_override": 250_000_000.0, "note": "10-K Note 7"}, False),
        (None, True),
        ({"r1_net_debt_to_ebitdare": 4.2, "note": "Supplemental Q4"}, False),
        ({"k1_cet1_pct": 13.5, "note": "Call Report"}, False),
    ]
    changed: list[int] = []

    def _stub_launcher(
        _parent: tk.Misc, cfg: ManualDialogConfig
    ) -> tuple[dict[str, Any] | None, bool]:
        launched.append(cfg)
        return responses.pop(0)

    panels = GateAuditPanels(
        tk_root,
        services,
        on_manual_changed=lambda: changed.append(1),
        dialog_launcher=_stub_launcher,
    )
    panels.pack(fill="both", expand=True)

    # Ordinary analysis renders debt/FCF lines, governance quotes, and saves/clears overrides.
    ordinary = _stored_ordinary_analysis()
    panels.load_analysis(ordinary)
    assert panels.financial_card.badge.cget("text") == "PASS"
    assert "Long-term debt" in panels.financial_card.detail_text.get("1.0", "end")
    assert "One vote per share." in panels.governance_card.detail_text.get("1.0", "end")

    assert panels.open_financial_override() is True
    assert launched[0].section is ManualSection.FINANCIAL
    assert ctx.store.analyses.get_manual("ACME")["financial"]["debt_override"] == 250_000_000.0

    ctx.store.analyses.set_manual(
        "ACME", ManualSection.GOVERNANCE, {"determination": "PASS", "note": "ok"}, "acc-def-2025"
    )
    assert panels.open_governance_override() is True
    assert launched[1].section is ManualSection.GOVERNANCE
    assert "governance" not in ctx.store.analyses.get_manual("ACME")

    # Equity REIT with stale manual flag routes Gate 1 override to ManualSection.REIT.
    reit_rec = {
        **ordinary,
        "ticker": "O",
        "classification": {"kind": "reit", "label": "Equity REIT"},
        "financial_gate": {
            **ordinary["financial_gate"],
            "status": "UNVERIFIED",
            "manual_stale": True,
        },
    }
    panels.load_analysis(reit_rec)
    assert "STALE" in panels.financial_card.manual_var.get()
    assert panels.open_financial_override() is True
    assert launched[2].section is ManualSection.REIT

    # Bank with active manual override routes Gate 1 override to ManualSection.BANK.
    bank_rec = {
        **ordinary,
        "ticker": "JPM",
        "classification": {"kind": "bank", "label": "Bank"},
        "financial_gate": {**ordinary["financial_gate"], "manual_applied": True},
    }
    panels.load_analysis(bank_rec)
    assert "Manual override active" in panels.financial_card.manual_var.get()
    assert panels.open_financial_override() is True
    assert launched[3].section is ManualSection.BANK
    assert len(changed) == 4

    panels.clear()
    assert str(panels.financial_card.override_btn.cget("state")) == "disabled"


def test_valuation_panel_dcf_ddm_recalculate_and_reset_overrides(
    tk_root: tk.Tk, tmp_path: Path
) -> None:
    """ValuationPanel renders DCF/DDM models, validates inputs, recalculates offline, and resets."""
    ctx = build_app_context(data_dir=tmp_path)
    services = DesktopServices(ctx, deps=ServiceDeps(today_fn=lambda: date(2027, 1, 1)))
    stored = _stored_ordinary_analysis()
    ctx.store.analyses.save_analysis(stored, summarize_analysis(stored))

    recalc_events: list[dict[str, Any]] = []
    panel = ValuationPanel(tk_root, services, on_recalculated=recalc_events.append)
    panel.pack(fill="both", expand=True)

    panel.load_analysis(stored)
    assert "FCFE DCF" in panel.model_badge.cget("text")
    assert panel.scenarios_tree.row_ids() == ["bear", "base", "bull"]
    assert "Town Sticker: $160.00" in panel.checks_var.get()

    # Invalid numeric override reports inline error cleanly without mutating SQLite.
    panel.price_var.set("bad-price")
    assert panel.recalculate() is None
    assert "Recalculate error:" in panel.status_var.get()

    # Valid offline recalculation switches policy + lower price -> flips WATCH_LIST to CANDIDATE.
    panel.policy_var.set("dcf_25 - DCF base value - 25% (exceptional predictability)")
    panel.price_var.set("50.00")
    panel.g1_var.set("10.00")
    panel.rate_var.set("9.00")
    updated = panel.recalculate()
    assert updated is not None
    assert updated["price"] == 50.0
    assert updated["valuation"]["policy"] == "dcf_25"
    assert updated["decision"]["code"] == "CANDIDATE"
    assert len(recalc_events) == 1

    # Reset Overrides clears manual valuation overrides and restores market price + default policy.
    reset = panel.reset_overrides()
    assert reset is not None
    assert reset["price"] == 120.0
    assert reset["valuation"]["policy"] == "dcf_40"
    assert len(recalc_events) == 2

    # DDM model with uncertain shares and cyclicality warning renders clean banners.
    ddm_rec = {
        **stored,
        "decision": {
            "code": "WATCH_LIST",
            "label": "WATCH LIST",
            "tone": "info",
            "buy_limit": None,
        },
        "valuation": {
            **stored["valuation"],
            "model": "ddm",
            "shares_uncertain": True,
            "town": {"applicable": False, "notes": ["Not used for REITs and banks."]},
            "notes": ["TTM cash flow diverges +35% from 3-year average."],
        },
    }
    panel.load_analysis(ddm_rec)
    assert "DDM" in panel.model_badge.cget("text")
    assert "UNCERTAIN SHARE COUNT" in panel.warnings_var.get()
    assert "diverges" in panel.warnings_var.get()
    assert "Town Sticker: N/A" in panel.checks_var.get()
