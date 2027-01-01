"""No-debt corroboration, multi-source share reconciliation, and valuation bundle facade."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from focused_financial.engine.cashflow_models import CashFlowResult
from focused_financial.engine.debt_models import DebtResult
from focused_financial.engine.governance_cover import ShareClass
from focused_financial.engine.history_concepts import INTEREST_EXPENSE_CONCEPTS
from focused_financial.engine.market import MarketSnapshot, implied_shares
from focused_financial.engine.util import fmt_money, is_number, parse_date
from focused_financial.engine.valuation_builder import ValuationInput, build_valuation_bundle
from focused_financial.engine.xbrl import CompanyFacts

NO_DEBT_MIN_INTEREST_USD: float = 5_000_000.0  # $5M minimum interest flagging probable hidden debt.
NO_DEBT_CFO_INTEREST_RATIO: float = 0.01  # Interest > 1% of |CFO| flags probable hidden debt.
COVER_SHARES_MAX_GAP_DAYS: int = 200  # Max calendar gap matching DEI cover date to latest period.
SAME_BASIS_LO: float = 0.67  # Lower ratio bound treating two share counts as on the same basis.
SAME_BASIS_HI: float = 1.50  # Upper ratio bound treating two share counts as on the same basis.
SPLIT_MATCH_TOL: float = 0.10  # 10% tolerance matching pre/post-split cover vs diluted shares.
XBRL_SCALE_TOL: float = 0.03  # 3% tolerance identifying 1,000x / 1,000,000x XBRL unit errors.
XBRL_SCALE_FACTORS: tuple[float, ...] = (1e3, 1e6)  # Thousands/millions XBRL share tagging errors.
ANCHOR_LOG10_MAX_GAP: float = 0.5  # Validated count must sit within ~3.16x of NI/EPS anchor.


@dataclass(frozen=True)
class ShareBasis:
    """Immutable result of reconciling cover-page, diluted, split, and market share counts."""

    shares: float | None
    source: str
    uncertain: bool
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ShareReconcileInput:
    """Typed inputs for reconciling multi-source share counts onto today's quoted share basis."""

    ttm: Mapping[str, Any]
    share_classes: Sequence[ShareClass | Mapping[str, Any]] = ()
    market: MarketSnapshot | Mapping[str, Any] | None = None
    latest_period: date | None = None
    manual_override: float | None = None
    splits: Sequence[tuple[date | str, float]] = ()
    earnings_anchor: float | None = None


def corroborate_no_debt(
    debt: DebtResult,
    facts: CompanyFacts,
    ttm: Mapping[str, Any],
    cf: CashFlowResult | None,
) -> DebtResult:
    """Verify a zero-debt balance sheet against reported interest expense.

    Returns an updated DebtResult with a blocker when interest exceeds
    max($5M, 1% * |CFO|), keeping the financial gate UNVERIFIED, or a
    debt-free confirmation warning otherwise.
    """
    if not debt.no_debt_found:
        return debt
    interest = ttm.get("interest_expense")
    if not is_number(interest):
        annual = facts.annual(INTEREST_EXPENSE_CONCEPTS)
        if annual:
            interest = annual[max(annual)].value
    cfo = (
        float(cf.cfo.ttm)
        if cf is not None and cf.cfo is not None and is_number(cf.cfo.ttm)
        else 0.0
    )
    threshold = max(NO_DEBT_MIN_INTEREST_USD, NO_DEBT_CFO_INTEREST_RATIO * abs(cfo))
    if is_number(interest) and abs(float(interest)) > threshold:
        blocker = (
            f"No borrowings were found on the balance sheet, yet the company reports "
            f"{fmt_money(abs(float(interest)))} of interest. Locate the debt in footnotes "
            "or segment disclosures and enter total debt manually."
        )
        return replace(debt, blockers=(*debt.blockers, blocker))
    warning = (
        "No borrowings or finance-lease lines on the balance sheet and no material interest "
        "cost: treated as debt-free. Confirm there are no off-balance-sheet debt guarantees."
    )
    return replace(debt, warnings=(*debt.warnings, warning))


def price_below_per_share(price: float | None, cf0: float | None, eps0: float | None) -> bool:
    """Return True when annual CF0 or EPS exceeds share price (split or share-count error)."""
    if not is_number(price) or float(price) <= 0.0:
        return False
    px = float(price)
    return (is_number(cf0) and float(cf0) > px) or (is_number(eps0) and float(eps0) > px)


def _close_ratio(a: float, b: float, tol: float) -> bool:
    """Return True when positive values a and b agree within relative tolerance tol."""
    return b > 0.0 and abs(a / b - 1.0) <= tol


def _same_basis(a: float | None, b: float | None) -> bool:
    """Return True when two positive share counts lie within the [0.67x, 1.50x] band."""
    return (
        is_number(a)
        and is_number(b)
        and float(b) > 0.0
        and SAME_BASIS_LO <= float(a) / float(b) <= SAME_BASIS_HI
    )


def _class_share_count(item: ShareClass | Mapping[str, Any]) -> float:
    """Extract numeric share count from either a ShareClass dataclass or dict."""
    raw = item.shares if isinstance(item, ShareClass) else item.get("shares")
    return float(raw) if is_number(raw) else 0.0


def _market_implied_shares(market: MarketSnapshot | Mapping[str, Any] | None) -> float | None:
    """Compute or read market-implied shares (market_cap / price) from snapshot or dict."""
    if market is None:
        return None
    if isinstance(market, MarketSnapshot):
        return implied_shares(market.market_cap, market.price)
    direct = market.get("implied_shares")
    if is_number(direct) and float(direct) > 0.0:
        return float(direct)
    return implied_shares(market.get("market_cap"), market.get("price"))


def _resolve_earnings_anchor(data: ShareReconcileInput) -> float | None:
    """Return explicit NI/EPS share anchor or derive one from ttm net_income / eps_diluted."""
    if is_number(data.earnings_anchor) and float(data.earnings_anchor) > 0.0:
        return float(data.earnings_anchor)
    ni, eps = data.ttm.get("net_income"), data.ttm.get("eps_diluted")
    if is_number(ni) and is_number(eps) and float(eps) != 0.0:
        ratio = float(ni) / float(eps)
        return ratio if ratio > 0.0 else None
    return None


def _reconcile_split_or_scale(
    cover: float,
    diluted: float,
    splits: Sequence[tuple[date | str, float]],
    anchor: float | None,
    notes: list[str],
) -> tuple[float, str] | None:
    """Resolve mismatched cover vs diluted counts caused by stock splits or 1,000x XBRL scaling."""
    for _, factor in reversed(splits):
        if not is_number(factor) or float(factor) <= 0.0:
            continue
        k = float(factor)
        label = f"{k:g}-for-1 stock split" if k >= 1.0 else f"1-for-{1.0 / k:g} reverse split"
        if _close_ratio(cover * k, diluted, SPLIT_MATCH_TOL):
            notes.append(f"Cover-page share count predates a {label}; restated to current basis.")
            return max(cover * k, diluted), "cover-page shares restated for split / diluted"
        if _close_ratio(diluted * k, cover, SPLIT_MATCH_TOL):
            notes.append(f"Diluted share count predates a {label}; cover-page count is used.")
            return max(cover, diluted * k), "cover-page shares (post-split)"
    ratio = diluted / cover
    is_scale_err = any(
        _close_ratio(ratio, f, XBRL_SCALE_TOL) or _close_ratio(1.0 / ratio, f, XBRL_SCALE_TOL)
        for f in XBRL_SCALE_FACTORS
    )
    if is_scale_err and is_number(anchor) and float(anchor) > 0.0:
        anchor_f = float(anchor)
        cover_err = abs(math.log10(cover / anchor_f))
        diluted_err = abs(math.log10(diluted / anchor_f))
        good, bad = (cover, "diluted") if cover_err < diluted_err else (diluted, "cover-page")
        if min(cover_err, diluted_err) <= ANCHOR_LOG10_MAX_GAP:
            notes.append(
                f"The {bad} share count in XBRL is mis-scaled (>= 1,000x); "
                "the count matching net income / diluted EPS is used."
            )
            return good, "share count corroborated by net income / diluted EPS"
    return None


def _resolve_sec_cover_shares(data: ShareReconcileInput, notes: list[str]) -> float | None:
    """Sum all outstanding cover-page share classes or fall back to dated DEI cover shares."""
    positive_counts = [c for item in data.share_classes if (c := _class_share_count(item)) > 0.0]
    if len(positive_counts) >= 2:
        notes.append("Share count includes every class of common stock listed on the cover page.")
    if positive_counts:
        return sum(positive_counts)
    raw_cover = data.ttm.get("cover_shares")
    cover_dt = parse_date(data.ttm.get("cover_shares_date"))
    if (
        is_number(raw_cover)
        and float(raw_cover) > 0.0
        and cover_dt is not None
        and data.latest_period is not None
        and abs((cover_dt - data.latest_period).days) <= COVER_SHARES_MAX_GAP_DAYS
    ):
        return float(raw_cover)
    return None


def reconcile_share_count(data: ShareReconcileInput) -> ShareBasis:
    """Reconcile cover-page, diluted, split-adjusted, and market-implied share counts."""
    if is_number(data.manual_override) and float(data.manual_override) > 0.0:
        return ShareBasis(float(data.manual_override), "entered manually", False, ())
    notes: list[str] = []
    sec_cover = _resolve_sec_cover_shares(data, notes)
    raw_dil = data.ttm.get("diluted_shares")
    diluted = float(raw_dil) if is_number(raw_dil) and float(raw_dil) > 0.0 else None
    implied = _market_implied_shares(data.market)
    if implied is not None:
        pool = [implied] + [
            x for x in (sec_cover, diluted) if x is not None and _same_basis(x, implied)
        ]
        if sec_cover is not None and not _same_basis(sec_cover, implied):
            notes.append(
                "Cover-page share count differs from market-implied shares (market cap / price); "
                "using market-implied basis."
            )
        return ShareBasis(
            max(pool), "largest of same-basis SEC and market-implied shares", False, tuple(notes)
        )
    pool = [x for x in (sec_cover, diluted) if x is not None]
    if not pool:
        return ShareBasis(None, "unavailable", True, tuple(notes))
    if sec_cover is not None and diluted is not None and not _same_basis(sec_cover, diluted):
        resolved = _reconcile_split_or_scale(
            sec_cover, diluted, data.splits, _resolve_earnings_anchor(data), notes
        )
        if resolved is not None:
            return ShareBasis(resolved[0], resolved[1], False, tuple(notes))
        notes.append(
            "Cover-page and diluted share counts are on different bases; verify per-share values."
        )
        return ShareBasis(sec_cover, "cover-page shares (all classes)", True, tuple(notes))
    return ShareBasis(
        max(pool), "larger of cover-page and diluted weighted-average shares", False, tuple(notes)
    )


__all__ = [
    "NO_DEBT_CFO_INTEREST_RATIO",
    "NO_DEBT_MIN_INTEREST_USD",
    "ShareBasis",
    "ShareReconcileInput",
    "ValuationInput",
    "build_valuation_bundle",
    "corroborate_no_debt",
    "price_below_per_share",
    "reconcile_share_count",
]
