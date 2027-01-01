"""Dark-themed Matplotlib subplot plotters for the 6-panel financial dashboard."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from focused_financial.engine.config import TOWN_MIN_ROIC
from focused_financial.engine.util import (
    BILLION_THRESHOLD,
    MILLION_THRESHOLD,
    is_number,
    parse_date,
)
from focused_financial.ui.theme import DARK_PALETTE

PCT_SCALE: float = 100.0  # Convert decimal return ratios (e.g. 0.15) to percentage points.
MAX_X_TICKS: int = 6  # Cap dense date/year tick labels to prevent horizontal overlap.
EMPTY_TITLES: tuple[str, ...] = (
    "Revenue & Operating Income",
    "CFO, Capex & Free Cash Flow",
    "Total Debt vs. Cash",
    "ROIC & ROE Trend (%)",
    "Per-Share EPS & FCF ($)",
    "Price vs. Intrinsic Value ($)",
)


def _usd_scale(values: Sequence[float]) -> tuple[float, str]:
    """Select human-readable USD axis divisor and label suffix ($B, $M, or $)."""
    peak = max((abs(v) for v in values), default=0.0)
    if peak >= BILLION_THRESHOLD:
        return BILLION_THRESHOLD, "$B"
    if peak >= MILLION_THRESHOLD:
        return MILLION_THRESHOLD, "$M"
    return 1.0, "$"


def _style_axis(ax: Any, title: str) -> None:
    """Apply Focused Financial dark workstation colors and gridlines to one Matplotlib Axes."""
    ax.set_facecolor(DARK_PALETTE.card)
    ax.set_title(title, color=DARK_PALETTE.text, fontsize=9.5, fontweight="bold", pad=6)
    ax.tick_params(colors=DARK_PALETTE.muted, labelsize=8)
    ax.grid(True, color=DARK_PALETTE.border, alpha=0.45, linestyle="--", linewidth=0.6)
    for spine in ax.spines.values():
        spine.set_color(DARK_PALETTE.border)


def draw_empty(ax: Any, title: str) -> None:
    """Render a clean dark placeholder when a chart panel has no valid series data."""
    _style_axis(ax, title)
    ax.text(
        0.5,
        0.5,
        "No data available",
        color=DARK_PALETTE.muted,
        ha="center",
        va="center",
        fontsize=9,
        transform=ax.transAxes,
    )
    ax.set_xticks([])
    ax.set_yticks([])


def _legend(ax: Any) -> None:
    """Attach a compact dark legend to ``ax``."""
    ax.legend(
        loc="best",
        fontsize=7.5,
        frameon=True,
        facecolor=DARK_PALETTE.surface,
        edgecolor=DARK_PALETTE.border,
        labelcolor=DARK_PALETTE.text,
    )


def _plot_line(
    ax: Any, xs: Sequence[float | int], ys: Sequence[float], color: str, label: str
) -> None:
    """Plot a crisp marked line series using consistent desktop stroke weights."""
    ax.plot(xs, ys, color=color, marker="o", linewidth=1.7, markersize=3.2, label=label)


def _series_xy(
    rows: Sequence[Mapping[str, Any]], key: str, fallback: str | None = None
) -> tuple[list[int], list[float]]:
    """Extract chronologically ordered ``(years, values)`` for one numeric annual field."""
    xs: list[int] = []
    ys: list[float] = []
    for row in rows:
        fy = row.get("fiscal_year")
        raw = row.get(key)
        if not is_number(raw) and fallback is not None:
            raw = row.get(fallback)
        if is_number(fy) and is_number(raw):
            xs.append(int(fy))
            ys.append(float(raw))
    return xs, ys


def plot_revenue_ebit(ax: Any, annual: Sequence[Mapping[str, Any]]) -> None:
    """Panel 1: Annual Revenue bars and Operating Income / EBIT line."""
    rx, ry = _series_xy(annual, "revenue")
    ex, ey = _series_xy(annual, "ebit", fallback="operating_income")
    if not ry and not ey:
        draw_empty(ax, EMPTY_TITLES[0])
        return
    scale, unit = _usd_scale([*ry, *ey])
    _style_axis(ax, f"Revenue & Operating Income ({unit})")
    if ry:
        ax.bar(
            rx,
            [v / scale for v in ry],
            width=0.55,
            color=DARK_PALETTE.info_fg,
            alpha=0.65,
            label="Revenue",
        )
    if ey:
        _plot_line(ax, ex, [v / scale for v in ey], DARK_PALETTE.pass_fg, "EBIT")
    _legend(ax)


def plot_cashflow(ax: Any, annual: Sequence[Mapping[str, Any]]) -> None:
    """Panel 2: Operating Cash Flow vs. Capex and Free Cash Flow."""
    cx, cy = _series_xy(annual, "operating_cashflow")
    kx, ky = _series_xy(annual, "capex")
    fx, fy = _series_xy(annual, "free_cashflow")
    if not cy and not fy:
        draw_empty(ax, EMPTY_TITLES[1])
        return
    scale, unit = _usd_scale([*cy, *ky, *fy])
    _style_axis(ax, f"CFO, Capex & Free Cash Flow ({unit})")
    if cy:
        _plot_line(ax, cx, [v / scale for v in cy], DARK_PALETTE.info_fg, "CFO")
    if ky:
        ax.bar(
            kx,
            [v / scale for v in ky],
            width=0.45,
            color=DARK_PALETTE.fail_fg,
            alpha=0.55,
            label="Capex",
        )
    if fy:
        _plot_line(ax, fx, [v / scale for v in fy], DARK_PALETTE.pass_fg, "FCF")
    _legend(ax)


def plot_debt_cash(ax: Any, annual: Sequence[Mapping[str, Any]]) -> None:
    """Panel 3: Total Debt vs. Cash & Equivalents."""
    dx, dy = _series_xy(annual, "total_debt")
    cx, cy = _series_xy(annual, "cash")
    if not dy and not cy:
        draw_empty(ax, EMPTY_TITLES[2])
        return
    scale, unit = _usd_scale([*dy, *cy])
    _style_axis(ax, f"Total Debt vs. Cash ({unit})")
    if dy:
        ax.bar(
            [x - 0.18 for x in dx],
            [v / scale for v in dy],
            width=0.35,
            color=DARK_PALETTE.fail_fg,
            alpha=0.8,
            label="Debt",
        )
    if cy:
        ax.bar(
            [x + 0.18 for x in cx],
            [v / scale for v in cy],
            width=0.35,
            color=DARK_PALETTE.pass_fg,
            alpha=0.8,
            label="Cash",
        )
    _legend(ax)


def plot_roic_roe(
    ax: Any, annual: Sequence[Mapping[str, Any]], roic_rows: Sequence[Mapping[str, Any]]
) -> None:
    """Panel 4: 10-Year ROIC & ROE Trend against Town's 10% benchmark."""
    ordered = sorted(
        (r for r in roic_rows if isinstance(r, Mapping) and is_number(r.get("fiscal_year"))),
        key=lambda r: int(r["fiscal_year"]),
    )
    rx, ry = _series_xy(ordered, "roic")
    ex, ey = _series_xy(annual, "roe")
    if not ry and not ey:
        draw_empty(ax, EMPTY_TITLES[3])
        return
    _style_axis(ax, EMPTY_TITLES[3])
    if ry:
        _plot_line(ax, rx, [v * PCT_SCALE for v in ry], DARK_PALETTE.pass_fg, "ROIC")
    if ey:
        _plot_line(ax, ex, [v * PCT_SCALE for v in ey], DARK_PALETTE.info_fg, "ROE")
    ax.axhline(
        TOWN_MIN_ROIC * PCT_SCALE,
        color=DARK_PALETTE.warn_fg,
        linestyle="--",
        linewidth=1.0,
        label="10% Target",
    )
    _legend(ax)


def plot_per_share(ax: Any, annual: Sequence[Mapping[str, Any]]) -> None:
    """Panel 5: Per-Share Diluted EPS and Free Cash Flow per Share."""
    ex, ey = _series_xy(annual, "eps_diluted")
    fx, fy = _series_xy(annual, "fcf_per_share")
    if not ey and not fy:
        draw_empty(ax, EMPTY_TITLES[4])
        return
    _style_axis(ax, EMPTY_TITLES[4])
    if ey:
        _plot_line(ax, ex, ey, DARK_PALETTE.info_fg, "EPS")
    if fy:
        _plot_line(ax, fx, fy, DARK_PALETTE.pass_fg, "FCF/sh")
    _legend(ax)


def _parse_price_history(raw_hist: object) -> list[tuple[date, float]]:
    """Parse ``[(date_str, price), ...]`` pairs into typed ``(date, float)`` tuples."""
    if not isinstance(raw_hist, Sequence) or isinstance(raw_hist, (str, bytes)):
        return []
    pts: list[tuple[date, float]] = []
    for item in raw_hist:
        if (
            isinstance(item, Sequence)
            and not isinstance(item, (str, bytes))
            and len(item) >= 2
            and (dt := parse_date(item[0])) is not None
            and is_number(item[1])
        ):
            pts.append((dt, float(item[1])))
    return pts


def _plot_value_bands(ax: Any, base_val: object, mos_val: object) -> None:
    """Draw horizontal Base Intrinsic Value and MoS Buy Limit reference lines."""
    if is_number(base_val):
        base = float(base_val)
        ax.axhline(
            base,
            color=DARK_PALETTE.info_fg,
            linestyle="--",
            linewidth=1.2,
            label=f"Base ${base:,.0f}",
        )
    if is_number(mos_val):
        mos = float(mos_val)
        ax.axhline(
            mos,
            color=DARK_PALETTE.pass_fg,
            linestyle=":",
            linewidth=1.4,
            label=f"MoS ${mos:,.0f}",
        )


def plot_price_bands(ax: Any, result: Mapping[str, Any]) -> None:
    """Panel 6: Monthly Price History vs. Base Intrinsic Value and MoS Buy Limit bands."""
    pts = _parse_price_history(result.get("price_history"))
    raw_val = result.get("valuation")
    val: Mapping[str, Any] = raw_val if isinstance(raw_val, Mapping) else {}
    base_val, mos_val = val.get("base_value"), val.get("mos_price")
    if not pts and not is_number(base_val) and not is_number(mos_val):
        draw_empty(ax, EMPTY_TITLES[5])
        return
    _style_axis(ax, EMPTY_TITLES[5])
    if pts:
        ax.plot(
            list(range(len(pts))),
            [p for _, p in pts],
            color=DARK_PALETTE.text,
            linewidth=1.5,
            label="Price",
        )
        step = max(1, len(pts) // MAX_X_TICKS)
        ticks = list(range(0, len(pts), step))
        ax.set_xticks(ticks)
        ax.set_xticklabels([pts[i][0].strftime("%Y-%m") for i in ticks], rotation=20, ha="right")
    _plot_value_bands(ax, base_val, mos_val)
    _legend(ax)
