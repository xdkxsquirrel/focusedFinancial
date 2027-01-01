"""SCHD/VIG/VYM dividend ETF screener refresh, post-analysis 10-K finish, and yield row builder."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import date
from typing import Any

from focused_financial.engine.classification import sector_from_sic
from focused_financial.engine.config import DIVIDEND_ANALYSE_FLOOR
from focused_financial.engine.dividend_universe import (
    INDEX_NAME,
    INFO_KEY,
    UniverseError,
    build_dividend_universe,
)
from focused_financial.engine.dividends import assess_dividends, dividend_yield, sec_dividend_facts
from focused_financial.engine.market_bulk import DailyHistory
from focused_financial.engine.screening_store import DividendListWrite, Store
from focused_financial.engine.sec_client import SecClient
from focused_financial.engine.util import is_number, parse_date, utcnow_iso

# Abort refresh when matched count shrinks below 80% of saved list (likely download failure).
MIN_KEPT_SHARE: float = 0.80
# Prefer newer dividend-history close when analysis price lags by more than 3 days.
STALE_ANALYSIS_DAYS: int = 3
# Analysis price / close ratio outside [0.70, 1.43] flags a potential split or crash (>30% gap).
SPLIT_SUSPECT_LO: float = 0.70
SPLIT_SUSPECT_HI: float = 1.43

_DETAIL_KEYS: tuple[str, ...] = (
    "basis",
    "frequency",
    "latest",
    "ttm",
    "specials",
    "notes",
    "check",
    "source",
    "sec",
)


def _coerce_pairs(raw: object) -> list[tuple[str, float]]:
    """Coerce stored JSON ``[[date_iso, num], ...]`` sequences into typed ``(str, float)`` pairs."""
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return []
    return [
        (str(entry[0]), float(entry[1]))
        for entry in raw
        if isinstance(entry, Sequence)
        and not isinstance(entry, (str, bytes))
        and len(entry) >= 2
        and is_number(entry[1])
    ]


def _build_dividend_record(history: DailyHistory | None, today: date) -> dict[str, Any]:
    """Create a serializable dividend record and initial assessment from bulk DailyHistory."""
    events = list(history.dividends) if history is not None else []
    splits = list(history.splits) if history is not None else []
    return {
        "as_of": today.isoformat(),
        "events": [[dt, amt] for dt, amt in events],
        "have_history": history is not None,
        "price": history.last_close if history is not None else None,
        "price_date": history.last_date if history is not None else None,
        "splits": [[dt, ratio] for dt, ratio in splits],
        "assessment": assess_dividends(
            events, today, have_history=history is not None, splits=splits
        ),
    }


def _enrich_from_analysis(
    rec: dict[str, Any], result: Mapping[str, Any] | None, today: date
) -> None:
    """Attach SIC sector metadata and re-run dividend assessment with 10-K cross-check facts."""
    if not result:
        return
    profile = result.get("profile")
    if isinstance(profile, Mapping):
        raw_sic = profile.get("sic")
        rec.update(
            sic=raw_sic,
            industry=profile.get("sic_description"),
            sector=sector_from_sic(str(raw_sic) if raw_sic is not None else None),
        )
    as_of = parse_date(rec.get("as_of")) or today
    rec["assessment"] = assess_dividends(
        _coerce_pairs(rec.get("events")),
        as_of,
        sec=sec_dividend_facts(result),
        have_history=bool(rec.get("have_history", True)),
        splits=_coerce_pairs(rec.get("splits")),
    )


def yield_price(
    rec: Mapping[str, Any], analysis_price: float | None, analyzed_at: str | None
) -> tuple[float | None, str | None, str | None]:
    """Select the safe ``(price, price_date, note)`` yield denominator guarding staleness/splits."""
    raw_close = rec.get("price")
    close = float(raw_close) if is_number(raw_close) and raw_close > 0 else None
    close_date = str(rec["price_date"]) if rec.get("price_date") else None
    analyzed_day = (analyzed_at or "")[:10] or None
    if not is_number(analysis_price) or analysis_price <= 0:
        return (close, close_date, None) if close is not None else (None, None, None)
    anal_px = float(analysis_price)
    if close is None:
        return anal_px, analyzed_day, None
    close_dt, anal_dt = parse_date(close_date), parse_date(analyzed_day)
    if (
        close_dt is not None
        and anal_dt is not None
        and (close_dt - anal_dt).days > STALE_ANALYSIS_DAYS
    ):
        note = (
            f"Yield on the ${close:.2f} close of {close_date}, "
            f"newer than the analysis price of {analyzed_day}."
        )
        return close, close_date, note
    if not (SPLIT_SUSPECT_LO <= anal_px / close <= SPLIT_SUSPECT_HI):
        note = (
            f"Yield on the ${close:.2f} close of {close_date}, when the dividend history was read: "
            f"the analysis price ${anal_px:.2f} differs by more than 30% "
            "(a stock split?). Refresh the list."
        )
        return close, close_date, note
    return anal_px, analyzed_day, None


def dividend_row_fields(
    rec: Mapping[str, Any] | None, analysis_price: float | None, analyzed_at: str | None
) -> dict[str, Any]:
    """Build table/detail dividend fields ``(dividend_annual, dividend_yield, dividend)``."""
    record = rec or {}
    raw_assessment = record.get("assessment")
    assessment: Mapping[str, Any] = raw_assessment if isinstance(raw_assessment, Mapping) else {}
    price, price_date, note = yield_price(record, analysis_price, analyzed_at)
    detail: dict[str, Any] | None = None
    if assessment:
        detail = {key: assessment.get(key) for key in _DETAIL_KEYS}
        detail.update(price=price, price_date=price_date, price_note=note)
    raw_annual = assessment.get("annual")
    annual = float(raw_annual) if is_number(raw_annual) else None
    return {
        "dividend_annual": annual,
        "dividend_yield": dividend_yield(annual, price),
        "dividend": detail,
    }


def _wants_analysis(rec: Mapping[str, Any] | None) -> bool:
    """Return True when yield is unknown or exceeds DIVIDEND_ANALYSE_FLOOR (0.8%)."""
    yld = dividend_row_fields(rec, None, None)["dividend_yield"]
    return yld is None or float(yld) > DIVIDEND_ANALYSE_FLOOR


def saved_dividend_tickers(store: Store) -> list[str]:
    """Return stored dividend ETF holdings qualifying for analysis when live refresh fails."""
    records = store.screening.dividends()
    return [
        str(m["ticker"])
        for m in store.screening.index_members(INDEX_NAME)
        if _wants_analysis(records.get(str(m["ticker"])))
    ]


def refresh_dividend_universe(
    store: Store,
    client: SecClient,
    price_lookup: Callable[[Sequence[str], Sequence[str]], Mapping[str, DailyHistory]],
    *,
    today: date | None = None,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[list[str], dict[str, Any]]:
    """Rebuild SCHD/VIG/VYM holdings and dividend records atomically in SQLite."""
    as_of, notify = today or date.today(), progress_cb or (lambda _msg: None)
    members, raw_info, prices = build_dividend_universe(client, price_lookup, progress_cb=notify)
    saved_info = store.screening.index_info(INDEX_NAME)
    saved_count = int(saved_info["count"]) if saved_info is not None else 0
    if saved_count > 0 and len(members) < MIN_KEPT_SHARE * saved_count:
        raise UniverseError(
            f"Only {len(members)} companies were matched, against {saved_count} in the saved "
            "list; the saved list is kept. Try again later."
        )
    notify(f"Working out the dividends of {len(members)} companies...")
    records = {
        str(m["ticker"]): _build_dividend_record(prices.get(str(m["ticker"])), as_of)
        for m in members
    }
    for ticker, rec in records.items():
        _enrich_from_analysis(rec, store.analyses.get_analysis(ticker), as_of)
    todo = [str(m["ticker"]) for m in members if _wants_analysis(records[str(m["ticker"])])]
    info: dict[str, Any] = {
        **raw_info,
        "refreshed_at": utcnow_iso(),
        "analyse_floor": DIVIDEND_ANALYSE_FLOOR,
        "to_analyse": len(todo),
    }
    funds_desc = ", ".join(f"{f['symbol']} as of {f['period']}" for f in info["funds"])
    bundle = DividendListWrite(
        INDEX_NAME, members, f"SEC EDGAR N-PORT holdings ({funds_desc})", records, INFO_KEY, info
    )
    store.screening.save_dividend_list(bundle)
    return todo, info


def finish_dividend_screen(
    store: Store, tickers: Sequence[str] | None = None, *, today: date | None = None
) -> int:
    """Enrich stored dividend records with 10-K DPS cross-checks and SIC sectors after analysis."""
    as_of, records = today or date.today(), store.screening.dividends()
    wanted = set(tickers) if tickers is not None else set(records)
    updated: dict[str, dict[str, Any]] = {}
    for ticker in sorted(wanted & set(records)):
        result = store.analyses.get_analysis(ticker)
        if result is not None:
            _enrich_from_analysis(records[ticker], result, as_of)
            updated[ticker] = records[ticker]
    if updated:
        store.screening.save_dividends(updated)
    return len(updated)


__all__ = [
    "MIN_KEPT_SHARE",
    "SPLIT_SUSPECT_HI",
    "SPLIT_SUSPECT_LO",
    "STALE_ANALYSIS_DAYS",
    "dividend_row_fields",
    "finish_dividend_screen",
    "refresh_dividend_universe",
    "saved_dividend_tickers",
    "yield_price",
]
