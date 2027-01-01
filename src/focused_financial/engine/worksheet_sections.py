"""Section builders and formatting helpers for the Section 15 Markdown worksheet."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from focused_financial.engine import judgment
from focused_financial.engine.util import fmt_money, fmt_pct, is_number

PASSING_QUALITATIVE_SCORE: int = 3  # Minimum 1-5 score (>= 3) checking off a worksheet box.
MAX_ROIC_YEARS: int = 5  # Display up to 5 latest fiscal years of ROIC on the one-page sheet.
MAX_GOV_SIGNALS: int = 6  # Cap distinct governance evidence lines to keep export concise.
MAX_NOTE_WIDTH: int = 150  # Truncation width for qualitative notes inside the checklist block.
MOAT_NOTE_WIDTH: int = 90  # Shorter note width for MOAT line sharing space with ROIC summary.
ORDINARY_GATE_KINDS: frozenset[str] = frozenset({"ordinary", "insurer", "financial"})

ARROWS: dict[str, str] = {"up": "\u2191", "flat": "\u2192", "down": "\u2193"}


def review_payload(latest: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """Return the qualitative review body from either a wrapped or direct review mapping."""
    if not latest:
        return None
    nested = latest.get("data")
    return nested if isinstance(nested, Mapping) else latest


def fmt_price(value: object) -> str:
    """Format a per-share dollar figure to 2 decimal places or 'n/a'."""
    return f"${float(value):,.2f}" if is_number(value) else "n/a"


def fmt_rating(jr: Mapping[str, Any] | None, key: str) -> str:
    """Format a qualitative dimension score and optional trend arrow (e.g. '4/5 Good ↑')."""
    entry = ((jr or {}).get("ratings") or {}).get(key) or {}
    raw_score = entry.get("score")
    if not is_number(raw_score):
        return ""
    score = int(raw_score)
    label = judgment.SCORES.get(score, str(score))
    trend = str(entry.get("trend") or "")
    arrow = f" {ARROWS[trend]}" if trend in ARROWS else ""
    return f"{score}/5 {label}{arrow}"


def fmt_note(jr: Mapping[str, Any] | None, key: str, width: int = MAX_NOTE_WIDTH) -> str:
    """Return single-line word-truncated qualitative note text for a dimension key."""
    raw = (((jr or {}).get("ratings") or {}).get(key) or {}).get("note") or ""
    note = " ".join(str(raw).split())
    return note if len(note) <= width else note[:width].rsplit(" ", 1)[0] + "\u2026"


def check_box(jr: Mapping[str, Any] | None, *keys: str) -> str:
    """Return 'x' when every requested dimension is rated >= PASSING_QUALITATIVE_SCORE."""
    ratings = (jr or {}).get("ratings") or {}
    scores = [(ratings.get(k) or {}).get("score") for k in keys]
    passed = bool(scores) and all(
        is_number(s) and int(s) >= PASSING_QUALITATIVE_SCORE for s in scores
    )
    return "x" if passed else " "


def _growth_lines(big5: Sequence[Mapping[str, Any]]) -> list[str]:
    """Render Big Five multi-horizon growth rows, flagging cells below 10% with '*'."""
    lines: list[str] = []
    for row in big5:
        cells: list[str] = []
        for cell in row.get("cells") or ():
            val = cell.get("value")
            if is_number(val):
                flag = "" if cell.get("meets") else "*"
                cells.append(f"{cell['years']}y {fmt_pct(val)}{flag}")
            else:
                cells.append(f"{cell['years']}y {cell.get('note') or 'n/a'}")
        lines.append(
            f"                {row.get('label', row.get('key', ''))}: " + " | ".join(cells)
        )
    return lines


def _management_lines(jr: Mapping[str, Any]) -> list[str]:
    """Render pre-filled B5 management ratings, notes, and S1 business direction."""
    keys = judgment.MANAGEMENT_KEYS
    labels = {d["key"]: d["label"] for d in judgment.DIMENSIONS}
    top = "  ".join(f"{labels[k]}: {fmt_rating(jr, k) or 'n/a'}" for k in keys[:2])
    bot = "  ".join(f"{labels[k]}: {fmt_rating(jr, k) or 'n/a'}" for k in keys[2:])
    lines = [f"[{check_box(jr, *keys)}] MGMT      {top}", f"              {bot}"]
    for key in keys:
        if note := fmt_note(jr, key):
            lines.append(f"              {labels[key]}: {note}")
    if direction := fmt_rating(jr, "business_direction"):
        dir_note = fmt_note(jr, "business_direction")
        lines.append(f"              Where the business is going: {direction} {dir_note}".rstrip())
    return lines


def _filings_period_line(filings: Mapping[str, Any]) -> str:
    """Summarize 10-K, 10-Q, and proxy filing period dates on one header line."""
    tenk = filings.get("10-K") or {}
    tenq = filings.get("10-Q") or {}
    prx = filings.get("DEF 14A") or {}
    return (
        f"10-K {tenk.get('report_date', 'n/a')} (filed {tenk.get('filing_date', 'n/a')}); "
        f"10-Q {tenq.get('report_date', 'n/a')}; proxy filed {prx.get('filing_date', 'n/a')}"
    )


def header_lines(result: Mapping[str, Any], reviewed: str) -> list[str]:
    """Render Markdown title, provenance banner, decision summary, and filing header."""
    analyzed = str(result.get("analyzed_at") or "")
    day, stamp = analyzed[:10] or "n/a", analyzed[:16].replace("T", " ") or "n/a"
    dec = result.get("decision") or {}
    cls = result.get("classification") or {}
    kind = str(cls.get("kind") or "ordinary")
    scope = "standard nonfinancial model" if kind == "ordinary" else "adapted model (Section 7.6)"
    r_note = (
        f"judgment fields come from your review of {reviewed}. "
        if reviewed
        else "judgment fields are blank. "
    )
    reasons = " ".join(str(r) for r in (dec.get("reasons") or ()))
    return [
        f"# {result.get('name', '')} ({result.get('ticker', '')}): screening worksheet, {day}",
        "",
        f"Generated by Focused Financial from SEC filings on {stamp} UTC. Automated fields are "
        f"filled in; {r_note}Preliminary screen, not a completed B1-B12 qualification.",
        "",
        f"**Decision: {dec.get('label', 'n/a')}.** {reasons}".rstrip(),
        "",
        "```",
        f"COMPANY: {result.get('name', '')}  TICKER: {result.get('ticker', '')}  DATE: {day}",
        f"FILINGS / PERIODS: {_filings_period_line(result.get('filings') or {})}",
        "CURRENCY / UNITS: USD",
        f"SCOPE: {cls.get('label', kind)} — {scope}",
        "",
    ]


def quality_lines(result: Mapping[str, Any], jr: Mapping[str, Any] | None) -> list[str]:
    """Render MEANING, MOAT + 5-year ROIC summary, and BIG FIVE growth rows."""
    roic_rows = [r for r in (result.get("roic") or ()) if is_number(r.get("roic"))]
    roic_txt = (
        ", ".join(f"FY{r['fiscal_year']} {fmt_pct(r['roic'])}" for r in roic_rows[:MAX_ROIC_YEARS])
        or "n/a"
    )
    m_rate = fmt_rating(jr, "meaning")
    m_body = f"{m_rate} {fmt_note(jr, 'meaning')}".strip() if m_rate else "____________"
    moat_r = fmt_rating(jr, "moat")
    moat_body = f"{moat_r} {fmt_note(jr, 'moat', MOAT_NOTE_WIDTH)}".strip() if moat_r else "______"
    return [
        f"[{check_box(jr, 'meaning')}] MEANING   2-3 sentence view: {m_body}",
        f"[{check_box(jr, 'moat')}] MOAT      Evidence: {moat_body}  "
        f"ROIC (5y): {roic_txt}  WACC: ___%",
        "[ ] BIG FIVE  Sales/EPS/equity/FCF over 10/5/3/1y (* = below Town's 10%)",
        *_growth_lines(result.get("big_five") or ()),
        "              Town screens missed, distortions, and explanations: ________",
    ]


def financial_gate_lines(result: Mapping[str, Any]) -> list[str]:
    """Render Section 7.7 Financial-Strength gate (ordinary debt/FCF or REIT/Bank tests)."""
    fin = result.get("financial_gate") or {}
    status = str(fin.get("status") or "UNVERIFIED")
    kind = str(fin.get("kind") or (result.get("classification") or {}).get("kind") or "ordinary")
    debt, fcf = fin.get("debt") or {}, fin.get("fcf") or {}
    cfo_raw = fcf.get("cfo")
    cfo = cfo_raw.get("ttm") if isinstance(cfo_raw, Mapping) else cfo_raw
    lines = [f"[{'x' if status == 'PASS' else ' '}] FINANCIAL-STRENGTH GATE (Sec 7.7): {status}"]
    if kind in ORDINARY_GATE_KINDS:
        ratio = f"{float(fin['ratio']):.4f}" if is_number(fin.get("ratio")) else "n/a"
        win = (fcf.get("window") or {}).get("description", "n/a")
        lines.append(
            f"              Ordinary: debt {fmt_money(debt.get('total'))} / "
            f"TTM FCF {fmt_money(fcf.get('value'))} = {ratio} years (must <= 4)"
        )
        lines.append(
            f"              FCF: CFO {fmt_money(cfo)} - capex "
            f"{fmt_money(fcf.get('capex_total'))} - adjustments ___"
        )
        lines.append(
            f"              Debt as of {debt.get('as_of', 'n/a')} "
            f"({debt.get('source', 'n/a')}); TTM: {win}"
        )
        for ln in debt.get("lines") or ():
            note = f" ({ln['note']})" if ln.get("note") else ""
            lines.append(f"                debt line: {ln['label']} {fmt_money(ln['value'])}{note}")
    else:
        for test in fin.get("tests") or ():
            lines.append(
                f"              {test['id']} {test['label']}: {test['value']} "
                f"(req {test['requirement']}) -> {test['status']}"
            )
    lines.extend(f"              UNVERIFIED because: {b}" for b in (fin.get("blockers") or ()))
    lines.append("              FAIL or UNVERIFIED: NO new purchase, addition, or reinvestment")
    return lines


def governance_lines(result: Mapping[str, Any]) -> list[str]:
    """Render Section 6.1 Governance gate status, share classes, and top signals."""
    gov = result.get("governance_gate") or {}
    status = str(gov.get("status") or "UNVERIFIED")
    details = gov.get("details") or {}
    lines = [
        f"[{'x' if status == 'PASS' else ' '}] GOVERNANCE GATE (Sec 6.1): {status}",
        f"              {gov.get('headline', '')}",
    ]
    for cls in details.get("share_classes") or ():
        listed = (
            "" if cls.get("listed") is None else (" (listed)" if cls["listed"] else " (unlisted)")
        )
        shares = f"{float(cls['shares']):,.0f}" if is_number(cls.get("shares")) else "n/a"
        lines.append(f"                class: {cls['label']} — {shares} shares{listed}")
    sigs = [
        f"                evidence ({s['source']}): {s['label']}"
        + (f" — {s['detail']}" if s.get("detail") else "")
        for s in (details.get("signals") or ())
        if s.get("strength") != "info" and s.get("counted", True)
    ]
    lines.extend(list(dict.fromkeys(sigs))[:MAX_GOV_SIGNALS])
    return lines


def research_lines(result: Mapping[str, Any], jr: Mapping[str, Any] | None) -> list[str]:
    """Render DEBT, MGMT, EARNINGS, and triggered Section 14 red-flag prompts."""
    prompts = result.get("research") or ()
    by_id = {str(p.get("id") or ""): p for p in prompts}
    flagged = [
        f"{p['label']} ({p.get('value', 'n/a')})"
        for p in prompts
        if p.get("status") == "investigate"
    ]
    flags_txt = "; ".join(flagged) if flagged else "none triggered"
    mgmt = _management_lines(jr) if jr else ["[ ] MGMT      Candid letters? __  Insider own. ___%"]
    cash = fmt_money((result.get("ttm") or {}).get("cash"))
    town_debt = by_id.get("town_debt", {}).get("value", "n/a")
    cov = by_id.get("interest_coverage", {}).get("value", "n/a")
    sbc = by_id.get("sbc", {}).get("value", "n/a")
    shares = by_id.get("share_count", {}).get("value", "n/a")
    return [
        f"[ ] DEBT      Usable cash {cash}  Town LT debt/FCF {town_debt}  EBIT/int {cov}",
        *mgmt,
        f"[ ] EARNINGS  SBC/CFO {sbc}; shares {shares}",
        f"              RED FLAGS (Sec 14): {flags_txt}",
        "",
    ]
