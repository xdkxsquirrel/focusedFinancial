"""End-to-end integration tests executed against the compiled FocusedFinancial.exe binary."""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
from collections.abc import Mapping
from pathlib import Path

import pytest

from focused_financial.engine.db import EXPECTED_TABLES
from focused_financial.engine.logging_setup import LOG_FILENAME
from focused_financial.engine.paths import APP_DIR_NAME

EXE_ENV_VAR: str = "FOCUSED_FINANCIAL_TEST_EXE"
EXE_TIMEOUT_SECONDS: int = 90  # Allow cold onefile extraction + Tk/Matplotlib smoke verification.

# Minimal Windows system variables preserved while stripping Python / virtualenv paths.
_BASE_ENV_KEYS: tuple[str, ...] = (
    "APPDATA",
    "COMSPEC",
    "LOCALAPPDATA",
    "NUMBER_OF_PROCESSORS",
    "OS",
    "PATHEXT",
    "PROCESSOR_ARCHITECTURE",
    "SYSTEMDRIVE",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "USERPROFILE",
    "WINDIR",
)


@pytest.fixture(scope="module")
def compiled_exe() -> Path:
    """Resolve the compiled FocusedFinancial.exe path from FOCUSED_FINANCIAL_TEST_EXE."""
    raw = os.environ.get(EXE_ENV_VAR, "").strip()
    if not raw:
        pytest.skip(f"Set {EXE_ENV_VAR}=dist\\FocusedFinancial.exe to run frozen .exe tests.")
    path = Path(raw).resolve()
    assert path.is_file(), f"{EXE_ENV_VAR} points to a missing file: {path}"
    return path


def _isolated_env(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """Build a Windows environment stripped of Python/virtualenv paths to verify zero-Python run."""
    env = {key: val for key in _BASE_ENV_KEYS if (val := os.environ.get(key)) is not None}
    system_root = env.get("SYSTEMROOT", r"C:\Windows")
    env["PATH"] = os.pathsep.join((str(Path(system_root) / "System32"), system_root))
    if extra:
        env.update(extra)
    return env


def _assert_runtime_data_initialized(data_dir: Path) -> None:
    """Verify WAL SQLite DB with all 7 tables, sec_cache/, and successful smoke log."""
    db_path = data_dir / "valuation.db"
    cache_dir = data_dir / "sec_cache"
    log_path = data_dir / "logs" / LOG_FILENAME

    assert db_path.is_file(), f"Missing valuation.db under {data_dir}"
    assert cache_dir.is_dir(), f"Missing sec_cache/ under {data_dir}"
    assert log_path.is_file(), f"Missing {LOG_FILENAME} under {data_dir}"

    with sqlite3.connect(db_path) as conn:
        tables = {
            str(row[0])
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        mode_row = conn.execute("PRAGMA journal_mode").fetchone()
        journal_mode = str(mode_row[0]).lower() if mode_row else ""

    assert set(EXPECTED_TABLES).issubset(tables)
    assert journal_mode == "wal"

    log_text = log_path.read_text(encoding="utf-8")
    assert "headless smoke OK" in log_text
    assert "gui=ok" in log_text


def _run_exe_smoke(
    exe_path: Path, args: list[str], env: Mapping[str, str]
) -> subprocess.CompletedProcess[str]:
    """Execute the compiled binary with --headless-smoke under an isolated environment."""
    return subprocess.run(
        [str(exe_path), "--headless-smoke", *args],
        cwd=exe_path.parent,
        env=dict(env),
        capture_output=True,
        text=True,
        timeout=EXE_TIMEOUT_SECONDS,
        check=False,
    )


def test_exe_headless_smoke_data_dir_override_and_zero_python_path(
    compiled_exe: Path, tmp_path: Path
) -> None:
    """Compiled .exe runs under a Python-free PATH and honors explicit --data-dir override."""
    explicit_dir = tmp_path / "explicit_data"
    unused_appdata = tmp_path / "unused_appdata"
    env = _isolated_env({"LOCALAPPDATA": str(unused_appdata)})

    completed = _run_exe_smoke(compiled_exe, ["--data-dir", str(explicit_dir)], env)

    assert completed.returncode == 0, completed.stderr
    _assert_runtime_data_initialized(explicit_dir)
    assert not (unused_appdata / APP_DIR_NAME).exists()


def test_exe_portable_mode_uses_sibling_data_dir(compiled_exe: Path, tmp_path: Path) -> None:
    """Compiled .exe activates portable mode when a sibling data/ folder exists beside it."""
    portable_root = tmp_path / "portable"
    portable_data = portable_root / "data"
    portable_data.mkdir(parents=True)
    portable_exe = portable_root / compiled_exe.name
    shutil.copy2(compiled_exe, portable_exe)

    unused_appdata = tmp_path / "unused_appdata"
    env = _isolated_env({"LOCALAPPDATA": str(unused_appdata)})

    completed = _run_exe_smoke(portable_exe, [], env)

    assert completed.returncode == 0, completed.stderr
    _assert_runtime_data_initialized(portable_data)
    assert not (unused_appdata / APP_DIR_NAME).exists()


def test_exe_standard_mode_uses_localappdata_not_exe_dir(
    compiled_exe: Path, tmp_path: Path
) -> None:
    """Compiled .exe writes to %LOCALAPPDATA%/FocusedFinancial when no sibling data/ exists."""
    standard_root = tmp_path / "standard"
    standard_root.mkdir(parents=True)
    standard_exe = standard_root / compiled_exe.name
    shutil.copy2(compiled_exe, standard_exe)

    fake_appdata = tmp_path / "fake_appdata"
    env = _isolated_env({"LOCALAPPDATA": str(fake_appdata)})

    completed = _run_exe_smoke(standard_exe, [], env)

    assert completed.returncode == 0, completed.stderr
    _assert_runtime_data_initialized(fake_appdata / APP_DIR_NAME)
    # Zero mutable files or folders may be written next to the installed .exe.
    assert {entry.name for entry in standard_root.iterdir()} == {standard_exe.name}
