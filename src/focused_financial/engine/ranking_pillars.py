"""Core interpolation and Quality, Strength, and Owner scoring pillars."""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from focused_financial.engine.util import cagr, fmt_pct, fmt_ratio, is_number, safe_div

MISSING_SCORE: float = 0.3  # Section 7.7: missing data carries an uncertainty cost, never 0.5.
FINANCIAL_KINDS: frozenset[str] = frozenset({"bank", "insurer", "financial"})  # Use ROE, not ROIC.
REPLACEMENT_GATE_KINDS: frozenset[str] = frozenset({"reit", "reit_mortgage", "bank"})
REPLACEMENT_PASS_SCORE: float = 0.6  # Credit for REIT/Bank replacement-gate PASS vs Debt/FCF.
RETURN_BENCHMARK: float = 0.10  # Section 7.1 benchmark minimum annual ROIC / ROE level (10%).
MARGIN_DROP_PENALTY_GAP: float = 0.05  # Latest margin >5pp below median halves stability score.
MIN_RETURN_YEARS: int = 3  # Minimum annual observations for ROIC/ROE level and consistency.
MIN_MARGIN_YEARS: int = 4  # Minimum operating-margin years for stability scoring.
MIN_CAPEX_YEARS: int = 2  # Minimum Capex/CFO years for capital-lightness scoring.
NORM_FCF_YEARS: int = 3  # 3-year window for Town normalized FCF and FCF/Net Income conversion.
PROFIT_STREAK_TARGET: float = 10.0  # Full credit at 10 consecutive profitable fiscal years.
SHARE_CAGR_YEARS: int = 5  # 5-year diluted share count dilution/buyback window.


@dataclass(frozen=True)
class ComponentSpec:
    """Immutable metadata describing one weighted scoring component."""

    pillar: str
    cid: str
    label: str
    weight: float
    basis: str


def interp(x: float | None, points: Sequence[tuple[float, float]]) -> float | None:
    """Map x piecewise-linearly through (x, score) anchors, clamped at both ends."""
    if not is_number(x) or not points:
        return None
    val = float(x)
    if val <= points[0][0]:
        return float(points[0][1])
    for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):
        if val <= x1:
            if x1 == x0:
                return float(y1)
            return float(y0 + (y1 - y0) * (val - x0) / (x1 - x0))
    return float(points[-1][1])


def build_component(
    spec: ComponentSpec, score: float | None, value: str, note: str = ""
) -> dict[str, Any]:
    """Construct one scored pillar component, applying MISSING_SCORE when score is None."""
    missing = score is None
    clamped = MISSING_SCORE if score is None else max(0.0, min(1.0, float(score)))
    return {
        "pillar": spec.pillar,
        "id": spec.cid,
        "label": spec.label,
        "weight": spec.weight,
        "score": round(clamped, 3),
        "points": round(spec.weight * clamped, 2),
        "value": value,
        "basis": spec.basis,
        "missing": missing,
        "note": note or ("not available: scored as uncertainty" if missing else ""),
    }


def _positive_ratios(rows: Sequence[Mapping[str, Any]], num_key: str, den_key: str) -> list[float]:
    """Extract num/den ratios across rows where denominator is strictly positive."""
    out: list[float] = []
    for row in rows:
        den = row.get(den_key)
        if is_number(den) and float(den) > 0.0:
            ratio = safe_div(row.get(num_key), den)
            if ratio is not None:
                out.append(ratio)
    return out


def _extract_ttm_metric(container: Mapping[str, Any] | None, key: str) -> float | None:
    """Read a TTM figure whether stored as a float or nested {'ttm': float} dict."""
    if not container:
        return None
    raw = container.get(key)
    if isinstance(raw, Mapping):
        raw = raw.get("ttm")
    return float(raw) if is_number(raw) else None


def _return_components(result: Mapping[str, Any], kind: str) -> list[dict[str, Any]]:
    """Score 10-year median ROIC (or ROE for financials) and >=10% consistency (20 pts)."""
    annual = result.get("annual") or []
    is_fin = kind in FINANCIAL_KINDS
    if is_fin:
        vals = [float(a["roe"]) for a in annual[:10] if is_number(a.get("roe"))]
        anchors = ((0.06, 0.0), (0.10, 0.5), (0.15, 1.0))
        lvl_spec = ComponentSpec("quality", "return_level", "ROE median (financial)", 12, "Sec 7.2")
        con_spec = ComponentSpec("quality", "return_consistency", "Years ROE >= 10%", 8, "Sec 7.1")
    else:
        vals = [
            float(x["roic"]) for x in (result.get("roic") or [])[:10] if is_number(x.get("roic"))
        ]
        anchors = ((0.05, 0.0), (0.10, 0.5), (0.25, 1.0))
        lvl_spec = ComponentSpec("quality", "return_level", "ROIC median (10y)", 12, "Sec 7.1")
        con_spec = ComponentSpec("quality", "return_consistency", "Years ROIC >= 10%", 8, "Sec 5")
    level = statistics.median(vals) if len(vals) >= MIN_RETURN_YEARS else None
    passing = sum(v >= RETURN_BENCHMARK for v in vals)
    share = (passing / len(vals)) if len(vals) >= MIN_RETURN_YEARS else None
    count_str = f"{passing} of {len(vals)}" if vals else "n/a"
    return [
        build_component(lvl_spec, interp(level, anchors), fmt_pct(level)),
        build_component(con_spec, share, count_str),
    ]


def _margin_stability_component(annual: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Score 10-year operating margin stability and penalize steep recent drops (5 pts)."""
    margins = _positive_ratios(annual[:10], "ebit", "revenue")
    spec = ComponentSpec("quality", "margin_stability", "Operating margin stability", 5, "Sec 5")
    if len(margins) < MIN_MARGIN_YEARS:
        return build_component(spec, None, "n/a")
    mean = statistics.mean(margins)
    if mean <= 0.0:
        return build_component(spec, 0.0, f"average {fmt_pct(mean)}")
    cv = statistics.pstdev(margins) / mean
    stability = interp(cv, ((0.10, 1.0), (0.60, 0.0)))
    if stability is not None and margins[0] < statistics.median(margins) - MARGIN_DROP_PENALTY_GAP:
        # Halve stability credit when latest operating margin sits >5pp below its 10y median.
        stability *= 0.5
    return build_component(spec, stability, f"latest {fmt_pct(margins[0])}, variation {cv:.2f}")


def _capital_light_component(annual: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Score 3-year capital intensity capex / operating cash flow (5 pts)."""
    ratios = _positive_ratios(annual[:3], "capex", "operating_cashflow")
    intensity = statistics.mean(ratios) if len(ratios) >= MIN_CAPEX_YEARS else None
    spec = ComponentSpec("quality", "capital_light", "Capex / CFO (3y)", 5, "Sec 5, 14")
    return build_component(spec, interp(intensity, ((0.15, 1.0), (0.70, 0.0))), fmt_pct(intensity))


def quality_pillar(result: Mapping[str, Any], kind: str) -> list[dict[str, Any]]:
    """Evaluate Business Quality & Moat pillar (30 points total)."""
    annual = result.get("annual") or []
    return [
        *_return_components(result, kind),
        _margin_stability_component(annual),
        _capital_light_component(annual),
    ]


def _debt_fcf_component(fin: Mapping[str, Any], kind: str) -> dict[str, Any]:
    """Score headroom under the 4.0x Debt/FCF gate or REIT/Bank replacement pass (12 pts)."""
    spec = ComponentSpec("strength", "debt_fcf", "Headroom under 4.0x Debt/FCF", 12, "Sec 7.7")
    status = str(fin.get("status") or "")
    if kind in REPLACEMENT_GATE_KINDS:
        score = REPLACEMENT_PASS_SCORE if status == "PASS" else (0.0 if status == "FAIL" else None)
        note = "REIT/bank replacement tests stand in for debt/FCF"
        return build_component(spec, score, f"replacement tests {status.lower() or 'n/a'}", note)
    ratio = fin.get("ratio")
    if is_number(ratio):
        score = interp(float(ratio), ((0.0, 1.0), (4.0, 0.0)))
        return build_component(spec, score, fmt_ratio(ratio))
    if status == "FAIL":
        return build_component(spec, 0.0, "FCF <= 0")
    return build_component(spec, None, "n/a")


def _latest_or_ttm(
    primary: Mapping[str, Any], primary_key: str, annual: Sequence[Mapping[str, Any]], key: str
) -> float | None:
    """Read a numeric figure from primary mapping, falling back to annual[0][key]."""
    val = primary.get(primary_key)
    if not is_number(val) and annual:
        val = annual[0].get(key)
    return float(val) if is_number(val) else None


def _interest_component(
    fin: Mapping[str, Any], ttm: Mapping[str, Any], annual: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Score EBIT / interest coverage (4 pts; full credit when total debt is zero)."""
    spec = ComponentSpec("strength", "interest_coverage", "EBIT / interest", 4, "Sec 7.2")
    debt_total = (fin.get("debt") or {}).get("total")
    if is_number(debt_total) and float(debt_total) == 0.0:
        return build_component(spec, 1.0, "no debt")
    ebit = _latest_or_ttm(ttm, "operating_income", annual, "ebit")
    interest = _latest_or_ttm(ttm, "interest_expense", annual, "interest_expense")
    if interest is not None and interest != 0.0 and ebit is not None:
        cov = ebit / abs(interest)
        sc = interp(cov, ((2.0, 0.0), (8.0, 0.6), (20.0, 1.0)))
        return build_component(spec, sc, fmt_ratio(cov))
    return build_component(spec, None, "n/a")


def _town_debt_component(
    fin: Mapping[str, Any], annual: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Score Town long-term debt / 3-year normalized FCF screen (4 pts)."""
    spec = ComponentSpec("strength", "town_debt", "Town LT debt / normalized FCF", 4, "Sec 7.1")
    ltd = _latest_or_ttm(fin.get("debt") or {}, "long_term", annual, "long_term_debt")
    if ltd == 0.0:
        return build_component(spec, 1.0, "no long-term debt")
    fcfs = [float(a["free_cashflow"]) for a in annual[:3] if is_number(a.get("free_cashflow"))]
    if len(fcfs) == NORM_FCF_YEARS and ltd is not None:
        norm = statistics.mean(fcfs)
        if norm <= 0.0:
            return build_component(spec, 0.0, "normalized FCF <= 0")
        ratio = ltd / norm
        score = interp(ratio, ((0.0, 1.0), (3.0, 0.3), (5.0, 0.0)))
        return build_component(spec, score, fmt_ratio(ratio))
    return build_component(spec, None, "n/a")


def strength_pillar(result: Mapping[str, Any], kind: str) -> list[dict[str, Any]]:
    """Evaluate Financial Strength pillar (20 points total)."""
    fin, annual, ttm = (
        result.get("financial_gate") or {},
        result.get("annual") or [],
        result.get("ttm") or {},
    )
    return [
        _debt_fcf_component(fin, kind),
        _interest_component(fin, ttm, annual),
        _town_debt_component(fin, annual),
    ]


def _fcf_conversion_component(annual: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Score 3-year FCF / Net Income earnings quality backing (4 pts)."""
    spec = ComponentSpec("owner", "fcf_conversion", "FCF / net income (3y)", 4, "Sec 7.3, 14")
    recent = annual[:NORM_FCF_YEARS]
    fcfs = [float(a["free_cashflow"]) for a in recent if is_number(a.get("free_cashflow"))]
    nis = [float(a["net_income"]) for a in recent if is_number(a.get("net_income"))]
    if len(fcfs) != NORM_FCF_YEARS or len(nis) != NORM_FCF_YEARS:
        return build_component(spec, None, "n/a")
    ni_sum = sum(nis)
    if ni_sum <= 0.0:
        return build_component(spec, 0.0, "net income <= 0")
    conv = sum(fcfs) / ni_sum
    return build_component(spec, interp(conv, ((0.5, 0.0), (1.0, 1.0))), fmt_ratio(conv))


def _share_count_growth(annual: Sequence[Mapping[str, Any]]) -> float | None:
    """Compute 5-year diluted share count CAGR using fiscal_year lookup or index fallback."""
    if not annual:
        return None
    latest = annual[0]
    start_row: Mapping[str, Any] | None = None
    if is_number(latest.get("fiscal_year")):
        by_year = {int(r["fiscal_year"]): r for r in annual if is_number(r.get("fiscal_year"))}
        start_row = by_year.get(int(latest["fiscal_year"]) - SHARE_CAGR_YEARS)
    if start_row is None and len(annual) > SHARE_CAGR_YEARS:
        start_row = annual[SHARE_CAGR_YEARS]
    if start_row is None:
        return None
    return cagr(start_row.get("diluted_shares"), latest.get("diluted_shares"), SHARE_CAGR_YEARS)[0]


def owner_pillar(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Evaluate Owner Earnings & Management pillar (15 points total)."""
    annual = result.get("annual") or []
    fcf = (result.get("financial_gate") or {}).get("fcf") or {}
    sbc_val, cfo_val = _extract_ttm_metric(fcf, "sbc"), _extract_ttm_metric(fcf, "cfo")
    sbc_ratio = safe_div(sbc_val, cfo_val) if cfo_val is not None and cfo_val > 0.0 else None
    share_g = _share_count_growth(annual)
    share_str = f"{share_g * 100:+.1f}%/yr" if is_number(share_g) else "n/a"
    streak = 0
    for row in annual:
        if not (is_number(row.get("net_income")) and float(row["net_income"]) > 0.0):
            break
        streak += 1
    sbc_spec = ComponentSpec("owner", "sbc", "SBC / operating cash flow", 4, "Sec 7.3")
    sh_spec = ComponentSpec("owner", "share_count", "Diluted shares 5y CAGR", 4, "Sec 6, 7.2")
    pf_spec = ComponentSpec("owner", "profit_record", "Profitable streak", 3, "Sec 7.2")
    sbc_sc = interp(sbc_ratio, ((0.02, 1.0), (0.20, 0.0)))
    sh_sc = interp(share_g, ((-0.02, 1.0), (0.0, 0.6), (0.03, 0.0)))
    pf_sc = min(streak / PROFIT_STREAK_TARGET, 1.0) if annual else None
    return [
        _fcf_conversion_component(annual),
        build_component(sbc_spec, sbc_sc, fmt_pct(sbc_ratio)),
        build_component(sh_spec, sh_sc, share_str),
        build_component(pf_spec, pf_sc, f"{streak} years" if annual else "n/a"),
    ]
