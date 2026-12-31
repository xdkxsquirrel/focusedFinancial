"""Module execution entrypoint enabling `python -m focused_financial`."""

from __future__ import annotations

from focused_financial.app import main

if __name__ == "__main__":
    raise SystemExit(main())
