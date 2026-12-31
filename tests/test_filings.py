"""Unit tests for ticker normalization, SEC CIK resolution, and filing discovery."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from focused_financial.engine.config import AppConfig
from focused_financial.engine.filings import (
    SUBMISSIONS_EXTRA_URL,
    SUBMISSIONS_URL,
    TICKERS_URL,
    Filing,
    TickerNotFoundError,
    company_profile,
    get_submissions,
    is_valid_ticker,
    latest_filings,
    latest_financial_filing,
    lookup_cik,
    normalize_ticker,
)
from focused_financial.engine.paths import PathResolveContext, resolve_runtime_paths
from focused_financial.engine.sec_client import HttpResponse, SecClient


class _RouteTransport:
    """In-memory URL-routed HTTP transport for offline filing tests."""

    def __init__(self, routes: Mapping[str, Any]) -> None:
        self._routes = dict(routes)

    def get(
        self,
        url: str,
        headers: Mapping[str, str],
        timeout: float,
    ) -> HttpResponse:
        """Return 200 JSON for registered URLs or 404 otherwise."""
        _ = (headers, timeout)
        if url not in self._routes:
            return HttpResponse(404, b"not found")
        payload = json.dumps(self._routes[url]).encode("utf-8")
        return HttpResponse(200, payload)


def _make_client(tmp_path: Path, routes: Mapping[str, Any]) -> SecClient:
    """Create an offline SecClient serving JSON fixtures from routes."""
    paths = resolve_runtime_paths(PathResolveContext(frozen=False, env={}, source_root=tmp_path))
    cfg = AppConfig(paths=paths, edgar_identity="Analyst analyst@example.com")
    return SecClient(
        cfg,
        transport=_RouteTransport(routes),
        clock=lambda: 1.0,
        sleeper=lambda _: None,
    )


def test_normalize_and_validate_ticker() -> None:
    """Verify ticker normalization handles dots, slashes, spaces, and invalid symbols."""
    assert normalize_ticker("  brk.b ") == "BRK-B"
    assert normalize_ticker("brk/b") == "BRK-B"
    assert normalize_ticker("msft") == "MSFT"

    assert is_valid_ticker("AAPL") is True
    assert is_valid_ticker("BRK-B") is True
    assert is_valid_ticker("") is False
    assert is_valid_ticker("-BAD") is False
    assert is_valid_ticker("TOOLONGTICKER") is False


def test_lookup_cik_exact_share_class_and_missing(tmp_path: Path) -> None:
    """Verify CIK lookup matches exact, dot/hyphen share classes, and raises on unknown."""
    directory = {
        "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
        "1": {"cik_str": 1067983, "ticker": "BRK-B", "title": "BERKSHIRE HATHAWAY INC"},
    }
    client = _make_client(tmp_path, {TICKERS_URL: directory})

    assert lookup_cik(client, "aapl") == (320193, "Apple Inc.")
    assert lookup_cik(client, "BRK.B") == (1067983, "BERKSHIRE HATHAWAY INC")
    assert lookup_cik(client, "BRKB") == (1067983, "BERKSHIRE HATHAWAY INC")

    with pytest.raises(TickerNotFoundError):
        lookup_cik(client, "NOPE")


def test_latest_filings_recent_and_archive_pagination(tmp_path: Path) -> None:
    """Verify latest_filings checks recent entries and paginates into archive overflow files."""
    cik = 19617
    archive_name = "CIK0000019617-submissions-001.json"
    submissions = {
        "name": "JPMORGAN CHASE & CO",
        "sic": "6021",
        "sicDescription": "NATIONAL COMMERCIAL BANKS",
        "tickers": ["JPM"],
        "exchanges": ["NYSE"],
        "fiscalYearEnd": "1231",
        "filings": {
            "recent": {
                "form": ["8-K", "10-Q"],
                "accessionNumber": ["0000019617-26-000100", "0000019617-26-000090"],
                "filingDate": ["2026-10-15", "2026-08-05"],
                "reportDate": ["2026-10-15", "2026-06-30"],
                "primaryDocument": ["jpm-8k.htm", "jpm-10q.htm"],
            },
            "files": [{"name": "missing-archive.json"}, {"name": archive_name}],
        },
    }
    archive_block = {
        "form": ["10-K", "DEF 14C"],
        "accessionNumber": ["0000019617-26-000010", "0000019617-26-000020"],
        "filingDate": ["2026-02-20", "2026-04-05"],
        "reportDate": ["2025-12-31", "2026-04-05"],
        "primaryDocument": ["jpm-10k.htm", "jpm-def14c.htm"],
    }
    client = _make_client(
        tmp_path,
        {
            SUBMISSIONS_URL.format(cik=cik): submissions,
            SUBMISSIONS_EXTRA_URL.format(name=archive_name): archive_block,
        },
    )

    loaded_subs = get_submissions(client, cik)
    found = latest_filings(client, cik, loaded_subs)

    assert found["10-K"] is not None
    assert found["10-K"].accession == "0000019617-26-000010"
    assert found["10-K"].url == (
        "https://www.sec.gov/Archives/edgar/data/19617/000001961726000010/jpm-10k.htm"
    )
    assert found["10-K"].to_ref().report_date == "2025-12-31"

    assert found["10-Q"] is not None
    assert found["DEF 14A"] is not None
    assert found["DEF 14A"].form == "DEF 14C"

    newest = latest_financial_filing(found)
    assert newest is not None
    assert newest.form == "10-Q"

    profile = company_profile(loaded_subs)
    assert profile["name"] == "JPMORGAN CHASE & CO"
    assert profile["sic"] == "6021"
    assert profile["tickers"] == ["JPM"]
    assert profile["fiscal_year_end"] == "1231"


def test_latest_financial_filing_prefers_newer_10k_over_older_10q() -> None:
    """Verify latest_financial_filing picks 10-K when its report date succeeds 10-Q."""
    tenk = Filing(1, "10-K", "0001-26-000010", date(2026, 2, 15), date(2025, 12, 31), "k.htm")
    tenq = Filing(1, "10-Q", "0001-25-000090", date(2025, 11, 1), date(2025, 9, 30), "q.htm")
    assert latest_financial_filing({"10-K": tenk, "10-Q": tenq}) == tenk
    assert latest_financial_filing({"10-K": None, "10-Q": tenq}) == tenq
    assert latest_financial_filing({"10-K": None, "10-Q": None}) is None
