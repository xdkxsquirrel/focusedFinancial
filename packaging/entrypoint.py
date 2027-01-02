"""Top-level PyInstaller entrypoint script for Focused Financial."""

from __future__ import annotations

from focused_financial.app import main

if __name__ == "__main__":
    raise SystemExit(main())
