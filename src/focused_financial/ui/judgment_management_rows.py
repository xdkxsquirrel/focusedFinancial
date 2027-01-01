"""Pure view-model row builders and parsers for JudgmentPanel and ManagementPanel."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from focused_financial.engine.judgment import (
    CONVICTION,
    REVIEW_EVENT_TAGS,
    SCORES,
    TRENDS,
    direction_indicators,
    one_dollar_test,
    summarize_reviews,
)
from focused_financial.engine.listing import JUDGMENT_FAIL_LABEL
from focused_financial.engine.util import fmt_money, is_number
from focused_financial.ui.widgets import ColumnSpec, TreeRow

MAX_THESIS_PREVIEW: int = 90  # Character cap for history table thesis summary column.

SCORE_OPTIONS: tuple[str, ...] = ("", *(f"{k} - {v}" for k, v in SCORES.items()))
TREND_OPTIONS: tuple[str, ...] = ("", *TRENDS)
CONVICTION_OPTIONS: tuple[str, ...] = ("", *CONVICTION)
ARROWS: dict[str, str] = {"up": "\u2191", "flat": "\u2192", "down": "\u2193"}

INDICATOR_COLS: tuple[ColumnSpec, ...] = (
    ColumnSpec("label", "Indicator", 180, "w"),
    ColumnSpec("direction", "Dir", 55, "center"),
    ColumnSpec("value", "Observed Trend", 240, "w"),
    ColumnSpec("signal", "Owner Signal", 110, "center"),
)
HISTORY_COLS: tuple[ColumnSpec, ...] = (
    ColumnSpec("reviewed_at", "Reviewed", 100, "center"),
    ColumnSpec("average", "Avg", 55, "e", numeric=True),
    ColumnSpec("management", "Mgmt", 60, "e", numeric=True),
    ColumnSpec("direction", "Dir", 50, "center"),
    ColumnSpec("conviction", "Conviction", 85, "center"),
    ColumnSpec("status", "Flags", 145, "w"),
    ColumnSpec("thesis", "Thesis / Triggers", 240, "w"),
)
EVENT_COLS: tuple[ColumnSpec, ...] = (
    ColumnSpec("date", "Filed", 95, "center"),
    ColumnSpec("form", "Form", 65, "center"),
    ColumnSpec("items", "Items", 70, "center"),
    ColumnSpec("tags", "Tags", 150, "w"),
    ColumnSpec("summary", "Summary", 360, "w"),
)
TRADE_COLS: tuple[ColumnSpec, ...] = (
    ColumnSpec("date", "Date", 95, "center"),
    ColumnSpec("kind", "Type", 125, "w"),
    ColumnSpec("name", "Insider", 155, "w"),
    ColumnSpec("role", "Role", 130, "w"),
    ColumnSpec("shares", "Shares", 85, "e", numeric=True),
    ColumnSpec("price", "Price", 75, "e", numeric=True),
    ColumnSpec("value", "Value", 95, "e", numeric=True),
)
PVP_COLS: tuple[ColumnSpec, ...] = (
    ColumnSpec("year_end", "FY End", 95, "center"),
    ColumnSpec("peo", "PEO", 145, "w"),
    ColumnSpec("peo_total", "PEO Total", 95, "e", numeric=True),
    ColumnSpec("peo_paid", "PEO Paid", 95, "e", numeric=True),
    ColumnSpec("neo_paid", "NEO Avg Paid", 95, "e", numeric=True),
    ColumnSpec("tsr", "Co. TSR", 75, "e", numeric=True),
    ColumnSpec("peer_tsr", "Peer TSR", 75, "e", numeric=True),
    ColumnSpec("net_income", "Net Income", 95, "e", numeric=True),
)


def banner_state(summary: Mapping[str, Any]) -> tuple[str, str, str]:
    """Return ``(badge_text, tone, detail_text)`` for a summarized review payload."""
    if not summary.get("reviewed"):
        return "UNREVIEWED", "info", "No qualitative reviews saved yet."
    if summary.get("failed"):
        failed = ", ".join(str(item) for item in summary["failed"])
        return JUDGMENT_FAIL_LABEL, "fail", f"Failing 1/5 rating: {failed}."
    if summary.get("due"):
        reasons = " | ".join(str(r) for r in (summary.get("due_reasons") or ()))
        return "REVIEW DUE", "warn", reasons
    latest_dt = str(summary.get("reviewed_at") or "")[:10]
    return f"REVIEWED ({summary['count']})", "pass", f"Latest review {latest_dt} is current."


def analysis_basis(result: Mapping[str, Any]) -> str:
    """Extract canonical ``financial|governance`` filing basis from an analysis payload."""
    raw = result.get("basis")
    if isinstance(raw, Mapping):
        return f"{raw.get('financial', '')}|{raw.get('governance', '')}"
    return str(raw or "")


def compute_one_dollar(result: Mapping[str, Any]) -> dict[str, Any]:
    """Compute Buffett's retained-earnings one-dollar test from stored analysis data."""
    annual = [r for r in (result.get("annual") or ()) if isinstance(r, Mapping)]
    raw_market = result.get("market")
    market: Mapping[str, Any] = raw_market if isinstance(raw_market, Mapping) else {}
    raw_end = market.get("market_cap")
    mcap_end = float(raw_end) if is_number(raw_end) else None
    if mcap_end is None and annual and is_number(result.get("price")):
        sh_now = annual[0].get("diluted_shares")
        if is_number(sh_now):
            mcap_end = float(result["price"]) * float(sh_now)
    history = result.get("price_history") or ()
    mcap_start: float | None = None
    if annual and history:
        first, sh_old = history[0], annual[-1].get("diluted_shares")
        if (
            isinstance(first, Sequence)
            and not isinstance(first, (str, bytes))
            and len(first) >= 2
            and is_number(first[1])
            and is_number(sh_old)
        ):
            mcap_start = float(first[1]) * float(sh_old)
    return one_dollar_test(annual, mcap_start, mcap_end)


def parse_triggers_text(raw: str) -> list[dict[str, Any]]:
    """Parse multi-line trigger text into ``{text, hit}`` entries (``[x]`` marks hit)."""
    triggers: list[dict[str, Any]] = []
    for line in raw.splitlines():
        cleaned = line.strip()
        if not cleaned:
            continue
        lower = cleaned.lower()
        if lower.startswith("[x]"):
            text, hit = cleaned[3:].strip(), True
        elif lower.startswith("[ ]"):
            text, hit = cleaned[3:].strip(), False
        else:
            text, hit = cleaned, False
        if text:
            triggers.append({"text": text, "hit": hit})
    return triggers


def score_token(raw: str) -> str:
    """Extract leading numeric code from a combobox label while preserving invalid raw input."""
    text = raw.strip()
    return text.split(" - ", 1)[0].strip() if " - " in text else text


def indicator_rows(result: Mapping[str, Any]) -> list[TreeRow]:
    """Build direction-indicator TreeRows from an analysis dictionary."""
    rows: list[TreeRow] = []
    for ind in direction_indicators(result):
        good = ind["good"]
        signal = "Favorable" if good is True else ("Unfavorable" if good is False else "Neutral")
        tone = "pass" if good is True else ("fail" if good is False else "info")
        rows.append(
            TreeRow(
                row_id=str(ind["key"]),
                values={
                    "label": ind["label"],
                    "direction": ARROWS.get(str(ind["trend"]), "\u2014"),
                    "value": ind["value"],
                    "signal": signal,
                },
                tone=tone,
            )
        )
    return rows


def history_row(review: Mapping[str, Any]) -> TreeRow:
    """Format one stored append-only qualitative review for the history Treeview."""
    summary = summarize_reviews([review])
    raw_data = review.get("data")
    data: Mapping[str, Any] = raw_data if isinstance(raw_data, Mapping) else review
    failed = summary.get("failed") or ()
    hits = len(
        [t for t in (data.get("triggers") or ()) if isinstance(t, Mapping) and bool(t.get("hit"))]
    )
    flags = ", ".join(failed) if failed else (f"{hits} trigger hit" if hits else "OK")
    thesis = str(data.get("thesis") or "").replace("\n", " ").strip()
    preview = thesis[:MAX_THESIS_PREVIEW] + "\u2026" if len(thesis) > MAX_THESIS_PREVIEW else thesis
    avg, mgmt = summary.get("average"), summary.get("management")
    return TreeRow(
        row_id=str(review.get("id", "")),
        values={
            "reviewed_at": str(review.get("reviewed_at") or "")[:10],
            "average": f"{avg:.2f}" if is_number(avg) else "\u2014",
            "management": f"{mgmt:.2f}" if is_number(mgmt) else "\u2014",
            "direction": ARROWS.get(str(summary.get("direction") or ""), "\u2014"),
            "conviction": str(summary.get("conviction") or "\u2014"),
            "status": flags,
            "thesis": preview,
        },
        sort_values={"average": avg, "management": mgmt},
        tone="fail" if failed else ("warn" if hits else None),
    )


def fmt_num(val: object, prefix: str = "$") -> str:
    """Format finite numeric values cleanly or return an em-dash."""
    if not is_number(val):
        return "\u2014"
    return f"{prefix}{float(val):,.2f}" if prefix else f"{float(val):,.0f}"


def event_rows(events: Sequence[Mapping[str, Any]]) -> list[TreeRow]:
    """Convert 5-year 8-K events into color-coded TreeRows."""
    rows: list[TreeRow] = []
    for idx, ev in enumerate(events):
        tags = [str(t) for t in (ev.get("tags") or ())]
        tone: str | None = None
        if any(t in {"Restatement", "Auditor change"} for t in tags):
            tone = "fail"
        elif any(t in REVIEW_EVENT_TAGS for t in tags):
            tone = "warn"
        rows.append(
            TreeRow(
                row_id=f"ev-{idx}",
                values={
                    "date": str(ev.get("date") or "\u2014"),
                    "form": str(ev.get("form") or "8-K"),
                    "items": ", ".join(str(i) for i in (ev.get("items") or ())),
                    "tags": ", ".join(tags),
                    "summary": str(ev.get("summary") or ""),
                },
                tone=tone,
            )
        )
    return rows


def trade_rows(insiders: Mapping[str, Any] | None) -> list[TreeRow]:
    """Combine 12-month Form 4 purchases and sales sorted newest-first."""
    if not isinstance(insiders, Mapping):
        return []
    combined: list[tuple[str, str, Mapping[str, Any], str]] = [
        (str(t.get("date") or ""), "Open-Market Buy", t, "pass")
        for t in (insiders.get("purchases") or ())
        if isinstance(t, Mapping)
    ]
    for trade in insiders.get("sales") or ():
        if isinstance(trade, Mapping):
            is_plan = bool(trade.get("plan"))
            label = "10b5-1 Sale" if is_plan else "Discretionary Sale"
            tone = "info" if is_plan else "warn"
            combined.append((str(trade.get("date") or ""), label, trade, tone))
    combined.sort(key=lambda item: item[0], reverse=True)
    return [
        TreeRow(
            row_id=f"tr-{idx}",
            values={
                "date": dt or "\u2014",
                "kind": label,
                "name": str(t.get("name") or "\u2014"),
                "role": str(t.get("role") or "\u2014"),
                "shares": fmt_num(t.get("shares"), prefix=""),
                "price": fmt_num(t.get("price")),
                "value": fmt_money(t.get("value")),
            },
            sort_values={
                "shares": t.get("shares"),
                "price": t.get("price"),
                "value": t.get("value"),
            },
            tone=tone,
        )
        for idx, (dt, label, t, tone) in enumerate(combined)
    ]


def pvp_rows(pvp: Sequence[Mapping[str, Any]]) -> list[TreeRow]:
    """Flatten DEF 14A iXBRL Pay-versus-Performance rows for tabular display."""
    rows: list[TreeRow] = []
    for idx, yr in enumerate(pvp):
        peos = [p for p in (yr.get("peos") or ()) if isinstance(p, Mapping)] or [{}]
        for p_idx, peo in enumerate(peos):
            rows.append(
                TreeRow(
                    row_id=f"pvp-{idx}-{p_idx}",
                    values={
                        "year_end": str(yr.get("year_end") or "\u2014"),
                        "peo": str(peo.get("name") or "\u2014"),
                        "peo_total": fmt_money(peo.get("total")),
                        "peo_paid": fmt_money(peo.get("paid")),
                        "neo_paid": fmt_money(yr.get("neo_paid")),
                        "tsr": fmt_num(yr.get("tsr")),
                        "peer_tsr": fmt_num(yr.get("peer_tsr")),
                        "net_income": fmt_money(yr.get("net_income")),
                    },
                    sort_values={
                        "peo_total": peo.get("total"),
                        "peo_paid": peo.get("paid"),
                        "neo_paid": yr.get("neo_paid"),
                        "tsr": yr.get("tsr"),
                        "peer_tsr": yr.get("peer_tsr"),
                        "net_income": yr.get("net_income"),
                    },
                )
            )
    return rows
