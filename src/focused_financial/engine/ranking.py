"""0-100 investability ranking scorer and strict Decision-Tier comparator."""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from typing import Any

from focused_financial.engine.classification import commodity_exposure
from focused_financial.engine.ranking_pillars import (
    MISSING_SCORE,
    ComponentSpec,
    build_component,
    interp,
    owner_pillar,
    quality_pillar,
    strength_pillar,
)
from focused_financial.engine.util import fmt_pct, is_number

SCORE_VERSION: int = 1  # Schema version for persisted investability ranking scores.
FLAG_PENALTY: float = 2.0  # Section 14 deduction per triggered accounting red flag (-2 pts).
MAX_PENALTY: float = 10.0  # Cap total accounting red-flag deductions at -10 points.
COMMODITY_PENALTY: float = 5.0  # Section 7.2/B1 deduction for commodity-price-driven producers.
PENALTY_FLAGS: tuple[str, ...] = (
    "accruals",
    "receivables",
    "inventory",
    "goodwill",
    "debt_funded_distributions",
)

# Binding decision-tier precedence: no score can lift a lower tier above a higher tier.
TIERS: dict[str, int] = {
    "CANDIDATE": 1,
    "WATCH_LIST": 2,
    "DO_NOT_INVEST_YET": 3,
    "DO_NOT_INVEST": 4,
}
TIER_LABELS: dict[int, str] = {
    1: "Candidate",
    2: "Watch-list",
    3: "Do not invest yet",
    4: "Do not invest",
}
# Five investability pillars totaling 100 points: quality & strength outweigh cheapness.
PILLARS: dict[str, tuple[str, int]] = {
    "quality": ("Business quality and moat", 30),
    "strength": ("Financial strength", 20),
    "owner": ("Owner earnings and management", 15),
    "growth": ("Growth (Big Five)", 10),
    "price": ("Price and margin of safety", 25),
}
# Phil Town Big Five multi-horizon weights prioritizing longer 10y/5y records.
GROWTH_WINDOWS: dict[int, float] = {10: 0.35, 5: 0.30, 3: 0.20, 1: 0.15}
MIN_GROWTH_WINDOW_WEIGHT: float = 0.50  # Require at least 5-year history weight per metric.
MIN_GROWTH_METRICS: int = 2  # Require >= 2 Big Five metrics to avoid single-series noise.
MAX_SCORE: float = 100.0  # Upper clamp of the 0-100 investability score.
DEFAULT_WORST_TIER: int = 4  # Unknown decision codes sort conservatively with DO_NOT_INVEST.


def _has_cell_history(cell: Mapping[str, Any] | None) -> bool:
    """Return True when a Big Five cell holds a CAGR value or a non-positive 'n/m' record."""
    if not cell:
        return False
    return cell.get("value") is not None or str(cell.get("note") or "").startswith("n/m")


def _score_growth_metric(
    cells_by_year: Mapping[int, Mapping[str, Any]],
) -> tuple[float | None, str]:
    """Compute weighted Big Five growth score across 10/5/3/1-year windows for one series."""
    weighted = 0.0
    total_w = 0.0
    parts: list[str] = []
    for years, weight in GROWTH_WINDOWS.items():
        cell = cells_by_year.get(years)
        if not _has_cell_history(cell):
            continue
        assert cell is not None
        val = cell.get("value")
        # Negative or sign-crossing 'n/m' windows score zero.
        sc = interp(float(val), ((0.0, 0.0), (0.10, 0.8), (0.15, 1.0))) if is_number(val) else 0.0
        weighted += weight * float(sc or 0.0)
        total_w += weight
        parts.append(f"{years}y {fmt_pct(val) if is_number(val) else 'n/m'}")
    if total_w < MIN_GROWTH_WINDOW_WEIGHT:
        return None, ""
    return weighted / total_w, ", ".join(parts)


def _growth_pillar(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Evaluate Big Five Growth pillar (10 points total)."""
    rows = {str(row.get("key") or ""): row for row in (result.get("big_five") or ())}
    metrics = (
        (("revenue",), "sales"),
        (("eps_diluted",), "EPS"),
        (("bvps", "book_value_per_share"), "book value/share"),
        (("free_cashflow",), "FCF"),
    )
    scores: list[float] = []
    shown: list[str] = []
    for keys, label in metrics:
        row = next((rows[k] for k in keys if k in rows), None)
        cells = {int(c["years"]): c for c in (row or {}).get("cells", [])}
        metric_score, text = _score_growth_metric(cells)
        if metric_score is not None:
            scores.append(metric_score)
            shown.append(f"{label} {text}")
    overall = statistics.mean(scores) if len(scores) >= MIN_GROWTH_METRICS else None
    spec = ComponentSpec("growth", "big_five", "Big Five growth vs 10% (10/5/3/1y)", 10, "Sec 7.1")
    return [build_component(spec, overall, "; ".join(shown) or "n/a")]


def _reverse_dcf_component(
    result: Mapping[str, Any],
    valuation: Mapping[str, Any],
    unreliable: bool,
    note: str,
) -> dict[str, Any]:
    """Score reverse-DCF implied growth vs historical 5y/10y sales CAGR (5 pts)."""
    spec = ComponentSpec("price", "reverse_dcf", "Implied growth vs sales history", 5, "Sec 8.3")
    price = result.get("price")
    implied = valuation.get("reverse_dcf_growth")
    cf0 = valuation.get("cf0_computed")
    big5 = {str(row.get("key") or ""): row for row in (result.get("big_five") or ())}
    hist_vals = [
        float(c["value"])
        for c in (big5.get("revenue") or {}).get("cells", [])
        if c.get("years") in (5, 10) and is_number(c.get("value"))
    ]
    hist = min(hist_vals) if hist_vals else None
    if unreliable or not is_number(price):
        return build_component(spec, None, "n/a", note)
    if not is_number(implied):
        if is_number(cf0) and float(cf0) <= 0.0:
            return build_component(spec, 0.0, "no positive cash flow", note)
        return build_component(spec, None, "n/a", note)
    if hist is None:
        return build_component(spec, None, f"implies {fmt_pct(implied)}", note)
    sc = interp(float(implied) - hist, ((-0.05, 1.0), (0.0, 0.6), (0.10, 0.0)))
    return build_component(spec, sc, f"implies {fmt_pct(implied)} vs {fmt_pct(hist)} sales", note)


def _price_pillar(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Evaluate Price & Margin of Safety pillar (25 points total)."""
    valuation = result.get("valuation") or {}
    price = result.get("price")
    unreliable = bool(valuation.get("shares_uncertain"))
    note = "per-share basis uncertain (share classes)" if unreliable else ""

    disc = None if unreliable else valuation.get("discount_to_base")
    disc_spec = ComponentSpec("price", "discount", "Discount of price to base value", 10, "Sec 9")
    disc_comp = build_component(
        disc_spec,
        interp(disc, ((-1.0, 0.0), (0.0, 0.35), (0.40, 1.0))),
        fmt_pct(disc),
        note,
    )

    cf0 = valuation.get("cf0_computed")
    is_ddm = valuation.get("model") == "ddm"
    yield_label = "Dividend yield (DDM)" if is_ddm else "Owner-earnings yield: (FCF - SBC)/price"
    yield_spec = ComponentSpec("price", "owner_yield", yield_label, 10, "Sec 8.2")
    if unreliable or not is_number(price) or float(price) <= 0.0 or not is_number(cf0):
        yield_comp = build_component(yield_spec, None, "n/a", note)
    else:
        owner_y = float(cf0) / float(price)
        yield_sc = interp(owner_y, ((0.0, 0.0), (0.05, 0.5), (0.10, 1.0)))
        yield_comp = build_component(yield_spec, yield_sc, fmt_pct(owner_y), note)

    return [disc_comp, yield_comp, _reverse_dcf_component(result, valuation, unreliable, note)]


def _red_flag_penalties(result: Mapping[str, Any]) -> tuple[float, list[str]]:
    """Count triggered Section 14 red flags in PENALTY_FLAGS, capped at MAX_PENALTY."""
    flags = [
        str(prompt.get("label") or prompt.get("id"))
        for prompt in (result.get("research") or ())
        if prompt.get("id") in PENALTY_FLAGS and prompt.get("status") == "investigate"
    ]
    return min(FLAG_PENALTY * len(flags), MAX_PENALTY), flags


def tier_of(decision_code: str | None) -> int:
    """Return numeric Decision Tier (1=CANDIDATE .. 4=DO_NOT_INVEST) for a decision code."""
    return TIERS.get(str(decision_code or ""), DEFAULT_WORST_TIER)


def ranking_sort_key(decision_code: str, score: float | None) -> tuple[int, float]:
    """Order strictly by Decision Tier first and descending investability score second."""
    numeric = float(score) if is_number(score) else -1.0
    return (tier_of(decision_code), -numeric)


def score_analysis(result: Mapping[str, Any]) -> dict[str, Any]:
    """Compute a deterministic 0-100 investability score breakdown for an analysis dict."""
    kind = str((result.get("classification") or {}).get("kind") or "ordinary")
    components = [
        *quality_pillar(result, kind),
        *strength_pillar(result, kind),
        *owner_pillar(result),
        *_growth_pillar(result),
        *_price_pillar(result),
    ]
    penalty, flags = _red_flag_penalties(result)
    commodity = commodity_exposure((result.get("profile") or {}).get("sic"))
    commodity_penalty = COMMODITY_PENALTY if commodity else 0.0
    pillars = {
        key: {
            "label": label,
            "points": round(sum(float(c["points"]) for c in components if c["pillar"] == key), 1),
            "max": maximum,
        }
        for key, (label, maximum) in PILLARS.items()
    }
    raw_total = sum(float(c["points"]) for c in components) - penalty - commodity_penalty
    total = max(0.0, min(MAX_SCORE, raw_total))
    tier = tier_of((result.get("decision") or {}).get("code"))
    return {
        "version": SCORE_VERSION,
        "score": round(total, 1),
        "tier": tier,
        "tier_label": TIER_LABELS[tier],
        "pillars": pillars,
        "penalty": penalty,
        "red_flags": flags,
        "commodity": commodity,
        "commodity_penalty": commodity_penalty,
        "components": components,
        "missing": sum(1 for c in components if c["missing"]),
    }


def assign_ranks(summaries: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Return copies of summary dicts sorted by tier, descending score, and ticker with ranks."""
    ordered = sorted(
        (dict(item) for item in summaries),
        key=lambda item: (
            *ranking_sort_key(str(item.get("decision_code") or ""), item.get("score")),
            str(item.get("ticker") or ""),
        ),
    )
    for idx, entry in enumerate(ordered, start=1):
        entry["rank"] = idx
    return ordered


__all__ = [
    "COMMODITY_PENALTY",
    "FLAG_PENALTY",
    "MAX_PENALTY",
    "MISSING_SCORE",
    "PENALTY_FLAGS",
    "PILLARS",
    "SCORE_VERSION",
    "TIERS",
    "TIER_LABELS",
    "assign_ranks",
    "interp",
    "ranking_sort_key",
    "score_analysis",
    "tier_of",
]
