"""Offline financial direction indicators and Buffett one-dollar retained-earnings test."""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from typing import Any

from focused_financial.engine.util import cagr, is_number, safe_div

MIN_HISTORY_ROWS: int = 2  # Need at least 2 annual periods to assess business direction.
SHORT_SPAN_YEARS: int = 3  # 3-year lookback for recent sales, share, debt, and goodwill trends.
MIN_LONG_SPAN_YEARS: int = 5  # Minimum span comparing recent 3-year sales CAGR to long-run pace.
MAX_LONG_SPAN_YEARS: int = 10  # Maximum long-run lookback for sales growth comparison.
PRIOR_MEDIAN_MIN_YEARS: int = 2  # Minimum prior years for median margin/ROIC comparisons.
SALES_TREND_TOL: float = 0.02  # 2pp band distinguishing accelerating vs flat sales growth.
YTD_SALES_TREND_TOL: float = 0.03  # 3pp band for noisier interim YTD sales momentum.
YTD_MARGIN_TOL: float = 0.01  # 1pp threshold for YTD operating margin inflection.
MARGIN_TREND_TOL: float = 0.015  # 1.5pp band for annual operating/gross/FCF margin shifts.
ROIC_TREND_TOL: float = 0.03  # 3pp band for ROIC trend vs prior median.
SHARE_TREND_TOL: float = 0.01  # 1%/yr band for share buybacks vs dilution.
DEBT_TREND_TOL: float = 0.10  # 10% 3-year debt move threshold.
GOODWILL_TREND_TOL: float = 0.05  # 5pp goodwill-to-assets shift threshold.
ONE_DOLLAR_PASS_MIN: float = 1.0  # Buffett benchmark: >= $1 market value per $1 retained.


def _ratio(num: Any, den: Any) -> float | None:
    """Safely divide two mapping fields, returning None on invalid or zero denominators."""
    return safe_div(num, den) if is_number(num) and is_number(den) and float(den) != 0 else None


def _trend_dir(delta: float | None, threshold: float) -> str | None:
    """Map delta to 'up', 'down', or 'flat' using a symmetric threshold band."""
    if not is_number(delta):
        return None
    val = float(delta)
    if val > threshold:
        return "up"
    if val < -threshold:
        return "down"
    return "flat"


def _fmt_signed_pct(val: float | None, digits: int = 1) -> str:
    """Format a decimal growth rate with explicit +/- sign."""
    return f"{float(val) * 100:+.{digits}f}%" if is_number(val) else "n/a"


def _make_indicator(
    key: str,
    label: str,
    trend: str | None,
    value: str,
    *,
    good_when_up: bool = True,
) -> dict[str, Any] | None:
    """Construct one direction indicator dict with owner-alignment flag."""
    if trend is None:
        return None
    good = None if trend == "flat" else (trend == "up") == good_when_up
    return {"key": key, "label": label, "trend": trend, "value": value, "good": good}


def _sales_growth_indicator(
    annual: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any] | None, float | None]:
    """Compare 3-year revenue CAGR against long-run pace; return (indicator, baseline_cagr)."""
    revs = [r.get("revenue") for r in annual]
    long_n = min(MAX_LONG_SPAN_YEARS, len(revs) - 1)
    g3 = (
        cagr(revs[SHORT_SPAN_YEARS], revs[0], SHORT_SPAN_YEARS)[0]
        if len(revs) > SHORT_SPAN_YEARS
        else None
    )
    g_long = cagr(revs[long_n], revs[0], long_n)[0] if long_n >= MIN_LONG_SPAN_YEARS else None
    ind = (
        _make_indicator(
            "sales_growth",
            "Sales growth",
            _trend_dir(g3 - g_long, SALES_TREND_TOL),
            f"{_fmt_signed_pct(g3)}/yr (3y vs {_fmt_signed_pct(g_long)}/yr)",
        )
        if g3 is not None and g_long is not None
        else None
    )
    return ind, (g3 if g3 is not None else g_long)


def _sales_and_ytd_indicators(
    annual: Sequence[Mapping[str, Any]], ttm: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """Compute multi-year sales growth and interim YTD sales/margin momentum indicators."""
    out: list[dict[str, Any]] = []
    sales_ind, base = _sales_growth_indicator(annual)
    if sales_ind:
        out.append(sales_ind)
    ytd, prior = ttm.get("revenue_ytd"), ttm.get("revenue_prior_ytd")
    if is_number(ytd) and is_number(prior) and float(prior) > 0:
        chg = float(ytd) / float(prior) - 1.0
        trend = (
            _trend_dir(chg - base, YTD_SALES_TREND_TOL)
            if base is not None
            else _trend_dir(chg, SALES_TREND_TOL)
        )
        if item := _make_indicator("sales_ytd", "Sales growth (YTD)", trend, _fmt_signed_pct(chg)):
            out.append(item)
    op_ytd, op_prior = ttm.get("operating_income_ytd"), ttm.get("operating_income_prior_ytd")
    if (
        is_number(op_ytd)
        and is_number(op_prior)
        and is_number(ytd)
        and is_number(prior)
        and float(ytd) > 0
        and float(prior) > 0
    ):
        now_m, prev_m = float(op_ytd) / float(ytd), float(op_prior) / float(prior)
        item = _make_indicator(
            "margin_ytd",
            "Operating margin (YTD)",
            _trend_dir(now_m - prev_m, YTD_MARGIN_TOL),
            f"{now_m * 100:.1f}% vs {prev_m * 100:.1f}%",
        )
        if item:
            out.append(item)
    return out


def _median_shift_indicator(
    key: str,
    label: str,
    series: Sequence[float | None],
    tol: float,
    *,
    lookback: int = 5,
) -> dict[str, Any] | None:
    """Compare series[0] against median of prior values in series[1:lookback]."""
    if not series or not is_number(series[0]):
        return None
    prior = [float(v) for v in series[1:lookback] if is_number(v)]
    if len(prior) < PRIOR_MEDIAN_MIN_YEARS:
        return None
    cur, med = float(series[0]), statistics.median(prior)
    return _make_indicator(
        key, label, _trend_dir(cur - med, tol), f"{cur * 100:.1f}% vs {med * 100:.1f}% med"
    )


def _debt_indicator(
    now_row: Mapping[str, Any], old_row: Mapping[str, Any]
) -> dict[str, Any] | None:
    """Compute 3-year total-debt direction indicator."""
    d_now, d_old = now_row.get("total_debt"), old_row.get("total_debt")
    if not (is_number(d_now) and is_number(d_old)):
        return None
    if float(d_old) > 0:
        chg = float(d_now) / float(d_old) - 1.0
        val = f"{_fmt_signed_pct(chg, 0)} (3y)"
    else:
        chg, val = (1.0, "new debt") if float(d_now) > 0 else (0.0, "no debt")
    return _make_indicator(
        "debt", "Total debt (3y)", _trend_dir(chg, DEBT_TREND_TOL), val, good_when_up=False
    )


def _capital_indicators(annual: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Compute 3-year share dilution, total debt, and goodwill-share indicators."""
    if len(annual) <= SHORT_SPAN_YEARS:
        return []
    now_row, old_row = annual[0], annual[SHORT_SPAN_YEARS]
    sh_g, _ = cagr(old_row.get("diluted_shares"), now_row.get("diluted_shares"), SHORT_SPAN_YEARS)
    gw_now = _ratio(now_row.get("goodwill"), now_row.get("total_assets"))
    gw_old = _ratio(old_row.get("goodwill"), old_row.get("total_assets"))
    items = [
        _make_indicator(
            "shares",
            "Share count (3y)",
            _trend_dir(sh_g, SHARE_TREND_TOL),
            f"{_fmt_signed_pct(sh_g)}/yr",
            good_when_up=False,
        )
        if sh_g is not None
        else None,
        _debt_indicator(now_row, old_row),
        _make_indicator(
            "goodwill",
            "Goodwill / assets (3y)",
            _trend_dir(gw_now - gw_old, GOODWILL_TREND_TOL),
            f"{gw_now * 100:.0f}% vs {gw_old * 100:.0f}%",
            good_when_up=False,
        )
        if gw_now is not None and gw_old is not None
        else None,
    ]
    return [item for item in items if item is not None]


def direction_indicators(analysis: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Compute objective business-direction indicators offline from a stored analysis."""
    annual = analysis.get("annual") or ()
    if len(annual) < MIN_HISTORY_ROWS:
        return []
    ttm = analysis.get("ttm") or {}
    op_m = [_ratio(r.get("operating_income", r.get("ebit")), r.get("revenue")) for r in annual]
    gr_m = [_ratio(r.get("gross_profit"), r.get("revenue")) for r in annual]
    fcf_m = [_ratio(r.get("free_cashflow"), r.get("revenue")) for r in annual]
    roic_rows = analysis.get("roic") or ()
    roic_s = [r.get("roic") for r in roic_rows] if roic_rows else [r.get("roe") for r in annual]
    mid = [
        _median_shift_indicator("op_margin", "Operating margin", op_m, MARGIN_TREND_TOL),
        _median_shift_indicator("gross_margin", "Gross margin", gr_m, MARGIN_TREND_TOL),
        _median_shift_indicator("roic", "ROIC / ROE", roic_s, ROIC_TREND_TOL),
        _median_shift_indicator("fcf_margin", "FCF margin", fcf_m, MARGIN_TREND_TOL, lookback=4),
    ]
    return [
        *_sales_and_ytd_indicators(annual, ttm),
        *[item for item in mid if item is not None],
        *_capital_indicators(annual),
    ]


def _sum_distributions(annual_rows: Sequence[Mapping[str, Any]]) -> float:
    """Return total absolute cash dividends and share buybacks across annual_rows."""
    total = 0.0
    for row in annual_rows:
        if is_number(row.get("dividends_paid")):
            total += abs(float(row["dividends_paid"]))
        if is_number(row.get("buybacks")):
            total += abs(float(row["buybacks"]))
    return total


def one_dollar_test(
    annual_rows: Sequence[Mapping[str, Any]],
    market_cap_start: float | None,
    market_cap_end: float | None,
) -> dict[str, Any]:
    """Compute Buffett's one-dollar test: market value created per $1 of retained earnings."""
    if not annual_rows or not is_number(market_cap_start) or not is_number(market_cap_end):
        msg = "Insufficient market capitalization or earnings history for one-dollar test."
        return {"applies": False, "per_dollar": None, "passes": None, "text": msg}
    earned = sum(float(r["net_income"]) for r in annual_rows if is_number(r.get("net_income")))
    paid_out = _sum_distributions(annual_rows)
    retained = earned - paid_out
    created = float(market_cap_end) - float(market_cap_start)
    base: dict[str, Any] = {
        "earned": earned,
        "paid_out": paid_out,
        "retained": retained,
        "value_created": created,
    }
    if retained <= 0.0:
        msg = "Distributions exceeded net income; nothing retained to test."
        return {**base, "applies": False, "per_dollar": None, "passes": None, "text": msg}
    per_dollar = created / retained
    return {
        **base,
        "applies": True,
        "per_dollar": per_dollar,
        "passes": per_dollar >= ONE_DOLLAR_PASS_MIN,
        "text": f"${per_dollar:,.2f} of market value per $1 retained.",
    }
