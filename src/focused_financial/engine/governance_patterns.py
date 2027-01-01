"""Compiled voting-structure patterns and false-positive text filters for governance."""

from __future__ import annotations

import re

NEGATION_WINDOW_CHARS: int = 45  # Lookback window detecting leading negations ("does not have").
SENTENCE_LOOKBACK_CHARS: int = 600  # Max backward scan isolating the enclosing sentence/clause.
PREFERRED_LOOKAHEAD_CHARS: int = (
    40  # Lookahead checking if a class label refers to preferred stock.
)
CC_CLAUSE_WINDOW_CHARS: int = 160  # Lookback isolating the clause before "controlled company".
CC_NEAR_WINDOW_CHARS: int = 80  # Trailing clause window checking affirmative vs. negated status.
VP_THRESHOLD_WINDOW_CHARS: int = 60  # Lookback filtering threshold clauses ("more than 50%").
NV_COVER_PREFIX_CHARS: int = (
    12  # Prefix window skipping standard "voting and non-voting" boilerplate.
)

NUMBER_WORDS: dict[str, float] = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "twenty-five": 25,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
    "one hundred": 100,
    "hundred": 100,
    "one thousand": 1000,
    "thousand": 1000,
}
_WORDS_ALT = "|".join(sorted((re.escape(w) for w in NUMBER_WORDS), key=len, reverse=True))

CC_RE = re.compile(r"controlled company", re.I)
CC_NON_PREFIX_RE = re.compile(r"\bnon[- ]?$", re.I)
CC_TABLE_NO_RE = re.compile(r"[\s:|\-\u2013\u2014\"\u201d']{0,4}(?:no|n/a|none)\b", re.I)
CC_CONDITIONAL_RE = re.compile(
    r"\b(?:if|when|once|until|in the event)\b[^.]{0,50}\bcease to (?:be|qualify as)\b", re.I
)
CC_NEG_RE = re.compile(r"\b(?:not|no longer|never|neither|nor|ceased|ceases)\b", re.I)
CC_FORMER_RE = re.compile(
    r"\b(?:until|prior to|before|previously|formerly|at the time of)\b[^.;]*?"
    r"\b(?:was|were|qualified|had been|used to be)\b",
    re.I,
)
CC_AFFIRM_RE = re.compile(
    r"\b(?:we are|we're|we qualify|qualif(?:y|ies|ied) as|is a|are a|is considered|are considered|"
    r"deemed|status as|as a|rel(?:y|ies|ied|ying) (?:up)?on|avail(?:ed|s)? "
    r"(?:ourselves|itself|themselves) of|elected to rely|eligible for|we have elected|we currently|"
    r"we remain|remains? a|continue to be)\b",
    re.I,
)

VOTES_RE = re.compile(
    rf"\b(\d+(?:,\d{{3}})*(?:\.\d+)?|{_WORDS_ALT})\s+votes?\s+"
    r"(?:per|for each|on each|for every|in respect of each)\s+(?:outstanding\s+)?share",
    re.I,
)
FRACTION_VOTE_RE = re.compile(
    r"\b(one[- ][a-z]+(?:[- ][a-z]+)*th|\d+\s*/\s*[\d,]+(?:th)?)"
    r"(?:\s*\([^)]{1,30}\))?\s+of\s+(?:one|a|1)\s+vote",
    re.I,
)
BOARD_RE = re.compile(
    r"\belect(?:s|ed|ing)?\s+(?:up to\s+)?(?:three-quarters|three quarters|three-fourths|75%|"
    r"a majority|the majority|majority|two-thirds|all but \w+)\s+(?:\w+\s+){0,2}?of\s+"
    r"(?:the\s+|our\s+|its\s+)?(?:\w+\s+)?(?:board|directors|members of)",
    re.I,
)
VP_RE = re.compile(
    r"(\d{1,2}(?:\.\d+)?)(\s*1\s*/\s*3)?\s*%\s+of\s+(?:[a-z]+\s+){0,4}?voting\s+power", re.I
)
VP_THRESHOLD_RE = re.compile(
    r"(?:more than|at least|less than|exceeds?|exceeding|in excess of|greater than|fewer than|"
    r"below|above|up to|no less than|not less than|minimum of|threshold|over|or more|falls?|"
    r"fall below|drops?)\W*(?:\w+\W+){0,4}$",
    re.I,
)
DUAL_RE = re.compile(
    r"\b(?:dual|multi|multiple)[- ]class(?:es)?\b"
    r"(?:\s+(?:common\s+)?(?:stock|share|capital|voting|ownership|equity))?"
    r"\s+(?:structure|system|capitali[sz]ation)|"
    r"\bsuper[- ]?voting\s+(?:shares?|stock|common|class(?:es)?|rights|power|structure)\b|"
    r"\bhigh[- ]vote\s*(?:/|and\b|or\b|shares?\b|stock\b|class|common\b|structure\b)|"
    r"\bnon-?dilutable\b[^.]{0,60}\bvoting",
    re.I,
)

HYPOTHETICAL_RE = re.compile(
    r"\b(?:may|could|might)\s+(?:include|issue|be issued|create|designate|authorize|grant)\b|"
    r"blank[- ]check|without (?:further )?(?:stockholder|shareholder) (?:approval|action|vote)",
    re.I,
)
FORMER_RE = re.compile(
    r"\b(?:was|were|has been|have been|had been)\s+(?:\w+\s+)?(?:eliminated|collapsed|reclassified|"
    r"retired|terminated|sunset(?:ted)?|converted|cancell?ed|phased out)\b|"
    r"\bautomatically converted\b|"
    r"\b(?:eliminat(?:ed|ing)|sunset of|following the sunset|transitioned to|legacy|formerly)\b|"
    r"\bprior\b(?!\s+(?:to|years?|periods?|fiscal|quarters?|months?|approval|consent|notice|written)\b)|"
    r"\bpreviously\b(?!\s+(?:disclosed|reported|announced|discussed|described|noted|mentioned)\b)",
    re.I,
)
TRANSACTION_RE = re.compile(r"\bin favor of\b|\bwritten consent\b", re.I)
PREFERRED_RE = re.compile(r"\bpreferred\b", re.I)
PREFERRED_AFTER_RE = re.compile(r"\s*(?:of|for each share of)\b[^.;]{0,40}?\bpreferred\b", re.I)
PREFERRED_NEAR_RE = re.compile(r"[^.;]{0,30}?\bpreferred\b", re.I)
COMMON_RE = re.compile(r"\bcommon\b|\bordinary shares\b", re.I)
PUBLIC_WORD_RE = re.compile(r"\bpublic\b", re.I)

OF_ENTITY_RE = re.compile(
    r"\s+of\s+(?:the\s+)?(?:(?:aggregate|outstanding|issued|total|combined|common|and)\s+)*"
    r"(?:(?:shares|stock|units|interests|securities|equity)\s+of\s+(?:the\s+)?)?([A-Z][\w&\-]*)"
)
SELF_WORDS: frozenset[str] = frozenset(
    {
        "Company",
        "Corporation",
        "Registrant",
        "Issuer",
        "Class",
        "Series",
        "Common",
        "Our",
        "Its",
        "Board",
    }
)
GENERIC_NAME_WORDS: frozenset[str] = frozenset(
    {
        "inc",
        "corp",
        "corporation",
        "co",
        "company",
        "companies",
        "the",
        "holdings",
        "holding",
        "group",
        "plc",
        "ltd",
        "llc",
        "lp",
        "sa",
        "nv",
        "ag",
        "se",
        "international",
        "incorporated",
        "limited",
        "trust",
        "and",
        "of",
        "new",
        "de",
        "del",
    }
)

NONVOTING_RE = re.compile(
    r"\bnon-?\s?voting\b|\bno voting rights\b|\bnot entitled to vote\b|\bwithout voting rights\b|"
    r"\bno right to vote\b|\b(?:do|does) not have (?:any )?voting rights\b|"
    r"\blimited voting rights\b|\bentitled to vote only\b",
    re.I,
)
NV_COVER_RE = re.compile(r"\bvoting (?:and|or) non-?\s?voting\b", re.I)
_CLASS_CAP = r"(?-i:[Cc]lass|CLASS)\s+(?-i:([A-Z]))(?:-?\d)?\b"
NV_CLASS_RES: tuple[re.Pattern[str], ...] = (
    re.compile(_CLASS_CAP + r"\W{0,3}\s*non-?\s?voting\b", re.I),
    re.compile(r"\bnon-?\s?voting\s+" + _CLASS_CAP, re.I),
    re.compile(
        _CLASS_CAP + r"\s+(?:common\s+|ordinary\s+|capital\s+)?(?:stock|shares?)\b"
        r"(?:(?!(?-i:[Cc]lass|CLASS)\s+(?-i:[A-Z])\b)[^.;]){0,60}?"
        r"(?:\(\s*our\s+non-?\s?voting|\b(?:is|are)\s+(?:a\s+)?(?:generally\s+)?non-?\s?voting|"
        r"\bha(?:s|ve)\s+no\s+voting\s+rights|"
        r"\b(?:is|are)\s+not\s+entitled\s+to\s+vote\s+on\s+any\s+matters?|"
        r"\b(?:do|does)\s+not\s+have\s+(?:any )?voting\s+rights)",
        re.I,
    ),
)
CLASS_REF_RE = re.compile(r"(?-i:\b(?:Class|CLASS|class|Series|SERIES))\s+(?-i:[A-Z])(?:-?\d)?\b")
NEGATED_RE = re.compile(r"\b(?:not|no|without|nor|never|neither|lacks?)\b(?:\W+\w+){0,3}\W*$", re.I)

STRONG_KINDS: frozenset[str] = frozenset(
    {"super_voting", "low_vote", "board_control", "fixed_voting_power", "dual_class"}
)
KIND_LABELS: dict[str, str] = {
    "controlled_company": "Declares 'controlled company' status",
    "super_voting": "Super-voting shares",
    "low_vote": "Low-vote shares",
    "board_control": "A share class elects most of the board",
    "fixed_voting_power": "A class or holder has a fixed share of voting power",
    "dual_class": "Describes a dual-class structure",
    "non_voting_public": "Non-voting class of common stock",
    "non_voting": "Non-voting share class",
    "preferred_votes": "Votes attached to preferred stock",
    "controlled_mention": "Mentions 'controlled company' (status unclear)",
    "controlled_negated": "States it is not (or no longer) a controlled company",
}


def parse_vote_number(token: str) -> float | None:
    """Convert a numeric digit or English word token into a vote count."""
    cleaned = token.lower().replace(",", "")
    if cleaned in NUMBER_WORDS:
        return NUMBER_WORDS[cleaned]
    try:
        return float(cleaned)
    except ValueError:
        return None


def issuer_words(issuer: str) -> set[str]:
    """Return distinctive lowercase name tokens for issuer (e.g. 'NIKE, Inc.' -> {'nike'})."""
    return {
        w
        for w in re.findall(r"[a-z0-9]+", (issuer or "").lower())
        if len(w) > 1 and w not in GENERIC_NAME_WORDS
    }


def is_negated(text: str, start: int) -> bool:
    """Return True when a negation word immediately precedes start."""
    return bool(NEGATED_RE.search(text[max(0, start - NEGATION_WINDOW_CHARS) : start]))


def is_about_preferred(text: str, start: int, end: int) -> bool:
    """Return True when votes-per-share wording applies to preferred rather than common stock."""
    if PREFERRED_AFTER_RE.match(text, end):
        return True
    floor = max(0, start - SENTENCE_LOOKBACK_CHARS)
    cut = max(text.rfind(". ", floor, start), text.rfind("; ", floor, start))
    before = text[cut + 2 if cut >= 0 else floor : start]
    last_pref = max((m.end() for m in PREFERRED_RE.finditer(before)), default=-1)
    last_common = max((m.end() for m in COMMON_RE.finditer(before)), default=-1)
    return last_pref > last_common


def is_about_other_entity(text: str, end: int, own_words: set[str]) -> bool:
    """Return True when '...% of voting power of <Entity>' names another company (e.g. FMR)."""
    match = OF_ENTITY_RE.match(text, end)
    if not match:
        return False
    word = match.group(1)
    return word not in SELF_WORDS and word.lower() not in own_words
