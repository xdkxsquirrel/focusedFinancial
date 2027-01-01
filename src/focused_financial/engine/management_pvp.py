"""Proxy statement iXBRL Pay-versus-Performance (ecd taxonomy) table extractor."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from focused_financial.engine.util import is_number

# Sentinel marking contexts carrying non-IndividualAxis dimensions to exclude from PvP totals.
_OTHER_DIM_SENTINEL: str = "__other__"
# Base-10 exponent multiplier used by XBRL numeric scale attributes (10^scale).
_SCALE_BASE: float = 10.0

_CTX_RE = re.compile(
    r"""<(?:\w+:)?context\b[^>]*\bid=["']([^"']+)["'][^>]*>(.*?)</(?:\w+:)?context>""",
    re.S | re.I,
)
_END_RE = re.compile(r"<(?:\w+:)?(?:endDate|instant)>\s*([0-9-]+)\s*<", re.I)
_MEMBER_RE = re.compile(
    r"""<(?:\w+:)?explicitMember\b[^>]*dimension=["']([^"']+)["'][^>]*>\s*([^<\s]+)\s*<""",
    re.S | re.I,
)
_NUM_RE = re.compile(
    r"""<ix:nonFraction\b([^>]*\bname=["']((?:ecd|us-gaap):[A-Za-z]+)["'][^>]*)>"""
    r"(.*?)</ix:nonFraction>",
    re.S | re.I,
)
_TXT_RE = re.compile(
    r"""<ix:nonNumeric\b([^>]*\bname=["']ecd:(PeoName|CoSelectedMeasureName)["'][^>]*)>"""
    r"(.*?)</ix:nonNumeric>",
    re.S | re.I,
)
_ATTR_RE = re.compile(r"""([\w:\-]+)\s*=\s*["']([^"']*)["']""")
_TAG_RE = re.compile(r"<[^>]+>")

# Canonical mapping of SEC Executive Compensation Disclosure (ecd) & Net Income tags.
PVP_FIELDS: dict[str, str] = {
    "ecd:PeoTotalCompAmt": "peo_total",
    "ecd:PeoActuallyPaidCompAmt": "peo_paid",
    "ecd:NonPeoNeoAvgTotalCompAmt": "neo_total",
    "ecd:NonPeoNeoAvgCompActuallyPaidAmt": "neo_paid",
    "ecd:TotalShareholderRtnAmt": "tsr",
    "ecd:PeerGroupTotalShareholderRtnAmt": "peer_tsr",
    "ecd:CoSelectedMeasureAmt": "measure",
    "us-gaap:NetIncomeLoss": "net_income",
}
PEO_FIELDS: frozenset[str] = frozenset({"peo_total", "peo_paid"})


def _parse_attrs(attr_text: str) -> dict[str, str]:
    """Parse lowercase HTML/iXBRL attribute key-value pairs from an opening tag."""
    return {key.lower(): value for key, value in _ATTR_RE.findall(attr_text)}


def _parse_ix_number(attrs: Mapping[str, str], inner: str) -> float | None:
    """Parse an iXBRL ix:nonFraction tag value applying scale and sign attributes."""
    text = _TAG_RE.sub("", inner).strip()
    if "fixed-zero" in attrs.get("format", "").lower() or text in ("-", "\u2014", "\u2013"):
        return 0.0
    try:
        value = float(text.replace(",", "").replace("$", "").replace(" ", ""))
    except ValueError:
        return None
    try:
        scale = int(attrs.get("scale", "0") or 0)
        value *= _SCALE_BASE**scale
    except ValueError:
        pass
    return -value if attrs.get("sign") == "-" else value


def _parse_contexts(html: str) -> dict[str, tuple[str | None, str | None]]:
    """Map iXBRL context IDs to (period_end_date, individual_axis_member)."""
    contexts: dict[str, tuple[str | None, str | None]] = {}
    for cid, body in _CTX_RE.findall(html):
        end_match = _END_RE.search(body)
        members = _MEMBER_RE.findall(body)
        individual = next((m for dim, m in members if "IndividualAxis" in dim), None)
        has_other_dim = any("IndividualAxis" not in dim for dim, _ in members)
        contexts[cid] = (
            end_match.group(1) if end_match else None,
            _OTHER_DIM_SENTINEL if has_other_dim else individual,
        )
    return contexts


def _parse_text_labels(
    html: str,
    contexts: Mapping[str, tuple[str | None, str | None]],
) -> tuple[dict[str | None, str], str | None]:
    """Extract PEO names keyed by IndividualAxis member and the company-selected measure."""
    names: dict[str | None, str] = {}
    measure_name: str | None = None
    for attr_text, name, inner in _TXT_RE.findall(html):
        attrs = _parse_attrs(attr_text)
        cleaned = re.sub(r"\s+", " ", _TAG_RE.sub(" ", inner)).strip().strip('"\u201c\u201d')
        if name == "PeoName":
            ctx_id = attrs.get("contextref") or ""
            member = contexts.get(ctx_id, (None, None))[1]
            names.setdefault(member, cleaned)
        elif measure_name is None and cleaned:
            measure_name = cleaned
    return names, measure_name


def _parse_numeric_facts(html: str) -> list[tuple[str, str | None, float | None]]:
    """Extract numeric (concept, contextRef, value) tuples for recognized PvP concepts."""
    facts: list[tuple[str, str | None, float | None]] = []
    for attr_text, name, inner in _NUM_RE.findall(html):
        if name in PVP_FIELDS:
            attrs = _parse_attrs(attr_text)
            facts.append((name, attrs.get("contextref"), _parse_ix_number(attrs, inner)))
    return facts


def _group_pvp_years(
    facts: list[tuple[str, str | None, float | None]],
    contexts: Mapping[str, tuple[str | None, str | None]],
) -> dict[str, dict[str, Any]]:
    """Group Pay-versus-Performance facts by fiscal year end, scoping Net Income to ecd contexts."""
    # Only include us-gaap:NetIncomeLoss facts sharing a context with an ecd: PvP fact.
    pvp_contexts = {ctx for name, ctx, _ in facts if name.startswith("ecd:") and ctx}
    years: dict[str, dict[str, Any]] = {}
    for name, ctx, value in facts:
        if not ctx or value is None or ctx not in pvp_contexts:
            continue
        end, member = contexts.get(ctx, (None, None))
        if end is None or member == _OTHER_DIM_SENTINEL:
            continue
        field = PVP_FIELDS[name]
        row = years.setdefault(end, {"year_end": end, "peos": {}})
        if field in PEO_FIELDS:
            row["peos"].setdefault(member, {})[field] = value
        elif member is None:
            row.setdefault(field, value)
    return years


def _finalize_year_row(
    year_end: str,
    raw: Mapping[str, Any],
    names: Mapping[str | None, str],
    measure_name: str | None,
) -> dict[str, Any]:
    """Build one clean fiscal-year Pay-versus-Performance output dictionary."""
    peos_map: dict[str | None, dict[str, float]] = dict(raw["peos"])
    if len(peos_map) > 1:
        # Per-person IndividualAxis figures supersede an undimensioned total.
        peos_map.pop(None, None)
    peos = [
        {
            "name": names.get(member) or names.get(None) or "CEO",
            "total": vals.get("peo_total"),
            "paid": vals.get("peo_paid"),
        }
        for member, vals in peos_map.items()
        # Drop zeroed rows for CEOs not serving in that fiscal year.
        if bool(vals.get("peo_total")) or bool(vals.get("peo_paid"))
    ]
    return {
        "year_end": year_end,
        "peos": peos,
        "neo_total": raw.get("neo_total"),
        "neo_paid": raw.get("neo_paid"),
        "tsr": raw.get("tsr"),
        "peer_tsr": raw.get("peer_tsr"),
        "net_income": raw.get("net_income"),
        "measure": raw.get("measure"),
        "measure_name": measure_name,
    }


def extract_proxy_pvp(proxy_html: str | None) -> list[dict[str, Any]]:
    """Extract iXBRL Pay-versus-Performance fiscal-year rows from a DEF 14A proxy.

    Args:
        proxy_html: Raw DEF 14A iXBRL HTML string, or None when no proxy is available.

    Returns:
        List of fiscal-year Pay-versus-Performance dicts ordered newest-first,
        or an empty list when no recognized ecd: facts are found.
    """
    if not proxy_html:
        return []
    contexts = _parse_contexts(proxy_html)
    names, measure_name = _parse_text_labels(proxy_html, contexts)
    facts = _parse_numeric_facts(proxy_html)
    years = _group_pvp_years(facts, contexts)
    if not any(row["peos"] or is_number(row.get("tsr")) for row in years.values()):
        return []
    return [
        _finalize_year_row(end, years[end], names, measure_name)
        for end in sorted(years, reverse=True)
    ]
