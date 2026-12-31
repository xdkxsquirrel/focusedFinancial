"""Frozen-aware runtime path resolution and JSON settings persistence."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

# Application folder name under %LOCALAPPDATA% for standard frozen Windows installs.
APP_DIR_NAME = "FocusedFinancial"
# Environment variable overriding the writable data directory in any runtime mode.
DATA_DIR_ENV_VAR = "FOCUSED_FINANCIAL_DATA_DIR"
# SEC EDGAR fair-access contact identity override ("Name email@domain.com").
EDGAR_IDENTITY_ENV_VAR = "EDGAR_IDENTITY"
# Settings key storing the user-configured SEC EDGAR identity inside settings.json.
SETTINGS_IDENTITY_KEY = "edgar_identity"

DB_FILENAME = "valuation.db"
SETTINGS_FILENAME = "settings.json"
SEC_CACHE_DIRNAME = "sec_cache"
LOGS_DIRNAME = "logs"
PORTABLE_DATA_DIRNAME = "data"


@dataclass(frozen=True)
class RuntimePaths:
    """Immutable filesystem layout separating bundled assets from writable data."""

    bundle_dir: Path
    data_dir: Path
    db_path: Path
    sec_cache_dir: Path
    settings_path: Path
    logs_dir: Path
    is_frozen: bool
    is_portable: bool

    def ensure_writable_dirs(self) -> None:
        """Create writable runtime directories if they do not already exist."""
        for directory in (self.data_dir, self.sec_cache_dir, self.logs_dir):
            directory.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class PathResolveContext:
    """Optional injectable runtime context for deterministic path resolution."""

    frozen: bool | None = None
    meipass: Path | None = None
    executable_path: Path | None = None
    env: Mapping[str, str] | None = None
    local_appdata_dir: Path | None = None
    source_root: Path | None = None


def _default_source_root() -> Path:
    """Return the repository root derived from this module's source path."""
    # paths.py lives at <repo>/src/focused_financial/engine/paths.py (3 parents above engine).
    return Path(__file__).resolve().parents[3]


def _default_meipass() -> Path | None:
    """Return PyInstaller's sys._MEIPASS directory when running frozen."""
    raw = getattr(sys, "_MEIPASS", None)
    return Path(raw) if isinstance(raw, str) and raw else None


def _resolve_local_appdata(env: Mapping[str, str], override: Path | None) -> Path:
    """Resolve the user's Windows LocalAppData base directory."""
    if override is not None:
        return override
    env_appdata = env.get("LOCALAPPDATA", "").strip()
    if env_appdata:
        return Path(env_appdata)
    return Path.home() / "AppData" / "Local"


def _resolve_data_dir(
    is_frozen: bool,
    ctx: PathResolveContext,
    env: Mapping[str, str],
    source_root: Path,
) -> tuple[Path, bool]:
    """Return (writable_data_dir, is_portable) using documented precedence rules."""
    env_override = env.get(DATA_DIR_ENV_VAR, "").strip()
    if env_override:
        return Path(env_override).expanduser(), False

    if is_frozen:
        exe_path = ctx.executable_path or Path(sys.executable)
        portable_dir = exe_path.parent / PORTABLE_DATA_DIRNAME
        # Portable mode activates only when a sibling data/ directory already exists.
        if portable_dir.is_dir():
            return portable_dir, True
        appdata_base = _resolve_local_appdata(env, ctx.local_appdata_dir)
        return appdata_base / APP_DIR_NAME, False

    return source_root / PORTABLE_DATA_DIRNAME, False


def resolve_runtime_paths(ctx: PathResolveContext | None = None) -> RuntimePaths:
    """Resolve read-only bundle and writable runtime paths for source or frozen runs.

    Args:
        ctx: Optional injected context overriding sys/environment state for tests.

    Returns:
        Frozen RuntimePaths instance with separated bundle and writable data paths.
    """
    active = ctx or PathResolveContext()
    env = os.environ if active.env is None else active.env
    is_frozen = bool(getattr(sys, "frozen", False)) if active.frozen is None else active.frozen
    source_root = active.source_root or _default_source_root()

    if is_frozen:
        exe_path = active.executable_path or Path(sys.executable)
        bundle_dir = active.meipass or _default_meipass() or exe_path.parent
    else:
        bundle_dir = source_root

    data_dir, is_portable = _resolve_data_dir(is_frozen, active, env, source_root)
    return RuntimePaths(
        bundle_dir=bundle_dir,
        data_dir=data_dir,
        db_path=data_dir / DB_FILENAME,
        sec_cache_dir=data_dir / SEC_CACHE_DIRNAME,
        settings_path=data_dir / SETTINGS_FILENAME,
        logs_dir=data_dir / LOGS_DIRNAME,
        is_frozen=is_frozen,
        is_portable=is_portable,
    )


def load_settings(settings_path: Path) -> dict[str, str]:
    """Load UTF-8 JSON settings, returning an empty dict if missing or malformed.

    Args:
        settings_path: Path to the user's settings.json file.

    Returns:
        String-keyed dictionary of saved setting values.
    """
    try:
        raw_text = settings_path.read_text(encoding="utf-8")
        parsed: object = json.loads(raw_text)
    except (OSError, ValueError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {str(key): str(val) for key, val in parsed.items() if val is not None}


def save_settings(settings_path: Path, settings: Mapping[str, str]) -> None:
    """Persist settings atomically as sorted UTF-8 JSON.

    Args:
        settings_path: Destination settings.json path.
        settings: Mapping of string keys to string values to persist.
    """
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(dict(settings), indent=2, sort_keys=True) + "\n"
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=settings_path.parent,
            prefix=".settings-",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(payload)
        tmp_path.replace(settings_path)
    except OSError:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def resolve_edgar_identity(
    settings_path: Path,
    env: Mapping[str, str] | None = None,
) -> str | None:
    """Resolve the SEC EDGAR User-Agent contact identity.

    Checks EDGAR_IDENTITY in the environment first, then settings.json.

    Args:
        settings_path: Path to settings.json for fallback lookup.
        env: Optional environment mapping overriding os.environ.

    Returns:
        Stripped identity string, or None if not configured.
    """
    active_env = os.environ if env is None else env
    env_value = active_env.get(EDGAR_IDENTITY_ENV_VAR, "").strip()
    if env_value:
        return env_value
    file_value = load_settings(settings_path).get(SETTINGS_IDENTITY_KEY, "").strip()
    return file_value or None
