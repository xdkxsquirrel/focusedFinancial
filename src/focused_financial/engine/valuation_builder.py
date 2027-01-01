"""Valuation bundle assembly (FCFE DCF, DDM, cyclicality checks, and Town cross-check)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any

from focused_financial.engine.cashflow_models import CashFlowResult
from focused_financial.engine.config import (
    DDM_KINDS,
    DEFAULT_MOS_POLICY,
    MOS_POLICIES,
    NORMALIZATION_GAP,
)
from focused_financial.engine.dcf import default_scenarios, evaluate_scenarios
from focused_financial.engine.market import MarketSnapshot
from focused_financial.engine.models import CompanyKind
from focused_financial.engine.util import cagr, is_number, safe_div
from focused_financial.engine.valuation_town import (
    big5_cagr,
    build_town_check,
    finalize_valuation,
    market_field,
)

if TYPE_CHECKING:
    from focused_financial.engine.share_reconcile import ShareBasis

_DDM_KIND_VALUES: frozenset[str] = frozenset(k.value for k in DDM_KINDS)
# Maximum calendar-day gap matching XBRL annual period_end to filed 10-K AnnualCashFlow fy_end.
_FY_END_MATCH_DAYS: int = 10
# Number of recent fiscal years averaged to detect cyclical TTM FCF peaks/troughs (Section 7.2).
_NORM_HISTORY_YEARS: int = 3


@dataclass(frozen=True)
class ValuationInput:
    """Typed parameter bundle for assembling a full DCF/DDM and Town valuation payload."""

    annual: Sequence[Mapping[str, Any]]
    big_five: Sequence[Mapping[str, Any]]
    cf: CashFlowResult | None
    ttm: Mapping[str, Any]
    share_basis: ShareBasis
    market: MarketSnapshot | Mapping[str, Any] | None = None
    manual: Mapping[str, Any] = field(default_factory=dict)
    price: float | None = None
    kind: CompanyKind | str = CompanyKind.ORDINARY


def _per_share_cagr(annual: Sequence[Mapping[str, Any]], key: str, years: int) -> float | None:
    """Compute a per-share CAGR from newest-first annual rows over `years` span."""
    if len(annual) <= years:
        return None
    return cagr(annual[years].get(key), annual[0].get(key), years)[0]


def _fcf_history(
    annual: Sequence[Mapping[str, Any]], cf: CashFlowResult | None
) -> tuple[list[float], list[str]]:
    """Collect up to 3 years of per-share (FCF - SBC) from XBRL facts or filed 10-K statements."""
    filed: dict[date, tuple[float, float, float | None]] = {}
    for entry in cf.annual if cf is not None else ():
        try:
            filed[date.fromisoformat(entry.fy_end)] = (entry.cfo, entry.capex, entry.sbc)
        except ValueError:
            continue
    out: list[float] = []
    sources: set[str] = set()
    for row in annual[:_NORM_HISTORY_YEARS]:
        sh = row.get("diluted_shares")
        if not is_number(sh) or float(sh) <= 0.0:
            continue
        if is_number(row.get("fcf_after_sbc")):
            out.append(float(row["fcf_after_sbc"]) / float(sh))
            sources.add("XBRL facts")
            continue
        try:
            end_dt = date.fromisoformat(str(row.get("period_end") or ""))
        except ValueError:
            continue
        match = next(
            (vals for dt, vals in filed.items() if abs((dt - end_dt).days) <= _FY_END_MATCH_DAYS),
            None,
        )
        if match is not None:
            cfo_v, capex_v, sbc_v = match
            sbc_eff = (
                float(sbc_v)
                if is_number(sbc_v)
                else (float(row["sbc"]) if is_number(row.get("sbc")) else 0.0)
            )
            out.append((cfo_v - capex_v - sbc_eff) / float(sh))
            sources.add("the filed cash-flow statement")
    return out, sorted(sources)


def _ddm_starting_cashflow(
    data: ValuationInput, by_key: Mapping[str, Mapping[str, Any]], payload: dict[str, Any]
) -> tuple[float | None, list[tuple[str, float | None]]]:
    """Resolve DDM starting dividend per share and conservative growth candidates."""
    shares = data.share_basis.shares
    d0 = data.ttm.get("dividend_annualized")
    if is_number(d0):
        cf0: float | None = float(d0)
        cf0_total: float | None = float(d0) * float(shares) if is_number(shares) else None
        q_end = data.ttm.get("dividend_quarter_end")
        payload["cf0_definition"] = f"Latest declared quarterly dividend * 4 ({q_end}), per share"
    else:
        raw_div = data.ttm.get("dividends_paid")
        cf0_total = abs(float(raw_div)) if is_number(raw_div) else None
        cf0 = safe_div(cf0_total, shares)
        payload["cf0_definition"] = "TTM common dividends paid, per share"
    payload["cf0_total"] = cf0_total
    payload["cf0_computed"] = cf0
    payload["model_label"] = "Dividend discount model (Section 7.6 equity framework)"
    candidates = [
        ("5-yr dividend/share CAGR", _per_share_cagr(data.annual, "dps", 5)),
        ("5-yr sales CAGR", big5_cagr(by_key, ("revenue",), 5)),
    ]
    return cf0, candidates


def _check_cyclicality(
    data: ValuationInput, cf0: float | None, payload: dict[str, Any], notes: list[str]
) -> None:
    """Compare TTM shareholder cash flow/share against 3-year average (Section 7.2)."""
    if not is_number(cf0):
        return
    hist, hist_sources = _fcf_history(data.annual, data.cf)
    if len(hist) != _NORM_HISTORY_YEARS:
        notes.append("3-year average cash flow unavailable; TTM cyclicality check skipped.")
        return
    avg = sum(hist) / _NORM_HISTORY_YEARS
    payload["cf0_three_year_average"] = avg
    payload["cf0_three_year_source"] = " and ".join(hist_sources)
    cf0_f = float(cf0)
    if avg > 0.0 and abs(cf0_f / avg - 1.0) > NORMALIZATION_GAP:
        notes.append(
            f"TTM cash flow ${cf0_f:,.2f}/share diverges {cf0_f / avg - 1.0:+.0%} from "
            f"3-year average ${avg:,.2f}: normalize cyclical peaks/troughs (Section 7.2)."
        )
    elif avg <= 0.0 < cf0_f:
        notes.append(
            f"TTM cash flow ${cf0_f:,.2f}/share is positive, but 3-year average is ${avg:,.2f}: "
            "normalize before relying on it (Section 7.2)."
        )


def _fcfe_starting_cashflow(
    data: ValuationInput,
    by_key: Mapping[str, Mapping[str, Any]],
    payload: dict[str, Any],
    notes: list[str],
) -> tuple[float | None, list[tuple[str, float | None]]]:
    """Resolve FCFE starting (TTM FCF - SBC) / share, cyclicality check, and growth candidates."""
    fcf_val = data.cf.fcf if data.cf is not None else None
    sbc_val = data.cf.sbc.ttm if data.cf is not None and data.cf.sbc is not None else None
    if is_number(fcf_val) and sbc_val is None:
        notes.append("Stock-based compensation not found; nothing deducted for it (verify).")
    cf0_total = (float(fcf_val) - float(sbc_val or 0.0)) if is_number(fcf_val) else None
    cf0 = safe_div(cf0_total, data.share_basis.shares)
    payload["cf0_total"], payload["cf0_computed"] = cf0_total, cf0
    payload["cf0_definition"] = "TTM operating cash flow - all cash capex - SBC, per share"
    payload["model_label"] = "10-year shareholder cash-flow model (FCFE at cost of equity)"
    fcfps5 = _per_share_cagr(data.annual, "fcf_per_share", 5)
    if is_number(fcfps5):
        notes.append(f"Context: 5-year FCF/share CAGR {fcfps5:.1%} (not used for mechanical g1).")
    _check_cyclicality(data, cf0, payload, notes)
    candidates = [
        ("5-yr sales CAGR", big5_cagr(by_key, ("revenue",), 5)),
        ("10-yr sales CAGR", big5_cagr(by_key, ("revenue",), 10)),
    ]
    return cf0, candidates


def _resolve_scenarios(
    data: ValuationInput,
    cf0: float | None,
    candidates: Sequence[tuple[str, float | None]],
    model: str,
    notes: list[str],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Return (active_scenarios, default_scenarios), honoring manual Bear/Base/Bull overrides."""
    defaults, default_notes = default_scenarios(
        cf0, candidates, market_field(data.market, "beta"), model=model
    )
    saved = data.manual.get("scenarios")
    if isinstance(saved, Mapping) and all(k in saved for k in ("bear", "base", "bull")):
        active = {k: dict(saved[k]) for k in ("bear", "base", "bull")}
        notes.append(
            f"Scenario inputs saved manually on {str(data.manual.get('entered_at', ''))[:10]}."
        )
        return active, defaults
    notes.extend(default_notes)
    return defaults, defaults


def _initial_payload(data: ValuationInput, model: str, notes: list[str]) -> dict[str, Any]:
    """Build the initial valuation dictionary with resolved MOS policy metadata."""
    raw_policy = str(data.manual.get("policy") or DEFAULT_MOS_POLICY)
    policy = raw_policy if raw_policy in MOS_POLICIES else DEFAULT_MOS_POLICY
    return {
        "shares": data.share_basis.shares,
        "shares_source": data.share_basis.source,
        "shares_uncertain": data.share_basis.uncertain,
        "notes": notes,
        "model": model,
        "policy": policy,
        "policy_label": MOS_POLICIES[policy].label,
        "policy_saved_at": data.manual.get("entered_at") if data.manual.get("policy") else None,
        "policies": {k: p.label for k, p in MOS_POLICIES.items()},
        "price": data.price,
    }


def build_valuation_bundle(data: ValuationInput) -> dict[str, Any]:
    """Build complete Bear/Base/Bull DCF or DDM valuation, Town cross-checks, and MOS pricing."""
    kind_str = str(data.kind.value if isinstance(data.kind, CompanyKind) else data.kind)
    model = "ddm" if kind_str in _DDM_KIND_VALUES else "fcfe"
    notes = list(data.share_basis.notes)
    payload = _initial_payload(data, model, notes)
    by_key = {str(row.get("key") or ""): row for row in data.big_five}
    cf0, candidates = (
        _ddm_starting_cashflow(data, by_key, payload)
        if model == "ddm"
        else _fcfe_starting_cashflow(data, by_key, payload, notes)
    )
    scenarios, defaults = _resolve_scenarios(data, cf0, candidates, model, notes)
    payload["scenarios_input"], payload["scenarios_default"] = scenarios, defaults
    payload["scenarios"] = evaluate_scenarios(scenarios)
    base = payload["scenarios"].get("base") or {}
    payload["base_value"] = base.get("value")
    if base.get("error"):
        payload["unavailable_reason"] = base["error"]
    town_in = {
        "net_income": data.ttm.get("net_income"),
        "shares": data.share_basis.shares,
        "manual": data.manual,
        "market": data.market,
    }
    town = build_town_check(data.annual, by_key, town_in, kind_str)
    payload["town"] = town
    return finalize_valuation(payload, scenarios, data.price, town)
