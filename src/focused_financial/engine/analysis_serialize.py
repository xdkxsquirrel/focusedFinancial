"""Serialization, deserialization, scoring, and summary builders for analyses."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

from focused_financial.engine.analysis_extract import ENGINE_VERSION, serialize_signal
from focused_financial.engine.cashflow_models import AnnualCashFlow, CashFlowResult, FlowLine
from focused_financial.engine.config import ASSUMPTIONS_AS_OF, MAX_DEBT_TO_FCF
from focused_financial.engine.debt_models import DebtResult
from focused_financial.engine.explain import explain_decision
from focused_financial.engine.governance import GovernanceResult
from focused_financial.engine.judgment import summarize_reviews
from focused_financial.engine.market import MarketSnapshot
from focused_financial.engine.models import CompanyKind, GateResult, GateStatus
from focused_financial.engine.ranking import score_analysis, tier_of
from focused_financial.engine.screening_store import Store
from focused_financial.engine.util import is_number, json_safe, parse_date, utcnow_iso
from focused_financial.engine.xbrl import TTMWindow

# Cap stored monthly price history to 10 years (120 monthly bars) for charts and one-dollar test.
MAX_PRICE_HISTORY_MONTHS: int = 120


def serialize_gate_payloads(
    fin_gate: GateResult,
    gov_gate: GateResult,
    debt: DebtResult | None,
    cf: CashFlowResult | None,
    gov: GovernanceResult,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Serialize financial and governance GateResults with detail dicts for downstream modules."""
    fin_dict = dict(json_safe(fin_gate))
    fin_dict["debt"] = json_safe(debt) if debt is not None else None
    fin_dict["fcf"] = json_safe(cf) if cf is not None else None
    if cf is not None:
        fin_dict["fcf"]["value"] = cf.fcf
    gov_dict = dict(json_safe(gov_gate))
    gov_dict["details"] = {
        "share_classes": [json_safe(c) for c in gov.classes],
        "signals": [serialize_signal(s) for s in gov.signals],
        "multi_class": gov.multi_class,
        "listed_tickers": list(gov.listed_tickers),
    }
    return fin_dict, gov_dict


def gate_from_dict(raw: Mapping[str, Any]) -> GateResult:
    """Reconstruct an immutable GateResult from a persisted JSON dict."""
    return GateResult(
        gate=str(raw.get("gate") or ""),
        kind=CompanyKind(str(raw.get("kind") or CompanyKind.ORDINARY.value)),
        status=GateStatus(str(raw.get("status") or GateStatus.UNVERIFIED.value)),
        headline=str(raw.get("headline") or ""),
        ratio=float(raw["ratio"]) if is_number(raw.get("ratio")) else None,
        limit=float(raw["limit"]) if is_number(raw.get("limit")) else None,
        blockers=tuple(str(b) for b in (raw.get("blockers") or ())),
        warnings=tuple(str(w) for w in (raw.get("warnings") or ())),
        notes=tuple(str(n) for n in (raw.get("notes") or ())),
        not_automated=tuple(str(x) for x in (raw.get("not_automated") or ())),
        manual_applied=bool(raw.get("manual_applied")),
        manual_stale=bool(raw.get("manual_stale")),
    )


def cashflow_from_dict(raw: Mapping[str, Any] | None) -> CashFlowResult | None:
    """Rebuild a minimal CashFlowResult from persisted financial_gate['fcf']."""
    if not raw:
        return None
    sbc_raw = raw.get("sbc")
    sbc_ttm = sbc_raw.get("ttm") if isinstance(sbc_raw, Mapping) else None
    sbc_line = (
        FlowLine("SBC", "us-gaap:SBC", None, None, None, float(sbc_ttm))
        if is_number(sbc_ttm)
        else None
    )
    annual = tuple(
        AnnualCashFlow(
            fy_end=str(item["fy_end"]),
            cfo=float(item["cfo"]),
            capex=float(item["capex"]),
            sbc=float(item["sbc"]) if is_number(item.get("sbc")) else None,
        )
        for item in (raw.get("annual") or ())
        if isinstance(item, Mapping) and is_number(item.get("cfo")) and is_number(item.get("capex"))
    )
    win_raw = raw.get("window") or {}
    fy_end = parse_date(win_raw.get("fy_end")) or date(1970, 1, 1)
    fcf_val = raw.get("fcf") if raw.get("fcf") is not None else raw.get("value")
    return CashFlowResult(
        fcf=float(fcf_val) if is_number(fcf_val) else None,
        cfo=None,
        capex_total=float(raw["capex_total"]) if is_number(raw.get("capex_total")) else None,
        capex_lines=(),
        sbc=sbc_line,
        window=TTMWindow(fy_end=fy_end, is_fy_only=bool(win_raw.get("is_fy_only", True))),
        source=str(raw.get("source") or "persisted"),
        annual=annual,
    )


def _market_and_config_fields(core: Mapping[str, Any]) -> dict[str, Any]:
    """Build market, filing-reference, and config sub-fields for an analysis record."""
    market: MarketSnapshot = core["market"]
    cfg = core["config"]
    return {
        "filings": {k: (json_safe(f.to_ref()) if f else None) for k, f in core["filings"].items()},
        "latest_filing": json_safe(core["latest"].to_ref()) if core["latest"] else None,
        "basis": {"financial": core["fin_basis"], "governance": core["gov_basis"]},
        "market": {k: v for k, v in json_safe(market).items() if k != "monthly_prices"},
        "price": core["price"],
        "price_source": core["price_source"],
        "price_date": core["price_date"],
        "price_history": [list(pair) for pair in market.monthly_prices[-MAX_PRICE_HISTORY_MONTHS:]],
        "config": {
            "max_debt_to_fcf": MAX_DEBT_TO_FCF,
            "risk_free_rate": cfg.risk_free_rate,
            "equity_risk_premium": cfg.equity_risk_premium,
            "assumptions_as_of": ASSUMPTIONS_AS_OF,
        },
    }


def build_analysis_record(
    core: Mapping[str, Any],
    fin_dict: dict[str, Any],
    gov_dict: dict[str, Any],
    valuation: dict[str, Any],
    decision: Any,
) -> dict[str, Any]:
    """Assemble the top-level JSON-safe analysis dict ready for scoring and storage."""
    return {
        "ticker": core["symbol"],
        "cik": core["cik"],
        "name": core["name"],
        "profile": core["profile"],
        "classification": json_safe(core["classification"]),
        "analyzed_at": utcnow_iso(),
        "engine_version": ENGINE_VERSION,
        **_market_and_config_fields(core),
        "financial_gate": fin_dict,
        "governance_gate": gov_dict,
        "decision": json_safe(decision),
        "annual": core["annual"],
        "ttm": core["ttm"],
        "big_five": core["big_five"],
        "roic": core["roic"],
        "research": core["prompts"],
        "valuation": valuation,
        "manual": core["manual"],
        "errors": core["errors"],
    }


def attach_scoring_and_explanation(
    result: dict[str, Any], store: Store, symbol: str, today: date
) -> dict[str, Any]:
    """Attach JSON-safe ranking score and plain-English explanation (with latest review)."""
    clean = dict(json_safe(result))
    clean["ranking"] = json_safe(score_analysis(clean))
    reviews = store.screening.judgments(symbol)
    basis_map = clean.get("basis") or {}
    cur_basis = f"{basis_map.get('financial', '')}|{basis_map.get('governance', '')}"
    j_summary = (
        summarize_reviews(reviews, current_basis=cur_basis, today=today) if reviews else None
    )
    clean["explanation"] = json_safe(explain_decision(clean, judgment=j_summary))
    return clean


def _ranking_summary_fields(
    rk: Mapping[str, Any], dec_code: str, profile: Mapping[str, Any]
) -> dict[str, Any]:
    """Extract ranking and industry metadata fields for AnalysisSummary dicts."""
    return {
        "score": rk.get("score"),
        "score_version": rk.get("version"),
        "tier": rk.get("tier", tier_of(dec_code)),
        "pillars": {k: p["points"] for k, p in (rk.get("pillars") or {}).items()},
        "red_flags": len(rk.get("red_flags") or ()),
        "commodity": rk.get("commodity"),
        "missing_inputs": rk.get("missing"),
        "sic": profile.get("sic"),
        "industry": profile.get("sic_description"),
    }


def summarize_analysis(result: Mapping[str, Any]) -> dict[str, Any]:
    """Build persisted AnalysisSummary + ranking summary dict from a full analysis result."""
    fin, gov = result["financial_gate"], result["governance_gate"]
    val, dec = result["valuation"], result["decision"]
    rk, basis = result.get("ranking") or {}, result.get("basis") or {}
    cls, profile = result.get("classification") or {}, result.get("profile") or {}
    return {
        "ticker": result["ticker"],
        "cik": result.get("cik"),
        "name": result["name"],
        "kind": cls.get("kind"),
        "kind_label": cls.get("label"),
        "analyzed_at": result["analyzed_at"],
        "engine_version": result.get("engine_version"),
        "decision_code": dec["code"],
        "decision_label": dec["label"],
        "decision_tone": dec["tone"],
        "financial_status": fin["status"],
        "financial_headline": fin["headline"],
        "debt_to_fcf": fin.get("ratio"),
        "governance_status": gov["status"],
        "governance_headline": gov["headline"],
        "price": result.get("price"),
        "base_value": val.get("base_value"),
        "mos_price": val.get("mos_price"),
        "discount_to_base": val.get("discount_to_base"),
        "policy": val.get("policy"),
        "basis": f"{basis.get('financial', '')}|{basis.get('governance', '')}",
        **_ranking_summary_fields(rk, str(dec["code"]), profile),
    }
