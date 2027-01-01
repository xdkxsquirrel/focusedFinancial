"""Immutable debt records, US-GAAP debt concept taxonomies, and lease helpers."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from focused_financial.engine.xbrl import CompanyFacts, Fact

SUBTOTAL_TOL_RATIO: float = 0.005  # 0.5% tolerance matching face debt subtotals.
AXIS_TOTAL_TOL_RATIO: float = 0.01  # 1% tolerance dropping segment total members.
FINANCE_LEASE_MAX_AGE_DAYS: int = 460  # ~15 months max carry-forward for finance leases.
FINANCE_LEASE_CARRY_NOTE_DAYS: int = 7  # Flag carried-forward lease dates older than 7d.
DIVERGENCE_WARN_RATIO: float = 0.05  # 5% relative gap warning between statement and XBRL.
DIVERGENCE_WARN_ABS_USD: float = 5_000_000.0  # $5M minimum absolute gap for warning.

DEBT_CURRENT_CONCEPTS: frozenset[str] = frozenset(
    {
        "DebtCurrent",
        "LongTermDebtCurrent",
        "LongTermDebtAndCapitalLeaseObligationsCurrent",
        "ShortTermBorrowings",
        "CommercialPaper",
        "NotesPayableCurrent",
        "LinesOfCreditCurrent",
        "OtherShortTermBorrowings",
        "ShortTermBankLoansAndNotesPayable",
        "ConvertibleNotesPayableCurrent",
        "SecuredDebtCurrent",
        "UnsecuredDebtCurrent",
        "LoansPayableCurrent",
        "OtherLongTermDebtCurrent",
        "LongTermNotesPayableCurrent",
    }
)
DEBT_NONCURRENT_CONCEPTS: frozenset[str] = frozenset(
    {
        "LongTermDebtNoncurrent",
        "LongTermDebt",
        "LongTermDebtAndCapitalLeaseObligations",
        "LongTermNotesPayable",
        "ConvertibleLongTermNotesPayable",
        "ConvertibleNotesPayable",
        "LongTermLineOfCredit",
        "OtherLongTermDebtNoncurrent",
        "LongTermLoansPayable",
        "SeniorLongTermNotes",
        "SeniorNotes",
        "UnsecuredLongTermDebt",
        "SecuredLongTermDebt",
        "NotesPayable",
        "LoansPayable",
        "DebtAndCapitalLeaseObligations",
        "DebtLongtermAndShorttermCombinedAmount",
        "LongTermNotesAndLoans",
        "OtherNotesPayable",
        "OtherBorrowings",
        "LongTermDebtAndCapitalLeaseObligationsNoncurrent",
        "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities",
        "DebtInstrumentCarryingAmount",
    }
)
FINANCE_LEASE_CONCEPTS: frozenset[str] = frozenset(
    {
        "FinanceLeaseLiabilityCurrent",
        "FinanceLeaseLiabilityNoncurrent",
        "FinanceLeaseLiability",
        "CapitalLeaseObligationsCurrent",
        "CapitalLeaseObligationsNoncurrent",
        "CapitalLeaseObligations",
    }
)
DEBT_FACE_CONCEPTS: frozenset[str] = DEBT_CURRENT_CONCEPTS | DEBT_NONCURRENT_CONCEPTS

HOST_CURRENT_MAP: dict[str, frozenset[str]] = {
    "ShortTermBorrowings": frozenset(
        {
            "LongTermDebtCurrent",
            "LongTermDebtAndCapitalLeaseObligationsCurrent",
            "CommercialPaper",
            "NotesPayableCurrent",
            "LinesOfCreditCurrent",
            "OtherShortTermBorrowings",
        }
    ),
    "DebtCurrent": DEBT_CURRENT_CONCEPTS,
    "ShortTermBankLoansAndNotesPayable": frozenset(
        {"LongTermDebtCurrent", "CommercialPaper", "NotesPayableCurrent"}
    ),
    "LongTermDebtAndCapitalLeaseObligationsCurrent": frozenset({"LongTermDebtCurrent"}),
}

_DEBT_LABEL_RE = re.compile(
    r"\b(?:debt|borrowings?|notes(?!\s*\d)|commercial paper|credit (?:facility|facilities|line)|"
    r"lines? of credit|revolv\w*|term loans?|loans? payable|debentures?|bonds? payable|"
    r"finance leases?|capital leases?|financing obligations?|securiti[sz]ation|overdrafts?)\b",
    re.I,
)
_DEBT_EXCLUDE_RE = re.compile(
    r"^\s*(?:accrued|interest payable|deferred)|operating lease|lease liabilit(?:y|ies)\s*$|"
    r"performance bonds?|guaranty fund|margin deposits?|clearing|customers?|collateral|"
    r"deposits?\b|\btax|derivative|warrant|contingent|receivable|dividends? payable",
    re.I,
)
_NON_DEBT_CONCEPT_RE = re.compile(
    r"^(?:OperatingLease|InterestPayable|Accrued|Deferred|ContractWithCustomer|Derivative|"
    r"Customer|IncomeTax|Taxes|Employee|Pension|DefinedBenefit|Postretirement|AssetRetirement|"
    r"Dividends|AccountsPayable|LiabilityFor|Insurance|Reserve|Environmental|Restructuring|"
    r"Unearned|PolicyholderFunds|Regulatory|Liabilities$|LiabilitiesCurrent$|"
    r"LiabilitiesNoncurrent$|OtherLiabilities)",
    re.I,
)
_NOTE_REF_RE = re.compile(r"\((?:see\s+)?notes?\s+[^)]*\)", re.I)
_CURRENT_LABEL_RE = re.compile(r"(?<!non-)(?<!non)\bcurrent\b|short-term|within one year", re.I)


@dataclass(frozen=True)
class DebtLine:
    """Single debt or finance-lease obligation contributing to total debt."""

    label: str
    concept: str
    value: float
    is_long_term: bool
    is_finance_lease: bool
    source: str
    as_of: date | None = None
    note: str = ""


@dataclass(frozen=True)
class DebtResult:
    """Immutable audit result of balance-sheet or XBRL total-debt extraction."""

    total: float | None
    long_term: float | None
    as_of: date | None
    source: str
    url: str = ""
    lines: tuple[DebtLine, ...] = ()
    blockers: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    no_debt_found: bool = False


def classify_debt_row(concept: str, label: str) -> str | None:
    """Return 'finance_lease', 'borrowing', or None for one balance-sheet row."""
    if concept in FINANCE_LEASE_CONCEPTS:
        return "finance_lease"
    if _NON_DEBT_CONCEPT_RE.match(concept):
        return None
    if concept in DEBT_FACE_CONCEPTS:
        return "borrowing"
    clean_label = _NOTE_REF_RE.sub(" ", label)
    if not _DEBT_LABEL_RE.search(clean_label) or _DEBT_EXCLUDE_RE.search(clean_label):
        return None
    lowered = clean_label.lower()
    if "operating" in lowered and "lease" in lowered:
        return None
    if ("finance lease" in lowered or "capital lease" in lowered) and not re.search(
        r"debt|borrow|notes?\b", lowered
    ):
        return "finance_lease"
    return "borrowing"


def is_long_term_line(concept: str, label: str, is_finance_lease: bool) -> bool:
    """Return True for non-current borrowing lines used by Town's debt screen."""
    name = concept.split(":")[-1]
    return (
        not is_finance_lease
        and "Current" not in name
        and name not in {"ShortTermBorrowings", "CommercialPaper", "DebtCurrent"}
        and not _CURRENT_LABEL_RE.search(label)
    )


def latest_instant_on_or_before(
    facts: CompanyFacts, concepts: Sequence[str], as_of: date
) -> Fact | None:
    """Return the latest instant fact on or before as_of across concepts in priority order."""
    for concept in concepts:
        candidates = [f for f in facts.facts([concept]) if f.is_instant and f.end <= as_of]
        if candidates:
            return max(candidates, key=lambda f: (f.end, f.filed))
    return None


def _find_lease_facts(facts: CompanyFacts, as_of: date) -> list[tuple[str, Fact]]:
    """Locate current/non-current or aggregate finance-lease instants on or before as_of."""
    split_parts = (
        ("Current", ("FinanceLeaseLiabilityCurrent", "CapitalLeaseObligationsCurrent")),
        ("Noncurrent", ("FinanceLeaseLiabilityNoncurrent", "CapitalLeaseObligationsNoncurrent")),
    )
    found = [
        (part, match)
        for part, concepts in split_parts
        if (match := latest_instant_on_or_before(facts, concepts, as_of)) is not None
    ]
    if found:
        return found
    agg = latest_instant_on_or_before(
        facts, ("FinanceLeaseLiability", "CapitalLeaseObligations"), as_of
    )
    return [("Total", agg)] if agg is not None else []


def _build_lease_line(
    part: str,
    fact: Fact,
    as_of: date,
    where: Sequence[str],
    warnings: list[str],
) -> DebtLine:
    """Construct a DebtLine for a finance lease presented outside debt lines."""
    note = (
        f"presented within {', '.join(where)}"
        if where
        else "presentation not disclosed; added conservatively"
    )
    if (as_of - fact.end).days > FINANCE_LEASE_CARRY_NOTE_DAYS:
        note += f"; carried forward from {fact.end.isoformat()}"
    if not where:
        warnings.append("Finance-lease presentation undisclosed; verify against debt note.")
    return DebtLine(
        label=f"Finance lease liabilities ({part.lower()})",
        concept=f"us-gaap:{fact.concept}",
        value=fact.value,
        is_long_term=False,
        is_finance_lease=True,
        source="XBRL finance lease",
        as_of=fact.end,
        note=note,
    )


def collect_finance_leases(
    facts: CompanyFacts,
    as_of: date,
    presentation: Mapping[str, list[str]],
    counted: set[str],
    warnings: list[str],
) -> list[DebtLine]:
    """Return XBRL finance-lease lines not already counted inside debt rows."""
    added: list[DebtLine] = []
    for part, fact in _find_lease_facts(facts, as_of):
        if fact.value == 0 or (as_of - fact.end).days > FINANCE_LEASE_MAX_AGE_DAYS:
            continue
        where = presentation.get(part) or presentation.get("Total") or []
        in_debt = bool(where) and all(
            n in DEBT_FACE_CONCEPTS or n.startswith("FinanceLease") for n in where
        )
        if in_debt and (set(where) & counted):
            continue
        added.append(_build_lease_line(part, fact, as_of, where, warnings))
    return added
