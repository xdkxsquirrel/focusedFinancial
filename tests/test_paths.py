"""Unit tests for frozen-aware runtime path resolution and settings I/O."""

from __future__ import annotations

from pathlib import Path

from focused_financial.engine.paths import (
    APP_DIR_NAME,
    DATA_DIR_ENV_VAR,
    DB_FILENAME,
    EDGAR_IDENTITY_ENV_VAR,
    LOGS_DIRNAME,
    SEC_CACHE_DIRNAME,
    SETTINGS_FILENAME,
    PathResolveContext,
    load_settings,
    resolve_edgar_identity,
    resolve_runtime_paths,
    save_settings,
)


def test_resolve_source_mode_defaults(tmp_path: Path) -> None:
    """Verify source-mode resolution places writable data under <source_root>/data."""
    ctx = PathResolveContext(frozen=False, env={}, source_root=tmp_path)
    paths = resolve_runtime_paths(ctx)

    expected_data = tmp_path / "data"
    assert paths.bundle_dir == tmp_path
    assert paths.data_dir == expected_data
    assert paths.db_path == expected_data / DB_FILENAME
    assert paths.sec_cache_dir == expected_data / SEC_CACHE_DIRNAME
    assert paths.settings_path == expected_data / SETTINGS_FILENAME
    assert paths.logs_dir == expected_data / LOGS_DIRNAME
    assert paths.is_frozen is False
    assert paths.is_portable is False


def test_resolve_frozen_standard_mode_never_writes_to_meipass(tmp_path: Path) -> None:
    """Verify standard frozen mode uses LocalAppData and keeps bundle_dir on _MEIPASS."""
    meipass = tmp_path / "_MEI12345"
    exe_path = tmp_path / "dist" / "FocusedFinancial.exe"
    appdata = tmp_path / "LocalAppData"
    ctx = PathResolveContext(
        frozen=True,
        meipass=meipass,
        executable_path=exe_path,
        env={},
        local_appdata_dir=appdata,
    )
    paths = resolve_runtime_paths(ctx)

    expected_data = appdata / APP_DIR_NAME
    assert paths.bundle_dir == meipass
    assert paths.data_dir == expected_data
    assert paths.data_dir != meipass
    assert meipass not in paths.db_path.parents
    assert paths.is_frozen is True
    assert paths.is_portable is False


def test_resolve_frozen_standard_mode_reads_localappdata_env(tmp_path: Path) -> None:
    """Verify frozen standard mode honors LOCALAPPDATA from the environment mapping."""
    meipass = tmp_path / "_MEI99"
    exe_path = tmp_path / "app" / "FocusedFinancial.exe"
    env_appdata = tmp_path / "EnvAppData"
    ctx = PathResolveContext(
        frozen=True,
        meipass=meipass,
        executable_path=exe_path,
        env={"LOCALAPPDATA": str(env_appdata)},
    )
    paths = resolve_runtime_paths(ctx)

    assert paths.bundle_dir == meipass
    assert paths.data_dir == env_appdata / APP_DIR_NAME
    assert paths.is_portable is False


def test_resolve_frozen_portable_mode_detects_sibling_data_dir(tmp_path: Path) -> None:
    """Verify frozen portable mode activates when a sibling data/ directory exists."""
    meipass = tmp_path / "_MEI777"
    install_dir = tmp_path / "usb_drive"
    portable_data = install_dir / "data"
    portable_data.mkdir(parents=True)
    exe_path = install_dir / "FocusedFinancial.exe"

    ctx = PathResolveContext(
        frozen=True,
        meipass=meipass,
        executable_path=exe_path,
        env={},
        local_appdata_dir=tmp_path / "IgnoredAppData",
    )
    paths = resolve_runtime_paths(ctx)

    assert paths.bundle_dir == meipass
    assert paths.data_dir == portable_data
    assert paths.is_frozen is True
    assert paths.is_portable is True


def test_env_data_dir_override_wins_over_all_modes(tmp_path: Path) -> None:
    """Verify FOCUSED_FINANCIAL_DATA_DIR overrides frozen portable and standard modes."""
    install_dir = tmp_path / "portable"
    (install_dir / "data").mkdir(parents=True)
    override_dir = tmp_path / "custom_data"
    ctx = PathResolveContext(
        frozen=True,
        meipass=tmp_path / "_MEI888",
        executable_path=install_dir / "FocusedFinancial.exe",
        env={DATA_DIR_ENV_VAR: str(override_dir)},
        local_appdata_dir=tmp_path / "LocalAppData",
    )
    paths = resolve_runtime_paths(ctx)

    assert paths.data_dir == override_dir
    assert paths.db_path == override_dir / DB_FILENAME
    assert paths.is_frozen is True
    assert paths.is_portable is False


def test_ensure_writable_dirs_creates_runtime_layout(tmp_path: Path) -> None:
    """Verify ensure_writable_dirs creates data_dir, sec_cache_dir, and logs_dir."""
    paths = resolve_runtime_paths(PathResolveContext(frozen=False, env={}, source_root=tmp_path))
    assert not paths.data_dir.exists()

    paths.ensure_writable_dirs()

    assert paths.data_dir.is_dir()
    assert paths.sec_cache_dir.is_dir()
    assert paths.logs_dir.is_dir()


def test_settings_save_load_and_malformed_json_fallback(tmp_path: Path) -> None:
    """Verify atomic settings round-trip and safe fallback on missing or corrupt files."""
    settings_path = tmp_path / "nested" / SETTINGS_FILENAME
    assert load_settings(settings_path) == {}

    save_settings(settings_path, {"edgar_identity": "Jane Doe jane@example.com", "theme": "dark"})
    assert load_settings(settings_path) == {
        "edgar_identity": "Jane Doe jane@example.com",
        "theme": "dark",
    }
    # No lingering temporary files left behind after atomic replace.
    assert [p.name for p in settings_path.parent.iterdir()] == [SETTINGS_FILENAME]

    settings_path.write_text("{not valid json", encoding="utf-8")
    assert load_settings(settings_path) == {}

    settings_path.write_text('["not", "a", "dict"]', encoding="utf-8")
    assert load_settings(settings_path) == {}


def test_resolve_edgar_identity_precedence(tmp_path: Path) -> None:
    """Verify EDGAR_IDENTITY env var takes precedence over settings.json."""
    settings_path = tmp_path / SETTINGS_FILENAME
    assert resolve_edgar_identity(settings_path, env={}) is None

    save_settings(settings_path, {"edgar_identity": "  Saved User saved@example.com  "})
    assert resolve_edgar_identity(settings_path, env={}) == "Saved User saved@example.com"

    # Blank environment value falls through to settings.json.
    assert (
        resolve_edgar_identity(settings_path, env={EDGAR_IDENTITY_ENV_VAR: "   "})
        == "Saved User saved@example.com"
    )

    # Non-empty environment value overrides settings.json.
    assert (
        resolve_edgar_identity(
            settings_path,
            env={EDGAR_IDENTITY_ENV_VAR: " Env User env@example.com "},
        )
        == "Env User env@example.com"
    )
