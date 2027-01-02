"""Tests for rotating file logging, windowed-safe streams, and full --headless-smoke checks."""

from __future__ import annotations

import io
import logging
import sys
from dataclasses import replace
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest

from focused_financial.app import EXIT_FAILURE, EXIT_OK, build_app_context, run_headless_smoke
from focused_financial.engine.logging_setup import (
    LOG_FILENAME,
    LOGGER_NAME,
    configure_logging,
    install_excepthook,
    safe_write,
)


def _rotating_handlers() -> list[RotatingFileHandler]:
    """Return all active RotatingFileHandler instances on the app logger."""
    logger = logging.getLogger(LOGGER_NAME)
    return [h for h in logger.handlers if isinstance(h, RotatingFileHandler)]


def test_configure_logging_creates_file_avoids_duplicates_and_retargets(tmp_path: Path) -> None:
    """configure_logging writes UTF-8 logs, avoids duplicate handlers, and cleanly retargets."""
    log1 = configure_logging(tmp_path / "logs1")
    log1_again = configure_logging(tmp_path / "logs1")
    assert log1 == log1_again == (tmp_path / "logs1" / LOG_FILENAME).resolve()
    assert len(_rotating_handlers()) == 1

    logging.getLogger(LOGGER_NAME).info("desktop startup marker")
    for handler in _rotating_handlers():
        handler.flush()
    assert "desktop startup marker" in log1.read_text(encoding="utf-8")

    # Switching to a second logs_dir replaces the old handler cleanly without duplicating.
    log2 = configure_logging(tmp_path / "logs2")
    assert log2 == (tmp_path / "logs2" / LOG_FILENAME).resolve()
    handlers = _rotating_handlers()
    assert len(handlers) == 1
    assert Path(handlers[0].baseFilename).resolve() == log2


def test_safe_write_and_excepthook_with_none_streams(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """safe_write and install_excepthook operate safely when --windowed streams are None."""
    safe_write(None, "ignored cleanly")
    buf = io.StringIO()
    safe_write(buf, "hello")
    assert buf.getvalue() == "hello\n"

    log_path = configure_logging(tmp_path / "logs")
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(sys, "stderr", None)
    install_excepthook()

    try:
        raise RuntimeError("simulated windowed crash")
    except RuntimeError as exc:
        sys.excepthook(type(exc), exc, exc.__traceback__)

    for handler in _rotating_handlers():
        handler.flush()
    content = log_path.read_text(encoding="utf-8")
    assert "Unhandled exception in Focused Financial" in content
    assert "simulated windowed crash" in content


def test_headless_smoke_handles_none_streams_and_detects_missing_asset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """run_headless_smoke works with None stdout/stderr and flags missing bundled icon assets."""
    ctx = build_app_context(data_dir=tmp_path / "ok_run")
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)

    assert run_headless_smoke(ctx) == EXIT_OK
    log_file = ctx.paths.logs_dir / LOG_FILENAME
    assert log_file.is_file()
    log_text = log_file.read_text(encoding="utf-8")
    assert "headless smoke OK" in log_text
    assert "gui=ok" in log_text

    # Missing bundled icon inside simulated empty bundle_dir fails smoke cleanly.
    bad_paths = replace(ctx.paths, bundle_dir=tmp_path / "empty_bundle")
    bad_ctx = replace(ctx, paths=bad_paths)
    assert run_headless_smoke(bad_ctx) == EXIT_FAILURE
    assert "missing bundled app icon" in log_file.read_text(encoding="utf-8")
