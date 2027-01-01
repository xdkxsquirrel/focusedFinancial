"""Price-confirmed ticker resolution and SCHD/VIG/VYM dividend ETF universe builder."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from focused_financial.engine.dividend_nport import (
    FUNDS,
    INDEX_NAME,
    INFO_KEY,
    LISTING_TTL,
    MAX_NO_PRICE_SHARE,
    MIN_NO_PRICE_GUARD,
    PRICE_TOLERANCE,
    Fund,
    Holding,
    Report,
    UniverseError,
    fetch_nport_report,
    fetch_nport_reports,
    list_nport_filings,
    parse_nport_report,
)
from focused_financial.engine.dividend_ticker_index import (
    SLASH_SUFFIX_RE,
    Candidate,
    TickerIndex,
    name_key,
)
from focused_financial.engine.market_bulk import DailyHistory
from focused_financial.engine.sec_client import SecClient
from focused_financial.engine.util import is_number

# Maximum tickers named in a single unmatched holding diagnostic string.
MAX_REASON_TICKERS: int = 4


def price_matches(
    holding_price: float | None,
    close: float | None,
    split_factor: float = 1.0,
) -> bool:
    """Return True when fund implied price matches split-adjusted close within PRICE_TOLERANCE."""
    if not is_number(holding_price) or not is_number(close) or not is_number(split_factor):
        return False
    if holding_price <= 0 or close <= 0 or split_factor <= 0:
        return False
    return abs(float(holding_price) / (float(close) * float(split_factor)) - 1.0) <= PRICE_TOLERANCE


def close_lookup(
    history: Mapping[str, DailyHistory],
) -> Callable[[str, str], tuple[float | None, float]]:
    """Build ``close_on(ticker, iso_date) -> (close, post_date_split_factor)`` from history."""

    def close_on(ticker: str, when: str) -> tuple[float | None, float]:
        entry = history.get(ticker)
        if entry is None:
            return None, 1.0
        factor = 1.0
        for split_day, ratio in entry.splits:
            if split_day > when and is_number(ratio) and ratio > 0:
                factor *= float(ratio)
        return entry.closes_at.get(when), factor

    return close_on


def _match_holding(
    holding: Holding,
    cands: Sequence[Candidate],
    close_on: Callable[[str, str], tuple[float | None, float]],
    when: str,
) -> tuple[str | None, dict[str, Any] | None]:
    """Price-confirm one holding against candidate tickers, returning (ticker, unmatched_row)."""
    ok: list[tuple[float, Candidate]] = []
    unpriced: list[str] = []
    mismatched: list[str] = []
    h_price = holding.price
    for cand in cands:
        close, split = close_on(cand.ticker, when)
        if close is None:
            unpriced.append(cand.ticker)
        elif price_matches(h_price, close, split) and h_price is not None:
            ok.append((abs(h_price / (close * split) - 1.0), cand))
        else:
            mismatched.append(cand.ticker)
    if ok:
        ok.sort(key=lambda pair: pair[0])
        return ok[0][1].ticker, None
    parts: list[str] = []
    if unpriced:
        tickers_str = ", ".join(unpriced[:MAX_REASON_TICKERS])
        parts.append(f"no Yahoo Finance price for {tickers_str} on {when}")
    if mismatched:
        tickers_str = ", ".join(mismatched[:MAX_REASON_TICKERS])
        parts.append(f"price on {when} does not match {tickers_str}")
    reason = "; ".join(parts) or "no company with this name in SEC's ticker list"
    return None, {
        "fund": holding.fund,
        "name": holding.name,
        "cusip": holding.cusip,
        "isin": holding.isin,
        "weight": holding.weight,
        "reason": reason,
        "no_price": bool(unpriced),
    }


def resolve_holdings(
    holdings: Sequence[Holding],
    index: TickerIndex,
    close_on: Callable[[str, str], tuple[float | None, float]],
    period_of: Mapping[str, str],
) -> tuple[dict[str, list[Holding]], list[dict[str, Any]]]:
    """Confirm candidate tickers by report-date price, returning ``(matched, unmatched)``."""
    matched: dict[str, list[Holding]] = {}
    unmatched: list[dict[str, Any]] = []
    for holding in holdings:
        ticker, miss = _match_holding(
            holding, index.candidates(holding), close_on, period_of[holding.fund]
        )
        if ticker is not None:
            matched.setdefault(ticker, []).append(holding)
        elif miss is not None:
            unmatched.append(miss)
    return matched, unmatched


def members_from_matched(
    matched: Mapping[str, Sequence[Holding]],
    index: TickerIndex,
    reports: Sequence[Report],
) -> list[dict[str, Any]]:
    """Merge matched holdings per ticker with per-fund weights, shares, values, and max weight."""
    periods = {report.fund.symbol: report.period for report in reports}
    members: list[dict[str, Any]] = []
    for ticker, items in sorted(matched.items()):
        funds_data: dict[str, dict[str, Any]] = {}
        for item in items:
            slot = funds_data.setdefault(
                item.fund,
                {"weight": 0.0, "shares": 0.0, "value": 0.0, "as_of": periods[item.fund]},
            )
            slot["weight"] += item.weight or 0.0
            slot["shares"] += item.shares or 0.0
            slot["value"] += item.value or 0.0
        clean_name = SLASH_SUFFIX_RE.sub("", items[0].name).strip()
        members.append(
            {
                "ticker": ticker,
                "name": clean_name,
                "cik": index.cik_of(ticker),
                "weight": max(float(slot["weight"]) for slot in funds_data.values()),
                "data": {"funds": funds_data, "cusip": items[0].cusip, "isin": items[0].isin},
            }
        )
    return members


def build_dividend_universe(
    client: SecClient,
    price_lookup: Callable[[Sequence[str], Sequence[str]], Mapping[str, DailyHistory]],
    *,
    funds: Sequence[Fund] = FUNDS,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any], Mapping[str, DailyHistory]]:
    """Build price-confirmed SCHD/VIG/VYM holdings universe from SEC Form N-PORT filings.

    Args:
        client: Rate-limited SEC EDGAR client.
        price_lookup: Bulk market history callback ``(tickers, report_dates) -> DailyHistory map``.
        funds: Dividend ETFs to fetch (defaults to SCHD, VIG, VYM).
        progress_cb: Optional status callback invoked during multi-step resolution.

    Returns:
        Tuple of ``(members, info, prices)`` where ``info`` includes fund metadata and unmatched.

    Raises:
        UniverseError: If no prices return or unpriced holdings exceed ``MAX_NO_PRICE_SHARE``.
    """
    notify = progress_cb or (lambda _msg: None)
    notify("Reading SCHD, VIG and VYM holdings from their N-PORT reports (SEC EDGAR)...")
    reports = fetch_nport_reports(client, funds)
    index = TickerIndex.load(client)
    holdings = [item for report in reports for item in report.holdings]
    tickers = sorted({cand.ticker for item in holdings for cand in index.candidates(item)})
    periods = {report.fund.symbol: report.period for report in reports}
    notify(f"Confirming {len(holdings)} holdings by price ({len(tickers)} candidate tickers)...")
    prices = price_lookup(tickers, tuple(sorted(set(periods.values()))))
    if not prices:
        raise UniverseError(
            "Yahoo Finance returned no prices, so the holdings could not be matched to tickers."
        )
    matched, unmatched = resolve_holdings(holdings, index, close_lookup(prices), periods)
    no_price = sum(1 for item in unmatched if item.get("no_price"))
    if no_price > max(MIN_NO_PRICE_GUARD, MAX_NO_PRICE_SHARE * len(holdings)):
        raise UniverseError(
            f"Yahoo Finance returned no prices for {no_price} of {len(holdings)} holdings, so "
            "they could not be matched to tickers; the saved list is kept. Try again later."
        )
    members = members_from_matched(matched, index, reports)
    info: dict[str, Any] = {
        "funds": [report.to_dict() for report in reports],
        "holdings": len(holdings),
        "members": len(members),
        "unmatched": unmatched,
    }
    return members, info, prices


__all__ = [
    "FUNDS",
    "INDEX_NAME",
    "INFO_KEY",
    "LISTING_TTL",
    "MAX_NO_PRICE_SHARE",
    "PRICE_TOLERANCE",
    "Candidate",
    "Fund",
    "Holding",
    "Report",
    "TickerIndex",
    "UniverseError",
    "build_dividend_universe",
    "close_lookup",
    "fetch_nport_report",
    "fetch_nport_reports",
    "list_nport_filings",
    "members_from_matched",
    "name_key",
    "parse_nport_report",
    "price_matches",
    "resolve_holdings",
]
