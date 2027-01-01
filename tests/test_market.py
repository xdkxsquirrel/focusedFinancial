"""Offline unit tests for market data provider, yfinance adapter, and implied shares."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest

from focused_financial.engine.market import (
    MarketSnapshot,
    YFinanceFetcher,
    get_market_data,
    implied_shares,
)


class _StubFetcher:
    """Offline MarketFetcher recording normalized ticker calls and returning a snapshot."""

    def __init__(
        self, snapshot: MarketSnapshot | None = None, exc: Exception | None = None
    ) -> None:
        self._snapshot = snapshot
        self._exc = exc
        self.called_with: list[str] = []

    def fetch(self, ticker: str) -> MarketSnapshot:
        """Record ticker and return configured snapshot or raise configured error."""
        self.called_with.append(ticker)
        if self._exc is not None:
            raise self._exc
        assert self._snapshot is not None
        return self._snapshot


class _FakeHistoryFrame:
    """Lightweight DataFrame-like table for offline YFinanceFetcher testing."""

    def __init__(self, dates: list[date], closes: list[float]) -> None:
        self.index = dates
        self._closes = closes
        self.empty = not dates

    def __getitem__(self, key: str) -> list[float]:
        """Return Close column values."""
        if key != "Close":
            raise KeyError(key)
        return self._closes


class _FakeTicker:
    """Minimal yfinance.Ticker stand-in supporting info, fast_info, history, and splits."""

    def __init__(
        self,
        *,
        info: dict[str, Any],
        fast_info: dict[str, Any] | None = None,
        history: _FakeHistoryFrame | None = None,
        splits: dict[date, float] | None = None,
    ) -> None:
        self.info = info
        self.fast_info = fast_info or {}
        self._history = history
        self.splits = splits or {}

    def history(self, *, period: str, interval: str) -> _FakeHistoryFrame | None:
        """Return pre-configured monthly price history."""
        _ = (period, interval)
        return self._history


def test_get_market_data_normalizes_ticker_and_returns_snapshot() -> None:
    """Verify ticker normalization ('BRK.B' -> 'BRK-B') and frozen MarketSnapshot."""
    expected = MarketSnapshot(
        ticker="BRK-B",
        price=465.25,
        price_date="2026-06-12",
        market_cap=1_000_000_000_000.0,
        beta=0.88,
        monthly_prices=(("2026-05-31", 458.10), ("2026-06-12", 465.25)),
        splits=(("2010-01-21", 50.0),),
    )
    stub = _StubFetcher(snapshot=expected)

    snap = get_market_data("  brk.b ", fetcher=stub)

    assert stub.called_with == ["BRK-B"]
    assert snap == expected
    assert snap.error is None
    with pytest.raises(FrozenInstanceError):
        snap.price = 1.0  # type: ignore[misc]


def test_get_market_data_invalid_ticker_and_offline_error_fallback() -> None:
    """Verify invalid tickers short-circuit and provider exceptions degrade gracefully."""
    stub = _StubFetcher(exc=ConnectionError("network unreachable"))

    invalid = get_market_data("   ", fetcher=stub)
    assert invalid.error is not None
    assert "Invalid ticker" in invalid.error
    assert stub.called_with == []

    offline = get_market_data("AAPL", fetcher=stub)
    assert stub.called_with == ["AAPL"]
    assert offline.ticker == "AAPL"
    assert offline.price is None
    assert offline.error is not None
    assert "network unreachable" in offline.error


def test_yfinance_fetcher_parses_quote_history_splits_and_handles_yf_errors() -> None:
    """Verify YFinanceFetcher parses fake yfinance responses and catches YFException."""

    class _FakeYFError(Exception):
        pass

    history = _FakeHistoryFrame(
        dates=[date(2026, 4, 30), date(2026, 5, 31)],
        closes=[float("nan"), 192.34567],
    )
    fake_ticker = _FakeTicker(
        info={
            "regularMarketTime": 1_780_272_000,
            "marketCap": 3_000_000_000_000.0,
            "beta": 1.15,
            "currency": "USD",
        },
        fast_info={"lastPrice": 195.5},
        history=history,
        splits={date(2020, 8, 31): 4.0, date(2021, 1, 1): 0.0},
    )
    seen_symbols: list[str] = []

    def _ticker_factory(symbol: str) -> _FakeTicker:
        seen_symbols.append(symbol)
        if symbol == "FAIL":
            raise _FakeYFError("rate limited")
        return fake_ticker

    fake_yf = SimpleNamespace(
        Ticker=_ticker_factory,
        exceptions=SimpleNamespace(YFException=_FakeYFError),
    )
    fetcher = YFinanceFetcher(yf_module=fake_yf)

    ok_snap = get_market_data("brk/b", fetcher=fetcher)
    assert seen_symbols == ["BRK-B"]
    assert ok_snap.error is None
    assert ok_snap.price == pytest.approx(195.5)
    assert ok_snap.price_date == "2026-06-01"
    assert ok_snap.market_cap == pytest.approx(3_000_000_000_000.0)
    assert ok_snap.beta == pytest.approx(1.15)
    assert ok_snap.monthly_prices == (("2026-05-31", 192.3457),)
    assert ok_snap.splits == (("2020-08-31", 4.0),)

    err_snap = get_market_data("FAIL", fetcher=fetcher)
    assert err_snap.ticker == "FAIL"
    assert err_snap.price is None
    assert err_snap.error is not None
    assert "rate limited" in err_snap.error


def test_yfinance_fetcher_handles_unavailable_library(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify YFinanceFetcher degrades cleanly when yfinance cannot be imported."""
    monkeypatch.setattr("focused_financial.engine.market._import_yfinance", lambda: None)
    snap = get_market_data("MSFT", fetcher=YFinanceFetcher())
    assert snap.ticker == "MSFT"
    assert snap.price is None
    assert snap.error is not None
    assert "yfinance" in snap.error


def test_implied_shares_valid_and_edge_cases() -> None:
    """Verify implied_shares computes market_cap / price and rejects invalid inputs."""
    assert implied_shares(3_000_000_000_000.0, 200.0) == pytest.approx(15_000_000_000.0)
    assert implied_shares(None, 200.0) is None
    assert implied_shares(3_000_000_000_000.0, None) is None
    assert implied_shares(0.0, 200.0) is None
    assert implied_shares(3_000_000_000_000.0, 0.0) is None
    assert implied_shares(-100.0, 20.0) is None
    assert implied_shares(100.0, -20.0) is None
    assert implied_shares(float("nan"), 20.0) is None
    assert implied_shares(100.0, float("inf")) is None
