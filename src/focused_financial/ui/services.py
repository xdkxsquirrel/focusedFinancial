"""Desktop service facade delegating Tkinter UI actions cleanly to focused_financial.engine."""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from focused_financial.app import AppContext
from focused_financial.engine.analysis import AnalyzeContext, analyze_company, recalculate_valuation
from focused_financial.engine.batch import BatchOptions, BatchProgress, run_batch
from focused_financial.engine.config import AppConfig, load_app_config
from focused_financial.engine.dividend_screen import (
    finish_dividend_screen,
    refresh_dividend_universe,
    saved_dividend_tickers,
)
from focused_financial.engine.dividend_universe import INFO_KEY as DIVIDEND_INFO_KEY
from focused_financial.engine.errors import AnalysisError, SecClientError
from focused_financial.engine.filings import (
    get_submissions,
    latest_filings,
    lookup_cik,
    normalize_ticker,
)
from focused_financial.engine.index_members import INDEX_NAME as SP500_INDEX
from focused_financial.engine.index_members import fetch_sp500
from focused_financial.engine.judgment import clean_review
from focused_financial.engine.listing import (
    list_ranked_analyses,
    management_cache_key,
    rescore_stored,
)
from focused_financial.engine.management import load_management_record
from focused_financial.engine.market_bulk import CachedMarketFetcher, DailyHistory, daily_history
from focused_financial.engine.models import ManualSection
from focused_financial.engine.paths import RuntimePaths, load_settings, save_settings
from focused_financial.engine.screening_store import Store
from focused_financial.engine.sec_client import BYTES_PER_MEGABYTE, HttpTransport, SecClient
from focused_financial.engine.worksheet import render_worksheet

PriceLookupFn = Callable[[Sequence[str], Sequence[str]], Mapping[str, DailyHistory]]


@dataclass(frozen=True)
class ServiceDeps:
    """Optional injectable dependencies enabling 100% offline testing of DesktopServices."""

    client: SecClient | None = None
    market_fetcher: CachedMarketFetcher | None = None
    transport: HttpTransport | None = None
    price_lookup: PriceLookupFn | None = None
    prefetch_fn: Callable[[Sequence[str]], int] | None = None
    today_fn: Callable[[], date] = date.today


class DesktopServices:
    """Thin facade wiring Tkinter screens to pure engine services without raw SQL or math."""

    def __init__(self, context: AppContext, *, deps: ServiceDeps | None = None) -> None:
        self._paths, self._config, self._store = context.paths, context.config, context.store
        self._deps = deps or ServiceDeps()
        self._client = self._deps.client or SecClient(self._config, transport=self._deps.transport)
        self._market = self._deps.market_fetcher or CachedMarketFetcher()

    @property
    def config(self) -> AppConfig:
        """Return the active immutable AppConfig."""
        return self._config

    @property
    def paths(self) -> RuntimePaths:
        """Return the active RuntimePaths."""
        return self._paths

    @property
    def store(self) -> Store:
        """Return the underlying SQLite Store facade."""
        return self._store

    def _today(self) -> date:
        """Return the current assessment date from the injected clock."""
        return self._deps.today_fn()

    def _analyze_ctx(self, progress_cb: Callable[[str], None] | None = None) -> AnalyzeContext:
        """Assemble an explicit AnalyzeContext for single-company or batch execution."""
        return AnalyzeContext(
            self._config, self._store, self._client, self._market, self._today(), progress_cb
        )

    def analyze(
        self,
        ticker: str,
        *,
        force: bool = False,
        progress_cb: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Run end-to-end SEC EDGAR analysis for ``ticker``."""
        return analyze_company(ticker, self._analyze_ctx(progress_cb), force=force)

    def recalculate(self, ticker: str, overrides: Mapping[str, Any]) -> dict[str, Any]:
        """Recalculate valuation, decision, score, and explanation completely offline."""
        return recalculate_valuation(self._store, ticker, overrides, today=self._today())

    def get_analysis(self, ticker: str) -> dict[str, Any] | None:
        """Load the latest persisted analysis dict for ``ticker``, or None."""
        return self._store.analyses.get_analysis(normalize_ticker(ticker))

    def history(self, ticker: str) -> list[dict[str, Any]]:
        """Return newest-first decision-log transitions for ``ticker``."""
        return self._store.analyses.history(normalize_ticker(ticker))

    def export_worksheet(self, ticker: str) -> str:
        """Render the Section 15 Markdown screening worksheet for a stored ticker."""
        sym = normalize_ticker(ticker)
        result = self._store.analyses.get_analysis(sym)
        if result is None:
            raise AnalysisError(f"No stored analysis found for '{sym}' to export.")
        reviews = self._store.screening.judgments(sym)
        return render_worksheet(result, reviews=reviews)

    def save_manual(
        self,
        ticker: str,
        section: ManualSection | str,
        data: Mapping[str, Any],
        basis: str,
    ) -> None:
        """Persist a filing-pinned manual override section for ``ticker``."""
        self._store.analyses.set_manual(normalize_ticker(ticker), section, data, basis)

    def clear_manual(self, ticker: str, section: ManualSection | str) -> None:
        """Delete a stored manual override section for ``ticker``."""
        self._store.analyses.clear_manual(normalize_ticker(ticker), section)

    def add_judgment(self, ticker: str, payload: Mapping[str, Any], basis: str) -> int:
        """Validate via ``clean_review`` and append a qualitative judgment review."""
        cleaned = clean_review(payload)
        return self._store.screening.add_judgment(normalize_ticker(ticker), cleaned, basis)

    def list_judgments(self, ticker: str) -> list[dict[str, Any]]:
        """Return newest-first append-only qualitative reviews for ``ticker``."""
        return self._store.screening.judgments(normalize_ticker(ticker))

    def delete_judgment(self, ticker: str, judgment_id: int) -> bool:
        """Delete one qualitative review by ID and return True if removed."""
        return self._store.screening.delete_judgment(normalize_ticker(ticker), judgment_id)

    def cached_management(self, ticker: str) -> dict[str, Any] | None:
        """Return cached on-demand SEC management evidence for ``ticker``, if stored."""
        return self._store.analyses.get_filing_cache(management_cache_key(ticker))

    def load_management(self, ticker: str, *, force: bool = False) -> dict[str, Any]:
        """Fetch and cache 8-K events, Form 4 insider trades, and DEF 14A PvP evidence."""
        sym, cache_key = normalize_ticker(ticker), management_cache_key(ticker)
        if not force and (cached := self._store.analyses.get_filing_cache(cache_key)) is not None:
            return cached
        cik, _ = lookup_cik(self._client, sym, force=force)
        submissions = get_submissions(self._client, cik, force=force)
        proxy = latest_filings(self._client, cik, submissions, force=force).get("DEF 14A")
        proxy_html: str | None = None
        if proxy is not None:
            with contextlib.suppress(SecClientError):
                proxy_html = self._client.get_text(proxy.url, force=force)
        record = load_management_record(
            self._client, cik, submissions, proxy_html, today=self._today()
        )
        self._store.analyses.set_filing_cache(cache_key, record)
        return record

    def refresh_sp500(self) -> tuple[int, str]:
        """Download and persist the S&P 500 constituent list, returning ``(count, source)``."""
        members, source = fetch_sp500(transport=self._deps.transport)
        self._store.screening.replace_index_members(
            SP500_INDEX, [m.to_dict() for m in members], source
        )
        return len(members), source

    def sp500_tickers(self) -> list[str]:
        """Return stored S&P 500 ticker symbols."""
        return [str(m["ticker"]) for m in self._store.screening.index_members(SP500_INDEX)]

    def refresh_dividends(
        self, progress_cb: Callable[[str], None] | None = None
    ) -> tuple[list[str], dict[str, Any]]:
        """Refresh SCHD/VIG/VYM N-PORT holdings and smart dividend assessments atomically."""
        lookup: PriceLookupFn = self._deps.price_lookup or (
            lambda tickers, dates: daily_history(tickers, at_dates=dates)
        )
        return refresh_dividend_universe(
            self._store, self._client, lookup, today=self._today(), progress_cb=progress_cb
        )

    def finish_dividends(self, tickers: Sequence[str] | None = None) -> int:
        """Cross-check stored dividend records against completed 10-K analyses."""
        return finish_dividend_screen(self._store, tickers=tickers, today=self._today())

    def saved_dividends(self) -> list[str]:
        """Return qualifying stored dividend ETF tickers when a live refresh is skipped."""
        return saved_dividend_tickers(self._store)

    def dividend_universe_info(self) -> dict[str, Any] | None:
        """Return stored SCHD/VIG/VYM fund report dates and unmatched holdings metadata."""
        return self._store.analyses.get_filing_cache(DIVIDEND_INFO_KEY)

    def run_batch_screen(
        self,
        tickers: Sequence[str],
        options: BatchOptions | None = None,
        cancel: threading.Event | None = None,
    ) -> BatchProgress:
        """Run a resumable, cancellable chunked batch screen with bulk price prefetch."""
        prefetch = self._deps.prefetch_fn or self._market.prefetch
        opts = options or BatchOptions()
        return run_batch(
            tickers, self._analyze_ctx(), options=opts, cancel=cancel, prefetch_fn=prefetch
        )

    def list_ranked(self, index_name: str | None = None) -> list[dict[str, Any]]:
        """Return enriched, tier-first ranked summaries for All, SP500, or DIVIDEND views."""
        return list_ranked_analyses(self._store, index_name=index_name, today=self._today())

    def rescore(self, *, only_outdated: bool = False) -> int:
        """Recompute stored investability scores offline without writing decision logs."""
        return rescore_stored(self._store, only_outdated=only_outdated)

    def update_settings(self, updates: Mapping[str, str]) -> AppConfig:
        """Persist settings updates to settings.json and reload live AppConfig and SecClient."""
        merged = {**load_settings(self._paths.settings_path), **updates}
        save_settings(self._paths.settings_path, merged)
        self._config = load_app_config(self._paths)
        if self._deps.client is None:
            self._client = SecClient(self._config, transport=self._deps.transport)
        return self._config

    def cache_stats(self) -> dict[str, Any]:
        """Return file count and size summary for the local gzipped SEC HTTP cache."""
        if not self._paths.sec_cache_dir.is_dir():
            return {"files": 0, "bytes": 0, "megabytes": 0.0}
        files = list(self._paths.sec_cache_dir.glob("*.gz"))
        total = sum(path.stat().st_size for path in files if path.is_file())
        return {
            "files": len(files),
            "bytes": total,
            "megabytes": round(total / BYTES_PER_MEGABYTE, 2),
        }

    def prune_cache(self, max_bytes: int | None = None) -> int:
        """Evict oldest gzipped SEC cache files exceeding ``max_bytes`` (or configured cap)."""
        return self._client.prune_cache(max_bytes=max_bytes)


__all__ = ["DesktopServices", "PriceLookupFn", "ServiceDeps"]
