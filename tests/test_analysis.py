"""Offline end-to-end tests for analyze_company and zero-network recalculate_valuation."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from focused_financial.engine.analysis import (
    ENGINE_VERSION,
    AnalyzeContext,
    analyze_company,
    recalculate_valuation,
)
from focused_financial.engine.config import AppConfig
from focused_financial.engine.errors import AnalysisError
from focused_financial.engine.filings import SUBMISSIONS_URL, TICKERS_URL
from focused_financial.engine.market import MarketSnapshot
from focused_financial.engine.models import DecisionCode
from focused_financial.engine.paths import PathResolveContext, resolve_runtime_paths
from focused_financial.engine.screening_store import Store
from focused_financial.engine.sec_client import HttpResponse, SecClient
from focused_financial.engine.xbrl import COMPANY_FACTS_URL

_CIK = 100001
_ACC_10K = "0000100001-26-000010"
_ACC_PROXY = "0000100001-26-000020"
_TODAY = date(2026, 6, 15)


class _RouteTransport:
    """In-memory URL-routed SEC transport counting requests for cache assertions."""

    def __init__(self, routes: Mapping[str, Any]) -> None:
        self._routes = dict(routes)
        self.calls: list[str] = []

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
        """Serve JSON/HTML fixtures offline and record every HTTP call."""
        _ = (headers, timeout)
        self.calls.append(url)
        if url not in self._routes:
            return HttpResponse(404, b"not found")
        payload = self._routes[url]
        if isinstance(payload, str):
            return HttpResponse(200, payload.encode("utf-8"))
        return HttpResponse(200, json.dumps(payload).encode("utf-8"))


class _FakeMarketFetcher:
    """Offline MarketFetcher tracking call count for reuse-cache verification."""

    def __init__(self, snapshot: MarketSnapshot) -> None:
        self._snapshot = snapshot
        self.calls: list[str] = []

    def fetch(self, ticker: str) -> MarketSnapshot:
        """Record call and return configured snapshot."""
        self.calls.append(ticker)
        return self._snapshot


def _archive(acc: str, doc: str) -> str:
    """Build SEC archive document URL for fixture routing."""
    return f"https://www.sec.gov/Archives/edgar/data/{_CIK}/{acc.replace('-', '')}/{doc}"


def _annual_series(
    concept: str, values: list[tuple[int, float]], unit: str = "USD"
) -> dict[str, Any]:
    """Create a multi-year 10-K XBRL fact entry for CompanyFacts fixtures."""
    return {
        "units": {
            unit: [
                {
                    "start": f"{fy}-01-01",
                    "end": f"{fy}-12-31",
                    "val": val,
                    "form": "10-K",
                    "filed": f"{fy + 1}-02-20",
                    "fy": fy,
                    "fp": "FY",
                }
                for fy, val in values
            ]
        }
    }


def _instant_series(values: list[tuple[int, float]], unit: str = "USD") -> dict[str, Any]:
    """Create a multi-year balance-sheet instant XBRL fact entry."""
    return {
        "units": {
            unit: [
                {
                    "end": f"{fy}-12-31",
                    "val": val,
                    "form": "10-K",
                    "filed": f"{fy + 1}-02-20",
                    "fy": fy,
                    "fp": "FY",
                }
                for fy, val in values
            ]
        }
    }


def _company_facts_payload() -> dict[str, Any]:
    """Build 6-year US-GAAP CompanyFacts JSON for a clean, low-debt compounder."""
    years = [2020, 2021, 2022, 2023, 2024, 2025]
    revs = [(fy, 5_000e6 * (1.12**i)) for i, fy in enumerate(years)]
    ebits = [(fy, rev * 0.28) for fy, rev in revs]
    nis = [(fy, rev * 0.20) for fy, rev in revs]
    cfos = [(fy, rev * 0.24) for fy, rev in revs]
    capex = [(fy, rev * 0.04) for fy, rev in revs]
    sbc = [(fy, rev * 0.01) for fy, rev in revs]
    eqs = [(fy, 8_000e6 * (1.12**i)) for i, fy in enumerate(years)]
    shs = [(fy, 100e6) for fy in years]
    eps = [(fy, ni / 100e6) for fy, ni in nis]
    return {
        "facts": {
            "us-gaap": {
                "Revenues": _annual_series("Revenues", revs),
                "OperatingIncomeLoss": _annual_series("OperatingIncomeLoss", ebits),
                "NetIncomeLoss": _annual_series("NetIncomeLoss", nis),
                "NetCashProvidedByUsedInOperatingActivities": _annual_series("CFO", cfos),
                "PaymentsToAcquirePropertyPlantAndEquipment": _annual_series("Capex", capex),
                "ShareBasedCompensation": _annual_series("SBC", sbc),
                "EarningsPerShareDiluted": _annual_series("EPS", eps, unit="USD/shares"),
                "WeightedAverageNumberOfDilutedSharesOutstanding": _annual_series(
                    "Shares", shs, unit="shares"
                ),
                "StockholdersEquity": _instant_series(eqs),
                "LongTermDebtNoncurrent": _instant_series([(fy, 1_500e6) for fy in years]),
                "CashAndCashEquivalentsAtCarryingValue": _instant_series(
                    [(fy, 900e6) for fy in years]
                ),
                "Assets": _instant_series([(fy, 15_000e6) for fy in years]),
            },
            "dei": {
                "EntityCommonStockSharesOutstanding": _instant_series(
                    [(2025, 100e6)], unit="shares"
                ),
            },
        }
    }


def _sec_routes() -> dict[str, Any]:
    """Assemble routed SEC EDGAR JSON and HTML fixtures for offline end-to-end analysis."""
    tenk_html = """
    <html><body>
      <ix:header>
        <xbrli:context id="c_cover">
          <xbrli:period><xbrli:instant>2025-12-31</xbrli:instant></xbrli:period>
        </xbrli:context>
      </ix:header>
      <p>Common stock: <ix:nonFraction name="dei:EntityCommonStockSharesOutstanding"
         contextRef="c_cover" scale="6">100</ix:nonFraction> million shares.</p>
      <p>Acme Software Inc. operates an enterprise software platform with one class of common stock
         carrying one vote per share.</p>
    </body></html>
    """
    proxy_html = (
        "<html><body><p>Each share of common stock entitles its holder to one vote."
        "</p></body></html>"
    )
    submissions = {
        "name": "Acme Software Inc.",
        "sic": "7372",
        "sicDescription": "SERVICES-PREPACKAGED SOFTWARE",
        "tickers": ["ACME"],
        "exchanges": ["NASDAQ"],
        "fiscalYearEnd": "1231",
        "filings": {
            "recent": {
                "form": ["DEF 14A", "10-K"],
                "accessionNumber": [_ACC_PROXY, _ACC_10K],
                "filingDate": ["2026-04-10", "2026-02-20"],
                "reportDate": ["2026-04-10", "2025-12-31"],
                "primaryDocument": ["acme-proxy.htm", "acme-10k.htm"],
            }
        },
    }
    return {
        TICKERS_URL: {"0": {"cik_str": _CIK, "ticker": "ACME", "title": "Acme Software Inc."}},
        SUBMISSIONS_URL.format(cik=_CIK): submissions,
        COMPANY_FACTS_URL.format(cik=_CIK): _company_facts_payload(),
        _archive(_ACC_10K, "acme-10k.htm"): tenk_html,
        _archive(_ACC_PROXY, "acme-proxy.htm"): proxy_html,
    }


def _build_ctx(
    tmp_path: Path, price: float
) -> tuple[AnalyzeContext, _RouteTransport, _FakeMarketFetcher]:
    """Create isolated Store, routed SecClient, and fake MarketFetcher for tests."""
    paths = resolve_runtime_paths(PathResolveContext(frozen=False, env={}, source_root=tmp_path))
    cfg = AppConfig(paths=paths, edgar_identity="Analyst analyst@example.com")
    transport = _RouteTransport(_sec_routes())
    client = SecClient(cfg, transport=transport, clock=lambda: 1.0, sleeper=lambda _: None)
    store = Store(paths.db_path)
    monthly = (("2025-12-31", price), ("2024-12-31", price * 0.9), ("2023-12-31", price * 0.8))
    fetcher = _FakeMarketFetcher(
        MarketSnapshot(
            ticker="ACME",
            price=price,
            price_date="2026-06-14",
            market_cap=price * 100e6,
            beta=1.0,
            monthly_prices=monthly,
        )
    )
    ctx = AnalyzeContext(
        config=cfg, store=store, client=client, market_fetcher=fetcher, today=_TODAY
    )
    return ctx, transport, fetcher


def test_analyze_company_end_to_end_persists_caches_and_recalculates_offline(
    tmp_path: Path,
) -> None:
    """Verify full analysis, 6-hour reuse cache, filing cache, and offline recalculation."""
    # Start priced ABOVE base MOS limit -> WATCH_LIST.
    ctx, transport, fetcher = _build_ctx(tmp_path, price=250.0)

    first = analyze_company("acme", ctx)
    assert first["ticker"] == "ACME"
    assert first["engine_version"] == ENGINE_VERSION
    assert first["financial_gate"]["status"] == "PASS"
    assert first["governance_gate"]["status"] == "PASS"
    assert first["decision"]["code"] == DecisionCode.WATCH_LIST.value
    assert first["ranking"]["score"] > 60.0
    assert first["explanation"]["code"] == DecisionCode.WATCH_LIST.value
    assert len(ctx.store.analyses.history("ACME")) == 1
    calls_after_first = len(transport.calls)
    market_calls_after_first = len(fetcher.calls)

    # Second non-forced call hits the 6-hour reuse cache with zero SEC or market calls.
    reused = analyze_company("ACME", ctx)
    assert reused["analyzed_at"] == first["analyzed_at"]
    assert len(transport.calls) == calls_after_first
    assert len(fetcher.calls) == market_calls_after_first

    # Forced re-run reuses cached 10-K/proxy extractions from filing_cache (no 10-K refetch).
    tenk_url = _archive(_ACC_10K, "acme-10k.htm")
    tenk_hits_before = transport.calls.count(tenk_url)
    forced = analyze_company("ACME", ctx, force=True)
    assert forced["ticker"] == "ACME"
    assert transport.calls.count(tenk_url) == tenk_hits_before

    # Live offline recalculation lowers price/policy -> flips WATCH_LIST to CANDIDATE
    # with zero SEC or market network calls and appends a transition to analysis_log.
    calls_before_recalc = len(transport.calls)
    market_before_recalc = len(fetcher.calls)
    recalced = recalculate_valuation(
        ctx.store,
        "ACME",
        {
            "policy": "dcf_25",
            "price": 120.0,
            "price_date": "2026-06-15",
            "scenarios": {
                "bear": {"cf0": 15.0, "g1": 0.08, "g2": 0.05, "tg": 0.02, "rate": 0.11},
                "base": {"cf0": 18.0, "g1": 0.12, "g2": 0.07, "tg": 0.025, "rate": 0.10},
                "bull": {"cf0": 20.0, "g1": 0.14, "g2": 0.08, "tg": 0.03, "rate": 0.09},
            },
        },
        today=_TODAY,
    )
    assert len(transport.calls) == calls_before_recalc
    assert len(fetcher.calls) == market_before_recalc
    assert recalced["decision"]["code"] == DecisionCode.CANDIDATE.value
    assert recalced["explanation"]["code"] == DecisionCode.CANDIDATE.value
    assert recalced["valuation"]["policy"] == "dcf_25"
    assert recalced["price_source"] == "manual"
    history = ctx.store.analyses.history("ACME")
    assert len(history) == 2
    assert history[0]["decision"] == DecisionCode.CANDIDATE.value
    assert history[1]["decision"] == DecisionCode.WATCH_LIST.value


def test_analyze_company_and_recalculate_error_guards(tmp_path: Path) -> None:
    """Verify invalid tickers and recalculating an unanalyzed symbol raise AnalysisError."""
    ctx, _, _ = _build_ctx(tmp_path, price=100.0)
    with pytest.raises(AnalysisError):
        analyze_company("   ", ctx)
    with pytest.raises(AnalysisError):
        analyze_company("UNKNOWN", ctx)
    with pytest.raises(AnalysisError):
        recalculate_valuation(ctx.store, "NOPE", {"policy": "dcf_40"})
