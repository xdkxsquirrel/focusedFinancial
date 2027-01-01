"""Headless tests for WorkerController threading/cancellation and DesktopServices delegation."""

from __future__ import annotations

import gzip
import json
import threading
import time
import tkinter as tk
from collections.abc import Iterator, Mapping
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from focused_financial.app import build_app_context
from focused_financial.engine.analysis_serialize import summarize_analysis
from focused_financial.engine.batch import BatchOptions
from focused_financial.engine.errors import AnalysisError, ValidationError
from focused_financial.engine.filings import SUBMISSIONS_URL, TICKERS_URL
from focused_financial.engine.models import ManualSection
from focused_financial.engine.ranking import SCORE_VERSION
from focused_financial.engine.sec_client import HttpResponse, SecClient
from focused_financial.ui.services import DesktopServices, ServiceDeps
from focused_financial.ui.worker import (
    CancelledEvent,
    CompletedEvent,
    ErrorEvent,
    ProgressEvent,
    TaskContext,
    WorkerCallbacks,
    WorkerController,
)


@pytest.fixture()
def tk_root() -> Iterator[tk.Tk]:
    """Provide an isolated withdrawn Tkinter root destroyed after each test."""
    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()


def _pump_until(root: tk.Tk, predicate: Any, timeout: float = 3.0) -> None:
    """Pump Tk events cleanly on the main thread until predicate() turns True."""
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError("Timed out waiting for WorkerController Tk callback")
        root.update()
        time.sleep(0.01)


class _RoutedTransport:
    """Offline HTTP transport mapping exact URLs to canned SEC responses."""

    def __init__(self, routes: Mapping[str, str]) -> None:
        self._routes = dict(routes)
        self.calls: list[str] = []

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
        del headers, timeout
        self.calls.append(url)
        if url not in self._routes:
            return HttpResponse(status_code=404, content=b"not found")
        return HttpResponse(status_code=200, content=self._routes[url].encode("utf-8"))


def test_worker_controller_progress_completion_busy_guard_and_chaining(tk_root: tk.Tk) -> None:
    """WorkerController delivers events on main thread, rejects overlap, and allows chaining."""
    ctrl = WorkerController(tk_root, poll_ms=10)
    main_tid = threading.main_thread().ident
    seen_threads: list[int | None] = []
    progress_msgs: list[str] = []
    completed: list[Any] = []
    release = threading.Event()

    def task_one(tctx: TaskContext) -> str:
        tctx.report("step 1", 1)
        release.wait(timeout=2.0)
        tctx.report("step 2", 2)
        return "ok-1"

    def on_progress(ev: ProgressEvent) -> None:
        seen_threads.append(threading.current_thread().ident)
        progress_msgs.append(ev.message)

    def on_complete(ev: CompletedEvent) -> None:
        seen_threads.append(threading.current_thread().ident)
        assert ctrl.is_busy is False
        completed.append(ev.value)

    job_id = ctrl.submit(
        task_one, WorkerCallbacks(on_progress=on_progress, on_complete=on_complete)
    )
    assert job_id == 1
    assert ctrl.is_busy is True
    # Overlapping submission is rejected cleanly while busy.
    assert ctrl.submit(lambda _t: "ignored") is None

    release.set()
    _pump_until(tk_root, lambda: len(completed) == 1)
    assert progress_msgs == ["step 1", "step 2"]
    assert completed == ["ok-1"]
    assert all(tid == main_tid for tid in seen_threads)
    ctrl.shutdown()


def test_worker_controller_error_cancellation_and_shutdown(tk_root: tk.Tk) -> None:
    """WorkerController surfaces errors, honors cooperative cancel, and shuts down cleanly."""
    ctrl = WorkerController(tk_root, poll_ms=10)
    errors: list[ErrorEvent] = []
    cancelled: list[CancelledEvent] = []

    def failing_task(_tctx: TaskContext) -> None:
        raise ValueError("bad input")

    ctrl.submit(failing_task, WorkerCallbacks(on_error=errors.append))
    _pump_until(tk_root, lambda: len(errors) == 1)
    assert errors[0].exc_type == "ValueError"
    assert errors[0].message == "bad input"
    assert ctrl.is_busy is False

    started = threading.Event()

    def cancellable_task(tctx: TaskContext) -> str:
        started.set()
        tctx.cancel.wait(timeout=2.0)
        return "partial"

    ctrl.submit(cancellable_task, WorkerCallbacks(on_cancel=cancelled.append))
    assert started.wait(timeout=2.0)
    assert ctrl.cancel() is True
    _pump_until(tk_root, lambda: len(cancelled) == 1)
    assert cancelled[0].value == "partial"
    assert ctrl.is_busy is False
    ctrl.shutdown()


def test_desktop_services_offline_delegation_settings_cache_and_management(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DesktopServices delegates cleanly to engine store, settings, cache, batch, and management."""
    monkeypatch.delenv("EDGAR_IDENTITY", raising=False)
    app_ctx = build_app_context(data_dir=tmp_path)
    routes = {
        TICKERS_URL: json.dumps({"0": {"ticker": "ACME", "cik_str": 12345, "title": "Acme Corp"}}),
        SUBMISSIONS_URL.format(cik=12345): json.dumps(
            {
                "name": "Acme Corp",
                "filings": {
                    "recent": {
                        "form": [],
                        "accessionNumber": [],
                        "filingDate": [],
                        "reportDate": [],
                        "primaryDocument": [],
                        "items": [],
                    },
                    "files": [],
                },
            }
        ),
    }
    transport = _RoutedTransport(routes)
    prefetched: list[list[str]] = []
    services = DesktopServices(
        app_ctx,
        deps=ServiceDeps(
            transport=transport,
            prefetch_fn=lambda chunk: prefetched.append(list(chunk)) or len(chunk),
            today_fn=lambda: date(2026, 6, 15),
        ),
    )

    # Settings persistence updates live AppConfig and enables SecClient identity immediately.
    updated_cfg = services.update_settings({"edgar_identity": "Jane Doe jane@example.com"})
    assert updated_cfg.edgar_identity == "Jane Doe jane@example.com"
    assert services.config.edgar_identity == "Jane Doe jane@example.com"

    # Manual overrides and qualitative judgment validation / CRUD round-trip cleanly.
    services.save_manual(
        "acme", ManualSection.FINANCIAL, {"debt": 100.0, "note": "10-K p.42"}, "b1"
    )
    assert "financial" in services.store.analyses.get_manual("ACME")
    services.clear_manual("ACME", ManualSection.FINANCIAL)
    assert "financial" not in services.store.analyses.get_manual("ACME")

    with pytest.raises(ValidationError):
        services.add_judgment("ACME", {}, "b1")
    jid = services.add_judgment("ACME", {"thesis": "Durable moat"}, "b1")
    assert len(services.list_judgments("ACME")) == 1
    assert services.delete_judgment("ACME", jid) is True

    # On-demand management loader fetches once and caches under MGMT:ACME.
    assert services.cached_management("ACME") is None
    mgmt = services.load_management("ACME")
    assert mgmt["events"] == []
    assert services.cached_management("ACME") is not None
    calls_after_first = len(transport.calls)
    services.load_management("ACME")
    assert len(transport.calls) == calls_after_first

    # Batch delegation uses injected prefetch_fn and analyze_fn cleanly.
    batch_prog = services.run_batch_screen(
        ["ACME", "BETA"],
        BatchOptions(workers=1, chunk_size=2, analyze_fn=lambda t, _c, _f: {"ticker": t}),
    )
    assert batch_prog.analyzed == 2
    assert prefetched == [["ACME", "BETA"]]

    # Seed analysis -> export_worksheet, list_ranked, rescore, and cache_stats/prune_cache work.
    with pytest.raises(AnalysisError):
        services.export_worksheet("MISSING")
    sample = {
        "ticker": "ACME",
        "cik": 12345,
        "name": "Acme Corp",
        "analyzed_at": "2026-06-14T10:00:00+00:00",
        "profile": {"sic": "7372", "sic_description": "Software"},
        "classification": {"kind": "ordinary", "label": "Ordinary company"},
        "basis": {"financial": "b1", "governance": "g1"},
        "price": 100.0,
        "financial_gate": {"status": "PASS", "headline": "OK", "ratio": 1.0},
        "governance_gate": {"status": "PASS", "headline": "OK"},
        "decision": {"code": "WATCH_LIST", "label": "WATCH-LIST", "tone": "info"},
        "annual": [],
        "ttm": {},
        "big_five": [],
        "roic": [],
        "research": [],
        "valuation": {"model": "fcfe", "scenarios": [], "policy": "dcf_40"},
        "ranking": {"version": SCORE_VERSION, "score": 60.0, "tier": 2, "pillars": {}},
    }
    services.store.analyses.save_analysis(sample, summarize_analysis(sample))
    assert "ACME" in services.export_worksheet("ACME")
    assert len(services.list_ranked()) == 1
    assert services.rescore(only_outdated=False) == 1

    # Cache stats and prune_cache inspect and evict sec_cache/*.gz files.
    cache_file = services.paths.sec_cache_dir / "sample.gz"
    cache_file.write_bytes(gzip.compress(b"cached sec payload"))
    assert services.cache_stats()["files"] >= 1
    assert services.prune_cache(max_bytes=0) >= 1
    assert services.cache_stats()["files"] == 0
    assert isinstance(services._client, SecClient)
