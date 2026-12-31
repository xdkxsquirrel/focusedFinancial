"""Plain-text extraction from SEC EDGAR HTML/iXBRL filings and evidence snippets."""

from __future__ import annotations

import html as html_lib
import re

# Default character padding on each side of a matched span in evidence snippets.
DEFAULT_SNIPPET_WIDTH: int = 170
# Default maximum search window on each side when locating sentence boundaries.
DEFAULT_SENTENCE_LIMIT: int = 600

# Hidden HTML and inline-XBRL blocks whose contents are not visible filing prose.
_HIDDEN_RE = re.compile(r"(?is)<(script|style|ix:header)\b.*?</\1>")
_BLOCK_RE = re.compile(r"(?i)</?(?:p|div|br|tr|li|h\d|table)\b[^>]*>")
_TAG_RE = re.compile(r"(?s)<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")

# Normalize typographic punctuation and invisible SEC spaces so regex rules stay simple.
_NORMALIZE_CHARS = str.maketrans(
    {
        "\u201c": '"',
        "\u201d": '"',
        "\u2018": "'",
        "\u2019": "'",
        "\u2013": "-",
        "\u2014": "-",
        "\u00a0": " ",
        "\u2009": " ",
        "\u200b": "",
    }
)


def html_to_text(raw: str) -> str:
    """Extract normalized visible prose from SEC HTML or iXBRL source.

    Strips script, style, and hidden ix:header blocks, removes tags, unescapes
    HTML entities, normalizes typographic punctuation, and collapses whitespace.

    Args:
        raw: Raw HTML/iXBRL filing content.

    Returns:
        Single-space-normalized plain text.
    """
    if not raw:
        return ""
    cleaned = _HIDDEN_RE.sub(" ", raw)
    cleaned = _BLOCK_RE.sub(" \n ", cleaned)
    cleaned = _TAG_RE.sub(" ", cleaned)
    cleaned = html_lib.unescape(cleaned).translate(_NORMALIZE_CHARS)
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def snippet(text: str, start: int, end: int, width: int = DEFAULT_SNIPPET_WIDTH) -> str:
    """Return a bounded excerpt around text[start:end], trimmed at word boundaries.

    Args:
        text: Source plain text.
        start: Inclusive start offset of the highlighted span.
        end: Exclusive end offset of the highlighted span.
        width: Maximum context characters to include on each side.

    Returns:
        Trimmed excerpt prefixed/suffixed with an ellipsis when clipped.
    """
    length = len(text)
    clamped_start = max(0, min(start, length))
    clamped_end = max(clamped_start, min(end, length))
    left = max(0, clamped_start - width)
    right = min(length, clamped_end + width)
    if left > 0:
        space = text.find(" ", left)
        if 0 <= space < clamped_start:
            left = space + 1
    if right < length:
        space = text.rfind(" ", clamped_end, right)
        if space > clamped_end:
            right = space
    prefix = "\u2026" if left > 0 else ""
    suffix = "\u2026" if right < length else ""
    return f"{prefix}{text[left:right].strip()}{suffix}"


def sentence_around(
    text: str,
    start: int,
    end: int,
    limit: int = DEFAULT_SENTENCE_LIMIT,
) -> str:
    """Return the sentence containing text[start:end], bounded by limit characters.

    Args:
        text: Source plain text.
        start: Inclusive start offset of the match.
        end: Exclusive end offset of the match.
        limit: Maximum characters to scan on each side for sentence delimiters.

    Returns:
        Bounded containing sentence substring.
    """
    length = len(text)
    clamped_start = max(0, min(start, length))
    clamped_end = max(clamped_start, min(end, length))
    lo = max(0, clamped_start - limit)
    hi = min(length, clamped_end + limit)

    left_breaks = [
        idx + len(sep)
        for sep in (". ", "; ", "\n")
        if (idx := text.rfind(sep, lo, clamped_start)) >= 0
    ]
    left = max(left_breaks) if left_breaks else lo

    right_breaks = [
        idx for sep in (". ", "; ", "\n") if (idx := text.find(sep, clamped_end, hi)) >= 0
    ]
    right = min(right_breaks) if right_breaks else hi
    return text[left:right].strip()
