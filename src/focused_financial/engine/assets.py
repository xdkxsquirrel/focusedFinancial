"""Frozen-safe resolver for read-only bundled desktop assets (sys._MEIPASS vs. source)."""

from __future__ import annotations

from pathlib import Path

from focused_financial.engine.errors import ValidationError
from focused_financial.engine.paths import RuntimePaths

# Relative asset directory preserved identically in source checkouts and PyInstaller _MEIPASS.
ASSETS_REL_DIR: Path = Path("packaging") / "assets"
APP_ICO_NAME: str = "focused_financial.ico"
APP_PNG_NAME: str = "focused_financial.png"


def resolve_asset_path(paths: RuntimePaths, filename: str) -> Path:
    """Resolve a single read-only bundled asset strictly under ``paths.bundle_dir``.

    Args:
        paths: Resolved RuntimePaths separating read-only bundle_dir from writable data_dir.
        filename: Single-segment filename (e.g. ``focused_financial.ico``).

    Returns:
        Path pointing to the expected read-only asset file inside ``paths.bundle_dir``.

    Raises:
        ValidationError: If ``filename`` is empty, absolute, or attempts directory traversal.
    """
    cleaned = (filename or "").strip()
    if not cleaned or cleaned in {".", ".."} or "/" in cleaned or "\\" in cleaned:
        raise ValidationError(f"Asset filename must be a single relative segment: {filename!r}")
    candidate = Path(cleaned)
    if candidate.is_absolute() or len(candidate.parts) != 1:
        raise ValidationError(f"Asset filename must not contain directory paths: {filename!r}")
    base_dir = paths.bundle_dir / ASSETS_REL_DIR
    resolved = base_dir / cleaned
    if resolved.resolve().parent != base_dir.resolve():
        raise ValidationError(f"Asset path escapes bundled assets directory: {filename!r}")
    return resolved


def app_icon_path(paths: RuntimePaths) -> Path | None:
    """Return the bundled Windows ``.ico`` path when present, or None if missing."""
    path = resolve_asset_path(paths, APP_ICO_NAME)
    return path if path.is_file() else None


def app_png_icon_path(paths: RuntimePaths) -> Path | None:
    """Return the bundled PNG icon path when present, or None if missing."""
    path = resolve_asset_path(paths, APP_PNG_NAME)
    return path if path.is_file() else None


__all__ = [
    "APP_ICO_NAME",
    "APP_PNG_NAME",
    "ASSETS_REL_DIR",
    "app_icon_path",
    "app_png_icon_path",
    "resolve_asset_path",
]
