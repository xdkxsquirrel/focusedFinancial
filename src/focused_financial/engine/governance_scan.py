"""Text-signal scanner for 10-K and proxy voting-structure and control disclosures."""

from __future__ import annotations

import re
from dataclasses import dataclass

from focused_financial.engine.config import (
    GOVERNANCE_MAX_CONTROL_PCT,
    GOVERNANCE_MIN_CONTROL_PCT,
)
from focused_financial.engine.governance_patterns import (
    BOARD_RE,
    CC_AFFIRM_RE,
    CC_CLAUSE_WINDOW_CHARS,
    CC_CONDITIONAL_RE,
    CC_FORMER_RE,
    CC_NEAR_WINDOW_CHARS,
    CC_NEG_RE,
    CC_NON_PREFIX_RE,
    CC_RE,
    CC_TABLE_NO_RE,
    CLASS_REF_RE,
    DUAL_RE,
    FORMER_RE,
    FRACTION_VOTE_RE,
    HYPOTHETICAL_RE,
    KIND_LABELS,
    NONVOTING_RE,
    NV_CLASS_RES,
    NV_COVER_PREFIX_CHARS,
    NV_COVER_RE,
    PREFERRED_AFTER_RE,
    PREFERRED_LOOKAHEAD_CHARS,
    PREFERRED_NEAR_RE,
    PREFERRED_RE,
    PUBLIC_WORD_RE,
    STRONG_KINDS,
    TRANSACTION_RE,
    VOTES_RE,
    VP_RE,
    VP_THRESHOLD_RE,
    VP_THRESHOLD_WINDOW_CHARS,
    is_about_other_entity,
    is_about_preferred,
    is_negated,
    issuer_words,
    parse_vote_number,
)
from focused_financial.engine.text import sentence_around, snippet


@dataclass(frozen=True)
class Signal:
    """Single voting-structure or control signal extracted from a 10-K or proxy filing."""

    kind: str
    source: str
    url: str
    snippet: str
    detail: str = ""
    strength: str = "strong"
    value: float | None = None
    counted: bool = True

    @property
    def label(self) -> str:
        """Return human-readable label describing this signal kind."""
        return KIND_LABELS.get(self.kind, self.kind)


class _Scanner:
    """Stateful single-document collector enforcing per-kind caps and false-positive filters."""

    def __init__(self, text: str, source: str, url: str, per_kind: int, issuer: str) -> None:
        self.text = text
        self.source = source
        self.url = url
        self.per_kind = per_kind
        self.own_words = issuer_words(issuer)
        self.out: list[Signal] = []
        self._counts: dict[str, int] = {}

    def record(
        self,
        kind: str,
        match: re.Match[str],
        *,
        detail: str = "",
        strength: str = "strong",
        value: float | None = None,
    ) -> None:
        """Filter false positives on strong signals and append capped Signal records."""
        if kind in STRONG_KINDS:
            if is_negated(self.text, match.start()):
                return
            sent = sentence_around(self.text, match.start(), match.end())
            if (
                HYPOTHETICAL_RE.search(sent)
                or FORMER_RE.search(sent)
                or TRANSACTION_RE.search(sent)
            ):
                return
            if kind in {"super_voting", "low_vote"} and is_about_preferred(
                self.text, match.start(), match.end()
            ):
                kind, strength = "preferred_votes", "info"
        key = f"{kind}|{strength}|{detail if kind == 'non_voting_public' else ''}"
        if self._counts.get(key, 0) >= self.per_kind:
            return
        self._counts[key] = self._counts.get(key, 0) + 1
        excerpt = snippet(self.text, match.start(), match.end())
        self.out.append(Signal(kind, self.source, self.url, excerpt, detail, strength, value))


def _scan_controlled(scanner: _Scanner) -> None:
    """Scan for affirmative, conditional, negated, or ambiguous controlled-company prose."""
    text = scanner.text
    for match in CC_RE.finditer(text):
        before = text[max(0, match.start() - CC_CLAUSE_WINDOW_CHARS) : match.start()]
        cut = max(before.rfind(". "), before.rfind("; "))
        near = (before[cut + 2 :] if cut >= 0 else before)[-CC_NEAR_WINDOW_CHARS:]
        if CC_NON_PREFIX_RE.search(before) or CC_TABLE_NO_RE.match(text, match.end()):
            scanner.record("controlled_negated", match, strength="info")
        elif CC_CONDITIONAL_RE.search(near):
            scanner.record(
                "controlled_company", match, detail="conditional 'cease to be' implies current"
            )
        elif CC_NEG_RE.search(near) or CC_FORMER_RE.search(near):
            scanner.record("controlled_negated", match, strength="info")
        elif CC_AFFIRM_RE.search(near):
            scanner.record("controlled_company", match)
        else:
            scanner.record("controlled_mention", match, strength="weak")


def _scan_votes_and_board(scanner: _Scanner) -> None:
    """Scan for super-voting, low-vote fractions, board-control classes, and dual-class terms."""
    text = scanner.text
    for match in VOTES_RE.finditer(text):
        num = parse_vote_number(match.group(1))
        if num is None or num == 1.0 or num <= 0:
            continue
        kind = "super_voting" if num > 1.0 else "low_vote"
        scanner.record(kind, match, detail=f"{match.group(1)} votes per share")
    for match in FRACTION_VOTE_RE.finditer(text):
        scanner.record("low_vote", match, detail=f"{match.group(1)} of one vote")
    for match in BOARD_RE.finditer(text):
        if CLASS_REF_RE.search(sentence_around(text, match.start(), match.end())):
            scanner.record("board_control", match, detail=match.group(0))
    for match in DUAL_RE.finditer(text):
        scanner.record("dual_class", match, detail=match.group(0))


def _scan_voting_power(scanner: _Scanner) -> None:
    """Scan for fixed voting-power blocks held by a class or controlling holder."""
    text = scanner.text
    for match in VP_RE.finditer(text):
        pct = float(match.group(1)) + (1.0 / 3.0 if match.group(2) else 0.0)
        if not (GOVERNANCE_MIN_CONTROL_PCT <= pct <= GOVERNANCE_MAX_CONTROL_PCT):
            continue
        before = text[max(0, match.start() - VP_THRESHOLD_WINDOW_CHARS) : match.start()]
        sent = sentence_around(text, match.start(), match.end())
        if (
            VP_THRESHOLD_RE.search(before)
            or not CLASS_REF_RE.search(sent)
            or PUBLIC_WORD_RE.search(sent)
            or is_about_other_entity(text, match.end(), scanner.own_words)
        ):
            continue
        scanner.record(
            "fixed_voting_power", match, detail=f"{pct:.1f}% of voting power", value=round(pct, 2)
        )


def _scan_nonvoting(scanner: _Scanner) -> None:
    """Scan for named non-voting common share classes and non-voting mentions."""
    text = scanner.text
    for rx in NV_CLASS_RES:
        for match in rx.finditer(text):
            tail = text[match.end() : match.end() + PREFERRED_LOOKAHEAD_CHARS]
            if (
                PREFERRED_RE.search(match.group(0))
                or PREFERRED_AFTER_RE.match(text, match.end())
                or PREFERRED_NEAR_RE.match(tail)
            ):
                continue
            scanner.record(
                "non_voting_public", match, detail=f"Class {match.group(1)}", strength="weak"
            )
    for match in NONVOTING_RE.finditer(text):
        if NV_COVER_RE.search(text[max(0, match.start() - NV_COVER_PREFIX_CHARS) : match.end()]):
            continue
        if CLASS_REF_RE.search(sentence_around(text, match.start(), match.end())):
            scanner.record("non_voting", match, strength="weak")


def scan_text(
    text: str, source: str, url: str, *, per_kind: int = 3, issuer: str = ""
) -> list[Signal]:
    """Scan 10-K or proxy prose for voting-control and unequal share-class signals."""
    if not text:
        return []
    scanner = _Scanner(text, source, url, per_kind, issuer)
    _scan_controlled(scanner)
    _scan_votes_and_board(scanner)
    _scan_voting_power(scanner)
    _scan_nonvoting(scanner)
    return scanner.out
