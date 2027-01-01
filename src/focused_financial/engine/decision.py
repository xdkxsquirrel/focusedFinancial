"""Strict gate-first decision precedence engine and arithmetic threshold calculator."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from focused_financial.engine.config import MAX_DEBT_TO_FCF
from focused_financial.engine.models import (
    CompanyKind,
    DecisionCode,
    DecisionOutcome,
    GateResult,
    GateStatus,
)
from focused_financial.engine.util import fmt_money, is_number

MAX_BLOCKERS_PER_GATE: int = 3  # Cap surfaced blockers per unverified gate for clarity.
_ORDINARY_KINDS = frozenset({CompanyKind.ORDINARY, CompanyKind.INSURER, CompanyKind.FINANCIAL})

DECISION_LABELS: Mapping[DecisionCode, tuple[str, str]] = MappingProxyType(
    {
        DecisionCode.DO_NOT_INVEST: ("DO NOT INVEST", "fail"),
        DecisionCode.DO_NOT_INVEST_YET: ("DO NOT INVEST YET", "warn"),
        DecisionCode.WATCH_LIST: ("WATCH-LIST", "info"),
        DecisionCode.CANDIDATE: ("CANDIDATE - PRICE MEETS POLICY", "pass"),
    }
)


def _gate_name(gate: GateResult) -> str:
    """Return a concise human-readable label identifying gate."""
    if gate.gate == "governance":
        return "Governance gate (no dual-class / controlled companies)"
    labels = {
        CompanyKind.REIT: "REIT financial-strength gate (R1-R4)",
        CompanyKind.REIT_MORTGAGE: "REIT financial-strength gate (mortgage REIT)",
        CompanyKind.BANK: "Bank financial-strength gate (K1-K4)",
    }
    return labels.get(gate.kind, f"Financial-strength gate (debt / FCF <= {MAX_DEBT_TO_FCF:.1f}x)")


def what_would_change(
    fin_gate: GateResult, debt_total: float | None, fcf_value: float | None
) -> str | None:
    """Return arithmetic FCF/debt pass thresholds for a failed ordinary gate, or None."""
    if fin_gate.status is not GateStatus.FAIL or fin_gate.kind not in _ORDINARY_KINDS:
        return None
    if is_number(fcf_value) and float(fcf_value) <= 0.0:
        return "TTM FCF must first turn positive (arithmetic threshold, not a forecast)."
    if is_number(debt_total) and is_number(fcf_value) and float(fcf_value) > 0.0:
        debt, fcf = float(debt_total), float(fcf_value)
        need_fcf, max_debt = debt / MAX_DEBT_TO_FCF, fcf * MAX_DEBT_TO_FCF
        return (
            f"Holding the other input constant: annual FCF >= {fmt_money(need_fcf)} "
            f"({need_fcf / fcf - 1:+.0%}), or total debt <= {fmt_money(max_debt)} "
            f"(reduction of {fmt_money(debt - max_debt)}). Arithmetic thresholds, not forecasts."
        )
    return None


def _fail_branch(
    fin_gate: GateResult,
    gov_gate: GateResult,
    debt_total: float | None,
    fcf_value: float | None,
) -> tuple[DecisionCode, list[str], list[str]]:
    """Build DO_NOT_INVEST reasons and next steps when any mandatory gate fails."""
    reasons = [
        f"{_gate_name(g)}: {g.status.value} - {g.headline}"
        for g in (fin_gate, gov_gate)
        if g.status in {GateStatus.FAIL, GateStatus.UNVERIFIED}
    ]
    steps: list[str] = []
    if change := what_would_change(fin_gate, debt_total, fcf_value):
        steps.append(change)
    if gov_gate.status is GateStatus.FAIL:
        steps.append(
            "Ineligible unless the dual-class or control structure is eliminated "
            "(e.g. share-class collapse); re-check after any change."
        )
    steps.append(
        "No new purchase, addition, or DRIP. Existing holdings receive an S3/S2 review, "
        "not an automatic sale."
    )
    return DecisionCode.DO_NOT_INVEST, reasons, steps


def _unverified_branch(
    fin_gate: GateResult, gov_gate: GateResult
) -> tuple[DecisionCode, list[str], list[str]]:
    """Build DO_NOT_INVEST_YET reasons and blockers when any gate is unverified."""
    reasons: list[str] = []
    steps: list[str] = []
    for gate in (fin_gate, gov_gate):
        if gate.status is GateStatus.UNVERIFIED:
            reasons.append(f"{_gate_name(gate)}: UNVERIFIED - {gate.headline}")
            steps.extend(gate.blockers[:MAX_BLOCKERS_PER_GATE])
    steps.append(
        "Reconcile missing filing evidence and record dated manual inputs; "
        "overrides expire on the next filing."
    )
    return DecisionCode.DO_NOT_INVEST_YET, reasons, steps


def _price_comparison(
    price_f: float, mos_f: float, policy: str
) -> tuple[DecisionCode, list[str], list[str], float]:
    """Classify an eligible company as CANDIDATE or WATCH_LIST by price vs MOS price."""
    if price_f <= mos_f:
        reason = f"Both gates pass; ${price_f:,.2f} <= ${mos_f:,.2f} ({policy})."
        steps = [
            "Not a buy signal alone: complete B1-B12 qualitative checks before investing.",
            f"If buying, use limit orders at or below ${mos_f:,.2f} and log the decision.",
        ]
        return DecisionCode.CANDIDATE, [reason], steps, mos_f
    reason = f"Both gates pass, but ${price_f:,.2f} > ${mos_f:,.2f} ({policy})."
    step = "Keep on the watch list and re-check both mandatory gates at each new filing."
    return DecisionCode.WATCH_LIST, [reason], [step], mos_f


def _eligible_branch(
    valuation: Mapping[str, Any],
) -> tuple[DecisionCode, list[str], list[str], float | None]:
    """Resolve WATCH_LIST vs CANDIDATE when both mandatory gates pass."""
    price, mos, base = (
        valuation.get("price"),
        valuation.get("mos_price"),
        valuation.get("base_value"),
    )
    policy = str(valuation.get("policy_label") or valuation.get("policy") or "selected policy")
    if not is_number(base) or not is_number(mos):
        step = str(
            valuation.get("unavailable_reason") or "Adapt the valuation model (Section 7.6)."
        )
        return (
            DecisionCode.WATCH_LIST,
            ["Both gates pass, but no valid valuation is available."],
            [step],
            None,
        )
    mos_f = float(mos)
    if valuation.get("shares_uncertain"):
        reason = "Both gates pass, but per-share values are uncertain; price is not compared."
        step = "Verify current share count from the latest cover page and update valuation."
        return DecisionCode.WATCH_LIST, [reason], [step], None
    if not is_number(price):
        return DecisionCode.WATCH_LIST, ["Both gates pass; market price is unavailable."], [], mos_f
    return _price_comparison(float(price), mos_f, policy)


def decide(
    fin_gate: GateResult,
    gov_gate: GateResult,
    valuation: Mapping[str, Any],
    *,
    debt_total: float | None = None,
    fcf_value: float | None = None,
) -> DecisionOutcome:
    """Apply strict Section 7.7 gate-first decision precedence and return DecisionOutcome."""
    statuses = (fin_gate.status, gov_gate.status)
    raw_mos = valuation.get("mos_price")
    cond_mos = float(raw_mos) if is_number(raw_mos) else None
    buy_limit: float | None = None
    eligible = False
    if GateStatus.FAIL in statuses:
        code, reasons, steps = _fail_branch(fin_gate, gov_gate, debt_total, fcf_value)
    elif GateStatus.UNVERIFIED in statuses:
        code, reasons, steps = _unverified_branch(fin_gate, gov_gate)
    else:
        eligible = True
        code, reasons, steps, buy_limit = _eligible_branch(valuation)
    label, tone = DECISION_LABELS[code]
    return DecisionOutcome(
        code,
        label,
        tone,
        tuple(reasons),
        tuple(steps),
        eligible,
        buy_limit,
        cond_mos,
        fin_gate.status,
        gov_gate.status,
    )
