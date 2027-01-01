"""Immutable cash-flow records, US-GAAP concept taxonomies, and section helpers."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from focused_financial.engine.statements import Row, Statement
from focused_financial.engine.xbrl import TTMWindow

ANNUAL_MONTHS: int = 12  # Full-year period length (months) on 10-K cash-flow statements.
COLUMN_END_TOL_DAYS: int = 4  # Tolerance (days) matching same-period columns on a 10-Q.
PRIOR_YEAR_MIN_DAYS: int = 355  # Lower calendar-day gap matching prior-year comparative YTD.
PRIOR_YEAR_MAX_DAYS: int = 375  # Upper calendar-day gap covering 52/53-week fiscal calendars.

CFO_CONCEPTS: tuple[str, ...] = (
    "NetCashProvidedByUsedInOperatingActivities",
    "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
)
SBC_CONCEPTS: tuple[str, ...] = (
    "ShareBasedCompensation",
    "AllocatedShareBasedCompensationExpense",
)

# Section 7.7: include all cash capital spending (PP&E, software, intangibles, productive assets).
CAPEX_CONCEPTS: tuple[str, ...] = (
    "PaymentsToAcquirePropertyPlantAndEquipment",
    "PaymentsToAcquireOtherPropertyPlantAndEquipment",
    "PaymentsForCapitalImprovements",
    "PaymentsToAcquireIntangibleAssets",
    "PaymentsToDevelopSoftware",
    "PaymentsForSoftware",
    "PaymentsToAcquireOtherProductiveAssets",
    "PaymentsToAcquireOilAndGasPropertyAndEquipment",
    "PaymentsToAcquireOilAndGasProperty",
    "PaymentsToExploreAndDevelopOilAndGasProperties",
    "PaymentsToAcquireMiningAssets",
    "PaymentsForConstructionInProcess",
    "PaymentsToAcquireEquipmentOnLease",
    "PaymentsToAcquireRealEstate",
    "PaymentsToAcquireLand",
    "PaymentsToAcquireMachineryAndEquipment",
)
CAPEX_AGGREGATE: str = "PaymentsToAcquireProductiveAssets"

# Unambiguous capital-spending tags always counted regardless of custom row wording.
CORE_CAPEX_CONCEPTS: frozenset[str] = frozenset(
    {
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireOtherPropertyPlantAndEquipment",
        "PaymentsForCapitalImprovements",
        "PaymentsToAcquireIntangibleAssets",
        "PaymentsToDevelopSoftware",
        "PaymentsForSoftware",
        "PaymentsToAcquireOilAndGasPropertyAndEquipment",
        "PaymentsToAcquireOilAndGasProperty",
        "PaymentsToExploreAndDevelopOilAndGasProperties",
        "PaymentsToAcquireMiningAssets",
        "PaymentsForConstructionInProcess",
        "PaymentsToAcquireMachineryAndEquipment",
        CAPEX_AGGREGATE,
    }
)
CAPEX_CONCEPT_SET: frozenset[str] = frozenset(CAPEX_CONCEPTS) | {CAPEX_AGGREGATE}

_CAPEX_LABEL_RE = re.compile(
    r"capital expenditure|\bcapex\b|"
    r"purchases? of (?:property|premises|plant|equipment|fixed assets|rental|software|intangible|"
    r"technology|land|buildings?|real estate|restaurant|stores?|vessels?|aircraft|"
    r"flight equipment|revenue equipment)|"
    r"additions? to (?:property|plant|equipment|fixed assets|software|"
    r"intangible|rental|long-lived)|"
    r"payments? (?:for|to acquire) (?:property|plant|equipment|software|intangible|capital)|"
    r"investments? in (?:property|plant|equipment|software|intangible)|"
    r"capitali[sz]ed (?:software|internal|development|computer|costs?)|internal[- ]use software|"
    r"software development costs|"
    r"acquisitions? of (?:property|plant|equipment|intangible|software|licen[sc]es?|spectrum)|"
    r"intangible|\bindependent power\b|capital investments?|"
    r"construction (?:expenditures|costs|work)|"
    r"utility plant|\b(?:property|plant|equipment)\b[\w ,]{0,30}\bexpenditures\b|"
    r"plant additions|property additions|nuclear fuel|purchases? of (?:generating|generation)|"
    r"additions to (?:oil|gas|mineral|proved|unproved)",
    re.I,
)
_MIXED_LINE_RE = re.compile(r"\binvestments?\b|other assets|\band other\b|\bother\b", re.I)
_CAPEX_EXCLUDE_RE = re.compile(
    r"proceeds|\bsales? of\b|disposals?|dispositions?|\bbusiness(?:es)?\b|net of cash acquired|"
    r"securities|marketable|short-term investments|equity method|affiliates?|joint ventures?|"
    r"notes? receivable|loans? (?:to|receivable|made)|restricted cash|insurance|collections?",
    re.I,
)
_SBC_LABEL_RE = re.compile(r"(?:stock|share|equity)[- ]based compensation|stock compensation", re.I)


@dataclass(frozen=True)
class FlowLine:
    """Single cash-flow line rolled forward to trailing twelve months."""

    label: str
    concept: str
    fy: float | None
    ytd: float | None
    prior_ytd: float | None
    ttm: float | None
    is_mixed_capex: bool = False
    note: str = ""


@dataclass(frozen=True)
class AnnualCashFlow:
    """Historical annual CFO, total cash capex, and SBC from a 10-K cash-flow table."""

    fy_end: str
    cfo: float
    capex: float
    sbc: float | None = None


@dataclass(frozen=True)
class CashFlowResult:
    """Immutable audit result of TTM CFO, all cash capex, SBC, and TTM FCF extraction."""

    fcf: float | None
    cfo: FlowLine | None
    capex_total: float | None
    capex_lines: tuple[FlowLine, ...]
    sbc: FlowLine | None
    window: TTMWindow
    source: str
    urls: tuple[str, ...] = ()
    blockers: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    annual: tuple[AnnualCashFlow, ...] = ()


def is_capex_row(concept: str, label: str) -> bool:
    """Return True for investing rows representing cash capital spending (never asset sales)."""
    if concept in CORE_CAPEX_CONCEPTS:
        return True
    if concept.startswith(("Proceeds", "PaymentsToAcquireBusinesses")):
        return False
    if _CAPEX_EXCLUDE_RE.search(label):
        return False
    return concept in CAPEX_CONCEPT_SET or bool(_CAPEX_LABEL_RE.search(label))


def is_mixed_capex_row(concept: str, label: str) -> bool:
    """Return True when a non-core capex row bundles other investing items in its label."""
    return concept not in CORE_CAPEX_CONCEPTS and bool(_MIXED_LINE_RE.search(label))


def is_sbc_row(concept: str, label: str) -> bool:
    """Return True for operating-section stock-based compensation add-back rows."""
    return concept in SBC_CONCEPTS or bool(_SBC_LABEL_RE.search(label))


def cash_outflow(value: float | None, *, by_concept: bool) -> float | None:
    """Convert a cash-flow cell to positive cash outflow without netting inflows."""
    if value is None:
        return None
    if by_concept:
        return abs(value)
    return -value if value < 0 else 0.0


def roll_ttm(
    fy: float | None,
    ytd: float | None,
    prior_ytd: float | None,
    *,
    has_tenq: bool,
    conservative: bool,
) -> tuple[float | None, str]:
    """Roll FY, current YTD, and prior YTD into a TTM figure with provenance note."""
    if not has_tenq:
        return fy, ""
    if fy is not None and ytd is not None and prior_ytd is not None:
        return fy + ytd - prior_ytd, ""
    if not conservative:
        return None, "incomplete TTM pieces"
    if fy is None and ytd is not None:
        return ytd, "not in 10-K; current YTD counted in full"
    if fy is not None and ytd is None:
        return fy, "not in latest 10-Q; full fiscal-year amount kept"
    if fy is not None and ytd is not None and prior_ytd is None:
        return fy + ytd, "prior-year YTD missing; nothing subtracted"
    return None, "missing"


def compute_fcf(
    cfo: FlowLine | None, capex_lines: Sequence[FlowLine]
) -> tuple[float | None, float | None]:
    """Return (capex_total, ttm_fcf) from resolved CFO and capital-spending lines."""
    vals = [ln.ttm for ln in capex_lines if ln.ttm is not None]
    capex_total = sum(vals) if vals else None
    if cfo is None or cfo.ttm is None or capex_total is None:
        return capex_total, None
    return capex_total, cfo.ttm - capex_total


def cashflow_sections(stmt: Statement) -> tuple[Row | None, list[Row], list[Row]]:
    """Split consolidated cash-flow rows into (cfo_row, operating_rows, investing_rows)."""
    rows = [r for r in stmt.rows if not r.segments]
    cfo_idx: int | None = None
    for idx, row in enumerate(rows):
        if row.concept in CFO_CONCEPTS and any(v is not None for v in row.values):
            cfo_idx = idx
            if row.concept == CFO_CONCEPTS[0]:
                break
    if cfo_idx is None:
        return None, [], []
    inv_idx = _first_section_total(rows, cfo_idx + 1, "NetCashProvidedByUsedInInvestingActivities")
    fin_idx = _first_section_total(rows, cfo_idx + 1, "NetCashProvidedByUsedInFinancingActivities")
    if inv_idx is None:
        end = fin_idx if fin_idx is not None else len(rows)
        return rows[cfo_idx], rows[:cfo_idx], rows[cfo_idx + 1 : end]
    # Some filers present financing activities before investing activities.
    start = max(i for i in (cfo_idx, fin_idx) if i is not None and i < inv_idx) + 1
    return rows[cfo_idx], rows[:cfo_idx], rows[start:inv_idx]


def _first_section_total(rows: Sequence[Row], start: int, prefix: str) -> int | None:
    """Return index of the first populated row whose concept starts with prefix."""
    for idx in range(start, len(rows)):
        if rows[idx].concept.startswith(prefix) and any(v is not None for v in rows[idx].values):
            return idx
    return None


def entity_capex_rows(stmt: Statement) -> list[Row]:
    """Return entity-level capex rows when capex is reported only on ConsolidatedEntitiesAxis."""
    rows = [
        r
        for r in stmt.rows
        if r.segments
        and r.segments[0].axis.endswith("ConsolidatedEntitiesAxis")
        and r.concept in CORE_CAPEX_CONCEPTS
        and any(v is not None for v in r.values)
    ]
    if not any("ExcludingVariableInterestEntities" in r.segments[0].member for r in rows):
        return []
    return rows


def keyed_rows(rows: Sequence[Row]) -> dict[str, Row]:
    """Key rows deterministically across 10-K and 10-Q filings, disambiguating repeats."""
    out: dict[str, Row] = {}
    for row in rows:
        base = row.qname if row.is_standard else f"{row.qname}|{row.label.lower()}"
        if row.segments:
            base = f"{base}@{row.segments[0].member}"
        key, suffix = base, 2
        while key in out:
            key = f"{base}#{suffix}"
            suffix += 1
        out[key] = row
    return out
