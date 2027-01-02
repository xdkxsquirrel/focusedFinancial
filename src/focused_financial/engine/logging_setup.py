"""Rotating file logging and --windowed stream safety helpers for desktop builds."""

from __future__ import annotations

import contextlib
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType
from typing import TextIO

LOGGER_NAME: str = "focused_financial"
LOG_FILENAME: str = "focused_financial.log"
MAX_LOG_BYTES: int = 2 * 1024 * 1024  # Cap each rotating desktop log file at 2 MB.
LOG_BACKUP_COUNT: int = 3  # Retain up to 3 rotated log files (~8 MB total footprint).
LOG_FORMAT: str = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def _same_log_target(handler: logging.Handler, target: Path) -> bool:
    """Return True when ``handler`` is a RotatingFileHandler already targeting ``target``."""
    if not isinstance(handler, RotatingFileHandler):
        return False
    try:
        return Path(handler.baseFilename).resolve() == target
    except OSError:
        return False


def configure_logging(logs_dir: Path, *, level: int = logging.INFO) -> Path:
    """Configure a UTF-8 rotating file handler under ``logs_dir`` without duplicating handlers.

    Args:
        logs_dir: User-writable directory storing desktop log files (never inside ``_MEIPASS``).
        level: Logging threshold applied to the ``focused_financial`` logger.

    Returns:
        Resolved path to the active ``focused_financial.log`` file.
    """
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = (logs_dir / LOG_FILENAME).resolve()
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)

    keep_existing = False
    for handler in list(logger.handlers):
        if _same_log_target(handler, log_path):
            keep_existing = True
        elif isinstance(handler, RotatingFileHandler):
            logger.removeHandler(handler)
            handler.close()

    if not keep_existing:
        file_handler = RotatingFileHandler(
            log_path,
            maxBytes=MAX_LOG_BYTES,
            backupCount=LOG_BACKUP_COUNT,
            encoding="utf-8",
        )
        file_handler.setFormatter(logging.Formatter(LOG_FORMAT))
        logger.addHandler(file_handler)

    return log_path


def safe_write(stream: TextIO | None, message: str) -> None:
    """Write ``message`` + newline safely, no-oping when windowed streams are ``None``."""
    if stream is None:
        return
    with contextlib.suppress(OSError, ValueError):
        stream.write(f"{message}\n")
        stream.flush()


def install_excepthook(logger: logging.Logger | None = None) -> None:
    """Log uncaught exceptions to the file logger before delegating to ``sys.__excepthook__``."""
    target_logger = logger or logging.getLogger(LOGGER_NAME)

    def _hook(
        exc_type: type[BaseException],
        exc_value: BaseException,
        exc_tb: TracebackType | None,
    ) -> None:
        if not issubclass(exc_type, KeyboardInterrupt):
            target_logger.critical(
                "Unhandled exception in Focused Financial",
                exc_info=(exc_type, exc_value, exc_tb),
            )
        if sys.stderr is not None:
            sys.__excepthook__(exc_type, exc_value, exc_tb)

    sys.excepthook = _hook


__all__ = [
    "LOGGER_NAME",
    "LOG_BACKUP_COUNT",
    "LOG_FILENAME",
    "LOG_FORMAT",
    "MAX_LOG_BYTES",
    "configure_logging",
    "install_excepthook",
    "safe_write",
]
