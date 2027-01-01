"""One-page Section 15 Markdown screening worksheet exporter."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from focused_financial.engine import judgment
from focused_financial.engine.util import fmt_pct, is_number
from focused_financial.engine.worksheet_sections import (
    ARROWS,
    financial_gate_lines,
    fmt_price,
    governance_lines,
    header_lines,
    quality_lines,
    research_lines,
    review_payload,
)


def _town_line(town: Mapping[str, Any]) -> str | None:
    """Render the Phil Town Sticker Price and Payback Time cross-check line when applicable."""
    if not town.get("applicable"):
        return None
    pb = town.get("payback_years") if town.get("payback_years") is not None else town.get("payback")
    pb_txt = f"{float(pb):.1f}y" if is_number(pb) else "n/a"
    pe_txt = f"{float(town.get('future_pe') or 0):.1f}"
    return (
        f"  Town: EPS {fmt_price(town.get('eps0'))}  g {fmt_pct(town.get('growth'))}  "
        f"PE {pe_txt}  Sticker {fmt_price(town.get('sticker'))}  "
        f"50% MOS {fmt_price(town.get('mos_price'))}  Payback {pb_txt}"
    )


def _valuation_policy_lines(val: Mapping[str, Any]) -> list[str]:
    """Render Valuation policy, base inputs, share basis, Bear/Base/Bull, and Town cross-check."""
    scen = val.get("scenarios") or {}
    base_in = (val.get("scenarios_input") or {}).get("base") or {}
    shares = val.get("shares")
    sh_txt = (
        f"{float(shares):,.0f} ({val.get('shares_source', 'n/a')})" if is_number(shares) else "n/a"
    )
    lines = [
        "VALUATION POLICY (chosen BEFORE comparing with price)",
        f"  Primary model: {val.get('model_label', 'n/a')}  "
        f"Required discount: {val.get('policy_label', 'n/a')}",
    ]
    if base_in:
        lines.append(
            f"  Base inputs: CF0 {fmt_price(base_in.get('cf0'))}/sh, "
            f"g {fmt_pct(base_in.get('g1'))}/{fmt_pct(base_in.get('g2'))}, "
            f"tg {fmt_pct(base_in.get('tg'))}, r {fmt_pct(base_in.get('rate'))}"
        )
    bear = fmt_price((scen.get("bear") or {}).get("value"))
    base = fmt_price((scen.get("base") or {}).get("value"))
    bull = fmt_price((scen.get("bull") or {}).get("value"))
    term = fmt_pct((scen.get("base") or {}).get("terminal_share"))
    lines.extend(
        [f"  Shares: {sh_txt}", f"  Bear {bear}  Base {base}  Bull {bull}  Terminal share: {term}"]
    )
    if town_txt := _town_line(val.get("town") or {}):
        lines.append(town_txt)
    return lines


def _price_and_reverse_dcf_lines(result: Mapping[str, Any]) -> list[str]:
    """Render price comparison, gate summary, conditional buy limit, and Reverse DCF."""
    val = result.get("valuation") or {}
    fin, gov, dec = (
        result.get("financial_gate") or {},
        result.get("governance_gate") or {},
        result.get("decision") or {},
    )
    pdate = f", {result['price_date']}" if result.get("price_date") else ""
    src = f"{result.get('price_source', 'n/a')}{pdate}"
    limit = fmt_price(dec.get("buy_limit")) if dec.get("eligible") else "NONE"
    fin_ok = "yes" if fin.get("status") == "PASS" else "no"
    gov_ok = "yes" if gov.get("status") == "PASS" else "no"
    return [
        "",
        f"PRICE TODAY: {fmt_price(result.get('price'))} ({src})  "
        f"Discount: {fmt_pct(val.get('discount_to_base'))}  "
        f"CONDITIONAL MOS: {fmt_price(val.get('mos_price'))}",
        f"Gates passed? Financial={fin_ok}  Governance={gov_ok}  Buy limit: {limit}",
        f"Reverse DCF: implies {fmt_pct(val.get('reverse_dcf_growth'))} 10y annual growth",
        "",
    ]


def _judgment_lines(
    reviews: Sequence[Mapping[str, Any]],
    jr: Mapping[str, Any] | None,
    reviewed: str,
) -> list[str]:
    """Render thesis, invalidation triggers, next review date, and judgment summary."""
    thesis = " ".join(str((jr or {}).get("thesis") or "").split()) or "____________________________"
    trigs = [
        ("[HIT] " if t.get("hit") else "") + str(t.get("text") or "")
        for t in ((jr or {}).get("triggers") or ())
        if isinstance(t, Mapping) and t.get("text")
    ]
    next_rev = (jr or {}).get("next_review") or "______"
    lines = [
        f"THESIS (why mispriced): {thesis}",
        f"I AM WRONG IF: {'; '.join(trigs) if trigs else '_______________________'}",
        f"NEXT FILING REVIEW DATE: {next_rev}  "
        "EVENTS: CEO/CFO/auditor change; restatement; new 10-K/10-Q/proxy",
    ]
    if jr and reviews:
        state = judgment.summarize_reviews(reviews)
        conv = judgment.CONVICTION.get(str(jr.get("conviction") or ""), "not set")
        fail = f"; FAILS {', '.join(state['failed'])}" if state.get("failed") else ""
        warn = f"; concerns: {', '.join(state['concerns'])}" if state.get("concerns") else ""
        lines.append(
            f"YOUR JUDGMENT ({reviewed}): avg {state.get('average')}/5, "
            f"conviction {conv}{fail}{warn}"
        )
    return lines


def _decision_and_sources_lines(result: Mapping[str, Any]) -> list[str]:
    """Render final decision lines, closing code fence, and SEC source URLs."""
    dec = result.get("decision") or {}
    lines = [f"DECISION / REASON: {dec.get('label', 'n/a')}"]
    lines.extend(f"  - {reason}" for reason in (dec.get("reasons") or ()))
    lines.extend(f"  next: {step}" for step in (dec.get("next_steps") or ()))
    lines.extend(["```", "", "Sources:"])
    filings = result.get("filings") or {}
    for label, key in (("10-K", "10-K"), ("10-Q", "10-Q"), ("Proxy", "DEF 14A")):
        if url := (filings.get(key) or {}).get("url"):
            lines.append(f"- {label}: {url}")
    fin = result.get("financial_gate") or {}
    debt_url = (fin.get("debt") or {}).get("url")
    fcf_urls = tuple((fin.get("fcf") or {}).get("urls") or ())
    lines.extend(f"- Statement: {u}" for u in (debt_url, *fcf_urls) if u)
    return lines


def render_worksheet(
    result: Mapping[str, Any],
    reviews: Sequence[Mapping[str, Any]] | None = None,
) -> str:
    """Render a Section 15 Markdown screening worksheet pre-filled with SEC and judgment data."""
    review_list = list(reviews or ())
    latest = review_list[0] if review_list else None
    jr = review_payload(latest)
    reviewed = str((latest or {}).get("reviewed_at") or "")[:10]
    lines = [
        *header_lines(result, reviewed),
        *quality_lines(result, jr),
        *financial_gate_lines(result),
        *governance_lines(result),
        *research_lines(result, jr),
        *_valuation_policy_lines(result.get("valuation") or {}),
        *_price_and_reverse_dcf_lines(result),
        *_judgment_lines(review_list, jr, reviewed),
        *_decision_and_sources_lines(result),
    ]
    return "\n".join(lines) + "\n"


__all__ = ["ARROWS", "render_worksheet"]
