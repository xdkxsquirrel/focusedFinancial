"""Unit tests for qualitative judgment validation, score-1 override, and direction metrics."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from focused_financial.engine.errors import ValidationError
from focused_financial.engine.judgment import (
    clean_review,
    direction_indicators,
    effective_decision,
    has_failing_rating,
    one_dollar_test,
    review_due,
    summarize_reviews,
)
from focused_financial.engine.models import DecisionCode


def test_clean_review_validates_payload_and_raises_validation_error() -> None:
    """Verify clean_review normalizes valid input and rejects bad scores, dates, or empty forms."""
    cleaned = clean_review(
        {
            "ratings": {
                "meaning": {"score": "4", "trend": "up", "note": "Clear toll-bridge model."},
                "moat": {"score": 5, "trend": "flat", "note": "High switching costs."},
            },
            "conviction": "high",
            "thesis": "Compounds owner earnings steadily.",
            "triggers": [{"text": "Gross margin falls below 60%", "hit": False}],
            "next_review": "2026-09-30",
            "ceo": "Jane Doe",
        }
    )
    assert cleaned["ratings"]["meaning"]["score"] == 4
    assert cleaned["next_review"] == "2026-09-30"
    assert cleaned["triggers"] == [{"text": "Gross margin falls below 60%", "hit": False}]

    with pytest.raises(ValidationError):
        clean_review({"ratings": {"meaning": {"score": 6}}})
    with pytest.raises(ValidationError):
        clean_review({"ratings": {"meaning": {"score": True}}})
    with pytest.raises(ValidationError):
        clean_review({"ratings": {"meaning": {"trend": "sideways"}}})
    with pytest.raises(ValidationError):
        clean_review({"thesis": "ok", "next_review": "not-a-date"})
    with pytest.raises(ValidationError):
        clean_review({})


def test_score_one_overrides_effective_decision_to_do_not_invest() -> None:
    """Verify any 1/5 qualitative rating overrides CANDIDATE/WATCH_LIST to DO_NOT_INVEST."""
    passing_rev = {"ratings": {"meaning": {"score": 4}, "moat": {"score": 3}}}
    failing_rev = {"ratings": {"meaning": {"score": 4}, "moat": {"score": 1}}}

    assert has_failing_rating(passing_rev) is False
    assert effective_decision(DecisionCode.CANDIDATE, passing_rev) is DecisionCode.CANDIDATE

    assert has_failing_rating(failing_rev) is True
    assert effective_decision(DecisionCode.CANDIDATE, failing_rev) is DecisionCode.DO_NOT_INVEST
    assert (
        effective_decision(DecisionCode.WATCH_LIST, {"data": failing_rev})
        is DecisionCode.DO_NOT_INVEST
    )


def test_review_due_detects_all_four_trigger_conditions() -> None:
    """Verify review_due fires on scheduled date, newer filing basis, 8-K event, and hit trigger."""
    today = date(2026, 6, 1)
    base_review: dict[str, Any] = {
        "id": 1,
        "reviewed_at": "2026-03-01T12:00:00Z",
        "basis": "10K-2026|PROXY-2026",
        "data": {
            "ratings": {"meaning": {"score": 4}, "mgmt_candor": {"score": 4}},
            "triggers": [{"text": "CFO departs abruptly", "hit": False}],
            "next_review": "2026-12-01",
        },
    }
    due_none, reasons_none = review_due(
        base_review, current_basis="10K-2026|PROXY-2026", events=[], today=today
    )
    assert due_none is False and reasons_none == []

    # 1. Next review date arrived, 2. newer filing basis, 3. CFO 8-K after review, 4. trigger hit.
    triggered = {
        **base_review,
        "data": {
            **base_review["data"],
            "next_review": "2026-05-15",
            "triggers": [{"text": "CFO departs abruptly", "hit": True}],
        },
    }
    events = [
        {"date": "2026-04-10", "tags": ["CFO"]},
        {"date": "2026-02-01", "tags": ["CEO"]},  # before review -> ignored
    ]
    due, reasons = review_due(
        triggered, current_basis="10Q-2026Q1|PROXY-2026", events=events, today=today
    )
    assert due is True
    assert len(reasons) == 4
    assert any("2026-05-15" in r for r in reasons)
    assert any("newer 10-K" in r for r in reasons)
    assert any("CFO" in r for r in reasons)
    assert any("trigger hit" in r.lower() for r in reasons)

    summary = summarize_reviews(
        [triggered], current_basis="10Q-2026Q1|PROXY-2026", events=events, today=today
    )
    assert summary["reviewed"] is True and summary["due"] is True
    assert summary["average"] == pytest.approx(4.0)


def test_direction_indicators_and_one_dollar_test() -> None:
    """Verify objective direction indicators and Buffett one-dollar retained-earnings test."""
    annual = [
        {
            "fiscal_year": 2025,
            "revenue": 1600.0,
            "operating_income": 400.0,
            "gross_profit": 960.0,
            "free_cashflow": 320.0,
            "net_income": 300.0,
            "dividends_paid": 50.0,
            "buybacks": 50.0,
            "diluted_shares": 90.0,
            "total_debt": 200.0,
            "goodwill": 100.0,
            "total_assets": 2000.0,
        },
        {
            "fiscal_year": 2024,
            "revenue": 1400.0,
            "operating_income": 280.0,
            "gross_profit": 770.0,
            "free_cashflow": 210.0,
            "net_income": 250.0,
            "dividends_paid": 50.0,
            "buybacks": 50.0,
            "diluted_shares": 95.0,
            "total_debt": 220.0,
            "goodwill": 100.0,
            "total_assets": 1900.0,
        },
        {
            "fiscal_year": 2023,
            "revenue": 1250.0,
            "operating_income": 250.0,
            "gross_profit": 680.0,
            "free_cashflow": 180.0,
            "net_income": 200.0,
            "dividends_paid": 50.0,
            "buybacks": 50.0,
            "diluted_shares": 98.0,
            "total_debt": 240.0,
            "goodwill": 100.0,
            "total_assets": 1800.0,
        },
        {
            "fiscal_year": 2022,
            "revenue": 1100.0,
            "operating_income": 220.0,
            "gross_profit": 600.0,
            "free_cashflow": 160.0,
            "net_income": 180.0,
            "dividends_paid": 40.0,
            "buybacks": 40.0,
            "diluted_shares": 100.0,
            "total_debt": 250.0,
            "goodwill": 100.0,
            "total_assets": 1700.0,
        },
    ]
    analysis = {
        "annual": annual,
        "roic": [{"roic": 0.25}, {"roic": 0.18}, {"roic": 0.17}],
        "ttm": {
            "revenue_ytd": 900.0,
            "revenue_prior_ytd": 750.0,
            "operating_income_ytd": 225.0,
            "operating_income_prior_ytd": 150.0,
        },
    }
    inds = {i["key"]: i for i in direction_indicators(analysis)}
    assert inds["op_margin"]["trend"] == "up" and inds["op_margin"]["good"] is True
    assert inds["roic"]["trend"] == "up" and inds["roic"]["good"] is True
    assert inds["shares"]["trend"] == "down" and inds["shares"]["good"] is True
    assert inds["debt"]["trend"] == "down" and inds["debt"]["good"] is True

    # Retained across 4 rows = (300+250+200+180) - (100+100+100+80) = 930 - 380 = 550.
    # Market cap grew from 3000 -> 4100 (+1100) -> $2.00 per $1 retained -> passes=True.
    odt = one_dollar_test(annual, 3000.0, 4100.0)
    assert odt["applies"] is True
    assert odt["per_dollar"] == pytest.approx(2.0)
    assert odt["passes"] is True

    # Payouts > earnings -> applies=False.
    no_ret = one_dollar_test(
        [{"net_income": 50.0, "dividends_paid": 40.0, "buybacks": 30.0}], 1000.0, 1200.0
    )
    assert no_ret["applies"] is False and no_ret["per_dollar"] is None
