"""Ticker normalization, SEC CIK resolution, and submissions filing discovery."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from focused_financial.engine.config import TTL_SUBMISSIONS, TTL_TICKER_MAP
from focused_financial.engine.errors import AnalysisError, SecClientError
from focused_financial.engine.models import FilingRef
from focused_financial.engine.sec_client import SecClient, SecNotFoundError
from focused_financial.engine.util import parse_date

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
SUBMISSIONS_EXTRA_URL = "https://data.sec.gov/submissions/{name}"
ARCHIVE_BASE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/"

# Valid normalized US ticker pattern (1-10 alphanumeric characters or hyphens).
TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9\-]{0,9}$")
_SEP_RE = re.compile(r"[.\s/]+")

# Original periodic and proxy form variants recognized by the screening engine.
ANNUAL_FORMS: frozenset[str] = frozenset({"10-K", "10-KT", "10-K405"})
QUARTERLY_FORMS: frozenset[str] = frozenset({"10-Q", "10-QT"})
# DEF 14C is filed when a controlling holder acts by written consent without a proxy vote.
PROXY_FORMS: frozenset[str] = frozenset({"DEF 14A", "DEF 14C"})

# Cap overflow submissions archive fetches for prolific filers (e.g. major banks).
MAX_ARCHIVE_FILES: int = 4


class TickerNotFoundError(AnalysisError):
    """Raised when a ticker cannot be matched in the SEC company directory."""


def normalize_ticker(raw: str) -> str:
    """Normalize ticker variants such as 'brk.b' or 'BRK B' into SEC spelling 'BRK-B'."""
    cleaned = (raw or "").strip().upper()
    return _SEP_RE.sub("-", cleaned)


def is_valid_ticker(ticker: str) -> bool:
    """Return True if ticker matches SEC normalized symbol syntax."""
    return bool(TICKER_RE.match(ticker or ""))


@dataclass(frozen=True)
class Filing:
    """Immutable metadata and canonical SEC Archive URLs for a single filing."""

    cik: int
    form: str
    accession: str
    filing_date: date | None
    report_date: date | None
    primary_document: str

    @property
    def accession_nodash(self) -> str:
        """Return accession number stripped of hyphens for SEC archive paths."""
        return self.accession.replace("-", "")

    @property
    def directory_url(self) -> str:
        """Return the SEC EDGAR archive folder URL for this filing."""
        return ARCHIVE_BASE_URL.format(cik=self.cik, acc=self.accession_nodash)

    @property
    def url(self) -> str:
        """Return the full URL to the primary HTML/XML filing document."""
        return f"{self.directory_url}{self.primary_document}"

    @property
    def index_url(self) -> str:
        """Return the SEC filing index page URL."""
        return f"{self.directory_url}{self.accession}-index.htm"

    def to_ref(self) -> FilingRef:
        """Convert this Filing into a serializable FilingRef domain record."""
        return FilingRef(
            form=self.form,
            accession=self.accession,
            filing_date=self.filing_date.isoformat() if self.filing_date else None,
            report_date=self.report_date.isoformat() if self.report_date else None,
            url=self.url,
        )


def lookup_cik(client: SecClient, ticker: str, *, force: bool = False) -> tuple[int, str]:
    """Resolve a US stock ticker to (cik, company_title) via SEC company_tickers.json."""
    normalized = normalize_ticker(ticker)
    raw = client.get_json(TICKERS_URL, ttl=TTL_TICKER_MAP, force=force)
    if not isinstance(raw, Mapping):
        raise SecClientError("Unexpected SEC company_tickers.json payload.")

    rows = [entry for entry in raw.values() if isinstance(entry, Mapping)]
    for row in rows:
        if normalize_ticker(str(row.get("ticker", ""))) == normalized:
            return int(row["cik_str"]), str(row.get("title") or normalized)

    # Fallback matches share classes written without separators (e.g. BRKB vs BRK-B).
    compact = normalized.replace("-", "")
    for row in rows:
        if normalize_ticker(str(row.get("ticker", ""))).replace("-", "") == compact:
            return int(row["cik_str"]), str(row.get("title") or normalized)

    raise TickerNotFoundError(f"Ticker '{ticker}' was not found in the SEC company list.")


def get_submissions(client: SecClient, cik: int, *, force: bool = False) -> dict[str, Any]:
    """Fetch the SEC submissions JSON object for cik."""
    url = SUBMISSIONS_URL.format(cik=cik)
    raw = client.get_json(url, ttl=TTL_SUBMISSIONS, force=force)
    if not isinstance(raw, dict):
        raise SecClientError(f"Unexpected SEC submissions payload for CIK {cik}.")
    return raw


def _iter_filings(cik: int, block: Mapping[str, Any]) -> Iterator[Filing]:
    """Yield Filing records from a columnar SEC submissions filing block."""
    forms = block.get("form") or []
    accessions = block.get("accessionNumber") or []
    filing_dates = block.get("filingDate") or []
    report_dates = block.get("reportDate") or []
    primary_docs = block.get("primaryDocument") or []
    count = min(len(forms), len(accessions), len(filing_dates))
    for idx in range(count):
        yield Filing(
            cik=cik,
            form=str(forms[idx]),
            accession=str(accessions[idx]),
            filing_date=parse_date(filing_dates[idx]),
            report_date=parse_date(report_dates[idx]) if idx < len(report_dates) else None,
            primary_document=str(primary_docs[idx]) if idx < len(primary_docs) else "",
        )


def _form_slot(form: str) -> str | None:
    """Map an SEC form code to its canonical filing slot (10-K, 10-Q, or DEF 14A)."""
    if form in ANNUAL_FORMS:
        return "10-K"
    if form in QUARTERLY_FORMS:
        return "10-Q"
    if form in PROXY_FORMS:
        return "DEF 14A"
    return None


def _record_if_newer(found: dict[str, Filing | None], filing: Filing) -> None:
    """Update found[slot] if filing is newer than the currently recorded filing."""
    slot = _form_slot(filing.form)
    if slot is None:
        return
    current = found[slot]
    if current is None or (filing.filing_date or date.min) > (current.filing_date or date.min):
        found[slot] = filing


def latest_filings(
    client: SecClient,
    cik: int,
    submissions: Mapping[str, Any],
    *,
    force: bool = False,
) -> dict[str, Filing | None]:
    """Locate the newest 10-K, 10-Q, and DEF 14A/14C filings across recent and archive blocks."""
    found: dict[str, Filing | None] = {"10-K": None, "10-Q": None, "DEF 14A": None}
    filings_root = submissions.get("filings") or {}
    for filing in _iter_filings(cik, filings_root.get("recent") or {}):
        _record_if_newer(found, filing)

    extra_files = filings_root.get("files") or []
    for meta in extra_files[:MAX_ARCHIVE_FILES]:
        if all(found.values()):
            break
        name = meta.get("name") if isinstance(meta, Mapping) else None
        if not name:
            continue
        try:
            block = client.get_json(
                SUBMISSIONS_EXTRA_URL.format(name=name),
                ttl=TTL_SUBMISSIONS,
                force=force,
            )
        except SecNotFoundError:
            continue
        if isinstance(block, Mapping):
            for filing in _iter_filings(cik, block):
                _record_if_newer(found, filing)
    return found


def latest_financial_filing(filings: Mapping[str, Filing | None]) -> Filing | None:
    """Return the most recent periodic financial report (10-Q after 10-K, else 10-K)."""
    tenk = filings.get("10-K")
    tenq = filings.get("10-Q")
    if tenk and tenq:
        k_date = tenk.report_date or tenk.filing_date or date.min
        q_date = tenq.report_date or tenq.filing_date or date.min
        return tenq if q_date > k_date else tenk
    return tenk or tenq


def company_profile(submissions: Mapping[str, Any]) -> dict[str, Any]:
    """Extract normalized company profile metadata from SEC submissions JSON."""
    return {
        "name": submissions.get("name") or "",
        "sic": str(submissions.get("sic") or ""),
        "sic_description": str(submissions.get("sicDescription") or ""),
        "entity_type": str(submissions.get("entityType") or ""),
        "tickers": list(submissions.get("tickers") or ()),
        "exchanges": list(submissions.get("exchanges") or ()),
        "fiscal_year_end": str(submissions.get("fiscalYearEnd") or ""),
        "category": str(submissions.get("category") or ""),
        "state_of_incorporation": str(submissions.get("stateOfIncorporation") or ""),
    }
