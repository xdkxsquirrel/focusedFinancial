"""10-year FCFE DCF, DDM, Town cross-checks, Reverse DCF, and MOS policy pricing."""

from __future__ import annotations

import math
import statistics
from collections.abc import Mapping, Sequence
from typing import Any

from focused_financial.engine.config import (
    ASSUMPTIONS_AS_OF,
    BEAR_CF_HAIRCUT,
    BEAR_GROWTH_DELTA,
    BEAR_RATE_DELTA,
    BEAR_TERMINAL_GROWTH,
    BULL_GROWTH_DELTA,
    BULL_RATE_DELTA,
    BULL_TERMINAL_GROWTH,
    DCF_GROWTH_CAP,
    DCF_GROWTH_FLOOR,
    DDM_GROWTH_CAP,
    DDM_MIN_RATE,
    DEFAULT_BETA,
    DEFAULT_EQUITY_RISK_PREMIUM,
    DEFAULT_GROWTH_NO_HISTORY,
    DEFAULT_MIN_COST_OF_EQUITY,
    DEFAULT_MOS_POLICY,
    DEFAULT_RISK_FREE_RATE,
    DEFAULT_TERMINAL_GROWTH,
    MOS_POLICIES,
    TOWN_MARR,
    TOWN_MOS,
    TOWN_YEARS,
)
from focused_financial.engine.errors import ValuationError
from focused_financial.engine.util import clamp, floor_cents, is_number, safe_div

EXPLICIT_YEARS: int = 10  # Standard 10-year explicit shareholder cash-flow horizon.
PHASE1_YEARS: int = 5  # Years 1-5 grow at g1; years 6-10 fade to g2.
REVERSE_DCF_LO: float = -0.50  # Lower bisection bound (-50%/yr) for reverse DCF solver.
REVERSE_DCF_HI: float = 1.00  # Upper bisection bound (+100%/yr) for reverse DCF solver.
REVERSE_DCF_ITERS: int = 100  # Bisection iterations yielding machine-precision growth.
DEFAULT_PAYBACK_CAP: int = 30  # Maximum years scanned for Town Payback Time.
MIN_VALID_PE: float = 3.0  # Below 3x usually signals mismatched share bases or anomalies.
MAX_VALID_PE: float = 100.0  # Above 100x reflects depressed-earnings P/E distortions.
MIN_PE_OBSERVATIONS: int = 3  # Require at least 3 fiscal years to estimate high P/E.
PE_PERCENTILE: float = 0.80  # 80th percentile fiscal-year P/E for Town Sticker Price.
MIN_BETA: float = 0.5  # Lower beta clamp avoiding unrealistically low CAPM rates.
MAX_BETA: float = 2.5  # Upper beta clamp limiting extreme single-period volatility noise.
TG_RISK_FREE_BUFFER: float = 0.005  # Keep terminal growth >= 50 bps below risk-free rate.
BULL_MIN_SPREAD: float = 0.03  # Enforce >= 300 bps (k - tg) spread in mechanical bull case.
MAX_PE_HISTORY_YEARS: int = 10  # Cap historical fiscal-year-end P/E lookback at 10 years.


def fcfe_value(cf0: float, g1: float, g2: float, tg: float, rate: float) -> dict[str, Any]:
    """Compute 10-year shareholder cash-flow DCF (or DDM) intrinsic value per share."""
    if not all(is_number(x) for x in (cf0, g1, g2, tg, rate)):
        raise ValuationError("All valuation inputs must be finite numbers.")
    if rate <= tg:
        raise ValuationError("The discount rate must exceed terminal growth.")
    if rate <= -1.0 or g1 <= -1.0 or g2 <= -1.0:
        raise ValuationError("Growth and discount rates must exceed -100%.")
    rows: list[dict[str, float | int]] = []
    cf = float(cf0)
    pv_explicit = 0.0
    for year in range(1, EXPLICIT_YEARS + 1):
        g = g1 if year <= PHASE1_YEARS else g2
        cf *= 1.0 + g
        pv = cf / (1.0 + rate) ** year
        pv_explicit += pv
        rows.append({"year": year, "growth": g, "cash_flow": cf, "pv": pv})
    terminal_value = cf * (1.0 + tg) / (rate - tg)
    pv_terminal = terminal_value / (1.0 + rate) ** EXPLICIT_YEARS
    value = pv_explicit + pv_terminal
    return {
        "value": value,
        "pv_explicit": pv_explicit,
        "pv_terminal": pv_terminal,
        "terminal_value": terminal_value,
        "terminal_share": safe_div(pv_terminal, value) if value > 0 else None,
        "rows": rows,
    }


def reverse_dcf_growth(price: float, cf0: float, tg: float, rate: float) -> float | None:
    """Solve for the constant 10-year growth rate equating FCFE model value to price."""
    if not (is_number(price) and is_number(cf0)) or price <= 0 or cf0 <= 0 or rate <= tg:
        return None
    lo, hi = REVERSE_DCF_LO, REVERSE_DCF_HI
    val_lo = float(fcfe_value(cf0, lo, lo, tg, rate)["value"]) - price
    val_hi = float(fcfe_value(cf0, hi, hi, tg, rate)["value"]) - price
    if val_lo > 0 or val_hi < 0:
        return None
    for _ in range(REVERSE_DCF_ITERS):
        mid = (lo + hi) / 2.0
        if float(fcfe_value(cf0, mid, mid, tg, rate)["value"]) - price > 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2.0


def town_sticker(
    eps0: float,
    growth: float,
    future_pe: float,
    *,
    marr: float = TOWN_MARR,
    years: int = TOWN_YEARS,
) -> dict[str, float]:
    """Compute Phil Town Rule #1 Sticker Price and 50% MOS buy limit rounded down."""
    if not all(is_number(x) for x in (eps0, growth, future_pe, marr)) or years <= 0:
        raise ValuationError("Town Sticker Price inputs must be finite numbers.")
    if eps0 <= 0 or future_pe <= 0 or growth <= -1.0 or marr <= -1.0:
        raise ValuationError("Town Sticker Price requires positive EPS/P/E and valid rates.")
    future_eps = eps0 * (1.0 + growth) ** years
    future_price = future_eps * future_pe
    sticker = future_price / (1.0 + marr) ** years
    mos = floor_cents(sticker * (1.0 - TOWN_MOS))
    assert mos is not None
    return {
        "eps0": eps0,
        "growth": growth,
        "future_pe": future_pe,
        "future_eps": future_eps,
        "future_price": future_price,
        "sticker": sticker,
        "mos_price": mos,
    }


def payback_years(
    price: float,
    fcf_ps0: float,
    g1: float,
    g2: float,
    *,
    cap: int = DEFAULT_PAYBACK_CAP,
) -> int | None:
    """Compute Town Payback Time: undiscounted years of per-share FCF to recoup price."""
    if not (is_number(price) and is_number(fcf_ps0)) or price <= 0 or fcf_ps0 <= 0:
        return None
    total, cf = 0.0, float(fcf_ps0)
    for year in range(1, cap + 1):
        cf *= 1.0 + (g1 if year <= PHASE1_YEARS else g2)
        total += cf
        if total >= price:
            return year
    return None


def representative_high_pe(fy_pes: Sequence[float]) -> float | None:
    """Return 80th percentile of filtered fiscal-year-end P/E ratios ([3x, 100x])."""
    vals = sorted(p for p in fy_pes if is_number(p) and MIN_VALID_PE <= p <= MAX_VALID_PE)
    if len(vals) < MIN_PE_OBSERVATIONS:
        return None
    pos = (len(vals) - 1) * PE_PERCENTILE
    lo, hi = math.floor(pos), math.ceil(pos)
    return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)


def cost_of_equity(
    beta: float | None,
    *,
    risk_free: float = DEFAULT_RISK_FREE_RATE,
    erp: float = DEFAULT_EQUITY_RISK_PREMIUM,
    min_rate: float = DEFAULT_MIN_COST_OF_EQUITY,
) -> tuple[float, str]:
    """Compute CAPM cost of equity with clamped beta and minimum hurdle-rate floor."""
    raw_beta = float(beta) if is_number(beta) and float(beta) > 0 else DEFAULT_BETA
    clamped = clamp(raw_beta, MIN_BETA, MAX_BETA)
    capm = risk_free + clamped * erp
    rate = max(capm, min_rate)
    suffix = f"; floored at {min_rate:.0%}" if capm < min_rate else ""
    note = f"CAPM {risk_free:.1%} + beta {clamped:.2f} * {erp:.1%} = {capm:.2%}{suffix}"
    return rate, note


def _scenario_inputs(cf0: float | None, g1: float, tg: float, rate: float) -> dict[str, Any]:
    """Assemble one scenario's DCF/DDM input dict with faded years 6-10 growth."""
    return {"cf0": cf0, "g1": g1, "g2": (g1 + tg) / 2.0, "tg": tg, "rate": rate}


def default_scenarios(
    cf0: float | None,
    growth_candidates: Sequence[tuple[str, float | None]],
    beta: float | None,
    *,
    model: str = "fcfe",
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Build mechanical Bear/Base/Bull DCF or DDM scenario assumptions and rationale notes."""
    notes: list[str] = []
    cap = DDM_GROWTH_CAP if model == "ddm" else DCF_GROWTH_CAP
    valid = [(name, float(g)) for name, g in growth_candidates if is_number(g)]
    if valid:
        low_name, low_g = min(valid, key=lambda pair: pair[1])
        g1 = clamp(low_g, DCF_GROWTH_FLOOR, cap)
        names = ", ".join(name for name, _ in valid)
        notes.append(f"Base g1 = lower of {names} ({low_g:.1%}, {low_name}), capped at {cap:.0%}.")
    else:
        g1 = min(DEFAULT_GROWTH_NO_HISTORY, cap)
        notes.append(f"No reliable growth history; illustrative {g1:.0%} used for years 1-5.")
    rate, rate_note = cost_of_equity(beta)
    if model == "ddm" and rate < DDM_MIN_RATE:
        rate = DDM_MIN_RATE
        rate_note += f"; raised to {DDM_MIN_RATE:.0%} for leveraged dividend model"
    notes.append(f"Cost of equity: {rate_note} (assumptions dated {ASSUMPTIONS_AS_OF}).")
    tg = min(DEFAULT_TERMINAL_GROWTH, DEFAULT_RISK_FREE_RATE - TG_RISK_FREE_BUFFER)
    bear_cf0 = float(cf0) * (1.0 - BEAR_CF_HAIRCUT) if is_number(cf0) else None
    bear_g1, bear_tg = max(g1 + BEAR_GROWTH_DELTA, DCF_GROWTH_FLOOR), min(BEAR_TERMINAL_GROWTH, tg)
    bull_g1 = min(g1 + BULL_GROWTH_DELTA, cap)
    bull_tg = min(BULL_TERMINAL_GROWTH, DEFAULT_RISK_FREE_RATE - TG_RISK_FREE_BUFFER)
    scenarios = {
        "bear": _scenario_inputs(bear_cf0, bear_g1, bear_tg, rate + BEAR_RATE_DELTA),
        "base": _scenario_inputs(cf0, g1, tg, rate),
        "bull": _scenario_inputs(
            cf0, bull_g1, bull_tg, max(rate + BULL_RATE_DELTA, bull_tg + BULL_MIN_SPREAD)
        ),
    }
    return scenarios, notes


def evaluate_scenarios(
    scenarios: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Evaluate Bear, Base, and Bull scenario dictionaries into per-scenario value payloads."""
    out: dict[str, dict[str, Any]] = {}
    for name in ("bear", "base", "bull"):
        scen = scenarios.get(name) or {}
        entry: dict[str, Any] = {"inputs": dict(scen)}
        try:
            cf0 = scen.get("cf0")
            if not is_number(cf0):
                raise ValuationError("Starting cash flow per share is unavailable.")
            if float(cf0) <= 0.0:
                raise ValuationError(
                    "Starting shareholder cash flow is non-positive; DCF is not meaningful."
                )
            entry.update(fcfe_value(float(cf0), scen["g1"], scen["g2"], scen["tg"], scen["rate"]))
            warnings: list[str] = []
            if scen["tg"] >= DEFAULT_RISK_FREE_RATE:
                warnings.append("terminal growth is at or above the risk-free rate")
            if scen["g1"] > DCF_GROWTH_CAP:
                warnings.append(f"growth exceeds the {DCF_GROWTH_CAP:.0%} illustrative cap")
            entry["warnings"] = warnings
        except (ValuationError, KeyError, TypeError) as exc:
            entry["error"] = str(exc)
        out[name] = entry
    return out


def policy_price(
    policy_key: str, base_value: float | None, town: Mapping[str, Any] | None
) -> tuple[float | None, str]:
    """Compute cent-floored conditional MOS buy limit for policy_key."""
    policy = MOS_POLICIES.get(policy_key) or MOS_POLICIES[DEFAULT_MOS_POLICY]
    if policy.method == "town":
        sticker = town.get("sticker") if town else None
        mos = town.get("mos_price") if town else None
        if not is_number(sticker) or not is_number(mos):
            return None, "Town Sticker Price unavailable for this company."
        return floor_cents(float(mos)), f"50% of Sticker Price ${float(sticker):.2f}"
    if not is_number(base_value) or float(base_value) <= 0.0:
        return None, "No positive base value."
    base_f = float(base_value)
    return (
        floor_cents(base_f * (1.0 - policy.discount)),
        f"base value ${base_f:.2f} * (1 - {policy.discount:.0%}), rounded down",
    )


def fy_end_pes(
    annual_rows: Sequence[Mapping[str, Any]], monthly_prices: Sequence[tuple[str, float]]
) -> list[float]:
    """Compute fiscal-year-end P/E ratios matching period_end months against monthly closes."""
    if not monthly_prices:
        return []
    by_month = {dt[:7]: px for dt, px in monthly_prices}
    pes: list[float] = []
    for row in annual_rows[:MAX_PE_HISTORY_YEARS]:
        eps = row.get("eps_diluted")
        price = by_month.get(str(row.get("period_end") or "")[:7])
        if is_number(eps) and float(eps) > 0 and is_number(price):
            pes.append(float(price) / float(eps))
    return pes


def median_or_none(values: Sequence[float | None]) -> float | None:
    """Return median of finite numbers in values, or None when empty."""
    clean = [float(v) for v in values if is_number(v)]
    return statistics.median(clean) if clean else None
