"""Unit and subprocess smoke tests for the composition root and CLI entrypoint."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from focused_financial.app import (
    EXIT_FAILURE,
    EXIT_OK,
    AppContext,
    CliOptions,
    build_app_context,
    main,
    parse_args,
    run_headless_smoke,
)


def test_parse_args_defaults_flags_and_invalid_args(tmp_path: Path) -> None:
    """Verify CLI flag defaults, explicit flags, and argparse error exit."""
    assert parse_args([]) == CliOptions(headless_smoke=False, data_dir=None)
    assert parse_args(["--headless-smoke", "--data-dir", str(tmp_path)]) == CliOptions(
        headless_smoke=True,
        data_dir=tmp_path,
    )

    with pytest.raises(SystemExit) as exc_info:
        parse_args(["--unknown-flag"])
    assert exc_info.value.code != EXIT_OK


def test_build_app_context_and_headless_smoke_in_process(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify in-process context wiring and headless smoke verification."""
    context = build_app_context(data_dir=tmp_path)
    exit_code = run_headless_smoke(context)
    captured = capsys.readouterr()

    assert exit_code == EXIT_OK
    assert context.paths.db_path.is_file()
    assert context.paths.sec_cache_dir.is_dir()
    assert "headless smoke OK" in captured.out


def test_headless_smoke_detects_missing_cache_directory(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify run_headless_smoke returns EXIT_FAILURE when sec_cache_dir is missing."""
    context = build_app_context(data_dir=tmp_path)
    context.paths.sec_cache_dir.rmdir()

    exit_code = run_headless_smoke(context)
    captured = capsys.readouterr()

    assert exit_code == EXIT_FAILURE
    assert "missing cache dir" in captured.err


def test_main_default_and_headless_smoke_subprocess(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify main() launches desktop UI by default and --headless-smoke exits 0 in subprocess."""
    launched_dirs: list[Path] = []

    def _fake_launch(context: AppContext) -> int:
        launched_dirs.append(context.paths.data_dir)
        return EXIT_OK

    monkeypatch.setattr("focused_financial.ui.main_window.launch_desktop_app", _fake_launch)
    default_dir = tmp_path / "default_run"
    assert main(["--data-dir", str(default_dir)]) == EXIT_OK
    assert launched_dirs == [default_dir]

    smoke_dir = tmp_path / "subprocess_smoke"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "focused_financial",
            "--headless-smoke",
            "--data-dir",
            str(smoke_dir),
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == EXIT_OK, completed.stderr
    assert "headless smoke OK" in completed.stdout
    assert "gui=ok" in completed.stdout
    assert (smoke_dir / "valuation.db").is_file()
    assert (smoke_dir / "sec_cache").is_dir()
    assert (smoke_dir / "logs" / "focused_financial.log").is_file()
