"""S&P 500 constituent loader with Wikipedia HTML and State Street SPY XLSX fallbacks."""

from __future__ import annotations

import html as html_lib
import io
import re
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from focused_financial.engine.errors import AnalysisError, SecClientError
from focused_financial.engine.filings import is_valid_ticker, normalize_ticker
from focused_financial.engine.sec_client import HttpResponse, HttpTransport, RequestsTransport

INDEX_NAME: str = "SP500"  # Canonical index_members table key for S&P 500 constituents.
WIKIPEDIA_URL: str = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
SPY_HOLDINGS_URL: str = (
    "https://www.ssga.com/us/en/intermediary/library-content/products/fund-data/etfs/us/"
    "holdings-daily-us-en-spy.xlsx"
)
# Neutral User-Agent for non-SEC hosts; SEC EDGAR contact identity is never sent off-EDGAR.
INDEX_USER_AGENT: str = "FocusedFinancial/0.1 (S&P 500 constituent loader)"
MIN_MEMBERS: int = 480  # Lower sanity bound rejecting truncated S&P 500 parses.
MAX_MEMBERS: int = 520  # Upper sanity bound rejecting mis-parsed multi-table pages.
CUSIP_LENGTH: int = 9  # Standard 9-character CUSIP filtering out cash/futures/placeholders.
FETCH_TIMEOUT_SECONDS: float = 45.0  # Timeout for external Wikipedia/SSGA downloads.
HTTP_OK_MIN: int = 200
HTTP_OK_MAX: int = 299

_SUP_RE = re.compile(r"<sup\b.*?</sup>", re.S | re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_ROW_RE = re.compile(r"<tr\b.*?</tr>", re.S | re.I)
_TD_RE = re.compile(r"<td\b[^>]*>(.*?)</td>", re.S | re.I)
_XLSX_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_XLSX_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


class IndexFetchError(AnalysisError):
    """Raised when S&P 500 constituent data cannot be fetched or parsed reliably."""


@dataclass(frozen=True)
class Member:
    """Immutable constituent record parsed from Wikipedia or SPY daily holdings."""

    ticker: str
    name: str = ""
    sector: str = ""
    sub_industry: str = ""
    cik: str = ""
    date_added: str = ""
    weight: float | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert this Member into a JSON-safe dictionary."""
        return asdict(self)


def _cell_text(fragment: str) -> str:
    """Strip HTML tags and superscript footnotes from one Wikipedia table cell."""
    text = _SUP_RE.sub("", fragment)
    text = _TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()


def _dedupe(members: Sequence[Member]) -> list[Member]:
    """Deduplicate members by normalized ticker while preserving original order."""
    seen: set[str] = set()
    out: list[Member] = []
    for member in members:
        if member.ticker not in seen:
            seen.add(member.ticker)
            out.append(member)
    return out


def parse_wikipedia(page: str) -> list[Member]:
    """Parse S&P 500 constituents from Wikipedia's `id="constituents"` HTML table."""
    start = page.find('id="constituents"')
    if start < 0:
        raise IndexFetchError("Wikipedia page has no 'constituents' table.")
    end = page.find("</table>", start)
    table = page[start:end] if end > start else page[start:]
    members: list[Member] = []
    for row_html in _ROW_RE.findall(table):
        cells = [_cell_text(c) for c in _TD_RE.findall(row_html)]
        if len(cells) < 4:
            continue
        ticker = normalize_ticker(cells[0])
        if not is_valid_ticker(ticker):
            continue
        members.append(
            Member(
                ticker=ticker,
                name=cells[1],
                sector=cells[2],
                sub_industry=cells[3],
                date_added=cells[5] if len(cells) > 5 else "",
                cik=cells[6].lstrip("0") if len(cells) > 6 else "",
            )
        )
    return _dedupe(members)


def _safe_xml_root(raw: bytes) -> ET.Element:
    """Parse XML bytes while blocking DOCTYPE and ENTITY declarations against XXE."""
    upper = raw.decode("utf-8", errors="replace").upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise IndexFetchError("Rejected XML containing DOCTYPE or ENTITY declarations.")
    try:
        return ET.fromstring(raw)
    except ET.ParseError as exc:
        raise IndexFetchError(f"Malformed XLSX XML: {exc}") from exc


def _cell_value(cell: ET.Element, shared: Sequence[str]) -> str:
    """Extract string value from one OOXML worksheet `<c>` element."""
    val_node = cell.find("m:v", _XLSX_NS)
    if cell.get("t") == "s" and val_node is not None and val_node.text:
        try:
            return shared[int(val_node.text)]
        except (ValueError, IndexError):
            return ""
    if val_node is not None:
        return val_node.text or ""
    inline = cell.find("m:is/m:t", _XLSX_NS)
    return inline.text if inline is not None and inline.text else ""


def _xlsx_rows(data: bytes) -> list[list[str]]:
    """Extract rows from the first worksheet of an XLSX archive using stdlib only."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            shared: list[str] = []
            if "xl/sharedStrings.xml" in archive.namelist():
                ss_root = _safe_xml_root(archive.read("xl/sharedStrings.xml"))
                shared = [
                    "".join(t.text or "" for t in si.iter(f"{_XLSX_MAIN}t"))
                    for si in ss_root.findall("m:si", _XLSX_NS)
                ]
            sheet = _safe_xml_root(archive.read("xl/worksheets/sheet1.xml"))
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        raise IndexFetchError(f"Invalid SPY XLSX workbook: {exc}") from exc
    return [
        [_cell_value(cell, shared) for cell in row.findall("m:c", _XLSX_NS)]
        for row in sheet.iter(f"{_XLSX_MAIN}row")
    ]


def parse_spy_holdings(data: bytes) -> list[Member]:
    """Parse equity constituents from State Street's daily SPY holdings XLSX bytes."""
    rows = _xlsx_rows(data)
    header_idx = next((i for i, r in enumerate(rows) if r[:2] == ["Name", "Ticker"]), None)
    if header_idx is None:
        raise IndexFetchError("SPY holdings file has no 'Name, Ticker' header.")
    cols = rows[header_idx]
    idx = {k: cols.index(k) for k in ("Name", "Ticker", "Identifier", "Weight") if k in cols}
    members: list[Member] = []
    for row in rows[header_idx + 1 :]:
        ticker = normalize_ticker(
            row[idx["Ticker"]] if "Ticker" in idx and idx["Ticker"] < len(row) else ""
        )
        cusip = (
            row[idx["Identifier"]].strip()
            if "Identifier" in idx and idx["Identifier"] < len(row)
            else ""
        )
        # Require alphabetic equity symbol + 9-char CUSIP to drop cash/futures/placeholders.
        if not is_valid_ticker(ticker) or not ticker[0].isalpha() or len(cusip) != CUSIP_LENGTH:
            continue
        raw_w = row[idx["Weight"]] if "Weight" in idx and idx["Weight"] < len(row) else ""
        try:
            weight: float | None = float(raw_w)
        except ValueError:
            weight = None
        name = row[idx["Name"]].title() if "Name" in idx and idx["Name"] < len(row) else ""
        members.append(Member(ticker=ticker, name=name, weight=weight))
    return _dedupe(members)


def _fetch_bytes(transport: HttpTransport, url: str) -> bytes:
    """Download URL with neutral non-SEC User-Agent, raising IndexFetchError on non-2xx."""
    try:
        resp: HttpResponse = transport.get(
            url, {"User-Agent": INDEX_USER_AGENT}, FETCH_TIMEOUT_SECONDS
        )
    except (SecClientError, OSError) as exc:
        raise IndexFetchError(str(exc)) from exc
    if not (HTTP_OK_MIN <= resp.status_code <= HTTP_OK_MAX):
        raise IndexFetchError(f"HTTP {resp.status_code}")
    return resp.content


def fetch_sp500(*, transport: HttpTransport | None = None) -> tuple[list[Member], str]:
    """Fetch S&P 500 constituents from Wikipedia with State Street SPY XLSX fallback."""
    active: HttpTransport = transport if transport is not None else RequestsTransport()
    sources: tuple[tuple[str, str, Callable[[bytes], list[Member]]], ...] = (
        (
            "Wikipedia",
            WIKIPEDIA_URL,
            lambda raw: parse_wikipedia(raw.decode("utf-8", errors="replace")),
        ),
        ("State Street SPY holdings", SPY_HOLDINGS_URL, parse_spy_holdings),
    )
    errors: list[str] = []
    for label, url, parser in sources:
        try:
            members = parser(_fetch_bytes(active, url))
        except IndexFetchError as exc:
            errors.append(f"{label}: {exc}")
            continue
        if not (MIN_MEMBERS <= len(members) <= MAX_MEMBERS):
            errors.append(
                f"{label}: parsed {len(members)} members, expected {MIN_MEMBERS}-{MAX_MEMBERS}"
            )
            continue
        return members, f"{label} ({url})"
    raise IndexFetchError("Could not download the S&P 500 list. " + " | ".join(errors))


__all__ = [
    "CUSIP_LENGTH",
    "INDEX_NAME",
    "INDEX_USER_AGENT",
    "MAX_MEMBERS",
    "MIN_MEMBERS",
    "SPY_HOLDINGS_URL",
    "WIKIPEDIA_URL",
    "IndexFetchError",
    "Member",
    "fetch_sp500",
    "parse_spy_holdings",
    "parse_wikipedia",
]
