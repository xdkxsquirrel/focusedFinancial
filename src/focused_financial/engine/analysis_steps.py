"""Gate-evaluation, share-reconciliation, and valuation pipeline steps for analysis.py."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from focused_financial.engine.analysis_extract import (
    classes_from_dicts,
    extract_cashflow_reconciled,
    extract_debt_reconciled,
    read_filings_bundle,
    signals_from_dicts,
)
from focused_financial.engine.analysis_serialize import (
    cashflow_from_dict,
    gate_from_dict,
    serialize_gate_payloads,
)
from focused_financial.engine.classification import classify
from focused_financial.engine.decision import decide
from focused_financial.engine.filings import Filing, latest_financial_filing
from focused_financial.engine.gates import (
    OrdinaryGateInput,
    bank_gate,
    governance_gate,
    manual_basis_for_financial,
    manual_basis_for_governance,
    ordinary_gate,
    reit_gate,
)
from focused_financial.engine.governance import decide_governance
from focused_financial.engine.history import ttm_items
from focused_financial.engine.models import CompanyKind, GateResult, ManualSection
from focused_financial.engine.sec_client import SecClient
from focused_financial.engine.share_reconcile import (
    ShareBasis,
    ShareReconcileInput,
    ValuationInput,
    build_valuation_bundle,
    corroborate_no_debt,
    price_below_per_share,
    reconcile_share_count,
)
from focused_financial.engine.store import AnalysisStore
from focused_financial.engine.util import is_number, parse_date, safe_div
from focused_financial.engine.xbrl import CompanyFacts


def parse_positive_float(raw: object) -> float | None:
    """Parse a positive finite float from a manual override cell, or return None."""
    if raw in (None, "") or isinstance(raw, bool):
        return None
    try:
        parsed = float(str(raw))
    except ValueError:
        return None
    return parsed if is_number(parsed) and parsed > 0.0 else None


def resolve_price(
    market_price: float | None, market_date: str | None, mval: Mapping[str, Any]
) -> tuple[float | None, str, str | None]:
    """Return (price, source, price_date), letting positive manual prices override market."""
    manual_px = parse_positive_float(mval.get("price"))
    if manual_px is not None:
        return manual_px, "manual", str(mval["price_date"]) if mval.get("price_date") else None
    return market_price, "market", market_date


def earnings_anchor(annual: Sequence[Mapping[str, Any]]) -> float | None:
    """Derive a split-adjusted share anchor from newest valid annual net_income / eps_diluted."""
    for row in annual:
        ni, eps = row.get("net_income"), row.get("eps_diluted")
        if is_number(ni) and is_number(eps) and float(eps) != 0.0:
            return abs(float(ni) / float(eps))
    return None


def _evaluate_financial_gate(
    kind: CompanyKind,
    debt: Any,
    cf: Any,
    manual: Mapping[str, Mapping[str, Any]],
    meta: tuple[str, date | None, date],
) -> GateResult:
    """Dispatch to REIT, Bank, or Ordinary financial-strength gate."""
    fin_basis, latest_period, today = meta
    if kind in {CompanyKind.REIT, CompanyKind.REIT_MORTGAGE}:
        return reit_gate(kind, manual.get(ManualSection.REIT.value), fin_basis)
    if kind is CompanyKind.BANK:
        return bank_gate(manual.get(ManualSection.BANK.value), fin_basis)
    return ordinary_gate(
        OrdinaryGateInput(
            kind=kind,
            debt=debt,
            cashflow=cf,
            manual=manual.get(ManualSection.FINANCIAL.value),
            basis=fin_basis,
            latest_period=latest_period,
            today=today,
        )
    )


def extract_statements_step(
    client: SecClient,
    analyses: AnalysisStore,
    filings: Mapping[str, Filing | None],
    facts: CompanyFacts,
    meta: tuple[str, date],
) -> dict[str, Any]:
    """Read cached 10-K/proxy extractions and reconcile debt, TTM cash flow, and no-debt check."""
    issuer, today = meta
    tenk, tenq = filings["10-K"], filings["10-Q"]
    latest = latest_financial_filing(filings)
    tenk_x, proxy_x, errors = read_filings_bundle(client, analyses, filings, issuer, today)
    fl_pres = (tenk_x or {}).get("fl_presentation") or {}
    debt = extract_debt_reconciled(client, latest, facts, fl_pres)
    ttm = ttm_items(facts)
    cf = extract_cashflow_reconciled(client, tenk, tenq, facts)
    if debt is not None and debt.no_debt_found and not debt.blockers:
        debt = corroborate_no_debt(debt, facts, ttm, cf)
    return {
        "latest": latest,
        "latest_period": latest.report_date if latest else None,
        "tenk_x": tenk_x,
        "proxy_x": proxy_x,
        "debt": debt,
        "cf": cf,
        "ttm": ttm,
        "errors": errors,
    }


def _run_governance_detector(extracted: Mapping[str, Any], profile: Mapping[str, Any]) -> Any:
    """Run automated governance verdict from cached 10-K/proxy share classes and signals."""
    tenk_x, proxy_x = extracted["tenk_x"], extracted["proxy_x"]
    return decide_governance(
        classes_from_dicts((tenk_x or {}).get("share_classes")),
        signals_from_dicts((tenk_x or {}).get("signals"))
        + signals_from_dicts((proxy_x or {}).get("signals")),
        tenk_read=bool(tenk_x and tenk_x["read"]),
        proxy_read=bool(proxy_x and proxy_x["read"]),
        tickers=profile["tickers"],
    )


def evaluate_gates_step(
    extracted: Mapping[str, Any],
    filings: Mapping[str, Filing | None],
    profile: Mapping[str, Any],
    manual: Mapping[str, Mapping[str, Any]],
    today: date,
) -> dict[str, Any]:
    """Classify scope and evaluate mandatory Financial-Strength and Governance gates."""
    tenk, proxy, latest = filings["10-K"], filings["DEF 14A"], extracted["latest"]
    flags = (extracted["tenk_x"] or {}).get("class_flags")
    cls = classify(profile["sic"], profile["sic_description"], flags)
    gov = _run_governance_detector(extracted, profile)
    fin_basis = manual_basis_for_financial(latest.accession if latest else "")
    gov_basis = manual_basis_for_governance(
        tenk.accession if tenk else "", proxy.accession if proxy else ""
    )
    fin_gate = _evaluate_financial_gate(
        cls.kind,
        extracted["debt"],
        extracted["cf"],
        manual,
        (fin_basis, extracted["latest_period"], today),
    )
    gov_gate = governance_gate(
        gov, manual.get(ManualSection.GOVERNANCE.value), gov_basis, kind=cls.kind
    )
    fin_dict, gov_dict = serialize_gate_payloads(
        fin_gate, gov_gate, extracted["debt"], extracted["cf"], gov
    )
    return {
        **extracted,
        "classification": cls,
        "gov": gov,
        "fin_basis": fin_basis,
        "gov_basis": gov_basis,
        "fin_gate": fin_gate,
        "gov_gate": gov_gate,
        "fin_dict": fin_dict,
        "gov_dict": gov_dict,
    }


def _reconcile_for_step(inputs: Mapping[str, Any], share_override: float | None) -> ShareBasis:
    """Reconcile share count from pipeline inputs and optional manual share override."""
    return reconcile_share_count(
        ShareReconcileInput(
            ttm=inputs["ttm"],
            share_classes=inputs["classes"],
            market=inputs["market"],
            latest_period=inputs["latest_period"],
            manual_override=share_override,
            splits=inputs.get("splits") or (),
            earnings_anchor=earnings_anchor(inputs["annual"]),
        )
    )


def run_valuation_step(
    inputs: Mapping[str, Any], fin_gate: GateResult, gov_gate: GateResult, mval: Mapping[str, Any]
) -> tuple[dict[str, Any], Any]:
    """Reconcile shares, build valuation bundle, flag split anomaly, and run decide()."""
    share_override = parse_positive_float(mval.get("shares"))
    share_basis = _reconcile_for_step(inputs, share_override)
    valuation = build_valuation_bundle(
        ValuationInput(
            annual=inputs["annual"],
            big_five=inputs["big_five"],
            cf=inputs["cf"],
            ttm=inputs["ttm"],
            share_basis=share_basis,
            market=inputs["market"],
            manual=mval,
            price=inputs["price"],
            kind=inputs["kind"],
        )
    )
    valuation["price_source"], valuation["price_date"] = (
        inputs["price_source"],
        inputs["price_date"],
    )
    if not valuation.get("shares_uncertain") and share_override is None:
        eps0 = safe_div(inputs["ttm"].get("net_income"), valuation.get("shares"))
        if price_below_per_share(inputs["price"], valuation.get("cf0_computed"), eps0):
            valuation["shares_uncertain"] = True
            valuation.setdefault("notes", []).append(
                "Price is below one year of cash flow or EPS (possible split or share-count error)."
            )
    outcome = decide(
        fin_gate,
        gov_gate,
        valuation,
        debt_total=inputs.get("debt_total"),
        fcf_value=inputs["cf"].fcf if inputs["cf"] is not None else None,
    )
    return valuation, outcome


def build_recalc_inputs(
    saved: Mapping[str, Any], mval: Mapping[str, Any]
) -> tuple[dict[str, Any], GateResult, GateResult]:
    """Rebuild offline valuation inputs and immutable GateResults from a saved analysis."""
    market = dict(saved.get("market") or {})
    market["monthly_prices"] = [tuple(p) for p in (saved.get("price_history") or ())]
    mkt_px = float(market["price"]) if is_number(market.get("price")) else None
    mkt_dt = str(market["price_date"]) if market.get("price_date") else None
    price, price_source, price_date = resolve_price(mkt_px, mkt_dt, mval)
    fin_gate = gate_from_dict(saved["financial_gate"])
    gov_gate = gate_from_dict(saved["governance_gate"])
    debt_raw = (saved["financial_gate"].get("debt") or {}).get("total")
    raw_classes = (saved["governance_gate"].get("details") or {}).get("share_classes")
    val_in = {
        "ttm": saved.get("ttm") or {},
        "classes": classes_from_dicts(raw_classes),
        "market": market,
        "latest_period": parse_date((saved.get("latest_filing") or {}).get("report_date")),
        "annual": saved.get("annual") or (),
        "big_five": saved.get("big_five") or (),
        "cf": cashflow_from_dict(saved["financial_gate"].get("fcf")),
        "price": price,
        "price_source": price_source,
        "price_date": price_date,
        "kind": fin_gate.kind,
        "debt_total": float(debt_raw) if is_number(debt_raw) else None,
    }
    return val_in, fin_gate, gov_gate
