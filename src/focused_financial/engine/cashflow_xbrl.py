"""XBRL CompanyFacts fallback for TTM operating cash flow, capex, SBC, and FCF."""

from __future__ import annotations

from datetime import date

from focused_financial.engine.cashflow_models import (
    CAPEX_AGGREGATE,
    CAPEX_CONCEPTS,
    CFO_CONCEPTS,
    SBC_CONCEPTS,
    CashFlowResult,
    FlowLine,
    compute_fcf,
    roll_ttm,
)
from focused_financial.engine.xbrl import (
    DATE_TOLERANCE_DAYS,
    CompanyFacts,
    Fact,
    TTMValue,
    TTMWindow,
)


def _match_annual_fact(facts: CompanyFacts, concept: str, fy_end: date) -> Fact | None:
    """Find an annual fact matching fy_end within DATE_TOLERANCE_DAYS."""
    for end_dt, fact in facts.annual([concept]).items():
        if abs((end_dt - fy_end).days) <= DATE_TOLERANCE_DAYS:
            return fact
    return None


def _xbrl_flow_for_window(
    facts: CompanyFacts, concept: str, window: TTMWindow, *, clamp_nonneg: bool
) -> FlowLine | None:
    """Compute a conservative TTM FlowLine for one XBRL concept aligned to window."""
    fy_f = (
        facts.flow_at([concept], window.fy_start, window.fy_end)
        if window.fy_start
        else _match_annual_fact(facts, concept, window.fy_end)
    )
    if fy_f is None:
        fy_f = _match_annual_fact(facts, concept, window.fy_end)
    ytd_f = (
        facts.flow_at([concept], window.ytd_start, window.ytd_end)
        if not window.is_fy_only and window.ytd_start and window.ytd_end
        else None
    )
    pr_f = (
        facts.flow_at([concept], window.prior_start, window.prior_end)
        if not window.is_fy_only and window.prior_start and window.prior_end
        else None
    )
    if fy_f is None and ytd_f is None:
        return None
    fy_v, ytd_v, pr_v = (
        fy_f.value if fy_f else None,
        ytd_f.value if ytd_f else None,
        pr_f.value if pr_f else None,
    )
    ttm_v, note = roll_ttm(fy_v, ytd_v, pr_v, has_tenq=not window.is_fy_only, conservative=True)
    if ttm_v is not None and clamp_nonneg:
        ttm_v = max(ttm_v, 0.0)
    return FlowLine(concept, f"us-gaap:{concept}", fy_v, ytd_v, pr_v, ttm_v, False, note)


def _xbrl_capex_lines(
    facts: CompanyFacts, window: TTMWindow, warnings: list[str]
) -> list[FlowLine]:
    """Extract non-overlapping XBRL capex lines, resolving aggregate productive-asset tags."""
    lines = [
        ln
        for c in (*CAPEX_CONCEPTS, CAPEX_AGGREGATE)
        if (ln := _xbrl_flow_for_window(facts, c, window, clamp_nonneg=True)) is not None
        and ln.ttm is not None
    ]
    agg = next((ln for ln in lines if ln.concept.endswith(CAPEX_AGGREGATE)), None)
    if agg is not None and agg.ttm is not None:
        others = [ln for ln in lines if ln is not agg]
        if sum(ln.ttm or 0.0 for ln in others) >= agg.ttm:
            return others
        warnings.append("Using the aggregate 'payments to acquire productive assets' line.")
        return [agg]
    return lines


def _xbrl_sbc_line(facts: CompanyFacts, window: TTMWindow) -> FlowLine | None:
    """Return the first available XBRL stock-based compensation TTM FlowLine."""
    for concept in SBC_CONCEPTS:
        line = _xbrl_flow_for_window(facts, concept, window, clamp_nonneg=False)
        if line is not None:
            return line
    return None


def _xbrl_cfo_line(cfo_val: TTMValue) -> FlowLine:
    """Convert an XBRL CFO TTMValue into a FlowLine record."""
    concept = cfo_val.fy_fact.concept if cfo_val.fy_fact else CFO_CONCEPTS[0]
    return FlowLine(
        "Net cash provided by operating activities",
        f"us-gaap:{concept}",
        cfo_val.fy_fact.value if cfo_val.fy_fact else None,
        cfo_val.ytd_fact.value if cfo_val.ytd_fact else None,
        cfo_val.prior_ytd_fact.value if cfo_val.prior_ytd_fact else None,
        cfo_val.value,
        False,
        cfo_val.note,
    )


def cash_flow_from_facts(facts: CompanyFacts) -> CashFlowResult | None:
    """Fallback TTM CFO, capex, SBC, and FCF extraction from XBRL CompanyFacts."""
    cfo_val = facts.ttm(CFO_CONCEPTS, conservative=False)
    if cfo_val is None:
        return None
    window = cfo_val.window
    blockers: list[str] = []
    warnings: list[str] = []
    if not window.is_fy_only and window.prior_end is None:
        blockers.append("Prior-year YTD operating cash flow is missing; TTM cannot be computed.")
    cfo = _xbrl_cfo_line(cfo_val)
    if cfo.ttm is None:
        blockers.append("Operating cash flow could not be rolled forward to trailing 12 months.")
    capex_lines = _xbrl_capex_lines(facts, window, warnings)
    if not capex_lines:
        blockers.append("No capital-expenditure facts found in XBRL.")
    capex_total, fcf = compute_fcf(cfo, capex_lines)
    return CashFlowResult(
        fcf,
        cfo,
        capex_total,
        tuple(capex_lines),
        _xbrl_sbc_line(facts, window),
        window,
        "XBRL facts",
        blockers=tuple(blockers),
        warnings=tuple(warnings),
    )
