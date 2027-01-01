"""Unit tests for Ordinary, REIT R1-R4, Bank K1-K4, and Governance eligibility gates."""

from __future__ import annotations

from datetime import date

import pytest

from focused_financial.engine.cashflow import CashFlowResult
from focused_financial.engine.debt import DebtResult
from focused_financial.engine.gates import (
    OrdinaryGateInput,
    governance_gate,
    manual_basis_for_financial,
    manual_basis_for_governance,
    ordinary_gate,
)
from focused_financial.engine.governance import GovernanceResult
from focused_financial.engine.models import CompanyKind, GateStatus
from focused_financial.engine.sector_gates import bank_gate, manual_state, reit_gate
from focused_financial.engine.xbrl import TTMWindow


def _debt(total: float | None, blockers: tuple[str, ...] = ()) -> DebtResult:
    """Build a minimal DebtResult fixture."""
    return DebtResult(total, total, date(2025, 12, 31), "balance sheet", blockers=blockers)


def _cf(fcf: float | None, blockers: tuple[str, ...] = ()) -> CashFlowResult:
    """Build a minimal CashFlowResult fixture."""
    win = TTMWindow(fy_end=date(2025, 12, 31), is_fy_only=True)
    return CashFlowResult(fcf, None, None, (), None, win, "statements", blockers=blockers)


def test_ordinary_gate_exact_4x_boundary_and_nonpositive_fcf() -> None:
    """Pin unrounded 4.0x boundary (4.0 passes, 4.004 fails) and zero-debt negative/zero FCF."""
    today = date(2026, 3, 1)
    latest = date(2025, 12, 31)

    exact = ordinary_gate(
        OrdinaryGateInput(
            CompanyKind.ORDINARY, _debt(400.0), _cf(100.0), latest_period=latest, today=today
        )
    )
    assert exact.status is GateStatus.PASS
    assert exact.ratio == pytest.approx(4.0)

    over = ordinary_gate(
        OrdinaryGateInput(
            CompanyKind.ORDINARY, _debt(400.4), _cf(100.0), latest_period=latest, today=today
        )
    )
    assert over.status is GateStatus.FAIL
    assert over.ratio == pytest.approx(4.004)

    zero_fcf = ordinary_gate(
        OrdinaryGateInput(
            CompanyKind.ORDINARY, _debt(0.0), _cf(0.0), latest_period=latest, today=today
        )
    )
    assert zero_fcf.status is GateStatus.FAIL

    neg_fcf = ordinary_gate(
        OrdinaryGateInput(
            CompanyKind.ORDINARY, _debt(0.0), _cf(-10.0), latest_period=latest, today=today
        )
    )
    assert neg_fcf.status is GateStatus.FAIL


def test_ordinary_gate_stale_filing_manual_override_expiry_and_insurer_confirmation() -> None:
    """Verify >200-day filing staleness, manual override staleness, and insurer confirmation."""
    basis = manual_basis_for_financial("0001-26-000002")

    # Latest period > 200 days old -> UNVERIFIED even with low debt/FCF.
    stale_filing = ordinary_gate(
        OrdinaryGateInput(
            CompanyKind.ORDINARY,
            _debt(100.0),
            _cf(100.0),
            latest_period=date(2025, 6, 30),
            today=date(2026, 3, 1),
        )
    )
    assert stale_filing.status is GateStatus.UNVERIFIED
    assert any("200 days" in b for b in stale_filing.blockers)

    # Fresh manual override clears debt blocker and passes; stale override reverts to UNVERIFIED.
    fresh_manual = {
        "basis": basis,
        "entered_at": "2026-02-20",
        "debt_override": 250.0,
        "note": "Note 8",
    }
    ok = ordinary_gate(
        OrdinaryGateInput(
            CompanyKind.ORDINARY,
            _debt(None, blockers=("Debt missing",)),
            _cf(100.0),
            manual=fresh_manual,
            basis=basis,
            latest_period=date(2025, 12, 31),
            today=date(2026, 3, 1),
        )
    )
    assert ok.status is GateStatus.PASS and ok.manual_applied is True and ok.manual_stale is False

    stale_manual = dict(fresh_manual, basis="0001-25-000001")
    expired = ordinary_gate(
        OrdinaryGateInput(
            CompanyKind.ORDINARY,
            _debt(200.0),
            _cf(100.0),
            manual=stale_manual,
            basis=basis,
            latest_period=date(2025, 12, 31),
            today=date(2026, 3, 1),
        )
    )
    assert expired.status is GateStatus.UNVERIFIED and expired.manual_stale is True

    # Insurer requires explicit meaningfulness confirmation to PASS.
    ins_unconfirmed = ordinary_gate(
        OrdinaryGateInput(
            CompanyKind.INSURER,
            _debt(100.0),
            _cf(100.0),
            basis=basis,
            latest_period=date(2025, 12, 31),
            today=date(2026, 3, 1),
        )
    )
    assert ins_unconfirmed.status is GateStatus.UNVERIFIED
    ins_confirmed = ordinary_gate(
        OrdinaryGateInput(
            CompanyKind.INSURER,
            _debt(100.0),
            _cf(100.0),
            manual={"basis": basis, "meaningful_confirmed": True},
            basis=basis,
            latest_period=date(2025, 12, 31),
            today=date(2026, 3, 1),
        )
    )
    assert ins_confirmed.status is GateStatus.PASS


def test_reit_gate_r1_r4_pass_fail_incomplete_stale_and_mortgage_auto_fail() -> None:
    """Verify Equity REIT R1-R4 rules, staleness expiry, and Mortgage REIT automatic FAIL."""
    basis = manual_basis_for_financial("0001-26-000010")
    assert manual_state({"basis": basis}, basis) == ({"basis": basis}, False)
    assert manual_state({"basis": "old"}, basis)[1] is True

    assert reit_gate(CompanyKind.REIT_MORTGAGE, None, basis).status is GateStatus.FAIL
    assert reit_gate(CompanyKind.REIT, None, basis).status is GateStatus.UNVERIFIED

    passing = {
        "basis": basis,
        "entered_at": "2026-02-20",
        "r1_net_debt_to_ebitdare": 4.8,
        "r2_fixed_charge_coverage": 3.2,
        "r3_payout_pct": 78.0,
        "r4_funding_coverage_pct": 115.0,
        "r4_stressed_coverage": 2.2,
        "r4_no_breach": True,
        "note": "Checked 10-K supplement",
    }
    res_pass = reit_gate(CompanyKind.REIT, passing, basis)
    assert res_pass.status is GateStatus.PASS and res_pass.manual_applied is True

    failing = dict(passing, r1_net_debt_to_ebitdare=5.2)
    assert reit_gate(CompanyKind.REIT, failing, basis).status is GateStatus.FAIL

    stale = dict(passing, basis="0001-25-000009")
    res_stale = reit_gate(CompanyKind.REIT, stale, basis)
    assert res_stale.status is GateStatus.UNVERIFIED and res_stale.manual_stale is True


def test_bank_gate_k1_k4_pass_fail_incomplete_and_stale() -> None:
    """Verify Bank K1-K4 thresholds, incomplete UNVERIFIED, failure, and staleness expiry."""
    basis = manual_basis_for_financial("0001-26-000020")
    assert bank_gate(None, basis).status is GateStatus.UNVERIFIED

    passing = {
        "basis": basis,
        "entered_at": "2026-02-22",
        "k1_cet1_pct": 13.5,
        "k1_cet1_requirement_pct": 9.5,
        "k1_tier1_leverage_pct": 7.2,
        "k1_all_requirements_met": True,
        "k2_lcr_pct": 124.0,
        "k2_nsfr_pct": 114.0,
        "k3_npl_pct": 1.1,
        "k3_allowance_to_npl_pct": 145.0,
        "k4_downside_pass": True,
        "note": "Pillar 3 Q4 disclosure",
    }
    res_pass = bank_gate(passing, basis)
    assert res_pass.status is GateStatus.PASS and res_pass.manual_applied is True

    # Insufficient CET1 headroom (< 3pp) fails K1.
    low_headroom = dict(passing, k1_cet1_pct=12.0, k1_cet1_requirement_pct=9.5)
    assert bank_gate(low_headroom, basis).status is GateStatus.FAIL

    stale = dict(passing, basis="0001-25-000001")
    res_stale = bank_gate(stale, basis)
    assert res_stale.status is GateStatus.UNVERIFIED and res_stale.manual_stale is True


def test_governance_gate_manual_override_note_requirement_and_stale_expiry() -> None:
    """Verify governance_gate requires non-empty note for overrides and expires on new filing."""
    basis = manual_basis_for_governance("10K-2026", "DEF14A-2026")
    gov_unv = GovernanceResult(
        GateStatus.UNVERIFIED,
        "Multiple share classes without control language.",
        blockers=("Verify voting rights.",),
    )

    # Without a note, manual determination is rejected and automated status stays.
    no_note = governance_gate(
        gov_unv,
        {"basis": basis, "determination": "PASS", "note": "   "},
        basis,
    )
    assert no_note.status is GateStatus.UNVERIFIED and no_note.manual_applied is False
    assert any("non-empty note" in w for w in no_note.warnings)

    # Fresh determination with note overrides UNVERIFIED -> PASS and clears blockers.
    applied = governance_gate(
        gov_unv,
        {
            "basis": basis,
            "entered_at": "2026-03-01",
            "determination": "PASS",
            "note": "Verified 1-vote parity in Exhibit 4.1",
        },
        basis,
    )
    assert applied.status is GateStatus.PASS
    assert applied.manual_applied is True
    assert applied.blockers == ()

    # Newer proxy changes basis -> manual determination is stale and automated status stands.
    new_basis = manual_basis_for_governance("10K-2026", "DEF14A-2027")
    expired = governance_gate(
        gov_unv,
        {
            "basis": basis,
            "entered_at": "2026-03-01",
            "determination": "PASS",
            "note": "Verified in 2026 proxy",
        },
        new_basis,
    )
    assert expired.status is GateStatus.UNVERIFIED
    assert expired.manual_stale is True
    assert expired.manual_applied is False
