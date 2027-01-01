"""Offline unit tests for S&P 500 Wikipedia and SPY XLSX constituent loading."""

from __future__ import annotations

import html as html_lib
import io
import zipfile
from collections.abc import Mapping, Sequence

import pytest

from focused_financial.engine.index_members import (
    INDEX_USER_AGENT,
    MIN_MEMBERS,
    SPY_HOLDINGS_URL,
    WIKIPEDIA_URL,
    IndexFetchError,
    fetch_sp500,
    parse_spy_holdings,
    parse_wikipedia,
)
from focused_financial.engine.sec_client import HttpResponse


class _RouteTransport:
    """In-memory URL-routed transport recording request headers for offline tests."""

    def __init__(self, routes: Mapping[str, HttpResponse]) -> None:
        self._routes = dict(routes)
        self.headers_seen: list[dict[str, str]] = []

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
        """Record headers and return routed response or 404."""
        _ = timeout
        self.headers_seen.append(dict(headers))
        return self._routes.get(url, HttpResponse(404, b"not found"))


def _build_xlsx(rows: Sequence[Sequence[str]], *, inject_dtd: bool = False) -> bytes:
    """Create a minimal valid in-memory XLSX workbook with sharedStrings and inline cells."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    shared: list[str] = []
    sheet_rows: list[str] = []
    for row in rows:
        cells: list[str] = []
        for idx, val in enumerate(row):
            escaped = html_lib.escape(val)
            if idx == 0:
                cells.append(f'<c t="inlineStr"><is><t>{escaped}</t></is></c>')
            else:
                shared.append(escaped)
                cells.append(f'<c t="s"><v>{len(shared) - 1}</v></c>')
        sheet_rows.append(f"<row>{''.join(cells)}</row>")
    dtd = '<!DOCTYPE foo [<!ENTITY xxe "bad">]>' if inject_dtd else ""
    ss_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>{dtd}'
        f'<sst xmlns="{ns}">' + "".join(f"<si><t>{s}</t></si>" for s in shared) + "</sst>"
    )
    sheet_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<worksheet xmlns="{ns}"><sheetData>{"".join(sheet_rows)}</sheetData></worksheet>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("xl/sharedStrings.xml", ss_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


def _synthetic_wiki_rows(count: int) -> str:
    """Generate a synthetic Wikipedia constituents HTML table with `count` unique symbols."""
    trs = []
    for i in range(count):
        sym = f"T{i:03d}A"
        trs.append(
            f"<tr><td>{sym}</td><td>Company {i}</td><td>Industrials</td>"
            f"<td>Machinery</td><td>NYC</td><td>2020-01-01</td><td>0000{i:06d}</td></tr>"
        )
    return f'<table id="constituents"><tr><th>Symbol</th></tr>{"".join(trs)}</table>'


def test_parse_wikipedia_normalizes_tickers_strips_footnotes_and_dedupes() -> None:
    """Verify Wikipedia table parsing handles BRK.B, footnotes, CIK zero-stripping, and errors."""
    html = """
    <table id="constituents">
      <tr><th>Symbol</th><th>Security</th><th>GICS Sector</th><th>Sub</th></tr>
      <tr>
        <td><a href="#">BRK.B</a></td>
        <td>Berkshire Hathaway<sup>[1]</sup></td>
        <td>Financials</td>
        <td>Multi-Sector Holdings</td>
        <td>Omaha</td>
        <td>2010-02-16</td>
        <td>0001067983</td>
      </tr>
      <tr>
        <td>BRK.B</td><td>Duplicate</td><td>Financials</td><td>Dup</td><td>x</td><td>x</td><td>1</td>
      </tr>
      <tr>
        <td>AAPL</td><td>Apple &amp; Co.</td><td>Information Technology</td><td>Hardware</td>
        <td>Cupertino</td><td>1982-11-30</td><td>0000320193</td>
      </tr>
    </table>
    """
    members = parse_wikipedia(html)
    assert [m.ticker for m in members] == ["BRK-B", "AAPL"]
    assert members[0].name == "Berkshire Hathaway"
    assert members[0].sector == "Financials"
    assert members[0].cik == "1067983"
    assert members[0].date_added == "2010-02-16"
    assert members[1].name == "Apple & Co."
    assert members[1].to_dict()["ticker"] == "AAPL"

    with pytest.raises(IndexFetchError):
        parse_wikipedia("<html><body>No table here</body></html>")


def test_parse_spy_holdings_filters_non_equities_and_rejects_xxe() -> None:
    """Verify SPY XLSX parsing keeps 9-char CUSIP equities, drops cash/futures, and blocks XXE."""
    xlsx = _build_xlsx(
        [
            ["Fund Name:", "SPDR S&P 500 ETF Trust"],
            ["Name", "Ticker", "Identifier", "Weight"],
            ["BERKSHIRE HATHAWAY INC CL B", "BRK.B", "084670702", "1.75"],
            ["US DOLLAR", "USD", "-", "0.12"],
            ["PENDING ACTION", "12345", "123456789", "0.01"],
            ["APPLE INC", "AAPL", "037833100", "7.10"],
        ]
    )
    members = parse_spy_holdings(xlsx)
    assert [m.ticker for m in members] == ["BRK-B", "AAPL"]
    assert members[0].name == "Berkshire Hathaway Inc Cl B"
    assert members[0].weight == pytest.approx(1.75)
    assert members[1].weight == pytest.approx(7.10)

    bad_xxe = _build_xlsx([["Name", "Ticker", "Identifier", "Weight"]], inject_dtd=True)
    with pytest.raises(IndexFetchError):
        parse_spy_holdings(bad_xxe)

    no_header = _build_xlsx([["Foo", "Bar"]])
    with pytest.raises(IndexFetchError):
        parse_spy_holdings(no_header)


def test_fetch_sp500_uses_neutral_agent_falls_back_to_spy_and_checks_bounds() -> None:
    """Verify Wikipedia -> SPY fallback, neutral User-Agent, and 480-520 sanity bounds."""
    spy_rows = [["Name", "Ticker", "Identifier", "Weight"]] + [
        [f"CO {i}", f"S{i:03d}X", f"00000{i:04d}", "0.20"] for i in range(MIN_MEMBERS + 5)
    ]
    transport = _RouteTransport(
        {
            # Wikipedia returns too few rows -> must reject and fall back to SPY XLSX.
            WIKIPEDIA_URL: HttpResponse(200, _synthetic_wiki_rows(10).encode("utf-8")),
            SPY_HOLDINGS_URL: HttpResponse(200, _build_xlsx(spy_rows)),
        }
    )
    members, source = fetch_sp500(transport=transport)
    assert len(members) == MIN_MEMBERS + 5
    assert "State Street SPY holdings" in source
    assert all(h["User-Agent"] == INDEX_USER_AGENT for h in transport.headers_seen)

    # Both sources failing raises IndexFetchError.
    failing = _RouteTransport(
        {
            WIKIPEDIA_URL: HttpResponse(503, b"down"),
            SPY_HOLDINGS_URL: HttpResponse(404, b"missing"),
        }
    )
    with pytest.raises(IndexFetchError):
        fetch_sp500(transport=failing)
