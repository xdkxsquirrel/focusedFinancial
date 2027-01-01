"""Unit tests for stock-split detection, annual financial history, and TTM summary items."""

from __future__ import annotations

from typing import Any

import pytest

from focused_financial.engine.history import annual_history, detect_splits, ttm_items
from focused_financial.engine.xbrl import CompanyFacts


def _flow(
    val: float,
    start: str,
    end: str,
    filed: str,
    form: str = "10-K",
) -> dict[str, Any]:
    """Build one duration XBRL fact dict."""
    return {"val": val, "start": start, "end": end, "filed": filed, "form": form}


def _inst(val: float, end: str, filed: str, form: str = "10-K") -> dict[str, Any]:
    """Build one instant XBRL fact dict."""
    return {"val": val, "end": end, "filed": filed, "form": form}


def _doc(
    us_gaap: dict[str, dict[str, list[dict[str, Any]]]],
    dei: dict[str, dict[str, list[dict[str, Any]]]] | None = None,
) -> CompanyFacts:
    """Build a CompanyFacts fixture supporting us-gaap and optional dei facts."""
    root: dict[str, Any] = {
        "us-gaap": {k: {"units": units} for k, units in us_gaap.items()},
    }
    if dei:
        root["dei"] = {k: {"units": units} for k, units in dei.items()}
    return CompanyFacts({"cik": 100, "entityName": "Split Co", "facts": root})


def test_detect_splits_forward_25_for_1_2_for_1_and_reverse() -> None:
    """Verify detect_splits identifies 25:1, 2:1 forward splits and 1:10 reverse splits."""
    facts_25 = _doc(
        {
            "WeightedAverageNumberOfDilutedSharesOutstanding": {
                "shares": [
                    _flow(10_000_000.0, "2023-01-01", "2023-12-31", "2024-02-15"),
                    _flow(250_000_000.0, "2023-01-01", "2023-12-31", "2025-02-15"),
                ]
            }
        }
    )
    assert detect_splits(facts_25) == [("2025-02-15", 25.0)]

    facts_2 = _doc(
        {
            "WeightedAverageNumberOfDilutedSharesOutstanding": {
                "shares": [
                    _flow(100_000_000.0, "2022-01-01", "2022-12-31", "2023-02-10"),
                    _flow(200_000_000.0, "2022-01-01", "2022-12-31", "2024-02-10"),
                    # Duplicate detection from another period on the same split is merged.
                    _flow(100_000_000.0, "2021-01-01", "2021-12-31", "2023-02-10"),
                    _flow(200_000_000.0, "2021-01-01", "2021-12-31", "2024-02-10"),
                ]
            }
        }
    )
    assert detect_splits(facts_2) == [("2024-02-10", 2.0)]

    facts_rev = _doc(
        {
            "WeightedAverageNumberOfDilutedSharesOutstanding": {
                "shares": [
                    _flow(500_000_000.0, "2023-01-01", "2023-12-31", "2024-02-20"),
                    _flow(50_000_000.0, "2023-01-01", "2023-12-31", "2025-02-20"),
                ]
            }
        }
    )
    rev_splits = detect_splits(facts_rev)
    assert len(rev_splits) == 1
    assert rev_splits[0][0] == "2025-02-20"
    assert rev_splits[0][1] == pytest.approx(0.1)


def test_annual_history_adjusts_pre_split_metrics_and_computes_roe_and_bvps() -> None:
    """Verify newest-first annual_history adjusts pre-split shares/EPS/BVPS and computes ROE."""
    facts = _doc(
        {
            "Revenues": {
                "USD": [
                    _flow(1000.0, "2023-01-01", "2023-12-31", "2024-02-15"),
                    _flow(1200.0, "2024-01-01", "2024-12-31", "2025-02-15"),
                ]
            },
            "GrossProfit": {
                "USD": [
                    _flow(600.0, "2023-01-01", "2023-12-31", "2024-02-15"),
                    _flow(750.0, "2024-01-01", "2024-12-31", "2025-02-15"),
                ]
            },
            "OperatingIncomeLoss": {
                "USD": [
                    _flow(300.0, "2023-01-01", "2023-12-31", "2024-02-15"),
                    _flow(400.0, "2024-01-01", "2024-12-31", "2025-02-15"),
                ]
            },
            "NetIncomeLoss": {
                "USD": [
                    _flow(200.0, "2023-01-01", "2023-12-31", "2024-02-15"),
                    _flow(300.0, "2024-01-01", "2024-12-31", "2025-02-15"),
                ]
            },
            "InterestExpense": {
                "USD": [
                    _flow(20.0, "2023-01-01", "2023-12-31", "2024-02-15"),
                    _flow(25.0, "2024-01-01", "2024-12-31", "2025-02-15"),
                ]
            },
            "NetCashProvidedByUsedInOperatingActivities": {
                "USD": [
                    _flow(260.0, "2023-01-01", "2023-12-31", "2024-02-15"),
                    _flow(350.0, "2024-01-01", "2024-12-31", "2025-02-15"),
                ]
            },
            "PaymentsToAcquirePropertyPlantAndEquipment": {
                "USD": [
                    _flow(60.0, "2023-01-01", "2023-12-31", "2024-02-15"),
                    _flow(50.0, "2024-01-01", "2024-12-31", "2025-02-15"),
                ]
            },
            "ShareBasedCompensation": {
                "USD": [
                    _flow(15.0, "2023-01-01", "2023-12-31", "2024-02-15"),
                    _flow(20.0, "2024-01-01", "2024-12-31", "2025-02-15"),
                ]
            },
            "PaymentsOfDividendsCommonStock": {
                "USD": [
                    _flow(40.0, "2023-01-01", "2023-12-31", "2024-02-15"),
                    _flow(50.0, "2024-01-01", "2024-12-31", "2025-02-15"),
                ]
            },
            # 2-for-1 split detected on 2025-02-15; 2023 un-restated EPS & shares are adjusted.
            "WeightedAverageNumberOfDilutedSharesOutstanding": {
                "shares": [
                    _flow(50.0, "2022-01-01", "2022-12-31", "2023-02-15"),
                    _flow(100.0, "2022-01-01", "2022-12-31", "2025-02-15"),
                    _flow(50.0, "2023-01-01", "2023-12-31", "2024-02-15"),
                    _flow(100.0, "2024-01-01", "2024-12-31", "2025-02-15"),
                ]
            },
            "EarningsPerShareDiluted": {
                "USD/shares": [
                    _flow(4.0, "2023-01-01", "2023-12-31", "2024-02-15"),
                    _flow(3.0, "2024-01-01", "2024-12-31", "2025-02-15"),
                ]
            },
            "Assets": {
                "USD": [
                    _inst(2000.0, "2023-12-31", "2024-02-15"),
                    _inst(2500.0, "2024-12-31", "2025-02-15"),
                ]
            },
            "AssetsCurrent": {
                "USD": [
                    _inst(700.0, "2023-12-31", "2024-02-15"),
                    _inst(900.0, "2024-12-31", "2025-02-15"),
                ]
            },
            "LiabilitiesCurrent": {
                "USD": [
                    _inst(300.0, "2023-12-31", "2024-02-15"),
                    _inst(350.0, "2024-12-31", "2025-02-15"),
                ]
            },
            "CashAndCashEquivalentsAtCarryingValue": {
                "USD": [
                    _inst(400.0, "2023-12-31", "2024-02-15"),
                    _inst(500.0, "2024-12-31", "2025-02-15"),
                ]
            },
            "AccountsReceivableNetCurrent": {
                "USD": [
                    _inst(150.0, "2023-12-31", "2024-02-15"),
                    _inst(180.0, "2024-12-31", "2025-02-15"),
                ]
            },
            "InventoryNet": {
                "USD": [
                    _inst(100.0, "2023-12-31", "2024-02-15"),
                    _inst(110.0, "2024-12-31", "2025-02-15"),
                ]
            },
            "Goodwill": {
                "USD": [
                    _inst(250.0, "2023-12-31", "2024-02-15"),
                    _inst(250.0, "2024-12-31", "2025-02-15"),
                ]
            },
            "LongTermDebtNoncurrent": {
                "USD": [
                    _inst(500.0, "2023-12-31", "2024-02-15"),
                    _inst(450.0, "2024-12-31", "2025-02-15"),
                ]
            },
            "StockholdersEquity": {
                "USD": [
                    _inst(1000.0, "2023-12-31", "2024-02-15"),
                    _inst(1500.0, "2024-12-31", "2025-02-15"),
                ]
            },
        }
    )

    rows = annual_history(facts)
    assert [r["fiscal_year"] for r in rows] == [2024, 2023]
    y24, y23 = rows[0], rows[1]

    # 2024 post-split figures unchanged
    assert y24["ebit"] == pytest.approx(400.0)
    assert y24["free_cashflow"] == pytest.approx(300.0)
    assert y24["diluted_shares"] == pytest.approx(100.0)
    assert y24["eps_diluted"] == pytest.approx(3.0)
    assert y24["bvps"] == pytest.approx(15.0)
    assert y24["roe"] == pytest.approx(0.2)
    assert y24["current_assets"] == pytest.approx(900.0)
    assert y24["current_liabilities"] == pytest.approx(350.0)
    assert y24["long_term_debt"] == pytest.approx(450.0)

    # 2023 pre-split figures adjusted by 2-for-1 factor
    assert y23["diluted_shares"] == pytest.approx(100.0)
    assert y23["eps_diluted"] == pytest.approx(2.0)
    assert y23["bvps"] == pytest.approx(10.0)
    assert y23["roe"] == pytest.approx(0.2)
    assert y23["free_cashflow"] == pytest.approx(200.0)


def test_ttm_items_extracts_rolled_metrics_shares_and_dei_cover_shares() -> None:
    """Verify ttm_items extracts TTM flows, YTD momentum, latest quarter shares, and DEI cover."""
    facts = _doc(
        {
            "NetCashProvidedByUsedInOperatingActivities": {
                "USD": [
                    _flow(1000.0, "2025-01-01", "2025-12-31", "2026-02-15", "10-K"),
                    _flow(600.0, "2026-01-01", "2026-06-30", "2026-08-01", "10-Q"),
                    _flow(500.0, "2025-01-01", "2025-06-30", "2026-08-01", "10-Q"),
                ]
            },
            "Revenues": {
                "USD": [
                    _flow(4000.0, "2025-01-01", "2025-12-31", "2026-02-15", "10-K"),
                    _flow(2200.0, "2026-01-01", "2026-06-30", "2026-08-01", "10-Q"),
                    _flow(1900.0, "2025-01-01", "2025-06-30", "2026-08-01", "10-Q"),
                ]
            },
            "OperatingIncomeLoss": {
                "USD": [
                    _flow(800.0, "2025-01-01", "2025-12-31", "2026-02-15", "10-K"),
                    _flow(450.0, "2026-01-01", "2026-06-30", "2026-08-01", "10-Q"),
                    _flow(380.0, "2025-01-01", "2025-06-30", "2026-08-01", "10-Q"),
                ]
            },
            "InterestExpense": {
                "USD": [
                    _flow(40.0, "2025-01-01", "2025-12-31", "2026-02-15", "10-K"),
                    _flow(20.0, "2026-01-01", "2026-06-30", "2026-08-01", "10-Q"),
                    _flow(18.0, "2025-01-01", "2025-06-30", "2026-08-01", "10-Q"),
                ]
            },
            "NetIncomeLoss": {
                "USD": [
                    _flow(600.0, "2025-01-01", "2025-12-31", "2026-02-15", "10-K"),
                    _flow(350.0, "2026-01-01", "2026-06-30", "2026-08-01", "10-Q"),
                    _flow(300.0, "2025-01-01", "2025-06-30", "2026-08-01", "10-Q"),
                ]
            },
            "EarningsPerShareDiluted": {
                "USD/shares": [
                    _flow(6.0, "2025-01-01", "2025-12-31", "2026-02-15", "10-K"),
                    _flow(3.5, "2026-01-01", "2026-06-30", "2026-08-01", "10-Q"),
                    _flow(3.0, "2025-01-01", "2025-06-30", "2026-08-01", "10-Q"),
                ]
            },
            "ShareBasedCompensation": {
                "USD": [
                    _flow(100.0, "2025-01-01", "2025-12-31", "2026-02-15", "10-K"),
                    _flow(55.0, "2026-01-01", "2026-06-30", "2026-08-01", "10-Q"),
                    _flow(45.0, "2025-01-01", "2025-06-30", "2026-08-01", "10-Q"),
                ]
            },
            "PaymentsOfDividendsCommonStock": {
                "USD": [
                    _flow(120.0, "2025-01-01", "2025-12-31", "2026-02-15", "10-K"),
                    _flow(65.0, "2026-01-01", "2026-06-30", "2026-08-01", "10-Q"),
                    _flow(60.0, "2025-01-01", "2025-06-30", "2026-08-01", "10-Q"),
                ]
            },
            "WeightedAverageNumberOfDilutedSharesOutstanding": {
                "shares": [
                    _flow(102.0, "2026-01-01", "2026-06-30", "2026-08-01", "10-Q"),
                    _flow(99.0, "2026-04-01", "2026-06-30", "2026-08-01", "10-Q"),
                ]
            },
        },
        dei={
            "EntityCommonStockSharesOutstanding": {
                "shares": [_inst(98.5, "2026-07-25", "2026-08-01", "10-Q")]
            }
        },
    )

    items = ttm_items(facts)
    assert items["revenue"] == pytest.approx(4300.0)
    assert items["revenue_ytd"] == pytest.approx(2200.0)
    assert items["revenue_prior_ytd"] == pytest.approx(1900.0)
    assert items["operating_income"] == pytest.approx(870.0)
    assert items["interest_expense"] == pytest.approx(42.0)
    assert items["net_income"] == pytest.approx(650.0)
    assert items["eps_diluted"] == pytest.approx(6.5)
    assert items["sbc"] == pytest.approx(110.0)
    assert items["dividends_paid"] == pytest.approx(125.0)
    # Latest 3-month quarter (99) beats 6-month YTD (102) ending on the same date.
    assert items["diluted_shares"] == pytest.approx(99.0)
    assert items["cover_shares"] == pytest.approx(98.5)
    assert items["cover_shares_date"] == "2026-07-25"
