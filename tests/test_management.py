"""Offline unit tests for SEC 8-K events, Form 4 insider trades, and proxy PvP."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from focused_financial.engine.config import AppConfig
from focused_financial.engine.filings import SUBMISSIONS_EXTRA_URL
from focused_financial.engine.judgment import review_due
from focused_financial.engine.management import (
    MANAGEMENT_VERSION,
    extract_8k_events,
    extract_form4_trades,
    extract_proxy_pvp,
    load_management_record,
    parse_form4_xml,
)
from focused_financial.engine.paths import PathResolveContext, resolve_runtime_paths
from focused_financial.engine.sec_client import HttpResponse, SecClient

_CIK = 320193
_TODAY = date(2026, 6, 15)


class _RouteTransport:
    """In-memory URL-routed HTTP transport supporting text, JSON, and error statuses."""

    def __init__(self, routes: Mapping[str, Any]) -> None:
        self._routes = dict(routes)
        self.requested_urls: list[str] = []

    def get(
        self,
        url: str,
        headers: Mapping[str, str],
        timeout: float,
    ) -> HttpResponse:
        """Return routed payload bytes or HTTP 404 when unregistered."""
        _ = (headers, timeout)
        self.requested_urls.append(url)
        if url not in self._routes:
            return HttpResponse(404, b"not found")
        entry = self._routes[url]
        if isinstance(entry, tuple):
            status, body = entry
            return HttpResponse(int(status), str(body).encode("utf-8"))
        if isinstance(entry, str):
            return HttpResponse(200, entry.encode("utf-8"))
        return HttpResponse(200, json.dumps(entry).encode("utf-8"))


def _make_client(tmp_path: Path, routes: Mapping[str, Any]) -> tuple[SecClient, _RouteTransport]:
    """Create an offline SecClient backed by in-memory URL fixtures."""
    paths = resolve_runtime_paths(PathResolveContext(frozen=False, env={}, source_root=tmp_path))
    cfg = AppConfig(paths=paths, edgar_identity="Analyst analyst@example.com")
    transport = _RouteTransport(routes)
    client = SecClient(
        cfg,
        transport=transport,
        clock=lambda: 1.0,
        sleeper=lambda _: None,
    )
    return client, transport


def _archive(acc: str, doc: str) -> str:
    """Build an expected SEC archive URL for test fixture routing."""
    return f"https://www.sec.gov/Archives/edgar/data/{_CIK}/{acc.replace('-', '')}/{doc}"


def _form4_xml(
    owner: str,
    transactions: list[tuple[str, str, float, float | None]],
    *,
    title: str = "",
    is_director: bool = False,
    plan_mode: str = "",
) -> str:
    """Build a minimal SEC Form 4 XML document for offline parsing tests."""
    tx_blocks = []
    for code, tx_date, shares, price in transactions:
        price_xml = (
            f"<transactionPricePerShare><value>{price}</value></transactionPricePerShare>"
            if price is not None
            else ""
        )
        tx_blocks.append(
            "<nonDerivativeTransaction>"
            f"<transactionDate><value>{tx_date}</value></transactionDate>"
            f"<transactionCoding><transactionCode>{code}</transactionCode></transactionCoding>"
            "<transactionAmounts>"
            f"<transactionShares><value>{shares}</value></transactionShares>"
            f"{price_xml}"
            "</transactionAmounts>"
            "</nonDerivativeTransaction>"
        )
    foot_xml = (
        "<footnotes><footnote id='F1'>"
        "Sold pursuant to a Rule 10b5-1 trading plan adopted in 2025."
        "</footnote></footnotes>"
        if plan_mode == "footnote"
        else ""
    )
    dir_flag = "1" if is_director else "0"
    off_flag = "1" if title else "0"
    plan_flag = "1" if plan_mode == "flag" else "0"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<ownershipDocument>"
        f"<aff10b5One>{plan_flag}</aff10b5One>"
        "<reportingOwner>"
        f"<reportingOwnerId><rptOwnerName>{owner}</rptOwnerName></reportingOwnerId>"
        "<reportingOwnerRelationship>"
        f"<isDirector>{dir_flag}</isDirector>"
        f"<isOfficer>{off_flag}</isOfficer>"
        f"<officerTitle>{title}</officerTitle>"
        "</reportingOwnerRelationship>"
        "</reportingOwner>"
        f"<nonDerivativeTable>{''.join(tx_blocks)}</nonDerivativeTable>"
        f"{foot_xml}"
        "</ownershipDocument>"
    )


def _sample_pvp_html() -> str:
    """Build an iXBRL DEF 14A Pay-versus-Performance fragment with two fiscal years."""
    return """
    <html><body>
    <ix:header>
      <xbrli:context id="c2025">
        <xbrli:period><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period>
      </xbrli:context>
      <xbrli:context id="c2025_jane">
        <xbrli:period><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period>
        <xbrli:entity><xbrli:segment>
          <xbrldi:explicitMember dimension="ecd:IndividualAxis">
            co:JaneMember
          </xbrldi:explicitMember>
        </xbrli:segment></xbrli:entity>
      </xbrli:context>
      <xbrli:context id="c2025_bob">
        <xbrli:period><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period>
        <xbrli:entity><xbrli:segment>
          <xbrldi:explicitMember dimension="ecd:IndividualAxis">
            co:BobMember
          </xbrldi:explicitMember>
        </xbrli:segment></xbrli:entity>
      </xbrli:context>
      <xbrli:context id="c2024">
        <xbrli:period><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period>
      </xbrli:context>
      <xbrli:context id="c2024_bob">
        <xbrli:period><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period>
        <xbrli:entity><xbrli:segment>
          <xbrldi:explicitMember dimension="ecd:IndividualAxis">
            co:BobMember
          </xbrldi:explicitMember>
        </xbrli:segment></xbrli:entity>
      </xbrli:context>
      <xbrli:context id="c2025_other_dim">
        <xbrli:period><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period>
        <xbrli:entity><xbrli:segment>
          <xbrldi:explicitMember dimension="us-gaap:StatementBusinessSegmentsAxis">
            co:SegA
          </xbrldi:explicitMember>
        </xbrli:segment></xbrli:entity>
      </xbrli:context>
      <xbrli:context id="c2025_stray_ni">
        <xbrli:period><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period>
      </xbrli:context>
    </ix:header>
    <ix:nonNumeric name="ecd:PeoName" contextRef="c2025_jane">Jane Doe</ix:nonNumeric>
    <ix:nonNumeric name="ecd:PeoName" contextRef="c2024_bob">Bob Smith</ix:nonNumeric>
    <ix:nonNumeric
      name="ecd:CoSelectedMeasureName" contextRef="c2025">Free Cash Flow</ix:nonNumeric>
    <ix:nonFraction
      name="ecd:PeoTotalCompAmt" contextRef="c2025_jane" scale="3">12,500</ix:nonFraction>
    <ix:nonFraction
      name="ecd:PeoActuallyPaidCompAmt" contextRef="c2025_jane"
      scale="3" sign="-">4,200</ix:nonFraction>
    <ix:nonFraction
      name="ecd:PeoTotalCompAmt" contextRef="c2025_bob"
      format="ixt:fixed-zero">-</ix:nonFraction>
    <ix:nonFraction
      name="ecd:PeoActuallyPaidCompAmt" contextRef="c2025_bob"
      format="ixt:fixed-zero">-</ix:nonFraction>
    <ix:nonFraction
      name="ecd:NonPeoNeoAvgTotalCompAmt" contextRef="c2025" scale="3">4,100</ix:nonFraction>
    <ix:nonFraction
      name="ecd:NonPeoNeoAvgCompActuallyPaidAmt" contextRef="c2025"
      scale="3">3,900</ix:nonFraction>
    <ix:nonFraction
      name="ecd:TotalShareholderRtnAmt" contextRef="c2025">148.50</ix:nonFraction>
    <ix:nonFraction
      name="ecd:PeerGroupTotalShareholderRtnAmt" contextRef="c2025">132.10</ix:nonFraction>
    <ix:nonFraction
      name="ecd:CoSelectedMeasureAmt" contextRef="c2025" scale="6">850</ix:nonFraction>
    <ix:nonFraction
      name="us-gaap:NetIncomeLoss" contextRef="c2025" scale="6">920</ix:nonFraction>
    <ix:nonFraction
      name="us-gaap:NetIncomeLoss" contextRef="c2025_stray_ni" scale="6">99999</ix:nonFraction>
    <ix:nonFraction
      name="ecd:TotalShareholderRtnAmt" contextRef="c2025_other_dim">777.00</ix:nonFraction>
    <ix:nonFraction
      name="ecd:PeoTotalCompAmt" contextRef="c2024_bob" scale="3">11,000</ix:nonFraction>
    <ix:nonFraction
      name="ecd:PeoActuallyPaidCompAmt" contextRef="c2024_bob" scale="3">15,400</ix:nonFraction>
    <ix:nonFraction
      name="ecd:TotalShareholderRtnAmt" contextRef="c2024">125.00</ix:nonFraction>
    <ix:nonFraction
      name="ecd:PeerGroupTotalShareholderRtnAmt" contextRef="c2024">118.00</ix:nonFraction>
    </body></html>
    """


def test_extract_8k_events_classifies_all_items_and_filters_false_positives(
    tmp_path: Path,
) -> None:
    """Verify 8-K item 5.02/4.01/4.02/2.01 tagging, false-positive filters, and pagination."""
    archive_file = "CIK0000320193-submissions-001.json"
    submissions = {
        "name": "Acme Platforms, Inc.",
        "filings": {
            "recent": {
                "form": ["8-K", "8-K", "8-K", "8-K", "8-K"],
                "accessionNumber": [
                    "0000320193-26-000010",
                    "0000320193-26-000009",
                    "0000320193-26-000008",
                    "0000320193-25-000007",
                    "0000320193-25-000006",
                ],
                "filingDate": [
                    "2026-05-10",
                    "2026-04-02",
                    "2026-02-18",
                    "2025-11-05",
                    "2025-08-20",
                ],
                "primaryDocument": [
                    "ceo_exit.htm",
                    "director_join.htm",
                    "comp_plan.htm",
                    "auditor_restate.htm",
                    "missing_8k.htm",
                ],
                "items": [
                    ["5.02", "9.01"],
                    "5.02",
                    ["5.02"],
                    ["4.01", "4.02"],
                    ["2.01"],
                ],
            },
            "files": [{"name": archive_file}],
        },
    }
    archive_block = {
        "form": ["8-K", "8-K"],
        "accessionNumber": ["0000320193-23-000005", "0000320193-19-000001"],
        "filingDate": ["2023-03-15", "2019-01-10"],
        "primaryDocument": ["deal.htm", "too_old.htm"],
        "items": [["2.01"], ["5.02"]],
    }
    routes: dict[str, Any] = {
        SUBMISSIONS_EXTRA_URL.format(name=archive_file): archive_block,
        _archive("0000320193-26-000010", "ceo_exit.htm"): (
            "<html><body><p>Item 5.02 Table of Contents</p>"
            "<p>Item 5.02 Departure of Directors or Certain Officers; Compensatory Arrangements "
            "of Certain Officers. On May 9, 2026, Hock E. Tan notified Acme Platforms, Inc. "
            "that he will retire as Chief Executive Officer effective December 31, 2026. "
            "SIGNATURES</p></body></html>"
        ),
        _archive("0000320193-26-000009", "director_join.htm"): (
            "<html><body><p>Item 5.02 Departure of Directors or Certain Officers; Compensatory "
            "Arrangements of Certain Officers. On April 1, 2026, the Board appointed Pat Lee, "
            "former Chief Executive Officer of Intuit Inc., as an independent director reporting "
            "to the CEO. SIGNATURES</p></body></html>"
        ),
        _archive("0000320193-26-000008", "comp_plan.htm"): (
            "<html><body><p>Item 5.02 Departure of Directors or Certain Officers; Compensatory "
            "Arrangements of Certain Officers. The Compensation Committee approved the annual "
            "cash bonus plan and performance stock awards for fiscal 2026. SIGNATURES</p>"
            "</body></html>"
        ),
        _archive("0000320193-25-000007", "auditor_restate.htm"): (
            "<html><body><p>Item 4.01 Changes in Registrant's Certifying Accountant. "
            "The Audit Committee dismissed OldAudit LLP on November 4, 2025.</p>"
            "<p>Item 4.02 Non-Reliance on Previously Issued Financial Statements or a Related "
            "Audit Report. Prior quarterly statements should not be relied upon. SIGNATURES</p>"
            "</body></html>"
        ),
        _archive("0000320193-23-000005", "deal.htm"): (
            "<html><body><p>Item 2.01 Completion of Acquisition or Disposition of Assets. "
            "Acme completed the acquisition of Beta Corp. for $2.1 billion in cash. SIGNATURES</p>"
            "</body></html>"
        ),
    }
    client, _ = _make_client(tmp_path, routes)
    events = extract_8k_events(client, _CIK, submissions, today=_TODAY)

    assert len(events) == 6
    assert events[0]["tags"] == ["CEO"]
    assert "Hock E. Tan notified Acme Platforms, Inc." in events[0]["summary"]
    assert events[1]["tags"] == ["Director"]
    assert "CEO" not in events[1]["tags"]
    assert events[2]["tags"] == ["Compensation"]
    assert events[3]["tags"] == ["Auditor change", "Restatement"]
    assert events[4]["tags"] == ["Acquisition or disposal"]
    assert events[4]["summary"].startswith("(could not be read:")
    assert events[5]["date"] == "2023-03-15"
    assert events[5]["tags"] == ["Acquisition or disposal"]


def test_parse_form4_xml_open_market_10b5_1_and_xxe_guard() -> None:
    """Verify Form 4 XML parses P/S open-market trades, detects 10b5-1, and blocks XXE."""
    buy_xml = _form4_xml(
        "Jane Doe",
        [
            ("P", "2026-05-01", 2000.0, 150.0),
            ("A", "2026-05-01", 5000.0, 0.0),
        ],
        title="Chief Executive Officer",
    )
    buy_trades = parse_form4_xml(buy_xml, filing_date="2026-05-02", url="https://sec.gov/buy")
    assert len(buy_trades) == 1
    assert buy_trades[0]["code"] == "P"
    assert buy_trades[0]["ceo"] is True
    assert buy_trades[0]["plan"] is False
    assert buy_trades[0]["value"] == pytest.approx(300_000.0)

    footnote_plan_xml = _form4_xml(
        "Sam CFO",
        [("S", "2026-05-10", 1000.0, 200.0)],
        title="Chief Financial Officer",
        plan_mode="footnote",
    )
    plan_trades = parse_form4_xml(
        footnote_plan_xml,
        filing_date="2026-05-11",
        url="https://sec.gov/plan",
    )
    assert len(plan_trades) == 1
    assert plan_trades[0]["plan"] is True
    assert plan_trades[0]["ceo"] is False

    xxe_xml = '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "bad">]><ownershipDocument/>'
    assert parse_form4_xml(xxe_xml, filing_date="2026-05-01", url="https://sec.gov/xxe") == []
    assert parse_form4_xml("<broken", filing_date="2026-05-01", url="https://sec.gov/bad") == []


def test_extract_form4_trades_separates_planned_and_discretionary_sales(tmp_path: Path) -> None:
    """Verify Form 4 aggregation strips XSL view prefixes and separates 10b5-1 sales."""
    submissions = {
        "filings": {
            "recent": {
                "form": ["4", "4", "4", "4"],
                "accessionNumber": [
                    "0000320193-26-000101",
                    "0000320193-26-000102",
                    "0000320193-26-000103",
                    "0000320193-24-000001",
                ],
                "filingDate": ["2026-05-20", "2026-05-15", "2026-04-10", "2024-01-10"],
                "primaryDocument": [
                    "xslF345X05/form4_buy.xml",
                    "xslF345X05/form4_planned.xml",
                    "form4_discretionary.xml",
                    "form4_stale.xml",
                ],
                "items": ["", "", "", ""],
            }
        }
    }
    routes = {
        _archive("0000320193-26-000101", "form4_buy.xml"): _form4_xml(
            "Jane Doe",
            [("P", "2026-05-19", 1000.0, 120.0)],
            title="CEO",
        ),
        _archive("0000320193-26-000102", "form4_planned.xml"): _form4_xml(
            "Jane Doe",
            [
                ("S", "2026-05-14", 500.0, 100.0),
                ("S", "2026-05-14", 500.0, 110.0),
            ],
            title="CEO",
            plan_mode="flag",
        ),
        _archive("0000320193-26-000103", "form4_discretionary.xml"): _form4_xml(
            "Pat Director",
            [("S", "2026-04-09", 400.0, 200.0)],
            is_director=True,
        ),
    }
    client, transport = _make_client(tmp_path, routes)
    summary = extract_form4_trades(client, _CIK, submissions, today=_TODAY)

    assert summary["filings"] == 3
    assert summary["checked"] == 3
    assert summary["truncated"] is False
    assert summary["buy_value"] == pytest.approx(120_000.0)
    assert summary["sell_value"] == pytest.approx(185_000.0)
    assert summary["planned_sell_value"] == pytest.approx(105_000.0)
    assert summary["discretionary_sell_value"] == pytest.approx(80_000.0)
    assert summary["ceo_buy_value"] == pytest.approx(120_000.0)
    assert summary["ceo_sell_value"] == pytest.approx(105_000.0)
    assert summary["buyers"] == 1
    assert summary["sellers"] == 2
    assert len(summary["purchases"]) == 1
    assert len(summary["sales"]) == 2
    assert summary["sales"][0]["price"] == pytest.approx(105.0)
    assert any(url.endswith("/form4_buy.xml") for url in transport.requested_urls)
    assert summary["purchases"][0]["url"].endswith("/xslF345X05/form4_buy.xml")


def test_extract_proxy_pvp_parses_ixbrl_newest_first_with_scale_and_sign() -> None:
    """Verify iXBRL ecd: Pay-versus-Performance rows, scale/sign, and context scoping."""
    assert extract_proxy_pvp(None) == []
    assert extract_proxy_pvp("<html><body>No PvP tags here.</body></html>") == []

    rows = extract_proxy_pvp(_sample_pvp_html())
    assert [row["year_end"] for row in rows] == ["2025-12-31", "2024-12-31"]

    fy25 = rows[0]
    assert fy25["measure_name"] == "Free Cash Flow"
    assert fy25["measure"] == pytest.approx(850_000_000.0)
    assert fy25["tsr"] == pytest.approx(148.50)
    assert fy25["peer_tsr"] == pytest.approx(132.10)
    assert fy25["net_income"] == pytest.approx(920_000_000.0)
    assert fy25["neo_total"] == pytest.approx(4_100_000.0)
    assert fy25["neo_paid"] == pytest.approx(3_900_000.0)
    assert len(fy25["peos"]) == 1
    assert fy25["peos"][0] == {
        "name": "Jane Doe",
        "total": pytest.approx(12_500_000.0),
        "paid": pytest.approx(-4_200_000.0),
    }

    fy24 = rows[1]
    assert fy24["peos"] == [
        {
            "name": "Bob Smith",
            "total": pytest.approx(11_000_000.0),
            "paid": pytest.approx(15_400_000.0),
        }
    ]
    assert fy24["tsr"] == pytest.approx(125.0)
    assert fy24["peer_tsr"] == pytest.approx(118.0)


def test_load_management_record_end_to_end_and_review_due_integration(tmp_path: Path) -> None:
    """Verify load_management_record assembles JSON-safe output and feeds review_due."""
    submissions = {
        "name": "Acme Corp.",
        "filings": {
            "recent": {
                "form": ["8-K", "4"],
                "accessionNumber": ["0000320193-26-000201", "0000320193-26-000202"],
                "filingDate": ["2026-06-01", "2026-05-25"],
                "primaryDocument": ["cfo_8k.htm", "f4.xml"],
                "items": [["5.02"], []],
            }
        },
    }
    routes = {
        _archive("0000320193-26-000201", "cfo_8k.htm"): (
            "<html><body><p>Item 5.02 Departure of Directors or Certain Officers; Compensatory "
            "Arrangements of Certain Officers. On May 30, 2026, Chris Reed resigned as Chief "
            "Financial Officer of Acme Corp. SIGNATURES</p></body></html>"
        ),
        _archive("0000320193-26-000202", "f4.xml"): _form4_xml(
            "Chris Reed",
            [("P", "2026-05-24", 100.0, 50.0)],
            title="CFO",
        ),
    }
    client, _ = _make_client(tmp_path, routes)
    record = load_management_record(client, _CIK, submissions, _sample_pvp_html(), today=_TODAY)

    assert record["version"] == MANAGEMENT_VERSION
    assert isinstance(record["fetched_at"], str) and record["fetched_at"]
    assert record["errors"] == []
    assert len(record["events"]) == 1
    assert record["events"][0]["tags"] == ["CFO"]
    assert record["insiders"]["buy_value"] == pytest.approx(5_000.0)
    assert len(record["pvp"]) == 2
    assert json.loads(json.dumps(record))["version"] == MANAGEMENT_VERSION

    due, reasons = review_due(
        {"reviewed_at": "2026-01-15T10:00:00+00:00", "basis": "10K:1", "data": {}},
        current_basis="10K:1",
        events=record["events"],
        today=_TODAY,
    )
    assert due is True
    assert any("CFO 8-K event" in reason for reason in reasons)


def test_load_management_record_captures_overflow_sec_errors_gracefully(tmp_path: Path) -> None:
    """Verify transient SEC overflow errors populate record['errors'] without dropping PvP."""
    bad_archive = "CIK0000320193-submissions-bad.json"
    submissions = {
        "name": "Acme Corp.",
        "filings": {
            "recent": {
                "form": ["10-Q"],
                "accessionNumber": ["0000320193-26-000300"],
                "filingDate": ["2026-06-01"],
                "primaryDocument": ["q.htm"],
                "items": [[]],
            },
            "files": [{"name": bad_archive}],
        },
    }
    client, _ = _make_client(
        tmp_path, {SUBMISSIONS_EXTRA_URL.format(name=bad_archive): (500, "err")}
    )
    record = load_management_record(client, _CIK, submissions, _sample_pvp_html(), today=_TODAY)

    assert len(record["errors"]) == 2
    assert record["events"] == []
    assert record["insiders"] is None
    assert len(record["pvp"]) == 2
