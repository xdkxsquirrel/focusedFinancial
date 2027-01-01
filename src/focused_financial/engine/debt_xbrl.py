"""XBRL companyfacts total-debt fallback and statement-vs-XBRL cross-check."""

from __future__ import annotations

from datetime import date

from focused_financial.engine.debt_models import (
    DIVERGENCE_WARN_ABS_USD,
    DIVERGENCE_WARN_RATIO,
    HOST_CURRENT_MAP,
    SUBTOTAL_TOL_RATIO,
    DebtLine,
    DebtResult,
    collect_finance_leases,
)
from focused_financial.engine.xbrl import CompanyFacts, Fact

# Fallback tolerance (1%) above which a reported total-debt tag supersedes partial components.
REPORTED_TOTAL_MARGIN: float = 1.01

_STB_PART_CONCEPTS: tuple[str, ...] = (
    "CommercialPaper",
    "NotesPayableCurrent",
    "LinesOfCreditCurrent",
    "OtherShortTermBorrowings",
    "ShortTermBankLoansAndNotesPayable",
)


def _xbrl_line(
    label: str, fact: Fact, *, is_long_term: bool = False, is_fl: bool = False
) -> DebtLine:
    """Create a DebtLine sourced from an XBRL Fact."""
    return DebtLine(
        label, f"us-gaap:{fact.concept}", fact.value, is_long_term, is_fl, "XBRL", fact.end
    )


def _xbrl_current_lines(
    facts: CompanyFacts, when: date, *, skip_maturities: bool
) -> list[DebtLine]:
    """Extract non-overlapping current borrowing and maturity lines from XBRL."""
    dc = facts.instant_at(["DebtCurrent"], when)
    cm = facts.instant_at(
        ["LongTermDebtAndCapitalLeaseObligationsCurrent", "LongTermDebtCurrent"], when
    )
    if dc is not None:
        if skip_maturities and cm is not None:
            rest = dc.value - cm.value
            return (
                [
                    DebtLine(
                        "Short-term borrowings",
                        "us-gaap:DebtCurrent",
                        rest,
                        False,
                        False,
                        "XBRL",
                        dc.end,
                    )
                ]
                if rest > 0
                else []
            )
        return [_xbrl_line("Debt, current", dc)]
    lines: list[DebtLine] = []
    if cm is not None and not skip_maturities:
        lines.append(_xbrl_line("Current maturities of long-term debt", cm))
    stb = facts.instant_at(["ShortTermBorrowings"], when)
    if stb is not None:
        lines.append(_xbrl_line("Short-term borrowings", stb))
        return lines
    for concept in _STB_PART_CONCEPTS:
        item = facts.instant_at([concept], when)
        if item is not None:
            lines.append(_xbrl_line(concept, item))
    return lines


def _xbrl_borrowing_lines(
    facts: CompanyFacts, when: date
) -> tuple[list[DebtLine], float | None, Fact | None]:
    """Select non-overlapping current and non-current borrowing lines from XBRL."""
    nc = facts.instant_at(
        ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"], when
    )
    ltd = facts.instant_at(["LongTermDebt"], when)
    rep = facts.instant_at(
        ["DebtAndCapitalLeaseObligations", "DebtLongtermAndShorttermCombinedAmount"], when
    )
    cm = facts.instant_at(
        ["LongTermDebtAndCapitalLeaseObligationsCurrent", "LongTermDebtCurrent"], when
    )
    if nc is not None:
        inside = (
            ltd is not None
            and cm is not None
            and cm.value > 0
            and abs(ltd.value - nc.value) <= abs(ltd.value) * SUBTOTAL_TOL_RATIO
        )
        lines = _xbrl_current_lines(facts, when, skip_maturities=inside)
        lines.append(_xbrl_line("Long-term debt, non-current", nc, is_long_term=True))
        return lines, nc.value, rep
    if ltd is not None:
        lines = _xbrl_current_lines(facts, when, skip_maturities=False)
        lines.append(_xbrl_line("Long-term debt", ltd, is_long_term=True))
        return lines, ltd.value, rep
    if rep is not None:
        return [_xbrl_line("Total debt (reported)", rep, is_long_term=True)], None, rep
    return _xbrl_current_lines(facts, when, skip_maturities=False), None, rep


def _xbrl_lease_lines(
    facts: CompanyFacts, when: date, carry_forward: bool, warnings: list[str]
) -> list[DebtLine]:
    """Append XBRL finance-lease lines at when (or carried forward if enabled)."""
    if carry_forward:
        return collect_finance_leases(facts, when, {}, set(), warnings)
    added: list[DebtLine] = []
    for concept in ("FinanceLeaseLiabilityCurrent", "FinanceLeaseLiabilityNoncurrent"):
        item = facts.instant_at([concept], when)
        if item is not None and item.value:
            added.append(_xbrl_line("Finance lease liabilities", item, is_fl=True))
    if not added:
        total_fl = facts.instant_at(["FinanceLeaseLiability"], when)
        if total_fl is not None and total_fl.value:
            added.append(_xbrl_line("Finance lease liabilities", total_fl, is_fl=True))
    return added


def xbrl_debt_at(
    facts: CompanyFacts, when: date, *, carry_finance_leases: bool = False
) -> DebtResult:
    """Build a non-overlapping total-debt fallback from XBRL companyfacts at when."""
    warnings: list[str] = []
    lines, long_term, rep = _xbrl_borrowing_lines(facts, when)
    if (
        rep is not None
        and lines
        and rep.value > sum(ln.value for ln in lines) * REPORTED_TOTAL_MARGIN
    ):
        warnings.append("Reported total debt exceeds components; using reported total.")
        lines = [_xbrl_line("Total debt (reported)", rep, is_long_term=True)]
    if not any("CapitalLease" in ln.concept for ln in lines):
        lines.extend(_xbrl_lease_lines(facts, when, carry_finance_leases, warnings))
    total = sum(ln.value for ln in lines) if lines else None
    blockers = ("No debt facts found in XBRL for this date.",) if total is None else ()
    return DebtResult(
        total, long_term, when, "XBRL facts", "", tuple(lines), blockers, tuple(warnings)
    )


def _find_host_line(
    debt_lines: tuple[DebtLine, ...],
    room: dict[int, float],
    concept_name: str,
    value: float,
) -> DebtLine | None:
    """Find a broader balance-sheet current debt line able to contain concept_name."""
    min_room = value * (1.0 - SUBTOTAL_TOL_RATIO)
    for host in debt_lines:
        host_name = host.concept.split(":")[-1]
        if (
            id(host) in room
            and concept_name in HOST_CURRENT_MAP[host_name]
            and room[id(host)] >= min_room
        ):
            return host
    return None


def xbrl_overlap(debt: DebtResult, xbrl: DebtResult) -> tuple[float, list[str]]:
    """Cross-check statement debt against XBRL, explaining overlap and flagging divergence."""
    on_sheet = {ln.concept for ln in debt.lines}
    room = {
        id(ln): ln.value
        for ln in debt.lines
        if ln.concept.split(":")[-1] in HOST_CURRENT_MAP and ln.value > 0
    }
    explained = 0.0
    notes: list[str] = []
    for ln in xbrl.lines:
        name = ln.concept.split(":")[-1]
        if ln.concept in on_sheet or ln.value <= 0:
            continue
        host = _find_host_line(debt.lines, room, name, ln.value)
        if host is not None:
            room[id(host)] -= ln.value
            explained += ln.value
            notes.append(
                f"XBRL tags {name} (${ln.value / 1e6:,.1f}M), likely within '{host.label}'."
            )
    if debt.total is not None and xbrl.total is not None:
        gap = abs(xbrl.total - debt.total) - explained
        threshold = max(abs(debt.total) * DIVERGENCE_WARN_RATIO, DIVERGENCE_WARN_ABS_USD)
        if gap > threshold:
            notes.append(
                f"Balance-sheet debt (${debt.total / 1e6:,.1f}M) diverges from XBRL "
                f"(${xbrl.total / 1e6:,.1f}M); verify debt footnotes."
            )
    return explained, notes
