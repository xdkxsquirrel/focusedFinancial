"""Build and smoke-test the standalone FocusedFinancial.exe Windows binary."""

from __future__ import annotations

import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT: Path = Path(__file__).resolve().parent.parent
SPEC_PATH: Path = REPO_ROOT / "packaging" / "focused_financial.spec"
EXE_PATH: Path = REPO_ROOT / "dist" / "FocusedFinancial.exe"
HASH_CHUNK_BYTES: int = 65_536  # 64 KiB read buffer for streaming SHA-256 hashing.
BYTES_PER_MB: float = 1024.0 * 1024.0


def sha256_file(path: Path) -> str:
    """Compute the lowercase hex SHA-256 digest of ``path``."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def build_executable(python_exe: str = sys.executable) -> Path:
    """Invoke PyInstaller using ``packaging/focused_financial.spec`` and return the .exe path."""
    cmd = [python_exe, "-m", "PyInstaller", "--noconfirm", "--clean", str(SPEC_PATH)]
    completed = subprocess.run(cmd, cwd=REPO_ROOT, check=False)
    if completed.returncode != 0:
        raise RuntimeError(f"PyInstaller failed with exit code {completed.returncode}.")
    if not EXE_PATH.is_file():
        raise RuntimeError(f"Expected compiled executable not found at {EXE_PATH}.")
    return EXE_PATH


def smoke_test_executable(exe_path: Path) -> str:
    """Run ``--headless-smoke`` against ``exe_path`` in an isolated temp data directory."""
    with tempfile.TemporaryDirectory(prefix="ff_exe_smoke_") as tmp_dir:
        data_dir = Path(tmp_dir)
        completed = subprocess.run(
            [str(exe_path), "--headless-smoke", "--data-dir", str(data_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(
                f"Smoke test failed (exit {completed.returncode}): {completed.stderr.strip()}"
            )
        log_path = data_dir / "logs" / "focused_financial.log"
        db_path = data_dir / "valuation.db"
        if not db_path.is_file() or not log_path.is_file():
            raise RuntimeError("Smoke test did not initialize valuation.db and log file.")
        log_text = log_path.read_text(encoding="utf-8")
        if "headless smoke OK" not in log_text:
            raise RuntimeError(f"Smoke log missing success marker: {log_text!r}")
        return log_text.strip()


def main() -> int:
    """Compile FocusedFinancial.exe, print size & SHA-256, and verify with --headless-smoke."""
    exe = build_executable()
    size_mb = exe.stat().st_size / BYTES_PER_MB
    checksum = sha256_file(exe)
    print(f"Built {exe} ({size_mb:.2f} MB) SHA-256={checksum}")
    summary = smoke_test_executable(exe)
    print(f"Smoke verification passed:\n{summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
