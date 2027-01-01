"""Bulk monthly beta, daily dividend/split history, and instance-scoped TTL market cache."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from focused_financial.engine.filings import normalize_ticker
from focused_financial.engine.market import (
    HISTORY_INTERVAL,
    HISTORY_PERIOD,
    PRICE_DECIMALS,
    MarketFetcher,
    MarketSnapshot,
    YFinanceFetcher,
    _coerce_float,
    _format_bar_date,
    _import_yfinance,
    _provider_errors,
)

BENCHMARK_TICKER: str = "SPY"  # S&P 500 ETF benchmark for 60-month CAPM beta calculation.
BETA_MONTHS: int = 60  # 5-year monthly return window matching Yahoo Finance beta convention.
MIN_BETA_MONTHS: int = 24  # Minimum overlapping monthly returns required for stable beta.
DEFAULT_BULK_CHUNK: int = 200  # Chunk size bounding bulk yfinance.download ticker requests.
CACHE_TTL_SECONDS: float = 900.0  # 15-minute TTL for fresh single-ticker market snapshots.
ERROR_TTL_SECONDS: float = 120.0  # Short 2-minute TTL before retrying failed market quotes.
PREFETCH_TTL_SECONDS: float = 10800.0  # 3-hour TTL for bulk-prefetched monthly snapshots.
DAILY_PERIOD: str = "3y"  # 3-year daily dividend/split window for dividend rate analysis.
DAILY_INTERVAL: str = "1d"  # Daily bars preserve exact ex-dividend and report-date closes.
PREFETCH_SOURCE: str = "yfinance (bulk monthly; 60m beta vs SPY)"
MIN_PREFETCH_BARS: int = 2  # Require >= 2 monthly closes before caching a prefetched quote.


@dataclass(frozen=True)
class CacheTtl:
    """Immutable cache lifetimes (seconds) for CachedMarketFetcher entries."""

    normal: float = CACHE_TTL_SECONDS
    error: float = ERROR_TTL_SECONDS
    prefetch: float = PREFETCH_TTL_SECONDS


@dataclass(frozen=True)
class DailyHistory:
    """Immutable split-adjusted dividend/split events and unadjusted closes for one ticker."""

    dividends: tuple[tuple[str, float], ...]
    splits: tuple[tuple[str, float], ...]
    last_close: float | None
    last_date: str | None
    closes_at: Mapping[str, float]


def _monthly_returns(series: Sequence[tuple[str, float]]) -> dict[str, float]:
    """Convert ordered (YYYY-MM-DD, close) bars into {YYYY-MM: return} mapping."""
    out: dict[str, float] = {}
    for (_, p0), (d1, p1) in zip(series, series[1:], strict=False):
        if p0 > 0.0 and p1 > 0.0:
            out[d1[:7]] = p1 / p0 - 1.0
    return out


def beta_from_monthly(
    closes: Sequence[tuple[str, float]],
    benchmark: Sequence[tuple[str, float]],
    *,
    months: int = BETA_MONTHS,
) -> float | None:
    """Compute CAPM beta of monthly returns against benchmark over the last `months` months."""
    ret_a, ret_b = _monthly_returns(closes), _monthly_returns(benchmark)
    common = sorted(set(ret_a) & set(ret_b))[-months:]
    if len(common) < MIN_BETA_MONTHS:
        return None
    ra = [ret_a[m] for m in common]
    rb = [ret_b[m] for m in common]
    mean_a, mean_b = sum(ra) / len(ra), sum(rb) / len(rb)
    var_b = sum((x - mean_b) ** 2 for x in rb)
    if var_b == 0.0:
        return None
    cov = sum((x - mean_a) * (y - mean_b) for x, y in zip(ra, rb, strict=True))
    return cov / var_b


def _extract_subframe(frame: Any, symbol: str, batch_len: int) -> Any | None:
    """Select one ticker's sub-table from a multi-ticker or single-ticker download frame."""
    if frame is None or getattr(frame, "empty", False):
        return None
    if isinstance(frame, Mapping):
        if symbol in frame:
            return frame[symbol]
        return frame if batch_len == 1 and "Close" in frame else None
    try:
        cols = getattr(frame, "columns", None)
        if batch_len > 1 or (
            cols is not None
            and hasattr(cols, "get_level_values")
            and symbol in cols.get_level_values(0)
        ):
            return frame[symbol]
        return frame
    except (KeyError, TypeError, AttributeError):
        return None


def _series_points(
    sub: Any, column: str, *, round_digits: int | None = None
) -> list[tuple[str, float]]:
    """Extract sorted positive finite (YYYY-MM-DD, value) pairs from sub[column]."""
    try:
        series = sub[column]
    except (KeyError, TypeError):
        return []
    if series is None or getattr(series, "empty", False):
        return []
    pairs = series.items() if hasattr(series, "items") else zip(sub.index, series, strict=False)
    out: list[tuple[str, float]] = []
    for raw_dt, raw_val in pairs:
        val = _coerce_float(raw_val, positive_only=True)
        if val is not None:
            num = round(val, round_digits) if round_digits is not None else val
            out.append((_format_bar_date(raw_dt), num))
    return sorted(out, key=lambda pair: pair[0])


def _build_daily_entry(sub: Any, at_dates: Sequence[str]) -> DailyHistory | None:
    """Parse closes, dividends, splits, and report-date closes from one ticker sub-frame."""
    closes = _series_points(sub, "Close", round_digits=PRICE_DECIMALS)
    if not closes:
        return None
    closes_at: dict[str, float] = {}
    for target in at_dates:
        on_or_before = [px for dt, px in closes if dt <= target]
        if on_or_before:
            closes_at[target] = on_or_before[-1]
    return DailyHistory(
        dividends=tuple(_series_points(sub, "Dividends")),
        splits=tuple(_series_points(sub, "Stock Splits")),
        last_close=closes[-1][1],
        last_date=closes[-1][0],
        closes_at=MappingProxyType(closes_at),
    )


def daily_history(
    tickers: Sequence[str],
    *,
    at_dates: Sequence[str] = (),
    period: str = DAILY_PERIOD,
    yf_module: Any | None = None,
) -> dict[str, DailyHistory]:
    """Download chunked daily closes, split-adjusted dividends, splits, and report-date closes."""
    yf_mod = yf_module if yf_module is not None else _import_yfinance()
    if yf_mod is None or not tickers:
        return {}
    symbols = list(dict.fromkeys(normalize_ticker(t) for t in tickers if t))
    out: dict[str, DailyHistory] = {}
    errors = _provider_errors(yf_mod)
    for start in range(0, len(symbols), DEFAULT_BULK_CHUNK):
        part = symbols[start : start + DEFAULT_BULK_CHUNK]
        try:
            frame = yf_mod.download(
                part,
                period=period,
                interval=DAILY_INTERVAL,
                actions=True,
                group_by="ticker",
                auto_adjust=False,
                threads=True,
                progress=False,
            )
        except errors:
            continue
        for sym in part:
            sub = _extract_subframe(frame, sym, len(part))
            entry = _build_daily_entry(sub, at_dates) if sub is not None else None
            if entry is not None:
                out[sym] = entry
    return out


class CachedMarketFetcher:
    """Thread-safe instance-scoped TTL cache and bulk monthly prefetcher for MarketFetcher."""

    def __init__(
        self,
        inner: MarketFetcher | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        ttls: CacheTtl = CacheTtl(),
    ) -> None:
        self._inner: MarketFetcher = inner if inner is not None else YFinanceFetcher()
        self._clock = clock
        self._ttls = ttls
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, MarketSnapshot]] = {}

    def _get_cached(self, symbol: str) -> MarketSnapshot | None:
        """Return unexpired cached snapshot for symbol, or None."""
        with self._lock:
            hit = self._cache.get(symbol)
            if hit is not None and self._clock() < hit[0]:
                return hit[1]
        return None

    def _put_cached(self, symbol: str, snapshot: MarketSnapshot, ttl: float) -> None:
        """Store snapshot in the instance cache until clock() + ttl."""
        with self._lock:
            self._cache[symbol] = (self._clock() + ttl, snapshot)

    def fetch(self, ticker: str) -> MarketSnapshot:
        """Return cached MarketSnapshot or fetch via inner provider and cache by TTL."""
        symbol = normalize_ticker(ticker)
        cached = self._get_cached(symbol)
        if cached is not None:
            return cached
        snap = self._inner.fetch(symbol)
        ttl = self._ttls.error if snap.error else self._ttls.normal
        self._put_cached(symbol, snap, ttl)
        return snap

    def _store_prefetched(self, frame: Any, normed: Sequence[str], total_symbols: int) -> int:
        """Populate cached snapshots with 60-month SPY beta from a bulk monthly frame."""
        bench_sub = _extract_subframe(frame, BENCHMARK_TICKER, total_symbols)
        bench = _series_points(bench_sub, "Close", round_digits=PRICE_DECIMALS) if bench_sub else []
        filled = 0
        for sym in normed:
            sub = _extract_subframe(frame, sym, total_symbols)
            series = _series_points(sub, "Close", round_digits=PRICE_DECIMALS) if sub else []
            if len(series) < MIN_PREFETCH_BARS:
                continue
            snap = MarketSnapshot(
                ticker=sym,
                price=series[-1][1],
                price_date=series[-1][0],
                beta=beta_from_monthly(series, bench),
                monthly_prices=tuple(series),
                source=PREFETCH_SOURCE,
            )
            self._put_cached(sym, snap, self._ttls.prefetch)
            filled += 1
        return filled

    def prefetch(self, tickers: Sequence[str], *, yf_module: Any | None = None) -> int:
        """Bulk-download 10y monthly prices + SPY beta and populate instance cache."""
        yf_mod = yf_module if yf_module is not None else _import_yfinance()
        normed = list(dict.fromkeys(normalize_ticker(t) for t in tickers if t))
        if yf_mod is None or not normed:
            return 0
        symbols = list(dict.fromkeys([*normed, BENCHMARK_TICKER]))
        try:
            frame = yf_mod.download(
                symbols,
                period=HISTORY_PERIOD,
                interval=HISTORY_INTERVAL,
                group_by="ticker",
                auto_adjust=True,
                threads=True,
                progress=False,
            )
        except _provider_errors(yf_mod):
            return 0
        return self._store_prefetched(frame, normed, len(symbols))


__all__ = [
    "BENCHMARK_TICKER",
    "BETA_MONTHS",
    "CACHE_TTL_SECONDS",
    "DEFAULT_BULK_CHUNK",
    "ERROR_TTL_SECONDS",
    "MIN_BETA_MONTHS",
    "PREFETCH_TTL_SECONDS",
    "CacheTtl",
    "CachedMarketFetcher",
    "DailyHistory",
    "beta_from_monthly",
    "daily_history",
]
