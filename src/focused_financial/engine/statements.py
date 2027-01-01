"""Parser for SEC FilingSummary.xml and rendered R*.htm financial statements."""

from __future__ import annotations

import html as html_lib
import re
from dataclasses import dataclass
from datetime import date

from focused_financial.engine.errors import SecClientError
from focused_financial.engine.filings import Filing
from focused_financial.engine.sec_client import SecClient

COLUMN_DATE_TOL_DAYS: int = 4  # Tolerance (days) matching a statement column end date.
SCALE_BILLIONS: float = 1e9  # Unit multiplier for "in billions" headers.
SCALE_MILLIONS: float = 1e6  # Unit multiplier for "in millions" headers.
SCALE_THOUSANDS: float = 1e3  # Unit multiplier for "in thousands" headers.

_TR_RE = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.S | re.I)
_CELL_RE = re.compile(r"<(t[hd])\b([^>]*)>(.*?)</t[hd]>", re.S | re.I)
_DEFREF_RE = re.compile(r"defref_([A-Za-z0-9\-]+?)_([A-Za-z0-9]+)['\"]")
_SEGMENT_RE = re.compile(
    r"defref_([A-Za-z0-9\-]+?)_([A-Za-z0-9]+Axis)=([A-Za-z0-9\-]+?)_([A-Za-z0-9]+)['\"]"
)
_TAG_RE = re.compile(r"<[^>]+>")
_SUP_RE = re.compile(r"<sup\b.*?</sup>", re.S | re.I)
_COLSPAN_RE = re.compile(r'colspan\s*=\s*"?(\d+)', re.I)
_CLASS_RE = re.compile(r'class\s*=\s*"([^"]*)"', re.I)
_DATE_RE = re.compile(r"([A-Z][a-z]{2,9})\.?\s+(\d{1,2}),\s+(\d{4})")
_MONTHS_RE = re.compile(r"(\d+)\s+months?", re.I)
_REPORT_RE = re.compile(r"<Report\b[^>]*>(.*?)</Report>", re.S | re.I)
_SKIP_REPORT_RE = re.compile(r"parenthetical|supplemental|details?|tables?|policies", re.I)
_TOTAL_CLASS_RE = re.compile(r"\b(?:reu|rou)\b", re.I)

_MONTH_NUM: dict[str, int] = {
    m: idx
    for idx, m in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1
    )
}
STATEMENT_PATTERNS: dict[str, re.Pattern[str]] = {
    "balance": re.compile(
        r"balance sheets?|financial position|financial condition|statements? of condition", re.I
    ),
    "cashflow": re.compile(r"cash flows?", re.I),
    "income": re.compile(r"statements? of (?:operations|income|earnings)|income statements?", re.I),
}


@dataclass(frozen=True)
class Column:
    """One logical numeric column in a rendered SEC financial statement."""

    index: int
    label: str
    end_date: date | None
    months: int | None


@dataclass(frozen=True)
class Segment:
    """Dimensional axis/member header for segmented tables appended by SEC renderer."""

    axis: str
    member: str
    label: str = ""


@dataclass(frozen=True)
class Row:
    """One line item extracted from an SEC R-page statement table."""

    label: str
    concept: str
    values: tuple[float | None, ...]
    segments: tuple[Segment, ...] = ()
    is_abstract: bool = False
    is_total: bool = False
    prefix: str = ""

    @property
    def qname(self) -> str:
        """Return qualified XBRL tag name (prefix:concept)."""
        return f"{self.prefix}:{self.concept}" if self.prefix else self.concept

    @property
    def is_standard(self) -> bool:
        """Return True for standard US-GAAP concepts (vs. company extensions)."""
        return self.prefix == "us-gaap"


@dataclass(frozen=True)
class Statement:
    """Parsed SEC rendered face financial statement with scaled USD values."""

    kind: str
    title: str
    url: str
    scale: float
    columns: tuple[Column, ...]
    rows: tuple[Row, ...]

    def column_index(
        self, end: date, months: int | None = None, tol: int = COLUMN_DATE_TOL_DAYS
    ) -> int | None:
        """Find the first column matching period end date (and optional months span)."""
        for col in self.columns:
            if (
                col.end_date is not None
                and abs((col.end_date - end).days) <= tol
                and (months is None or col.months == months)
            ):
                return col.index
        return None


@dataclass(frozen=True)
class _TableSplit:
    """Intermediate header/body partition of an R-page HTML table."""

    title: str
    scale: float
    label_span: int
    header_rows: list[list[tuple[str, int]]]
    body_rows: list[str]


@dataclass(frozen=True)
class _RowContext:
    """Immutable per-table state passed while parsing each R-page body row."""

    col_count: int
    label_span: int
    scale: float
    slot_to_col: tuple[int, ...]
    segment: Segment | None


def _cell_attrs(attrs: str) -> tuple[str, int]:
    """Extract (css_class, colspan) from an HTML table cell attribute string."""
    cls = _CLASS_RE.search(attrs)
    span = _COLSPAN_RE.search(attrs)
    return (cls.group(1) if cls else ""), (int(span.group(1)) if span else 1)


def _clean_cell(fragment: str) -> str:
    """Strip footnotes, tags, and extra whitespace from an HTML cell fragment."""
    return re.sub(
        r"\s+", " ", html_lib.unescape(_TAG_RE.sub(" ", _SUP_RE.sub("", fragment)))
    ).strip()


def parse_header_date(text: str) -> date | None:
    """Parse SEC column header dates such as 'Sep. 28, 2026' or 'December 31, 2025'."""
    match = _DATE_RE.search(text)
    month = _MONTH_NUM.get(match.group(1)[:3].lower()) if match else None
    if not match or month is None:
        return None
    try:
        return date(int(match.group(3)), month, int(match.group(2)))
    except ValueError:
        return None


def parse_number(text: str) -> float | None:
    """Parse accounting-formatted numeric cell text into a float or None."""
    cleaned = text.replace("$", "").replace(",", "").replace("\xa0", " ").strip()
    if not cleaned or cleaned in {"-", "\u2014", "\u2013"}:
        return None
    is_neg = cleaned.startswith("(") and cleaned.endswith(")")
    try:
        value = float(cleaned.strip("()").strip())
    except ValueError:
        return None
    return -value if is_neg else value


def _detect_scale(title: str) -> float:
    """Detect USD unit multiplier declared in a statement title banner."""
    lowered = title.lower()
    if "in billions" in lowered:
        return SCALE_BILLIONS
    if "in millions" in lowered:
        return SCALE_MILLIONS
    if "in thousands" in lowered:
        return SCALE_THOUSANDS
    return 1.0


def _split_table_rows(raw_html: str) -> _TableSplit:
    """Partition an R-page table into title/scale metadata, header rows, and body rows."""
    title, scale, label_span = "", 1.0, 1
    header_rows: list[list[tuple[str, int]]] = []
    body_rows: list[str] = []
    for tr in _TR_RE.findall(raw_html):
        if "<th" in tr.lower() and 'class="pl' not in tr:
            cells: list[tuple[str, int]] = []
            for _, attrs, inner in _CELL_RE.findall(tr):
                cls, span = _cell_attrs(attrs)
                if "tl" in cls.split():
                    title = _clean_cell(inner.replace("<br>", " | ").replace("<br/>", " | "))
                    scale, label_span = _detect_scale(title), span
                else:
                    cells.append((_clean_cell(inner), span))
            header_rows.append(cells)
        else:
            body_rows.append(tr)
    return _TableSplit(title, scale, label_span, header_rows, body_rows)


def _build_columns(
    header_rows: list[list[tuple[str, int]]],
) -> tuple[tuple[Column, ...], tuple[int, ...]]:
    """Build logical Column tuples and slot-to-column mapping from header rows."""
    if not header_rows:
        return (), ()
    groups = (
        [text for text, span in header_rows[0] for _ in range(span)] if len(header_rows) > 1 else []
    )
    columns: list[Column] = []
    slot_to_col: list[int] = []
    for text, span in header_rows[-1]:
        end_dt = parse_header_date(text)
        # Footnote-only header cells ("[1]") merge into the preceding logical column.
        if end_dt is not None or not columns:
            group = groups[len(slot_to_col)] if len(slot_to_col) < len(groups) else ""
            label = f"{group} - {text}".strip(" -") if group else text
            m_match = _MONTHS_RE.search(group)
            months = int(m_match.group(1)) if m_match else None
            columns.append(Column(len(columns), label, end_dt, months))
        slot_to_col.extend([len(columns) - 1] * span)
    return tuple(columns), tuple(slot_to_col)


def _extract_values(
    cells: list[tuple[str, str, str]], ctx: _RowContext
) -> tuple[tuple[float | None, ...], bool]:
    """Read scaled numeric values from body cells across logical statement columns."""
    values: list[float | None] = [None] * ctx.col_count
    slot = 1 - ctx.label_span  # Negative slots sit under the label/footnote header colspan.
    has_num = False
    for _, attrs, inner in cells[1:]:
        cls, span = _cell_attrs(attrs)
        if 0 <= slot < len(ctx.slot_to_col) and "num" in cls:
            parsed = parse_number(_clean_cell(inner))
            if parsed is not None:
                col_idx = ctx.slot_to_col[slot]
                if values[col_idx] is None:
                    values[col_idx] = parsed * ctx.scale
                    has_num = True
        slot += span
    return tuple(values), has_num


def _parse_body_row(tr: str, ctx: _RowContext) -> tuple[Row | None, Segment | None]:
    """Parse one body <tr> into either a Row or an updated dimensional Segment header."""
    cells = _CELL_RE.findall(tr)
    if not cells:
        return None, ctx.segment
    label_cell = cells[0][2]
    seg = _SEGMENT_RE.search(label_cell)
    if seg:
        return None, Segment(
            f"{seg.group(1)}:{seg.group(2)}",
            f"{seg.group(3)}:{seg.group(4)}",
            _clean_cell(label_cell),
        )
    ref = _DEFREF_RE.search(label_cell)
    if not ref:
        return None, ctx.segment
    values, has_num = _extract_values(cells, ctx)
    label = _clean_cell(label_cell)
    row = Row(
        label=label,
        concept=ref.group(2),
        values=values,
        segments=(ctx.segment,) if ctx.segment is not None else (),
        is_abstract=not has_num and "Abstract" in ref.group(2),
        is_total=bool(_TOTAL_CLASS_RE.search(tr)) or label.lower().startswith("total "),
        prefix=ref.group(1),
    )
    return row, ctx.segment


def parse_r_file(raw_html: str, url: str = "", kind: str = "") -> Statement:
    """Parse one SEC rendered R-page statement HTML document into a Statement."""
    split = _split_table_rows(raw_html)
    columns, slot_to_col = _build_columns(split.header_rows)
    rows: list[Row] = []
    segment: Segment | None = None
    for tr in split.body_rows:
        ctx = _RowContext(len(columns), split.label_span, split.scale, slot_to_col, segment)
        row, segment = _parse_body_row(tr, ctx)
        if row is not None:
            rows.append(row)
    return Statement(kind, split.title, url, split.scale, columns, tuple(rows))


def _xml_tag(block: str, name: str) -> str:
    """Extract unescaped text content of a single XML tag inside a Report block."""
    match = re.search(rf"<{name}>(.*?)</{name}>", block, re.S | re.I)
    return html_lib.unescape(match.group(1)).strip() if match else ""


def _select_report_file(summary_xml: str, kind: str) -> str | None:
    """Rank FilingSummary.xml reports for kind and return the winning HtmlFileName."""
    pattern = STATEMENT_PATTERNS.get(kind)
    if pattern is None:
        return None
    candidates: list[tuple[int, int, str]] = []
    for pos, block in enumerate(_REPORT_RE.findall(summary_xml)):
        short, html_file = _xml_tag(block, "ShortName"), _xml_tag(block, "HtmlFileName")
        if not html_file or not pattern.search(short) or _SKIP_REPORT_RE.search(short):
            continue
        if kind == "balance" and STATEMENT_PATTERNS["cashflow"].search(short):
            continue
        rank = 0 if _xml_tag(block, "MenuCategory").lower() == "statements" else 1
        candidates.append((rank, pos, html_file))
    candidates.sort()
    return candidates[0][2] if candidates else None


def find_statement(client: SecClient, filing: Filing, kind: str) -> Statement | None:
    """Locate, download, and parse the face 'balance', 'cashflow', or 'income' R-page."""
    try:
        summary_xml = client.get_text(f"{filing.directory_url}FilingSummary.xml")
        html_file = _select_report_file(summary_xml, kind)
        if html_file is None:
            return None
        url = f"{filing.directory_url}{html_file}"
        stmt = parse_r_file(client.get_text(url), url=url, kind=kind)
    except SecClientError:
        return None
    return stmt if stmt.rows and stmt.columns else None


def statement_period(stmt: Statement, *, prefer_latest: bool = True) -> date | None:
    """Return the newest (or oldest) dated column end in stmt, or None."""
    ends = [col.end_date for col in stmt.columns if col.end_date is not None]
    return (max(ends) if prefer_latest else min(ends)) if ends else None
