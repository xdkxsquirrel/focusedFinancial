"""Section 7.7 balance-sheet debt extraction, finance-lease presentation, and XBRL API."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import date

from focused_financial.engine.debt_models import (
    AXIS_TOTAL_TOL_RATIO,
    DEBT_FACE_CONCEPTS,
    FINANCE_LEASE_CONCEPTS,
    SUBTOTAL_TOL_RATIO,
    DebtLine,
    DebtResult,
    classify_debt_row,
    collect_finance_leases,
    is_long_term_line,
)
from focused_financial.engine.debt_xbrl import xbrl_debt_at, xbrl_overlap
from focused_financial.engine.statements import Row, Statement, statement_period
from focused_financial.engine.xbrl import CompanyFacts

_EQUITY_SECTION_RE = re.compile(
    r"^(?:StockholdersEquity|CommitmentsAndContingencies|TemporaryEquity|"
    r"RedeemableNoncontrollingInterest|PreferredStockValue|CommonStockValue|"
    r"MinorityInterest|PartnersCapital|MembersEquity)"
)
_EXT_LIST_RE = re.compile(
    r'<ix:nonNumeric\b[^>]*name="us-gaap:FinanceLeaseLiability(Current|Noncurrent)?'
    r'StatementOfFinancialPositionExtensibleList"[^>]*>(.*?)</ix:nonNumeric>',
    re.S | re.I,
)


def finance_lease_presentation(tenk_html: str | None) -> dict[str, list[str]]:
    """Parse 10-K iXBRL extensible-list tags showing where finance leases are presented."""
    out: dict[str, list[str]] = {}
    if not tenk_html:
        return out
    for match in _EXT_LIST_RE.finditer(tenk_html):
        key = match.group(1) or "Total"
        cleaned = re.sub(r"<[^>]+>", " ", match.group(2))
        names = [tok.split("#")[-1].split(":")[-1] for tok in cleaned.split() if tok.strip()]
        bucket = out.setdefault(key, [])
        for name in names:
            if name not in bucket:
                bucket.append(name)
    return out


def _make_row_line(row: Row, val: float, kind: str, as_of: date | None, source: str) -> DebtLine:
    """Build a DebtLine from one parsed balance-sheet Row."""
    is_fl = kind == "finance_lease"
    note = "" if row.is_standard else "company-specific line identified by label"
    return DebtLine(
        row.label,
        row.qname,
        val,
        is_long_term_line(row.qname, row.label, is_fl),
        is_fl,
        source,
        as_of,
        note,
    )


def _main_table_lines(
    rows: Sequence[Row], col: int, as_of: date | None, warnings: list[str]
) -> list[DebtLine]:
    """Extract consolidated liability debt lines while skipping face subtotals."""
    in_liabilities = not any(r.concept == "Assets" for r in rows)
    lines: list[DebtLine] = []
    group: list[float] = []
    for row in rows:
        if row.concept == "Assets":
            in_liabilities = True
            continue
        if not in_liabilities:
            continue
        if _EQUITY_SECTION_RE.match(row.concept):
            break
        val = row.values[col] if col < len(row.values) else None
        kind = classify_debt_row(row.concept, row.label)
        if kind is None or val is None:
            group = []
            continue
        if len(group) >= 2 and abs(sum(group) - val) <= max(abs(val) * SUBTOTAL_TOL_RATIO, 1.0):
            warnings.append(f"Skipped subtotal line '{row.label}' to avoid double counting.")
            group = []
            continue
        group.append(val)
        lines.append(_make_row_line(row, val, kind, as_of, "balance sheet"))
    return lines


def _segment_sections(
    rows: Sequence[Row], col: int, as_of: date | None
) -> dict[str, dict[str, list[DebtLine]]]:
    """Collect debt lines grouped by {axis: {member_label: lines}} for segmented sheets."""
    out: dict[str, dict[str, list[DebtLine]]] = {}
    side: str | None = None
    active_seg = None
    for row in rows:
        seg = row.segments[0]
        if seg != active_seg:
            active_seg, side = seg, None
        if row.concept.startswith("Assets"):
            side = "assets"
        elif row.concept.startswith("Liabilities"):
            side = "liabilities"
        val = row.values[col] if col < len(row.values) else None
        kind = classify_debt_row(row.concept, row.label)
        if val is None or side == "assets" or kind is None:
            continue
        by_concept = row.concept in DEBT_FACE_CONCEPTS or row.concept in FINANCE_LEASE_CONCEPTS
        if not by_concept and side != "liabilities":
            continue
        member_key = seg.label or seg.member
        line = replace(
            _make_row_line(row, val, kind, as_of, "balance sheet segment"),
            label=f"{member_key}: {row.label}",
        )
        out.setdefault(seg.axis, {}).setdefault(member_key, []).append(line)
    return out


def _best_axis_lines(
    sections: dict[str, dict[str, list[DebtLine]]], warnings: list[str]
) -> list[DebtLine]:
    """Select the axis with the largest consolidated total, dropping any total member."""
    best: list[DebtLine] = []
    best_total = 0.0
    for members in sections.values():
        totals = {m: sum(ln.value for ln in ls) for m, ls in members.items()}
        grand = sum(totals.values())
        filtered = dict(members)
        for member, total in totals.items():
            if len(totals) > 2 and abs(total - (grand - total)) <= max(
                abs(total) * AXIS_TOTAL_TOL_RATIO, 1.0
            ):
                filtered.pop(member, None)
                break
        lines = [ln for ls in filtered.values() for ln in ls]
        if sum(ln.value for ln in lines) > best_total:
            best, best_total = lines, sum(ln.value for ln in lines)
    if len(sections) > 1:
        warnings.append("Debt spans multiple balance-sheet breakdowns; the largest was used.")
    return best


def _merge_main_and_segments(
    main: list[DebtLine],
    sections: dict[str, dict[str, list[DebtLine]]],
    blockers: list[str],
    warnings: list[str],
    notes: list[str],
) -> list[DebtLine]:
    """Select consolidated lines or segment breakdown, flagging uncounted segment debt."""
    if main:
        main_concepts = {ln.concept for ln in main}
        extra = [
            ln.label
            for members in sections.values()
            for ls in members.values()
            for ln in ls
            if ln.concept not in main_concepts
        ]
        if extra:
            sample = ", ".join(sorted(set(extra))[:3])
            blockers.append(
                f"Segment sections show debt absent from the consolidated table ({sample}); "
                "reconcile total debt manually."
            )
        return list(main)
    if sections:
        notes.append("Debt is reported by segment; all segments included per Section 7.7.")
        return _best_axis_lines(sections, warnings)
    return []


def debt_from_balance_sheet(
    stmt: Statement,
    facts: CompanyFacts,
    fl_presentation: Mapping[str, list[str]] | None = None,
) -> DebtResult:
    """Extract Section 7.7 total debt from a filed R-page balance sheet with lease check."""
    as_of = statement_period(stmt)
    col = stmt.column_index(as_of) if as_of is not None else 0
    if col is None:
        return DebtResult(
            None,
            None,
            as_of,
            "balance sheet (filed statement)",
            stmt.url,
            blockers=("Could not identify the latest balance-sheet column.",),
        )
    warnings: list[str] = []
    blockers: list[str] = []
    notes: list[str] = []
    main = _main_table_lines([r for r in stmt.rows if not r.segments], col, as_of, warnings)
    sections = _segment_sections([r for r in stmt.rows if r.segments], col, as_of)
    lines = _merge_main_and_segments(main, sections, blockers, warnings, notes)
    if as_of is not None and not any(ln.is_finance_lease for ln in lines):
        counted = {ln.concept.split(":")[-1] for ln in lines}
        lines.extend(collect_finance_leases(facts, as_of, fl_presentation or {}, counted, warnings))
    return DebtResult(
        total=sum(ln.value for ln in lines),
        long_term=sum(ln.value for ln in lines if ln.is_long_term),
        as_of=as_of,
        source="balance sheet (filed statement)",
        url=stmt.url,
        lines=tuple(lines),
        blockers=tuple(blockers),
        warnings=tuple(warnings),
        notes=tuple(notes),
        no_debt_found=not lines,
    )


__all__ = [
    "DebtLine",
    "DebtResult",
    "debt_from_balance_sheet",
    "finance_lease_presentation",
    "xbrl_debt_at",
    "xbrl_overlap",
]
