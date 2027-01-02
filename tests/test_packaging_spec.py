"""Static validation tests for PyInstaller packaging spec, entrypoint, and build helper."""

from __future__ import annotations

import ast
import hashlib
import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKAGING_DIR = REPO_ROOT / "packaging"


def test_packaging_files_exist_and_parse_cleanly() -> None:
    """packaging/entrypoint.py, build_exe.py, and focused_financial.spec are valid Python."""
    for name in ("entrypoint.py", "build_exe.py", "focused_financial.spec"):
        path = PACKAGING_DIR / name
        assert path.is_file(), f"Missing packaging file: {path}"
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def test_pyinstaller_spec_enforces_onefile_windowed_and_required_bundles() -> None:
    """focused_financial.spec configures standalone windowed .exe with assets and excludes."""
    spec_text = (PACKAGING_DIR / "focused_financial.spec").read_text(encoding="utf-8")
    required_tokens = (
        'name="FocusedFinancial"',
        "console=False",
        "upx=False",
        "focused_financial.ico",
        "focused_financial.png",
        "version_info.txt",
        "matplotlib.backends.backend_tkagg",
        'collect_data_files("certifi")',
        'collect_submodules("focused_financial")',
        'collect_submodules("yfinance")',
        '"PyQt5"',
        '"PyQt6"',
        '"pytest"',
    )
    for token in required_tokens:
        assert token in spec_text, f"Missing expected PyInstaller spec token: {token}"
    # Single-file mode must NOT use onedir COLLECT().
    assert "COLLECT(" not in spec_text


def test_build_exe_sha256_helper(tmp_path: Path) -> None:
    """packaging/build_exe.py sha256_file computes accurate hex digests."""
    mod_path = PACKAGING_DIR / "build_exe.py"
    spec = importlib.util.spec_from_file_location("focused_financial_build_exe", mod_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    sample = tmp_path / "payload.bin"
    sample.write_bytes(b"focused-financial")
    assert mod.sha256_file(sample) == hashlib.sha256(b"focused-financial").hexdigest()
