"""SEC submissions pagination and Form 4 open-market insider trade extraction."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Any

from focused_financial.engine.config import TTL_SUBMISSIONS
from focused_financial.engine.errors import SecClientError
from focused_financial.engine.filings import ARCHIVE_BASE_URL, SUBMISSIONS_EXTRA_URL
from focused_financial.engine.sec_client import SecClient, SecNotFoundError
from focused_financial.engine.util import is_number, parse_date

MAX_OVERFLOW_FILES: int = 3  # Cap overflow submissions archive fetches for prolific filers.
INSIDER_DAYS: int = 365  # Trailing 12-month lookback window for insider activity (Section 6 / B5).
MAX_FORM4: int = 150  # Bound Form 4 XML downloads per company to limit SEC request volume.
MAX_TRADES_LISTED: int = 25  # Cap surfaced purchase/sale rows for UI readability.
OPEN_MARKET_CODES: frozenset[str] = frozenset({"P", "S"})  # Open-market purchase (P) / sale (S).

_CEO_RE = re.compile(r"chief executive|\bceo\b", re.I)


def _normalize_items(raw: Any) -> str:
    """Normalize an SEC submissions items cell (list or CSV string) to CSV text."""
    if isinstance(raw, str):
        return raw
    if isinstance(raw, Sequence):
        return ",".join(str(part).strip() for part in raw if part)
    return ""


def _extract_block_rows(block: Mapping[str, Any]) -> list[dict[str, str]]:
    """Convert one columnar SEC submissions block into normalized filing row dicts."""
    forms = block.get("form") or []
    count = len(forms)

    def _col(name: str) -> Sequence[Any]:
        values = block.get(name) or []
        return values if len(values) == count else [None] * count

    accs, dates, docs, items = (
        _col("accessionNumber"),
        _col("filingDate"),
        _col("primaryDocument"),
        _col("items"),
    )
    return [
        {
            "form": str(forms[idx] or ""),
            "accession": str(accs[idx] or ""),
            "date": str(dates[idx] or ""),
            "doc": str(docs[idx] or ""),
            "items": _normalize_items(items[idx]),
        }
        for idx in range(count)
    ]


def filing_rows(
    client: SecClient, submissions: Mapping[str, Any], since: date
) -> list[dict[str, str]]:
    """Collect recent and overflow submission rows back to the target cutoff date."""
    filings = submissions.get("filings") or {}
    rows = _extract_block_rows(filings.get("recent") or {})
    for meta in (filings.get("files") or [])[:MAX_OVERFLOW_FILES]:
        dates = [parsed for row in rows if (parsed := parse_date(row["date"])) is not None]
        if not dates or min(dates) <= since:
            break
        name = meta.get("name") if isinstance(meta, Mapping) else None
        if not name:
            continue
        try:
            extra = client.get_json(SUBMISSIONS_EXTRA_URL.format(name=name), ttl=TTL_SUBMISSIONS)
        except SecNotFoundError:
            break
        if isinstance(extra, Mapping):
            rows.extend(_extract_block_rows(extra))
    return rows


def archive_url(cik: int, row: Mapping[str, str], doc: str | None = None) -> str:
    """Build the full SEC EDGAR archive URL for a filing row and document name."""
    acc_nodash = row.get("accession", "").replace("-", "")
    document = doc if doc is not None else row.get("doc", "")
    return f"{ARCHIVE_BASE_URL.format(cik=cik, acc=acc_nodash)}{document}"


def _xml_text(element: ET.Element | None, path: str) -> str:
    """Return stripped text of a child XML path or an empty string when absent."""
    node = element.find(path) if element is not None else None
    return (node.text or "").strip() if node is not None and node.text else ""


def _xml_flag(element: ET.Element | None, path: str) -> bool:
    """Return True when an XML boolean element holds '1' or 'true'."""
    return _xml_text(element, path).lower() in ("1", "true")


def _parse_float(value: str) -> float | None:
    """Parse a numeric XML text value into float, returning None on failure."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _resolve_owner_role(rel: ET.Element | None, title: str) -> str:
    """Derive a concise insider role label from Form 4 relationship flags."""
    if title:
        return title
    if _xml_flag(rel, "isDirector"):
        return "Director"
    if _xml_flag(rel, "isTenPercentOwner"):
        return "10% owner"
    return "Officer" if _xml_flag(rel, "isOfficer") else "Other"


def _parse_owner_metadata(root: ET.Element) -> tuple[str, str, bool, bool]:
    """Extract (owner_name, role, is_ceo, is_10b5_1_plan) from a Form 4 XML root."""
    owner = root.find("reportingOwner")
    rel = owner.find("reportingOwnerRelationship") if owner is not None else None
    name = _xml_text(owner, "reportingOwnerId/rptOwnerName")
    title = _xml_text(rel, "officerTitle")
    notes = " ".join((node.text or "") for node in root.iter("footnote"))
    is_plan = _xml_flag(root, "aff10b5One") or ("10b5-1" in notes.lower())
    return name, _resolve_owner_role(rel, title), bool(_CEO_RE.search(title)), is_plan


def _trade_from_tx(
    tx: ET.Element,
    owner_meta: tuple[str, str, bool, bool],
    filing_date: str,
    url: str,
) -> dict[str, Any] | None:
    """Parse one open-market P/S nonDerivativeTransaction node, or return None."""
    code = _xml_text(tx, "transactionCoding/transactionCode")
    if code not in OPEN_MARKET_CODES:
        return None
    name, role, is_ceo, is_plan = owner_meta
    shares = _parse_float(_xml_text(tx, "transactionAmounts/transactionShares/value")) or 0.0
    price = _parse_float(_xml_text(tx, "transactionAmounts/transactionPricePerShare/value"))
    return {
        "code": code,
        "date": _xml_text(tx, "transactionDate/value") or filing_date,
        "name": name,
        "role": role,
        "ceo": is_ceo,
        "shares": shares,
        "price": price,
        "value": shares * price if is_number(price) else 0.0,
        "plan": is_plan,
        "url": url,
    }


def parse_form4_xml(xml_text: str, *, filing_date: str, url: str) -> list[dict[str, Any]]:
    """Parse open-market P/S trades from one Form 4 XML document, blocking XXE/DTDs."""
    upper = xml_text.upper()
    if "<!ENTITY" in upper or "<!DOCTYPE" in upper:
        # Never parse DTDs or external entity declarations from downloaded filings.
        return []
    payload: str | bytes = (
        xml_text.encode("utf-8") if xml_text.lstrip().startswith("<?xml") else xml_text
    )
    try:
        root = ET.fromstring(payload)
    except ET.ParseError:
        return []
    owner_meta = _parse_owner_metadata(root)
    trades: list[dict[str, Any]] = []
    for tx in root.iter("nonDerivativeTransaction"):
        parsed = _trade_from_tx(tx, owner_meta, filing_date, url)
        if parsed is not None:
            trades.append(parsed)
    return trades


def _aggregate_filing_lots(
    trades: Sequence[Mapping[str, Any]], code: str, fallback_date: str
) -> dict[str, Any] | None:
    """Combine same-code Form 4 lots into one filing-level summary entry."""
    lots = [trade for trade in trades if trade["code"] == code]
    if not lots:
        return None
    shares = sum(float(lot["shares"]) for lot in lots)
    value = sum(float(lot["value"]) for lot in lots)
    first = lots[0]
    return {
        "code": code,
        "date": max(str(lot["date"]) for lot in lots) or fallback_date,
        "name": str(first["name"]),
        "role": str(first["role"]),
        "ceo": bool(first["ceo"]),
        "shares": shares,
        "price": value / shares if shares and value else None,
        "value": value,
        "plan": bool(first["plan"]),
        "url": str(first["url"]),
    }


def _collect_form4_buckets(
    client: SecClient, cik: int, checked: Sequence[Mapping[str, str]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Download and classify Form 4 filings into open-market buy and sell lists."""
    buys: list[dict[str, Any]] = []
    sells: list[dict[str, Any]] = []
    for row in checked:
        if not row["doc"]:
            continue
        # Strip SEC XSLT view prefix (e.g. 'xslF345X05/form4.xml') to fetch raw XML.
        raw_url = archive_url(cik, row, row["doc"].split("/")[-1])
        try:
            xml_text = client.get_text(raw_url)
        except SecClientError:
            continue
        trades = parse_form4_xml(xml_text, filing_date=row["date"], url=archive_url(cik, row))
        for code, bucket in (("P", buys), ("S", sells)):
            entry = _aggregate_filing_lots(trades, code, row["date"])
            if entry is not None:
                bucket.append(entry)
    return buys, sells


def extract_form4_trades(
    client: SecClient, cik: int, submissions: Mapping[str, Any], *, today: date
) -> dict[str, Any]:
    """Summarize 12-month Form 4 open-market buys, discretionary sales, and 10b5-1 sales."""
    since = today - timedelta(days=INSIDER_DAYS)
    rows = filing_rows(client, submissions, since)
    forms = [r for r in rows if r["form"] == "4" and (parse_date(r["date"]) or date.min) >= since]
    checked = forms[:MAX_FORM4]
    buys, sells = _collect_form4_buckets(client, cik, checked)
    return {
        "since": since.isoformat(),
        "filings": len(forms),
        "checked": len(checked),
        "truncated": len(forms) > len(checked),
        "buy_value": sum(float(x["value"]) for x in buys),
        "sell_value": sum(float(x["value"]) for x in sells),
        "planned_sell_value": sum(float(x["value"]) for x in sells if x["plan"]),
        "discretionary_sell_value": sum(float(x["value"]) for x in sells if not x["plan"]),
        "buyers": len({x["name"] for x in buys}),
        "sellers": len({x["name"] for x in sells}),
        "ceo_buy_value": sum(float(x["value"]) for x in buys if x["ceo"]),
        "ceo_sell_value": sum(float(x["value"]) for x in sells if x["ceo"]),
        "purchases": sorted(buys, key=lambda x: str(x["date"]), reverse=True)[:MAX_TRADES_LISTED],
        "sales": sorted(sells, key=lambda x: float(x["value"]), reverse=True)[:MAX_TRADES_LISTED],
    }
