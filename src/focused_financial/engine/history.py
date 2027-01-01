"""Split-adjusted multi-year annual financial history and TTM summary extraction."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from focused_financial.engine.cashflow_models import (
    CAPEX_AGGREGATE,
    CAPEX_CONCEPTS,
    CFO_CONCEPTS,
    roll_ttm,
)
from focused_financial.engine.debt import xbrl_debt_at
from focused_financial.engine.history_concepts import (
    ANNUAL_FLOW_SPEC,
    ANNUAL_INSTANT_SPEC,
    CASH_CONCEPTS,
    COVER_SHARES_CONCEPTS,
    DILUTED_SHARES_CONCEPTS,
    DPS_CONCEPTS,
    NET_INCOME_CONCEPTS,
    REVENUE_CONCEPTS,
    TTM_METRICS_SPEC,
    detect_splits,
    split_factor,
)
from focused_financial.engine.util import is_number, safe_div
from focused_financial.engine.xbrl import DATE_TOLERANCE_DAYS, CompanyFacts, Fact, TTMWindow

FY_MIN_GAP_DAYS: int = 300  # Drop transition periods within ~10 months of a newer fiscal year.
MAX_SHARE_PERIOD_DAYS: int = 380  # Upper duration bound (days) for weighted-average share counts.
QUARTER_MIN_DAYS: int = 80  # Lower bound (days) for single-quarter declared DPS run-rate.
QUARTER_MAX_DAYS: int = 100  # Upper bound (days) for single-quarter declared DPS run-rate.
QUARTERS_PER_YEAR: float = 4.0  # Annualization multiplier for latest declared quarterly DPS.

_SPLIT_DIRECTION: dict[str, int] = {"eps_diluted": -1, "dps": -1, "diluted_shares": 1}


def _annual_capex(facts: CompanyFacts) -> dict[date, float]:
    """Compute annual total cash capital spending per fiscal year end."""
    parts = {concept: facts.annual([concept]) for concept in CAPEX_CONCEPTS}
    agg = facts.annual([CAPEX_AGGREGATE])
    ends: set[date] = set(agg)
    for mapping in parts.values():
        ends |= set(mapping)
    out: dict[date, float] = {}
    for end_dt in ends:
        summed = sum(max(m[end_dt].value, 0.0) for m in parts.values() if end_dt in m)
        agg_val = max(agg[end_dt].value, 0.0) if end_dt in agg else 0.0
        out[end_dt] = max(summed, agg_val)
    return out


def _near_fact_val(
    mapping: Mapping[date, Fact],
    end_dt: date,
    splits: Sequence[tuple[str, float]],
    direction: int = 0,
) -> float | None:
    """Return split-adjusted value of the fact within DATE_TOLERANCE_DAYS of end_dt."""
    for dt, fact in mapping.items():
        if abs((dt - end_dt).days) <= DATE_TOLERANCE_DAYS:
            if direction and splits:
                factor = split_factor(splits, fact.filed)
                return fact.value * factor if direction > 0 else fact.value / factor
            return fact.value
    return None


def _near_float(mapping: Mapping[date, float], end_dt: date) -> float | None:
    """Return float value keyed within DATE_TOLERANCE_DAYS of end_dt."""
    for dt, val in mapping.items():
        if abs((dt - end_dt).days) <= DATE_TOLERANCE_DAYS:
            return val
    return None


def _compute_ebit(row: Mapping[str, Any]) -> tuple[float | None, str | None]:
    """Derive EBIT from operating income or pretax income + abs(interest expense)."""
    op_inc, pretax, interest = (
        row["operating_income"],
        row["pretax_income"],
        row["interest_expense"],
    )
    if is_number(op_inc):
        return float(op_inc), "operating income"
    if is_number(pretax):
        add_int = abs(float(interest)) if is_number(interest) else 0.0
        return float(pretax) + add_int, "pretax income + interest expense"
    return None, None


def _enrich_annual_row(row: dict[str, Any], facts: CompanyFacts, end_dt: date) -> dict[str, Any]:
    """Populate derived EBIT, debt, FCF, DPS, BVPS, and ROE metrics on one annual row."""
    row["ebit"], row["ebit_source"] = _compute_ebit(row)
    shares, eq, cfo, capex = (
        row["diluted_shares"],
        row["equity"],
        row["operating_cashflow"],
        row["capex"],
    )
    if (
        not is_number(row["dps"])
        and is_number(row["dividends_paid"])
        and is_number(shares)
        and shares > 0
    ):
        row["dps"] = float(row["dividends_paid"]) / float(shares)
    debt = xbrl_debt_at(facts, end_dt)
    row["total_debt"], row["long_term_debt"] = debt.total, debt.long_term
    fcf = (float(cfo) - float(capex)) if is_number(cfo) and is_number(capex) else None
    row["free_cashflow"] = fcf
    row["fcf_after_sbc"] = (
        (fcf - float(row["sbc"])) if fcf is not None and is_number(row["sbc"]) else None
    )
    row["roe"] = safe_div(row["net_income"], eq) if is_number(eq) and float(eq) > 0 else None
    row["debt_to_fcf"] = safe_div(debt.total, fcf) if fcf is not None and fcf > 0 else None
    row["bvps"] = safe_div(eq, shares)
    row["fcf_per_share"] = safe_div(fcf, shares)
    return row


def annual_history(facts: CompanyFacts, max_years: int = 11) -> list[dict[str, Any]]:
    """Build newest-first multi-year annual financial history adjusted for stock splits."""
    anchor = (
        facts.annual(CFO_CONCEPTS)
        or facts.annual(NET_INCOME_CONCEPTS)
        or facts.annual(REVENUE_CONCEPTS)
    )
    kept: list[date] = []
    for end_dt in sorted(anchor, reverse=True):
        if all(abs((end_dt - prev).days) > FY_MIN_GAP_DAYS for prev in kept):
            kept.append(end_dt)
    flows = {k: facts.annual(concepts, unit=u) for k, concepts, u in ANNUAL_FLOW_SPEC}
    instants = {k: facts.instants(concepts) for k, concepts in ANNUAL_INSTANT_SPEC}
    capex_map, splits = _annual_capex(facts), detect_splits(facts)
    rows: list[dict[str, Any]] = []
    for end_dt in kept[:max_years]:
        row: dict[str, Any] = {
            "fiscal_year": facts.fiscal_year_label(end_dt),
            "period_end": end_dt.isoformat(),
        }
        for key, mapping in flows.items():
            row[key] = _near_fact_val(mapping, end_dt, splits, _SPLIT_DIRECTION.get(key, 0))
        for key, mapping in instants.items():
            row[key] = _near_fact_val(mapping, end_dt, splits)
        row["capex"] = _near_float(capex_map, end_dt)
        rows.append(_enrich_annual_row(row, facts, end_dt))
    return rows


def _window_flow_pair(
    facts: CompanyFacts, concept: str, win: TTMWindow, unit: str
) -> tuple[float | None, float | None, float | None]:
    """Read (fy, ytd, prior_ytd) float pieces for one concept aligned to win."""
    fy_f = facts.flow_at([concept], win.fy_start, win.fy_end, unit=unit) if win.fy_start else None
    if fy_f is None:
        fy_f = next(
            (
                f
                for dt, f in facts.annual([concept], unit=unit).items()
                if abs((dt - win.fy_end).days) <= DATE_TOLERANCE_DAYS
            ),
            None,
        )
    ytd_f = (
        facts.flow_at([concept], win.ytd_start, win.ytd_end, unit=unit)
        if not win.is_fy_only and win.ytd_start and win.ytd_end
        else None
    )
    pr_f = (
        facts.flow_at([concept], win.prior_start, win.prior_end, unit=unit)
        if not win.is_fy_only and win.prior_start and win.prior_end
        else None
    )
    return (
        fy_f.value if fy_f else None,
        ytd_f.value if ytd_f else None,
        pr_f.value if pr_f else None,
    )


def _populate_ttm_flows(facts: CompanyFacts, out: dict[str, Any]) -> None:
    """Populate TTM flow metrics and YTD momentum onto out using the anchor window."""
    anchor = (
        facts.ttm(CFO_CONCEPTS) or facts.ttm(NET_INCOME_CONCEPTS) or facts.ttm(REVENUE_CONCEPTS)
    )
    if anchor is None:
        return
    win = anchor.window
    for key, concepts, unit, conservative in TTM_METRICS_SPEC:
        for concept in concepts:
            fy_v, ytd_v, pr_v = _window_flow_pair(facts, concept, win, unit)
            ttm_v, _ = roll_ttm(
                fy_v, ytd_v, pr_v, has_tenq=not win.is_fy_only, conservative=conservative
            )
            if ttm_v is not None:
                out[key] = ttm_v
                if (
                    key in {"revenue", "operating_income"}
                    and ytd_v is not None
                    and pr_v is not None
                ):
                    out[f"{key}_ytd"], out[f"{key}_prior_ytd"] = ytd_v, pr_v
                break
    out["window"] = win


def _latest_diluted_shares(facts: CompanyFacts) -> Fact | None:
    """Return latest weighted-average diluted share fact, preferring the newest quarter."""
    for concept in DILUTED_SHARES_CONCEPTS:
        candidates = [
            f
            for f in facts.facts([concept], unit="shares")
            if f.duration_days is not None and f.duration_days <= MAX_SHARE_PERIOD_DAYS
        ]
        if candidates:
            return max(candidates, key=lambda f: (f.end, -(f.duration_days or 0), f.filed))
    return None


def _latest_quarterly_dps(facts: CompanyFacts) -> Fact | None:
    """Return the most recent single-quarter declared DPS fact, or None."""
    quarterly = [
        f
        for f in facts.facts(DPS_CONCEPTS, unit="USD/shares")
        if f.duration_days is not None and QUARTER_MIN_DAYS <= f.duration_days <= QUARTER_MAX_DAYS
    ]
    return max(quarterly, key=lambda f: (f.end, f.filed), default=None)


def ttm_items(facts: CompanyFacts) -> dict[str, Any]:
    """Extract TTM income/cash items, latest diluted/cover shares, cash, and run-rate DPS."""
    out: dict[str, Any] = {}
    _populate_ttm_flows(facts, out)
    shares = _latest_diluted_shares(facts)
    if shares is not None:
        out["diluted_shares"], out["diluted_shares_end"] = shares.value, shares.end.isoformat()
    cover = facts.latest_instant(COVER_SHARES_CONCEPTS, unit="shares")
    if cover is not None:
        out["cover_shares"], out["cover_shares_date"] = cover.value, cover.end.isoformat()
    cash = facts.latest_instant(CASH_CONCEPTS)
    if cash is not None:
        out["cash"] = cash.value
    dps_q = _latest_quarterly_dps(facts)
    if dps_q is not None:
        out["dividend_annualized"] = dps_q.value * QUARTERS_PER_YEAR
        out["dividend_quarter_end"] = dps_q.end.isoformat()
    return out


__all__ = ["annual_history", "detect_splits", "ttm_items"]
