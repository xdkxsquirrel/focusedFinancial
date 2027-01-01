"""On-demand SEC management evidence loader (8-K events, Form 4 trades, proxy PvP)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

from focused_financial.engine.errors import SecClientError
from focused_financial.engine.management_8k import (
    EVENT_ITEMS,
    EVENT_YEARS,
    MAX_EVENTS,
    classify_8k_event,
    extract_8k_events,
)
from focused_financial.engine.management_form4 import (
    INSIDER_DAYS,
    MAX_FORM4,
    archive_url,
    extract_form4_trades,
    filing_rows,
    parse_form4_xml,
)
from focused_financial.engine.management_pvp import extract_proxy_pvp
from focused_financial.engine.sec_client import SecClient
from focused_financial.engine.util import utcnow_iso

# Schema version for stored on-demand management evidence payloads.
MANAGEMENT_VERSION: int = 1


def load_management_record(
    client: SecClient,
    cik: int,
    submissions: Mapping[str, Any],
    proxy_html: str | None,
    *,
    today: date,
) -> dict[str, Any]:
    """Assemble a versioned, JSON-safe on-demand management evidence record.

    Combines 5-year 8-K leadership/audit events, 12-month Form 4 open-market
    insider activity, and DEF 14A iXBRL Pay-versus-Performance rows.

    Args:
        client: Rate-limited SEC EDGAR HTTP client.
        cik: Numeric SEC Central Index Key.
        submissions: Company submissions JSON payload.
        proxy_html: Raw DEF 14A proxy HTML/iXBRL text, or None if unavailable.
        today: Reference date anchoring lookback windows.

    Returns:
        JSON-safe dict containing version, fetched_at, events, insiders, pvp, and errors.
    """
    errors: list[str] = []
    events: list[dict[str, Any]] = []
    insiders: dict[str, Any] | None = None
    try:
        events = extract_8k_events(client, cik, submissions, today=today)
    except SecClientError as exc:
        errors.append(f"8-K events unavailable: {exc}")
    try:
        insiders = extract_form4_trades(client, cik, submissions, today=today)
    except SecClientError as exc:
        errors.append(f"Insider trades unavailable: {exc}")
    return {
        "version": MANAGEMENT_VERSION,
        "fetched_at": utcnow_iso(),
        "events": events,
        "insiders": insiders,
        "pvp": extract_proxy_pvp(proxy_html),
        "errors": errors,
    }


__all__ = [
    "EVENT_ITEMS",
    "EVENT_YEARS",
    "INSIDER_DAYS",
    "MANAGEMENT_VERSION",
    "MAX_EVENTS",
    "MAX_FORM4",
    "archive_url",
    "classify_8k_event",
    "extract_8k_events",
    "extract_form4_trades",
    "extract_proxy_pvp",
    "filing_rows",
    "load_management_record",
    "parse_form4_xml",
]
