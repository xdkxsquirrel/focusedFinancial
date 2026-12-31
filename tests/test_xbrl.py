"""Unit tests for SEC XBRL CompanyFacts accessor and TTM window builder."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from focused_financial.engine.xbrl import CompanyFacts


def _fact(
    val: float,
    end: str,
    filed: str,
    form: str = "10-K",
    start: str | None = None,
) -> dict[str, Any]:
    """Build a raw SEC companyfacts fact dictionary for fixtures."""
    item: dict[str, Any] = {
        "val": val,
        "end": end,
        "filed": filed,
        "form": form,
        "fp": "FY" if form.startswith("10-K") else "Q2",
        "fy": int(end[:4]),
        "accn": f"acc-{filed}",
    }
    if start is not None:
        item["start"] = start
    return item


def _make_doc(
    us_gaap: dict[str, Any] | None = None,
    dei: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Wrap us-gaap and dei concept maps into a companyfacts document."""
    return {
        "cik": 320193,
        "entityName": "Example Corp",
        "facts": {
            "us-gaap": us_gaap or {},
            "dei": dei or {},
        },
    }


def test_restatement_precedence_and_non_periodic_filtering() -> None:
    """Verify newer filed restatements win and 8-K/S-1 forms are excluded."""
    doc = _make_doc(
        us_gaap={
            "Revenues": {
                "units": {
                    "USD": [
                        _fact(100.0, "2024-12-31", "2025-02-15", "10-K", "2024-01-01"),
                        _fact(105.0, "2024-12-31", "2026-02-14", "10-K", "2024-01-01"),
                        _fact(999.0, "2024-12-31", "2026-03-01", "8-K", "2024-01-01"),
                    ]
                }
            }
        }
    )
    cf = CompanyFacts(doc)
    assert cf.cik == 320193
    assert cf.name == "Example Corp"

    annual = cf.annual(["Revenues"])
    assert list(annual) == [date(2024, 12, 31)]
    assert annual[date(2024, 12, 31)].value == 105.0
    assert len(cf.raw_facts(["Revenues"])) == 2
    assert len(cf.facts(["Revenues"])) == 1


def test_ttm_fy_plus_ytd_minus_prior_ytd_and_10k_fallback() -> None:
    """Verify TTM computes FY + YTD - prior YTD when 10-Q is newer and FY when 10-K is newest."""
    doc = _make_doc(
        us_gaap={
            "OperatingCashFlow": {
                "units": {
                    "USD": [
                        _fact(1000.0, "2025-12-31", "2026-02-20", "10-K", "2025-01-01"),
                        _fact(420.0, "2025-06-30", "2025-08-05", "10-Q", "2025-01-01"),
                        _fact(430.0, "2025-06-30", "2026-08-04", "10-Q", "2025-01-01"),
                        _fact(530.0, "2026-06-30", "2026-08-04", "10-Q", "2026-01-01"),
                    ]
                }
            },
            "AnnualOnlyMetric": {
                "units": {
                    "USD": [
                        _fact(500.0, "2025-12-31", "2026-02-20", "10-K", "2025-01-01"),
                    ]
                }
            },
        }
    )
    cf = CompanyFacts(doc)

    ttm = cf.ttm(["OperatingCashFlow"])
    assert ttm is not None
    # Uses restated prior YTD (430), not original 420: 1000 + 530 - 430 = 1100.
    assert ttm.value == pytest.approx(1100.0)
    assert ttm.method == "FY + YTD - prior YTD"
    assert ttm.window.is_fy_only is False
    assert ttm.window.ytd_months == 6
    assert "2026-06-30" in ttm.window.describe()

    fy_only = cf.ttm(["AnnualOnlyMetric"])
    assert fy_only is not None
    assert fy_only.value == pytest.approx(500.0)
    assert fy_only.method == "FY"
    assert fy_only.window.is_fy_only is True


def test_ttm_missing_prior_ytd_conservative_vs_incomplete() -> None:
    """Verify missing prior YTD yields incomplete by default and FY + YTD when conservative."""
    doc = _make_doc(
        us_gaap={
            "Capex": {
                "units": {
                    "USD": [
                        _fact(200.0, "2025-12-31", "2026-02-20", "10-K", "2025-01-01"),
                        _fact(60.0, "2026-03-31", "2026-05-01", "10-Q", "2026-01-01"),
                    ]
                }
            }
        }
    )
    cf = CompanyFacts(doc)

    normal = cf.ttm(["Capex"])
    assert normal is not None
    assert normal.value is None
    assert normal.method == "incomplete"

    conservative = cf.ttm(["Capex"], conservative=True)
    assert conservative is not None
    assert conservative.value == pytest.approx(260.0)
    assert "prior YTD missing" in conservative.method


def test_multi_concept_priority_and_dei_instant_tolerance() -> None:
    """Verify concept priority order, DEI fallback, and instant date-tolerance matching."""
    doc = _make_doc(
        us_gaap={
            "NewRev": {
                "units": {"USD": [_fact(300.0, "2025-12-31", "2026-02-15", "10-K", "2025-01-01")]}
            },
            "OldRev": {
                "units": {
                    "USD": [
                        _fact(290.0, "2025-12-31", "2026-02-15", "10-K", "2025-01-01"),
                        _fact(250.0, "2024-12-31", "2025-02-15", "10-K", "2024-01-01"),
                    ]
                }
            },
            "LongTermDebt": {
                "units": {
                    "USD": [
                        _fact(1200.0, "2025-12-28", "2026-02-15", "10-K"),
                        _fact(1250.0, "2025-12-28", "2026-05-01", "10-Q"),
                    ]
                }
            },
        },
        dei={
            "EntityCommonStockSharesOutstanding": {
                "units": {"shares": [_fact(15_000_000.0, "2026-02-01", "2026-02-15", "10-K")]}
            }
        },
    )
    cf = CompanyFacts(doc)

    # NewRev wins for 2025; OldRev backfills 2024.
    rev = cf.annual(["NewRev", "OldRev"])
    assert rev[date(2025, 12, 31)].value == 300.0
    assert rev[date(2024, 12, 31)].value == 250.0

    # Instant tolerance matches 2025-12-28 against 2025-12-31 and picks latest filed (1250).
    debt = cf.instant_at(["LongTermDebt"], date(2025, 12, 31), tol_days=5)
    assert debt is not None
    assert debt.value == 1250.0
    assert cf.instant_at(["LongTermDebt"], date(2025, 12, 31), tol_days=1) is None

    # DEI namespace resolves shares automatically.
    shares = cf.latest_instant(["EntityCommonStockSharesOutstanding"], unit="shares")
    assert shares is not None
    assert shares.value == 15_000_000.0
    assert cf.ttm(["MissingConcept"]) is None
    assert cf.fiscal_year_label(date(2026, 1, 3)) == 2025
