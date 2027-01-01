"""Optional dependency-injected yfinance market data provider and share-count helper."""

from __future__ import annotations

import math
import numbers
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import requests

from focused_financial.engine.filings import is_valid_ticker, normalize_ticker
from focused_financial.engine.util import is_number

HISTORY_PERIOD: str = "10y"  # 10-year monthly price history window for P/E and charts.
HISTORY_INTERVAL: str = "1mo"  # Monthly interval keeps per-ticker history compact (~120 points).
PRICE_DECIMALS: int = 4  # Preserve sub-cent precision on split-adjusted historical closes.
DEFAULT_CURRENCY: str = "USD"  # Default quote currency for US-listed SEC issuers.
DEFAULT_SOURCE: str = "yfinance"  # Default market data provider identifier.

_BASE_FETCH_ERRORS: tuple[type[BaseException], ...] = (
    OSError,
    RuntimeError,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    requests.RequestException,
)


@dataclass(frozen=True)
class MarketSnapshot:
    """Immutable market quote, beta, monthly price history, and split snapshot."""

    ticker: str
    price: float | None = None
    price_date: str | None = None
    market_cap: float | None = None
    beta: float | None = None
    currency: str = DEFAULT_CURRENCY
    monthly_prices: tuple[tuple[str, float], ...] = ()
    splits: tuple[tuple[str, float], ...] = ()
    source: str = DEFAULT_SOURCE
    error: str | None = None


class MarketFetcher(Protocol):
    """Protocol abstracting market data retrieval for offline dependency injection."""

    def fetch(self, ticker: str) -> MarketSnapshot:
        """Fetch a MarketSnapshot for a normalized ticker symbol."""


def _import_yfinance() -> Any | None:
    """Import optional yfinance lazily so offline or restricted environments still run."""
    try:
        import yfinance
    except (ImportError, OSError, RuntimeError):
        return None
    return yfinance


def _provider_errors(yf_mod: Any) -> tuple[type[BaseException], ...]:
    """Return narrow exception types raised by yfinance and its HTTP transport."""
    exceptions_mod = getattr(yf_mod, "exceptions", None)
    yf_exc = getattr(exceptions_mod, "YFException", None)
    if isinstance(yf_exc, type) and issubclass(yf_exc, BaseException):
        return (*_BASE_FETCH_ERRORS, yf_exc)
    return _BASE_FETCH_ERRORS


def _coerce_float(value: object, *, positive_only: bool = False) -> float | None:
    """Convert real/numpy-like scalar values to a finite float, optionally requiring > 0."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        return None
    num = float(value)
    if not math.isfinite(num):
        return None
    if positive_only and num <= 0.0:
        return None
    return num


def _format_bar_date(raw_date: Any) -> str:
    """Format a pandas Timestamp, date, or ISO string into YYYY-MM-DD."""
    if hasattr(raw_date, "strftime"):
        return str(raw_date.strftime("%Y-%m-%d"))
    return str(raw_date)[:10]


def _extract_price(ticker_obj: Any, info: Mapping[str, Any]) -> float | None:
    """Read current market price from quote info, falling back to fast_info.lastPrice."""
    for key in ("currentPrice", "regularMarketPrice"):
        parsed = _coerce_float(info.get(key), positive_only=True)
        if parsed is not None:
            return parsed
    try:
        fast_info = ticker_obj.fast_info
        raw_last = fast_info.get("lastPrice") if hasattr(fast_info, "get") else None
    except _BASE_FETCH_ERRORS:
        return None
    return _coerce_float(raw_last, positive_only=True)


def _extract_price_date(
    info: Mapping[str, Any],
    monthly: tuple[tuple[str, float], ...],
) -> str | None:
    """Derive quote ISO date from regularMarketTime epoch or latest monthly close bar."""
    epoch = _coerce_float(info.get("regularMarketTime"), positive_only=True)
    if epoch is not None:
        return datetime.fromtimestamp(epoch, tz=UTC).date().isoformat()
    return monthly[-1][0] if monthly else None


def _extract_monthly_prices(ticker_obj: Any) -> tuple[tuple[str, float], ...]:
    """Extract sorted (YYYY-MM-DD, close) pairs from 10-year monthly history."""
    hist = ticker_obj.history(period=HISTORY_PERIOD, interval=HISTORY_INTERVAL)
    if hist is None or getattr(hist, "empty", False):
        return ()
    closes = hist["Close"]
    points: list[tuple[str, float]] = []
    for raw_date, raw_close in zip(hist.index, closes, strict=False):
        price = _coerce_float(raw_close, positive_only=True)
        if price is not None:
            points.append((_format_bar_date(raw_date), round(price, PRICE_DECIMALS)))
    return tuple(points)


def _extract_splits(ticker_obj: Any) -> tuple[tuple[str, float], ...]:
    """Extract positive stock split (YYYY-MM-DD, ratio) events from ticker.splits."""
    raw_splits = getattr(ticker_obj, "splits", None)
    if raw_splits is None or getattr(raw_splits, "empty", False):
        return ()
    items = raw_splits.items() if hasattr(raw_splits, "items") else ()
    events: list[tuple[str, float]] = []
    for raw_date, raw_ratio in items:
        ratio = _coerce_float(raw_ratio, positive_only=True)
        if ratio is not None:
            events.append((_format_bar_date(raw_date), ratio))
    return tuple(events)


class YFinanceFetcher:
    """Concrete MarketFetcher backed by optional yfinance with graceful degradation."""

    def __init__(
        self,
        *,
        with_history: bool = True,
        yf_module: Any | None = None,
    ) -> None:
        self._with_history = with_history
        self._yf_module = yf_module

    def _fetch_from_module(self, yf_mod: Any, symbol: str) -> MarketSnapshot:
        """Read quote metadata, monthly closes, and splits from a yfinance module."""
        ticker_obj = yf_mod.Ticker(symbol)
        raw_info = getattr(ticker_obj, "info", None)
        info: Mapping[str, Any] = raw_info if isinstance(raw_info, Mapping) else {}
        monthly = _extract_monthly_prices(ticker_obj) if self._with_history else ()
        splits = _extract_splits(ticker_obj)
        price = _extract_price(ticker_obj, info)
        if price is None and monthly:
            price = monthly[-1][1]
        return MarketSnapshot(
            ticker=symbol,
            price=price,
            price_date=_extract_price_date(info, monthly),
            market_cap=_coerce_float(info.get("marketCap"), positive_only=True),
            beta=_coerce_float(info.get("beta")),
            currency=str(info.get("currency") or DEFAULT_CURRENCY),
            monthly_prices=monthly,
            splits=splits,
            source=DEFAULT_SOURCE,
            error=None,
        )

    def fetch(self, ticker: str) -> MarketSnapshot:
        """Fetch a MarketSnapshot via yfinance, returning an error snapshot on failure."""
        symbol = normalize_ticker(ticker)
        yf_mod = self._yf_module if self._yf_module is not None else _import_yfinance()
        if yf_mod is None:
            return MarketSnapshot(
                ticker=symbol,
                error="yfinance is not installed or could not be loaded.",
            )
        try:
            return self._fetch_from_module(yf_mod, symbol)
        except _provider_errors(yf_mod) as exc:
            return MarketSnapshot(ticker=symbol, error=f"Market data unavailable: {exc}")


def get_market_data(ticker: str, *, fetcher: MarketFetcher | None = None) -> MarketSnapshot:
    """Validate/normalize ticker and fetch a MarketSnapshot, degrading gracefully offline."""
    symbol = normalize_ticker(ticker)
    if not is_valid_ticker(symbol):
        return MarketSnapshot(ticker=symbol, error=f"Invalid ticker symbol: '{ticker}'.")
    active_fetcher: MarketFetcher = fetcher if fetcher is not None else YFinanceFetcher()
    try:
        return active_fetcher.fetch(symbol)
    except _BASE_FETCH_ERRORS as exc:
        return MarketSnapshot(ticker=symbol, error=f"Market data unavailable: {exc}")


def implied_shares(market_cap: float | None, price: float | None) -> float | None:
    """Compute market_cap / price when both are positive finite numbers, else None."""
    if not is_number(market_cap) or not is_number(price):
        return None
    if market_cap <= 0.0 or price <= 0.0:
        return None
    return float(market_cap) / float(price)
