"""Mandatory governance verdict engine (no dual-class or controlled companies)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from focused_financial.engine.governance_cover import (
    NOT_A_CLASS_RE,
    ShareClass,
    class_letter,
    cover_share_classes,
    listed_class_tickers,
)
from focused_financial.engine.governance_patterns import STRONG_KINDS
from focused_financial.engine.governance_scan import Signal, scan_text
from focused_financial.engine.models import GateStatus

# Bump whenever governance scanning rules change so cached filing extractions invalidate.
DETECTOR_VERSION: int = 1
MAJORITY_CONTROL_PCT: float = 50.0  # Threshold (> 50%) defining majority voting control.
MAX_CITED_SIGNALS: int = 4  # Cap cited evidence lines in notes/blockers for readability.


@dataclass(frozen=True)
class GovernanceResult:
    """Immutable audit result of the mandatory governance eligibility check."""

    status: GateStatus
    headline: str
    classes: tuple[ShareClass, ...] = ()
    signals: tuple[Signal, ...] = ()
    blockers: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    multi_class: bool | None = None
    listed_tickers: tuple[str, ...] = ()


def _class_key(sc: ShareClass) -> str:
    """Return stable deduplication identity for a ShareClass."""
    return sc.raw_member or sc.label


def _is_non_voting_class(sc: ShareClass, nv_letters: set[str]) -> bool:
    """Return True if sc is non-voting via cover label/titles or text signals."""
    if sc.is_non_voting:
        return True
    letter = (sc.letter or class_letter(sc.label) or "")[:1]
    return bool(letter and letter in nv_letters)


def _cite_signals(items: Sequence[Signal]) -> list[str]:
    """Format up to MAX_CITED_SIGNALS concise evidence bullets."""
    lines: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    for sig in items:
        key = (sig.kind, sig.source, sig.detail)
        if key not in seen and len(lines) < MAX_CITED_SIGNALS:
            seen.add(key)
            lines.append(f"{sig.label} ({sig.source}): {sig.detail or 'see excerpt'}.")
    return lines


def _infer_multi_class(
    filtered: Sequence[ShareClass],
    outstanding: Sequence[ShareClass],
    listed_group: Sequence[str],
) -> tuple[bool | None, list[str]]:
    """Determine whether the issuer has >= 2 common classes and build baseline notes."""
    members = {_class_key(c) for c in outstanding}
    unread = {_class_key(c) for c in filtered if not c.parsed} - members
    notes: list[str] = []
    if outstanding:
        noun = "class" if len(outstanding) == 1 else "classes"
        notes.append(f"Cover page reports {len(outstanding)} {noun} of common stock outstanding.")
    elif listed_group:
        notes.append(f"Multiple share classes are exchange-listed ({', '.join(listed_group)}).")
    else:
        notes.append("Share classes could not be read from the 10-K cover page.")
    if unread:
        notes.append("Another cover-page share-class count could not be parsed.")
    if len(members) >= 2:
        return True, notes
    if members and not unread:
        return False, notes
    return (True if listed_group else None), notes


def _check_fail(
    multi: bool | None,
    outstanding: Sequence[ShareClass],
    signals: Sequence[Signal],
) -> tuple[str, list[str]] | None:
    """Return (headline, evidence_notes) if a binding FAIL governance trigger applies."""
    controlled = [s for s in signals if s.kind == "controlled_company"]
    structural = [s for s in signals if s.kind in STRONG_KINDS]
    if controlled:
        return (
            "Controlled company: one person, group, or entity holds majority voting power.",
            _cite_signals(controlled + structural),
        )
    if multi and structural:
        return (
            "Dual-class share structure with unequal voting rights.",
            _cite_signals(structural),
        )
    nv_letters = {
        (class_letter(s.detail) or "")[:1] for s in signals if s.kind == "non_voting_public"
    } - {""}
    public = [c for c in outstanding if c.listed] or list(outstanding[:1])
    nv_pub = [c for c in public if _is_non_voting_class(c, nv_letters)]
    voting = [c for c in outstanding if not _is_non_voting_class(c, nv_letters)]
    if multi and nv_pub and voting:
        return (
            f"Publicly traded class ({nv_pub[0].label}) is non-voting while another class votes.",
            _cite_signals([s for s in signals if s.kind == "non_voting_public"]),
        )
    return None


def _check_unverified(
    multi: bool | None,
    signals: Sequence[Signal],
    *,
    tenk_read: bool,
    n_classes: int,
) -> tuple[str, list[str]] | None:
    """Return (headline, blockers) if governance evidence is incomplete or unverified."""
    if not tenk_read:
        return (
            "The latest 10-K could not be read, so the share structure is unverified.",
            ["Latest 10-K text was unavailable."],
        )
    if multi:
        msg = (
            f"{n_classes or 'Multiple'} share classes outstanding without automated control "
            "language; verify each class's voting rights in the 10-K and proxy."
        )
        return msg, [msg]
    structural = [s for s in signals if s.kind in STRONG_KINDS]
    weak_cc = [s for s in signals if s.kind == "controlled_mention"]
    if multi is None:
        msg = "Share classes could not be read from the 10-K cover page; verify manually."
        return msg, [msg, *_cite_signals(structural + weak_cc)]
    majority = [
        s
        for s in signals
        if s.kind == "fixed_voting_power" and (s.value or 0.0) > MAJORITY_CONTROL_PCT
    ]
    if majority:
        msg = "One class of common stock, yet filings cite >50% voting power; verify proxy."
        return msg, [msg, *_cite_signals(majority)]
    return None


def _pass_outcome(
    signals: Sequence[Signal], proxy_read: bool, notes: list[str]
) -> tuple[str, tuple[Signal, ...], tuple[str, ...], list[str]]:
    """Mark leftover structure passages as uncounted context and build PASS text."""
    ignored = {id(s) for s in signals if s.kind in STRONG_KINDS or s.kind == "controlled_mention"}
    updated = tuple(replace(s, counted=False) if id(s) in ignored else s for s in signals)
    docs = "latest 10-K and proxy statement" if proxy_read else "latest 10-K"
    warnings = () if proxy_read else ("No proxy statement available; result based on 10-K only.",)
    if ignored:
        notes.append(f"{len(ignored)} non-applicable structure passage(s) shown as context only.")
    headline = f"One class of common stock and no controlling holder found in the {docs}."
    return headline, updated, warnings, notes


def decide_governance(
    classes: Sequence[ShareClass],
    signals: Sequence[Signal],
    *,
    tenk_read: bool,
    proxy_read: bool,
    tickers: Sequence[str] = (),
) -> GovernanceResult:
    """Apply binding governance rules to cover-page share classes and extracted text signals."""
    filtered = tuple(c for c in classes if not NOT_A_CLASS_RE.search(c.label or ""))
    outstanding = tuple(sorted((c for c in filtered if c.shares > 0), key=lambda c: -c.shares))
    listed_group = tuple(listed_class_tickers(tickers))
    multi, notes = _infer_multi_class(filtered, outstanding, listed_group)
    status, final_sigs = GateStatus.PASS, tuple(signals)
    blockers: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    fail = _check_fail(multi, outstanding, signals)
    if fail is not None:
        status, headline = GateStatus.FAIL, fail[0]
        notes.extend(fail[1])
    else:
        unverified = _check_unverified(
            multi, signals, tenk_read=tenk_read, n_classes=len(outstanding)
        )
        if unverified is not None:
            status, headline, blockers = GateStatus.UNVERIFIED, unverified[0], tuple(unverified[1])
        else:
            headline, final_sigs, warnings, notes = _pass_outcome(signals, proxy_read, notes)
    return GovernanceResult(
        status,
        headline,
        filtered,
        final_sigs,
        blockers,
        warnings,
        tuple(notes),
        multi,
        listed_group,
    )


__all__ = [
    "DETECTOR_VERSION",
    "GovernanceResult",
    "ShareClass",
    "Signal",
    "cover_share_classes",
    "decide_governance",
    "listed_class_tickers",
    "scan_text",
]
