"""Company scope classification, GICS-style sector lookup, and commodity detection."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from focused_financial.engine.models import CompanyKind

# Scan the leading 400k chars of a 10-K (Item 1 Business and Item 1A Risk Factors).
TENK_SCAN_LIMIT: int = 400_000
# SEC SIC range covering depository banks, financial holdings, insurers, and real estate.
FIN_SIC_MIN: int = 6000
FIN_SIC_MAX: int = 6799
INSURER_SIC_MIN: int = 6300
INSURER_SIC_MAX: int = 6399
OTHER_FIN_SIC_MIN: int = 6100
OTHER_FIN_SIC_MAX: int = 6299
OTHER_FIN_EXTRA_SICS: frozenset[int] = frozenset({6726, 6770})

BANK_SICS: frozenset[str] = frozenset(
    {"6011", "6019", "6021", "6022", "6029", "6035", "6036", "6712"}
)
REIT_SICS: frozenset[str] = frozenset({"6798"})

# Producers whose profits swing with commodity prices (Section 7.2 / B1 ranking penalty).
# Fee-based midstream pipelines, aggregates, packaging, and specialty chemicals are excluded.
COMMODITY_SIC: Mapping[str, str] = MappingProxyType(
    {
        "1000": "metal mining",
        "1040": "gold and silver mining",
        "1090": "metal mining",
        "1220": "coal",
        "1221": "coal",
        "1222": "coal",
        "1311": "oil and gas production",
        "1381": "oil and gas drilling",
        "1382": "oil and gas field services",
        "1389": "oil and gas field services",
        "2611": "pulp",
        "2621": "paper",
        "2821": "plastics and resins",
        "2870": "fertilizers",
        "2873": "fertilizers",
        "2874": "fertilizers",
        "2911": "petroleum refining",
        "3310": "steel",
        "3312": "steel",
        "3334": "aluminum",
        "3533": "oil and gas field equipment",
        "6792": "oil and gas royalties",
    }
)

# First-match-wins (low, high, sector) GICS-style map for non-S&P-500 companies.
_SIC_SECTORS: tuple[tuple[int, int, str], ...] = (
    (1300, 1399, "Energy"),
    (2900, 2999, "Energy"),
    (1000, 1499, "Materials"),
    (1531, 1531, "Consumer Discretionary"),
    (1500, 1799, "Industrials"),
    (2830, 2836, "Health Care"),
    (2840, 2844, "Consumer Staples"),
    (2000, 2199, "Consumer Staples"),
    (2200, 2399, "Consumer Discretionary"),
    (2400, 2499, "Materials"),
    (2500, 2599, "Consumer Discretionary"),
    (2600, 2699, "Materials"),
    (2700, 2799, "Communication Services"),
    (2800, 2899, "Materials"),
    (3011, 3011, "Consumer Discretionary"),
    (3000, 3099, "Materials"),
    (3100, 3199, "Consumer Discretionary"),
    (3200, 3399, "Materials"),
    (3570, 3579, "Information Technology"),
    (3630, 3651, "Consumer Discretionary"),
    (3660, 3699, "Information Technology"),
    (3711, 3716, "Consumer Discretionary"),
    (3751, 3751, "Consumer Discretionary"),
    (3820, 3829, "Information Technology"),
    (3840, 3851, "Health Care"),
    (3400, 3899, "Industrials"),
    (3900, 3999, "Consumer Discretionary"),
    (4800, 4899, "Communication Services"),
    (4900, 4999, "Utilities"),
    (4000, 4799, "Industrials"),
    (5122, 5122, "Health Care"),
    (5140, 5149, "Consumer Staples"),
    (5000, 5199, "Industrials"),
    (5311, 5331, "Consumer Staples"),
    (5400, 5499, "Consumer Staples"),
    (5912, 5912, "Consumer Staples"),
    (5200, 5999, "Consumer Discretionary"),
    (6500, 6599, "Real Estate"),
    (6798, 6798, "Real Estate"),
    (6000, 6799, "Financials"),
    (7370, 7379, "Information Technology"),
    (7800, 7899, "Communication Services"),
    (7000, 7299, "Consumer Discretionary"),
    (7900, 7999, "Consumer Discretionary"),
    (7300, 7399, "Industrials"),
    (7500, 7549, "Industrials"),
    (7500, 7699, "Consumer Discretionary"),
    (8000, 8099, "Health Care"),
    (8200, 8299, "Consumer Discretionary"),
    (8300, 8399, "Health Care"),
    (8100, 8999, "Industrials"),
    (100, 999, "Consumer Staples"),
)

_TEXT_PATTERNS: Mapping[str, re.Pattern[str]] = MappingProxyType(
    {
        "reit": re.compile(
            r"\b(?:elected to be (?:taxed|treated) as an?|qualif(?:y|ies|ied) "
            r"(?:to be taxed )?as an?|operate(?:s|d)? (?:in a manner )?(?:so as )?"
            r"to qualify as an?|maintain (?:our|its) (?:status|qualification) as an?)\s+"
            r"(?:real estate investment trust|REIT)\b",
            re.I,
        ),
        "mortgage_reit": re.compile(
            r"\bmortgage (?:REIT|real estate investment trust)\b|"
            r"\b(?:primarily|principally|predominantly)\b[^.]{0,90}?"
            r"\bmortgage[- ](?:backed securities|loans|assets)\b|"
            r"\bmortgage-backed securities\b[^.]{0,40}\b(?:primarily|principally|predominantly)\b",
            re.I,
        ),
        "bank": re.compile(
            r"\b(?:is|are|became|remains|operates as|registered as|qualifies as|"
            r"elected to (?:be|become)(?: treated as)?)\s+(?:both\s+)?an?\s+"
            r"(?:bank holding company|financial holding company|"
            r"savings and loan holding company)\b",
            re.I,
        ),
        "insurer": re.compile(
            r"\b(?:insurance holding company|property and casualty insur(?:er|ance)|"
            r"life insurance compan(?:y|ies)|reinsurance compan(?:y|ies))\b",
            re.I,
        ),
    }
)


@dataclass(frozen=True)
class Classification:
    """Immutable company scope classification routing gates, valuation, and scoring."""

    kind: CompanyKind
    label: str
    sector: str | None
    commodity: str | None
    notes: tuple[str, ...] = ()


def _parse_sic_int(sic: str | None) -> int | None:
    """Parse an SEC SIC code string into an integer, returning None if invalid."""
    raw = str(sic or "").strip()
    try:
        return int(raw) if raw else None
    except ValueError:
        return None


def sector_from_sic(sic: str | None) -> str | None:
    """Map an SEC SIC code string to a GICS-style sector name, or None."""
    code = _parse_sic_int(sic)
    if code is None:
        return None
    return next((sector for low, high, sector in _SIC_SECTORS if low <= code <= high), None)


def commodity_exposure(sic: str | None) -> str | None:
    """Return a commodity-exposure label if sic identifies a commodity producer, else None."""
    return COMMODITY_SIC.get(str(sic or "").strip())


def text_flags(tenk_text: str | None) -> dict[str, bool]:
    """Scan 10-K prose for REIT, mortgage-REIT, bank-holding, and insurer indicators."""
    head = (tenk_text or "")[:TENK_SCAN_LIMIT]
    return {key: bool(pattern.search(head)) for key, pattern in _TEXT_PATTERNS.items()}


def _resolve_scope(
    sic_clean: str,
    sic_num: int,
    desc: str,
    flags: Mapping[str, bool],
) -> tuple[CompanyKind, str, tuple[str, ...]]:
    """Determine (CompanyKind, human_label, notes) from SIC code and 10-K cues."""
    if sic_clean in REIT_SICS or flags.get("reit"):
        base = desc if sic_clean in REIT_SICS else "10-K states REIT qualification"
        if flags.get("mortgage_reit"):
            return (
                CompanyKind.REIT_MORTGAGE,
                "Mortgage / lending REIT",
                (base, "10-K mortgage REIT"),
            )
        return CompanyKind.REIT, "Property-owning REIT", (base,)
    if sic_clean in BANK_SICS:
        return CompanyKind.BANK, "Bank", (desc,)
    if flags.get("bank") and FIN_SIC_MIN <= sic_num <= FIN_SIC_MAX:
        return CompanyKind.BANK, "Bank holding company", (desc, "10-K bank holding company")
    if INSURER_SIC_MIN <= sic_num <= INSURER_SIC_MAX or (
        flags.get("insurer") and FIN_SIC_MIN <= sic_num <= FIN_SIC_MAX
    ):
        return CompanyKind.INSURER, "Insurance carrier", (desc,)
    if OTHER_FIN_SIC_MIN <= sic_num <= OTHER_FIN_SIC_MAX or sic_num in OTHER_FIN_EXTRA_SICS:
        return CompanyKind.FINANCIAL, "Other financial company", (desc,)
    return CompanyKind.ORDINARY, "Ordinary company", (desc,)


def classify(
    sic: str,
    sic_description: str,
    flags: Mapping[str, bool] | None = None,
) -> Classification:
    """Classify a company into its gate/valuation scope, sector, and commodity exposure."""
    sic_clean = str(sic or "").strip()
    sic_num = _parse_sic_int(sic_clean) or 0
    desc = f"SIC {sic_clean} ({sic_description})" if sic_clean else "SIC code unavailable"
    kind, label, notes = _resolve_scope(sic_clean, sic_num, desc, flags or {})
    return Classification(
        kind=kind,
        label=label,
        sector=sector_from_sic(sic_clean),
        commodity=commodity_exposure(sic_clean),
        notes=notes,
    )
