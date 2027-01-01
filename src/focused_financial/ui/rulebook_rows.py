"""Live investing rulebook TreeRow builder sourced directly from ``engine.config``."""

from __future__ import annotations

from focused_financial.engine import config as cfg
from focused_financial.engine.util import fmt_pct
from focused_financial.ui.widgets import ColumnSpec, TreeRow

PCT_SCALE: float = 100.0  # Convert decimal ratios to percentage points when formatting gaps.

RULEBOOK_COLS: tuple[ColumnSpec, ...] = (
    ColumnSpec("category", "Category", 130, "w"),
    ColumnSpec("rule", "Rule / Threshold", 250, "w"),
    ColumnSpec("limit", "Active Value", 250, "w"),
    ColumnSpec("enforcement", "Enforcement", 120, "center"),
)

RuleSpec = tuple[str, str, str, str, str | None]


def _gate_rule_specs() -> list[RuleSpec]:
    """Build binding financial-strength and governance gate specs from ``engine.config``."""
    reit_r12 = (
        f"<= {cfg.REIT_MAX_NET_DEBT_TO_EBITDARE:.1f}x | "
        f">= {cfg.REIT_MIN_FIXED_CHARGE_COVERAGE:.1f}x"
    )
    reit_r34 = (
        f"<= {fmt_pct(cfg.REIT_MAX_PAYOUT, 0)} | "
        f">= {cfg.REIT_MIN_FUNDING_COVERAGE:.1f}x / {cfg.REIT_MIN_STRESSED_COVERAGE:.1f}x"
    )
    bank_k1 = (
        f">= {fmt_pct(cfg.BANK_MIN_CET1, 0)} / +{fmt_pct(cfg.BANK_MIN_CET1_HEADROOM, 0)} / "
        f">= {fmt_pct(cfg.BANK_MIN_TIER1_LEVERAGE, 0)}"
    )
    bank_k23 = (
        f">= {fmt_pct(cfg.BANK_MIN_LCR, 0)} / {fmt_pct(cfg.BANK_MIN_NSFR, 0)} | "
        f"NPL <= {fmt_pct(cfg.BANK_MAX_NPL_RATIO, 0)}, "
        f"Cov >= {fmt_pct(cfg.BANK_MIN_ALLOWANCE_TO_NPL, 0)}"
    )
    gov_bounds = (
        f"{cfg.GOVERNANCE_MIN_CONTROL_PCT:.0f}%-{cfg.GOVERNANCE_MAX_CONTROL_PCT:.0f}% block | "
        f"<= {cfg.STALE_FILING_DAYS}d filing age"
    )
    return [
        (
            "Financial Gate",
            "Ordinary: Total Debt / TTM FCF",
            f"<= {cfg.MAX_DEBT_TO_FCF:.1f}x (positive TTM FCF)",
            "Binding Gate",
            "fail",
        ),
        ("REIT Gate", "R1 Net Debt / EBITDAre & R2 Coverage", reit_r12, "Binding Gate", "fail"),
        ("REIT Gate", "R3 AFFO Payout & R4 Liquidity / Stress", reit_r34, "Binding Gate", "fail"),
        ("Bank Gate", "K1 CET1 / Headroom / Tier 1 Leverage", bank_k1, "Binding Gate", "fail"),
        ("Bank Gate", "K2 Liquidity & K3 Asset Quality", bank_k23, "Binding Gate", "fail"),
        ("Governance Gate", "Control Block & Freshness", gov_bounds, "Binding Gate", "warn"),
    ]


def _screening_rule_specs() -> list[RuleSpec]:
    """Build Big Five, Section 14 red-flag, valuation, and MoS specs from ``engine.config``."""
    town_vals = (
        f">= {fmt_pct(cfg.TOWN_MIN_GROWTH, 0)} / {fmt_pct(cfg.TOWN_MIN_ROIC, 0)} | "
        f"<= {cfg.TOWN_MAX_LT_DEBT_TO_FCF:.1f}x | <= {cfg.TOWN_PAYBACK_MAX_YEARS} yrs"
    )
    qual_vals = (
        f">= {cfg.ILLUSTRATIVE_MIN_INTEREST_COVERAGE:.1f}x EBIT/Int | "
        f">= {fmt_pct(cfg.ILLUSTRATIVE_MIN_ROE, 0)} ROE"
    )
    flag_a = (
        f"> {fmt_pct(cfg.FLAG_SBC_TO_CFO, 0)} | > {fmt_pct(cfg.FLAG_CAPEX_TO_CFO, 0)} | "
        f"> {fmt_pct(cfg.FLAG_GOODWILL_TO_ASSETS, 0)}"
    )
    flag_b = (
        f"> +{cfg.FLAG_GROWTH_GAP * PCT_SCALE:.0f}pp vs sales | "
        f"> {fmt_pct(cfg.FLAG_SHARE_GROWTH, 0)}/yr shares"
    )
    val_bounds = (
        f"DCF <= {fmt_pct(cfg.DCF_GROWTH_CAP, 0)} / {fmt_pct(cfg.DEFAULT_TERMINAL_GROWTH, 1)} | "
        f"DDM <= {fmt_pct(cfg.DDM_GROWTH_CAP, 0)} / >= {fmt_pct(cfg.DDM_MIN_RATE, 0)} | "
        f"Gap > {fmt_pct(cfg.NORMALIZATION_GAP, 0)}"
    )
    specs: list[RuleSpec] = [
        ("Big Five & Town", "Growth, ROIC, LT Debt/FCF & Payback", town_vals, "Prompt", "info"),
        ("Quality Prompts", "Interest Coverage & Sustained ROE", qual_vals, "Non-Binding", "info"),
        ("Section 14 Flags", "SBC/CFO, Capex/CFO, Goodwill/Assets", flag_a, "Red Flag", "warn"),
        ("Section 14 Flags", "Receivables/Inv Gap & Share Dilution", flag_b, "Red Flag", "warn"),
        ("Valuation Bounds", "DCF, DDM & Cyclicality Guardrails", val_bounds, "Model", "info"),
    ]
    for key, policy in cfg.MOS_POLICIES.items():
        tag = "Default MoS" if key == cfg.DEFAULT_MOS_POLICY else "MoS Policy"
        specs.append(
            ("MoS Catalog", policy.label, f"{key} ({fmt_pct(policy.discount, 0)} off)", tag, "pass")
        )
    return specs


def build_rulebook_rows() -> list[TreeRow]:
    """Assemble live investing rulebook TreeRows dynamically from ``engine.config``."""
    specs = [*_gate_rule_specs(), *_screening_rule_specs()]
    return [
        TreeRow(
            row_id=f"rule-{idx}",
            values={"category": cat, "rule": rule, "limit": limit, "enforcement": enf},
            tone=tone,
        )
        for idx, (cat, rule, limit, enf, tone) in enumerate(specs)
    ]


__all__ = ["RULEBOOK_COLS", "RuleSpec", "build_rulebook_rows"]
