"""Unit tests for TTM free cash flow extraction from SEC statements and XBRL facts."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from focused_financial.engine.cashflow import (
    cash_flow_from_facts,
    cash_flow_from_statements,
)
from focused_financial.engine.config import AppConfig
from focused_financial.engine.filings import Filing
from focused_financial.engine.paths import PathResolveContext, resolve_runtime_paths
from focused_financial.engine.sec_client import HttpResponse, SecClient
from focused_financial.engine.xbrl import CompanyFacts

_SUMMARY_XML = """<?xml version="1.0"?>
<FilingSummary><MyReports>
  <Report>
    <ShortName>Consolidated Statements of Cash Flows</ShortName>
    <MenuCategory>Statements</MenuCategory>
    <HtmlFileName>R5.htm</HtmlFileName>
  </Report>
</MyReports></FilingSummary>"""


class _RoutedTransport:
    """Offline HTTP transport mapping exact SEC URLs to HTML/XML fixtures."""

    def __init__(self, routes: dict[str, str]) -> None:
        self._routes = routes

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
        del headers, timeout
        if url in self._routes:
            return HttpResponse(200, self._routes[url].encode("utf-8"))
        return HttpResponse(404, b"Not Found")


def _client(tmp_path: Path, routes: dict[str, str]) -> SecClient:
    """Create an offline SecClient wired to routed cash-flow fixtures."""
    paths = resolve_runtime_paths(PathResolveContext(frozen=False, env={}, source_root=tmp_path))
    return SecClient(
        AppConfig(paths=paths, edgar_identity="Test User test@example.com"),
        transport=_RoutedTransport(routes),
        clock=lambda: 1.0,
        sleeper=lambda _: None,
    )


def _filing(form: str, acc: str, report_dt: date) -> Filing:
    """Build a minimal Filing fixture for CIK 1000."""
    return Filing(1000, form, acc, report_dt, report_dt, "doc.htm")


def _cf_html(months_hdr: str, dates_hdr: list[str], body_rows: list[str]) -> str:
    """Render a minimal SEC R-page cash-flow table in millions."""
    dcells = "".join(f"<th>{d}</th>" for d in dates_hdr)
    return (
        "<table>"
        f'<tr><th class="tl" rowspan="2">Consolidated Statements of Cash Flows - USD ($) '
        f'$ in Millions</th><th colspan="{len(dates_hdr)}">{months_hdr}</th></tr>'
        f"<tr>{dcells}</tr>"
        f"{''.join(body_rows)}"
        "</table>"
    )


def _row(prefix: str, concept: str, label: str, vals: list[str]) -> str:
    """Render one R-page cash-flow body row."""
    cells = "".join(f'<td class="nump">{v}</td>' for v in vals)
    return (
        f'<tr><td class="pl"><a onclick="show(\'defref_{prefix}_{concept}\');">{label}</a></td>'
        f"{cells}</tr>"
    )


def _flow(
    val: float,
    start: str,
    end: str,
    form: str = "10-K",
    filed: str = "2026-02-15",
) -> dict[str, Any]:
    """Build one XBRL duration fact dict."""
    return {"val": val, "start": start, "end": end, "form": form, "filed": filed}


def _xbrl_doc(items: dict[str, list[dict[str, Any]]]) -> CompanyFacts:
    """Build a CompanyFacts fixture from {concept: [fact_dict, ...]}."""
    return CompanyFacts(
        {
            "cik": 1000,
            "entityName": "Acme Corp",
            "facts": {"us-gaap": {k: {"units": {"USD": v}} for k, v in items.items()}},
        }
    )


def test_10k_only_fcf_includes_software_capex_and_ignores_asset_sales(tmp_path: Path) -> None:
    """Verify 10-K FCF sums PP&E + software capex, extracts SBC, and never nets proceeds."""
    tenk = _filing("10-K", "0001-26-000001", date(2025, 12, 31))
    html = _cf_html(
        "12 Months Ended",
        ["Dec. 31, 2025", "Dec. 31, 2024"],
        [
            _row("us-gaap", "ShareBasedCompensation", "Stock-based compensation", ["120", "100"]),
            _row(
                "us-gaap",
                "NetCashProvidedByUsedInOperatingActivities",
                "Operating cash flows",
                ["1,000", "900"],
            ),
            _row(
                "us-gaap",
                "PaymentsToAcquirePropertyPlantAndEquipment",
                "Purchases of property and equipment",
                ["(200)", "(180)"],
            ),
            _row(
                "us-gaap",
                "PaymentsToDevelopSoftware",
                "Capitalized internal-use software",
                ["(50)", "(40)"],
            ),
            _row(
                "us-gaap",
                "ProceedsFromSaleOfPropertyPlantAndEquipment",
                "Proceeds from sales of property",
                ["75", "20"],
            ),
            _row(
                "us-gaap",
                "NetCashProvidedByUsedInInvestingActivities",
                "Net cash used in investing",
                ["(175)", "(200)"],
            ),
        ],
    )
    client = _client(
        tmp_path,
        {
            f"{tenk.directory_url}FilingSummary.xml": _SUMMARY_XML,
            f"{tenk.directory_url}R5.htm": html,
        },
    )
    res = cash_flow_from_statements(client, tenk, None)

    assert res is not None
    assert res.window.is_fy_only is True
    assert res.cfo is not None and res.cfo.ttm == pytest.approx(1_000_000_000.0)
    assert res.capex_total == pytest.approx(250_000_000.0)
    assert res.fcf == pytest.approx(750_000_000.0)
    assert res.sbc is not None and res.sbc.ttm == pytest.approx(120_000_000.0)
    assert len(res.capex_lines) == 2
    assert len(res.annual) == 2 and res.annual[0].fy_end == "2025-12-31"


def test_10k_plus_10q_ttm_math_and_mixed_capex_conservative_reserve(tmp_path: Path) -> None:
    """Verify FY + YTD - prior YTD roll-forward and conservative FY + YTD mixed-capex reserve."""
    tenk = _filing("10-K", "0001-26-000001", date(2025, 12, 31))
    tenq = _filing("10-Q", "0001-26-000002", date(2026, 6, 30))
    k_html = _cf_html(
        "12 Months Ended",
        ["Dec. 31, 2025"],
        [
            _row("us-gaap", "ShareBasedCompensation", "Share-based compensation", ["100"]),
            _row("us-gaap", "NetCashProvidedByUsedInOperatingActivities", "CFO", ["1,000"]),
            _row("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment", "Capex", ["(200)"]),
            _row("acme", "CapexAndOther", "Purchases of equipment and other assets", ["(40)"]),
            _row("us-gaap", "NetCashProvidedByUsedInInvestingActivities", "Investing", ["(240)"]),
        ],
    )
    q_html = _cf_html(
        "6 Months Ended",
        ["Jun. 30, 2026", "Jun. 30, 2025"],
        [
            _row("us-gaap", "ShareBasedCompensation", "Share-based compensation", ["60", "50"]),
            _row("us-gaap", "NetCashProvidedByUsedInOperatingActivities", "CFO", ["600", "450"]),
            _row(
                "us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment", "Capex", ["(120)", "(90)"]
            ),
            _row(
                "acme",
                "CapexAndOther",
                "Purchases of equipment and other assets",
                ["(25)", "(15)"],
            ),
            _row(
                "us-gaap",
                "NetCashProvidedByUsedInInvestingActivities",
                "Investing",
                ["(145)", "(105)"],
            ),
        ],
    )
    client = _client(
        tmp_path,
        {
            f"{tenk.directory_url}FilingSummary.xml": _SUMMARY_XML,
            f"{tenk.directory_url}R5.htm": k_html,
            f"{tenq.directory_url}FilingSummary.xml": _SUMMARY_XML,
            f"{tenq.directory_url}R5.htm": q_html,
        },
    )
    res = cash_flow_from_statements(client, tenk, tenq)

    assert res is not None
    assert res.window.is_fy_only is False
    assert res.window.ytd_months == 6
    # CFO TTM = 1000 + 600 - 450 = 1150M
    assert res.cfo is not None and res.cfo.ttm == pytest.approx(1_150_000_000.0)
    # Standard Capex TTM = 200 + 120 - 90 = 230M; Mixed line reserved = 40 + 25 = 65M -> 295M
    assert res.capex_total == pytest.approx(295_000_000.0)
    assert res.fcf == pytest.approx(855_000_000.0)
    assert res.sbc is not None and res.sbc.ttm == pytest.approx(110_000_000.0)
    mixed_lines = [ln for ln in res.capex_lines if ln.is_mixed_capex]
    assert len(mixed_lines) == 1 and mixed_lines[0].ttm == pytest.approx(65_000_000.0)
    assert any("Mixed capital-spending" in w for w in res.warnings)


def test_xbrl_fallback_ttm_aggregate_dedup_and_missing_prior_blocker() -> None:
    """Verify cash_flow_from_facts rolls TTM, deduplicates productive-assets, and blocks gaps."""
    facts = _xbrl_doc(
        {
            "NetCashProvidedByUsedInOperatingActivities": [
                _flow(1000.0, "2025-01-01", "2025-12-31", "10-K", "2026-02-15"),
                _flow(600.0, "2026-01-01", "2026-06-30", "10-Q", "2026-08-01"),
                _flow(500.0, "2025-01-01", "2025-06-30", "10-Q", "2026-08-01"),
            ],
            "PaymentsToAcquirePropertyPlantAndEquipment": [
                _flow(150.0, "2025-01-01", "2025-12-31", "10-K", "2026-02-15"),
                _flow(80.0, "2026-01-01", "2026-06-30", "10-Q", "2026-08-01"),
                _flow(70.0, "2025-01-01", "2025-06-30", "10-Q", "2026-08-01"),
            ],
            "PaymentsToAcquireProductiveAssets": [
                _flow(220.0, "2025-01-01", "2025-12-31", "10-K", "2026-02-15"),
                _flow(120.0, "2026-01-01", "2026-06-30", "10-Q", "2026-08-01"),
                _flow(100.0, "2025-01-01", "2025-06-30", "10-Q", "2026-08-01"),
            ],
            "ShareBasedCompensation": [
                _flow(90.0, "2025-01-01", "2025-12-31", "10-K", "2026-02-15"),
                _flow(50.0, "2026-01-01", "2026-06-30", "10-Q", "2026-08-01"),
                _flow(45.0, "2025-01-01", "2025-06-30", "10-Q", "2026-08-01"),
            ],
        }
    )
    res = cash_flow_from_facts(facts)
    assert res is not None
    # CFO = 1100; Aggregate productive assets (240) > PP&E (160) -> aggregate wins with warning.
    assert res.cfo is not None and res.cfo.ttm == pytest.approx(1100.0)
    assert res.capex_total == pytest.approx(240.0)
    assert res.fcf == pytest.approx(860.0)
    assert res.sbc is not None and res.sbc.ttm == pytest.approx(95.0)
    assert any("productive assets" in w for w in res.warnings)

    # Missing prior-year YTD CFO blocks TTM computation.
    incomplete = _xbrl_doc(
        {
            "NetCashProvidedByUsedInOperatingActivities": [
                _flow(1000.0, "2025-01-01", "2025-12-31", "10-K", "2026-02-15"),
                _flow(600.0, "2026-01-01", "2026-06-30", "10-Q", "2026-08-01"),
            ],
            "PaymentsToAcquirePropertyPlantAndEquipment": [
                _flow(150.0, "2025-01-01", "2025-12-31", "10-K", "2026-02-15"),
            ],
        }
    )
    blocked = cash_flow_from_facts(incomplete)
    assert blocked is not None
    assert blocked.fcf is None
    assert any("Prior-year YTD" in b for b in blocked.blockers)


def test_missing_newer_10q_returns_none_to_trigger_fallback(tmp_path: Path) -> None:
    """Verify cash_flow_from_statements returns None if a newer 10-Q lacks an R-page."""
    tenk = _filing("10-K", "0001-26-000001", date(2025, 12, 31))
    tenq = _filing("10-Q", "0001-26-000002", date(2026, 3, 31))
    k_html = _cf_html(
        "12 Months Ended",
        ["Dec. 31, 2025"],
        [
            _row("us-gaap", "NetCashProvidedByUsedInOperatingActivities", "CFO", ["1,000"]),
            _row("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment", "Capex", ["(200)"]),
        ],
    )
    client = _client(
        tmp_path,
        {
            f"{tenk.directory_url}FilingSummary.xml": _SUMMARY_XML,
            f"{tenk.directory_url}R5.htm": k_html,
        },
    )
    assert cash_flow_from_statements(client, tenk, tenq) is None
