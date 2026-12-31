"""SQLite persistence for index constituents, dividends, judgments, and unified Store facade."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from focused_financial.engine.db import SqliteDatabase
from focused_financial.engine.errors import StorageError
from focused_financial.engine.store import AnalysisStore
from focused_financial.engine.util import json_safe, utcnow_iso

# Maximum recent reviews retained per ticker by latest_judgments() for delta comparison arrows.
LATEST_JUDGMENTS_PER_TICKER: int = 2

_INSERT_MEMBER_SQL = """
INSERT INTO index_members (
    index_name, ticker, name, sector, sub_industry, cik,
    date_added, weight, source, fetched_at, data_json
)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

_LATEST_JUDGMENTS_SQL = """
WITH ranked AS (
    SELECT
        id,
        ticker,
        reviewed_at,
        data_json,
        basis,
        ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY id DESC) AS rn
    FROM judgments
)
SELECT id, ticker, reviewed_at, data_json, basis
FROM ranked
WHERE rn <= ?
ORDER BY ticker, id DESC
"""


@dataclass(frozen=True)
class DividendListWrite:
    """Bundled payload for an atomic dividend ETF membership, rate, and metadata refresh."""

    index_name: str
    members: Sequence[Mapping[str, Any]]
    source: str
    records: Mapping[str, Mapping[str, Any]]
    info_key: str
    info: Mapping[str, Any]


def _load_json_dict(raw: str) -> dict[str, Any]:
    """Deserialize a JSON object column, raising StorageError if corrupted."""
    try:
        parsed: object = json.loads(raw)
    except ValueError as exc:
        raise StorageError(f"Corrupt JSON payload in SQLite store: {exc}") from exc
    if not isinstance(parsed, dict):
        raise StorageError("Expected JSON object payload in SQLite store.")
    return parsed


def _replace_members_in_tx(
    conn: sqlite3.Connection,
    index_name: str,
    members: Sequence[Mapping[str, Any]],
    source: str,
) -> None:
    """Replace all members for index_name within an existing transaction."""
    now = utcnow_iso()
    conn.execute("DELETE FROM index_members WHERE index_name = ?", (index_name,))
    rows = [
        (
            index_name,
            member["ticker"],
            member.get("name"),
            member.get("sector"),
            member.get("sub_industry"),
            member.get("cik"),
            member.get("date_added"),
            member.get("weight"),
            source,
            now,
            json.dumps(json_safe(member["data"])) if member.get("data") is not None else None,
        )
        for member in members
    ]
    conn.executemany(_INSERT_MEMBER_SQL, rows)


def _write_dividends_in_tx(
    conn: sqlite3.Connection,
    records: Mapping[str, Mapping[str, Any]],
    *,
    replace: bool,
) -> None:
    """Write dividend records inside an existing transaction, optionally replacing all rows."""
    now = utcnow_iso()
    if replace:
        conn.execute("DELETE FROM dividends")
    rows = [(ticker, json.dumps(json_safe(data)), now) for ticker, data in records.items()]
    conn.executemany(
        "INSERT OR REPLACE INTO dividends (ticker, data_json, updated_at) VALUES (?, ?, ?)",
        rows,
    )


class ScreeningStore:
    """Repository for index constituents, dividend ETF rates, and append-only judgments."""

    def __init__(self, db: SqliteDatabase) -> None:
        self._db = db

    def replace_index_members(
        self,
        index_name: str,
        members: Sequence[Mapping[str, Any]],
        source: str,
    ) -> None:
        """Atomically replace all stored constituents for index_name."""
        with self._db.connection() as conn:
            _replace_members_in_tx(conn, index_name, members, source)

    def index_members(self, index_name: str) -> list[dict[str, Any]]:
        """Return all constituents for index_name ordered alphabetically by ticker."""
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM index_members WHERE index_name = ? ORDER BY ticker",
                (index_name,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            raw = item.pop("data_json", None)
            item["data"] = _load_json_dict(str(raw)) if raw else {}
            out.append(item)
        return out

    def index_info(self, index_name: str) -> dict[str, Any] | None:
        """Return count, latest fetched_at, and source summary for index_name, or None."""
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS count, MAX(fetched_at) AS fetched_at, MAX(source) AS source "
                "FROM index_members WHERE index_name = ?",
                (index_name,),
            ).fetchone()
        return dict(row) if row is not None and int(row["count"]) > 0 else None

    def save_dividends(
        self,
        records: Mapping[str, Mapping[str, Any]],
        *,
        replace: bool = False,
    ) -> None:
        """Store dividend records by ticker, optionally replacing all prior rows."""
        with self._db.connection() as conn:
            _write_dividends_in_tx(conn, records, replace=replace)

    def save_dividend_list(self, bundle: DividendListWrite) -> None:
        """Persist dividend ETF members, dividend rates, and summary in one atomic transaction."""
        with self._db.connection() as conn:
            _replace_members_in_tx(conn, bundle.index_name, bundle.members, bundle.source)
            _write_dividends_in_tx(conn, bundle.records, replace=True)
            conn.execute(
                "INSERT OR REPLACE INTO filing_cache (key, data_json, created_at) VALUES (?, ?, ?)",
                (bundle.info_key, json.dumps(json_safe(bundle.info)), utcnow_iso()),
            )

    def dividends(self) -> dict[str, dict[str, Any]]:
        """Return all persisted dividend records keyed by ticker."""
        with self._db.connection() as conn:
            rows = conn.execute("SELECT ticker, data_json FROM dividends").fetchall()
        return {str(row["ticker"]): _load_json_dict(str(row["data_json"])) for row in rows}

    def add_judgment(self, ticker: str, data: Mapping[str, Any], basis: str) -> int:
        """Append a dated qualitative judgment review for ticker and return its row id."""
        with self._db.connection() as conn:
            cursor = conn.execute(
                "INSERT INTO judgments (ticker, reviewed_at, data_json, basis) VALUES (?, ?, ?, ?)",
                (ticker, utcnow_iso(), json.dumps(json_safe(data)), basis),
            )
            if cursor.lastrowid is None:
                raise StorageError("SQLite did not return a row id for inserted judgment.")
            return int(cursor.lastrowid)

    def judgments(self, ticker: str) -> list[dict[str, Any]]:
        """Return every qualitative judgment review for ticker, newest first."""
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT id, reviewed_at, data_json, basis FROM judgments "
                "WHERE ticker = ? ORDER BY id DESC",
                (ticker,),
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "reviewed_at": row["reviewed_at"],
                "basis": row["basis"],
                "data": _load_json_dict(str(row["data_json"])),
            }
            for row in rows
        ]

    def latest_judgments(self) -> dict[str, list[dict[str, Any]]]:
        """Return up to the two most recent reviews per reviewed ticker, newest first."""
        with self._db.connection() as conn:
            rows = conn.execute(_LATEST_JUDGMENTS_SQL, (LATEST_JUDGMENTS_PER_TICKER,)).fetchall()
        out: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            out.setdefault(str(row["ticker"]), []).append(
                {
                    "id": int(row["id"]),
                    "reviewed_at": row["reviewed_at"],
                    "basis": row["basis"],
                    "data": _load_json_dict(str(row["data_json"])),
                }
            )
        return out

    def delete_judgment(self, ticker: str, judgment_id: int) -> bool:
        """Delete a single judgment review by ticker and id, returning True if deleted."""
        with self._db.connection() as conn:
            cursor = conn.execute(
                "DELETE FROM judgments WHERE ticker = ? AND id = ?",
                (ticker, judgment_id),
            )
            return cursor.rowcount > 0


class Store:
    """Unified persistence facade composing SqliteDatabase, AnalysisStore, and ScreeningStore."""

    def __init__(self, db_path: Path) -> None:
        self.db = SqliteDatabase(db_path)
        self.analyses = AnalysisStore(self.db)
        self.screening = ScreeningStore(self.db)
