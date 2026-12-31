"""Unit tests for domain exceptions, finite enums, and immutable dataclasses."""

from __future__ import annotations

import dataclasses
from dataclasses import FrozenInstanceError

import pytest

from focused_financial.engine.errors import (
    AnalysisError,
    FocusedFinancialError,
    SecClientError,
    StorageError,
    ValidationError,
    ValuationError,
)
from focused_financial.engine.models import (
    AnalysisSummary,
    CompanyKind,
    ConvictionLevel,
    DecisionCode,
    DecisionOutcome,
    FilingRef,
    GateResult,
    GateStatus,
    IndexMemberRecord,
    JudgmentRecord,
    ManualEntry,
    ManualSection,
    MosPolicy,
    TrendDirection,
)
from focused_financial.engine.util import json_safe


def test_exception_hierarchy() -> None:
    """Verify all narrow domain exceptions inherit from FocusedFinancialError."""
    subclasses = (
        SecClientError,
        AnalysisError,
        ValuationError,
        ValidationError,
        StorageError,
    )
    assert issubclass(FocusedFinancialError, Exception)
    for exc_type in subclasses:
        assert issubclass(exc_type, FocusedFinancialError)
        err = exc_type("boom")
        assert isinstance(err, FocusedFinancialError)
        assert str(err) == "boom"


def test_enum_string_values() -> None:
    """Verify every domain StrEnum carries its exact canonical wire value."""
    assert [m.value for m in CompanyKind] == [
        "ordinary",
        "reit",
        "reit_mortgage",
        "bank",
        "insurer",
        "financial",
    ]
    assert [m.value for m in GateStatus] == ["PASS", "FAIL", "UNVERIFIED"]
    assert [m.value for m in DecisionCode] == [
        "CANDIDATE",
        "WATCH_LIST",
        "DO_NOT_INVEST_YET",
        "DO_NOT_INVEST",
    ]
    assert [m.value for m in ManualSection] == [
        "financial",
        "reit",
        "bank",
        "governance",
        "valuation",
    ]
    assert [m.value for m in TrendDirection] == ["up", "flat", "down"]
    assert [m.value for m in ConvictionLevel] == ["high", "medium", "low"]


def test_dataclasses_are_frozen_and_use_immutable_tuple_defaults() -> None:
    """Verify frozen dataclasses block attribute mutation and default to tuples."""
    policy = MosPolicy(key="dcf_40", label="DCF - 40%", method="dcf", discount=0.40)
    filing = FilingRef(form="10-K", accession="0000320193-26-000001")
    gate = GateResult(
        gate="financial",
        kind=CompanyKind.ORDINARY,
        status=GateStatus.PASS,
        headline="Debt / TTM FCF = 1.25x",
        ratio=1.25,
        limit=4.0,
    )
    outcome = DecisionOutcome(
        code=DecisionCode.CANDIDATE,
        label="CANDIDATE",
        tone="pass",
        eligible=True,
        buy_limit=120.50,
        conditional_mos_price=120.50,
        financial_status=GateStatus.PASS,
        governance_status=GateStatus.PASS,
    )

    assert gate.blockers == ()
    assert isinstance(gate.blockers, tuple)
    assert isinstance(gate.warnings, tuple)
    assert isinstance(gate.notes, tuple)
    assert isinstance(gate.not_automated, tuple)
    assert isinstance(outcome.reasons, tuple)
    assert isinstance(outcome.next_steps, tuple)

    with pytest.raises(FrozenInstanceError):
        policy.discount = 0.25  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        filing.form = "10-Q"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        gate.status = GateStatus.FAIL  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        outcome.eligible = False  # type: ignore[misc]


def test_summary_manual_judgment_and_member_serialization() -> None:
    """Verify remaining domain records support asdict and json_safe cleanly."""
    summary = AnalysisSummary(
        ticker="AAPL",
        cik=320193,
        name="Apple Inc.",
        analyzed_at="2026-10-20T12:00:00+00:00",
        decision_code=DecisionCode.WATCH_LIST,
        financial_status=GateStatus.PASS,
        governance_status=GateStatus.PASS,
        debt_to_fcf=1.1,
        price=220.0,
        base_value=200.0,
        mos_price=120.0,
        policy="dcf_40",
        basis="0000320193-26-000001",
    )
    manual = ManualEntry(
        ticker="AAPL",
        section=ManualSection.FINANCIAL,
        entered_at="2026-10-20T12:00:00+00:00",
        basis="0000320193-26-000001",
        data={"note": "Confirmed from Note 9"},
    )
    judgment = JudgmentRecord(
        id=1,
        ticker="AAPL",
        reviewed_at="2026-10-20T12:00:00+00:00",
        basis="0000320193-26-000001",
        data={"conviction": ConvictionLevel.HIGH, "trend": TrendDirection.UP},
    )
    member = IndexMemberRecord(index_name="SP500", ticker="AAPL", name="Apple Inc.", weight=0.07)

    with pytest.raises(FrozenInstanceError):
        summary.ticker = "MSFT"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        member.weight = 0.08  # type: ignore[misc]

    assert dataclasses.asdict(summary)["decision_code"] == "WATCH_LIST"
    assert json_safe(manual)["section"] == "financial"
    assert json_safe(judgment)["data"] == {"conviction": "high", "trend": "up"}
    assert json_safe(member)["ticker"] == "AAPL"
