"""Offline unit tests for resumable, cancellable chunked batch screening."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from focused_financial.engine.analysis import ENGINE_VERSION, AnalyzeContext
from focused_financial.engine.batch import (
    CHUNK_SIZE,
    DEFAULT_MAX_AGE_HOURS,
    DEFAULT_WORKERS,
    MAX_SURFACED_ERRORS,
    BatchOptions,
    BatchProgress,
    run_batch,
)
from focused_financial.engine.config import load_app_config
from focused_financial.engine.errors import AnalysisError, SecClientError
from focused_financial.engine.paths import PathResolveContext, resolve_runtime_paths
from focused_financial.engine.screening_store import Store
from focused_financial.engine.sec_client import SecClient
from focused_financial.engine.util import utcnow


def _make_ctx(tmp_path: Path, *, progress_cb: Any = None) -> AnalyzeContext:
    """Create an offline AnalyzeContext backed by an isolated temporary SQLite store."""
    path_ctx = PathResolveContext(
        frozen=False,
        env={
            "FOCUSED_FINANCIAL_DATA_DIR": str(tmp_path),
            "EDGAR_IDENTITY": "Test test@example.com",
        },
    )
    paths = resolve_runtime_paths(path_ctx)
    paths.ensure_writable_dirs()
    cfg = load_app_config(paths, env=path_ctx.env)
    return AnalyzeContext(
        config=cfg,
        store=Store(paths.db_path),
        client=SecClient(cfg, sleeper=lambda _s: None),
        progress_cb=progress_cb,
    )


def _seed_summary(
    store: Store,
    ticker: str,
    *,
    hours_ago: float,
    engine_version: str = ENGINE_VERSION,
) -> None:
    """Insert a minimal persisted analysis summary with controlled age and engine version."""
    ts = (utcnow() - timedelta(hours=hours_ago)).isoformat(timespec="seconds")
    result = {
        "ticker": ticker,
        "cik": 1000,
        "name": f"{ticker} Corp",
        "analyzed_at": ts,
        "engine_version": engine_version,
        "decision": {"code": "WATCH_LIST"},
        "financial_gate": {"status": "PASS"},
        "governance_gate": {"status": "PASS"},
        "valuation": {},
    }
    summary = {
        "ticker": ticker,
        "analyzed_at": ts,
        "engine_version": engine_version,
        "decision_code": "WATCH_LIST",
    }
    store.analyses.save_analysis(result, summary)


def test_batch_constants_progress_eta_and_to_dict() -> None:
    """Verify exported constants, ETA math, and bounded error serialization."""
    assert DEFAULT_WORKERS == 3
    assert CHUNK_SIZE == 50
    assert DEFAULT_MAX_AGE_HOURS == 24.0
    assert MAX_SURFACED_ERRORS == 50

    prog = BatchProgress(total=10, done=3, analyzed=0, reused=3, started=1000.0)
    assert prog.eta_seconds(now=1005.0) is None

    prog.done = 5
    prog.analyzed = 2
    prog.errors = [{"ticker": f"T{i}", "error": f"err-{i}"} for i in range(60)]
    assert prog.eta_seconds(now=1010.0) == pytest.approx(25.0)
    payload = prog.to_dict(now=1010.0)
    assert payload["elapsed_seconds"] == pytest.approx(10.0)
    assert payload["eta_seconds"] == pytest.approx(25.0)
    assert len(payload["errors"]) == MAX_SURFACED_ERRORS
    assert payload["errors"][0]["ticker"] == "T10"


def test_run_batch_skips_fresh_current_version_and_respects_reanalyze(tmp_path: Path) -> None:
    """Fresh analyses matching ENGINE_VERSION are reused unless reanalyze=True is set."""
    ctx = _make_ctx(tmp_path)
    _seed_summary(ctx.store, "FRESH", hours_ago=2.0, engine_version=ENGINE_VERSION)
    _seed_summary(ctx.store, "STALE", hours_ago=30.0, engine_version=ENGINE_VERSION)
    _seed_summary(ctx.store, "OLDVER", hours_ago=1.0, engine_version="legacy-v0")

    called: list[tuple[str, bool]] = []

    def stub_analyze(ticker: str, _ctx: AnalyzeContext, force: bool) -> dict[str, Any]:
        called.append((ticker, force))
        return {"ticker": ticker}

    prog = run_batch(
        ["fresh", "FRESH", "stale", "oldver", "brk.b", " "],
        ctx,
        options=BatchOptions(workers=1, chunk_size=10, analyze_fn=stub_analyze),
    )
    assert prog.total == 4
    assert prog.reused == 1
    assert prog.analyzed == 3
    assert prog.done == 4
    assert prog.failed == 0
    assert prog.cancelled is False
    assert called == [("STALE", False), ("OLDVER", False), ("BRK-B", False)]

    called.clear()
    prog_re = run_batch(
        ["FRESH", "STALE"],
        ctx,
        options=BatchOptions(reanalyze=True, workers=1, analyze_fn=stub_analyze),
    )
    assert prog_re.reused == 0
    assert prog_re.analyzed == 2
    assert called == [("FRESH", True), ("STALE", True)]


def test_run_batch_chunked_prefetch_error_isolation_and_safe_callbacks(tmp_path: Path) -> None:
    """Chunks trigger prefetch_fn, isolate per-ticker failures, and tolerate callback errors."""
    status_lines: list[str] = []
    snapshots: list[BatchProgress] = []
    prefetched: list[list[str]] = []

    def flaky_progress(snap: BatchProgress) -> None:
        snapshots.append(snap)
        if len(snapshots) == 2:
            raise RuntimeError("ui listener glitch")

    ctx = _make_ctx(tmp_path, progress_cb=status_lines.append)

    def stub_analyze(ticker: str, _ctx: AnalyzeContext, _force: bool) -> dict[str, Any]:
        if ticker == "B":
            raise AnalysisError("no 10-K filings")
        if ticker == "D":
            raise SecClientError("HTTP 503")
        if ticker == "E":
            raise RuntimeError("unexpected boom")
        return {"ticker": ticker}

    def stub_prefetch(chunk: Sequence[str]) -> int:
        prefetched.append(list(chunk))
        return len(chunk)

    prog = run_batch(
        ["A", "B", "C", "D", "E"],
        ctx,
        options=BatchOptions(
            workers=2,
            chunk_size=2,
            on_progress=flaky_progress,
            analyze_fn=stub_analyze,
        ),
        prefetch_fn=stub_prefetch,
    )
    assert prefetched == [["A", "B"], ["C", "D"], ["E"]]
    assert prog.total == 5
    assert prog.done == 5
    assert prog.analyzed == 2
    assert prog.failed == 3
    assert prog.cancelled is False
    err_by_ticker = {item["ticker"]: item["error"] for item in prog.errors}
    assert err_by_ticker["B"] == "no 10-K filings"
    assert err_by_ticker["D"] == "HTTP 503"
    assert "unexpected boom" in err_by_ticker["E"]
    assert snapshots[-1].done == 5
    assert status_lines[-1] == "[5/5] complete"


def test_run_batch_mid_batch_and_precancelled_event(tmp_path: Path) -> None:
    """Setting cancel stops queued work and skips remaining chunks cleanly."""
    ctx = _make_ctx(tmp_path)
    cancel = threading.Event()
    prefetched: list[list[str]] = []
    analyzed: list[str] = []

    def stub_analyze(ticker: str, _ctx: AnalyzeContext, _force: bool) -> dict[str, Any]:
        analyzed.append(ticker)
        if len(analyzed) == 2:
            cancel.set()
        return {"ticker": ticker}

    prog = run_batch(
        ["T1", "T2", "T3", "T4", "T5", "T6"],
        ctx,
        options=BatchOptions(workers=1, chunk_size=2, analyze_fn=stub_analyze),
        cancel=cancel,
        prefetch_fn=lambda chunk: prefetched.append(list(chunk)) or len(chunk),
    )
    assert prog.cancelled is True
    assert prog.current == ""
    assert prog.analyzed == 2
    assert prog.done == 2
    assert analyzed == ["T1", "T2"]
    assert prefetched == [["T1", "T2"]]

    # Pre-cancelled event performs zero prefetches and zero analyses.
    prefetched.clear()
    analyzed.clear()
    prog_pre = run_batch(
        ["T1", "T2"],
        ctx,
        options=BatchOptions(workers=1, chunk_size=2, analyze_fn=stub_analyze),
        cancel=cancel,
        prefetch_fn=lambda chunk: prefetched.append(list(chunk)) or len(chunk),
    )
    assert prog_pre.cancelled is True
    assert prog_pre.done == 0
    assert prefetched == []
    assert analyzed == []
