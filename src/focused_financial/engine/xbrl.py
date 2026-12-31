"""SEC XBRL CompanyFacts accessor with restatement precedence and TTM windows."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from focused_financial.engine.util import is_number, parse_date

COMPANY_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"

DATE_TOLERANCE_DAYS: int = 3  # Same-period tolerance (days) across restated filings.
DEFAULT_INSTANT_TOL_DAYS: int = 10  # Default tolerance (days) matching balance-sheet dates.
ANNUAL_MIN_DAYS: int = 330  # Lower bound (days) covering 52/53-week fiscal years.
ANNUAL_MAX_DAYS: int = 390  # Upper bound (days) excluding multi-year spans.
YTD_MIN_DAYS: int = 60  # Lower bound (days) for Q1/Q2/Q3 year-to-date durations.
YTD_MAX_DAYS: int = 330  # Upper bound (days) for interim YTD flows.
PRIOR_YTD_TOL_DAYS: int = 10  # Calendar drift tolerance matching prior-year YTD periods.
DAYS_PER_MONTH: float = 30.4375  # Average calendar days/month for integer YTD month count.
PRIOR_YEAR_DAYS: int = 365  # Calendar-year lookback (days) for prior YTD comparatives.
FY_LABEL_SHIFT_DAYS: int = 7  # Shift early-January 52/53-week ends to fiscal year label.
DEFAULT_NAMESPACES: tuple[str, ...] = ("us-gaap", "dei")


@dataclass(frozen=True)
class Fact:
    """Immutable non-dimensional XBRL fact from a 10-K or 10-Q filing."""

    concept: str
    value: float
    unit: str
    end: date
    start: date | None
    filed: str
    form: str
    frame: str
    fy: int | None
    fp: str | None
    accn: str = ""

    @property
    def is_instant(self) -> bool:
        """Return True for point-in-time balance-sheet or share-count facts."""
        return self.start is None

    @property
    def duration_days(self) -> int | None:
        """Return elapsed duration in days for flow facts, or None for instants."""
        return (self.end - self.start).days if self.start is not None else None

    @property
    def is_annual(self) -> bool:
        """Return True for full-year duration facts filed on 10-K variants."""
        days = self.duration_days
        return (
            days is not None
            and ANNUAL_MIN_DAYS <= days <= ANNUAL_MAX_DAYS
            and self.form.startswith("10-K")
        )


@dataclass(frozen=True)
class TTMWindow:
    """Time spans defining a trailing-twelve-month calculation window."""

    fy_end: date
    ytd_end: date | None = None
    ytd_months: int = 0
    is_fy_only: bool = True
    fy_start: date | None = None
    ytd_start: date | None = None
    prior_start: date | None = None
    prior_end: date | None = None

    def describe(self) -> str:
        """Return a concise human-readable description of the TTM window."""
        if self.is_fy_only or self.ytd_end is None:
            return f"Fiscal year ended {self.fy_end.isoformat()} (no later 10-Q)"
        prior_str = self.prior_end.isoformat() if self.prior_end else "?"
        return (
            f"FY ended {self.fy_end.isoformat()} + YTD to {self.ytd_end.isoformat()} "
            f"- prior YTD to {prior_str}"
        )


@dataclass(frozen=True)
class TTMValue:
    """Computed trailing-twelve-month value with underlying fact provenance."""

    value: float | None
    window: TTMWindow
    method: str
    fy_fact: Fact | None = None
    ytd_fact: Fact | None = None
    prior_ytd_fact: Fact | None = None
    note: str = ""


def _near(a: date | None, b: date | None, tol: int = DATE_TOLERANCE_DAYS) -> bool:
    """Return True when both dates are present and within tol calendar days."""
    return a is not None and b is not None and abs((a - b).days) <= tol


def _latest_filed(items: Iterable[Fact]) -> Fact | None:
    """Return the fact with the most recent SEC filing date, or None if empty."""
    return max(items, key=lambda f: f.filed, default=None)


def _extract_unit_rows(facts_root: Any, concept: str, unit: str) -> list[Mapping[str, Any]]:
    """Return raw fact dicts for the first namespace containing (concept, unit)."""
    if not isinstance(facts_root, Mapping):
        return []
    for ns in DEFAULT_NAMESPACES:
        ns_map = facts_root.get(ns)
        entry = ns_map.get(concept) if isinstance(ns_map, Mapping) else None
        units = entry.get("units") if isinstance(entry, Mapping) else None
        rows = units.get(unit) if isinstance(units, Mapping) else None
        if isinstance(rows, list) and rows:
            return [row for row in rows if isinstance(row, Mapping)]
    return []


def _parse_fact_row(concept: str, unit: str, row: Mapping[str, Any]) -> Fact | None:
    """Parse one raw SEC fact entry, keeping only finite 10-K/10-Q values."""
    form = str(row.get("form") or "")
    if not (form.startswith("10-K") or form.startswith("10-Q")):
        return None
    end = parse_date(row.get("end"))
    val = row.get("val")
    if end is None or not is_number(val):
        return None
    raw_fy, raw_fp = row.get("fy"), row.get("fp")
    return Fact(
        concept=concept,
        value=float(val),
        unit=unit,
        end=end,
        start=parse_date(row.get("start")),
        filed=str(row.get("filed") or ""),
        form=form,
        frame=str(row.get("frame") or ""),
        fy=int(raw_fy) if is_number(raw_fy) else None,
        fp=str(raw_fp) if raw_fp else None,
        accn=str(row.get("accn") or ""),
    )


def _dedupe_periods(raw: Sequence[Fact]) -> list[Fact]:
    """Keep the most recently filed fact for each (start, end) period key."""
    winners: dict[tuple[date | None, date], Fact] = {}
    for fact in raw:
        key = (fact.start, fact.end)
        if key not in winners or fact.filed > winners[key].filed:
            winners[key] = fact
    return sorted(winners.values(), key=lambda f: (f.end, f.start or date.min))


def _find_ytd_pair(rows: Sequence[Fact], fy_fact: Fact) -> tuple[Fact | None, Fact | None]:
    """Locate the latest post-10-K 10-Q YTD fact and its prior-year comparative."""
    ytd_start = fy_fact.end + timedelta(days=1)
    ytd_rows = [
        f
        for f in rows
        if f.form.startswith("10-Q")
        and f.duration_days is not None
        and _near(f.start, ytd_start)
        and f.end > fy_fact.end
        and YTD_MIN_DAYS <= f.duration_days <= YTD_MAX_DAYS
    ]
    if not ytd_rows:
        return None, None
    cur = max(ytd_rows, key=lambda f: (f.end, f.filed))
    cur_days = cur.duration_days or 0
    prior_end = cur.end - timedelta(days=PRIOR_YEAR_DAYS)
    prior_rows = [
        f
        for f in rows
        if f.duration_days is not None
        and _near(f.start, fy_fact.start)
        and _near(f.end, prior_end, PRIOR_YTD_TOL_DAYS)
        and abs(f.duration_days - cur_days) <= PRIOR_YTD_TOL_DAYS
    ]
    return cur, _latest_filed(prior_rows)


def _build_ttm_value(rows: Sequence[Fact], annuals: Sequence[Fact], conservative: bool) -> TTMValue:
    """Assemble TTMValue and TTMWindow from one concept's 10-K and 10-Q facts."""
    fy = max(annuals, key=lambda f: (f.end, f.filed))
    cur, prior = _find_ytd_pair(rows, fy)
    if cur is None:
        win = TTMWindow(fy_end=fy.end, is_fy_only=True, fy_start=fy.start)
        return TTMValue(value=fy.value, window=win, method="FY", fy_fact=fy)
    win = TTMWindow(
        fy_end=fy.end,
        ytd_end=cur.end,
        ytd_months=max(1, round((cur.duration_days or 0) / DAYS_PER_MONTH)),
        is_fy_only=False,
        fy_start=fy.start,
        ytd_start=cur.start,
        prior_start=prior.start if prior else None,
        prior_end=prior.end if prior else None,
    )
    if prior is not None:
        return TTMValue(
            fy.value + cur.value - prior.value, win, "FY + YTD - prior YTD", fy, cur, prior
        )
    if conservative:
        return TTMValue(
            fy.value + cur.value,
            win,
            "FY + YTD (prior YTD missing)",
            fy,
            cur,
            note="prior-year YTD missing; full current YTD retained",
        )
    return TTMValue(None, win, "incomplete", fy, cur, note="prior-year YTD comparative missing")


class CompanyFacts:
    """Cached, strictly typed accessor over an SEC EDGAR companyfacts JSON document."""

    def __init__(self, doc: Mapping[str, Any] | None) -> None:
        self._doc: Mapping[str, Any] = doc or {}
        self._cache: dict[tuple[str, str], list[Fact]] = {}

    @property
    def cik(self) -> int | None:
        """Return integer CIK from the document header, or None if unavailable."""
        raw = self._doc.get("cik")
        try:
            return int(raw) if raw is not None else None
        except (TypeError, ValueError):
            return None

    @property
    def name(self) -> str:
        """Return entityName from the document header."""
        return str(self._doc.get("entityName") or "")

    def _concept_rows(self, concept: str, unit: str) -> list[Fact]:
        """Load and cache all valid 10-K/10-Q Fact records for (concept, unit)."""
        key = (concept, unit)
        if key not in self._cache:
            raw_rows = _extract_unit_rows(self._doc.get("facts"), concept, unit)
            parsed = (_parse_fact_row(concept, unit, row) for row in raw_rows)
            self._cache[key] = [fact for fact in parsed if fact is not None]
        return self._cache[key]

    def _by_end_date(
        self, concepts: Sequence[str], unit: str, select: Callable[[list[Fact]], list[Fact]]
    ) -> dict[date, Fact]:
        """Collect first-concept-wins restated facts keyed by period end date."""
        out: dict[date, Fact] = {}
        for concept in concepts:
            for fact in _dedupe_periods(select(self._concept_rows(concept, unit))):
                if not any(_near(fact.end, existing) for existing in out):
                    out[fact.end] = fact
        return out

    def raw_facts(self, concepts: Sequence[str], unit: str = "USD") -> list[Fact]:
        """Return un-deduplicated 10-K/10-Q facts across concepts (for split history)."""
        return [fact for concept in concepts for fact in self._concept_rows(concept, unit)]

    def facts(self, concepts: Sequence[str], unit: str = "USD") -> list[Fact]:
        """Return restated-winner facts across concepts in priority order."""
        seen: list[tuple[date | None, date]] = []
        out: list[Fact] = []
        for concept in concepts:
            for fact in _dedupe_periods(self._concept_rows(concept, unit)):
                if not any(_near(fact.start, s) and _near(fact.end, e) for s, e in seen):
                    seen.append((fact.start, fact.end))
                    out.append(fact)
        return sorted(out, key=lambda f: (f.end, f.start or date.min))

    def annual(self, concepts: Sequence[str], unit: str = "USD") -> dict[date, Fact]:
        """Return winning annual duration or 10-K fiscal-year-end instant per period end."""
        return self._by_end_date(
            concepts,
            unit,
            lambda rows: (
                [f for f in rows if f.is_annual]
                or [f for f in rows if f.is_instant and f.form.startswith("10-K")]
            ),
        )

    def instants(self, concepts: Sequence[str], unit: str = "USD") -> dict[date, Fact]:
        """Return winning balance-sheet instant facts keyed by period end date."""
        return self._by_end_date(concepts, unit, lambda rows: [f for f in rows if f.is_instant])

    def instant_at(
        self,
        concepts: Sequence[str],
        when: date,
        unit: str = "USD",
        tol_days: int = DEFAULT_INSTANT_TOL_DAYS,
    ) -> Fact | None:
        """Return closest, latest-filed instant fact within tol_days of when."""
        for concept in concepts:
            matches = [
                f
                for f in self._concept_rows(concept, unit)
                if f.is_instant and _near(f.end, when, tol_days)
            ]
            if matches:
                return max(matches, key=lambda f: (-abs((f.end - when).days), f.filed))
        return None

    def latest_instant(self, concepts: Sequence[str], unit: str = "USD") -> Fact | None:
        """Return the newest instant fact across concepts in priority order."""
        for concept in concepts:
            inst_rows = [f for f in self._concept_rows(concept, unit) if f.is_instant]
            if inst_rows:
                return max(inst_rows, key=lambda f: (f.end, f.filed))
        return None

    def flow_at(
        self, concepts: Sequence[str], start: date, end: date, unit: str = "USD"
    ) -> Fact | None:
        """Return latest-filed duration fact matching (start, end) within tolerance."""
        for concept in concepts:
            match = _latest_filed(
                f
                for f in self._concept_rows(concept, unit)
                if f.start is not None and _near(f.start, start) and _near(f.end, end)
            )
            if match is not None:
                return match
        return None

    def fiscal_year_label(self, end: date) -> int:
        """Return fiscal-year label for period end (handling 52/53-week calendars)."""
        return (end - timedelta(days=FY_LABEL_SHIFT_DAYS)).year

    def ttm(
        self, concepts: Sequence[str], unit: str = "USD", *, conservative: bool = False
    ) -> TTMValue | None:
        """Compute TTM via FY + current YTD - prior YTD, or latest FY when 10-K is newest."""
        for concept in concepts:
            rows = self._concept_rows(concept, unit)
            annuals = [f for f in rows if f.is_annual]
            if annuals:
                return _build_ttm_value(rows, annuals, conservative)
        return None
