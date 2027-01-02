# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller --onefile --windowed specification for FocusedFinancial.exe."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

SPEC_DIR = Path(SPECPATH).resolve()
REPO_ROOT = SPEC_DIR.parent
ASSETS_DIR = SPEC_DIR / "assets"

datas = [
    (str(ASSETS_DIR / "focused_financial.ico"), "packaging/assets"),
    (str(ASSETS_DIR / "focused_financial.png"), "packaging/assets"),
    *collect_data_files("certifi"),
]

hiddenimports = [
    "sqlite3",
    "tkinter",
    "tkinter.filedialog",
    "tkinter.ttk",
    "matplotlib.backends.backend_tkagg",
    "focused_financial.ui.main_window",
    *collect_submodules("focused_financial"),
    *collect_submodules("yfinance"),
]

excludes = [
    "IPython",
    "PyQt5",
    "PyQt6",
    "PySide2",
    "PySide6",
    "jupyter",
    "mypy",
    "notebook",
    "pytest",
    "ruff",
    "wx",
]

a = Analysis(
    [str(SPEC_DIR / "entrypoint.py")],
    pathex=[str(REPO_ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="FocusedFinancial",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ASSETS_DIR / "focused_financial.ico"),
    version=str(SPEC_DIR / "version_info.txt"),
)
