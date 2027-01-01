"""SEC filing caching, statement/XBRL reconciliation, and freshness checks."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import date, datetime
from typing import Any

from focused_financial.engine.cashflow import cash_flow_from_facts, cash_flow_from_statements
from focused_financial.engine.cashflow_models import CashFlowResult
from focused_financial.engine.classification import text_flags
from focused_financial.engine.config import ANALYSIS_REUSE_SECONDS
from focused_financial.engine.debt import (
    debt_from_balance_sheet,
    finance_lease_presentation,
    xbrl_debt_at,
    xbrl_overlap,
)
from focused_financial.engine.debt_models import DebtResult
from focused_financial.engine.errors import SecClientError
from focused_financial.engine.filings import Filing
from focused_financial.engine.governance import (
    DETECTOR_VERSION,
    ShareClass,
    Signal,
    cover_share_classes,
    scan_text,
)
from focused_financial.engine.sec_client import SecClient
from focused_financial.engine.statements import find_statement
from focused_financial.engine.store import AnalysisStore
from focused_financial.engine.text import html_to_text
from focused_financial.engine.util import is_number, json_safe, parse_iso_datetime
from focused_financial.engine.xbrl import CompanyFacts

# Bump extraction version whenever governance detector or filing parser logic changes.
EXTRACT_VERSION: str = f"x1g{DETECTOR_VERSION}"
# Bump engine version to invalidate cached saved analyses when calculation rules change.
ENGINE_VERSION: str = f"{EXTRACT_VERSION}c1"
# Ignore proxy statements older than ~18 months when assessing current governance.
PROXY_MAX_AGE_DAYS: int = 550
# Debt divergence thresholds comparing balance-sheet face lines against XBRL totals.
DEBT_GAP_BLOCKER_RATIO: float = 0.10
DEBT_GAP_WARN_RATIO: float = 0.02
STATEMENT_GAP_MIN_USD: float = 1_000_000.0
CFO_GAP_WARN_RATIO: float = 0.01  # 1% CFO gap triggers statement-vs-XBRL warning.
_BALANCE_DATE_CONCEPTS: tuple[str, ...] = ("Assets", "StockholdersEquity", "LongTermDebtNoncurrent")


def is_analysis_fresh(
    saved: Mapping[str, Any] | None,
    manual: Mapping[str, Mapping[str, Any]],
    now: datetime,
    *,
    max_age_seconds: float = ANALYSIS_REUSE_SECONDS,
) -> bool:
    """Return True when a saved analysis is recent, version-matched, and newer than manual edits."""
    if not saved or saved.get("engine_version") != ENGINE_VERSION:
        return False
    analyzed_dt = parse_iso_datetime(str(saved.get("analyzed_at") or ""))
    if analyzed_dt is None or (now - analyzed_dt).total_seconds() > max_age_seconds:
        return False
    for entry in manual.values():
        entered_dt = parse_iso_datetime(str(entry.get("entered_at") or ""))
        if entered_dt is not None and entered_dt > analyzed_dt:
            return False
    return True


def serialize_signal(sig: Signal) -> dict[str, Any]:
    """Convert a Signal dataclass to a JSON-safe dict preserving its human label."""
    payload = dict(json_safe(sig))
    payload["label"] = sig.label
    return payload


def classes_from_dicts(raw: Sequence[Mapping[str, Any]] | None) -> tuple[ShareClass, ...]:
    """Reconstruct ShareClass instances from cached or persisted dicts."""
    return tuple(
        ShareClass(
            label=str(item.get("label") or ""),
            letter=item.get("letter"),
            shares=float(item.get("shares") or 0.0),
            is_non_voting=bool(item.get("is_non_voting")),
            raw_member=str(item.get("raw_member") or ""),
            listed=item.get("listed"),
            titles=tuple(str(t) for t in (item.get("titles") or ())),
            parsed=bool(item.get("parsed", True)),
        )
        for item in (raw or ())
    )


def signals_from_dicts(raw: Sequence[Mapping[str, Any]] | None) -> tuple[Signal, ...]:
    """Reconstruct Signal instances from cached or persisted dicts."""
    out: list[Signal] = []
    for item in raw or ():
        val = item.get("value")
        out.append(
            Signal(
                kind=str(item.get("kind") or ""),
                source=str(item.get("source") or ""),
                url=str(item.get("url") or ""),
                snippet=str(item.get("snippet") or ""),
                detail=str(item.get("detail") or ""),
                strength=str(item.get("strength") or "strong"),
                value=float(val) if is_number(val) else None,
                counted=bool(item.get("counted", True)),
            )
        )
    return tuple(out)


def extract_tenk_cached(
    client: SecClient, analyses: AnalysisStore, tenk: Filing, issuer: str
) -> dict[str, Any]:
    """Extract and cache 10-K share classes, governance signals, lease layout, and scope flags."""
    key = f"10-K:{tenk.accession}:{EXTRACT_VERSION}"
    hit = analyses.get_filing_cache(key)
    if hit is not None:
        return hit
    raw = client.get_text(tenk.url, cache=False)
    text = html_to_text(raw)
    sigs = scan_text(text, "10-K", tenk.url, issuer=issuer) if text else []
    payload: dict[str, Any] = {
        "read": bool(text),
        "share_classes": [json_safe(c) for c in cover_share_classes(raw)],
        "signals": [serialize_signal(s) for s in sigs],
        "fl_presentation": finance_lease_presentation(raw),
        "class_flags": text_flags(text),
    }
    analyses.set_filing_cache(key, payload)
    return payload


def extract_proxy_cached(
    client: SecClient, analyses: AnalysisStore, proxy: Filing, issuer: str
) -> dict[str, Any]:
    """Extract and cache proxy governance signals per accession."""
    key = f"PROXY:{proxy.accession}:{EXTRACT_VERSION}"
    hit = analyses.get_filing_cache(key)
    if hit is not None:
        return hit
    text = html_to_text(client.get_text(proxy.url, cache=False))
    sigs = scan_text(text, "Proxy", proxy.url, issuer=issuer) if text else []
    payload: dict[str, Any] = {"read": bool(text), "signals": [serialize_signal(s) for s in sigs]}
    analyses.set_filing_cache(key, payload)
    return payload


def read_filings_bundle(
    client: SecClient,
    analyses: AnalysisStore,
    filings: Mapping[str, Filing | None],
    issuer: str,
    today: date,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, list[str]]:
    """Read and cache 10-K and fresh proxy extractions, returning (tenk_x, proxy_x, errors)."""
    tenk, proxy = filings.get("10-K"), filings.get("DEF 14A")
    tenk_x: dict[str, Any] | None = None
    proxy_x: dict[str, Any] | None = None
    errors: list[str] = []
    if tenk is None:
        errors.append("Registrant has not filed a 10-K yet; verify predecessor filings manually.")
    else:
        try:
            tenk_x = extract_tenk_cached(client, analyses, tenk, issuer)
        except SecClientError as exc:
            errors.append(f"10-K could not be read: {exc}")
    if (
        proxy is not None
        and proxy.filing_date is not None
        and (today - proxy.filing_date).days <= PROXY_MAX_AGE_DAYS
    ):
        try:
            proxy_x = extract_proxy_cached(client, analyses, proxy, issuer)
        except SecClientError as exc:
            errors.append(f"Proxy statement could not be read: {exc}")
    return tenk_x, proxy_x, errors


def _latest_balance_date(
    debt: DebtResult | None, latest: Filing | None, facts: CompanyFacts
) -> date | None:
    """Resolve balance-sheet reference date from statement debt, filing metadata, or XBRL."""
    if debt is not None and debt.as_of is not None:
        return debt.as_of
    if latest is not None and latest.report_date is not None:
        return latest.report_date
    instant = facts.latest_instant(_BALANCE_DATE_CONCEPTS)
    return instant.end if instant is not None else None


def extract_debt_reconciled(
    client: SecClient,
    latest: Filing | None,
    facts: CompanyFacts,
    fl_presentation: Mapping[str, list[str]],
) -> DebtResult | None:
    """Extract balance-sheet debt with XBRL fallback and XBRL divergence cross-checks."""
    debt: DebtResult | None = None
    if latest is not None:
        bs = find_statement(client, latest, "balance")
        if bs is not None:
            debt = debt_from_balance_sheet(bs, facts, fl_presentation)
    when = _latest_balance_date(debt, latest, facts)
    xbrl_debt = xbrl_debt_at(facts, when, carry_finance_leases=True) if when is not None else None
    if debt is None:
        if xbrl_debt is None:
            return None
        warn = "Balance-sheet statement page unavailable; debt assembled from XBRL facts."
        return replace(xbrl_debt, warnings=(*xbrl_debt.warnings, warn))
    if xbrl_debt is None or not is_number(xbrl_debt.total) or not is_number(debt.total):
        return debt
    overlap, overlap_notes = xbrl_overlap(debt, xbrl_debt)
    xbrl_total = float(xbrl_debt.total) - overlap
    gap = xbrl_total - float(debt.total)
    warnings = [*debt.warnings, *overlap_notes]
    blockers = list(debt.blockers)
    if gap > max(float(debt.total) * DEBT_GAP_BLOCKER_RATIO, STATEMENT_GAP_MIN_USD):
        blockers.append(
            f"XBRL debt (${xbrl_total / 1e6:,.1f}M) exceeds balance-sheet debt "
            f"(${float(debt.total) / 1e6:,.1f}M) by >10%; reconcile manually."
        )
    elif gap > max(float(debt.total) * DEBT_GAP_WARN_RATIO, STATEMENT_GAP_MIN_USD):
        warnings.append(
            f"XBRL debt (${xbrl_total / 1e6:,.1f}M) exceeds balance-sheet lines; check debt note."
        )
    return replace(debt, blockers=tuple(blockers), warnings=tuple(warnings))


def extract_cashflow_reconciled(
    client: SecClient, tenk: Filing | None, tenq: Filing | None, facts: CompanyFacts
) -> CashFlowResult | None:
    """Extract TTM cash flow from filed R-pages with XBRL fallback and CFO cross-check."""
    cf = cash_flow_from_statements(client, tenk, tenq) if tenk is not None else None
    cf_facts = cash_flow_from_facts(facts)
    if cf is None:
        if cf_facts is None:
            return None
        warn = "Cash-flow statement pages unavailable; TTM assembled from XBRL facts."
        return replace(cf_facts, warnings=(*cf_facts.warnings, warn))
    if (
        cf_facts is not None
        and cf_facts.cfo is not None
        and cf.cfo is not None
        and is_number(cf.cfo.ttm)
        and is_number(cf_facts.cfo.ttm)
        and abs(float(cf.cfo.ttm) - float(cf_facts.cfo.ttm))
        > max(abs(float(cf.cfo.ttm)) * CFO_GAP_WARN_RATIO, STATEMENT_GAP_MIN_USD)
    ):
        warn = (
            f"Operating cash flow differs between statements (${float(cf.cfo.ttm) / 1e6:,.1f}M) "
            f"and XBRL (${float(cf_facts.cfo.ttm) / 1e6:,.1f}M)."
        )
        return replace(cf, warnings=(*cf.warnings, warn))
    return cf
