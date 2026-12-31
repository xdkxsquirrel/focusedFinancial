"""Immutable domain dataclasses and finite state enums shared across engine and UI."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class CompanyKind(StrEnum):
    """Company scope determining which financial-strength gate and valuation model apply."""

    ORDINARY = "ordinary"
    REIT = "reit"
    REIT_MORTGAGE = "reit_mortgage"
    BANK = "bank"
    INSURER = "insurer"
    FINANCIAL = "financial"


class GateStatus(StrEnum):
    """Mandatory eligibility gate outcome."""

    PASS = "PASS"
    FAIL = "FAIL"
    UNVERIFIED = "UNVERIFIED"


class DecisionCode(StrEnum):
    """Final screening verdict ordered by strict decision precedence."""

    CANDIDATE = "CANDIDATE"
    WATCH_LIST = "WATCH_LIST"
    DO_NOT_INVEST_YET = "DO_NOT_INVEST_YET"
    DO_NOT_INVEST = "DO_NOT_INVEST"


class ManualSection(StrEnum):
    """Valid section keys for filing-pinned manual input overrides."""

    FINANCIAL = "financial"
    REIT = "reit"
    BANK = "bank"
    GOVERNANCE = "governance"
    VALUATION = "valuation"


class TrendDirection(StrEnum):
    """Qualitative review trajectory for a rated business or management dimension."""

    UP = "up"
    FLAT = "flat"
    DOWN = "down"


class ConvictionLevel(StrEnum):
    """Overall qualitative conviction recorded on a dated judgment review."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass(frozen=True)
class MosPolicy:
    """Pre-committed Margin-of-Safety discount policy chosen before price comparison."""

    key: str
    label: str
    method: str
    discount: float


@dataclass(frozen=True)
class FilingRef:
    """Reference to a specific SEC EDGAR filing accession and document URL."""

    form: str
    accession: str
    filing_date: str | None = None
    report_date: str | None = None
    url: str = ""


@dataclass(frozen=True)
class GateResult:
    """Immutable audit result of either the financial-strength or governance gate."""

    gate: str
    kind: CompanyKind
    status: GateStatus
    headline: str
    ratio: float | None = None
    limit: float | None = None
    blockers: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    not_automated: tuple[str, ...] = ()
    manual_applied: bool = False
    manual_stale: bool = False


@dataclass(frozen=True)
class DecisionOutcome:
    """Final gate-first decision verdict, reasons, next steps, and conditional buy limit."""

    code: DecisionCode
    label: str
    tone: str
    reasons: tuple[str, ...] = ()
    next_steps: tuple[str, ...] = ()
    eligible: bool = False
    buy_limit: float | None = None
    conditional_mos_price: float | None = None
    financial_status: GateStatus = GateStatus.UNVERIFIED
    governance_status: GateStatus = GateStatus.UNVERIFIED


@dataclass(frozen=True)
class AnalysisSummary:
    """Compact summary record persisted for ranking tables and decision-log transitions."""

    ticker: str
    cik: int | None
    name: str
    analyzed_at: str
    decision_code: DecisionCode
    financial_status: GateStatus
    governance_status: GateStatus
    debt_to_fcf: float | None = None
    price: float | None = None
    base_value: float | None = None
    mos_price: float | None = None
    policy: str = ""
    basis: str = ""


@dataclass(frozen=True)
class ManualEntry:
    """Dated manual reconciliation or determination pinned to a filing basis."""

    ticker: str
    section: ManualSection
    entered_at: str
    basis: str
    data: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class JudgmentRecord:
    """Append-only qualitative judgment review stored for a company."""

    id: int
    ticker: str
    reviewed_at: str
    basis: str
    data: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class IndexMemberRecord:
    """Constituent record for S&P 500 or Dividend ETF membership tables."""

    index_name: str
    ticker: str
    name: str = ""
    sector: str = ""
    sub_industry: str = ""
    cik: str = ""
    date_added: str = ""
    weight: float | None = None
    source: str = ""
    fetched_at: str = ""
