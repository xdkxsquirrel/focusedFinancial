"""Single-company end-to-end analysis orchestrator and zero-network live recalculator."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from focused_financial.engine.analysis_extract import (
    ENGINE_VERSION,
    EXTRACT_VERSION,
    PROXY_MAX_AGE_DAYS,
    is_analysis_fresh,
)
from focused_financial.engine.analysis_serialize import (
    attach_scoring_and_explanation,
    build_analysis_record,
    summarize_analysis,
)
from focused_financial.engine.analysis_steps import (
    build_recalc_inputs,
    evaluate_gates_step,
    extract_statements_step,
    resolve_price,
    run_valuation_step,
)
from focused_financial.engine.config import TTL_COMPANY_FACTS, AppConfig
from focused_financial.engine.errors import AnalysisError, SecClientError
from focused_financial.engine.filings import (
    Filing,
    TickerNotFoundError,
    company_profile,
    get_submissions,
    is_valid_ticker,
    latest_filings,
    lookup_cik,
    normalize_ticker,
)
from focused_financial.engine.history import annual_history, detect_splits
from focused_financial.engine.market import MarketFetcher, get_market_data
from focused_financial.engine.metrics import growth_table, research_prompts, roic_series
from focused_financial.engine.models import ManualSection
from focused_financial.engine.screening_store import Store
from focused_financial.engine.sec_client import SecClient
from focused_financial.engine.util import json_safe, utcnow, utcnow_iso
from focused_financial.engine.xbrl import COMPANY_FACTS_URL, CompanyFacts


@dataclass(frozen=True)
class AnalyzeContext:
    """Explicit dependency bundle injected into analyze_company (no hidden global state)."""

    config: AppConfig
    store: Store
    client: SecClient
    market_fetcher: MarketFetcher | None = None
    today: date | None = None
    progress_cb: Callable[[str], None] | None = None


def _load_sec_inputs(
    symbol: str, ctx: AnalyzeContext, *, force: bool
) -> tuple[int, str, dict[str, Any], dict[str, Filing | None], CompanyFacts]:
    """Fetch CIK, submissions, latest filings, and US-GAAP CompanyFacts from SEC EDGAR."""
    try:
        cik, title = lookup_cik(ctx.client, symbol, force=force)
        sub = get_submissions(ctx.client, cik, force=force)
        filings = latest_filings(ctx.client, cik, sub, force=force)
    except (SecClientError, TickerNotFoundError) as exc:
        raise AnalysisError(str(exc)) from exc
    if filings["10-K"] is None and filings["10-Q"] is None:
        raise AnalysisError(f"{symbol} has no 10-K or 10-Q filings on SEC EDGAR.")
    try:
        raw_facts = ctx.client.get_json(
            COMPANY_FACTS_URL.format(cik=cik), ttl=TTL_COMPANY_FACTS, force=force
        )
    except SecClientError as exc:
        raise AnalysisError(f"XBRL financial data unavailable for {symbol}: {exc}") from exc
    facts_root = raw_facts.get("facts") if isinstance(raw_facts, Mapping) else None
    if not isinstance(facts_root, Mapping) or "us-gaap" not in facts_root:
        raise AnalysisError(f"{symbol} does not report US-GAAP XBRL data.")
    return cik, title, company_profile(sub), filings, CompanyFacts(raw_facts)


def _build_live_valuation_inputs(
    gated: Mapping[str, Any],
    facts: CompanyFacts,
    market: Any,
    price_info: tuple[float | None, str, str | None],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute annual history, Big Five, ROIC, and assemble valuation input mapping."""
    price, price_source, price_date = price_info
    annual = annual_history(facts)
    big5, roic = growth_table(annual), roic_series(annual)
    val_in = {
        "ttm": gated["ttm"],
        "classes": gated["gov"].classes,
        "market": market,
        "latest_period": gated["latest_period"],
        "splits": detect_splits(facts),
        "annual": annual,
        "big_five": big5,
        "cf": gated["cf"],
        "price": price,
        "price_source": price_source,
        "price_date": price_date,
        "kind": gated["classification"].kind,
        "debt_total": gated["debt"].total if gated["debt"] is not None else None,
    }
    return val_in, annual, big5, roic


def _assemble_and_save(
    ctx: AnalyzeContext,
    gated: dict[str, Any],
    facts: CompanyFacts,
    meta: Mapping[str, Any],
    today: date,
) -> dict[str, Any]:
    """Compute metrics, valuation, decision, ranking, explanation, and persist to SQLite."""
    symbol = str(meta["symbol"])
    manual: Mapping[str, Mapping[str, Any]] = meta["manual"]
    market = get_market_data(symbol, fetcher=ctx.market_fetcher)
    if market.error:
        gated["errors"].append(market.error)
    mval = manual.get(ManualSection.VALUATION.value) or {}
    price_info = resolve_price(market.price, market.price_date, mval)
    val_in, annual, big5, roic = _build_live_valuation_inputs(gated, facts, market, price_info)
    prompts = research_prompts(
        annual, gated["ttm"], gated["fin_dict"].get("debt"), gated["fin_dict"].get("fcf")
    )
    valuation, outcome = run_valuation_step(val_in, gated["fin_gate"], gated["gov_gate"], mval)
    core = {
        **gated,
        **meta,
        "market": market,
        "price": price_info[0],
        "price_source": price_info[1],
        "price_date": price_info[2],
        "annual": annual,
        "big_five": big5,
        "roic": roic,
        "prompts": prompts,
        "config": ctx.config,
    }
    raw = build_analysis_record(core, gated["fin_dict"], gated["gov_dict"], valuation, outcome)
    result = attach_scoring_and_explanation(raw, ctx.store, symbol, today)
    ctx.store.analyses.save_analysis(result, summarize_analysis(result))
    return result


def analyze_company(ticker: str, ctx: AnalyzeContext, *, force: bool = False) -> dict[str, Any]:
    """Run full gate-first SEC analysis for one ticker, reusing fresh cached results."""
    symbol = normalize_ticker(ticker)
    if not is_valid_ticker(symbol):
        raise AnalysisError(f"'{ticker}' is not a valid ticker symbol.")
    now = utcnow()
    today = ctx.today or now.date()
    manual = ctx.store.analyses.get_manual(symbol)
    if not force:
        saved = ctx.store.analyses.get_analysis(symbol)
        if is_analysis_fresh(saved, manual, now):
            assert saved is not None
            return saved
    if ctx.progress_cb:
        ctx.progress_cb(f"Analyzing {symbol} from SEC EDGAR...")
    cik, title, profile, filings, facts = _load_sec_inputs(symbol, ctx, force=force)
    issuer = str(profile.get("name") or title)
    extracted = extract_statements_step(
        ctx.client, ctx.store.analyses, filings, facts, (issuer, today)
    )
    gated = evaluate_gates_step(extracted, filings, profile, manual, today)
    meta = {
        "symbol": symbol,
        "cik": cik,
        "name": issuer,
        "profile": profile,
        "filings": filings,
        "manual": manual,
    }
    return _assemble_and_save(ctx, gated, facts, meta, today)


def recalculate_valuation(
    store: Store, ticker: str, overrides: Mapping[str, Any], *, today: date | None = None
) -> dict[str, Any]:
    """Recompute valuation, decision, ranking, and explanation completely offline."""
    symbol = normalize_ticker(ticker)
    saved = store.analyses.get_analysis(symbol)
    if saved is None:
        raise AnalysisError(f"No saved analysis found for '{symbol}' to recalculate.")
    fin_basis = str((saved.get("basis") or {}).get("financial") or "")
    existing = store.analyses.get_manual(symbol).get(ManualSection.VALUATION.value) or {}
    merged = {
        k: v for k, v in {**existing, **overrides}.items() if k not in {"entered_at", "basis"}
    }
    store.analyses.set_manual(symbol, ManualSection.VALUATION, merged, fin_basis)
    manual = store.analyses.get_manual(symbol)
    mval = manual.get(ManualSection.VALUATION.value) or {}
    val_in, fin_gate, gov_gate = build_recalc_inputs(saved, mval)
    valuation, outcome = run_valuation_step(val_in, fin_gate, gov_gate, mval)
    updated = {
        **saved,
        "analyzed_at": utcnow_iso(),
        "price": val_in["price"],
        "price_source": val_in["price_source"],
        "price_date": val_in["price_date"],
        "valuation": valuation,
        "decision": json_safe(outcome),
        "manual": manual,
    }
    result = attach_scoring_and_explanation(updated, store, symbol, today or utcnow().date())
    store.analyses.save_analysis(result, summarize_analysis(result))
    return result


__all__ = [
    "ENGINE_VERSION",
    "EXTRACT_VERSION",
    "PROXY_MAX_AGE_DAYS",
    "AnalyzeContext",
    "analyze_company",
    "is_analysis_fresh",
    "recalculate_valuation",
    "summarize_analysis",
]
