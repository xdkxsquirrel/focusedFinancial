"""Unit tests for 10-K cover share-class parsing and governance voting-structure scanning."""

from __future__ import annotations

import pytest

from focused_financial.engine.governance import (
    DETECTOR_VERSION,
    decide_governance,
    scan_text,
)
from focused_financial.engine.governance_cover import (
    ShareClass,
    cover_share_classes,
    listed_class_tickers,
)
from focused_financial.engine.models import GateStatus

_SINGLE_CLASS_COVER = """
<xbrli:context id="c0"></xbrli:context>
<ix:nonNumeric contextRef="c0" name="dei:Security12bTitle">
  Common Stock, $0.01 par value
</ix:nonNumeric>
<ix:nonFraction contextRef="c0" name="dei:EntityCommonStockSharesOutstanding" scale="6">
  150.5
</ix:nonFraction>
"""

_DUAL_CLASS_COVER = """
<xbrli:context id="cA"><xbrli:entity><xbrli:segment>
  <xbrldi:explicitMember dimension="us-gaap:StatementClassOfStockAxis">
    us-gaap:CommonClassAMember
  </xbrldi:explicitMember>
</xbrli:segment></xbrli:entity></xbrli:context>
<xbrli:context id="cB"><xbrli:entity><xbrli:segment>
  <xbrldi:explicitMember dimension="us-gaap:StatementClassOfStockAxis">
    us-gaap:CommonClassBMember
  </xbrldi:explicitMember>
</xbrli:segment></xbrli:entity></xbrli:context>
<ix:nonNumeric contextRef="cA" name="dei:Security12bTitle">Class A Common Stock</ix:nonNumeric>
<ix:nonFraction contextRef="cA" name="dei:EntityCommonStockSharesOutstanding">
  2,180,000,000
</ix:nonFraction>
<ix:nonFraction contextRef="cB" name="dei:EntityCommonStockSharesOutstanding">
  345,000,000
</ix:nonFraction>
"""

_NONVOTING_PUBLIC_COVER = """
<xbrli:context id="cNV"><xbrli:entity><xbrli:segment>
  <xbrldi:explicitMember dimension="us-gaap:StatementClassOfStockAxis">
    mkc:CommonStockNonVotingMember
  </xbrldi:explicitMember>
</xbrli:segment></xbrli:entity></xbrli:context>
<xbrli:context id="cV"><xbrli:entity><xbrli:segment>
  <xbrldi:explicitMember dimension="us-gaap:StatementClassOfStockAxis">
    mkc:CommonStockVotingMember
  </xbrldi:explicitMember>
</xbrli:segment></xbrli:entity></xbrli:context>
<ix:nonNumeric contextRef="cNV" name="dei:Security12bTitle">
  Common Stock Non-Voting
</ix:nonNumeric>
<ix:nonFraction contextRef="cNV" name="dei:EntityCommonStockSharesOutstanding">
  250,000,000
</ix:nonFraction>
<ix:nonFraction contextRef="cV" name="dei:EntityCommonStockSharesOutstanding">
  18,000,000
</ix:nonFraction>
"""


def test_cover_share_classes_single_dual_nonvoting_and_listed_tickers() -> None:
    """Verify iXBRL cover parsing for single-class, dual-class, non-voting public, and tickers."""
    assert DETECTOR_VERSION >= 1

    single = cover_share_classes(_SINGLE_CLASS_COVER)
    assert len(single) == 1
    assert single[0].shares == pytest.approx(150_500_000.0)
    assert single[0].is_non_voting is False
    assert single[0].listed is True

    dual = cover_share_classes(_DUAL_CLASS_COVER)
    assert len(dual) == 2
    assert dual[0].letter == "A" and dual[0].listed is True
    assert dual[1].letter == "B" and dual[1].listed is False

    nv = cover_share_classes(_NONVOTING_PUBLIC_COVER)
    assert len(nv) == 2
    assert nv[0].is_non_voting is True and nv[0].listed is True
    assert nv[1].is_non_voting is False

    assert listed_class_tickers(["GOOG", "GOOGL"]) == ["GOOG", "GOOGL"]
    assert listed_class_tickers(["NWSA", "NWS"]) == ["NWSA", "NWS"]
    assert listed_class_tickers(["BAC", "BAC-PL", "BAC-WS"]) == []


def test_true_fail_patterns_controlled_supervoting_board_fixed_and_nonvoting_public() -> None:
    """Verify all five binding FAIL governance patterns trigger GateStatus.FAIL."""
    single = cover_share_classes(_SINGLE_CLASS_COVER)
    dual = cover_share_classes(_DUAL_CLASS_COVER)
    nv_cover = cover_share_classes(_NONVOTING_PUBLIC_COVER)

    # 1. Controlled company fails even with a single common class.
    cc_sigs = scan_text(
        "We are a 'controlled company' within the meaning of Nasdaq corporate governance rules.",
        "10-K",
        "https://sec.gov/k.htm",
    )
    assert any(s.kind == "controlled_company" for s in cc_sigs)
    assert (
        decide_governance(single, cc_sigs, tenk_read=True, proxy_read=True).status
        is GateStatus.FAIL
    )

    # 2. Super-voting dual class fails.
    sv_sigs = scan_text(
        "Holders of Class B common stock are entitled to ten votes per share.",
        "10-K",
        "https://sec.gov/k.htm",
    )
    assert any(s.kind == "super_voting" for s in sv_sigs)
    assert (
        decide_governance(dual, sv_sigs, tenk_read=True, proxy_read=True).status is GateStatus.FAIL
    )

    # 3. Board election control fails.
    bc_sigs = scan_text(
        "Holders of Class B common stock elect three-quarters of the board of directors.",
        "Proxy",
        "https://sec.gov/p.htm",
    )
    assert any(s.kind == "board_control" for s in bc_sigs)
    assert (
        decide_governance(dual, bc_sigs, tenk_read=True, proxy_read=True).status is GateStatus.FAIL
    )

    # 4. Fixed voting-power block fails with >= 2 classes.
    vp_sigs = scan_text(
        "Class B shares represent 61.5% of the combined voting power of the Company.",
        "Proxy",
        "https://sec.gov/p.htm",
        issuer="Meta Platforms, Inc.",
    )
    assert any(s.kind == "fixed_voting_power" for s in vp_sigs)
    assert (
        decide_governance(dual, vp_sigs, tenk_read=True, proxy_read=True).status is GateStatus.FAIL
    )

    # 5. Non-voting publicly traded class fails when another class holds the vote.
    nv_res = decide_governance(nv_cover, [], tenk_read=True, proxy_read=True)
    assert nv_res.status is GateStatus.FAIL


def test_unverified_patterns_multi_class_without_control_and_unreadable_10k() -> None:
    """Verify multi-class without control language (e.g. Visa/Up-C) and unreadable 10-K."""
    # Public voting Class A + unlisted non-voting Class B without unequal voting language.
    visa_like = (
        ShareClass("Class A Common Stock", "A", 1_600_000_000.0, False, "v:ClassAMember", True),
        ShareClass("Class B Common Stock", "B", 240_000_000.0, True, "v:ClassBMember", False),
    )
    res_multi = decide_governance(visa_like, [], tenk_read=True, proxy_read=True)
    assert res_multi.status is GateStatus.UNVERIFIED

    single = cover_share_classes(_SINGLE_CLASS_COVER)
    res_unread = decide_governance(single, [], tenk_read=False, proxy_read=False)
    assert res_unread.status is GateStatus.UNVERIFIED
    assert res_unread.blockers


def test_false_positive_filters_and_single_class_context_return_pass() -> None:
    """Verify negated/former structures, blank-check preferred, 5%-holder classes, and context."""
    single = cover_share_classes(_SINGLE_CLASS_COVER)
    dual = cover_share_classes(_DUAL_CLASS_COVER)

    prose = (
        "The Company is no longer a controlled company under NYSE rules. "
        "Our former dual-class share structure was eliminated in 2021. "
        "The Company does not have super-voting shares. "
        "The Board may issue blank-check preferred stock with ten votes per share without "
        "stockholder approval. "
        "Each share of Series B Preferred Stock carries 25 votes per share. "
        "FMR LLC owns Class A shares representing 32% of the voting power of Berkshire Hathaway. "
        "Holders of Class A shares representing 65% of the voting power agreed to vote in favor of "
        "the merger."
    )
    sigs = scan_text(prose, "10-K", "https://sec.gov/k.htm", issuer="Acme Corporation")
    assert not any(
        s.kind in {"controlled_company", "super_voting", "dual_class", "fixed_voting_power"}
        for s in sigs
    )
    assert any(s.kind == "controlled_negated" for s in sigs)
    assert any(s.kind == "preferred_votes" for s in sigs)

    # Even with a single class plus leftover structural wording (<= 50% or dual-class mention),
    # decide_governance downgrades those passages to uncounted context and returns PASS.
    context_sigs = scan_text(
        "Our legacy filings discussed a dual-class structure.",
        "10-K",
        "https://sec.gov/k.htm",
    )
    # Also test a genuine strong signal with single class -> context only, PASS.
    leftover = scan_text(
        "Class B shares represent 30% of the voting power of the Company.",
        "10-K",
        "https://sec.gov/k.htm",
    )
    res_pass = decide_governance(single, leftover + context_sigs, tenk_read=True, proxy_read=True)
    assert res_pass.status is GateStatus.PASS
    assert all(not s.counted for s in res_pass.signals if s.kind == "fixed_voting_power")

    # Filtered prose on a dual-class company without control signals stays UNVERIFIED.
    assert (
        decide_governance(dual, sigs, tenk_read=True, proxy_read=True).status
        is GateStatus.UNVERIFIED
    )
