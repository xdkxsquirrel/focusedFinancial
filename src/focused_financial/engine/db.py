"""WAL-enabled SQLite schema definition and transaction connection manager."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from focused_financial.engine.errors import StorageError

# Busy wait timeout (seconds) so concurrent batch screens do not immediately fail on locks.
SQLITE_TIMEOUT_SECONDS: float = 30.0

EXPECTED_TABLES: tuple[str, ...] = (
    "analyses",
    "analysis_log",
    "manual_inputs",
    "index_members",
    "dividends",
    "filing_cache",
    "judgments",
)

DDL: str = """
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS analyses (
    ticker             TEXT PRIMARY KEY,
    cik                INTEGER,
    name               TEXT,
    analyzed_at        TEXT NOT NULL,
    decision           TEXT,
    financial_status   TEXT,
    governance_status  TEXT,
    summary_json       TEXT NOT NULL,
    result_json        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS analysis_log (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker             TEXT NOT NULL,
    analyzed_at        TEXT NOT NULL,
    decision           TEXT,
    financial_status   TEXT,
    governance_status  TEXT,
    debt_to_fcf        REAL,
    price              REAL,
    base_value         REAL,
    mos_price          REAL,
    policy             TEXT,
    basis              TEXT
);
CREATE INDEX IF NOT EXISTS idx_analysis_log_ticker ON analysis_log (ticker, analyzed_at);

CREATE TABLE IF NOT EXISTS manual_inputs (
    ticker             TEXT NOT NULL,
    section            TEXT NOT NULL,
    data_json          TEXT NOT NULL,
    entered_at         TEXT NOT NULL,
    basis              TEXT,
    PRIMARY KEY (ticker, section)
);

CREATE TABLE IF NOT EXISTS index_members (
    index_name         TEXT NOT NULL,
    ticker             TEXT NOT NULL,
    name               TEXT,
    sector             TEXT,
    sub_industry       TEXT,
    cik                TEXT,
    date_added         TEXT,
    weight             REAL,
    source             TEXT,
    fetched_at         TEXT NOT NULL,
    data_json          TEXT,
    PRIMARY KEY (index_name, ticker)
);

CREATE TABLE IF NOT EXISTS dividends (
    ticker             TEXT PRIMARY KEY,
    data_json          TEXT NOT NULL,
    updated_at         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS filing_cache (
    key                TEXT PRIMARY KEY,
    data_json          TEXT NOT NULL,
    created_at         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS judgments (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker             TEXT NOT NULL,
    reviewed_at        TEXT NOT NULL,
    data_json          TEXT NOT NULL,
    basis              TEXT
);
CREATE INDEX IF NOT EXISTS idx_judgments_ticker ON judgments (ticker, id);
"""


class SqliteDatabase:
    """Manages SQLite WAL initialization and safe transactional connections."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def initialize(self) -> None:
        """Apply schema DDL and enable WAL journal mode."""
        with self.connection() as conn:
            conn.executescript(DDL)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Yield a transactional SQLite connection with Row factory and rollback safety.

        Yields:
            Open sqlite3.Connection committed on clean exit or rolled back on error.

        Raises:
            StorageError: If opening, executing against, or committing SQLite fails.
        """
        try:
            conn = sqlite3.connect(self.path, timeout=SQLITE_TIMEOUT_SECONDS)
            conn.row_factory = sqlite3.Row
        except sqlite3.Error as exc:
            raise StorageError(f"Failed to open SQLite database at {self.path}: {exc}") from exc

        try:
            yield conn
            conn.commit()
        except sqlite3.Error as exc:
            conn.rollback()
            raise StorageError(f"SQLite error on {self.path}: {exc}") from exc
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
