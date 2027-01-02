"""Pure filter, TreeRow, metadata, and detail-strip formatters for DividendsView."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from focused_financial.engine.config import DIVIDEND_MIN_YIELD
from focused_financial.engine.util import fmt_pct, is_number
from focused_financial.ui.widgets import ColumnSpec, TreeRow

PCT_SCALE: float = 100.0  # Convert between decimal yield (0.01) and UI percent input (1.0%).
DEFAULT_MIN_YIELD_PCT: float = DIVIDEND_MIN_YIELD * PCT_SCALE
FUND_OPTIONS: tuple[str, ...] = ("ALL", "SCHD", "VIG", "VYM")

DIVIDEND_COLS: tuple[ColumnSpec, ...] = (
    ColumnSpec("rank", "#", 45, "e", numeric=True),
    ColumnSpec("ticker", "Ticker", 70, "w"),
    ColumnSpec("name", "Company", 180, "w"),
    ColumnSpec("funds", "ETFs / Max Wt", 135, "w"),
    ColumnSpec("annual_dps", "Annual DPS", 85, "e", numeric=True),
    ColumnSpec("yield_pct", "Yield", 70, "e", numeric=True),
    ColumnSpec("basis", "Freq / Basis", 135, "w"),
    ColumnSpec("check_flag", "10-K Check", 85, "center"),
    ColumnSpec("decision", "Decision", 135, "w"),
    ColumnSpec("score", "Score", 60, "e", numeric=True),
    ColumnSpec("price", "Price", 75, "e", numeric=True),
    ColumnSpec("mos_price", "MoS Limit", 80, "e", numeric=True),
)


def _as_map(val: object) -> Mapping[str, Any]:
    """Narrow an untyped JSON object to a Mapping, defaulting to an empty dict."""
    return val if isinstance(val, Mapping) else {}


def _matches_dividend_filter(
    row: Mapping[str, Any],
    min_yield: float,
    fund_key: str,
    decision: str,
    query: str,
) -> bool:
    """Return True when one ranked dividend row satisfies all active filter criteria."""
    yld = row.get("dividend_yield")
    if min_yield > 0.0 and (not is_number(yld) or float(yld) < min_yield):
        return False
    if fund_key != "ALL":
        funds = {str(k).upper() for k in _as_map(row.get("dividend_funds"))}
        if fund_key not in funds:
            return False
    if decision != "ALL" and str(row.get("decision_code") or "") != decision:
        return False
    if not query:
        return True
    ticker = str(row.get("ticker") or "").lower()
    name = str(row.get("name") or "").lower()
    return query in ticker or query in name


def filter_dividend_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    min_yield: float = DIVIDEND_MIN_YIELD,
    fund: str = "ALL",
    query: str = "",
    decision: str = "ALL",
) -> list[dict[str, Any]]:
    """Filter ranked DIVIDEND rows by min yield, ETF membership, decision, and search text."""
    fund_key = (fund or "ALL").strip().upper()
    dec_key = (decision or "ALL").strip()
    q = (query or "").strip().lower()
    return [
        dict(row) for row in rows if _matches_dividend_filter(row, min_yield, fund_key, dec_key, q)
    ]


def parse_min_yield_pct(raw: str) -> float:
    """Parse user-entered minimum yield percent into a non-negative decimal ratio."""
    text = (raw or "").strip().replace("%", "")
    if not text:
        return 0.0
    try:
        val = float(text)
    except ValueError:
        return DIVIDEND_MIN_YIELD
    return max(0.0, val / PCT_SCALE) if is_number(val) else DIVIDEND_MIN_YIELD


def format_funds_cell(raw_funds: object, raw_weight: object) -> str:
    """Format ETF membership symbols and maximum weight (e.g. ``SCHD, VYM (4.2%)``)."""
    funds = sorted(str(k).upper() for k in _as_map(raw_funds))
    if not funds:
        return "\u2014"
    joined = ", ".join(funds)
    return f"{joined} ({float(raw_weight):.1f}%)" if is_number(raw_weight) else joined


def format_universe_meta(info: Mapping[str, Any] | None) -> tuple[str, list[dict[str, Any]]]:
    """Build N-PORT report date summary string and unmatched holdings list from cache."""
    if not isinstance(info, Mapping):
        return "No SCHD/VIG/VYM N-PORT holdings loaded yet.", []
    funds = [
        f"{f.get('symbol', '?')} ({f.get('period', '?')})"
        for f in (info.get("funds") or ())
        if isinstance(f, Mapping)
    ]
    refreshed = str(info.get("refreshed_at") or "")[:10]
    parts = ["N-PORT: " + ", ".join(funds)] if funds else ["N-PORT holdings loaded"]
    if refreshed:
        parts.append(f"refreshed {refreshed}")
    unmatched = [dict(item) for item in (info.get("unmatched") or ()) if isinstance(item, Mapping)]
    return " | ".join(parts), unmatched


def _fmt_price(val: object) -> str:
    """Format a per-share dollar value or return an em-dash."""
    return f"${float(val):,.2f}" if is_number(val) else "\u2014"


def _row_to_tree(row: Mapping[str, Any]) -> TreeRow:
    """Convert one ranked dividend summary dict into a sortable TreeRow."""
    ticker = str(row.get("ticker") or "")
    div = _as_map(row.get("dividend"))
    freq = str(div.get("frequency") or "").strip()
    basis = str(div.get("basis") or "").strip()
    freq_basis = f"{freq} ({basis})" if freq and basis else (basis or freq or "\u2014")
    check_flag = "WARN" if div.get("check") else ("OK" if div.get("sec") else "\u2014")
    annual, yld = row.get("dividend_annual"), row.get("dividend_yield")
    score, price, mos = row.get("score"), row.get("price"), row.get("mos_price")
    return TreeRow(
        row_id=ticker,
        values={
            "rank": str(row.get("rank") or "\u2014"),
            "ticker": ticker,
            "name": str(row.get("name") or ""),
            "funds": format_funds_cell(row.get("dividend_funds"), row.get("dividend_weight")),
            "annual_dps": _fmt_price(annual),
            "yield_pct": fmt_pct(yld, 2) if is_number(yld) else "\u2014",
            "basis": freq_basis,
            "check_flag": check_flag,
            "decision": str(row.get("decision_label") or row.get("decision_code") or ""),
            "score": f"{float(score):.1f}" if is_number(score) else "\u2014",
            "price": _fmt_price(price),
            "mos_price": _fmt_price(mos),
        },
        sort_values={
            "rank": row.get("rank"),
            "annual_dps": annual,
            "yield_pct": yld,
            "score": score,
            "price": price,
            "mos_price": mos,
        },
        tone=str(row.get("decision_tone") or "") or None,
    )


def dividend_tree_rows(rows: Sequence[Mapping[str, Any]]) -> list[TreeRow]:
    """Convert ranked dividend summary mappings into TreeRows."""
    return [_row_to_tree(row) for row in rows]


def format_dividend_detail(row: Mapping[str, Any] | None) -> str:
    """Format bottom detail-strip notes, specials, 10-K check, and yield price-note."""
    if not row:
        return "Select a holding to inspect dividend notes, special payouts, and 10-K cross-checks."
    div = _as_map(row.get("dividend"))
    raw_yld = row.get("dividend_yield")
    yld_str = fmt_pct(raw_yld, 2) if is_number(raw_yld) else "\u2014"
    head = (
        f"{row.get('ticker', '')} \u2014 {row.get('name', '')} | "
        f"Annual DPS: {_fmt_price(row.get('dividend_annual'))} | "
        f"Yield: {yld_str}"
    )
    lines = [head]
    if div.get("check"):
        lines.append(f"10-K Cross-Check Warning: {div['check']}")
    if div.get("price_note"):
        lines.append(f"Yield Price Note: {div['price_note']}")
    specials = [
        f"${float(s['amount']):.2f} ({s.get('date', '?')})"
        for s in (div.get("specials") or ())
        if isinstance(s, Mapping) and is_number(s.get("amount"))
    ]
    if specials:
        lines.append(f"Recent Special Dividends: {', '.join(specials)}")
    for note in div.get("notes") or ():
        if str(note).strip():
            lines.append(f"Note: {note}")
    return "\n".join(lines)


__all__ = [
    "DEFAULT_MIN_YIELD_PCT",
    "DIVIDEND_COLS",
    "FUND_OPTIONS",
    "PCT_SCALE",
    "dividend_tree_rows",
    "filter_dividend_rows",
    "format_dividend_detail",
    "format_funds_cell",
    "format_universe_meta",
    "parse_min_yield_pct",
]
