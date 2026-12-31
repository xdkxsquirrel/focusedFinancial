"""Unit tests for SEC HTML plain-text extraction and evidence snippet helpers."""

from __future__ import annotations

from focused_financial.engine.text import html_to_text, sentence_around, snippet


def test_html_to_text_strips_hidden_blocks_and_normalizes_entities() -> None:
    """Verify script, style, and ix:header blocks are removed and entities decoded."""
    raw = (
        "<html><head>"
        "<style>.hidden { display: none; }</style>"
        "<script>var x = 'controlled company';</script>"
        "</head><body>"
        "<ix:header><ix:hidden><ix:nonNumeric>Secret XBRL</ix:nonNumeric></ix:hidden></ix:header>"
        "<p>Class&nbsp;A &amp; Class&#160;B &mdash; \u201cVoting\u201d\u200b Stock</p>"
        "<div>One vote\t\n per share.</div>"
        "</body></html>"
    )

    text = html_to_text(raw)

    assert "Secret XBRL" not in text
    assert "controlled company" not in text
    assert "display: none" not in text
    assert text == 'Class A & Class B - "Voting" Stock One vote per share.'
    assert html_to_text("") == ""


def test_snippet_trims_to_word_boundaries_and_adds_ellipses() -> None:
    """Verify snippet clips cleanly on word boundaries and omits ellipses when unclipped."""
    full = "alpha beta gamma delta TARGET epsilon zeta eta theta"
    start = full.index("TARGET")
    end = start + len("TARGET")

    assert snippet(full, start, end, width=100) == full

    clipped = snippet(full, start, end, width=12)
    assert clipped.startswith("\u2026")
    assert clipped.endswith("\u2026")
    assert "TARGET" in clipped
    assert "delta TARGET epsilon" in clipped


def test_sentence_around_extracts_delimited_sentence_and_respects_limit() -> None:
    """Verify sentence_around isolates prose between sentence breaks and caps length."""
    prose = (
        "Intro sentence here. The Company does not have super-voting shares; "
        "all holders vote equally.\nNext paragraph begins here."
    )
    start = prose.index("super-voting")
    end = start + len("super-voting")

    assert sentence_around(prose, start, end) == "The Company does not have super-voting shares"

    # Respects explicit limit when no delimiter is nearby.
    long_block = "a" * 50 + "MATCH" + "b" * 50
    m_start = long_block.index("MATCH")
    m_end = m_start + len("MATCH")
    bounded = sentence_around(long_block, m_start, m_end, limit=10)
    assert bounded == ("a" * 10 + "MATCH" + "b" * 10)
