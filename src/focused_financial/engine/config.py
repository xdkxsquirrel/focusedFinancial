"""Centralized investing policy thresholds and immutable runtime AppConfig."""

from __future__ import annotations

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from focused_financial.engine.models import CompanyKind, MosPolicy
from focused_financial.engine.paths import RuntimePaths, resolve_edgar_identity

# ---------------------------------------------------------------------------
# Financial-strength gate thresholds (binding, Section 7.7)
# ---------------------------------------------------------------------------
MAX_DEBT_TO_FCF: float = 4.0  # Section 7.7 binding limit: debt / positive TTM FCF <= 4.0x.

REIT_MAX_NET_DEBT_TO_EBITDARE: float = 5.0  # R1 binding ceiling on property REIT leverage.
REIT_MIN_FIXED_CHARGE_COVERAGE: float = 3.0  # R2 binding floor on fixed-charge coverage.
REIT_MAX_PAYOUT: float = 0.80  # R3 binding ceiling: annualized dividend / TTM AFFO <= 80%.
REIT_MIN_FUNDING_COVERAGE: float = 1.00  # R4 floor: 12-month liquidity sources / obligations.
REIT_MIN_STRESSED_COVERAGE: float = 2.0  # R4 stressed coverage (-20% EBITDAre, +2pp rate shock).

BANK_MIN_CET1: float = 0.12  # K1 binding floor: Common Equity Tier 1 ratio >= 12%.
BANK_MIN_CET1_HEADROOM: float = 0.03  # K1 floor: >= 3pp buffer over regulatory CET1 minimum.
BANK_MIN_TIER1_LEVERAGE: float = 0.06  # K1 binding floor: Tier 1 leverage ratio >= 6%.
BANK_MIN_LCR: float = 1.20  # K2 binding floor: Liquidity Coverage Ratio >= 120%.
BANK_MIN_NSFR: float = 1.10  # K2 binding floor: Net Stable Funding Ratio >= 110%.
BANK_MAX_NPL_RATIO: float = 0.02  # K3 binding ceiling: non-performing loans <= 2%.
BANK_MIN_ALLOWANCE_TO_NPL: float = 1.00  # K3 floor: credit loss allowance >= 100% of NPLs.

# ---------------------------------------------------------------------------
# Governance gate constants (binding, Section 6.1)
# ---------------------------------------------------------------------------
GOVERNANCE_RULE_ADDED: str = "2026-10-20"
GOVERNANCE_MIN_CONTROL_PCT: float = 20.0  # Minimum voting-block share flagging concentrated power.
GOVERNANCE_MAX_CONTROL_PCT: float = 95.0  # Above 95% describes the public float, not control.

# ---------------------------------------------------------------------------
# Research prompts & Section 14 red-flag thresholds (non-binding)
# ---------------------------------------------------------------------------
TOWN_MIN_ROIC: float = 0.10  # Section 7.1 Phil Town Big Five minimum annual ROIC (10%).
TOWN_MIN_GROWTH: float = 0.10  # Section 7.1 Big Five target CAGR across 10/5/3/1 years (10%).
TOWN_MAX_LT_DEBT_TO_FCF: float = 3.0  # Section 7.1 Town separate debt screen (<= 3.0x FCF).
ILLUSTRATIVE_MIN_INTEREST_COVERAGE: float = 8.0  # Section 7.2 EBIT / interest prompt (>= 8.0x).
ILLUSTRATIVE_MIN_ROE: float = 0.15  # Section 7.2 sustained ROE prompt for quality businesses.
DEFAULT_OPERATING_TAX_RATE: float = 0.25  # Fallback NOPAT tax rate when effective rate is noisy.

FLAG_SBC_TO_CFO: float = 0.15  # Section 14 red flag: stock-based compensation > 15% of CFO.
FLAG_GOODWILL_TO_ASSETS: float = 0.40  # Section 14 red flag: goodwill > 40% of total assets.
FLAG_GROWTH_GAP: float = 0.05  # Section 14 red flag: receivables/inventory outpacing sales by >5pp.
FLAG_CAPEX_TO_CFO: float = 0.60  # Section 14 red flag: heavy reinvestment consuming > 60% of CFO.
FLAG_SHARE_GROWTH: float = 0.01  # Section 14 red flag: diluted share count growing > 1%/yr.

# ---------------------------------------------------------------------------
# Valuation, CAPM, DDM, Town cross-checks & Margin-of-Safety policies
# ---------------------------------------------------------------------------
MOS_POLICIES: Mapping[str, MosPolicy] = MappingProxyType(
    {
        "dcf_25": MosPolicy(
            key="dcf_25",
            label="DCF base value - 25% (exceptional predictability)",
            method="dcf",
            discount=0.25,  # Section 9 policy tier for highest-predictability compounders.
        ),
        "dcf_30": MosPolicy(
            key="dcf_30",
            label="DCF base value - 30% (exceptional predictability)",
            method="dcf",
            discount=0.30,  # Section 9 policy tier for highly predictable franchises.
        ),
        "dcf_40": MosPolicy(
            key="dcf_40",
            label="DCF base value - 40% (strong, some uncertainty)",
            method="dcf",
            discount=0.40,  # Section 9 default discount balancing safety and opportunity.
        ),
        "dcf_50": MosPolicy(
            key="dcf_50",
            label="DCF base value - 50% (average / uncertain)",
            method="dcf",
            discount=0.50,  # Section 9 conservative 50% margin of safety for higher uncertainty.
        ),
        "town_50": MosPolicy(
            key="town_50",
            label="Town: 50% of Sticker Price (strict Rule #1)",
            method="town",
            discount=0.50,  # Section 8.1 Rule #1 half-off Sticker Price buy limit.
        ),
    }
)
DEFAULT_MOS_POLICY: str = "dcf_40"

ASSUMPTIONS_AS_OF: str = "2026-10-20"
DEFAULT_RISK_FREE_RATE: float = 0.045  # Dated 10-year US Treasury baseline (4.5%).
DEFAULT_EQUITY_RISK_PREMIUM: float = 0.055  # Dated long-run equity risk premium (5.5%).
DEFAULT_MIN_COST_OF_EQUITY: float = 0.08  # Minimum CAPM hurdle rate floor (8.0%).
DEFAULT_BETA: float = 1.0  # Market-neutral beta fallback when Yahoo beta is unavailable.
DEFAULT_TERMINAL_GROWTH: float = 0.025  # Conservative perpetual growth ceiling below risk-free.
DCF_GROWTH_CAP: float = 0.15  # Upper cap on mechanical 10-year explicit growth assumptions.
DCF_GROWTH_FLOOR: float = -0.05  # Lower floor preventing runaway negative mechanical projections.
DEFAULT_GROWTH_NO_HISTORY: float = 0.03  # Modest GDP-like fallback when sales history is sparse.

DDM_KINDS: frozenset[CompanyKind] = frozenset(
    {CompanyKind.REIT, CompanyKind.REIT_MORTGAGE, CompanyKind.BANK, CompanyKind.INSURER}
)
DDM_GROWTH_CAP: float = 0.05  # Section 7.6 conservative DDM dividend growth ceiling (5%).
DDM_MIN_RATE: float = 0.09  # Section 7.6 minimum cost of equity for financial/REIT DDM (9%).
NORMALIZATION_GAP: float = 0.25  # Section 7.2 flag when TTM FCF diverges >25% from 3-yr average.

TOWN_MARR: float = 0.15  # Section 8.1 Phil Town minimum acceptable rate of return (15%).
TOWN_GROWTH_CAP: float = 0.15  # Section 8.1 cap on Town Sticker Price EPS growth (15%).
TOWN_MOS: float = 0.50  # Section 8.1 strict 50% margin of safety on Town Sticker Price.
TOWN_PAYBACK_MAX_YEARS: int = 8  # Section 8.1 Town Payback Time benchmark (<= 8 years).
TOWN_YEARS: int = 10  # Section 8.1 10-year horizon for Sticker Price compounding.

BEAR_CF_HAIRCUT: float = 0.20  # Mechanical bear scenario starting cash-flow haircut (-20%).
BEAR_GROWTH_DELTA: float = -0.04  # Bear explicit growth adjustment (-4pp vs base).
BEAR_RATE_DELTA: float = 0.01  # Bear cost-of-equity stress adjustment (+1pp vs base).
BEAR_TERMINAL_GROWTH: float = 0.02  # Conservative bear terminal growth rate (2%).
BULL_GROWTH_DELTA: float = 0.02  # Bull explicit growth adjustment (+2pp vs base).
BULL_RATE_DELTA: float = -0.01  # Bull cost-of-equity adjustment (-1pp vs base).
BULL_TERMINAL_GROWTH: float = 0.03  # Bull terminal growth rate (3%, still below risk-free).

# ---------------------------------------------------------------------------
# Freshness, SEC EDGAR rate limits & Dividend ETF screening
# ---------------------------------------------------------------------------
APP_USER_AGENT: str = "FocusedFinancial/0.1"
SEC_MAX_REQUESTS_PER_SECOND: float = 10.0  # SEC EDGAR fair-access hard ceiling (10 req/s).
TTL_TICKER_MAP: int = 7 * 24 * 3600  # Refresh SEC ticker-to-CIK directory weekly (7 days).
TTL_SUBMISSIONS: int = 6 * 3600  # Re-check company filing submissions every 6 hours.
TTL_COMPANY_FACTS: int = 12 * 3600  # Re-check XBRL companyfacts every 12 hours.
ANALYSIS_REUSE_SECONDS: int = 6 * 3600  # Reuse recent analysis results within 6 hours.
STALE_FILING_DAYS: int = 200  # Flag latest 10-Q/10-K older than 200 days as unverified.
DEFAULT_CACHE_LIMIT_MB: int = 1500  # Disk cap (1.5 GB) for gzipped SEC HTTP responses.

DIVIDEND_MIN_YIELD: float = 0.01  # Default Dividend ETF table display threshold (> 1.0% yield).
DIVIDEND_ANALYSE_FLOOR: float = 0.008  # Analyse holdings >= 0.8% yield to buffer price swings.

# Environment override variable names.
ENV_RISK_FREE_RATE: str = "FOCUSED_FINANCIAL_RISK_FREE_RATE"
ENV_EQUITY_RISK_PREMIUM: str = "FOCUSED_FINANCIAL_EQUITY_RISK_PREMIUM"
ENV_MIN_COST_OF_EQUITY: str = "FOCUSED_FINANCIAL_MIN_COST_OF_EQUITY"
ENV_DEFAULT_POLICY: str = "FOCUSED_FINANCIAL_DEFAULT_POLICY"
ENV_CACHE_LIMIT_MB: str = "FOCUSED_FINANCIAL_CACHE_LIMIT_MB"


@dataclass(frozen=True)
class AppConfig:
    """Immutable runtime configuration injected into engine services and UI."""

    paths: RuntimePaths
    edgar_identity: str | None
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE
    equity_risk_premium: float = DEFAULT_EQUITY_RISK_PREMIUM
    min_cost_of_equity: float = DEFAULT_MIN_COST_OF_EQUITY
    default_mos_policy: str = DEFAULT_MOS_POLICY
    cache_limit_mb: int = DEFAULT_CACHE_LIMIT_MB


def _env_non_negative_float(env: Mapping[str, str], name: str, default: float) -> float:
    """Parse a finite non-negative float from env, falling back to default."""
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        parsed = float(raw)
    except ValueError:
        return default
    return parsed if math.isfinite(parsed) and parsed >= 0.0 else default


def _env_positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    """Parse a strictly positive integer from env, falling back to default."""
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
    except ValueError:
        return default
    return parsed if parsed > 0 else default


def _env_policy(env: Mapping[str, str], name: str, default: str) -> str:
    """Return a validated Margin-of-Safety policy key from env or default."""
    candidate = env.get(name, "").strip()
    return candidate if candidate in MOS_POLICIES else default


def load_app_config(
    paths: RuntimePaths,
    env: Mapping[str, str] | None = None,
) -> AppConfig:
    """Build an immutable AppConfig from runtime paths and optional env overrides.

    Args:
        paths: Resolved RuntimePaths specifying settings.json and data directories.
        env: Optional environment mapping overriding os.environ for deterministic tests.

    Returns:
        Frozen AppConfig populated with validated defaults and overrides.
    """
    active_env = os.environ if env is None else env
    return AppConfig(
        paths=paths,
        edgar_identity=resolve_edgar_identity(paths.settings_path, env=active_env),
        risk_free_rate=_env_non_negative_float(
            active_env, ENV_RISK_FREE_RATE, DEFAULT_RISK_FREE_RATE
        ),
        equity_risk_premium=_env_non_negative_float(
            active_env, ENV_EQUITY_RISK_PREMIUM, DEFAULT_EQUITY_RISK_PREMIUM
        ),
        min_cost_of_equity=_env_non_negative_float(
            active_env, ENV_MIN_COST_OF_EQUITY, DEFAULT_MIN_COST_OF_EQUITY
        ),
        default_mos_policy=_env_policy(active_env, ENV_DEFAULT_POLICY, DEFAULT_MOS_POLICY),
        cache_limit_mb=_env_positive_int(active_env, ENV_CACHE_LIMIT_MB, DEFAULT_CACHE_LIMIT_MB),
    )
