"""SEC Form 8-K leadership, auditor, restatement, and M&A event extraction."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Any

from focused_financial.engine.errors import SecClientError
from focused_financial.engine.management_form4 import archive_url, filing_rows
from focused_financial.engine.sec_client import SecClient
from focused_financial.engine.text import html_to_text
from focused_financial.engine.util import DAYS_PER_YEAR, parse_date

EVENT_YEARS: int = 5  # 5-year lookback for leadership turnover, auditor changes, and restatements.
MAX_EVENTS: int = 30  # Bound 8-K document downloads per company to keep on-demand loads responsive.
MAX_ITEM_BODY_CHARS: int = 4000  # Cap extracted 8-K item prose length before sentence splitting.
MAX_SUMMARY_CHARS: int = 300  # Word-boundary truncation limit for one-sentence 8-K summaries.
ROLE_CONTEXT_WINDOW: int = 90  # Character radius around a role mention required for leave/join.
MAX_SCAN_SENTENCES: int = 12  # Inspect opening sentences of Item 5.02 to skip exhibit boilerplate.
MIN_SENTENCE_CHARS: int = 4  # Discard stray punctuation fragments shorter than 4 characters.

# SEC Form 8-K item numbers signaling governance, audit, and capital-allocation events.
EVENT_ITEMS: dict[str, str] = {
    "5.02": "Officers or directors",
    "4.01": "Auditor change",
    "4.02": "Restatement",
    "2.01": "Acquisition or disposal",
}

_ITEM_TITLES: dict[str, str] = {
    "5.02": (
        r"Departure of Directors or (?:Certain )?Officers.{0,240}?"
        r"Compensatory Arrangements of Certain Officers\.?"
    ),
    "4.01": r"Changes? in Registrant.?s Certifying Accountant\.?",
    "4.02": (
        r"Non-?Reliance on Previously Issued Financial Statements.{0,120}?(?:Review|Report)\.?"
    ),
    "2.01": r"Completion of Acquisition or Disposition of Assets\.?",
}
_ROLES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("CEO", re.compile(r"\bChief Executive Officer\b|\bCEO\b")),
    ("CFO", re.compile(r"\bChief Financial Officer\b|\bCFO\b")),
    ("COO", re.compile(r"\bChief Operating Officer\b|\bCOO\b")),
    ("Chair", re.compile(r"\bChair(?:man|woman|person)? of the Board\b|\bExecutive Chair")),
    ("Director", re.compile(r"\b(?:director|Board of Directors)\b", re.I)),
)
_LEAVE_RE = re.compile(
    r"\b(?:retire\w*|resign\w*|step(?:s|ping|ped)? down|depart\w*|terminat\w*|separat\w*|"
    r"leav(?:e|es|ing)|will not stand|transition(?:s|ing|ed)? "
    r"(?:from |his |her |their )?(?:role|position))\b",
    re.I,
)
_JOIN_RE = re.compile(
    r"\b(?:appoint\w*|elect\w*|named(?! executive)|promot\w*|succeed\w*|hired?|join\w*)\b",
    re.I,
)
_COMP_RE = re.compile(
    r"\b(?:compensat\w*|awards?|bonus\w*|salary|grants?|incentive|severance|retention)\b",
    re.I,
)
_BOUNDARY_RE = re.compile(r"[.;]\s+(?=[A-Z(])")
_FORMER_RE = re.compile(r"\bformer(?:ly)?\b[\w\s,]{0,25}$", re.I)
_REPORTS_TO_RE = re.compile(
    r"\breport(?:s|ing|ed)? (?:directly )?to (?:the |our |its )?(?:\w+'s )?$",
    re.I,
)
_OTHER_CO_RE = re.compile(r"\s*(?:and \w+\s*)?of ([A-Z][\w&.\-]*)")
_NEXT_SECTION_RE = re.compile(r"\bItem\s*\d\.\d\d\b|\bSIGNATURES?\b", re.I)

# Periods after abbreviations do not end a sentence (e.g. 'Meta Platforms, Inc.').
_ABBREVIATIONS: frozenset[str] = frozenset(
    {
        "inc",
        "corp",
        "co",
        "ltd",
        "llc",
        "plc",
        "mr",
        "mrs",
        "ms",
        "dr",
        "jr",
        "sr",
        "no",
        "st",
        "u.s",
        "e.g",
        "i.e",
        "vs",
        "approx",
    }
)
_GENERIC_NAME_WORDS: frozenset[str] = frozenset(
    {
        "inc",
        "corp",
        "corporation",
        "co",
        "company",
        "the",
        "holdings",
        "group",
        "plc",
        "ltd",
        "llc",
        "international",
        "incorporated",
        "limited",
        "and",
        "of",
        "new",
    }
)


def _split_sentences(text: str) -> list[str]:
    """Split prose into sentences while preserving abbreviations and initials."""
    out: list[str] = []
    start = 0
    for match in _BOUNDARY_RE.finditer(text):
        word_match = re.search(r"([\w.]+)$", text[start : match.start()])
        word = word_match.group(1).lower() if word_match else ""
        if match.group(0)[0] == "." and (len(word) == 1 or word in _ABBREVIATIONS):
            continue
        out.append(text[start : match.start() + 1].strip())
        start = match.end()
    out.append(text[start:].strip())
    return [sentence for sentence in out if len(sentence) >= MIN_SENTENCE_CHARS]


def _extract_item_body(text: str, item: str) -> str:
    """Return the longest prose body for an 8-K item, skipping table-of-contents hits."""
    best = ""
    title_pattern = rf"\s*[.:\-\u2013\u2014]?\s*{_ITEM_TITLES[item]}"
    for match in re.finditer(rf"Item\s*{re.escape(item)}\b", text, re.I):
        body = text[match.end() :]
        title = re.match(title_pattern, body, re.I | re.S)
        if title:
            body = body[title.end() :]
        nxt = _NEXT_SECTION_RE.search(body)
        end = nxt.start() if nxt else MAX_ITEM_BODY_CHARS
        cleaned = body[:end].strip(" .:;-\u2013\u2014\n")[:MAX_ITEM_BODY_CHARS]
        if len(cleaned) > len(best):
            best = cleaned
    return best


def _is_own_company_role(sentence: str, match: re.Match[str], own_words: set[str]) -> bool:
    """Return False for external-company titles or 'reporting to the CEO' references."""
    before = sentence[: match.start()]
    if _FORMER_RE.search(before) or _REPORTS_TO_RE.search(before):
        return False
    other = _OTHER_CO_RE.match(sentence[match.end() : match.end() + 60])
    if not other:
        return True
    token = other.group(1)
    return token.lower() in own_words or token in ("the", "The", "our", "Our")


def _role_changed_in_sentence(sentence: str, pattern: re.Pattern[str], own_words: set[str]) -> bool:
    """Return True when pattern matches an issuer role near a leave or join verb."""
    for match in pattern.finditer(sentence):
        start = max(0, match.start() - ROLE_CONTEXT_WINDOW)
        near = sentence[start : match.end() + ROLE_CONTEXT_WINDOW]
        has_action = bool(_LEAVE_RE.search(near) or _JOIN_RE.search(near))
        if has_action and _is_own_company_role(sentence, match, own_words):
            return True
    return False


def _detect_502_tags(body: str, sentences: list[str], own_words: set[str]) -> list[str]:
    """Identify officer/director role tags or Compensation for an Item 5.02 body."""
    tags: list[str] = []
    for sentence in sentences[:MAX_SCAN_SENTENCES]:
        for role, pattern in _ROLES:
            if role not in tags and _role_changed_in_sentence(sentence, pattern, own_words):
                tags.append(role)
    if not tags and _COMP_RE.search(body):
        tags.append("Compensation")
    return tags


def classify_8k_event(text: str, items: Sequence[str], issuer: str = "") -> dict[str, Any]:
    """Classify an 8-K filing into role/event tags and a concise summary sentence."""
    own_words = {
        w for w in re.findall(r"[a-z0-9]+", issuer.lower()) if w not in _GENERIC_NAME_WORDS
    }
    tags: list[str] = []
    summary = ""
    for item in items:
        body = _extract_item_body(text, item)
        sentences = _split_sentences(body)
        new_tags = (
            _detect_502_tags(body, sentences, own_words) if item == "5.02" else [EVENT_ITEMS[item]]
        )
        for tag in new_tags:
            if tag not in tags:
                tags.append(tag)
        if sentences and not summary:
            summary = sentences[0]
    if len(summary) > MAX_SUMMARY_CHARS:
        summary = summary[:MAX_SUMMARY_CHARS].rsplit(" ", 1)[0] + "\u2026"
    return {"tags": tags or [EVENT_ITEMS[items[0]]], "summary": summary}


def _classify_8k_row(
    client: SecClient, cik: int, row: Mapping[str, str], items: list[str], issuer: str
) -> dict[str, Any]:
    """Fetch and classify one matching 8-K filing row, degrading gracefully on SEC errors."""
    url = archive_url(cik, row)
    try:
        info = classify_8k_event(html_to_text(client.get_text(url)), items, issuer)
    except SecClientError as exc:
        info = {
            "tags": [EVENT_ITEMS[code] for code in items],
            "summary": f"(could not be read: {exc})",
        }
    return {"date": row["date"], "form": row["form"], "items": items, "url": url, **info}


def extract_8k_events(
    client: SecClient,
    cik: int,
    submissions: Mapping[str, Any],
    *,
    today: date,
    issuer: str = "",
) -> list[dict[str, Any]]:
    """Extract 5-year 8-K leadership, auditor, restatement, and M&A events."""
    since = today - timedelta(days=DAYS_PER_YEAR * EVENT_YEARS)
    issuer_name = issuer or str(submissions.get("name") or "")
    rows = filing_rows(client, submissions, since)
    events: list[dict[str, Any]] = []
    for row in rows:
        filing_date = parse_date(row["date"])
        if row["form"] not in ("8-K", "8-K/A") or filing_date is None or filing_date < since:
            continue
        items = list(
            dict.fromkeys(
                code for raw in row["items"].split(",") if (code := raw.strip()) in EVENT_ITEMS
            )
        )
        if not items:
            continue
        events.append(_classify_8k_row(client, cik, row, items, issuer_name))
        if len(events) >= MAX_EVENTS:
            break
    return events
