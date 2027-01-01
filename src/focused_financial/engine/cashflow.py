"""Section 7.7 TTM free cash flow extraction from SEC statements and XBRL facts."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date

from focused_financial.engine.cashflow_models import (
    ANNUAL_MONTHS,
    CAPEX_AGGREGATE,
    CAPEX_CONCEPT_SET,
    CAPEX_CONCEPTS,
    CFO_CONCEPTS,
    COLUMN_END_TOL_DAYS,
    PRIOR_YEAR_MAX_DAYS,
    PRIOR_YEAR_MIN_DAYS,
    SBC_CONCEPTS,
    AnnualCashFlow,
    CashFlowResult,
    FlowLine,
    cash_outflow,
    cashflow_sections,
    compute_fcf,
    entity_capex_rows,
    is_capex_row,
    is_mixed_capex_row,
    is_sbc_row,
    keyed_rows,
    roll_ttm,
)
from focused_financial.engine.cashflow_xbrl import cash_flow_from_facts
from focused_financial.engine.filings import Filing
from focused_financial.engine.sec_client import SecClient
from focused_financial.engine.statements import Row, Statement, find_statement, statement_period
from focused_financial.engine.xbrl import TTMWindow

_MEMBER_SUFFIX_RE = re.compile(r"\s*\[Member\]$")


@dataclass(frozen=True)
class _QuarterlySlice:
    """Aligned newer 10-Q cash-flow statement and YTD/prior-YTD column references."""

    stmt: Statement
    cur_col: int
    prior_col: int
    cur_end: date
    prior_end: date
    months: int
    cfo: Row
    op: tuple[Row, ...]
    inv: tuple[Row, ...]


@dataclass(frozen=True)
class _StmtPair:
    """Resolved 10-K and optional newer 10-Q cash-flow statements and aligned columns."""

    k_stmt: Statement
    fy_col: int
    fy_end: date
    k_cfo: Row
    k_op: tuple[Row, ...]
    k_inv: tuple[Row, ...]
    q: _QuarterlySlice | None = None


def _find_q_columns(q_stmt: Statement, q_cfo: Row) -> tuple[int, int, date, date, int] | None:
    """Locate (cur_col, prior_col, cur_end, prior_end, months) for YTD cash flow on a 10-Q."""
    cur_end = statement_period(q_stmt)
    if cur_end is None:
        return None
    same_end = [
        (c.months or 0, idx)
        for idx, c in enumerate(q_stmt.columns)
        if c.end_date is not None and abs((c.end_date - cur_end).days) <= COLUMN_END_TOL_DAYS
    ]
    if not same_end:
        return None
    # Prefer the longest YTD period ending on cur_end, breaking ties by populated CFO cell.
    months, cur_col = max(same_end, key=lambda pair: (pair[0], q_cfo.values[pair[1]] is not None))
    actual_end = q_stmt.columns[cur_col].end_date
    if actual_end is None:
        return None
    prior_cols = [
        idx
        for idx, c in enumerate(q_stmt.columns)
        if c.end_date is not None
        and PRIOR_YEAR_MIN_DAYS <= (actual_end - c.end_date).days <= PRIOR_YEAR_MAX_DAYS
        and (c.months or 0) == months
    ]
    if not prior_cols:
        return None
    prior_col = max(prior_cols, key=lambda i: q_cfo.values[i] is not None)
    prior_end = q_stmt.columns[prior_col].end_date
    return (cur_col, prior_col, actual_end, prior_end, months) if prior_end else None


def _resolve_quarterly(client: SecClient, tenq: Filing) -> _QuarterlySlice | None:
    """Download and align a newer 10-Q cash-flow R-page."""
    q_stmt = find_statement(client, tenq, "cashflow")
    if q_stmt is None:
        return None
    q_cfo, q_op, q_inv = cashflow_sections(q_stmt)
    cols = _find_q_columns(q_stmt, q_cfo) if q_cfo is not None else None
    if q_cfo is None or cols is None:
        return None
    cur_col, prior_col, cur_end, prior_end, months = cols
    return _QuarterlySlice(
        q_stmt, cur_col, prior_col, cur_end, prior_end, months, q_cfo, tuple(q_op), tuple(q_inv)
    )


def _resolve_stmt_pair(client: SecClient, tenk: Filing, tenq: Filing | None) -> _StmtPair | None:
    """Download and align 10-K (and newer 10-Q if applicable) cash-flow R-pages."""
    k_stmt = find_statement(client, tenk, "cashflow")
    fy_end = (tenk.report_date or statement_period(k_stmt)) if k_stmt else None
    if k_stmt is None or fy_end is None:
        return None
    fy_col = k_stmt.column_index(fy_end, months=ANNUAL_MONTHS)
    if fy_col is None:
        fy_col = k_stmt.column_index(fy_end)
    k_cfo, k_op, k_inv = cashflow_sections(k_stmt)
    if fy_col is None or k_cfo is None:
        return None
    if tenq is None or tenq.report_date is None or tenq.report_date <= fy_end:
        return _StmtPair(k_stmt, fy_col, fy_end, k_cfo, tuple(k_op), tuple(k_inv))
    # A newer 10-Q exists; require its cash-flow R-page rather than returning stale FY-only data.
    q_slice = _resolve_quarterly(client, tenq)
    if q_slice is None:
        return None
    return _StmtPair(k_stmt, fy_col, fy_end, k_cfo, tuple(k_op), tuple(k_inv), q_slice)


def _populated(rows: Sequence[Row], pred: Callable[[str, str], bool]) -> list[Row]:
    """Filter rows matching pred that contain at least one non-null numeric value."""
    return [r for r in rows if pred(r.concept, r.label) and any(v is not None for v in r.values)]


def _extract_cfo(pair: _StmtPair, blockers: list[str]) -> FlowLine:
    """Roll operating cash flow forward across 10-K and optional 10-Q columns."""
    q = pair.q
    fy_v = pair.k_cfo.values[pair.fy_col]
    ytd_v = q.cfo.values[q.cur_col] if q is not None else None
    pr_v = q.cfo.values[q.prior_col] if q is not None else None
    ttm, note = roll_ttm(fy_v, ytd_v, pr_v, has_tenq=q is not None, conservative=False)
    if ttm is None:
        blockers.append("Operating cash flow could not be rolled forward to trailing 12 months.")
    return FlowLine(pair.k_cfo.label, pair.k_cfo.qname, fy_v, ytd_v, pr_v, ttm, False, note)


def _abs_cell(row: Row | None, col: int | None) -> float | None:
    """Return absolute float value of row at col, or None when absent."""
    val = row.values[col] if row is not None and col is not None else None
    return abs(val) if val is not None else None


def _extract_sbc(pair: _StmtPair) -> FlowLine | None:
    """Extract TTM stock-based compensation from operating cash-flow rows."""
    q = pair.q
    k_sbc = _populated(pair.k_op, is_sbc_row)
    q_sbc = _populated(q.op, is_sbc_row) if q is not None else []
    if not k_sbc and not q_sbc:
        return None
    kr, qr = (k_sbc[0] if k_sbc else None), (q_sbc[0] if q_sbc else None)
    fy_v = _abs_cell(kr, pair.fy_col)
    ytd_v = _abs_cell(qr, q.cur_col if q else None)
    pr_v = _abs_cell(qr, q.prior_col if q else None)
    ttm, note = roll_ttm(fy_v, ytd_v, pr_v, has_tenq=q is not None, conservative=True)
    ref = kr or qr
    assert ref is not None
    return FlowLine(ref.label, ref.qname, fy_v, ytd_v, pr_v, ttm, False, note)


def _build_capex_line(
    kr: Row | None, qr: Row | None, pair: _StmtPair, warnings: list[str]
) -> FlowLine:
    """Build one TTM capital-spending FlowLine, reserving mixed lines conservatively."""
    ref = kr or qr
    assert ref is not None
    q = pair.q
    by_concept = ref.concept in CAPEX_CONCEPT_SET
    fy_c = cash_outflow(kr.values[pair.fy_col], by_concept=by_concept) if kr else None
    ytd_c = cash_outflow(qr.values[q.cur_col], by_concept=by_concept) if qr and q else None
    pr_c = cash_outflow(qr.values[q.prior_col], by_concept=by_concept) if qr and q else None
    mixed = is_mixed_capex_row(ref.concept, ref.label)
    if mixed and q is not None and fy_c is not None and ytd_c is not None:
        # Reserve FY + current YTD without crediting prior YTD for non-comparable mixed lines.
        ttm_c: float | None = fy_c + ytd_c
        note = "mixed line: FY + current YTD, prior YTD not subtracted"
        warnings.append(f"Mixed capital-spending line '{ref.label}': {note}.")
    else:
        ttm_c, note = roll_ttm(fy_c, ytd_c, pr_c, has_tenq=q is not None, conservative=True)
        if "missing" in note:
            warnings.append(f"Capital spending line '{ref.label}': {note}.")
    clamped = max(ttm_c, 0.0) if ttm_c is not None else None
    label = (
        f"{ref.label} ({_MEMBER_SUFFIX_RE.sub('', ref.segments[0].label)})"
        if ref.segments
        else ref.label
    )
    return FlowLine(label, ref.qname, fy_c, ytd_c, pr_c, clamped, mixed, note)


def _extract_capex_lines(pair: _StmtPair, warnings: list[str]) -> tuple[list[Row], list[FlowLine]]:
    """Extract all face or entity-level capital-spending lines across 10-K and 10-Q."""
    q = pair.q
    k_rows = _populated(pair.k_inv, is_capex_row)
    q_rows = _populated(q.inv, is_capex_row) if q is not None else []
    if not k_rows and not q_rows:
        k_rows = entity_capex_rows(pair.k_stmt)
        q_rows = entity_capex_rows(q.stmt) if q is not None else []
        if k_rows or q_rows:
            warnings.append("Capital spending is reported by consolidated entity; lines summed.")
    k_map, q_map = keyed_rows(k_rows), keyed_rows(q_rows)
    keys = list(k_map) + [k for k in q_map if k not in k_map]
    return k_rows, [_build_capex_line(k_map.get(k), q_map.get(k), pair, warnings) for k in keys]


def _extract_annual(pair: _StmtPair, k_capex: Sequence[Row]) -> tuple[AnnualCashFlow, ...]:
    """Collect multi-year 10-K CFO, capex, and SBC history newest-first."""
    k_sbc = _populated(pair.k_op, is_sbc_row)
    out: list[AnnualCashFlow] = []
    for col in pair.k_stmt.columns:
        cfo_v = pair.k_cfo.values[col.index]
        if col.months != ANNUAL_MONTHS or col.end_date is None or cfo_v is None:
            continue
        caps = [
            cash_outflow(r.values[col.index], by_concept=r.concept in CAPEX_CONCEPT_SET)
            for r in k_capex
        ]
        if not any(c is not None for c in caps):
            continue
        sbc_v = k_sbc[0].values[col.index] if k_sbc else None
        out.append(
            AnnualCashFlow(
                col.end_date.isoformat(),
                cfo_v,
                sum(c for c in caps if c is not None),
                abs(sbc_v) if sbc_v is not None else None,
            )
        )
    return tuple(sorted(out, key=lambda item: item.fy_end, reverse=True))


def cash_flow_from_statements(
    client: SecClient, tenk: Filing, tenq: Filing | None
) -> CashFlowResult | None:
    """Extract Section 7.7 TTM CFO, all cash capex, SBC, and FCF from filed R-pages."""
    pair = _resolve_stmt_pair(client, tenk, tenq)
    if pair is None:
        return None
    q = pair.q
    window = TTMWindow(
        fy_end=pair.fy_end,
        ytd_end=q.cur_end if q else None,
        ytd_months=q.months if q else 0,
        is_fy_only=q is None,
        prior_end=q.prior_end if q else None,
    )
    blockers: list[str] = []
    warnings: list[str] = []
    cfo = _extract_cfo(pair, blockers)
    k_capex, capex_lines = _extract_capex_lines(pair, warnings)
    if not capex_lines:
        blockers.append("No capital-expenditure line found on the cash-flow statement.")
    capex_total, fcf = compute_fcf(cfo, capex_lines)
    urls = (pair.k_stmt.url, q.stmt.url) if q is not None else (pair.k_stmt.url,)
    return CashFlowResult(
        fcf,
        cfo,
        capex_total,
        tuple(capex_lines),
        _extract_sbc(pair),
        window,
        "cash-flow statements (filed)",
        urls,
        tuple(blockers),
        tuple(warnings),
        _extract_annual(pair, k_capex),
    )


__all__ = [
    "AnnualCashFlow",
    "CAPEX_AGGREGATE",
    "CAPEX_CONCEPTS",
    "CFO_CONCEPTS",
    "CashFlowResult",
    "FlowLine",
    "SBC_CONCEPTS",
    "cash_flow_from_facts",
    "cash_flow_from_statements",
]
