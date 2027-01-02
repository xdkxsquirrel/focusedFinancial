"""Unit tests for bundled packaging assets, frozen _MEIPASS resolution, and PE version info."""

from __future__ import annotations

import gc
import tkinter as tk
from pathlib import Path

import pytest

from focused_financial import __version__
from focused_financial.engine.assets import (
    APP_ICO_NAME,
    APP_PNG_NAME,
    ASSETS_REL_DIR,
    app_icon_path,
    app_png_icon_path,
    resolve_asset_path,
)
from focused_financial.engine.errors import ValidationError
from focused_financial.engine.paths import PathResolveContext, resolve_runtime_paths
from focused_financial.ui.main_window import _apply_window_icon


def test_committed_icon_assets_and_version_info_are_valid() -> None:
    """Committed .ico, .png, and Windows version_info.txt exist with valid headers and version."""
    paths = resolve_runtime_paths(PathResolveContext(frozen=False, env={}))
    ico = app_icon_path(paths)
    png = app_png_icon_path(paths)

    assert ico is not None and ico.is_file()
    assert png is not None and png.is_file()
    # Windows ICO header starts with reserved=0x0000, type=0x0001 (icon).
    assert ico.read_bytes()[:4] == b"\x00\x00\x01\x00"
    assert png.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    version_file = paths.bundle_dir / "packaging" / "version_info.txt"
    assert version_file.is_file()
    text = version_file.read_text(encoding="utf-8")
    assert f'"{__version__}"' in text
    assert '"FocusedFinancial.exe"' in text
    assert '"Focused Financial"' in text


def test_frozen_meipass_asset_resolution_missing_and_traversal_guards(tmp_path: Path) -> None:
    """Frozen mode resolves read-only assets solely inside _MEIPASS and blocks traversal."""
    meipass = tmp_path / "_MEI12345"
    data_dir = tmp_path / "user_data"
    exe_path = tmp_path / "dist" / "FocusedFinancial.exe"
    frozen_paths = resolve_runtime_paths(
        PathResolveContext(
            frozen=True,
            meipass=meipass,
            executable_path=exe_path,
            env={"FOCUSED_FINANCIAL_DATA_DIR": str(data_dir)},
        )
    )

    # Absent bundled assets degrade cleanly to None without touching user data_dir.
    assert app_icon_path(frozen_paths) is None
    assert app_png_icon_path(frozen_paths) is None
    assert not data_dir.exists()

    # Creating assets under simulated _MEIPASS resolves exclusively to _MEIPASS.
    assets_dir = meipass / ASSETS_REL_DIR
    assets_dir.mkdir(parents=True)
    (assets_dir / APP_ICO_NAME).write_bytes(b"\x00\x00\x01\x00")
    (assets_dir / APP_PNG_NAME).write_bytes(b"\x89PNG\r\n\x1a\n")
    assert app_icon_path(frozen_paths) == assets_dir / APP_ICO_NAME
    assert app_png_icon_path(frozen_paths) == assets_dir / APP_PNG_NAME

    # Traversal and multi-segment filenames are rejected with ValidationError.
    for bad in ("", " ", ".", "..", "../secret.txt", "sub/icon.ico", r"sub\icon.ico", "/abs.ico"):
        with pytest.raises(ValidationError):
            resolve_asset_path(frozen_paths, bad)


def test_apply_window_icon_handles_present_and_missing_assets(tmp_path: Path) -> None:
    """_apply_window_icon attaches bundled icons cleanly and degrades safely when absent."""
    root = tk.Tk()
    root.withdraw()
    try:
        source_paths = resolve_runtime_paths(PathResolveContext(frozen=False, env={}))
        _apply_window_icon(root, source_paths)

        empty_paths = resolve_runtime_paths(
            PathResolveContext(
                frozen=True,
                meipass=tmp_path / "empty_mei",
                executable_path=tmp_path / "FocusedFinancial.exe",
                env={"FOCUSED_FINANCIAL_DATA_DIR": str(tmp_path / "data")},
            )
        )
        assert _apply_window_icon(root, empty_paths) is None
    finally:
        root.destroy()
        gc.collect()
