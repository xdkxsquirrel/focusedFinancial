"""Unit tests for SEC FilingSummary.xml and R-page HTML statement parsing."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from pathlib import Path

from focused_financial.engine.config import AppConfig
from focused_financial.engine.filings import Filing
from focused_financial.engine.paths import PathResolveContext, resolve_runtime_paths
from focused_financial.engine.sec_client import HttpResponse, SecClient
from focused_financial.engine.statements import (
    find_statement,
    parse_header_date,
    parse_number,
    parse_r_file,
    statement_period,
)

SAMPLE_SUMMARY_XML = """<?xml version="1.0" encoding="UTF-8"?>
<FilingSummary>
  <MyReports>
    <Report>
      <ShortName>Consolidated Balance Sheets (Parenthetical)</ShortName>
      <MenuCategory>Statements</MenuCategory>
      <HtmlFileName>R3.htm</HtmlFileName>
    </Report>
    <Report>
      <ShortName>Consolidated Balance Sheets</ShortName>
      <MenuCategory>Statements</MenuCategory>
      <HtmlFileName>R2.htm</HtmlFileName>
    </Report>
    <Report>
      <ShortName>Consolidated Statements of Cash Flows</ShortName>
      <MenuCategory>Statements</MenuCategory>
      <HtmlFileName>R5.htm</HtmlFileName>
    </Report>
  </MyReports>
</FilingSummary>
"""

SAMPLE_BALANCE_HTML = """
<table class="report">
  <tr>
    <th class="tl" colspan="2">
      <strong>Consolidated Balance Sheets - USD ($)</strong><br/>$ in Millions
    </th>
    <th class="th">Dec. 31, 2025</th>
    <th class="th">Dec. 31, 2024</th>
  </tr>
  <tr class="re">
    <td class="pl">
      <a onclick="top.Show.showAR(this,'defref_us-gaap_LongTermDebt',window);">
        Long-term debt<sup>[1]</sup>
      </a>
    </td>
    <td class="fn">[1]</td>
    <td class="nump">$ 4,250.5</td>
    <td class="nump">3,800.0</td>
  </tr>
  <tr class="reu">
    <td class="pl">
      <a onclick="top.Show.showAR(this,'defref_acme_TotalBorrowings',window);">
        Total borrowings
      </a>
    </td>
    <td class="fn"></td>
    <td class="nump">4,250.5</td>
    <td class="nump">—</td>
  </tr>
  <tr class="ro">
    <td class="pl">
      <a onclick="top.Show.showAR(this,'defref_acme_BusinessGroupAxis=acme_FinanceMember',window);">
        Finance Division
      </a>
    </td>
    <td class="fn"></td>
    <td class="text"></td>
    <td class="text"></td>
  </tr>
  <tr class="re">
    <td class="pl">
      <a onclick="top.Show.showAR(this,'defref_us-gaap_ShortTermBorrowings',window);">
        Short-term borrowings
      </a>
    </td>
    <td class="fn"></td>
    <td class="nump">(120)</td>
    <td class="nump">100</td>
  </tr>
</table>
"""

SAMPLE_CASHFLOW_HTML = """
<table class="report">
  <tr>
    <th class="tl" rowspan="2">Consolidated Statements of Cash Flows<br/>$ in Thousands</th>
    <th class="th" colspan="2">9 Months Ended</th>
  </tr>
  <tr>
    <th class="th">September 30, 2026</th>
    <th class="th">September 30, 2025</th>
  </tr>
  <tr class="re">
    <td class="pl">
      <a onclick="showAR('defref_us-gaap_NetCashProvidedByUsedInOperatingActivities');">
        Operating cash flow
      </a>
    </td>
    <td class="nump">12,500</td>
    <td class="nump">11,000</td>
  </tr>
  <tr class="ro">
    <td class="pl">
      <a onclick="showAR('defref_us-gaap_PaymentsToAcquirePropertyPlantAndEquipment');">
        Capital expenditures
      </a>
    </td>
    <td class="num">(2,100)</td>
    <td class="num">(1,900)</td>
  </tr>
</table>
"""


class _TextRouteTransport:
    """Offline URL-to-text transport serving FilingSummary.xml and R-page fixtures."""

    def __init__(self, routes: Mapping[str, str]) -> None:
        self._routes = dict(routes)

    def get(
        self,
        url: str,
        headers: Mapping[str, str],
        timeout: float,
    ) -> HttpResponse:
        """Return 200 UTF-8 body for known URLs or 404 otherwise."""
        _ = (headers, timeout)
        if url not in self._routes:
            return HttpResponse(404, b"not found")
        return HttpResponse(200, self._routes[url].encode("utf-8"))


def test_parse_header_date_and_accounting_numbers() -> None:
    """Verify date parsing across abbreviated/full months and accounting number signs."""
    assert parse_header_date("Sep. 28, 2026") == date(2026, 9, 28)
    assert parse_header_date("December 31, 2025") == date(2025, 12, 31)
    assert parse_header_date("No Date Here") is None

    assert parse_number("$ 1,234.50") == 1234.5
    assert parse_number("(450.25)") == -450.25
    assert parse_number("\u2014") is None
    assert parse_number("-") is None
    assert parse_number("") is None


def test_parse_r_file_scaling_concepts_totals_and_segments() -> None:
    """Verify balance-sheet scale, footnote colspan, concepts, total flag, and segments."""
    stmt = parse_r_file(SAMPLE_BALANCE_HTML, url="https://sec.gov/R2.htm", kind="balance")

    assert stmt.scale == 1e6
    assert len(stmt.columns) == 2
    assert statement_period(stmt) == date(2025, 12, 31)
    assert statement_period(stmt, prefer_latest=False) == date(2024, 12, 31)
    assert stmt.column_index(date(2025, 12, 31)) == 0

    assert len(stmt.rows) == 3
    ltd, total_row, seg_row = stmt.rows
    assert ltd.qname == "us-gaap:LongTermDebt"
    assert ltd.is_standard is True
    assert ltd.label == "Long-term debt"
    assert ltd.values == (4_250_500_000.0, 3_800_000_000.0)
    assert ltd.segments == ()

    assert total_row.qname == "acme:TotalBorrowings"
    assert total_row.is_standard is False
    assert total_row.is_total is True
    assert total_row.values == (4_250_500_000.0, None)

    assert seg_row.segments[0].axis == "acme:BusinessGroupAxis"
    assert seg_row.segments[0].member == "acme:FinanceMember"
    assert seg_row.values == (-120_000_000.0, 100_000_000.0)


def test_find_statement_skips_parenthetical_and_parses_multi_row_headers(tmp_path: Path) -> None:
    """Verify find_statement picks face tables over parentheticals and parses month spans."""
    filing = Filing(
        100,
        "10-Q",
        "0000000100-26-000055",
        date(2026, 11, 1),
        date(2026, 9, 30),
        "q.htm",
    )
    base = filing.directory_url
    routes = {
        f"{base}FilingSummary.xml": SAMPLE_SUMMARY_XML,
        f"{base}R2.htm": SAMPLE_BALANCE_HTML,
        f"{base}R5.htm": SAMPLE_CASHFLOW_HTML,
    }
    paths = resolve_runtime_paths(PathResolveContext(frozen=False, env={}, source_root=tmp_path))
    client = SecClient(
        AppConfig(paths=paths, edgar_identity="Analyst analyst@example.com"),
        transport=_TextRouteTransport(routes),
        clock=lambda: 1.0,
        sleeper=lambda _: None,
    )

    bal = find_statement(client, filing, "balance")
    assert bal is not None
    assert bal.url.endswith("R2.htm")

    cf = find_statement(client, filing, "cashflow")
    assert cf is not None
    assert cf.scale == 1e3
    assert cf.columns[0].months == 9
    assert cf.column_index(date(2026, 9, 30), months=9) == 0
    assert cf.rows[1].values == (-2_100_000.0, -1_900_000.0)
    assert find_statement(client, filing, "income") is None
