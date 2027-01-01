"""Issuer-name normalization and SEC company_tickers.json multi-key TickerIndex."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from focused_financial.engine.dividend_nport import TICKER_INDEX_TTL, Holding
from focused_financial.engine.filings import TICKERS_URL, is_valid_ticker, normalize_ticker
from focused_financial.engine.sec_client import SecClient

# Legal-form and filler tokens ignored on both N-PORT and SEC issuer names.
_STOP_WORDS: frozenset[str] = frozenset(
    {
        "inc",
        "incorporated",
        "corp",
        "corporation",
        "co",
        "cos",
        "company",
        "companies",
        "the",
        "and",
        "plc",
        "ltd",
        "limited",
        "llc",
        "lp",
        "nv",
        "sa",
        "ag",
        "se",
        "holdings",
        "holding",
        "hldgs",
        "group",
        "grp",
        "new",
        "class",
        "cl",
        "com",
        "ord",
        "shs",
        "de",
        "of",
    }
)
_SYNONYMS: Mapping[str, str] = {
    "bancorporation": "bancorp",
    "intl": "international",
    "natl": "national",
    "svcs": "services",
    "mfg": "manufacturing",
    "tech": "technologies",
    "technology": "technologies",
    "ctrs": "centers",
    "fincl": "financial",
    "finl": "financial",
}
SLASH_SUFFIX_RE = re.compile(r"\s*/.*$")
_PUNCT_STRIP_RE = re.compile(r"['’`.]")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

# Exact two-word prefix length for renamed/abbreviated issuer fallback lookup.
TWO_WORD_PREFIX: int = 2


def _words(name: str) -> list[str]:
    """Tokenize an issuer name into normalized core words with legal suffixes removed."""
    cleaned = SLASH_SUFFIX_RE.sub("", (name or "").lower())
    cleaned = _PUNCT_STRIP_RE.sub("", cleaned)
    tokens: list[str] = []
    prev_single = False
    for raw_tok in _NON_ALNUM_RE.sub(" ", cleaned).split():
        tok = _SYNONYMS.get(raw_tok, raw_tok)
        # Merge adjacent single letters: 'd r horton' -> 'dr horton', 's&t' -> 'st'.
        if len(tok) == 1 and prev_single:
            tokens[-1] += tok
            continue
        prev_single = len(tok) == 1
        tokens.append(tok)
    return [tok for tok in tokens if tok not in _STOP_WORDS]


def name_key(name: str) -> str:
    """Return an order-free normalized issuer key (e.g. ``DR Horton Inc`` == ``HORTON D R``)."""
    return " ".join(sorted(_words(name)))


def _first_words(name: str, count: int = TWO_WORD_PREFIX) -> str:
    """Return the first ``count`` normalized core words joined by spaces."""
    return " ".join(_words(name)[:count])


def _compact_name(name: str) -> str:
    """Return normalized words concatenated without spaces (``Towne Bank`` == ``TowneBank``)."""
    return "".join(_words(name))


@dataclass(frozen=True)
class Candidate:
    """SEC ticker directory candidate considered for price-confirmed holding matching."""

    ticker: str
    cik: str
    title: str


class TickerIndex:
    """SEC ``company_tickers.json`` index supporting exact, compact, prefix, and CIK lookups."""

    MAX_FIRST_WORD: int = 8  # Leading-word groups larger than 8 distinct CIKs are too generic.

    def __init__(self, rows: Sequence[Mapping[str, Any]]) -> None:
        """Build multi-key lookup tables from raw SEC company ticker rows."""
        self.by_key: dict[str, list[Candidate]] = {}
        self.by_compact: dict[str, list[Candidate]] = {}
        self.by_start: dict[str, list[Candidate]] = {}
        self.by_first: dict[str, list[Candidate]] = {}
        self.by_cik: dict[str, list[Candidate]] = {}
        self.by_ticker: dict[str, Candidate] = {}
        for row in rows:
            ticker = normalize_ticker(str(row.get("ticker") or ""))
            if not is_valid_ticker(ticker):
                continue
            cand = Candidate(ticker, str(row.get("cik_str") or ""), str(row.get("title") or ""))
            for table, key in (
                (self.by_key, name_key(cand.title)),
                (self.by_compact, _compact_name(cand.title)),
                (self.by_start, _first_words(cand.title)),
                (self.by_first, _first_words(cand.title, 1)),
            ):
                if key:
                    table.setdefault(key, []).append(cand)
            self.by_cik.setdefault(cand.cik, []).append(cand)
            self.by_ticker.setdefault(ticker, cand)

    @classmethod
    def load(cls, client: SecClient) -> TickerIndex:
        """Load SEC ``company_tickers.json`` via ``client`` and return a populated index."""
        raw = client.get_json(TICKERS_URL, ttl=TICKER_INDEX_TTL)
        rows = list(raw.values()) if isinstance(raw, Mapping) else list(raw)
        return cls(rows)

    def cik_of(self, ticker: str) -> str:
        """Return the SEC CIK string for ``ticker``, or empty string if unknown."""
        cand = self.by_ticker.get(ticker)
        return cand.cik if cand is not None else ""

    def _raw_matches(self, holding: Holding) -> list[Candidate]:
        """Find initial candidates by exact key, compact name, or safe leading-word prefix."""
        found: list[Candidate] = []
        for label in (holding.name, holding.title):
            key, compact = name_key(label), _compact_name(label)
            if key:
                found.extend(self.by_key.get(key, ()))
            if compact:
                found.extend(self.by_compact.get(compact, ()))
        if found:
            return found
        start = _first_words(holding.name)
        if len(start.split()) == TWO_WORD_PREFIX:
            found.extend(self.by_start.get(start, ()))
        if not found:
            first_word = _first_words(holding.name, 1)
            first = self.by_first.get(first_word, []) if first_word else []
            if len({cand.cik for cand in first}) <= self.MAX_FIRST_WORD:
                found.extend(first)
        return found

    def candidates(self, holding: Holding) -> list[Candidate]:
        """Return deduplicated candidates including all sibling share classes for each CIK."""
        out: list[Candidate] = []
        seen: set[str] = set()
        for cand in self._raw_matches(holding):
            for sibling in self.by_cik.get(cand.cik, (cand,)):
                if sibling.ticker not in seen:
                    seen.add(sibling.ticker)
                    out.append(sibling)
        return out
