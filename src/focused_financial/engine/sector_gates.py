"""REIT (R1-R4) and Bank (K1-K4) financial-strength replacement gates and manual staleness."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from focused_financial.engine.config import (
    BANK_MAX_NPL_RATIO,
    BANK_MIN_ALLOWANCE_TO_NPL,
    BANK_MIN_CET1,
    BANK_MIN_CET1_HEADROOM,
    BANK_MIN_LCR,
    BANK_MIN_NSFR,
    BANK_MIN_TIER1_LEVERAGE,
    REIT_MAX_NET_DEBT_TO_EBITDARE,
    REIT_MAX_PAYOUT,
    REIT_MIN_FIXED_CHARGE_COVERAGE,
    REIT_MIN_FUNDING_COVERAGE,
    REIT_MIN_STRESSED_COVERAGE,
)
from focused_financial.engine.models import CompanyKind, GateResult, GateStatus
from focused_financial.engine.util import is_number

PCT_SCALE: float = 100.0  # Convert decimal policy thresholds (e.g. 0.80) to percentage points.

_REIT_NOT_AUTOMATED: tuple[str, ...] = (
    "R1: deduct only unrestricted cash; include proportionate JV debt and preferred capital.",
    "R2: use consistent TTM periods and include capitalized interest.",
    "R3: deduct recurring maintenance/leasing capex and SBC when AFFO excludes them.",
    "R4: exclude assumed new equity or uncommitted refinancing; include development commitments.",
)
_BANK_NOT_AUTOMATED: tuple[str, ...] = (
    "K1: use the bank's total CET1 requirement including stress capital buffers and surcharges.",
    "K2: exemption from publishing LCR/NSFR is not a pass; reconstruct from regulatory filings.",
    "K3: review loan concentrations, restructurings, and charge-offs alongside headline coverage.",
    "K4: include unrealized losses, uninsured deposits, and wholesale funding maturities.",
)


def manual_state(
    manual: Mapping[str, Any] | None, basis: str
) -> tuple[Mapping[str, Any] | None, bool]:
    """Return (manual_data, is_stale); stale when basis differs from manual['basis']."""
    if not manual:
        return None, False
    return manual, bool(basis) and manual.get("basis") != basis


def parse_manual_float(data: Mapping[str, Any], key: str) -> float | None:
    """Parse a finite numeric field from a manual-input mapping, or None."""
    raw = data.get(key)
    if raw is None or raw == "" or isinstance(raw, bool):
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if is_number(val) else None


def _parse_flag(data: Mapping[str, Any], key: str) -> bool | None:
    """Parse an explicit boolean/yes-no field from manual inputs, or None if unset."""
    raw = data.get(key)
    if raw in (True, "true", "yes", "1", 1):
        return True
    if raw in (False, "false", "no", "0", 0):
        return False
    return None


def _combine_checks(checks: Sequence[tuple[str, bool | None, str]]) -> GateStatus:
    """Combine individual test outcomes (any FAIL -> FAIL; any None -> UNVERIFIED; else PASS)."""
    if any(ok is False for _, ok, _ in checks):
        return GateStatus.FAIL
    if any(ok is None for _, ok, _ in checks):
        return GateStatus.UNVERIFIED
    return GateStatus.PASS


def _format_checks(checks: Sequence[tuple[str, bool | None, str]]) -> list[str]:
    """Format individual replacement-test results as concise audit note lines."""
    lines: list[str] = []
    for test_id, ok, detail in checks:
        tag = "UNVERIFIED" if ok is None else ("PASS" if ok else "FAIL")
        lines.append(f"{test_id} ({tag}): {detail}")
    return lines


def _reit_checks(data: Mapping[str, Any]) -> list[tuple[str, bool | None, str]]:
    """Evaluate R1-R4 property-REIT replacement tests against binding config thresholds."""
    r1 = parse_manual_float(data, "r1_net_debt_to_ebitdare")
    r2 = parse_manual_float(data, "r2_fixed_charge_coverage")
    r3 = parse_manual_float(data, "r3_payout_pct")
    r4a = parse_manual_float(data, "r4_funding_coverage_pct")
    r4b = parse_manual_float(data, "r4_stressed_coverage")
    r4c = _parse_flag(data, "r4_no_breach")
    max_pay = REIT_MAX_PAYOUT * PCT_SCALE
    min_fund = REIT_MIN_FUNDING_COVERAGE * PCT_SCALE
    r1_ok = None if r1 is None else r1 <= REIT_MAX_NET_DEBT_TO_EBITDARE
    r2_ok = None if r2 is None else r2 >= REIT_MIN_FIXED_CHARGE_COVERAGE
    r3_ok = None if r3 is None else (0.0 <= r3 <= max_pay)
    r4_ok = (
        None
        if (r4a is None or r4b is None or r4c is None)
        else (r4a >= min_fund and r4b >= REIT_MIN_STRESSED_COVERAGE and r4c)
    )
    return [
        ("R1", r1_ok, f"Net debt/EBITDAre <= {REIT_MAX_NET_DEBT_TO_EBITDARE:.1f}x (got {r1})"),
        ("R2", r2_ok, f"Fixed-charge coverage >= {REIT_MIN_FIXED_CHARGE_COVERAGE:.1f}x (got {r2})"),
        ("R3", r3_ok, f"Payout/AFFO <= {max_pay:.0f}% (got {r3})"),
        (
            "R4",
            r4_ok,
            f"Funding >= {min_fund:.0f}% & stressed >= {REIT_MIN_STRESSED_COVERAGE:.1f}x "
            f"(got {r4a}, {r4b}, no_breach={r4c})",
        ),
    ]


def reit_gate(kind: CompanyKind, manual: Mapping[str, Any] | None, basis: str) -> GateResult:
    """Evaluate binding REIT gate: automatic FAIL for mortgage REITs, R1-R4 for equity REITs."""
    m, stale = manual_state(manual, basis)
    data: Mapping[str, Any] = m if (m and not stale) else {}
    if kind is CompanyKind.REIT_MORTGAGE or data.get("reit_type") == "mortgage":
        return GateResult(
            gate="financial",
            kind=kind,
            status=GateStatus.FAIL,
            headline="Mortgage REIT: ineligible under binding property-REIT policy.",
            not_automated=_REIT_NOT_AUTOMATED,
            manual_stale=stale,
        )
    return _sector_gate_result(kind, _reit_checks(data), m, stale, _REIT_NOT_AUTOMATED)


def _eval_k1(data: Mapping[str, Any]) -> tuple[str, bool | None, str]:
    """Evaluate Bank K1 capital ratios and regulatory headroom."""
    cet1 = parse_manual_float(data, "k1_cet1_pct")
    req = parse_manual_float(data, "k1_cet1_requirement_pct")
    lev = parse_manual_float(data, "k1_tier1_leverage_pct")
    met = _parse_flag(data, "k1_all_requirements_met")
    ok = (
        None
        if (cet1 is None or req is None or lev is None or met is None)
        else (
            cet1 >= BANK_MIN_CET1 * PCT_SCALE
            and (cet1 - req) >= BANK_MIN_CET1_HEADROOM * PCT_SCALE
            and lev >= BANK_MIN_TIER1_LEVERAGE * PCT_SCALE
            and met
        )
    )
    return ("K1", ok, f"CET1={cet1}%, req={req}%, Tier1={lev}%, compliant={met}")


def _bank_checks(data: Mapping[str, Any]) -> list[tuple[str, bool | None, str]]:
    """Evaluate K1-K4 bank replacement tests against binding config thresholds."""
    lcr = parse_manual_float(data, "k2_lcr_pct")
    nsfr = parse_manual_float(data, "k2_nsfr_pct")
    npl = parse_manual_float(data, "k3_npl_pct")
    cov = parse_manual_float(data, "k3_allowance_to_npl_pct")
    k4_ok = _parse_flag(data, "k4_downside_pass")
    k2_ok = (
        None
        if (lcr is None or nsfr is None)
        else (lcr >= BANK_MIN_LCR * PCT_SCALE and nsfr >= BANK_MIN_NSFR * PCT_SCALE)
    )
    k3_ok: bool | None = None
    if npl is not None:
        if npl == 0.0:
            k3_ok = True if str(data.get("note") or "").strip() else None
        elif cov is not None:
            k3_ok = (
                npl <= BANK_MAX_NPL_RATIO * PCT_SCALE
                and cov >= BANK_MIN_ALLOWANCE_TO_NPL * PCT_SCALE
            )
    return [
        _eval_k1(data),
        ("K2", k2_ok, f"LCR={lcr}%, NSFR={nsfr}%"),
        ("K3", k3_ok, f"NPL={npl}%, allowance/NPL={cov}%"),
        ("K4", k4_ok, f"Severe downside scenario pass={k4_ok}"),
    ]


def _sector_gate_result(
    kind: CompanyKind,
    checks: Sequence[tuple[str, bool | None, str]],
    manual: Mapping[str, Any] | None,
    stale: bool,
    not_automated: tuple[str, ...],
) -> GateResult:
    """Assemble an immutable GateResult for equity REIT or Bank replacement checks."""
    label = "REIT" if kind is CompanyKind.REIT else "Bank"
    tag = "R1-R4" if kind is CompanyKind.REIT else "K1-K4"
    blockers = (
        [f"{label} inputs from {str(manual.get('entered_at', '?'))[:10]} are stale; re-verify."]
        if (manual and stale)
        else []
    )
    status = _combine_checks(checks)
    if blockers and status is not GateStatus.FAIL:
        status = GateStatus.UNVERIFIED
    notes = _format_checks(checks)
    if manual and not stale and manual.get("note"):
        notes.append(f"Manual note: {manual['note']}")
    headlines = {
        GateStatus.PASS: f"All four {label} replacement tests ({tag}) pass on verified inputs.",
        GateStatus.FAIL: f"A {label} replacement test ({tag}) fails — no investment at any price.",
        GateStatus.UNVERIFIED: f"{label} replacement tests ({tag}) are incomplete or stale.",
    }
    return GateResult(
        gate="financial",
        kind=kind,
        status=status,
        headline=headlines[status],
        blockers=tuple(blockers),
        notes=tuple(notes),
        not_automated=not_automated,
        manual_applied=bool(manual and not stale),
        manual_stale=stale,
    )


def bank_gate(manual: Mapping[str, Any] | None, basis: str) -> GateResult:
    """Evaluate binding Bank replacement gate (K1-K4) from filing-verified regulatory inputs."""
    m, stale = manual_state(manual, basis)
    data: Mapping[str, Any] = m if (m and not stale) else {}
    return _sector_gate_result(CompanyKind.BANK, _bank_checks(data), m, stale, _BANK_NOT_AUTOMATED)
