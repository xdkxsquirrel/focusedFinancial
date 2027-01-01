"""Resumable, cancellable chunked batch screening runner for SEC EDGAR universes."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from focused_financial.engine.analysis import ENGINE_VERSION, AnalyzeContext, analyze_company
from focused_financial.engine.errors import AnalysisError, SecClientError
from focused_financial.engine.filings import normalize_ticker
from focused_financial.engine.util import parse_iso_datetime, utcnow

logger = logging.getLogger(__name__)

DEFAULT_WORKERS: int = 3  # Keep concurrent SEC work polite under the 10 req/s ceiling.
CHUNK_SIZE: int = 50  # Chunk size balancing bulk price prefetch with fast cancel/resume points.
DEFAULT_MAX_AGE_HOURS: float = 24.0  # Reuse analyses younger than 24 hours on batch resume.
MAX_SURFACED_ERRORS: int = 50  # Cap serialized error tail in progress dicts for UI responsiveness.
SECONDS_PER_HOUR: float = 3600.0  # Conversion factor for max_age_hours freshness comparisons.


@dataclass(frozen=True)
class BatchOptions:
    """Immutable configuration controlling batch concurrency, chunking, and freshness reuse."""

    reanalyze: bool = False
    max_age_hours: float = DEFAULT_MAX_AGE_HOURS
    workers: int = DEFAULT_WORKERS
    chunk_size: int = CHUNK_SIZE
    on_progress: Callable[[BatchProgress], None] | None = None
    analyze_fn: Callable[[str, AnalyzeContext, bool], Any] | None = None


@dataclass
class BatchProgress:
    """Progress counters, active status, and error tail for a chunked batch screening run."""

    total: int
    done: int = 0
    analyzed: int = 0
    reused: int = 0
    failed: int = 0
    current: str = ""
    cancelled: bool = False
    errors: list[dict[str, str]] = field(default_factory=list)
    started: float = field(default_factory=time.time)

    def eta_seconds(self, now: float | None = None) -> float | None:
        """Estimate remaining seconds from newly processed tickers, or None before first success."""
        processed = self.analyzed + self.failed
        if self.analyzed <= 0 or processed <= 0:
            return None
        elapsed = max(0.0, (time.time() if now is None else now) - self.started)
        return (elapsed / processed) * max(self.total - self.done, 0)

    def snapshot(self) -> BatchProgress:
        """Return an isolated copy safe to pass to UI progress listeners."""
        return replace(self, errors=list(self.errors))

    def to_dict(self, now: float | None = None) -> dict[str, Any]:
        """Serialize progress counters, ETA, elapsed time, and bounded error tail."""
        ts = time.time() if now is None else now
        data = asdict(self)
        data.pop("started", None)
        data["errors"] = list(self.errors[-MAX_SURFACED_ERRORS:])
        data["eta_seconds"] = self.eta_seconds(now=ts)
        data["elapsed_seconds"] = max(0.0, ts - self.started)
        return data


def _partition_fresh(
    symbols: Sequence[str],
    summaries: Sequence[Mapping[str, Any]],
    options: BatchOptions,
) -> tuple[list[str], int]:
    """Split normalized symbols into ``(tickers_to_analyze, reused_count)``."""
    if options.reanalyze:
        return list(symbols), 0
    stored = {str(item.get("ticker") or ""): item for item in summaries}
    now, max_age_sec = utcnow(), options.max_age_hours * SECONDS_PER_HOUR
    todo: list[str] = []
    reused = 0
    for symbol in symbols:
        summary = stored.get(symbol)
        ts = parse_iso_datetime(summary.get("analyzed_at")) if summary else None
        is_current = summary is not None and summary.get("engine_version") == ENGINE_VERSION
        if is_current and ts is not None and (now - ts).total_seconds() < max_age_sec:
            reused += 1
        else:
            todo.append(symbol)
    return todo, reused


class _BatchRunner:
    """Internal coordinator managing thread-safe progress updates and chunk execution."""

    def __init__(
        self,
        ctx: AnalyzeContext,
        options: BatchOptions,
        cancel: threading.Event,
        progress: BatchProgress,
    ) -> None:
        self._ctx, self._options = ctx, options
        self._cancel, self._progress = cancel, progress
        self._lock = threading.Lock()

    def report(self) -> None:
        """Deliver a thread-safe progress snapshot without allowing callback errors to abort."""
        with self._lock:
            snap = self._progress.snapshot()
        if self._options.on_progress is not None:
            try:
                self._options.on_progress(snap)
            except Exception:
                logger.exception("Batch on_progress callback failed")
        if self._ctx.progress_cb is not None:
            tail = snap.current or ("cancelled" if snap.cancelled else "complete")
            try:
                self._ctx.progress_cb(f"[{snap.done}/{snap.total}] {tail}")
            except Exception:
                logger.exception("Batch status progress_cb failed")

    def _analyze_one(self, ticker: str) -> None:
        """Analyze one ticker unless cancelled, isolating errors into progress.errors."""
        if self._cancel.is_set():
            return
        with self._lock:
            self._progress.current = ticker
        self.report()
        try:
            if self._options.analyze_fn is not None:
                self._options.analyze_fn(ticker, self._ctx, self._options.reanalyze)
            else:
                analyze_company(ticker, self._ctx, force=self._options.reanalyze)
            ok, err = True, None
        except (AnalysisError, SecClientError) as exc:
            ok, err = False, str(exc)
        except Exception as exc:
            logger.exception("Batch analysis of %s failed", ticker)
            ok, err = False, f"unexpected error: {exc}"
        with self._lock:
            self._progress.done += 1
            if ok:
                self._progress.analyzed += 1
            else:
                self._progress.failed += 1
                self._progress.errors.append({"ticker": ticker, "error": err or "unknown error"})
        self.report()

    def run_chunk(
        self,
        chunk: Sequence[str],
        prefetch_fn: Callable[[Sequence[str]], int] | None,
    ) -> None:
        """Prefetch prices for one chunk and execute workers concurrently with cancel checks."""
        if prefetch_fn is not None and not self._cancel.is_set():
            with self._lock:
                self._progress.current = f"prefetching prices for {len(chunk)} companies"
            self.report()
            try:
                prefetch_fn(chunk)
            except Exception as exc:
                logger.warning("Chunk prefetch failed for %d tickers: %s", len(chunk), exc)
        if self._cancel.is_set():
            return
        with ThreadPoolExecutor(max_workers=max(1, self._options.workers)) as pool:
            futures = [pool.submit(self._analyze_one, sym) for sym in chunk]
            try:
                for fut in as_completed(futures):
                    fut.result()
            except BaseException:
                self._cancel.set()
                for fut in futures:
                    fut.cancel()
                raise


def run_batch(
    tickers: Sequence[str],
    ctx: AnalyzeContext,
    *,
    options: BatchOptions = BatchOptions(),
    cancel: threading.Event | None = None,
    prefetch_fn: Callable[[Sequence[str]], int] | None = None,
) -> BatchProgress:
    """Analyze normalized, deduplicated tickers in resumable, cancellable chunks."""
    symbols = list(dict.fromkeys(normalize_ticker(t) for t in tickers if t and t.strip()))
    cancel_ev = cancel if cancel is not None else threading.Event()
    todo, reused = _partition_fresh(symbols, ctx.store.analyses.list_summaries(), options)
    progress = BatchProgress(total=len(symbols), done=reused, reused=reused)
    runner = _BatchRunner(ctx, options, cancel_ev, progress)
    runner.report()
    step = max(1, options.chunk_size)
    for start in range(0, len(todo), step):
        if cancel_ev.is_set():
            break
        runner.run_chunk(todo[start : start + step], prefetch_fn)
    progress.cancelled, progress.current = cancel_ev.is_set(), ""
    runner.report()
    return progress


__all__ = [
    "CHUNK_SIZE",
    "DEFAULT_MAX_AGE_HOURS",
    "DEFAULT_WORKERS",
    "MAX_SURFACED_ERRORS",
    "BatchOptions",
    "BatchProgress",
    "run_batch",
]
