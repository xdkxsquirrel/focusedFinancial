"""Pure view-model builders and override parsers for GateAuditPanels and ValuationPanel."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from focused_financial.engine.config import DEFAULT_MOS_POLICY, MOS_POLICIES
from focused_financial.engine.errors import ValidationError
from focused_financial.engine.models import CompanyKind, ManualSection
from focused_financial.engine.util import fmt_money, fmt_pct, fmt_ratio, is_number
from focused_financial.ui.widgets import ColumnSpec, TreeRow

PCT_SCALE: float = 100.0  # Convert between decimal rates (0.08) and UI percent fields (8.0).
MAX_QUOTE_LEN: int = 140  # Keep governance evidence excerpts readable inside side-by-side cards.

POLICY_OPTIONS: tuple[str, ...] = tuple(f"{k} - {p.label}" for k, p in MOS_POLICIES.items())

SCENARIO_COLS: tuple[ColumnSpec, ...] = (
    ColumnSpec("name", "Scenario", 80, "w"),
    ColumnSpec("cf0", "CF0 ($)", 85, "e", numeric=True),
    ColumnSpec("g1", "g1 (1-5y)", 80, "e", numeric=True),
    ColumnSpec("g2", "g2 (6-10y)", 85, "e", numeric=True),
    ColumnSpec("tg", "Terminal g", 85, "e", numeric=True),
    ColumnSpec("rate", "Discount r", 85, "e", numeric=True),
    ColumnSpec("value", "Intrinsic Value", 110, "e", numeric=True),
    ColumnSpec("status", "vs. Price / Note", 150, "w"),
)


@dataclass(frozen=True)
class ValuationFormRaw:
    """Raw string inputs collected from the ValuationPanel override controls."""

    policy: str
    price: str
    shares: str
    cf0: str
    g1_pct: str
    g2_pct: str
    tg_pct: str
    rate_pct: str


def financial_section_for_kind(kind: str | None) -> ManualSection:
    """Map company scope ``classification.kind`` to its Gate 1 ManualSection."""
    key = (kind or "").strip().lower()
    if key in {CompanyKind.REIT.value, CompanyKind.REIT_MORTGAGE.value}:
        return ManualSection.REIT
    if key == CompanyKind.BANK.value:
        return ManualSection.BANK
    return ManualSection.FINANCIAL


def gate_manual_tag(gate: Mapping[str, Any]) -> str:
    """Return a concise status string describing whether a manual override is active or stale."""
    if gate.get("manual_stale"):
        return "Manual override STALE (newer filing arrived — please re-verify)."
    if gate.get("manual_applied"):
        return "Manual override active (pinned to current filing basis)."
    return "Automated SEC filing evaluation."


def _append_bullet_section(lines: list[str], heading: str, items: Sequence[object]) -> None:
    """Append a titled bullet list to ``lines`` when ``items`` is non-empty."""
    clean = [str(item).strip() for item in items if str(item).strip()]
    if not clean:
        return
    lines.append(f"{heading}:")
    lines.extend(f"  - {item}" for item in clean)


def format_financial_gate_lines(result: Mapping[str, Any]) -> list[str]:
    """Build structured audit lines for the Financial-Strength Gate card."""
    raw_gate = result.get("financial_gate")
    gate: Mapping[str, Any] = raw_gate if isinstance(raw_gate, Mapping) else {}
    lines: list[str] = []
    ratio, limit = gate.get("ratio"), gate.get("limit")
    if is_number(ratio) and is_number(limit):
        lines.append(f"Ratio vs. Limit: {fmt_ratio(ratio)} (binding limit <= {fmt_ratio(limit)})")
    debt = gate.get("debt") if isinstance(gate.get("debt"), Mapping) else None
    if isinstance(debt, Mapping):
        lines.append(f"Total Debt ({debt.get('source', 'SEC')}): {fmt_money(debt.get('total'))}")
        for item in (debt.get("lines") or ())[:6]:
            if isinstance(item, Mapping):
                lines.append(f"  - {item.get('label', 'Debt')}: {fmt_money(item.get('amount'))}")
    fcf = gate.get("fcf") if isinstance(gate.get("fcf"), Mapping) else None
    if isinstance(fcf, Mapping):
        fcf_val = fcf.get("value") if fcf.get("value") is not None else fcf.get("fcf")
        lines.append(
            f"TTM FCF ({fcf.get('source', 'SEC')}): {fmt_money(fcf_val)} "
            f"(Capex: {fmt_money(fcf.get('capex_total'))})"
        )
    _append_bullet_section(lines, "Blockers", gate.get("blockers") or ())
    _append_bullet_section(lines, "Warnings", gate.get("warnings") or ())
    _append_bullet_section(lines, "Notes", gate.get("notes") or ())
    _append_bullet_section(
        lines, "Not Automated (Verify Manually)", gate.get("not_automated") or ()
    )
    return lines or ["No financial gate details available."]


def format_governance_gate_lines(result: Mapping[str, Any]) -> list[str]:
    """Build structured audit lines for the Governance Gate card."""
    raw_gate = result.get("governance_gate")
    gate: Mapping[str, Any] = raw_gate if isinstance(raw_gate, Mapping) else {}
    raw_det = gate.get("details")
    det: Mapping[str, Any] = raw_det if isinstance(raw_det, Mapping) else {}
    lines: list[str] = []
    classes = [c for c in (det.get("share_classes") or ()) if isinstance(c, Mapping)]
    if classes:
        lines.append("10-K Cover Share Classes:")
        for cls in classes:
            nv = " [non-voting]" if cls.get("non_voting") else ""
            sh = f"{float(cls['shares']):,.0f}" if is_number(cls.get("shares")) else "n/a"
            lines.append(f"  - {cls.get('label') or cls.get('member', 'Class')}: {sh} shares{nv}")
    signals = [s for s in (det.get("signals") or ()) if isinstance(s, Mapping)]
    if signals:
        lines.append("Governance Evidence Quotes:")
        for sig in signals[:6]:
            raw_q = str(sig.get("excerpt") or sig.get("quote") or "").strip()
            quote = raw_q[:MAX_QUOTE_LEN] + ("\u2026" if len(raw_q) > MAX_QUOTE_LEN else "")
            lines.append(f"  - [{sig.get('kind', 'signal')}] ({sig.get('source', 'SEC')}): {quote}")
    _append_bullet_section(lines, "Blockers", gate.get("blockers") or ())
    _append_bullet_section(lines, "Warnings", gate.get("warnings") or ())
    _append_bullet_section(lines, "Notes", gate.get("notes") or ())
    _append_bullet_section(
        lines, "Not Automated (Verify Manually)", gate.get("not_automated") or ()
    )
    return lines or ["No governance gate details available."]


def _as_map(val: object) -> Mapping[str, Any]:
    """Narrow an untyped JSON object to a Mapping, defaulting to an empty dict."""
    return val if isinstance(val, Mapping) else {}


def _fmt_price(val: object) -> str:
    """Format a per-share dollar price or return an em-dash."""
    return f"${float(val):,.2f}" if is_number(val) else "\u2014"


def _scenario_status(
    intrinsic: object, price: float | None, err: object, key: str
) -> tuple[str, str | None]:
    """Resolve display status text and semantic tone for one valuation scenario row."""
    tone: str | None = "info" if key == "base" else None
    if err:
        return str(err), "warn"
    if is_number(intrinsic) and price is not None and float(intrinsic) > 0:
        disc = 1.0 - price / float(intrinsic)
        return f"{disc:+.1%} vs. price", ("pass" if disc > 0 else tone)
    return "\u2014", tone


def scenario_rows(val: Mapping[str, Any]) -> list[TreeRow]:
    """Build Bear / Base / Bull scenario rows for the ValuationPanel table."""
    inputs, outputs = _as_map(val.get("scenarios_input")), _as_map(val.get("scenarios"))
    price = float(val["price"]) if is_number(val.get("price")) else None
    rows: list[TreeRow] = []
    for key, label in (("bear", "Bear"), ("base", "Base"), ("bull", "Bull")):
        sc_in, sc_out = _as_map(inputs.get(key)), _as_map(outputs.get(key))
        intrinsic = sc_out.get("value")
        status, tone = _scenario_status(intrinsic, price, sc_out.get("error"), key)
        rows.append(
            TreeRow(
                row_id=key,
                values={
                    "name": label,
                    "cf0": _fmt_price(sc_in.get("cf0")),
                    "g1": fmt_pct(sc_in.get("g1"), 1),
                    "g2": fmt_pct(sc_in.get("g2"), 1),
                    "tg": fmt_pct(sc_in.get("tg"), 1),
                    "rate": fmt_pct(sc_in.get("rate"), 1),
                    "value": _fmt_price(intrinsic),
                    "status": status,
                },
                sort_values={
                    "cf0": sc_in.get("cf0"),
                    "g1": sc_in.get("g1"),
                    "g2": sc_in.get("g2"),
                    "tg": sc_in.get("tg"),
                    "rate": sc_in.get("rate"),
                    "value": intrinsic,
                },
                tone=tone,
            )
        )
    return rows


def valuation_summary_texts(val: Mapping[str, Any]) -> tuple[str, str, str]:
    """Build ``(model_badge, cross_checks_text, warnings_text)`` for ValuationPanel."""
    model = str(val.get("model") or "fcfe").lower()
    badge = "DDM (Section 7.6)" if model == "ddm" else "FCFE DCF (10-Yr)"
    town = _as_map(val.get("town"))
    if town.get("applicable"):
        town_str = (
            f"Town Sticker: {_fmt_price(town.get('sticker'))} "
            f"(50% MoS: {_fmt_price(town.get('mos'))})"
        )
    else:
        t_notes = town.get("notes") or ()
        town_str = f"Town Sticker: N/A ({t_notes[0]})" if t_notes else "Town Sticker: N/A"
    pb = val.get("payback_years")
    pb_str = f"{float(pb):.1f} yrs" if is_number(pb) else "N/A"
    rev = val.get("reverse_dcf_growth")
    rev_str = fmt_pct(rev, 1) if is_number(rev) else "N/A"
    checks = f"{town_str} | Payback Time: {pb_str} | Reverse DCF Implied Growth: {rev_str}"
    warns: list[str] = []
    if val.get("shares_uncertain"):
        warns.append("UNCERTAIN SHARE COUNT: buy limit withheld until verified.")
    if val.get("unavailable_reason"):
        warns.append(f"Valuation unavailable: {val['unavailable_reason']}")
    for note in val.get("notes") or ():
        text = str(note)
        if "diverges" in text.lower() or "cyclical" in text.lower() or "split" in text.lower():
            warns.append(text)
    return badge, checks, " | ".join(warns)


def _parse_opt_float(raw: str, label: str, *, positive: bool = False) -> float | None:
    """Parse an optional finite float from a UI Entry string."""
    text = raw.strip().replace(",", "")
    if not text:
        return None
    try:
        num = float(text)
    except ValueError as exc:
        raise ValidationError(f"Enter a valid number for {label}.") from exc
    if not math.isfinite(num):
        raise ValidationError(f"Enter a finite number for {label}.")
    if positive and num <= 0.0:
        raise ValidationError(f"{label} must be greater than zero.")
    return num


def _parse_policy_key(raw: str) -> str:
    """Extract and validate a Margin-of-Safety policy key from the combobox display value."""
    token = raw.split(" - ", 1)[0].strip() if " - " in raw else raw.strip()
    if token not in MOS_POLICIES:
        raise ValidationError(f"Unknown MoS policy '{token or raw}'.")
    return token


def build_valuation_overrides(
    form: ValuationFormRaw, base_scenarios: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    """Convert raw ValuationPanel entries into the override dict for ``recalculate_valuation``."""
    policy = _parse_policy_key(form.policy or DEFAULT_MOS_POLICY)
    overrides: dict[str, Any] = {
        "policy": policy,
        "price": _parse_opt_float(form.price, "Price Override", positive=True),
        "shares": _parse_opt_float(form.shares, "Shares Override", positive=True),
    }
    cf0 = _parse_opt_float(form.cf0, "Starting CF0 / DPS")
    g1 = _parse_opt_float(form.g1_pct, "g1 (%)")
    g2 = _parse_opt_float(form.g2_pct, "g2 (%)")
    tg = _parse_opt_float(form.tg_pct, "Terminal g (%)")
    rate = _parse_opt_float(form.rate_pct, "Cost of Equity (%)")
    if any(v is not None for v in (cf0, g1, g2, tg, rate)):
        base_orig = dict(base_scenarios.get("base") or {})
        updated_base = {
            "cf0": cf0 if cf0 is not None else base_orig.get("cf0"),
            "g1": (g1 / PCT_SCALE) if g1 is not None else base_orig.get("g1"),
            "g2": (g2 / PCT_SCALE) if g2 is not None else base_orig.get("g2"),
            "tg": (tg / PCT_SCALE) if tg is not None else base_orig.get("tg"),
            "rate": (rate / PCT_SCALE) if rate is not None else base_orig.get("rate"),
        }
        overrides["scenarios"] = {
            "bear": dict(base_scenarios.get("bear") or updated_base),
            "base": updated_base,
            "bull": dict(base_scenarios.get("bull") or updated_base),
        }
    return overrides
