"""Unified ranked listing, enrichment, and offline rescoring service for screening views."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from focused_financial.engine.analysis_serialize import summarize_analysis
from focused_financial.engine.classification import sector_from_sic
from focused_financial.engine.dividend_screen import dividend_row_fields
from focused_financial.engine.dividend_universe import INDEX_NAME as DIVIDEND_INDEX
from focused_financial.engine.filings import normalize_ticker
from focused_financial.engine.index_members import INDEX_NAME as SP500_INDEX
from focused_financial.engine.judgment import summarize_reviews
from focused_financial.engine.ranking import SCORE_VERSION, assign_ranks, score_analysis
from focused_financial.engine.screening_store import Store
from focused_financial.engine.util import is_number, json_safe, utcnow

# Canonical filing_cache key prefix for on-demand SEC management evidence (8-K/Form 4/PvP).
MANAGEMENT_CACHE_PREFIX: str = "MGMT:"
# Part A binding override constants applied when any qualitative rating is 1/5 (failing).
JUDGMENT_FAIL_DECISION: str = "DO_NOT_INVEST"
JUDGMENT_FAIL_LABEL: str = "DO NOT INVEST - YOUR JUDGMENT"
JUDGMENT_FAIL_TONE: str = "fail"
JUDGMENT_FAIL_TIER: int = 4  # Tier 4 matches DO_NOT_INVEST precedence in ranking.TIERS.


def management_cache_key(ticker: str) -> str:
    """Return the canonical ``filing_cache`` key storing SEC management data for ``ticker``."""
    return f"{MANAGEMENT_CACHE_PREFIX}{normalize_ticker(ticker)}"


def rescore_stored(store: Store, *, only_outdated: bool = True) -> int:
    """Recompute investability scores offline for stored analyses without writing decision logs.

    Args:
        store: Unified SQLite store facade.
        only_outdated: When True, only rescore analyses whose ``ranking.version != SCORE_VERSION``.

    Returns:
        Number of stored analyses rescored and updated.
    """
    updated = 0
    for ticker, result in store.analyses.iter_results():
        ranking = result.get("ranking")
        current = ranking.get("version") if isinstance(ranking, Mapping) else None
        if only_outdated and current == SCORE_VERSION:
            continue
        rescored = {**result, "ranking": json_safe(score_analysis(result))}
        store.analyses.update_scores(ticker, rescored, summarize_analysis(rescored))
        updated += 1
    return updated


def _cached_mgmt_events(store: Store, ticker: str) -> list[Mapping[str, Any]]:
    """Load cached SEC 8-K events for ``ticker`` from ``filing_cache``, if present."""
    cached = store.analyses.get_filing_cache(management_cache_key(ticker))
    events = cached.get("events") if isinstance(cached, Mapping) else None
    if not isinstance(events, list):
        return []
    return [ev for ev in events if isinstance(ev, Mapping)]


def _enrich_sector_and_index(row: dict[str, Any], sp500_member: Mapping[str, Any] | None) -> None:
    """Attach S&P 500 membership and prefer GICS sector over SIC-derived sector."""
    row["in_sp500"] = sp500_member is not None
    sp_sector = sp500_member.get("sector") if sp500_member is not None else None
    sic_val = row.get("sic")
    row["sector"] = sp_sector or sector_from_sic(str(sic_val) if sic_val is not None else None)
    row["sub_industry"] = sp500_member.get("sub_industry") if sp500_member is not None else None


def _enrich_dividend(
    row: dict[str, Any],
    div_rec: Mapping[str, Any] | None,
    div_member: Mapping[str, Any] | None,
) -> None:
    """Attach smart dividend annual/yield fields and SCHD/VIG/VYM ETF membership weights."""
    raw_price = row.get("price")
    price = float(raw_price) if is_number(raw_price) else None
    analyzed_at = str(row["analyzed_at"]) if row.get("analyzed_at") else None
    row.update(dividend_row_fields(div_rec, price, analyzed_at))
    row["in_dividend"] = div_member is not None
    if div_member is not None:
        raw_data = div_member.get("data")
        funds_map = raw_data.get("funds") if isinstance(raw_data, Mapping) else None
        row["dividend_weight"] = div_member.get("weight")
        row["dividend_funds"] = dict(funds_map) if isinstance(funds_map, Mapping) else {}
    else:
        row["dividend_weight"] = None
        row["dividend_funds"] = {}


def _enrich_judgment(
    row: dict[str, Any],
    reviews: Sequence[Mapping[str, Any]],
    store: Store,
    today: date,
) -> None:
    """Attach latest qualitative review summary and enforce Part A failing-score downgrade."""
    if reviews:
        events = _cached_mgmt_events(store, str(row["ticker"]))
        summary = summarize_reviews(
            reviews,
            current_basis=str(row.get("basis") or ""),
            events=events,
            today=today,
        )
    else:
        summary = {"reviewed": False}
    row["judgment"] = summary
    if summary.get("failed"):
        row["mechanical_decision"] = {
            "code": row.get("decision_code"),
            "label": row.get("decision_label"),
            "tone": row.get("decision_tone"),
            "tier": row.get("tier"),
        }
        row["decision_code"] = JUDGMENT_FAIL_DECISION
        row["decision_label"] = JUDGMENT_FAIL_LABEL
        row["decision_tone"] = JUDGMENT_FAIL_TONE
        row["tier"] = JUDGMENT_FAIL_TIER


def _allowed_tickers(
    store: Store,
    index_name: str | None,
    sp500_map: Mapping[str, Any],
    div_map: Mapping[str, Any],
) -> set[str] | None:
    """Resolve optional universe membership filter set for ``index_name``."""
    if index_name is None:
        return None
    if index_name == SP500_INDEX:
        return set(sp500_map)
    if index_name == DIVIDEND_INDEX:
        return set(div_map)
    return {str(m["ticker"]) for m in store.screening.index_members(index_name)}


def list_ranked_analyses(
    store: Store,
    *,
    index_name: str | None = None,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Return enriched, tier-first ranked analysis rows for S&P 500, Dividend, or full views."""
    summaries = store.analyses.list_summaries()
    if any(item.get("score_version") != SCORE_VERSION for item in summaries):
        rescore_stored(store, only_outdated=True)
        summaries = store.analyses.list_summaries()
    sp500_map = {str(m["ticker"]): m for m in store.screening.index_members(SP500_INDEX)}
    div_map = {str(m["ticker"]): m for m in store.screening.index_members(DIVIDEND_INDEX)}
    div_records = store.screening.dividends()
    latest_reviews = store.screening.latest_judgments()
    allowed = _allowed_tickers(store, index_name, sp500_map, div_map)
    as_of = today or utcnow().date()
    rows: list[dict[str, Any]] = []
    for summary in summaries:
        ticker = str(summary.get("ticker") or "")
        if allowed is not None and ticker not in allowed:
            continue
        row = dict(summary)
        _enrich_sector_and_index(row, sp500_map.get(ticker))
        _enrich_dividend(row, div_records.get(ticker), div_map.get(ticker))
        _enrich_judgment(row, latest_reviews.get(ticker, ()), store, as_of)
        rows.append(row)
    return assign_ranks(rows)


__all__ = [
    "JUDGMENT_FAIL_DECISION",
    "JUDGMENT_FAIL_LABEL",
    "JUDGMENT_FAIL_TIER",
    "JUDGMENT_FAIL_TONE",
    "MANAGEMENT_CACHE_PREFIX",
    "list_ranked_analyses",
    "management_cache_key",
    "rescore_stored",
]
