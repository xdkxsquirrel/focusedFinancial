"""SEC EDGAR Form N-PORT Atom discovery and XML equity-holdings parser for dividend ETFs."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from focused_financial.engine.errors import AnalysisError
from focused_financial.engine.sec_client import SecClient
from focused_financial.engine.util import is_number

INDEX_NAME: str = "DIVIDEND"
INFO_KEY: str = "UNIVERSE:DIVIDEND"  # filing_cache key storing fund report metadata & unmatched.
FILINGS_URL: str = (
    "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={series}&type=NPORT-P"
    "&dateb=&owner=include&count=10&output=atom"
)
# Funds value holdings at close; 1% allows rounding while rejecting unrelated namesakes.
PRICE_TOLERANCE: float = 0.01
# Abort refresh if > 2% of holdings have candidate tickers with no price (likely download failure).
MAX_NO_PRICE_SHARE: float = 0.02
# Absolute floor beside MAX_NO_PRICE_SHARE so tiny universes do not abort over <= 5 unpriced names.
MIN_NO_PRICE_GUARD: int = 5
# Refresh N-PORT Atom filing listings every 12 hours.
LISTING_TTL: int = 12 * 3600
# Refresh SEC company_tickers.json directory every 24 hours for universe resolution.
TICKER_INDEX_TTL: int = 24 * 3600

ASSET_CATEGORY_EQUITY: str = "EC"  # N-PORT assetCat code for common equity securities.
UNIT_SHARES: str = "NS"  # N-PORT units code for share-counted positions (excludes bonds/cash).
NPORT_FORMS: frozenset[str] = frozenset({"NPORT-P", "NPORT-P/A"})

_ENTRY_RE = re.compile(r"<entry>(.*?)</entry>", re.S)
_ARCHIVE_HREF_RE = re.compile(r"/Archives/edgar/data/(\d+)/(\d{18})/")
_UNSAFE_XML_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


class UniverseError(AnalysisError):
    """Raised when N-PORT holdings cannot be fetched, parsed, or confirmed by market price."""


@dataclass(frozen=True)
class Fund:
    """Metadata identifying a dividend ETF and its SEC investment-company series ID."""

    symbol: str
    name: str
    series: str


FUNDS: tuple[Fund, ...] = (
    Fund("SCHD", "Schwab U.S. Dividend Equity ETF", "S000034163"),
    Fund("VIG", "Vanguard Dividend Appreciation ETF", "S000011322"),
    Fund("VYM", "Vanguard High Dividend Yield ETF", "S000014011"),
)


@dataclass(frozen=True)
class Holding:
    """Single common-equity position reported on an ETF's SEC Form N-PORT filing."""

    fund: str
    name: str
    title: str = ""
    cusip: str = ""
    isin: str = ""
    shares: float | None = None
    value: float | None = None
    weight: float | None = None
    country: str = ""

    @property
    def price(self) -> float | None:
        """Return implied report-date share price ``value / shares``, or None if invalid."""
        if is_number(self.shares) and is_number(self.value) and self.shares > 0:
            return float(self.value) / float(self.shares)
        return None


@dataclass(frozen=True)
class Report:
    """Parsed Form N-PORT holdings snapshot for a single ETF report date."""

    fund: Fund
    accession: str
    filing_date: str
    period: str
    url: str
    holdings: tuple[Holding, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return JSON-safe report summary metadata for persistence in filing_cache."""
        return {
            "symbol": self.fund.symbol,
            "name": self.fund.name,
            "accession": self.accession,
            "filing_date": self.filing_date,
            "period": self.period,
            "url": self.url,
            "holdings": len(self.holdings),
        }


def _extract_tag(entry_xml: str, tag: str) -> str:
    """Extract stripped inner text for an Atom entry XML tag."""
    match = re.search(rf"<{tag}>(.*?)</{tag}>", entry_xml, re.S)
    return match.group(1).strip() if match else ""


def _xml_text(element: ET.Element | None, tag: str) -> str:
    """Return stripped text of namespace-agnostic child ``tag``, or empty string."""
    found = element.find(f"{{*}}{tag}") if element is not None else None
    return (found.text or "").strip() if found is not None and found.text else ""


def _parse_float(raw: str) -> float | None:
    """Parse a numeric XML string into a finite float, or None."""
    try:
        parsed = float(raw)
    except (TypeError, ValueError):
        return None
    return parsed if is_number(parsed) else None


def _parse_holding(sec_el: ET.Element, fund_symbol: str) -> Holding | None:
    """Parse a single N-PORT ``invstOrSec`` element if it is share-counted common equity."""
    if _xml_text(sec_el, "assetCat") != ASSET_CATEGORY_EQUITY:
        return None
    if _xml_text(sec_el, "units") != UNIT_SHARES:
        return None
    isin_el = sec_el.find("{*}identifiers/{*}isin")
    return Holding(
        fund=fund_symbol,
        name=_xml_text(sec_el, "name"),
        title=_xml_text(sec_el, "title"),
        cusip=_xml_text(sec_el, "cusip"),
        isin=(isin_el.get("value", "") or "").strip() if isin_el is not None else "",
        shares=_parse_float(_xml_text(sec_el, "balance")),
        value=_parse_float(_xml_text(sec_el, "valUSD")),
        weight=_parse_float(_xml_text(sec_el, "pctVal")),
        country=_xml_text(sec_el, "invCountry"),
    )


def list_nport_filings(client: SecClient, fund: Fund) -> list[dict[str, str]]:
    """List recent ``NPORT-P`` and ``NPORT-P/A`` filings for ``fund``, newest first.

    Args:
        client: Rate-limited SEC EDGAR client.
        fund: ETF metadata including SEC series identifier.

    Returns:
        List of dicts containing ``form``, ``accession``, ``filing_date``, and ``url``.

    Raises:
        UniverseError: If no N-PORT filings appear in the SEC Atom feed.
    """
    atom = client.get_text(FILINGS_URL.format(series=fund.series), ttl=LISTING_TTL)
    entries: list[dict[str, str]] = []
    for entry_xml in _ENTRY_RE.findall(atom):
        href = _extract_tag(entry_xml, "filing-href")
        filed = _extract_tag(entry_xml, "filing-date")
        form = _extract_tag(entry_xml, "filing-type")
        match = _ARCHIVE_HREF_RE.search(href)
        if match and filed and form in NPORT_FORMS:
            entries.append(
                {
                    "form": form,
                    "accession": _extract_tag(entry_xml, "accession-number"),
                    "filing_date": filed,
                    "url": (
                        f"https://www.sec.gov/Archives/edgar/data/"
                        f"{match.group(1)}/{match.group(2)}/primary_doc.xml"
                    ),
                }
            )
    if not entries:
        raise UniverseError(f"No NPORT-P filings found for {fund.symbol} (series {fund.series}).")
    return sorted(entries, key=lambda item: (item["filing_date"], item["accession"]), reverse=True)


def parse_nport_report(xml_text: str, fund: Fund) -> tuple[str, list[Holding]]:
    """Parse report period date and common-stock share holdings from N-PORT ``primary_doc.xml``.

    Args:
        xml_text: Raw XML text of an SEC Form N-PORT primary document.
        fund: ETF metadata attached to parsed Holding objects.

    Returns:
        Tuple of ``(period_date_iso, holdings)``.

    Raises:
        UniverseError: If XML contains DTD/XXE declarations, fails to parse, or lacks holdings.
    """
    if _UNSAFE_XML_RE.search(xml_text):
        raise UniverseError(f"{fund.symbol}: N-PORT XML contains forbidden DOCTYPE/ENTITY markup.")
    try:
        root = ET.fromstring(xml_text.encode("utf-8"))
    except ET.ParseError as exc:
        raise UniverseError(f"{fund.symbol}: N-PORT report is not valid XML ({exc}).") from exc
    period = _xml_text(root.find(".//{*}genInfo"), "repPdDate")
    holdings: list[Holding] = []
    for sec_el in root.findall(".//{*}invstOrSec"):
        holding = _parse_holding(sec_el, fund.symbol)
        if holding is not None:
            holdings.append(holding)
    if not period or not holdings:
        raise UniverseError(
            f"{fund.symbol}: the N-PORT report has no report date or no stock holdings."
        )
    return period, holdings


def fetch_nport_report(client: SecClient, fund: Fund) -> Report:
    """Fetch the latest N-PORT holdings report, applying an amendment only if it is not older.

    Amendments (``NPORT-P/A``) filed after the newest ``NPORT-P`` are adopted only when their
    report date ``amended_period >= period`` so corrections to prior quarters do not overwrite
    a newer quarter's holdings.
    """
    entries = list_nport_filings(client, fund)
    chosen = next((item for item in entries if item["form"] == "NPORT-P"), entries[0])
    period, holdings = parse_nport_report(client.get_text(chosen["url"]), fund)
    for item in entries:
        if (
            item["form"] != "NPORT-P/A"
            or item["accession"] == chosen["accession"]
            or item["filing_date"] < chosen["filing_date"]
        ):
            continue
        amended_period, amended_holdings = parse_nport_report(client.get_text(item["url"]), fund)
        if amended_period >= period:
            chosen, period, holdings = item, amended_period, amended_holdings
            break
    return Report(
        fund=fund,
        accession=chosen["accession"],
        filing_date=chosen["filing_date"],
        period=period,
        url=chosen["url"],
        holdings=tuple(holdings),
    )


def fetch_nport_reports(client: SecClient, funds: Sequence[Fund] = FUNDS) -> list[Report]:
    """Fetch the latest Form N-PORT holdings report for every fund in ``funds``."""
    return [fetch_nport_report(client, fund) for fund in funds]
