"""Unit tests for strict gate-first decision precedence and arithmetic thresholds."""

from __future__ import annotations

import pytest

from focused_financial.engine.decision import DECISION_LABELS, decide, what_would_change
from focused_financial.engine.models import CompanyKind, DecisionCode, GateResult, GateStatus


def _gate(
    gate: str,
    status: GateStatus,
    kind: CompanyKind = CompanyKind.ORDINARY,
    blockers: tuple[str, ...] = (),
) -> GateResult:
    """Build a minimal immutable GateResult fixture."""
    return GateResult(
        gate=gate, kind=kind, status=status, headline=f"{gate} {status.value}", blockers=blockers
    )


def test_fail_overrides_unverified_and_cheap_price() -> None:
    """Verify FAIL dominates UNVERIFIED and cheap prices (price << mos_price)."""
    assert DECISION_LABELS[DecisionCode.DO_NOT_INVEST][1] == "fail"
    assert DECISION_LABELS[DecisionCode.DO_NOT_INVEST_YET][1] == "warn"
    assert DECISION_LABELS[DecisionCode.WATCH_LIST][1] == "info"
    assert DECISION_LABELS[DecisionCode.CANDIDATE][1] == "pass"

    fin_fail = _gate("financial", GateStatus.FAIL)
    gov_unv = _gate("governance", GateStatus.UNVERIFIED, blockers=("Verify proxy.",))
    val = {"price": 10.0, "base_value": 200.0, "mos_price": 120.0, "policy_label": "DCF - 40%"}

    out = decide(fin_fail, gov_unv, val, debt_total=500_000_000.0, fcf_value=100_000_000.0)
    assert out.code is DecisionCode.DO_NOT_INVEST
    assert out.eligible is False
    assert out.buy_limit is None
    assert out.conditional_mos_price == pytest.approx(120.0)
    assert any("S3/S2" in s for s in out.next_steps)
    assert any("Arithmetic thresholds, not forecasts" in s for s in out.next_steps)

    # Governance FAIL also yields DO_NOT_INVEST with collapse guidance.
    gov_fail = _gate("governance", GateStatus.FAIL)
    out_gov = decide(_gate("financial", GateStatus.PASS), gov_fail, val)
    assert out_gov.code is DecisionCode.DO_NOT_INVEST
    assert out_gov.buy_limit is None
    assert any("collapse" in s.lower() for s in out_gov.next_steps)


def test_unverified_blocks_candidate_and_clears_buy_limit() -> None:
    """Verify any UNVERIFIED gate blocks CANDIDATE and sets buy_limit to None."""
    fin_pass = _gate("financial", GateStatus.PASS)
    gov_unv = _gate("governance", GateStatus.UNVERIFIED, blockers=("Missing 10-K cover.",))
    val = {"price": 50.0, "base_value": 200.0, "mos_price": 120.0}

    out = decide(fin_pass, gov_unv, val)
    assert out.code is DecisionCode.DO_NOT_INVEST_YET
    assert out.eligible is False
    assert out.buy_limit is None
    assert any("Missing 10-K cover." in s for s in out.next_steps)


def test_shares_uncertain_and_missing_valuation_stay_watch_list_without_buy_limit() -> None:
    """Verify shares_uncertain=True and missing valuation keep WATCH_LIST with buy_limit=None."""
    fin_pass = _gate("financial", GateStatus.PASS)
    gov_pass = _gate("governance", GateStatus.PASS)

    uncertain = decide(
        fin_pass,
        gov_pass,
        {"price": 50.0, "base_value": 200.0, "mos_price": 120.0, "shares_uncertain": True},
    )
    assert uncertain.code is DecisionCode.WATCH_LIST
    assert uncertain.eligible is True
    assert uncertain.buy_limit is None

    no_val = decide(fin_pass, gov_pass, {"price": 50.0, "base_value": None, "mos_price": None})
    assert no_val.code is DecisionCode.WATCH_LIST
    assert no_val.buy_limit is None

    no_price = decide(fin_pass, gov_pass, {"price": None, "base_value": 200.0, "mos_price": 120.0})
    assert no_price.code is DecisionCode.WATCH_LIST
    assert no_price.buy_limit == pytest.approx(120.0)


def test_exact_price_boundary_candidate_vs_watch_list() -> None:
    """Pin exact boundary: price == mos_price -> CANDIDATE; price > mos_price -> WATCH_LIST."""
    fin_pass = _gate("financial", GateStatus.PASS)
    gov_pass = _gate("governance", GateStatus.PASS)

    exact = decide(
        fin_pass,
        gov_pass,
        {"price": 120.0, "base_value": 200.0, "mos_price": 120.0, "policy_label": "DCF - 40%"},
    )
    assert exact.code is DecisionCode.CANDIDATE
    assert exact.eligible is True
    assert exact.buy_limit == pytest.approx(120.0)
    assert any("B1-B12" in s for s in exact.next_steps)

    above = decide(
        fin_pass,
        gov_pass,
        {"price": 120.01, "base_value": 200.0, "mos_price": 120.0, "policy_label": "DCF - 40%"},
    )
    assert above.code is DecisionCode.WATCH_LIST
    assert above.eligible is True
    assert above.buy_limit == pytest.approx(120.0)


def test_what_would_change_arithmetic_for_positive_and_nonpositive_fcf() -> None:
    """Verify what_would_change computes exact 4.0x debt/FCF thresholds and non-positive text."""
    fin_fail = _gate("financial", GateStatus.FAIL, CompanyKind.ORDINARY)

    # $500M debt / $100M FCF -> need >= $125M FCF (+25%) or <= $400M debt ($100M reduction).
    pos = what_would_change(fin_fail, 500_000_000.0, 100_000_000.0)
    assert pos is not None
    assert "$125.0M" in pos
    assert "+25%" in pos
    assert "$400.0M" in pos
    assert "$100.0M" in pos
    assert "Arithmetic thresholds, not forecasts" in pos

    # Zero or negative FCF must first turn positive.
    zero_msg = what_would_change(fin_fail, 0.0, 0.0)
    neg_msg = what_would_change(fin_fail, 100_000_000.0, -25_000_000.0)
    assert zero_msg is not None and "turn positive" in zero_msg
    assert neg_msg is not None and "turn positive" in neg_msg

    # Non-ordinary or non-failing gate returns None.
    assert what_would_change(_gate("financial", GateStatus.PASS), 100.0, 50.0) is None
    assert (
        what_would_change(_gate("financial", GateStatus.FAIL, CompanyKind.BANK), 100.0, 50.0)
        is None
    )
