"""Plain-English 'Why this decision?' explainer built offline from stored analyses."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from focused_financial.engine.config import MAX_DEBT_TO_FCF
from focused_financial.engine.models import DecisionCode, GateStatus
from focused_financial.engine.util import is_number

MAX_EVIDENCE_QUOTES: int = 4  # Cap governance evidence lines in the explanation card.
MAX_UNVERIFIED_BLOCKERS: int = 2  # Cap surfaced blockers per unverified gate.
DEFAULT_QUOTE_WIDTH: int = 90  # Character padding around matched governance keywords.
BOTH_GATES_COUNT: int = 2  # Number of mandatory gates (financial + governance).

DEBT_GATE_NAME = f"Debt / free cash flow <= {MAX_DEBT_TO_FCF:.1f}x (Section 7.7)"
GATE_NAMES: dict[str, str] = {
    "reit": "REIT tests R1-R4 (Section 7.7)",
    "reit_mortgage": "REIT tests, mortgage REIT (Section 7.7)",
    "bank": "Bank tests K1-K4 (Section 7.7)",
}
GOV_GATE_NAME = "No dual-class or controlled company (Section 6.1)"
EVIDENCE_KINDS: tuple[str, ...] = (
    "controlled_company",
    "super_voting",
    "low_vote",
    "board_control",
    "fixed_voting_power",
    "dual_class",
    "non_voting_public",
)
STATUS_ORDER: dict[str, int] = {
    GateStatus.FAIL: 0,
    GateStatus.UNVERIFIED: 1,
    GateStatus.PASS: 2,
}
_CHANGE_PREFIXES = (
    "Holding the other input constant",
    "TTM FCF must first turn positive",
    "Free cash flow must",
)
_VERDICT_TAIL_RE = re.compile(
    r"\s*(?:Personal rule: do not invest\.|No investment at any price\.|"
    r"Until then: do not invest yet\.|[\u2014-]+ do not invest yet\.)\s*$"
)
_CAUTION_PREFIXES = (
    "TTM cash flow",
    "The 3-year average",
    "The price is below",
    "Cyclical",
)


def _clean_sentence(text: str | None) -> str:
    """Strip redundant trailing verdict boilerplate and ensure terminal punctuation."""
    cleaned = _VERDICT_TAIL_RE.sub("", (text or "").strip())
    return cleaned if not cleaned or cleaned.endswith((".", ")", "?")) else f"{cleaned}."


def _short_quote(excerpt: str | None, keyword: str, width: int = DEFAULT_QUOTE_WIDTH) -> str:
    """Extract a concise word-bounded quotation around keyword from a filing snippet."""
    text = (excerpt or "").strip("\u2026 ")
    pos = text.lower().find(keyword.lower()) if keyword else -1
    if pos < 0:
        pos = len(text) // 2
    start, end = max(0, pos - width), min(len(text), pos + len(keyword) + width)
    if start > 0:
        space = text.find(" ", start)
        start = space + 1 if space >= 0 else start
    if end < len(text):
        cut = text.rfind(" ", 0, end)
        end = cut if cut > pos else end
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(text) else ""
    return f'"{prefix}{text[start:end].strip()}{suffix}"'


def _gov_evidence(result: Mapping[str, Any], gov_gate: Mapping[str, Any]) -> list[str]:
    """Extract up to MAX_EVIDENCE_QUOTES deduplicated counted governance evidence lines."""
    raw_sigs = (
        gov_gate.get("signals")
        or (gov_gate.get("details") or {}).get("signals")
        or (result.get("governance") or {}).get("signals")
        or ()
    )
    out: list[str] = []
    seen: set[str] = set()
    for sig in raw_sigs:
        kind = str(sig.get("kind") or "")
        if kind not in EVIDENCE_KINDS or not sig.get("counted", True):
            continue
        label = str(sig.get("label") or kind)
        if label in seen:
            continue
        seen.add(label)
        detail = str(sig.get("detail") or "")
        raw_text = str(sig.get("snippet") or sig.get("excerpt") or "")
        body = (
            _short_quote(raw_text, "controlled company" if kind == "controlled_company" else "")
            if (kind == "controlled_company" or not detail)
            else detail
        )
        out.append(f"{label} ({sig.get('source', 'SEC')}): {body}")
        if len(out) >= MAX_EVIDENCE_QUOTES:
            break
    return out


def _financial_block(result: Mapping[str, Any]) -> dict[str, Any]:
    """Build the financial-strength gate explanation block."""
    gate = result.get("financial_gate") or {}
    status = str(gate.get("status") or GateStatus.UNVERIFIED)
    points: list[str] = []
    if status == GateStatus.FAIL:
        steps = (result.get("decision") or {}).get("next_steps") or ()
        change = next((str(s) for s in steps if str(s).startswith(_CHANGE_PREFIXES)), None)
        if change:
            points.append(
                change.replace(
                    "Holding the other input constant:", "To pass, holding other constant:", 1
                )
            )
    elif status == GateStatus.UNVERIFIED:
        points.extend(str(b) for b in (gate.get("blockers") or ())[:MAX_UNVERIFIED_BLOCKERS])
    name = GATE_NAMES.get(str(gate.get("kind") or ""), DEBT_GATE_NAME)
    return {
        "name": name,
        "status": status,
        "text": _clean_sentence(gate.get("headline")),
        "points": points,
    }


def _governance_block(result: Mapping[str, Any]) -> dict[str, Any]:
    """Build the governance gate explanation block with cited filing evidence."""
    gate = result.get("governance_gate") or {}
    status = str(gate.get("status") or GateStatus.UNVERIFIED)
    points: list[str] = []
    if status in {GateStatus.FAIL, GateStatus.UNVERIFIED} and not gate.get("manual_applied"):
        points = _gov_evidence(result, gate)
        if not points:
            points = [str(n) for n in (gate.get("notes") or ())[:MAX_UNVERIFIED_BLOCKERS]]
    return {
        "name": GOV_GATE_NAME,
        "status": status,
        "text": _clean_sentence(gate.get("headline")),
        "points": points,
    }


def _price_comparison_line(result: Mapping[str, Any]) -> tuple[str | None, bool]:
    """Return (plain_english_price_comparison, comparison_made) for eligible companies."""
    dec = result.get("decision") or {}
    val = result.get("valuation") or {}
    price = result.get("price") if is_number(result.get("price")) else val.get("price")
    mos = val.get("mos_price")
    policy = str(val.get("policy_label") or val.get("policy") or "selected policy")
    if val.get("shares_uncertain") or not (
        is_number(price) and is_number(mos) and float(price) > 0
    ):
        reasons = dec.get("reasons") or ()
        return (str(reasons[0]) if reasons else None), False
    px, mos_f = float(price), float(mos)
    if str(dec.get("code") or "") == DecisionCode.CANDIDATE:
        return f"Price ${px:,.2f} is at or below the MOS price ${mos_f:,.2f} ({policy}).", True
    drop = 1.0 - mos_f / px
    return (
        f"Price ${px:,.2f} is above the MOS price ${mos_f:,.2f} ({policy}); "
        f"it would need to fall {drop:.0%} to qualify.",
        True,
    )


def _cautions(result: Mapping[str, Any]) -> list[str]:
    """Collect cyclicality, uncertain-share, commodity, and qualitative-check cautions."""
    val = result.get("valuation") or {}
    ranking = result.get("ranking") or {}
    cls = result.get("classification") or {}
    out = [str(n) for n in (val.get("notes") or ()) if str(n).startswith(_CAUTION_PREFIXES)]
    if val.get("shares_uncertain"):
        out.append(
            "Share count is uncertain; verify against the latest cover page before comparing price."
        )
    commodity = ranking.get("commodity") or cls.get("commodity")
    if commodity:
        out.append(f"Commodity producer ({commodity}): earnings follow commodity cycles (B1).")
    if str((result.get("decision") or {}).get("code") or "") == DecisionCode.CANDIDATE:
        out.append("Not a buy signal alone: complete B1-B12 qualitative checks before acting.")
    return out


def _summary_line(code: str, failed_count: int, compared: bool) -> str:
    """Select one concise top-level summary sentence for the decision banner."""
    if code == DecisionCode.DO_NOT_INVEST:
        lead = (
            "Both mandatory gates failed"
            if failed_count == BOTH_GATES_COUNT
            else "A mandatory gate failed"
        )
        return f"{lead}: no investment at any price."
    if code == DecisionCode.DO_NOT_INVEST_YET:
        return "A mandatory gate is unverified: reconcile missing filing evidence first."
    if code == DecisionCode.CANDIDATE:
        return "Both gates pass and the market price meets your margin-of-safety policy."
    if compared:
        return "Both gates pass, but the market price is above your margin-of-safety price."
    return "Both gates pass, but market price could not be compared with a margin-of-safety price."


def explain_decision(
    result: Mapping[str, Any], *, judgment: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """Build a structured plain-English 'Why this decision?' explanation offline."""
    dec = result.get("decision") or {}
    code = str(dec.get("code") or DecisionCode.DO_NOT_INVEST_YET)
    gates = sorted(
        (_financial_block(result), _governance_block(result)),
        key=lambda g: STATUS_ORDER.get(str(g["status"]), 1),
    )
    failed_count = sum(1 for g in gates if g["status"] == GateStatus.FAIL)
    eligible = code in {DecisionCode.CANDIDATE, DecisionCode.WATCH_LIST}
    price_line, compared = _price_comparison_line(result) if eligible else (None, False)
    out: dict[str, Any] = {
        "ticker": result.get("ticker"),
        "name": result.get("name"),
        "code": code,
        "label": dec.get("label"),
        "tone": dec.get("tone"),
        "analyzed_at": result.get("analyzed_at"),
        "summary": _summary_line(code, failed_count, compared),
        "gates": gates,
        "price": price_line,
        "cautions": _cautions(result) if eligible else [],
        "judgment": dict(judgment) if judgment and judgment.get("reviewed") else None,
        "mechanical": None,
    }
    failed_checks = (out["judgment"] or {}).get("failed") or ()
    if failed_checks:
        out["mechanical"] = {"code": code, "label": dec.get("label")}
        out.update(
            code=DecisionCode.DO_NOT_INVEST.value,
            label="DO NOT INVEST - YOUR JUDGMENT",
            tone="fail",
            summary=f"Your review fails {', '.join(failed_checks)}: decline investment.",
        )
    return out
