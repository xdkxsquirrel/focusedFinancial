"""10-K/10-Q iXBRL cover-page share-class extractor and listed multi-class ticker detector."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

# Minimum number of distinct listed common tickers sharing a root to imply multiple classes.
MIN_MULTI_CLASS_TICKERS: int = 2
# Leading ticker root length used to group share-class symbols (e.g. GOOG/GOOGL, NWSA/NWS).
TICKER_ROOT_LEN: int = 3

_CTX_RE = re.compile(
    r'<(?:\w+:)?context\b[^>]*\bid="([^"]+)"[^>]*>(.*?)</(?:\w+:)?context>', re.S | re.I
)
_MEMBER_RE = re.compile(
    r'<(?:\w+:)?explicitMember\b[^>]*dimension="([^"]+)"[^>]*>\s*([^<\s]+)\s*<', re.S | re.I
)
_SHARES_FACT_RE = re.compile(
    r'<ix:nonFraction\b([^>]*\bname="dei:EntityCommonStockSharesOutstanding"[^>]*)>'
    r"(.*?)</ix:nonFraction>",
    re.S | re.I,
)
_TITLE_FACT_RE = re.compile(
    r'<ix:nonNumeric\b([^>]*\bname="dei:Security12bTitle"[^>]*)>(.*?)</ix:nonNumeric>',
    re.S | re.I,
)
_ATTR_RE = re.compile(r'([\w:\-]+)\s*=\s*"([^"]*)"')
_TAG_RE = re.compile(r"<[^>]+>")
_CLASS_LETTER_RE = re.compile(r"\bclass\s*([A-Z])(?:[- ]?(\d))?\b", re.I)
_NONVOTING_LABEL_RE = re.compile(r"\bnon[-\s]?voting\b", re.I)
_EQUITY_TITLE_RE = re.compile(r"stock|shares|common|capital", re.I)
_NOT_COMMON_TITLE_RE = re.compile(
    r"preferred|depositary|warrant|\bnotes?\b|debenture|\bunits?\b", re.I
)
_NON_COMMON_TICKER_RE = re.compile(r"-(?:P[A-Z]?|W[ST]?|U|R|RT)$|\.(?:PR|WS)")

# Cover-page XBRL members that are not a class of the issuer's common stock.
NOT_A_CLASS_RE = re.compile(
    r"fully diluted|\bunits?\b|\btotal\b|treasury|exchangeable|\bpreferred\b", re.I
)


@dataclass(frozen=True)
class ShareClass:
    """One class of common stock reported on an SEC 10-K/10-Q iXBRL cover page."""

    label: str
    letter: str | None
    shares: float
    is_non_voting: bool
    raw_member: str
    listed: bool | None = None
    titles: tuple[str, ...] = ()
    parsed: bool = True


def humanize_member(member: str) -> str:
    """Convert an XBRL class member token into a readable label."""
    if not member:
        return "Common stock"
    name = re.sub(r"Member$", "", member.split(":")[-1])
    name = re.sub(r"(?<=[a-z])(?=[A-Z0-9])|(?<=[A-Za-z])(?=[A-Z][a-z])", " ", name)
    return name.strip()


def class_letter(text: str) -> str | None:
    """Extract canonical class letter (e.g. 'A', 'B', 'C', 'B1') from a label or title."""
    match = _CLASS_LETTER_RE.search(text or "")
    if not match:
        return None
    return match.group(1).upper() + (match.group(2) or "")


def _parse_ix_number(attrs: dict[str, str], inner: str) -> float | None:
    """Parse an iXBRL ix:nonFraction numeric value applying scale and format rules."""
    text = _TAG_RE.sub("", inner).strip()
    fmt = attrs.get("format", "").lower()
    if (
        "fixed-zero" in fmt
        or text in {"-", "\u2014", "\u2013"}
        or text.lower() in {"no", "none", "nil", "zero"}
    ):
        return 0.0
    cleaned = (
        text.replace(".", "").replace(" ", "").replace(",", ".")
        if "commadecimal" in fmt.replace("-", "")
        else text.replace(",", "").replace(" ", "")
    )
    try:
        val = float(cleaned)
    except ValueError:
        return None
    try:
        scale = int(attrs.get("scale", "0") or "0")
    except ValueError:
        scale = 0
    return float(val * (10.0**scale))


def _extract_contexts(raw_html: str) -> dict[str, str]:
    """Map iXBRL context IDs to their ClassOfStock/EquityComponents member token."""
    ctx_member: dict[str, str] = {}
    for cid, body in _CTX_RE.findall(raw_html):
        for dim, mem in _MEMBER_RE.findall(body):
            if "ClassOfStock" in dim or "EquityComponents" in dim:
                ctx_member[cid] = mem
                break
    return ctx_member


def _extract_cover_facts(
    raw_html: str, ctx_member: dict[str, str]
) -> tuple[dict[str, float], set[str], list[tuple[str, str]]]:
    """Extract per-member share counts, unparsed members, and listed equity titles."""
    shares: dict[str, float] = {}
    unparsed: set[str] = set()
    titles: list[tuple[str, str]] = []
    for attr_text, inner in _SHARES_FACT_RE.findall(raw_html):
        attrs = {k.lower(): v for k, v in _ATTR_RE.findall(attr_text)}
        mem = ctx_member.get(attrs.get("contextref", ""), "")
        val = _parse_ix_number(attrs, inner)
        if val is None:
            unparsed.add(mem)
        else:
            shares[mem] = max(shares.get(mem, 0.0), val)
    for attr_text, inner in _TITLE_FACT_RE.findall(raw_html):
        attrs = {k.lower(): v for k, v in _ATTR_RE.findall(attr_text)}
        mem = ctx_member.get(attrs.get("contextref", ""), "")
        cleaned = re.sub(r"\s+", " ", _TAG_RE.sub(" ", inner)).strip()
        if _EQUITY_TITLE_RE.search(cleaned) and not _NOT_COMMON_TITLE_RE.search(cleaned):
            titles.append((mem, cleaned))
    return shares, unparsed, titles


def cover_share_classes(raw_html: str) -> list[ShareClass]:
    """Extract common stock share classes and counts from an iXBRL 10-K/10-Q cover page."""
    if not raw_html:
        return []
    shares, unparsed, equity_titles = _extract_cover_facts(raw_html, _extract_contexts(raw_html))
    members = [
        mem
        for mem in list(shares) + sorted(unparsed - set(shares))
        if not NOT_A_CLASS_RE.search(humanize_member(mem))
    ]
    out: list[ShareClass] = []
    for mem in members:
        label = humanize_member(mem)
        letter = class_letter(label)
        matched = tuple(
            title
            for tmem, title in equity_titles
            if (tmem and tmem == mem)
            or (letter and class_letter(title) == letter)
            or len(members) == 1
        )
        is_nv = bool(_NONVOTING_LABEL_RE.search(" ".join((label, *matched))))
        listed = bool(matched) if equity_titles else None
        out.append(
            ShareClass(
                label, letter, shares.get(mem, 0.0), is_nv, mem, listed, matched, mem in shares
            )
        )
    out.sort(key=lambda sc: -sc.shares)
    return out


def listed_class_tickers(tickers: Sequence[str]) -> list[str]:
    """Return listed multi-class common ticker pairs (e.g. GOOG/GOOGL, NWSA/NWS)."""
    common = [t for t in tickers if not _NON_COMMON_TICKER_RE.search(t)]
    roots: dict[str, list[str]] = {}
    for ticker in common:
        roots.setdefault(ticker.split("-")[0][:TICKER_ROOT_LEN], []).append(ticker)
    for group in roots.values():
        if len(group) >= MIN_MULTI_CLASS_TICKERS:
            return group
    return []
