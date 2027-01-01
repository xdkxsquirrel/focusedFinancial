"""Section 7.1, 7.2, and 14 non-binding research prompts and accounting red flags."""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from typing import Any

from focused_financial.engine.config import (
    FLAG_CAPEX_TO_CFO,
    FLAG_GOODWILL_TO_ASSETS,
    FLAG_GROWTH_GAP,
    FLAG_SBC_TO_CFO,
    FLAG_SHARE_GROWTH,
    ILLUSTRATIVE_MIN_INTEREST_COVERAGE,
    ILLUSTRATIVE_MIN_ROE,
    TOWN_MAX_LT_DEBT_TO_FCF,
)
from focused_financial.engine.util import cagr, fmt_money, fmt_pct, fmt_ratio, is_number, safe_div

NORM_FCF_YEARS: int = 3  # 3-year average FCF window for Town's separate LT-debt screen.
ROE_WINDOW_YEARS: int = 5  # 5-year lookback checking sustained >= 15% ROE prompt.
SHARE_WINDOW_YEARS: int = 5  # 5-year window tracking diluted share-count dilution/buybacks.
TREND_WINDOW_YEARS: int = 3  # 3-year window for accruals, working capital, and capex prompts.
PROFIT_WINDOW_YEARS: int = 10  # 10-year lookback for profit streak and operating margin stability.
MIN_MARGIN_YEARS: int = 3  # Minimum years required to compare latest margin to median.
DEBT_RISE_FACTOR: float = 1.05  # >5% debt increase over 3y triggers debt-funded distribution check.
MARGIN_DROP_THRESHOLD: float = 0.05  # Flag latest margin >5pp below 10-year median.


def _prompt(pid: str, label: str, status: str, value: str, detail: str) -> dict[str, str]:
    """Construct one non-binding research prompt record."""
    return {"id": pid, "label": label, "status": status, "value": value, "detail": detail}


def _equity_value(row: Mapping[str, Any]) -> float | None:
    """Read book equity from an annual row (supporting 'equity' and 'total_equity')."""
    val = row.get("equity")
    if not is_number(val):
        val = row.get("total_equity")
    return float(val) if is_number(val) else None


def _extract_ttm_field(container: Mapping[str, Any] | None, key: str) -> float | None:
    """Read a TTM figure whether stored as float or nested {'ttm': float}."""
    if not container:
        return None
    raw = container.get(key)
    if isinstance(raw, Mapping):
        raw = raw.get("ttm")
    return float(raw) if is_number(raw) else None


def _town_debt_prompt(
    rows: Sequence[Mapping[str, Any]], gate_debt: Mapping[str, Any] | None
) -> dict[str, str]:
    """Build Town LT-debt / 3-year normalized FCF research prompt."""
    fcfs = [
        float(r["free_cashflow"])
        for r in rows[:NORM_FCF_YEARS]
        if is_number(r.get("free_cashflow"))
    ]
    norm_fcf = statistics.mean(fcfs) if len(fcfs) == NORM_FCF_YEARS else None
    ltd = gate_debt.get("long_term") if gate_debt else None
    if not is_number(ltd):
        ltd = rows[0].get("long_term_debt")
    debt_r = safe_div(ltd, norm_fcf) if norm_fcf is not None and norm_fcf > 0 else None
    status = (
        "n/a" if debt_r is None else ("ok" if debt_r <= TOWN_MAX_LT_DEBT_TO_FCF else "investigate")
    )
    return _prompt(
        "town_debt",
        "Town debt screen: LT debt / 3y avg FCF <= 3x",
        status,
        fmt_ratio(debt_r),
        "Separate research prompt (Section 7.1), distinct from the binding 4.0x gate.",
    )


def _interest_coverage_prompt(latest: Mapping[str, Any], ttm: Mapping[str, Any]) -> dict[str, str]:
    """Build illustrative EBIT / interest coverage >= 8x research prompt."""
    ebit = ttm.get("operating_income", latest.get("ebit"))
    interest = ttm.get("interest_expense", latest.get("interest_expense"))
    cov = (
        safe_div(ebit, abs(float(interest)))
        if is_number(interest) and float(interest) != 0
        else None
    )
    status = (
        "n/a"
        if cov is None
        else ("ok" if cov >= ILLUSTRATIVE_MIN_INTEREST_COVERAGE else "investigate")
    )
    return _prompt(
        "interest_coverage",
        "EBIT / interest >= 8x (illustrative)",
        status,
        fmt_ratio(cov, 1),
        "Check debt maturities and refinancing schedule (Section 7.2).",
    )


def _roe_prompt(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    """Build sustained >= 15% ROE research prompt with negative-equity guard."""
    roes = [float(r["roe"]) for r in rows[:ROE_WINDOW_YEARS] if is_number(r.get("roe"))]
    neg_eq = any((eq := _equity_value(r)) is not None and eq <= 0 for r in rows[:ROE_WINDOW_YEARS])
    if neg_eq:
        return [
            _prompt("roe", "Sustained ROE >= 15%", "investigate", "n/m", "Zero or negative equity.")
        ]
    if not roes:
        return []
    status = "ok" if min(roes) >= ILLUSTRATIVE_MIN_ROE else "investigate"
    val = f"avg {fmt_pct(statistics.mean(roes))}, min {fmt_pct(min(roes))}"
    return [_prompt("roe", "Sustained ROE >= 15%", status, val, "Inspect leverage behind ROE.")]


def _dilution_and_sbc_prompts(
    latest: Mapping[str, Any],
    by_year: Mapping[int, Mapping[str, Any]],
    gate_fcf: Mapping[str, Any] | None,
) -> list[dict[str, str]]:
    """Build 5-year share-dilution and TTM SBC / operating cash flow prompts."""
    start = by_year.get(int(latest["fiscal_year"]) - SHARE_WINDOW_YEARS)
    sh_g, _ = cagr(
        start.get("diluted_shares") if start else None,
        latest.get("diluted_shares"),
        SHARE_WINDOW_YEARS,
    )
    sbc_v, cfo_v = _extract_ttm_field(gate_fcf, "sbc"), _extract_ttm_field(gate_fcf, "cfo")
    sbc_r = safe_div(sbc_v, cfo_v) if cfo_v is not None and cfo_v > 0 else None
    return [
        _prompt(
            "share_count",
            "Diluted share count trend (5 years)",
            "n/a" if sh_g is None else ("investigate" if sh_g > FLAG_SHARE_GROWTH else "ok"),
            f"{fmt_pct(sh_g)}/yr" if sh_g is not None else "n/a",
            "Rising share count dilutes owners (Section 14).",
        ),
        _prompt(
            "sbc",
            "Stock-based compensation / operating cash flow",
            "n/a" if sbc_r is None else ("investigate" if sbc_r > FLAG_SBC_TO_CFO else "ok"),
            fmt_pct(sbc_r),
            "SBC is a real economic cost deducted from owner cash flow (Section 14).",
        ),
    ]


def _goodwill_and_capex_prompts(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    """Build goodwill / assets and 3-year capex / CFO intensity prompts."""
    gw = safe_div(rows[0].get("goodwill"), rows[0].get("total_assets"))
    out = [
        _prompt(
            "goodwill",
            "Goodwill / total assets",
            "n/a" if gw is None else ("investigate" if gw > FLAG_GOODWILL_TO_ASSETS else "ok"),
            fmt_pct(gw),
            "Elevated goodwill indicates acquisition impairment risk (Section 14).",
        )
    ]
    caps = [
        r_cap
        for r in rows[:TREND_WINDOW_YEARS]
        if is_number(r.get("operating_cashflow"))
        and float(r["operating_cashflow"]) > 0
        and (r_cap := safe_div(r.get("capex"), r.get("operating_cashflow"))) is not None
    ]
    if caps:
        avg_cap = statistics.mean(caps)
        out.append(
            _prompt(
                "capex_intensity",
                "Capital spending / CFO (3-year average)",
                "investigate" if avg_cap > FLAG_CAPEX_TO_CFO else "ok",
                fmt_pct(avg_cap),
                "Heavy recurring capex limits owner earnings (Section 14).",
            )
        )
    return out


def _accruals_and_wc_prompts(
    latest: Mapping[str, Any], s3: Mapping[str, Any]
) -> list[dict[str, str]]:
    """Build 3-year accruals, receivables, and inventory divergence red flags."""
    ni_g, _ = cagr(s3.get("net_income"), latest.get("net_income"), TREND_WINDOW_YEARS)
    cfo_g, _ = cagr(
        s3.get("operating_cashflow"), latest.get("operating_cashflow"), TREND_WINDOW_YEARS
    )
    acc_gap = (ni_g - cfo_g) if ni_g is not None and cfo_g is not None else None
    out = [
        _prompt(
            "accruals",
            "Earnings vs CFO growth (3 years)",
            "n/a" if acc_gap is None else ("investigate" if acc_gap > FLAG_GROWTH_GAP else "ok"),
            f"NI {fmt_pct(ni_g)} vs CFO {fmt_pct(cfo_g)}",
            "Earnings outpacing cash flow signals rising accruals (Section 14).",
        )
    ]
    rev_g, _ = cagr(s3.get("revenue"), latest.get("revenue"), TREND_WINDOW_YEARS)
    for key, label in (("receivables", "Receivables"), ("inventory", "Inventory")):
        k_g, _ = cagr(s3.get(key), latest.get(key), TREND_WINDOW_YEARS)
        gap = (k_g - rev_g) if k_g is not None and rev_g is not None else None
        out.append(
            _prompt(
                key,
                f"{label} vs sales growth (3 years)",
                "n/a" if gap is None else ("investigate" if gap > FLAG_GROWTH_GAP else "ok"),
                f"{label} {fmt_pct(k_g)} vs sales {fmt_pct(rev_g)}",
                f"{label} outgrowing sales is a working-capital red flag (Section 14).",
            )
        )
    return out


def _debt_funded_payout_prompt(
    rows: Sequence[Mapping[str, Any]], s3: Mapping[str, Any]
) -> dict[str, str]:
    """Flag 3-year buybacks + dividends exceeding FCF while total debt rises >5%."""
    dist = sum(
        (float(r["dividends_paid"]) if is_number(r.get("dividends_paid")) else 0.0)
        + (float(r["buybacks"]) if is_number(r.get("buybacks")) else 0.0)
        for r in rows[:TREND_WINDOW_YEARS]
    )
    fcf_sum = sum(
        float(r["free_cashflow"])
        for r in rows[:TREND_WINDOW_YEARS]
        if is_number(r.get("free_cashflow"))
    )
    d_now, d_then = rows[0].get("total_debt"), s3.get("total_debt")
    rising = (
        is_number(d_now) and is_number(d_then) and float(d_now) > float(d_then) * DEBT_RISE_FACTOR
    )
    return _prompt(
        "debt_funded_distributions",
        "Rising debt funding buybacks/dividends (3y)",
        "investigate" if (dist > fcf_sum and rising) else "ok",
        f"payouts {fmt_money(dist)} vs FCF {fmt_money(fcf_sum)}",
        "Distributions exceeding FCF while total debt increases (Section 14).",
    )


def _profitability_prompts(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    """Build consecutive profitability streak and 10-year operating margin stability prompts."""
    streak = 0
    for row in rows:
        if is_number(row.get("net_income")) and float(row["net_income"]) > 0:
            streak += 1
        else:
            break
    out = [
        _prompt(
            "profit_streak",
            "Consecutive profitable years",
            "ok" if streak >= min(len(rows), PROFIT_WINDOW_YEARS) else "investigate",
            f"{streak} of {len(rows)}",
            "Explain any loss years in the 10-year record (Section 7.2).",
        )
    ]
    margins = [
        m
        for r in rows[:PROFIT_WINDOW_YEARS]
        if (m := safe_div(r.get("operating_income", r.get("ebit")), r.get("revenue"))) is not None
    ]
    if len(margins) >= MIN_MARGIN_YEARS:
        med = statistics.median(margins)
        out.append(
            _prompt(
                "margins",
                "Operating margin vs 10-year median",
                "investigate" if margins[0] < med - MARGIN_DROP_THRESHOLD else "ok",
                f"{fmt_pct(margins[0])} vs {fmt_pct(med)}",
                "Stable or expanding margins corroborate a durable moat (Section 5).",
            )
        )
    return out


def research_prompts(
    rows: Sequence[Mapping[str, Any]],
    ttm: Mapping[str, Any],
    gate_debt: Mapping[str, Any] | None,
    gate_fcf: Mapping[str, Any] | None,
) -> list[dict[str, str]]:
    """Evaluate non-binding Section 7.1, 7.2, and 14 screening prompts and red flags."""
    if not rows:
        return []
    by_year = {int(r["fiscal_year"]): r for r in rows}
    s3 = by_year.get(int(rows[0]["fiscal_year"]) - TREND_WINDOW_YEARS)
    three_yr = (
        [*_accruals_and_wc_prompts(rows[0], s3), _debt_funded_payout_prompt(rows, s3)]
        if s3 is not None
        else []
    )
    return [
        _town_debt_prompt(rows, gate_debt),
        _interest_coverage_prompt(rows[0], ttm),
        *_roe_prompt(rows),
        *_dilution_and_sbc_prompts(rows[0], by_year, gate_fcf),
        *_goodwill_and_capex_prompts(rows),
        *three_yr,
        *_profitability_prompts(rows),
    ]
