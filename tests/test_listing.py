"""Offline unit tests for unified ranked listing, enrichment, and offline rescoring."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from focused_financial.engine.analysis_serialize import summarize_analysis
from focused_financial.engine.dividend_universe import INDEX_NAME as DIVIDEND_INDEX
from focused_financial.engine.index_members import INDEX_NAME as SP500_INDEX
from focused_financial.engine.listing import (
    JUDGMENT_FAIL_DECISION,
    JUDGMENT_FAIL_LABEL,
    JUDGMENT_FAIL_TIER,
    JUDGMENT_FAIL_TONE,
    list_ranked_analyses,
    management_cache_key,
    rescore_stored,
)
from focused_financial.engine.ranking import SCORE_VERSION, tier_of
from focused_financial.engine.screening_store import Store

TODAY = date(2026, 12, 31)


def _sample_result(
    ticker: str,
    decision_code: str,
    *,
    score_version: int = SCORE_VERSION,
    sic: str = "7372",
    discount: float = 0.45,
) -> dict[str, Any]:
    """Build a minimal valid persisted analysis result suitable for score_analysis & summarize."""
    price = 100.0
    tier = tier_of(decision_code)
    tone = {"CANDIDATE": "pass", "WATCH_LIST": "warn"}.get(decision_code, "fail")
    return {
        "ticker": ticker,
        "cik": 1000,
        "name": f"{ticker} Corp",
        "analyzed_at": "2026-12-30T10:00:00+00:00",
        "engine_version": "0.1.0:test",
        "profile": {"sic": sic, "sic_description": "Test Industry"},
        "classification": {"kind": "ordinary", "label": "Ordinary company"},
        "basis": {"financial": "acc-fin-1", "governance": "acc-gov-1"},
        "price": price,
        "financial_gate": {
            "status": "FAIL" if decision_code == "DO_NOT_INVEST" else "PASS",
            "headline": "Debt / FCF",
            "ratio": 6.0 if decision_code == "DO_NOT_INVEST" else 1.2,
            "debt": {"total": 100.0},
            "fcf": {"value": 100.0},
        },
        "governance_gate": {"status": "PASS", "headline": "Single class"},
        "decision": {"code": decision_code, "label": decision_code, "tone": tone},
        "annual": [],
        "ttm": {},
        "big_five": [],
        "roic": [{"year": 2025, "roic": 0.22}],
        "research": [],
        "valuation": {
            "model": "fcfe",
            "base_value": price / (1.0 - discount) if discount < 1.0 else price,
            "mos_price": price * 1.1 if decision_code == "CANDIDATE" else price * 0.8,
            "discount_to_base": discount,
            "cf0_computed": 8.0,
            "policy": "dcf_40",
            "shares_uncertain": False,
        },
        "ranking": {
            "version": score_version,
            "score": 88.0 if decision_code == "CANDIDATE" else 55.0,
            "tier": tier,
            "pillars": {"quality": {"points": 25.0}},
            "red_flags": [],
            "commodity": None,
            "missing": 0,
        },
    }


def _save(store: Store, result: dict[str, Any]) -> None:
    """Persist result and its serialized summary into store."""
    store.analyses.save_analysis(result, summarize_analysis(result))


def test_management_cache_key_and_rescore_stored_offline(tmp_path: Path) -> None:
    """rescore_stored updates outdated rows offline without appending decision-log rows."""
    assert management_cache_key("AAPL") == "MGMT:AAPL"
    assert management_cache_key("brk.b") == "MGMT:BRK-B"

    store = Store(tmp_path / "val.db")
    _save(store, _sample_result("OLD", "CANDIDATE", score_version=0))
    _save(store, _sample_result("CUR", "WATCH_LIST", score_version=SCORE_VERSION))
    log_old_before = len(store.analyses.history("OLD"))
    log_cur_before = len(store.analyses.history("CUR"))

    assert rescore_stored(store, only_outdated=True) == 1
    assert len(store.analyses.history("OLD")) == log_old_before
    assert len(store.analyses.history("CUR")) == log_cur_before
    saved_old = store.analyses.get_analysis("OLD")
    assert saved_old is not None
    assert saved_old["ranking"]["version"] == SCORE_VERSION

    # Re-running with only_outdated=True is now a no-op; only_outdated=False rescores all rows.
    assert rescore_stored(store, only_outdated=True) == 0
    assert rescore_stored(store, only_outdated=False) == 2
    assert len(store.analyses.history("OLD")) == log_old_before
    assert len(store.analyses.history("CUR")) == log_cur_before


def test_list_ranked_auto_rescores_enriches_sp500_dividends_and_filters(tmp_path: Path) -> None:
    """list_ranked_analyses auto-rescores, enriches sector/SP500/dividends, and filters indexes."""
    store = Store(tmp_path / "val.db")
    _save(store, _sample_result("AAPL", "CANDIDATE", score_version=0, sic="3571"))
    _save(store, _sample_result("PG", "WATCH_LIST", sic="2844", discount=0.10))
    _save(store, _sample_result("JUNK", "DO_NOT_INVEST", sic="1311", discount=-0.20))

    store.screening.replace_index_members(
        SP500_INDEX,
        [
            {
                "ticker": "AAPL",
                "name": "Apple Inc.",
                "sector": "Information Technology",
                "sub_industry": "Technology Hardware",
            },
            {
                "ticker": "JUNK",
                "name": "Junk Energy",
                "sector": "Energy",
                "sub_industry": "Oil & Gas",
            },
        ],
        source="Wikipedia",
    )
    store.screening.replace_index_members(
        DIVIDEND_INDEX,
        [
            {
                "ticker": "AAPL",
                "name": "Apple Inc.",
                "weight": 4.1,
                "data": {"funds": {"SCHD": {"weight": 4.1}}},
            },
            {
                "ticker": "PG",
                "name": "Procter & Gamble",
                "weight": 3.5,
                "data": {"funds": {"VIG": {"weight": 3.5}}},
            },
        ],
        source="SEC N-PORT",
    )
    store.screening.save_dividends(
        {
            "AAPL": {
                "price": 100.0,
                "price_date": "2026-12-30",
                "assessment": {"annual": 1.0, "basis": "latest payment \u00d7 4"},
            },
            "PG": {
                "price": 100.0,
                "price_date": "2026-12-30",
                "assessment": {"annual": 4.0, "basis": "latest payment \u00d7 4"},
            },
        }
    )

    ranked = list_ranked_analyses(store, today=TODAY)
    assert [row["ticker"] for row in ranked] == ["AAPL", "PG", "JUNK"]
    assert [row["rank"] for row in ranked] == [1, 2, 3]

    aapl, pg, junk = ranked
    assert aapl["score_version"] == SCORE_VERSION
    assert aapl["in_sp500"] is True
    assert aapl["sector"] == "Information Technology"
    assert aapl["sub_industry"] == "Technology Hardware"
    assert aapl["in_dividend"] is True
    assert aapl["dividend_weight"] == pytest.approx(4.1)
    assert aapl["dividend_funds"] == {"SCHD": {"weight": 4.1}}
    assert aapl["dividend_yield"] == pytest.approx(0.01)

    # PG is outside S&P 500 so sector falls back cleanly to SIC 2844 -> Consumer Staples.
    assert pg["in_sp500"] is False
    assert pg["sector"] == "Consumer Staples"
    assert pg["dividend_yield"] == pytest.approx(0.04)

    assert junk["in_sp500"] is True
    assert junk["in_dividend"] is False
    assert junk["dividend_yield"] is None
    assert junk["dividend_funds"] == {}

    # Index filtering narrows rows and re-assigns 1-based ranks.
    sp500_only = list_ranked_analyses(store, index_name=SP500_INDEX, today=TODAY)
    assert [(r["ticker"], r["rank"]) for r in sp500_only] == [("AAPL", 1), ("JUNK", 2)]
    div_only = list_ranked_analyses(store, index_name=DIVIDEND_INDEX, today=TODAY)
    assert [(r["ticker"], r["rank"]) for r in div_only] == [("AAPL", 1), ("PG", 2)]


def test_part_a_judgment_downgrade_and_cached_8k_review_due(tmp_path: Path) -> None:
    """Failing 1/5 judgment downgrades Candidate to Tier 4 and cached 8-K marks review due."""
    store = Store(tmp_path / "val.db")
    _save(store, _sample_result("STAR", "CANDIDATE", discount=0.50))
    _save(store, _sample_result("STEADY", "WATCH_LIST", discount=0.10))

    # STAR has a 1/5 failing moat rating -> Part A binding downgrade to Tier 4 DO_NOT_INVEST.
    store.screening.add_judgment(
        "STAR",
        {"ratings": {"moat": {"score": 1, "trend": "down", "note": "Moat eroded"}}},
        basis="acc-fin-1|acc-gov-1",
    )
    # STEADY has a passing review, plus a later CEO 8-K cached under MGMT:STEADY.
    store.screening.add_judgment(
        "STEADY",
        {"ratings": {"moat": {"score": 4, "trend": "flat", "note": "Solid"}}},
        basis="acc-fin-1|acc-gov-1",
    )
    store.analyses.set_filing_cache(
        management_cache_key("STEADY"),
        {
            "events": [
                {"date": "2027-06-15", "tags": ["CEO"], "summary": "CEO departed"},
            ]
        },
    )

    ranked = list_ranked_analyses(store, today=date(2027, 7, 1))
    # Tier 2 STEADY strictly outranks downgraded Tier 4 STAR despite STAR's higher score.
    assert [(r["ticker"], r["rank"], r["tier"]) for r in ranked] == [
        ("STEADY", 1, 2),
        ("STAR", 2, JUDGMENT_FAIL_TIER),
    ]

    steady, star = ranked
    assert "mechanical_decision" not in steady
    assert steady["judgment"]["reviewed"] is True
    assert steady["judgment"]["due"] is True
    assert any("CEO" in reason for reason in steady["judgment"]["due_reasons"])

    assert star["decision_code"] == JUDGMENT_FAIL_DECISION
    assert star["decision_label"] == JUDGMENT_FAIL_LABEL
    assert star["decision_tone"] == JUDGMENT_FAIL_TONE
    assert star["tier"] == JUDGMENT_FAIL_TIER
    assert star["mechanical_decision"]["code"] == "CANDIDATE"
    assert star["mechanical_decision"]["tier"] == 1
    assert star["judgment"]["failed"] == ["B2 Moat"]
