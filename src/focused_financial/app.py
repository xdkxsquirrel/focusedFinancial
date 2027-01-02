"""Composition root, CLI entrypoint, and headless smoke verification for Focused Financial."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from focused_financial import __version__
from focused_financial.engine import Store
from focused_financial.engine.config import AppConfig, load_app_config
from focused_financial.engine.db import EXPECTED_TABLES
from focused_financial.engine.errors import FocusedFinancialError
from focused_financial.engine.paths import (
    DATA_DIR_ENV_VAR,
    PathResolveContext,
    RuntimePaths,
    resolve_runtime_paths,
)

# Process exit codes returned by the CLI composition root.
EXIT_OK: int = 0
EXIT_FAILURE: int = 1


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
    """Parse CLI arguments into an immutable CliOptions record.

    Args:
        argv: Optional argument list overriding sys.argv[1:].

    Returns:
        Frozen CliOptions instance.
    """
    parser = argparse.ArgumentParser(
        prog="focused-financial",
        description="Focused Financial standalone SEC EDGAR screening and valuation desktop app.",
    )
    parser.add_argument(
        "--headless-smoke",
        action="store_true",
        help="Verify runtime paths, configuration, and SQLite initialization without opening GUI.",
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
    """Resolve runtime paths, create writable directories, load config, and open SQLite Store.

    Args:
        data_dir: Optional explicit override for the writable data directory.

    Returns:
        Wired AppContext ready for headless verification or desktop startup.
    """
    env = dict(os.environ)
    if data_dir is not None:
        env[DATA_DIR_ENV_VAR] = str(data_dir)
    paths = resolve_runtime_paths(PathResolveContext(env=env))
    paths.ensure_writable_dirs()
    app_config = load_app_config(paths, env=env)
    store = Store(paths.db_path)
    return AppContext(paths=paths, config=app_config, store=store)


def run_headless_smoke(context: AppContext) -> int:
    """Verify database schema tables and writable SEC cache directory without opening a GUI.

    Args:
        context: Wired AppContext to validate.

    Returns:
        EXIT_OK (0) when all checks pass, or EXIT_FAILURE (1) with a diagnostic on stderr.
    """
    try:
        with context.store.db.connection() as conn:
            tables = {
                str(row["name"])
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
    except FocusedFinancialError as exc:
        print(f"Focused Financial headless smoke FAILED: {exc}", file=sys.stderr)
        return EXIT_FAILURE

    missing = sorted(set(EXPECTED_TABLES) - tables)
    if missing:
        print(
            f"Focused Financial headless smoke FAILED: missing tables {', '.join(missing)}",
            file=sys.stderr,
        )
        return EXIT_FAILURE

    if not context.paths.sec_cache_dir.is_dir():
        print(
            f"Focused Financial headless smoke FAILED: missing cache dir "
            f"{context.paths.sec_cache_dir}",
            file=sys.stderr,
        )
        return EXIT_FAILURE

    print(
        f"Focused Financial {__version__} headless smoke OK "
        f"(db={context.paths.db_path}, tables={len(EXPECTED_TABLES)})"
    )
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """Run the Focused Financial CLI entrypoint and return a process exit code.

    Args:
        argv: Optional CLI arguments overriding sys.argv[1:].

    Returns:
        Zero on clean execution or non-zero on startup/smoke verification failure.
    """
    options = parse_args(argv)
    try:
        context = build_app_context(data_dir=options.data_dir)
    except (FocusedFinancialError, OSError) as exc:
        print(f"Focused Financial startup failed: {exc}", file=sys.stderr)
        return EXIT_FAILURE

    if options.headless_smoke:
        return run_headless_smoke(context)

    # Lazy import keeps --headless-smoke fast and independent of GUI window startup.
    from focused_financial.ui.main_window import launch_desktop_app

    return launch_desktop_app(context)
