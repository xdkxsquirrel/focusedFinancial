"""Unit tests for SQLite WAL schema manager and AnalysisStore repository."""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from focused_financial.engine.db import EXPECTED_TABLES, SqliteDatabase
from focused_financial.engine.errors import StorageError, ValidationError
from focused_financial.engine.models import DecisionCode, GateStatus, ManualSection
from focused_financial.engine.store import AnalysisStore


def _sample_summary(
    ticker: str = "MSFT",
    decision: DecisionCode = DecisionCode.WATCH_LIST,
    mos_price: float = 310.50,
    basis: str = "0000789019-26-000001",
) -> dict[str, Any]:
    """Build a minimal valid summary mapping for store tests."""
    return {
        "ticker": ticker,
        "cik": 789019,
        "name": f"{ticker} Corp",
        "analyzed_at": "2026-10-20T12:00:00+00:00",
        "decision_code": decision,
        "financial_status": GateStatus.PASS,
        "governance_status": GateStatus.PASS,
        "debt_to_fcf": 0.85,
        "price": 410.0,
        "base_value": 517.50,
        "mos_price": mos_price,
        "policy": "dcf_40",
        "basis": basis,
    }


def test_database_initializes_wal_and_all_seven_tables(tmp_path: Path) -> None:
    """Verify SqliteDatabase enables WAL mode and creates every schema table."""
    db_path = tmp_path / "nested" / "valuation.db"
    db = SqliteDatabase(db_path)

    with db.connection() as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        tables = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }

    assert str(mode).lower() == "wal"
    assert set(EXPECTED_TABLES).issubset(tables)


def test_database_rolls_back_on_error_and_wraps_sqlite_errors(tmp_path: Path) -> None:
    """Verify failed transactions roll back and sqlite3 errors become StorageError."""
    db = SqliteDatabase(tmp_path / "valuation.db")

    with pytest.raises(RuntimeError), db.connection() as conn:
        conn.execute(
            "INSERT INTO filing_cache (key, data_json, created_at) VALUES (?, ?, ?)",
            ("k1", '{"ok": true}', "2026-10-20T00:00:00+00:00"),
        )
        raise RuntimeError("abort transaction")

    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM filing_cache").fetchone()[0] == 0

    with pytest.raises(StorageError), db.connection() as conn:
        conn.execute("SELECT * FROM table_that_does_not_exist")


def test_save_analysis_upsert_change_only_log_and_json_safe(tmp_path: Path) -> None:
    """Verify upsert, NaN/date sanitization, and change-only decision logging."""
    store = AnalysisStore(SqliteDatabase(tmp_path / "valuation.db"))
    summary = _sample_summary()
    result = {"ticker": "MSFT", "as_of": date(2026, 10, 20), "broken_metric": math.nan}

    store.save_analysis(result, summary)
    store.save_analysis(result, summary)  # Identical state must not duplicate log.

    assert len(store.history("MSFT")) == 1
    loaded = store.get_analysis("MSFT")
    assert loaded == {"ticker": "MSFT", "as_of": "2026-10-20", "broken_metric": None}

    # Changing decision/MoS appends a second decision-log entry.
    updated_summary = _sample_summary(decision=DecisionCode.CANDIDATE, mos_price=420.00)
    store.save_analysis({"ticker": "MSFT", "score": 88}, updated_summary)

    history = store.history("MSFT")
    assert len(history) == 2
    assert history[0]["decision"] == "CANDIDATE"
    assert history[1]["decision"] == "WATCH_LIST"


def test_list_iter_update_scores_and_delete(tmp_path: Path) -> None:
    """Verify listing, streaming, non-logging score rewrites, and deletion."""
    store = AnalysisStore(SqliteDatabase(tmp_path / "valuation.db"))
    store.save_analysis({"v": 1}, _sample_summary(ticker="MSFT"))
    store.save_analysis({"v": 2}, _sample_summary(ticker="AAPL"))

    summaries = store.list_summaries()
    assert [s["ticker"] for s in summaries] == ["AAPL", "MSFT"]
    assert [t for t, _ in store.iter_results()] == ["AAPL", "MSFT"]

    store.update_scores("AAPL", {"v": 2, "score": 91}, _sample_summary(ticker="AAPL"))
    assert store.get_analysis("AAPL") == {"v": 2, "score": 91}
    assert len(store.history("AAPL")) == 1

    store.delete_analysis("AAPL")
    assert store.get_analysis("AAPL") is None
    assert [s["ticker"] for s in store.list_summaries()] == ["MSFT"]


def test_manual_inputs_validation_roundtrip_and_clear(tmp_path: Path) -> None:
    """Verify filing-pinned manual inputs strip reserved keys and reject bad sections."""
    store = AnalysisStore(SqliteDatabase(tmp_path / "valuation.db"))

    store.set_manual(
        "NKE",
        ManualSection.FINANCIAL,
        {"debt_override": 12.5e9, "note": "Note 8", "entered_at": "fake", "basis": "fake"},
        basis="0000320187-26-000010",
    )
    manual = store.get_manual("NKE")
    assert "financial" in manual
    assert manual["financial"]["debt_override"] == 12.5e9
    assert manual["financial"]["note"] == "Note 8"
    assert manual["financial"]["basis"] == "0000320187-26-000010"
    assert manual["financial"]["entered_at"] != "fake"

    store.clear_manual("NKE", "financial")
    assert store.get_manual("NKE") == {}

    with pytest.raises(ValidationError):
        store.set_manual("NKE", "invalid_section", {"note": "x"}, basis="b1")
    with pytest.raises(ValidationError):
        store.clear_manual("NKE", "invalid_section")


def test_filing_cache_roundtrip(tmp_path: Path) -> None:
    """Verify extracted filing data stores, overwrites, and retrieves cleanly."""
    store = AnalysisStore(SqliteDatabase(tmp_path / "valuation.db"))
    assert store.get_filing_cache("10-K:acc1:v1") is None

    store.set_filing_cache("10-K:acc1:v1", {"read": True, "classes": 1})
    assert store.get_filing_cache("10-K:acc1:v1") == {"read": True, "classes": 1}

    store.set_filing_cache("10-K:acc1:v1", {"read": True, "classes": 2})
    assert store.get_filing_cache("10-K:acc1:v1") == {"read": True, "classes": 2}
