"""Core SQLite repository for company analyses, decision logs, manual inputs, and filing cache."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Mapping
from typing import Any

from focused_financial.engine.db import SqliteDatabase
from focused_financial.engine.errors import StorageError, ValidationError
from focused_financial.engine.models import ManualSection
from focused_financial.engine.util import json_safe, utcnow_iso

# Default maximum rows returned by AnalysisStore.history().
DEFAULT_HISTORY_LIMIT: int = 50
# Reserved metadata keys stored in dedicated columns rather than manual data_json.
_RESERVED_MANUAL_KEYS: frozenset[str] = frozenset({"entered_at", "basis"})

_UPSERT_ANALYSIS_SQL = """
INSERT INTO analyses (
    ticker, cik, name, analyzed_at, decision, financial_status,
    governance_status, summary_json, result_json
)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(ticker) DO UPDATE SET
    cik = excluded.cik,
    name = excluded.name,
    analyzed_at = excluded.analyzed_at,
    decision = excluded.decision,
    financial_status = excluded.financial_status,
    governance_status = excluded.governance_status,
    summary_json = excluded.summary_json,
    result_json = excluded.result_json
"""

_INSERT_LOG_SQL = """
INSERT INTO analysis_log (
    ticker, analyzed_at, decision, financial_status, governance_status,
    debt_to_fcf, price, base_value, mos_price, policy, basis
)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

_UPSERT_MANUAL_SQL = """
INSERT INTO manual_inputs (ticker, section, data_json, entered_at, basis)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT(ticker, section) DO UPDATE SET
    data_json = excluded.data_json,
    entered_at = excluded.entered_at,
    basis = excluded.basis
"""


def _load_json_dict(raw: str) -> dict[str, Any]:
    """Deserialize a JSON object column, raising StorageError if corrupted."""
    try:
        parsed: object = json.loads(raw)
    except ValueError as exc:
        raise StorageError(f"Corrupt JSON payload in SQLite store: {exc}") from exc
    if not isinstance(parsed, dict):
        raise StorageError("Expected JSON object payload in SQLite store.")
    return parsed


def _validate_section(section: ManualSection | str) -> str:
    """Validate and normalize a manual override section key."""
    try:
        return ManualSection(section).value
    except ValueError as exc:
        raise ValidationError(f"Unknown manual section: {section!r}") from exc


def _append_decision_log(conn: sqlite3.Connection, summary: Mapping[str, Any]) -> None:
    """Append to analysis_log only when the decision, gates, policy, basis, or MoS change."""
    last = conn.execute(
        "SELECT decision, financial_status, governance_status, policy, basis, mos_price "
        "FROM analysis_log WHERE ticker = ? ORDER BY id DESC LIMIT 1",
        (summary["ticker"],),
    ).fetchone()
    current_key = (
        summary.get("decision_code"),
        summary.get("financial_status"),
        summary.get("governance_status"),
        summary.get("policy"),
        summary.get("basis"),
        summary.get("mos_price"),
    )
    if last is not None and tuple(last) == current_key:
        return
    conn.execute(
        _INSERT_LOG_SQL,
        (
            summary["ticker"],
            summary["analyzed_at"],
            summary.get("decision_code"),
            summary.get("financial_status"),
            summary.get("governance_status"),
            summary.get("debt_to_fcf"),
            summary.get("price"),
            summary.get("base_value"),
            summary.get("mos_price"),
            summary.get("policy"),
            summary.get("basis"),
        ),
    )


class AnalysisStore:
    """Repository managing analyses, decision logs, manual overrides, and filing caches."""

    def __init__(self, db: SqliteDatabase) -> None:
        self._db = db

    def save_analysis(
        self,
        result: Mapping[str, Any],
        summary: Mapping[str, Any],
    ) -> None:
        """Upsert a company analysis and record any state transition in analysis_log."""
        safe_result = json_safe(result)
        safe_summary = json_safe(summary)
        with self._db.connection() as conn:
            conn.execute(
                _UPSERT_ANALYSIS_SQL,
                (
                    safe_summary["ticker"],
                    safe_summary.get("cik"),
                    safe_summary.get("name"),
                    safe_summary["analyzed_at"],
                    safe_summary.get("decision_code"),
                    safe_summary.get("financial_status"),
                    safe_summary.get("governance_status"),
                    json.dumps(safe_summary),
                    json.dumps(safe_result),
                ),
            )
            _append_decision_log(conn, safe_summary)

    def get_analysis(self, ticker: str) -> dict[str, Any] | None:
        """Return the latest full analysis JSON dict for ticker, or None."""
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT result_json FROM analyses WHERE ticker = ?",
                (ticker,),
            ).fetchone()
        return _load_json_dict(str(row["result_json"])) if row is not None else None

    def list_summaries(self) -> list[dict[str, Any]]:
        """Return stored analysis summary dicts ordered alphabetically by ticker."""
        with self._db.connection() as conn:
            rows = conn.execute("SELECT summary_json FROM analyses ORDER BY ticker").fetchall()
        return [_load_json_dict(str(row["summary_json"])) for row in rows]

    def delete_analysis(self, ticker: str) -> None:
        """Delete the stored latest analysis row for ticker."""
        with self._db.connection() as conn:
            conn.execute("DELETE FROM analyses WHERE ticker = ?", (ticker,))

    def iter_results(self) -> Iterator[tuple[str, dict[str, Any]]]:
        """Yield (ticker, analysis_result) pairs one at a time across all stored companies."""
        with self._db.connection() as conn:
            tickers = [
                str(row["ticker"])
                for row in conn.execute("SELECT ticker FROM analyses ORDER BY ticker")
            ]
        for ticker in tickers:
            result = self.get_analysis(ticker)
            if result is not None:
                yield ticker, result

    def update_scores(
        self,
        ticker: str,
        result: Mapping[str, Any],
        summary: Mapping[str, Any],
    ) -> None:
        """Rewrite stored analysis JSON after re-scoring without appending a decision log."""
        with self._db.connection() as conn:
            conn.execute(
                "UPDATE analyses SET result_json = ?, summary_json = ? WHERE ticker = ?",
                (json.dumps(json_safe(result)), json.dumps(json_safe(summary)), ticker),
            )

    def history(self, ticker: str, limit: int = DEFAULT_HISTORY_LIMIT) -> list[dict[str, Any]]:
        """Return recent decision-log entries for ticker, newest first."""
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM analysis_log WHERE ticker = ? ORDER BY id DESC LIMIT ?",
                (ticker, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_manual(self, ticker: str) -> dict[str, dict[str, Any]]:
        """Return filing-pinned manual override dicts keyed by section for ticker."""
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT section, data_json, entered_at, basis FROM manual_inputs WHERE ticker = ?",
                (ticker,),
            ).fetchall()
        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            payload = _load_json_dict(str(row["data_json"]))
            payload["entered_at"] = row["entered_at"]
            payload["basis"] = row["basis"]
            out[str(row["section"])] = payload
        return out

    def set_manual(
        self,
        ticker: str,
        section: ManualSection | str,
        data: Mapping[str, Any],
        basis: str,
    ) -> None:
        """Validate and upsert a filing-pinned manual override section for ticker."""
        section_key = _validate_section(section)
        clean_data = {k: v for k, v in data.items() if k not in _RESERVED_MANUAL_KEYS}
        with self._db.connection() as conn:
            conn.execute(
                _UPSERT_MANUAL_SQL,
                (ticker, section_key, json.dumps(json_safe(clean_data)), utcnow_iso(), basis),
            )

    def clear_manual(self, ticker: str, section: ManualSection | str) -> None:
        """Delete a stored manual override section for ticker after validating section."""
        section_key = _validate_section(section)
        with self._db.connection() as conn:
            conn.execute(
                "DELETE FROM manual_inputs WHERE ticker = ? AND section = ?",
                (ticker, section_key),
            )

    def get_filing_cache(self, key: str) -> dict[str, Any] | None:
        """Return cached extracted filing data for key, or None if not present."""
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT data_json FROM filing_cache WHERE key = ?",
                (key,),
            ).fetchone()
        return _load_json_dict(str(row["data_json"])) if row is not None else None

    def set_filing_cache(self, key: str, data: Mapping[str, Any]) -> None:
        """Store extracted immutable filing data under key."""
        with self._db.connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO filing_cache (key, data_json, created_at) VALUES (?, ?, ?)",
                (key, json.dumps(json_safe(data)), utcnow_iso()),
            )
