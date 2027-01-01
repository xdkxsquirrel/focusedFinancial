"""Offline unit tests for SCHD/VIG/VYM dividend screener refresh, finish, and yield rows."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from types import MappingProxyType

import pytest

from focused_financial.engine.config import DIVIDEND_ANALYSE_FLOOR, load_app_config
from focused_financial.engine.dividend_nport import FILINGS_URL, FUNDS, INDEX_NAME, INFO_KEY
from focused_financial.engine.dividend_screen import (
    MIN_KEPT_SHARE,
    SPLIT_SUSPECT_HI,
    SPLIT_SUSPECT_LO,
    STALE_ANALYSIS_DAYS,
    dividend_row_fields,
    finish_dividend_screen,
    refresh_dividend_universe,
    saved_dividend_tickers,
    yield_price,
)
from focused_financial.engine.dividend_universe import UniverseError
from focused_financial.engine.filings import TICKERS_URL
from focused_financial.engine.market_bulk import DailyHistory
from focused_financial.engine.paths import PathResolveContext, resolve_runtime_paths
from focused_financial.engine.screening_store import Store
from focused_financial.engine.sec_client import HttpResponse, SecClient

TODAY = date(2026, 6, 15)


class _RoutedTransport:
    """Offline HTTP transport returning canned SEC responses by exact URL."""

    def __init__(self, routes: Mapping[str, str]) -> None:
        self._routes = dict(routes)

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
        del headers, timeout
        if url not in self._routes:
            return HttpResponse(status_code=404, content=b"not found")
        return HttpResponse(status_code=200, content=self._routes[url].encode("utf-8"))


def _build_env(tmp_path: Path, routes: Mapping[str, str]) -> tuple[Store, SecClient]:
    """Create isolated SQLite Store and offline SecClient in tmp_path."""
    ctx = PathResolveContext(
        frozen=False,
        env={
            "FOCUSED_FINANCIAL_DATA_DIR": str(tmp_path),
            "EDGAR_IDENTITY": "Test test@example.com",
        },
    )
    paths = resolve_runtime_paths(ctx)
    paths.ensure_writable_dirs()
    cfg = load_app_config(paths, env=ctx.env)
    return Store(paths.db_path), SecClient(
        cfg, transport=_RoutedTransport(routes), sleeper=lambda _: None
    )


def _nport_xml(period: str, names_and_prices: Sequence[tuple[str, float, float]]) -> str:
    """Build synthetic Form N-PORT XML for (issuer_name, share_price, pct_weight) rows."""
    secs = []
    for name, price, weight in names_and_prices:
        secs.append(
            "<invstOrSec>"
            f"<name>{name}</name><title>Common Stock</title><cusip>123456789</cusip>"
            f"<balance>100</balance><valUSD>{100.0 * price:.2f}</valUSD><pctVal>{weight}</pctVal>"
            "<units>NS</units><assetCat>EC</assetCat><invCountry>US</invCountry>"
            "</invstOrSec>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<edgarSubmission xmlns="http://www.sec.gov/edgar/nport"><formData>'
        f"<genInfo><repPdDate>{period}</repPdDate></genInfo>"
        f"<invstOrSecs>{''.join(secs)}</invstOrSecs>"
        "</formData></edgarSubmission>"
    )


def _routes_for_universe(
    items: Sequence[tuple[str, str, int, float]],
) -> dict[str, str]:
    """Build Atom, N-PORT XML, and company_tickers.json routes for all three FUNDS."""
    tickers_payload = {
        str(i): {"ticker": ticker, "cik_str": cik, "title": name}
        for i, (ticker, name, cik, _px) in enumerate(items)
    }
    routes: dict[str, str] = {TICKERS_URL: json.dumps(tickers_payload)}
    xml = _nport_xml("2026-03-31", [(name, px, 2.0) for _t, name, _c, px in items])
    for idx, fund in enumerate(FUNDS, start=1):
        acc18 = f"000000000{idx}26000001"
        acc = f"000000000{idx}-26-000001"
        href = f"https://www.sec.gov/Archives/edgar/data/{idx}/{acc18}/{acc}-index.htm"
        doc_url = f"https://www.sec.gov/Archives/edgar/data/{idx}/{acc18}/primary_doc.xml"
        routes[FILINGS_URL.format(series=fund.series)] = (
            "<feed><entry>"
            "<filing-type>NPORT-P</filing-type><filing-date>2026-05-25</filing-date>"
            f"<accession-number>{acc}</accession-number><filing-href>{href}</filing-href>"
            "</entry></feed>"
        )
        routes[doc_url] = xml
    return routes


def _quarterly_history(close: float, q_div: float) -> DailyHistory:
    """Create a 6-quarter steady DailyHistory for close and quarterly dividend q_div."""
    divs = (
        ("2025-03-15", q_div),
        ("2025-06-15", q_div),
        ("2025-09-15", q_div),
        ("2025-12-15", q_div),
        ("2026-03-15", q_div),
        ("2026-06-01", q_div),
    )
    return DailyHistory(
        dividends=divs,
        splits=(),
        last_close=close,
        last_date="2026-06-14",
        closes_at=MappingProxyType({"2026-03-31": close}),
    )


def _seed_analysis(store: Store, ticker: str, sic: str, fy_dps: float) -> None:
    """Persist a minimal stored analysis with SIC profile and 2025 10-K declared DPS."""
    result = {
        "ticker": ticker,
        "cik": 1000,
        "name": f"{ticker} Corp",
        "analyzed_at": "2026-06-14T12:00:00+00:00",
        "profile": {"sic": sic, "sic_description": "Test Industry"},
        "annual": [{"fiscal_year": 2025, "period_end": "2025-12-31", "dps": fy_dps}],
        "decision": {"code": "WATCH_LIST"},
        "financial_gate": {"status": "PASS"},
        "governance_gate": {"status": "PASS"},
        "valuation": {},
    }
    store.analyses.save_analysis(result, {"ticker": ticker, "analyzed_at": result["analyzed_at"]})


def test_yield_price_and_dividend_row_fields_safeguards() -> None:
    """yield_price guards against stale analysis quotes and >30% split-suspect divergences."""
    assert MIN_KEPT_SHARE == 0.80
    assert STALE_ANALYSIS_DAYS == 3
    assert SPLIT_SUSPECT_LO == 0.70
    assert SPLIT_SUSPECT_HI == 1.43

    rec = {
        "price": 100.0,
        "price_date": "2026-06-14",
        "assessment": {
            "annual": 4.0,
            "basis": "latest payment \u00d7 4",
            "frequency": "quarterly",
            "latest": {"date": "2026-06-01", "amount": 1.0},
            "ttm": 4.0,
            "specials": [],
            "notes": [],
            "check": None,
            "source": "Yahoo",
            "sec": None,
        },
    }
    # Fresh analysis price within 3 days and normal band is used directly.
    assert yield_price(rec, 102.0, "2026-06-12T10:00:00+00:00") == (102.0, "2026-06-12", None)
    fields = dividend_row_fields(rec, 102.0, "2026-06-12T10:00:00+00:00")
    assert fields["dividend_annual"] == 4.0
    assert fields["dividend_yield"] == pytest.approx(4.0 / 102.0)
    assert fields["dividend"]["price_note"] is None

    # Stale analysis price (> 3 days older than close_date) falls back to newer history close.
    px_stale, dt_stale, note_stale = yield_price(rec, 102.0, "2026-06-01T10:00:00+00:00")
    assert (px_stale, dt_stale) == (100.0, "2026-06-14")
    assert note_stale is not None and "newer than the analysis price" in note_stale

    # Split-suspect divergence (analysis $200 vs close $100) falls back to history close.
    px_split, dt_split, note_split = yield_price(rec, 200.0, "2026-06-14T10:00:00+00:00")
    assert (px_split, dt_split) == (100.0, "2026-06-14")
    assert note_split is not None and "stock split?" in note_split

    # Missing analysis price uses history close; missing record returns empty fields.
    assert yield_price(rec, None, None) == (100.0, "2026-06-14", None)
    assert dividend_row_fields(None, None, None) == {
        "dividend_annual": None,
        "dividend_yield": None,
        "dividend": None,
    }


def test_refresh_atomic_persist_shrinkage_guard_and_finish_enrichment(tmp_path: Path) -> None:
    """Refresh persists atomically, protects against <80% shrinkage, and finish enriches 10-K."""
    universe = [
        ("HIGH", "High Div Corp", 101, 100.0),
        ("LOW", "Low Div Corp", 102, 100.0),
        ("MID", "Mid Div Corp", 103, 100.0),
        ("PAYA", "Payer Alpha Corp", 104, 100.0),
        ("PAYB", "Payer Beta Corp", 105, 100.0),
    ]
    store, client = _build_env(tmp_path / "full", _routes_for_universe(universe))
    _seed_analysis(store, "HIGH", sic="2844", fy_dps=4.00)

    histories = {
        "HIGH": _quarterly_history(100.0, 1.00),  # 4.0% yield (> 0.8% floor)
        "LOW": _quarterly_history(100.0, 0.10),  # 0.4% yield (<= 0.8% floor -> skipped)
        "MID": _quarterly_history(100.0, 0.50),  # 2.0% yield
        "PAYA": _quarterly_history(100.0, 0.75),  # 3.0% yield
        "PAYB": _quarterly_history(100.0, 0.80),  # 3.2% yield
    }

    todo, info = refresh_dividend_universe(
        store,
        client,
        lambda _t, _d: histories,
        today=TODAY,
    )
    assert set(todo) == {"HIGH", "MID", "PAYA", "PAYB"}
    assert "LOW" not in todo
    assert info["analyse_floor"] == DIVIDEND_ANALYSE_FLOOR
    assert info["to_analyse"] == 4
    assert len(store.screening.index_members(INDEX_NAME)) == 5
    assert store.analyses.get_filing_cache(INFO_KEY) is not None
    assert saved_dividend_tickers(store) == todo

    # Pre-existing HIGH analysis was already enriched during refresh.
    high_rec = store.screening.dividends()["HIGH"]
    assert high_rec["sector"] == "Consumer Staples"
    assert high_rec["assessment"]["check"] is None

    # Degraded refresh matching only 3 of 5 (< 80%) raises UniverseError and keeps all 5 saved.
    shrunk = universe[:3]
    _, client_shrunk = _build_env(tmp_path / "shrunk", _routes_for_universe(shrunk))
    with pytest.raises(UniverseError, match="saved list is kept"):
        refresh_dividend_universe(store, client_shrunk, lambda _t, _d: histories, today=TODAY)
    assert len(store.screening.index_members(INDEX_NAME)) == 5

    # finish_dividend_screen enriches newly analyzed tickers with sector & 10-K cross-check.
    _seed_analysis(store, "MID", sic="2844", fy_dps=2.00)
    _seed_analysis(store, "PAYA", sic="7372", fy_dps=6.00)  # $6 declared vs $3 paid -> check warn
    updated_count = finish_dividend_screen(store, tickers=["MID", "PAYA"], today=TODAY)
    assert updated_count == 2
    saved_divs = store.screening.dividends()
    assert saved_divs["MID"]["sector"] == "Consumer Staples"
    assert saved_divs["MID"]["assessment"]["check"] is None
    assert saved_divs["PAYA"]["sector"] == "Information Technology"
    assert "$3.00" in saved_divs["PAYA"]["assessment"]["check"]
    assert "$6.00" in saved_divs["PAYA"]["assessment"]["check"]
