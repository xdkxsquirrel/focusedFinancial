"""Phil Town Rule #1 Sticker Price cross-check and valuation finalization helpers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from focused_financial.engine.config import TOWN_GROWTH_CAP
from focused_financial.engine.dcf import (
    fy_end_pes,
    payback_years,
    policy_price,
    representative_high_pe,
    reverse_dcf_growth,
    town_sticker,
)
from focused_financial.engine.market import MarketSnapshot
from focused_financial.engine.util import is_number, safe_div

# Regulated sectors where GAAP EPS and book-equity growth are a poor fit for Town Sticker Price.
TOWN_EXCLUDED_KINDS: frozenset[str] = frozenset({"reit", "reit_mortgage", "bank"})
# Default fallback rates used when manual scenario dicts omit terminal growth or discount rate.
FALLBACK_TG: float = 0.025
FALLBACK_RATE: float = 0.10
# Phil Town Rule #1 future P/E heuristic: 2 * growth_percent (e.g. 12% growth -> 24x P/E).
TOWN_RULE_PE_MULT: float = 200.0
PERCENT_DIVISOR: float = 100.0


def pct_input(raw: object) -> float | None:
    """Parse a user-entered percentage number (e.g. 12 -> 0.12), returning None if invalid."""
    if raw in (None, "") or isinstance(raw, bool):
        return None
    try:
        parsed = float(str(raw))
    except ValueError:
        return None
    return parsed / PERCENT_DIVISOR if is_number(parsed) else None


def market_field(
    market: MarketSnapshot | Mapping[str, Any] | None, attr: str, alt_key: str = ""
) -> Any:
    """Read a field from either a MarketSnapshot dataclass or a plain mapping."""
    if market is None:
        return None
    if isinstance(market, MarketSnapshot):
        return getattr(market, attr, None)
    val = market.get(attr)
    return val if val is not None or not alt_key else market.get(alt_key)


def big5_cagr(
    by_key: Mapping[str, Mapping[str, Any]], keys: Sequence[str], years: int
) -> float | None:
    """Look up a Big Five CAGR value for the first matching row key and span."""
    for key in keys:
        row = by_key.get(key)
        if not row:
            continue
        cell = next((c for c in (row.get("cells") or ()) if c.get("years") == years), None)
        if cell is not None and is_number(cell.get("value")):
            return float(cell["value"])
    return None


def _resolve_town_growth(
    eq_g: float | None, analyst: float | None, override: float | None, notes: list[str]
) -> float | None:
    """Choose manual Town growth override or the lower of equity and analyst growth."""
    if override is not None:
        notes.append("Growth entered manually.")
        return override
    pool = [float(x) for x in (eq_g, analyst) if is_number(x)]
    if analyst is None:
        notes.append("No analyst growth estimate entered; historical equity growth alone is used.")
    return min(pool) if pool else None


def _resolve_town_pe(
    growth: float, high_pe: float | None, pe_override: object, notes: list[str]
) -> float:
    """Resolve future P/E from manual override or min(2 * growth%, 80th-pct historical P/E)."""
    if pe_override not in (None, "") and not isinstance(pe_override, bool):
        try:
            parsed = float(str(pe_override))
            if is_number(parsed) and parsed > 0.0:
                return parsed
        except ValueError:
            pass
    rule_pe = TOWN_RULE_PE_MULT * growth
    if is_number(high_pe):
        return min(rule_pe, float(high_pe))
    notes.append("Historical P/E unavailable; 2 * growth% used.")
    return rule_pe


def _equity_growth_pair(by_key: Mapping[str, Mapping[str, Any]]) -> tuple[float | None, int]:
    """Return 10-year book-equity CAGR if present, else 5-year CAGR and span."""
    g10 = big5_cagr(by_key, ("equity", "total_equity"), 10)
    if g10 is not None:
        return g10, 10
    return big5_cagr(by_key, ("equity", "total_equity"), 5), 5


def build_town_check(
    annual: Sequence[Mapping[str, Any]],
    by_key: Mapping[str, Mapping[str, Any]],
    inputs: Mapping[str, Any],
    kind_str: str,
) -> dict[str, Any]:
    """Build Phil Town Rule #1 Sticker Price cross-check dict (Section 8.1)."""
    eps0 = safe_div(inputs.get("net_income"), inputs.get("shares"))
    eq_g, eq_span = _equity_growth_pair(by_key)
    manual: Mapping[str, Any] = inputs.get("manual") or {}
    analyst = pct_input(manual.get("analyst_growth"))
    override_g = pct_input(manual.get("town_growth"))
    town_notes: list[str] = []
    town: dict[str, Any] = {
        "eps0": eps0,
        "equity_growth": eq_g,
        "equity_span": eq_span,
        "analyst_growth": analyst,
        "notes": town_notes,
        "applicable": False,
    }
    if kind_str in TOWN_EXCLUDED_KINDS:
        town_notes.append("Not used for REITs and banks: GAAP EPS/book equity is a poor fit.")
        return town
    if kind_str == "insurer":
        town_notes.append("Insurer: GAAP EPS and book equity need adaptation (Section 7.6).")
    tg_val = _resolve_town_growth(eq_g, analyst, override_g, town_notes)
    monthly = market_field(inputs.get("market"), "monthly_prices", "monthly") or ()
    pes = fy_end_pes(annual, monthly)
    high_pe = representative_high_pe(pes)
    town["historical_high_pe"], town["historical_pe_count"] = high_pe, len(pes)
    if is_number(tg_val) and is_number(eps0) and float(eps0) > 0.0 and float(tg_val) > 0.0:
        capped_g = min(float(tg_val), TOWN_GROWTH_CAP)
        fpe = _resolve_town_pe(capped_g, high_pe, manual.get("town_pe"), town_notes)
        town.update(town_sticker(float(eps0), capped_g, fpe))
        town["applicable"] = True
    else:
        town_notes.append("Not applicable: requires positive EPS and positive equity growth.")
    return town


def finalize_valuation(
    payload: dict[str, Any],
    scenarios: Mapping[str, Mapping[str, Any]],
    price: float | None,
    town: dict[str, Any],
) -> dict[str, Any]:
    """Attach Payback Time, Reverse DCF growth, cent-floored MOS buy limit, and discount."""
    b_in = scenarios.get("base") or {}
    cf0 = b_in.get("cf0")
    raw_g1, raw_g2 = b_in.get("g1"), b_in.get("g2")
    raw_tg, raw_rate = b_in.get("tg"), b_in.get("rate")
    g1 = float(raw_g1) if is_number(raw_g1) else 0.0
    g2 = float(raw_g2) if is_number(raw_g2) else 0.0
    tg = float(raw_tg) if is_number(raw_tg) else FALLBACK_TG
    rate = float(raw_rate) if is_number(raw_rate) else FALLBACK_RATE
    if is_number(price) and is_number(cf0):
        px, cf0_f = float(price), float(cf0)
        pb = payback_years(px, cf0_f, g1, g2) if payload["model"] != "ddm" else None
        rev_g = reverse_dcf_growth(px, cf0_f, tg, rate)
    else:
        pb, rev_g = None, None
    payload["payback_years"] = pb
    if town.get("applicable") and pb is not None:
        town["payback_years"] = pb
    payload["reverse_dcf_growth"] = rev_g
    mos, basis = policy_price(
        str(payload["policy"]), payload.get("base_value"), town if town.get("applicable") else None
    )
    payload["mos_price"], payload["mos_basis"] = mos, basis
    base_v = payload.get("base_value")
    payload["discount_to_base"] = (
        1.0 - float(price) / float(base_v)
        if is_number(price) and is_number(base_v) and float(base_v) > 0.0
        else None
    )
    return payload
