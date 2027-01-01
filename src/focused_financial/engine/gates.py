"""Mandatory Financial-Strength (Ordinary/Insurer/Financial) and Governance gates."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from focused_financial.engine.cashflow import CashFlowResult
from focused_financial.engine.config import MAX_DEBT_TO_FCF, STALE_FILING_DAYS
from focused_financial.engine.debt import DebtResult
from focused_financial.engine.governance import GovernanceResult
from focused_financial.engine.models import CompanyKind, GateResult, GateStatus
from focused_financial.engine.sector_gates import (
    bank_gate,
    manual_state,
    parse_manual_float,
    reit_gate,
)
from focused_financial.engine.util import fmt_money, utcnow

_NOT_AUTOMATED_ORDINARY: tuple[str, ...] = (
    "Debt maturities, usable cash, interest costs, covenants, and refinancing needs under stress.",
    "Material debt guarantees and consolidated debt not shown on the balance sheet.",
    "Remove identifiable exceptional cash inflows from FCF via a dated manual correction.",
    "Material borrowing, disposals, or acquisitions after the latest balance-sheet date.",
)
_INSURER_FINANCIAL_REMINDER: str = (
    "Section 7.6: debt/FCF can mislead for insurers and financial firms; confirm it is meaningful."
)
_NOT_AUTOMATED_GOVERNANCE: tuple[str, ...] = (
    "Proxy beneficial-ownership table: verify who holds voting power and what share.",
    "10-K exhibit 'Description of Securities': verify votes per share for every class.",
    "A sunset clause or promise does not cure an existing dual-class or controlled structure.",
)
_FCF_BLOCKER_TERMS: tuple[str, ...] = ("cash flow", "capital", "ttm", "year-to-date")


@dataclass(frozen=True)
class OrdinaryGateInput:
    """Bundled inputs for ordinary/insurer/financial debt-to-FCF gate evaluation."""

    kind: CompanyKind
    debt: DebtResult | None
    cashflow: CashFlowResult | None
    manual: Mapping[str, Any] | None = None
    basis: str = ""
    latest_period: date | None = None
    today: date | None = None


def _apply_ordinary_manual(
    inp: OrdinaryGateInput,
    manual: Mapping[str, Any] | None,
    stale: bool,
    blockers: list[str],
) -> tuple[float | None, float | None, list[str], bool]:
    """Apply fresh manual debt/FCF overrides or record a staleness blocker."""
    total_debt = inp.debt.total if inp.debt else None
    fcf = inp.cashflow.fcf if inp.cashflow else None
    notes: list[str] = []
    if not manual:
        return total_debt, fcf, notes, False
    if stale:
        entered = str(manual.get("entered_at", "?"))[:10]
        blockers.append(
            f"Manual corrections recorded on {entered} against an earlier filing; re-verify."
        )
        return total_debt, fcf, notes, False
    d_over = parse_manual_float(manual, "debt_override")
    f_over = parse_manual_float(manual, "fcf_override")
    applied = False
    if d_over is not None:
        notes.append(
            f"Total debt set manually to {fmt_money(d_over)} (was {fmt_money(total_debt)})."
        )
        total_debt, applied = d_over, True
    if f_over is not None:
        notes.append(f"TTM FCF set manually to {fmt_money(f_over)} (was {fmt_money(fcf)}).")
        fcf, applied = f_over, True
    if manual.get("note"):
        notes.append(f"Manual note: {manual['note']}")
    if applied:
        blockers[:] = [
            b
            for b in blockers
            if not (
                (d_over is not None and "debt" in b.lower())
                or (f_over is not None and any(term in b.lower() for term in _FCF_BLOCKER_TERMS))
            )
        ]
    return total_debt, fcf, notes, applied


def _evaluate_ratio(
    total_debt: float | None, fcf: float | None, blockers: list[str]
) -> tuple[GateStatus, str, float | None]:
    """Evaluate binding Section 7.7 unrounded debt / positive TTM FCF <= 4.0x rule."""
    if total_debt is None or fcf is None:
        return GateStatus.UNVERIFIED, "Inputs for the debt/FCF test are missing.", None
    if fcf <= 0.0:
        return (
            GateStatus.FAIL,
            f"TTM FCF is {fmt_money(fcf)} (non-positive), failing the 4.0x rule even at zero debt.",
            None,
        )
    ratio = total_debt / fcf
    if ratio > MAX_DEBT_TO_FCF:
        return (
            GateStatus.FAIL,
            f"Total debt / TTM FCF = {ratio:.4f}x exceeds the {MAX_DEBT_TO_FCF:.1f}x limit "
            f"({fmt_money(total_debt)} / {fmt_money(fcf)}).",
            ratio,
        )
    if blockers:
        return (
            GateStatus.UNVERIFIED,
            f"Ratio computes to {ratio:.4f}x, but required evidence is incomplete or stale.",
            ratio,
        )
    return (
        GateStatus.PASS,
        f"Total debt / TTM FCF = {ratio:.4f}x is within the {MAX_DEBT_TO_FCF:.1f}x limit "
        f"({fmt_money(total_debt)} / {fmt_money(fcf)}).",
        ratio,
    )


def _apply_financial_meaningfulness(
    status: GateStatus,
    headline: str,
    manual: Mapping[str, Any] | None,
    stale: bool,
    out: tuple[list[str], list[str]],
) -> tuple[GateStatus, str]:
    """Require explicit investor confirmation before passing an insurer or financial firm."""
    blockers, notes = out
    if status is not GateStatus.PASS:
        return status, headline
    if manual and not stale and manual.get("meaningful_confirmed"):
        notes.append("Investor confirmed debt/FCF is meaningful for this financial firm.")
        return status, headline
    msg = "Confirm debt/FCF is meaningful for this insurer/financial company."
    blockers.append(msg)
    return GateStatus.UNVERIFIED, f"{headline} {msg}"


def _collect_ordinary_blockers(
    inp: OrdinaryGateInput,
    total_debt: float | None,
    fcf: float | None,
    blockers: list[str],
) -> None:
    """Append filing-staleness and missing-input blockers for ordinary_gate."""
    as_of = inp.today or utcnow().date()
    if inp.latest_period is not None and (as_of - inp.latest_period).days > STALE_FILING_DAYS:
        blockers.append(
            f"Latest filing ended {inp.latest_period.isoformat()} "
            f"(over {STALE_FILING_DAYS} days ago)."
        )
    if total_debt is None:
        blockers.append("Total debt could not be determined.")
    if fcf is None:
        blockers.append("TTM free cash flow could not be determined.")


def ordinary_gate(inp: OrdinaryGateInput) -> GateResult:
    """Evaluate mandatory debt / TTM FCF <= 4.0x gate for ordinary/insurer/financial firms."""
    debt_b, cf_b = (
        (inp.debt.blockers if inp.debt else ()),
        (inp.cashflow.blockers if inp.cashflow else ()),
    )
    debt_w, cf_w = (
        (inp.debt.warnings if inp.debt else ()),
        (inp.cashflow.warnings if inp.cashflow else ()),
    )
    blockers, warnings = [*debt_b, *cf_b], (*debt_w, *cf_w)
    notes = list(inp.debt.notes if inp.debt else ())
    m, stale = manual_state(inp.manual, inp.basis)
    total_debt, fcf, m_notes, applied = _apply_ordinary_manual(inp, m, stale, blockers)
    notes.extend(m_notes)
    _collect_ordinary_blockers(inp, total_debt, fcf, blockers)
    status, headline, ratio = _evaluate_ratio(total_debt, fcf, blockers)
    not_auto = list(_NOT_AUTOMATED_ORDINARY)
    if inp.kind in {CompanyKind.INSURER, CompanyKind.FINANCIAL}:
        not_auto.insert(0, _INSURER_FINANCIAL_REMINDER)
        status, headline = _apply_financial_meaningfulness(
            status, headline, m, stale, (blockers, notes)
        )
    return GateResult(
        "financial",
        inp.kind,
        status,
        headline,
        ratio,
        MAX_DEBT_TO_FCF,
        tuple(blockers),
        warnings,
        tuple(notes),
        tuple(not_auto),
        applied,
        stale,
    )


def governance_gate(
    gov: GovernanceResult,
    manual: Mapping[str, Any] | None,
    basis: str,
    *,
    kind: CompanyKind = CompanyKind.ORDINARY,
) -> GateResult:
    """Apply optional fresh, documented manual determination to an automated GovernanceResult."""
    m, stale = manual_state(manual, basis)
    status, headline, applied = gov.status, gov.headline, False
    blockers, warnings, notes = list(gov.blockers), list(gov.warnings), list(gov.notes)
    if m and stale:
        entered = str(m.get("entered_at", "?"))[:10]
        warnings.append(
            f"Manual determination ({m.get('determination')}, {entered}) "
            "is stale against the latest 10-K/proxy; re-verify."
        )
    elif m:
        det = str(m.get("determination") or "").upper()
        note_text = str(m.get("note") or "").strip()
        if det in {GateStatus.PASS, GateStatus.FAIL} and note_text:
            status, applied = GateStatus(det), True
            blockers.clear()
            headline = (
                f"Manual determination ({str(m.get('entered_at', ''))[:10]}): {status.value}."
            )
            notes.insert(0, f"Manual note: {note_text}")
        elif det in {GateStatus.PASS, GateStatus.FAIL}:
            warnings.append(
                "Manual governance determination requires a non-empty note; automated verdict kept."
            )
    return GateResult(
        "governance",
        kind,
        status,
        headline,
        blockers=tuple(blockers),
        warnings=tuple(warnings),
        notes=tuple(notes),
        not_automated=_NOT_AUTOMATED_GOVERNANCE,
        manual_applied=applied,
        manual_stale=stale,
    )


def manual_basis_for_financial(latest_accession: str) -> str:
    """Return canonical filing-basis token for financial/REIT/bank manual overrides."""
    return latest_accession or ""


def manual_basis_for_governance(tenk_accession: str, proxy_accession: str) -> str:
    """Return canonical filing-basis token pinning governance overrides to 10-K + proxy."""
    return f"{tenk_accession or ''}|{proxy_accession or ''}"


__all__ = [
    "OrdinaryGateInput",
    "bank_gate",
    "governance_gate",
    "manual_basis_for_financial",
    "manual_basis_for_governance",
    "manual_state",
    "ordinary_gate",
    "reit_gate",
]
