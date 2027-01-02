"""Composition root, CLI entrypoint, and headless smoke verification for Focused Financial."""

from __future__ import annotations

import argparse
import gc
import logging
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from focused_financial import __version__
from focused_financial.engine import Store
from focused_financial.engine.assets import app_icon_path
from focused_financial.engine.config import AppConfig, load_app_config
from focused_financial.engine.db import EXPECTED_TABLES
from focused_financial.engine.errors import FocusedFinancialError
from focused_financial.engine.logging_setup import (
    LOGGER_NAME,
    configure_logging,
    install_excepthook,
    safe_write,
)
from focused_financial.engine.paths import (
    DATA_DIR_ENV_VAR,
    PathResolveContext,
    RuntimePaths,
    resolve_runtime_paths,
)

# Process exit codes returned by the CLI composition root.
EXIT_OK: int = 0
EXIT_FAILURE: int = 1
EXPECTED_CHART_PANELS: int = 6  # Expected subplot axes verifying bundled Matplotlib TkAgg works.


@dataclass(frozen=True)
class CliOptions:
    """Parsed command-line options for the Focused Financial entrypoint."""

    headless_smoke: bool = False
    data_dir: Path | None = None


@dataclass(frozen=True)
class AppContext:
    """Wired runtime dependencies shared across CLI smoke checks and the desktop UI."""

    paths: RuntimePaths
    config: AppConfig
    store: Store


def parse_args(argv: Sequence[str] | None = None) -> CliOptions:
    """Parse CLI arguments into an immutable CliOptions record."""
    parser = argparse.ArgumentParser(
        prog="focused-financial",
        description="Focused Financial standalone SEC EDGAR screening and valuation desktop app.",
    )
    parser.add_argument(
        "--headless-smoke",
        action="store_true",
        help="Verify paths, SQLite WAL, bundled assets, and Tk/Matplotlib without opening GUI.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Override the writable data directory for this run.",
    )
    parsed = parser.parse_args(list(argv) if argv is not None else None)
    return CliOptions(headless_smoke=bool(parsed.headless_smoke), data_dir=parsed.data_dir)


def build_app_context(data_dir: Path | None = None) -> AppContext:
    """Resolve runtime paths, initialize logging and writable dirs, load config, and open Store."""
    env = dict(os.environ)
    if data_dir is not None:
        env[DATA_DIR_ENV_VAR] = str(data_dir)
    paths = resolve_runtime_paths(PathResolveContext(env=env))
    paths.ensure_writable_dirs()
    configure_logging(paths.logs_dir)
    app_config = load_app_config(paths, env=env)
    store = Store(paths.db_path)
    return AppContext(paths=paths, config=app_config, store=store)


def _smoke_check_database(context: AppContext) -> str | None:
    """Verify all 7 expected SQLite tables exist in WAL journal mode."""
    try:
        with context.store.db.connection() as conn:
            tables = {
                str(row["name"])
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            mode_row = conn.execute("PRAGMA journal_mode").fetchone()
            journal_mode = str(mode_row[0]).lower() if mode_row else ""
    except FocusedFinancialError as exc:
        return str(exc)
    missing = sorted(set(EXPECTED_TABLES) - tables)
    if missing:
        return f"missing tables {', '.join(missing)}"
    if journal_mode != "wal":
        return f"expected WAL journal mode, got {journal_mode!r}"
    return None


def _smoke_check_dirs_and_assets(context: AppContext) -> str | None:
    """Verify writable cache/log dirs stay outside bundle_dir and bundled icon asset exists."""
    paths = context.paths
    if not paths.sec_cache_dir.is_dir():
        return f"missing cache dir {paths.sec_cache_dir}"
    if not paths.logs_dir.is_dir():
        return f"missing logs dir {paths.logs_dir}"
    if paths.logs_dir.resolve() == paths.bundle_dir.resolve():
        return "logs_dir must not resolve inside read-only bundle_dir"
    if app_icon_path(paths) is None:
        return f"missing bundled app icon under {paths.bundle_dir}"
    return None


def _smoke_check_gui_runtime() -> str | None:
    """Verify bundled Tcl/Tk dark theme and Matplotlib TkAgg FigureCanvas bootstrap cleanly."""
    import tkinter as tk

    from focused_financial.ui.charts_panel import ChartsPanel
    from focused_financial.ui.theme import apply_dark_theme

    root: tk.Tk | None = None
    try:
        root = tk.Tk()
        root.withdraw()
        apply_dark_theme(root)
        panel = ChartsPanel(root)
        root.update_idletasks()
        axes_count = len(panel.figure.axes)
        if axes_count != EXPECTED_CHART_PANELS:
            return f"expected {EXPECTED_CHART_PANELS} chart axes, got {axes_count}"
    except (ImportError, OSError, RuntimeError, tk.TclError) as exc:
        return f"GUI/Matplotlib runtime error: {exc}"
    finally:
        if root is not None:
            root.destroy()
        gc.collect()
    return None


def run_headless_smoke(context: AppContext) -> int:
    """Verify SQLite WAL, writable dirs, bundled icon asset, and headless Tk/Matplotlib runtime."""
    logger = logging.getLogger(LOGGER_NAME)
    checks = (
        _smoke_check_database(context),
        _smoke_check_dirs_and_assets(context),
        _smoke_check_gui_runtime(),
    )
    for error in checks:
        if error is not None:
            msg = f"Focused Financial headless smoke FAILED: {error}"
            logger.error(msg)
            safe_write(sys.stderr, msg)
            return EXIT_FAILURE
    ok_msg = (
        f"Focused Financial {__version__} headless smoke OK "
        f"(db={context.paths.db_path}, tables={len(EXPECTED_TABLES)}, gui=ok)"
    )
    logger.info(ok_msg)
    safe_write(sys.stdout, ok_msg)
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """Run the Focused Financial CLI entrypoint and return a process exit code."""
    options = parse_args(argv)
    try:
        context = build_app_context(data_dir=options.data_dir)
    except (FocusedFinancialError, OSError) as exc:
        safe_write(sys.stderr, f"Focused Financial startup failed: {exc}")
        return EXIT_FAILURE

    install_excepthook()
    if options.headless_smoke:
        return run_headless_smoke(context)

    # Lazy import keeps --headless-smoke fast and independent of GUI window startup.
    from focused_financial.ui.main_window import launch_desktop_app

    return launch_desktop_app(context)
