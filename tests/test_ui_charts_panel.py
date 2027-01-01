"""Headless Tkinter tests for the 6-panel dark-themed Matplotlib ChartsPanel."""

from __future__ import annotations

import gc
import tkinter as tk
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from focused_financial.ui.charts_panel import ChartsPanel
from focused_financial.ui.theme import apply_dark_theme


@pytest.fixture()
def tk_root() -> Iterator[tk.Tk]:
    """Provide a themed withdrawn Tkinter root with main-thread GC teardown."""
    root = tk.Tk()
    root.withdraw()
    apply_dark_theme(root)
    yield root
    root.destroy()
    gc.collect()


def _sample_chart_analysis() -> dict[str, Any]:
    """Build a multi-year analysis fixture populating all 6 chart panels."""
    annual = [
        {
            "fiscal_year": year,
            "revenue": 1_000_000_000.0 + idx * 150_000_000.0,
            "ebit": 220_000_000.0 + idx * 35_000_000.0,
            "operating_cashflow": 250_000_000.0 + idx * 30_000_000.0,
            "capex": 40_000_000.0 + idx * 5_000_000.0,
            "free_cashflow": 210_000_000.0 + idx * 25_000_000.0,
            "total_debt": 300_000_000.0 - idx * 20_000_000.0,
            "cash": 180_000_000.0 + idx * 25_000_000.0,
            "roe": 0.16 + idx * 0.01,
            "eps_diluted": 3.50 + idx * 0.45,
            "fcf_per_share": 3.80 + idx * 0.40,
        }
        for idx, year in enumerate(range(2021, 2026))
    ]
    roic = [{"fiscal_year": 2021 + i, "roic": 0.14 + i * 0.015} for i in range(5)]
    prices = [[f"2025-{month:02d}-01", 80.0 + month * 2.5] for month in range(1, 13)]
    return {
        "ticker": "ACME",
        "annual": list(reversed(annual)),
        "roic": list(reversed(roic)),
        "price_history": prices,
        "valuation": {"base_value": 150.0, "mos_price": 90.0},
    }


def test_charts_panel_renders_six_panels_sparse_fallback_and_png_export(
    tk_root: tk.Tk, tmp_path: Path
) -> None:
    """ChartsPanel renders full data, degrades gracefully on sparse data, and exports PNGs."""
    png_dest = tmp_path / "ACME_charts.png"
    panel = ChartsPanel(tk_root, save_path_fn=lambda _ticker: png_dest)
    panel.pack(fill="both", expand=True)

    # Initial cleared state renders 6 placeholder axes cleanly.
    assert len(panel.figure.axes) == 6
    assert panel.save_png_interactive() is None

    # Full 5-year + monthly price analysis populates all 6 axes and exports a valid PNG file.
    panel.load_analysis(_sample_chart_analysis())
    tk_root.update_idletasks()
    assert len(panel.figure.axes) == 6
    assert "Revenue & Operating Income ($B)" in panel.figure.axes[0].get_title()
    assert "ROIC & ROE Trend" in panel.figure.axes[3].get_title()

    saved = panel.save_png_interactive()
    assert saved == png_dest
    assert png_dest.is_file()
    assert png_dest.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    # Sparse / empty analysis renders cleanly with zero Matplotlib exceptions.
    panel.load_analysis({"ticker": "EMPTY", "annual": [], "roic": [], "price_history": []})
    assert len(panel.figure.axes) == 6
    panel.clear()
    assert len(panel.figure.axes) == 6
