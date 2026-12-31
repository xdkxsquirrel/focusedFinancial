"""Unit tests for ScreeningStore and unified Store persistence facade."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from focused_financial.engine import Store
from focused_financial.engine.errors import StorageError
from focused_financial.engine.models import DecisionCode, GateStatus
from focused_financial.engine.screening_store import DividendListWrite


def test_index_members_replace_and_info_summary(tmp_path: Path) -> None:
    """Verify index constituent replacement, ordering, data unpacking, and summary info."""
    store = Store(tmp_path / "valuation.db")
    assert store.screening.index_info("SP500") is None

    initial: list[dict[str, Any]] = [
        {"ticker": "MSFT", "name": "Microsoft", "sector": "IT", "weight": 0.07},
        {
            "ticker": "AAPL",
            "name": "Apple",
            "sector": "IT",
            "data": {"funds": ["SCHD", "VIG"]},
        },
    ]
    store.screening.replace_index_members("SP500", initial, source="wikipedia")

    members = store.screening.index_members("SP500")
    assert [m["ticker"] for m in members] == ["AAPL", "MSFT"]
    assert members[0]["data"] == {"funds": ["SCHD", "VIG"]}
    assert members[1]["data"] == {}

    info = store.screening.index_info("SP500")
    assert info is not None
    assert info["count"] == 2
    assert info["source"] == "wikipedia"

    # Replacing wipes stale members for that index only.
    store.screening.replace_index_members("SP500", [{"ticker": "NVDA"}], source="spy")
    assert [m["ticker"] for m in store.screening.index_members("SP500")] == ["NVDA"]


def test_dividends_merge_replace_and_atomic_bundle_rollback(tmp_path: Path) -> None:
    """Verify merge vs. replace dividend writes and all-or-nothing save_dividend_list."""
    store = Store(tmp_path / "valuation.db")
    store.screening.save_dividends({"JNJ": {"annual": 4.96}, "PG": {"annual": 4.02}})
    store.screening.save_dividends({"KO": {"annual": 1.94}}, replace=False)
    assert set(store.screening.dividends()) == {"JNJ", "PG", "KO"}

    store.screening.save_dividends({"PEP": {"annual": 5.42}}, replace=True)
    assert store.screening.dividends() == {"PEP": {"annual": 5.42}}

    # Atomic bundle succeeds and populates members, dividends, and filing_cache metadata.
    bundle = DividendListWrite(
        index_name="DIVIDEND_ETFS",
        members=[{"ticker": "SCHW", "name": "Schwab"}],
        source="nport",
        records={"SCHW": {"annual": 1.0}},
        info_key="dividend_list_info",
        info={"matched": 1, "unmatched": 0},
    )
    store.screening.save_dividend_list(bundle)
    assert [m["ticker"] for m in store.screening.index_members("DIVIDEND_ETFS")] == ["SCHW"]
    assert store.screening.dividends() == {"SCHW": {"annual": 1.0}}
    assert store.analyses.get_filing_cache("dividend_list_info") == {"matched": 1, "unmatched": 0}

    # Fail on the final filing_cache write via a trigger to verify full 3-table rollback.
    broken_bundle = DividendListWrite(
        index_name="DIVIDEND_ETFS",
        members=[{"ticker": "BAD_TX"}],
        source="nport",
        records={"BAD_TX": {"annual": 2.0}},
        info_key="dividend_list_info",
        info={"matched": 999},
    )
    with store.db.connection() as conn:
        conn.execute(
            "CREATE TRIGGER fail_cache_write BEFORE INSERT ON filing_cache "
            "BEGIN SELECT RAISE(ABORT, 'simulated failure'); END;"
        )
    with pytest.raises(StorageError):
        store.screening.save_dividend_list(broken_bundle)
    with store.db.connection() as conn:
        conn.execute("DROP TRIGGER fail_cache_write")

    # Prior committed state remains intact across all three tables.
    assert [m["ticker"] for m in store.screening.index_members("DIVIDEND_ETFS")] == ["SCHW"]
    assert store.screening.dividends() == {"SCHW": {"annual": 1.0}}
    assert store.analyses.get_filing_cache("dividend_list_info") == {"matched": 1, "unmatched": 0}


def test_append_only_judgments_top_two_and_delete(tmp_path: Path) -> None:
    """Verify append-only judgment ordering, top-2 latest windowing, and deletion."""
    store = Store(tmp_path / "valuation.db")
    id1 = store.screening.add_judgment("AAPL", {"thesis": "v1"}, basis="b1")
    id2 = store.screening.add_judgment("AAPL", {"thesis": "v2"}, basis="b2")
    id3 = store.screening.add_judgment("AAPL", {"thesis": "v3"}, basis="b3")
    msft_id = store.screening.add_judgment("MSFT", {"thesis": "cloud"}, basis="m1")

    aapl_reviews = store.screening.judgments("AAPL")
    assert [r["id"] for r in aapl_reviews] == [id3, id2, id1]
    assert aapl_reviews[0]["data"] == {"thesis": "v3"}

    latest = store.screening.latest_judgments()
    assert [r["id"] for r in latest["AAPL"]] == [id3, id2]
    assert [r["id"] for r in latest["MSFT"]] == [msft_id]

    assert store.screening.delete_judgment("AAPL", id2) is True
    assert store.screening.delete_judgment("AAPL", id2) is False
    assert [r["id"] for r in store.screening.judgments("AAPL")] == [id3, id1]


def test_unified_store_facade_shares_single_database(tmp_path: Path) -> None:
    """Verify Store composes db, analyses, and screening over one SQLite file."""
    store = Store(tmp_path / "valuation.db")
    store.analyses.save_analysis(
        {"ticker": "V", "ok": True},
        {
            "ticker": "V",
            "cik": 1403161,
            "name": "Visa Inc.",
            "analyzed_at": "2026-10-20T00:00:00+00:00",
            "decision_code": DecisionCode.WATCH_LIST,
            "financial_status": GateStatus.PASS,
            "governance_status": GateStatus.UNVERIFIED,
        },
    )
    store.screening.add_judgment("V", {"thesis": "network toll bridge"}, basis="v-10k")

    assert store.analyses.get_analysis("V") == {"ticker": "V", "ok": True}
    assert len(store.screening.judgments("V")) == 1
