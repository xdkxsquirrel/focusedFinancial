"""Unit tests for balance-sheet debt extraction, finance leases, and XBRL debt fallback."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from focused_financial.engine.debt import (
    debt_from_balance_sheet,
    finance_lease_presentation,
    xbrl_debt_at,
    xbrl_overlap,
)
from focused_financial.engine.statements import Column, Row, Segment, Statement
from focused_financial.engine.xbrl import CompanyFacts


def _xbrl_doc(items: dict[str, list[dict[str, Any]]]) -> CompanyFacts:
    """Build a CompanyFacts fixture from {concept: [raw_fact, ...]}."""
    return CompanyFacts(
        {
            "cik": 1,
            "entityName": "Test Co",
            "facts": {"us-gaap": {k: {"units": {"USD": v}} for k, v in items.items()}},
        }
    )


def _instant(val: float, end: str = "2025-12-31", filed: str = "2026-02-15") -> dict[str, Any]:
    """Build one 10-K instant fact entry."""
    return {"val": val, "end": end, "filed": filed, "form": "10-K", "fp": "FY", "fy": 2025}


def _stmt(rows: tuple[Row, ...], as_of: date = date(2025, 12, 31)) -> Statement:
    """Create a single-column balance sheet Statement fixture."""
    return Statement(
        kind="balance",
        title="Consolidated Balance Sheets",
        url="https://sec.gov/R2.htm",
        scale=1.0,
        columns=(Column(0, "Dec. 31, 2025", as_of, None),),
        rows=rows,
    )


def test_face_balance_sheet_debt_excludes_cash_operating_leases_and_subtotals() -> None:
    """Verify cash and operating leases are excluded and face debt subtotals are not doubled."""
    stmt = _stmt(
        (
            Row(
                "Cash and equivalents",
                "CashAndCashEquivalentsAtCarryingValue",
                (900.0,),
                prefix="us-gaap",
            ),
            Row("Total assets", "Assets", (5000.0,), prefix="us-gaap"),
            Row("Short-term borrowings", "ShortTermBorrowings", (200.0,), prefix="us-gaap"),
            Row("Long-term debt", "LongTermDebtNoncurrent", (800.0,), prefix="us-gaap"),
            Row("Total debt", "TotalDebtCustom", (1000.0,), is_total=True, prefix="acme"),
            Row(
                "Operating lease liabilities",
                "OperatingLeaseLiabilityNoncurrent",
                (450.0,),
                prefix="us-gaap",
            ),
            Row(
                "Finance lease liabilities",
                "FinanceLeaseLiabilityNoncurrent",
                (50.0,),
                prefix="us-gaap",
            ),
            Row("Total stockholders' equity", "StockholdersEquity", (2500.0,), prefix="us-gaap"),
        )
    )
    res = debt_from_balance_sheet(stmt, _xbrl_doc({}))

    assert res.total == pytest.approx(1050.0)
    assert res.long_term == pytest.approx(800.0)
    assert res.no_debt_found is False
    assert any("subtotal" in w.lower() for w in res.warnings)
    assert all("OperatingLease" not in ln.concept for ln in res.lines)


def test_embedded_finance_lease_presentation_reconciliation() -> None:
    """Verify finance leases embedded in a non-debt line are added from XBRL."""
    tenk_html = (
        '<ix:nonNumeric name="us-gaap:FinanceLeaseLiabilityNoncurrent'
        'StatementOfFinancialPositionExtensibleList">'
        "us-gaap:OperatingLeaseLiabilityNoncurrent</ix:nonNumeric>"
    )
    pres = finance_lease_presentation(tenk_html)
    assert pres == {"Noncurrent": ["OperatingLeaseLiabilityNoncurrent"]}

    stmt = _stmt(
        (
            Row("Total assets", "Assets", (5000.0,), prefix="us-gaap"),
            Row("Long-term debt", "LongTermDebtNoncurrent", (1000.0,), prefix="us-gaap"),
            Row(
                "Lease liabilities", "OperatingLeaseLiabilityNoncurrent", (600.0,), prefix="us-gaap"
            ),
        )
    )
    facts = _xbrl_doc({"FinanceLeaseLiabilityNoncurrent": [_instant(120.0)]})
    res = debt_from_balance_sheet(stmt, facts, fl_presentation=pres)

    assert res.total == pytest.approx(1120.0)
    assert any(ln.is_finance_lease and ln.value == 120.0 for ln in res.lines)


def test_zero_debt_and_segmented_balance_sheet() -> None:
    """Verify debt-free balance sheets set no_debt_found and segmented axes sum cleanly."""
    debt_free = _stmt(
        (
            Row("Total assets", "Assets", (1000.0,), prefix="us-gaap"),
            Row("Accounts payable", "AccountsPayableCurrent", (100.0,), prefix="us-gaap"),
            Row("Equity", "StockholdersEquity", (900.0,), prefix="us-gaap"),
        )
    )
    empty_res = debt_from_balance_sheet(debt_free, _xbrl_doc({}))
    assert empty_res.total == 0.0
    assert empty_res.no_debt_found is True

    seg_auto = Segment("gm:Axis", "gm:Auto", "Automotive")
    seg_fin = Segment("gm:Axis", "gm:Fin", "Finance")
    segmented = _stmt(
        (
            Row(
                "Long-term debt", "LongTermDebtNoncurrent", (300.0,), (seg_auto,), prefix="us-gaap"
            ),
            Row("Long-term debt", "LongTermDebtNoncurrent", (700.0,), (seg_fin,), prefix="us-gaap"),
        )
    )
    seg_res = debt_from_balance_sheet(segmented, _xbrl_doc({}))
    assert seg_res.total == pytest.approx(1000.0)
    assert len(seg_res.lines) == 2


def test_xbrl_debt_fallback_and_overlap_cross_check() -> None:
    """Verify xbrl_debt_at sums non-overlapping debt and xbrl_overlap flags divergence."""
    as_of = date(2025, 12, 31)
    facts = _xbrl_doc(
        {
            "LongTermDebtCurrent": [_instant(100_000_000.0)],
            "LongTermDebtNoncurrent": [_instant(900_000_000.0)],
            "FinanceLeaseLiabilityNoncurrent": [_instant(50_000_000.0)],
        }
    )
    xbrl_res = xbrl_debt_at(facts, as_of)
    assert xbrl_res.total == pytest.approx(1_050_000_000.0)
    assert xbrl_res.long_term == pytest.approx(900_000_000.0)

    # Statement shows ShortTermBorrowings hosting LongTermDebtCurrent -> overlap explained.
    stmt = _stmt(
        (
            Row("Total assets", "Assets", (5e9,), prefix="us-gaap"),
            Row("Short-term debt", "ShortTermBorrowings", (100_000_000.0,), prefix="us-gaap"),
            Row("Long-term debt", "LongTermDebtNoncurrent", (900_000_000.0,), prefix="us-gaap"),
            Row(
                "Finance lease",
                "FinanceLeaseLiabilityNoncurrent",
                (50_000_000.0,),
                prefix="us-gaap",
            ),
        )
    )
    bs_res = debt_from_balance_sheet(stmt, facts)
    explained, notes = xbrl_overlap(bs_res, xbrl_res)
    assert explained == pytest.approx(100_000_000.0)
    assert any("Short-term debt" in n for n in notes)

    # Large unexplained divergence triggers warning.
    low_stmt = _stmt(
        (
            Row("Total assets", "Assets", (5e9,), prefix="us-gaap"),
            Row("Long-term debt", "LongTermDebtNoncurrent", (500_000_000.0,), prefix="us-gaap"),
        )
    )
    low_bs = debt_from_balance_sheet(low_stmt, _xbrl_doc({}))
    _, div_notes = xbrl_overlap(low_bs, xbrl_res)
    assert any("diverges" in n for n in div_notes)


def test_finance_lease_inside_debt_line_not_double_counted_and_noncurrent_label() -> None:
    """Verify finance leases already inside debt are skipped and non-current labels stay LT."""
    tenk_html = (
        '<ix:nonNumeric name="us-gaap:FinanceLeaseLiabilityNoncurrent'
        'StatementOfFinancialPositionExtensibleList">'
        "us-gaap:LongTermDebtNoncurrent</ix:nonNumeric>"
    )
    pres = finance_lease_presentation(tenk_html)
    stmt = _stmt(
        (
            Row("Total assets", "Assets", (5000.0,), prefix="us-gaap"),
            Row("Non-current debt", "LongTermDebtNoncurrent", (1000.0,), prefix="us-gaap"),
        )
    )
    facts = _xbrl_doc({"FinanceLeaseLiabilityNoncurrent": [_instant(120.0)]})
    res = debt_from_balance_sheet(stmt, facts, fl_presentation=pres)

    assert res.total == pytest.approx(1000.0)
    assert res.long_term == pytest.approx(1000.0)
    assert not any(ln.is_finance_lease for ln in res.lines)

    # Carry-forward finance lease in XBRL fallback when latest lease fact is from prior quarter.
    carry_facts = _xbrl_doc(
        {
            "LongTermDebtNoncurrent": [_instant(1000.0, end="2025-12-31")],
            "FinanceLeaseLiabilityNoncurrent": [_instant(80.0, end="2025-09-30")],
        }
    )
    xbrl_carry = xbrl_debt_at(carry_facts, date(2025, 12, 31), carry_finance_leases=True)
    assert xbrl_carry.total == pytest.approx(1080.0)
    assert any(ln.is_finance_lease and ln.value == 80.0 for ln in xbrl_carry.lines)
