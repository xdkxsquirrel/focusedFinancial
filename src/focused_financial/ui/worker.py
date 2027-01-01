"""Thread-safe background task controller delivering events to Tkinter via queue + root.after."""

from __future__ import annotations

import contextlib
import queue
import threading
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

# 20 Hz main-thread queue drain balances responsive progress updates with negligible idle CPU.
POLL_INTERVAL_MS: int = 50


@dataclass(frozen=True)
class ProgressEvent:
    """Progress notification emitted by a background task."""

    job_id: int
    message: str
    payload: Any = None


@dataclass(frozen=True)
class CompletedEvent:
    """Terminal success event carrying the background task's return value."""

    job_id: int
    value: Any


@dataclass(frozen=True)
class ErrorEvent:
    """Terminal failure event carrying the raised exception message and type name."""

    job_id: int
    message: str
    exc_type: str


@dataclass(frozen=True)
class CancelledEvent:
    """Terminal cancellation event emitted when cooperative cancel was requested."""

    job_id: int
    value: Any = None


WorkerEvent = ProgressEvent | CompletedEvent | ErrorEvent | CancelledEvent


@dataclass(frozen=True)
class WorkerCallbacks:
    """Optional main-thread UI callbacks invoked for background job lifecycle events."""

    on_progress: Callable[[ProgressEvent], None] | None = None
    on_complete: Callable[[CompletedEvent], None] | None = None
    on_error: Callable[[ErrorEvent], None] | None = None
    on_cancel: Callable[[CancelledEvent], None] | None = None


@dataclass(frozen=True)
class TaskContext:
    """Thread-safe cancellation flag and progress emitter passed to background task callables."""

    job_id: int
    cancel: threading.Event
    _emit: Callable[[str, Any], None]

    def report(self, message: str, payload: Any = None) -> None:
        """Enqueue a ProgressEvent for safe delivery on the Tk main thread."""
        self._emit(message, payload)


class WorkerController:
    """Runs one background daemon job at a time and drains events safely on the Tk main thread."""

    def __init__(self, root: tk.Misc, *, poll_ms: int = POLL_INTERVAL_MS) -> None:
        self._root = root
        self._poll_ms = max(1, poll_ms)
        self._queue: queue.Queue[WorkerEvent] = queue.Queue()
        self._job_seq: int = 0
        self._active_job: int | None = None
        self._cancel_event: threading.Event | None = None
        self._callbacks: WorkerCallbacks = WorkerCallbacks()
        self._after_id: str | None = None
        self._shutdown: bool = False

    @property
    def is_busy(self) -> bool:
        """Return True when a background job is currently running."""
        return self._active_job is not None

    def submit(
        self,
        task_fn: Callable[[TaskContext], Any],
        callbacks: WorkerCallbacks | None = None,
    ) -> int | None:
        """Launch ``task_fn`` on a daemon thread, returning its job ID or None if busy."""
        if self._shutdown or self.is_busy:
            return None
        self._job_seq += 1
        job_id = self._job_seq
        cancel_ev = threading.Event()
        self._active_job = job_id
        self._cancel_event = cancel_ev
        self._callbacks = callbacks or WorkerCallbacks()
        worker = threading.Thread(
            target=self._run_task,
            args=(job_id, task_fn, cancel_ev),
            daemon=True,
        )
        worker.start()
        self._schedule_poll()
        return job_id

    def cancel(self) -> bool:
        """Signal cooperative cancellation to the active background job, if any."""
        if self._cancel_event is None:
            return False
        self._cancel_event.set()
        return True

    def shutdown(self) -> None:
        """Cancel any active job and pending Tk polling callback cleanly on window close."""
        self._shutdown = True
        self.cancel()
        if self._after_id is not None:
            with contextlib.suppress(tk.TclError):
                self._root.after_cancel(self._after_id)
            self._after_id = None
        self._active_job = None
        self._cancel_event = None
        self._callbacks = WorkerCallbacks()

    def _run_task(
        self,
        job_id: int,
        task_fn: Callable[[TaskContext], Any],
        cancel_ev: threading.Event,
    ) -> None:
        """Execute ``task_fn`` on a worker thread and enqueue a single terminal event."""

        def _emit(msg: str, payload: Any = None) -> None:
            self._queue.put(ProgressEvent(job_id, msg, payload))

        ctx = TaskContext(job_id=job_id, cancel=cancel_ev, _emit=_emit)
        try:
            value = task_fn(ctx)
        except Exception as exc:
            if cancel_ev.is_set():
                self._queue.put(CancelledEvent(job_id, None))
            else:
                self._queue.put(ErrorEvent(job_id, str(exc), type(exc).__name__))
            return
        if cancel_ev.is_set():
            self._queue.put(CancelledEvent(job_id, value))
        else:
            self._queue.put(CompletedEvent(job_id, value))

    def _schedule_poll(self) -> None:
        """Schedule the next main-thread queue drain via ``root.after``."""
        if self._after_id is None and not self._shutdown:
            self._after_id = self._root.after(self._poll_ms, self._drain_queue)

    def _clear_active(self) -> WorkerCallbacks:
        """Reset active job state before invoking terminal callbacks so follow-ups can submit."""
        callbacks = self._callbacks
        self._active_job = None
        self._cancel_event = None
        self._callbacks = WorkerCallbacks()
        return callbacks

    def _dispatch_event(self, event: WorkerEvent) -> None:
        """Dispatch a single queued event on the Tk main thread."""
        if event.job_id != self._active_job:
            return
        if isinstance(event, ProgressEvent):
            if self._callbacks.on_progress is not None:
                self._callbacks.on_progress(event)
            return
        callbacks = self._clear_active()
        if isinstance(event, CompletedEvent) and callbacks.on_complete is not None:
            callbacks.on_complete(event)
        elif isinstance(event, ErrorEvent) and callbacks.on_error is not None:
            callbacks.on_error(event)
        elif isinstance(event, CancelledEvent) and callbacks.on_cancel is not None:
            callbacks.on_cancel(event)

    def _drain_queue(self) -> None:
        """Drain all pending worker events on the main thread and reschedule if still busy."""
        self._after_id = None
        if self._shutdown:
            return
        while True:
            try:
                event = self._queue.get_nowait()
            except queue.Empty:
                break
            self._dispatch_event(event)
        if self._active_job is not None:
            self._schedule_poll()


__all__ = [
    "POLL_INTERVAL_MS",
    "CancelledEvent",
    "CompletedEvent",
    "ErrorEvent",
    "ProgressEvent",
    "TaskContext",
    "WorkerCallbacks",
    "WorkerController",
    "WorkerEvent",
]
