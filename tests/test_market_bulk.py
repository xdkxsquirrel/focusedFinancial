"""Offline unit tests for bulk monthly beta, daily dividend history, and TTL market cache."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from focused_financial.engine.market import MarketSnapshot
from focused_financial.engine.market_bulk import (
    BENCHMARK_TICKER,
    CachedMarketFetcher,
    CacheTtl,
    beta_from_monthly,
    daily_history,
)


def _month_series(returns: list[float], start_price: float = 100.0) -> list[tuple[str, float]]:
    """Build synthetic monthly (YYYY-MM-28, close) bars producing exact monthly returns."""
    px = start_price
    out: list[tuple[str, float]] = [("2021-01-28", px)]
    year, month = 2021, 1
    for ret in returns:
        month += 1
        if month > 12:
            year += 1
            month = 1
        px *= 1.0 + ret
        out.append((f"{year:04d}-{month:02d}-28", px))
    return out


class _CountingFetcher:
    """Stub MarketFetcher recording call count for TTL cache testing."""

    def __init__(self, responses: dict[str, MarketSnapshot]) -> None:
        self._responses = responses
        self.calls: list[str] = []

    def fetch(self, ticker: str) -> MarketSnapshot:
        """Record call and return configured snapshot."""
        self.calls.append(ticker)
        return self._responses[ticker]


def test_beta_from_monthly_exact_linear_relation_and_guards() -> None:
    """Verify exact beta = 1.5 against benchmark and None when < 24 months or flat."""
    bench_rets = [0.02 if i % 2 == 0 else -0.01 for i in range(30)]
    stock_rets = [1.5 * r + 0.005 for r in bench_rets]
    bench = _month_series(bench_rets)
    stock = _month_series(stock_rets)

    assert beta_from_monthly(stock, bench) == pytest.approx(1.5, rel=1e-6)
    # Fewer than 24 overlapping returns -> None.
    assert beta_from_monthly(stock[:20], bench[:20]) is None
    # Zero benchmark variance -> None.
    flat = _month_series([0.0] * 30)
    assert beta_from_monthly(stock, flat) is None


def test_daily_history_extracts_dividends_splits_and_report_date_closes() -> None:
    """Verify daily_history parses chunked frames and resolves on-or-before closes_at."""
    frame = {
        "AAPL": {
            "Close": {
                date(2025, 12, 30): 200.12345,
                date(2025, 12, 31): 201.5,
                date(2026, 2, 10): 210.0,
                date(2026, 2, 11): float("nan"),
            },
            "Dividends": {
                date(2025, 12, 30): 0.0,
                date(2026, 2, 10): 0.25,
            },
            "Stock Splits": {
                date(2025, 12, 31): 4.0,
                date(2026, 2, 10): 0.0,
            },
        },
        "EMPTY": {"Close": {}},
    }
    fake_yf = SimpleNamespace(download=lambda *_a, **_kw: frame)

    result = daily_history(
        ["aapl", "EMPTY", "AAPL"],
        at_dates=("2025-12-31", "2026-01-15", "2025-01-01"),
        yf_module=fake_yf,
    )

    assert set(result) == {"AAPL"}
    entry = result["AAPL"]
    assert entry.last_close == pytest.approx(210.0)
    assert entry.last_date == "2026-02-10"
    assert entry.dividends == (("2026-02-10", 0.25),)
    assert entry.splits == (("2025-12-31", 4.0),)
    assert entry.closes_at["2025-12-31"] == pytest.approx(201.5)
    # Report date on weekend/holiday uses latest prior trading close.
    assert entry.closes_at["2026-01-15"] == pytest.approx(201.5)
    assert "2025-01-01" not in entry.closes_at


def test_cached_market_fetcher_ttl_expiry_and_bulk_prefetch() -> None:
    """Verify CachedMarketFetcher honors normal/error TTLs and populates beta via prefetch."""
    now = [1000.0]
    inner = _CountingFetcher(
        {
            "MSFT": MarketSnapshot(ticker="MSFT", price=400.0),
            "BAD": MarketSnapshot(ticker="BAD", error="offline"),
        }
    )
    cached = CachedMarketFetcher(
        inner,
        clock=lambda: now[0],
        ttls=CacheTtl(normal=100.0, error=20.0, prefetch=300.0),
    )

    assert cached.fetch("msft").price == pytest.approx(400.0)
    assert cached.fetch("MSFT").price == pytest.approx(400.0)
    assert inner.calls == ["MSFT"]

    # Error snapshot expires faster (20s) than normal snapshot (100s).
    assert cached.fetch("BAD").error == "offline"
    now[0] += 25.0
    assert cached.fetch("MSFT").price == pytest.approx(400.0)
    assert cached.fetch("BAD").error == "offline"
    assert inner.calls == ["MSFT", "BAD", "BAD"]

    # Bulk prefetch populates cache with 60-month SPY beta and avoids inner.fetch.
    bench_rets = [0.03 if i % 2 == 0 else -0.015 for i in range(30)]
    acme_rets = [0.8 * r for r in bench_rets]
    bench_map = dict(_month_series(bench_rets))
    acme_map = dict(_month_series(acme_rets))
    bulk_frame = {
        BENCHMARK_TICKER: {"Close": bench_map},
        "ACME": {"Close": acme_map},
    }
    fake_yf = SimpleNamespace(download=lambda *_a, **_kw: bulk_frame)

    filled = cached.prefetch(["acme"], yf_module=fake_yf)
    assert filled == 1
    snap = cached.fetch("ACME")
    assert snap.error is None
    assert snap.beta == pytest.approx(0.8, rel=1e-5)
    assert snap.price == pytest.approx(list(acme_map.values())[-1], rel=1e-4)
    assert "ACME" not in inner.calls
