"""Pure filter model, TreeRow formatters, and batch progress formatters for RankingView."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from focused_financial.engine.batch import BatchProgress
from focused_financial.engine.util import fmt_pct, fmt_ratio, is_number
from focused_financial.ui.widgets import ColumnSpec, TreeRow

PCT_MAX: float = 100.0  # Upper percentage bound for ttk.Progressbar determinate scale.
SECONDS_PER_MINUTE: float = 60.0  # Format long batch ETA estimates in minutes + seconds.

UNIVERSE_OPTIONS: tuple[str, ...] = ("All Stored", "S&P 500")
DECISION_OPTIONS: tuple[str, ...] = (
    "ALL",
    "CANDIDATE",
    "WATCH_LIST",
    "DO_NOT_INVEST_YET",
    "DO_NOT_INVEST",
)

RANKING_COLS: tuple[ColumnSpec, ...] = (
    ColumnSpec("rank", "#", 45, "e", numeric=True),
    ColumnSpec("ticker", "Ticker", 70, "w"),
    ColumnSpec("name", "Company", 190, "w"),
    ColumnSpec("decision", "Decision", 145, "w"),
    ColumnSpec("score", "Score", 60, "e", numeric=True),
    ColumnSpec("debt_fcf", "Debt/FCF", 75, "e", numeric=True),
    ColumnSpec("price", "Price", 75, "e", numeric=True),
    ColumnSpec("base_value", "Base Val", 80, "e", numeric=True),
    ColumnSpec("mos_price", "MoS Limit", 80, "e", numeric=True),
    ColumnSpec("discount", "Discount", 75, "e", numeric=True),
    ColumnSpec("yield_pct", "Yield", 65, "e", numeric=True),
    ColumnSpec("sector", "Sector", 125, "w"),
    ColumnSpec("judgment", "Judgment / Due", 125, "w"),
)


@dataclass(frozen=True)
class RankingFilter:
    """Immutable multi-criteria filter state for the Ranking & Batch Screener table."""

    query: str = ""
    universe: str = "ALL"
    decision: str = "ALL"
    sector: str = "ALL"
    exclude_commodity: bool = False
    reviewed_only: bool = False
    review_due_only: bool = False


def _matches_scope(row: Mapping[str, Any], flt: RankingFilter) -> bool:
    """Check universe, decision code, sector, and commodity-exclusion criteria."""
    if flt.universe == "SP500" and not row.get("in_sp500"):
        return False
    if flt.decision != "ALL" and str(row.get("decision_code") or "") != flt.decision:
        return False
    if flt.sector != "ALL" and str(row.get("sector") or "") != flt.sector:
        return False
    return not (flt.exclude_commodity and row.get("commodity"))


def _matches_qualitative(row: Mapping[str, Any], flt: RankingFilter, query: str) -> bool:
    """Check qualitative review status, review-due status, and ticker/name search text."""
    raw_j = row.get("judgment")
    judgment: Mapping[str, Any] = raw_j if isinstance(raw_j, Mapping) else {}
    if flt.reviewed_only and not judgment.get("reviewed"):
        return False
    if flt.review_due_only and not judgment.get("due"):
        return False
    if not query:
        return True
    ticker = str(row.get("ticker") or "").lower()
    name = str(row.get("name") or "").lower()
    return query in ticker or query in name


def filter_ranked_rows(
    rows: Sequence[Mapping[str, Any]], flt: RankingFilter
) -> list[dict[str, Any]]:
    """Filter ranked analysis summary rows deterministically according to ``flt``."""
    query = flt.query.strip().lower()
    return [
        dict(row)
        for row in rows
        if _matches_scope(row, flt) and _matches_qualitative(row, flt, query)
    ]


def collect_sectors(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """Return sorted unique sector names prefixed with ``ALL`` for the filter combobox."""
    sectors = sorted({str(r["sector"]).strip() for r in rows if str(r.get("sector") or "").strip()})
    return ["ALL", *sectors]


def _fmt_price(val: object) -> str:
    """Format a dollar per-share value or return an em-dash."""
    return f"${float(val):,.2f}" if is_number(val) else "\u2014"


def format_judgment_cell(raw_judgment: object) -> str:
    """Format qualitative review average, Part A fail flag, or due marker for one table cell."""
    if not isinstance(raw_judgment, Mapping) or not raw_judgment.get("reviewed"):
        return "\u2014"
    if raw_judgment.get("failed"):
        return "FAIL (1/5)"
    avg = raw_judgment.get("average")
    base = f"{float(avg):.1f}/5" if is_number(avg) else "Reviewed"
    return f"{base} [DUE]" if raw_judgment.get("due") else base


def _row_to_tree(row: Mapping[str, Any]) -> TreeRow:
    """Convert one enriched ranked summary mapping into a sortable TreeRow."""
    ticker = str(row.get("ticker") or "")
    score, debt_fcf = row.get("score"), row.get("debt_fcf")
    price, base_v, mos_v = row.get("price"), row.get("base_value"), row.get("mos_price")
    disc, yld = row.get("discount_to_base"), row.get("dividend_yield")
    return TreeRow(
        row_id=ticker,
        values={
            "rank": str(row.get("rank") or "\u2014"),
            "ticker": ticker,
            "name": str(row.get("name") or ""),
            "decision": str(row.get("decision_label") or row.get("decision_code") or ""),
            "score": f"{float(score):.1f}" if is_number(score) else "\u2014",
            "debt_fcf": fmt_ratio(debt_fcf),
            "price": _fmt_price(price),
            "base_value": _fmt_price(base_v),
            "mos_price": _fmt_price(mos_v),
            "discount": fmt_pct(disc, 1) if is_number(disc) else "\u2014",
            "yield_pct": fmt_pct(yld, 2) if is_number(yld) else "\u2014",
            "sector": str(row.get("sector") or "\u2014"),
            "judgment": format_judgment_cell(row.get("judgment")),
        },
        sort_values={
            "rank": row.get("rank"),
            "score": score,
            "debt_fcf": debt_fcf,
            "price": price,
            "base_value": base_v,
            "mos_price": mos_v,
            "discount": disc,
            "yield_pct": yld,
        },
        tone=str(row.get("decision_tone") or "") or None,
    )


def ranked_tree_rows(rows: Sequence[Mapping[str, Any]]) -> list[TreeRow]:
    """Convert a sequence of ranked summary dicts into TreeRow entries."""
    return [_row_to_tree(row) for row in rows]


def _format_eta(seconds: float | None) -> str:
    """Format an optional ETA duration in seconds into a compact human-readable label."""
    if seconds is None or seconds < 0.0:
        return "ETA --"
    if seconds < SECONDS_PER_MINUTE:
        return f"ETA {int(round(seconds))}s"
    mins, secs = divmod(int(round(seconds)), int(SECONDS_PER_MINUTE))
    return f"ETA {mins}m {secs:02d}s"


def format_batch_status(snap: BatchProgress) -> tuple[float, str]:
    """Build ``(percent_complete, status_line)`` from a thread-safe ``BatchProgress`` snapshot."""
    pct = (snap.done / snap.total) * PCT_MAX if snap.total > 0 else PCT_MAX
    counts = (
        f"{snap.done}/{snap.total} "
        f"(new {snap.analyzed}, reused {snap.reused}, failed {snap.failed})"
    )
    if snap.cancelled:
        return pct, f"Batch stopped at {counts}."
    if snap.current:
        return pct, f"Screening {counts} \u2014 {snap.current} ({_format_eta(snap.eta_seconds())})"
    return pct, f"Batch complete: {counts}."


__all__ = [
    "DECISION_OPTIONS",
    "RANKING_COLS",
    "UNIVERSE_OPTIONS",
    "RankingFilter",
    "collect_sectors",
    "filter_ranked_rows",
    "format_batch_status",
    "format_judgment_cell",
    "ranked_tree_rows",
]
