"""Offline unit tests for SEC Form N-PORT parsing and price-confirmed universe resolution."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import MappingProxyType

import pytest

from focused_financial.engine.config import load_app_config
from focused_financial.engine.dividend_nport import (
    FILINGS_URL,
    FUNDS,
    INDEX_NAME,
    INFO_KEY,
    MAX_NO_PRICE_SHARE,
    PRICE_TOLERANCE,
    Fund,
    Holding,
    UniverseError,
    fetch_nport_report,
    list_nport_filings,
    parse_nport_report,
)
from focused_financial.engine.dividend_universe import (
    TickerIndex,
    build_dividend_universe,
    name_key,
    price_matches,
)
from focused_financial.engine.filings import TICKERS_URL
from focused_financial.engine.market_bulk import DailyHistory
from focused_financial.engine.paths import PathResolveContext, resolve_runtime_paths
from focused_financial.engine.sec_client import HttpResponse, SecClient

TEST_FUND_A = Fund("SCHD", "Schwab U.S. Dividend Equity ETF", "S000034163")
TEST_FUND_B = Fund("VIG", "Vanguard Dividend Appreciation ETF", "S000011322")


class _RoutedTransport:
    """Offline HTTP transport mapping exact URLs to canned responses."""

    def __init__(self, routes: Mapping[str, str]) -> None:
        self._routes = dict(routes)

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
        del headers, timeout
        if url not in self._routes:
            return HttpResponse(status_code=404, content=b"not found")
        return HttpResponse(status_code=200, content=self._routes[url].encode("utf-8"))


def _make_client(tmp_path: Path, routes: Mapping[str, str]) -> SecClient:
    """Build an offline SecClient backed by tmp_path cache and canned URL routes."""
    ctx = PathResolveContext(
        frozen=False,
        env={
            "FOCUSED_FINANCIAL_DATA_DIR": str(tmp_path),
            "EDGAR_IDENTITY": "Test test@example.com",
        },
    )
    cfg = load_app_config(resolve_runtime_paths(ctx), env=ctx.env)
    return SecClient(cfg, transport=_RoutedTransport(routes), sleeper=lambda _s: None)


def _atom_feed(entries: Sequence[tuple[str, str, str, str, str]]) -> str:
    """Build a synthetic SEC EDGAR Atom feed from (form, filed, acc, cik, acc18) tuples."""
    blocks = []
    for form, filed, acc, cik, acc18 in entries:
        href = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc18}/{acc}-index.htm"
        blocks.append(
            f"<entry><filing-type>{form}</filing-type><filing-date>{filed}</filing-date>"
            f"<accession-number>{acc}</accession-number><filing-href>{href}</filing-href></entry>"
        )
    return f"<feed>{''.join(blocks)}</feed>"


def _nport_xml(period: str, items: Sequence[dict[str, str]]) -> str:
    """Build synthetic namespaced Form N-PORT primary_doc.xml from holding dicts."""
    secs = []
    for item in items:
        isin = item.get("isin", "")
        isin_tag = f'<identifiers><isin value="{isin}"/></identifiers>' if isin else ""
        secs.append(
            "<invstOrSec>"
            f"<name>{item['name']}</name>"
            f"<title>{item.get('title', 'Common Stock')}</title>"
            f"<cusip>{item.get('cusip', '000000000')}</cusip>"
            f"{isin_tag}"
            f"<balance>{item['balance']}</balance>"
            f"<valUSD>{item['valUSD']}</valUSD>"
            f"<pctVal>{item.get('pctVal', '1.0')}</pctVal>"
            f"<units>{item.get('units', 'NS')}</units>"
            f"<assetCat>{item.get('assetCat', 'EC')}</assetCat>"
            f"<invCountry>{item.get('country', 'US')}</invCountry>"
            "</invstOrSec>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<edgarSubmission xmlns="http://www.sec.gov/edgar/nport">'
        "<formData>"
        f"<genInfo><repPdDate>{period}</repPdDate></genInfo>"
        f"<invstOrSecs>{''.join(secs)}</invstOrSecs>"
        "</formData></edgarSubmission>"
    )


def _daily(close: float, date_iso: str, splits: Sequence[tuple[str, float]] = ()) -> DailyHistory:
    """Create a minimal DailyHistory fixture for one ticker on one report date."""
    return DailyHistory(
        dividends=(),
        splits=tuple(splits),
        last_close=close,
        last_date=date_iso,
        closes_at=MappingProxyType({date_iso: close}),
    )


def test_parse_nport_filters_equity_and_rejects_xxe() -> None:
    """parse_nport_report keeps only EC/NS common stocks and blocks DTD/XXE markup."""
    assert INDEX_NAME == "DIVIDEND"
    assert INFO_KEY == "UNIVERSE:DIVIDEND"
    assert len(FUNDS) == 3
    assert PRICE_TOLERANCE == 0.01
    assert MAX_NO_PRICE_SHARE == 0.02

    xml = _nport_xml(
        "2026-03-31",
        [
            {
                "name": "Procter &amp; Gamble Co/The",
                "cusip": "742718109",
                "isin": "US7427181091",
                "balance": "1000",
                "valUSD": "160000",
                "pctVal": "4.25",
            },
            # Cash sweep and bond positions must be ignored.
            {
                "name": "Treasury Money Market",
                "balance": "500",
                "valUSD": "500",
                "assetCat": "STIV",
            },
            {"name": "Corp Note", "balance": "1000", "valUSD": "1000", "units": "PA"},
        ],
    )
    period, holdings = parse_nport_report(xml, TEST_FUND_A)
    assert period == "2026-03-31"
    assert len(holdings) == 1
    assert holdings[0].price == pytest.approx(160.0)
    assert holdings[0].isin == "US7427181091"
    assert holdings[0].weight == pytest.approx(4.25)

    xxe = '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><edgarSubmission/>'
    with pytest.raises(UniverseError, match="DOCTYPE"):
        parse_nport_report(xxe, TEST_FUND_A)

    with pytest.raises(UniverseError, match="valid XML"):
        parse_nport_report("<broken", TEST_FUND_A)


def test_fetch_nport_report_amendment_period_precedence(tmp_path: Path) -> None:
    """NPORT-P/A overrides NPORT-P only when its report period is >= the original's period."""
    orig_url = "https://www.sec.gov/Archives/edgar/data/111/000000000126000001/primary_doc.xml"
    newer_am = "https://www.sec.gov/Archives/edgar/data/111/000000000126000002/primary_doc.xml"
    older_am = "https://www.sec.gov/Archives/edgar/data/111/000000000126000003/primary_doc.xml"

    feed_adopt = _atom_feed(
        [
            ("NPORT-P/A", "2026-06-05", "0000000001-26-000002", "111", "000000000126000002"),
            ("NPORT-P", "2026-05-25", "0000000001-26-000001", "111", "000000000126000001"),
        ]
    )
    client_adopt = _make_client(
        tmp_path / "adopt",
        {
            FILINGS_URL.format(series=TEST_FUND_A.series): feed_adopt,
            orig_url: _nport_xml(
                "2026-03-31", [{"name": "Original Co", "balance": "10", "valUSD": "1000"}]
            ),
            newer_am: _nport_xml(
                "2026-03-31", [{"name": "Amended Co", "balance": "10", "valUSD": "1000"}]
            ),
        },
    )
    filings = list_nport_filings(client_adopt, TEST_FUND_A)
    assert [f["form"] for f in filings] == ["NPORT-P/A", "NPORT-P"]
    adopted = fetch_nport_report(client_adopt, TEST_FUND_A)
    assert adopted.accession == "0000000001-26-000002"
    assert adopted.holdings[0].name == "Amended Co"

    # Amendment correcting an OLDER quarter (2025-12-31) must NOT overwrite 2026-03-31.
    feed_ignore = _atom_feed(
        [
            ("NPORT-P/A", "2026-06-05", "0000000001-26-000003", "111", "000000000126000003"),
            ("NPORT-P", "2026-05-25", "0000000001-26-000001", "111", "000000000126000001"),
        ]
    )
    client_ignore = _make_client(
        tmp_path / "ignore",
        {
            FILINGS_URL.format(series=TEST_FUND_A.series): feed_ignore,
            orig_url: _nport_xml(
                "2026-03-31", [{"name": "Current Quarter Co", "balance": "10", "valUSD": "1000"}]
            ),
            older_am: _nport_xml(
                "2025-12-31", [{"name": "Prior Quarter Co", "balance": "10", "valUSD": "1000"}]
            ),
        },
    )
    kept = fetch_nport_report(client_ignore, TEST_FUND_A)
    assert kept.period == "2026-03-31"
    assert kept.holdings[0].name == "Current Quarter Co"


def test_name_key_ticker_index_and_price_matches() -> None:
    """name_key normalizes legal forms/order/initials; price_matches enforces 1% split check."""
    assert name_key("DR Horton Inc") == name_key("HORTON D R INC /DE/")
    assert name_key("Procter & Gamble Co/The") == name_key("PROCTER & GAMBLE CO")
    assert name_key("Lowe's Companies, Inc.") == name_key("Lowes Cos")
    assert name_key("Hartford Fincl Svcs Grp") == name_key("Hartford Financial Services Group")

    assert price_matches(100.5, 100.0) is True
    assert price_matches(101.5, 100.0) is False
    assert price_matches(200.0, 100.0, split_factor=2.0) is True
    assert price_matches(None, 100.0) is False

    idx = TickerIndex(
        [
            {"ticker": "BF-A", "cik_str": 14693, "title": "BROWN FORMAN CORP"},
            {"ticker": "BF-B", "cik_str": 14693, "title": "BROWN FORMAN CORP"},
            {"ticker": "TOWN", "cik_str": 15999, "title": "TowneBank"},
        ]
    )
    # Matching one class surfaces sibling classes under the same CIK for price confirmation.
    bf_cands = [c.ticker for c in idx.candidates(Holding("SCHD", "Brown-Forman Corp"))]
    assert bf_cands == ["BF-A", "BF-B"]
    town_cands = [c.ticker for c in idx.candidates(Holding("SCHD", "Towne Bank"))]
    assert town_cands == ["TOWN"]


def test_build_dividend_universe_disambiguates_classes_splits_namesakes_and_merges(
    tmp_path: Path,
) -> None:
    """End-to-end offline universe build checks share classes, splits, namesakes, and guards."""
    url_a = "https://www.sec.gov/Archives/edgar/data/100/000000010026000001/primary_doc.xml"
    url_b = "https://www.sec.gov/Archives/edgar/data/200/000000020026000001/primary_doc.xml"
    tickers_json = json.dumps(
        {
            "0": {"ticker": "BF-A", "cik_str": 14693, "title": "BROWN FORMAN CORP"},
            "1": {"ticker": "BF-B", "cik_str": 14693, "title": "BROWN FORMAN CORP"},
            "2": {"ticker": "PG", "cik_str": 80424, "title": "PROCTER & GAMBLE Co"},
            "3": {"ticker": "TRGT", "cik_str": 99999, "title": "Target Group Inc"},
        }
    )
    xml_a = _nport_xml(
        "2026-03-31",
        [
            {"name": "Brown-Forman Corp", "balance": "100", "valUSD": "5001", "pctVal": "2.1"},
            {
                "name": "PROCTER &amp; GAMBLE Co/The",
                "balance": "50",
                "valUSD": "10000",
                "pctVal": "4.0",
            },
            {"name": "Target Corp", "balance": "100", "valUSD": "15000", "pctVal": "1.5"},
        ],
    )
    xml_b = _nport_xml(
        "2026-03-31",
        [
            {"name": "Procter &amp; Gamble Co", "balance": "20", "valUSD": "4000", "pctVal": "5.5"},
        ],
    )
    client = _make_client(
        tmp_path,
        {
            FILINGS_URL.format(series=TEST_FUND_A.series): _atom_feed(
                [("NPORT-P", "2026-05-20", "0000000100-26-000001", "100", "000000010026000001")]
            ),
            FILINGS_URL.format(series=TEST_FUND_B.series): _atom_feed(
                [("NPORT-P", "2026-05-22", "0000000200-26-000001", "200", "000000020026000001")]
            ),
            url_a: xml_a,
            url_b: xml_b,
            TICKERS_URL: tickers_json,
        },
    )

    def stub_prices(
        tickers: Sequence[str],
        dates: Sequence[str],
    ) -> Mapping[str, DailyHistory]:
        assert dates == ("2026-03-31",)
        assert {"BF-A", "BF-B", "PG", "TRGT"} <= set(tickers)
        return {
            "BF-A": _daily(47.0, "2026-03-31"),
            "BF-B": _daily(50.0, "2026-03-31"),
            # PG had a 2-for-1 split after 2026-03-31: close $100 * 2.0 == $200 fund valuation.
            "PG": _daily(100.0, "2026-03-31", splits=[("2026-04-15", 2.0)]),
            # Namesake Target Group Inc trades at $12 vs Target Corp's $150 implied price.
            "TRGT": _daily(12.0, "2026-03-31"),
        }

    messages: list[str] = []
    members, info, _ = build_dividend_universe(
        client,
        stub_prices,
        funds=(TEST_FUND_A, TEST_FUND_B),
        progress_cb=messages.append,
    )
    assert len(messages) == 2
    by_ticker = {m["ticker"]: m for m in members}
    assert set(by_ticker) == {"BF-B", "PG"}
    assert by_ticker["PG"]["weight"] == pytest.approx(5.5)
    assert set(by_ticker["PG"]["data"]["funds"]) == {"SCHD", "VIG"}
    assert len(info["unmatched"]) == 1
    assert info["unmatched"][0]["name"] == "Target Corp"
    assert "does not match TRGT" in info["unmatched"][0]["reason"]

    # Empty price download raises UniverseError to protect existing saved universe.
    with pytest.raises(UniverseError, match="returned no prices"):
        build_dividend_universe(client, lambda _t, _d: {}, funds=(TEST_FUND_A,))


def test_build_dividend_universe_aborts_on_excessive_unpriced_share(tmp_path: Path) -> None:
    """Exceeding MIN_NO_PRICE_GUARD / MAX_NO_PRICE_SHARE aborts with UniverseError."""
    url_a = "https://www.sec.gov/Archives/edgar/data/100/000000010026000001/primary_doc.xml"
    tickers_data = {
        str(i): {"ticker": f"T{i}", "cik_str": 1000 + i, "title": f"Alpha{i} Corp"}
        for i in range(7)
    }
    holdings_xml = _nport_xml(
        "2026-03-31",
        [{"name": f"Alpha{i} Corp", "balance": "10", "valUSD": "1000"} for i in range(7)],
    )
    client = _make_client(
        tmp_path,
        {
            FILINGS_URL.format(series=TEST_FUND_A.series): _atom_feed(
                [("NPORT-P", "2026-05-20", "0000000100-26-000001", "100", "000000010026000001")]
            ),
            url_a: holdings_xml,
            TICKERS_URL: json.dumps(tickers_data),
        },
    )
    # Only T0 has a price; 6 of 7 holdings have no price (> max(5, 0.02 * 7)).
    with pytest.raises(UniverseError, match="no prices for 6 of 7"):
        build_dividend_universe(
            client,
            lambda _t, _d: {"T0": _daily(100.0, "2026-03-31")},
            funds=(TEST_FUND_A,),
        )
