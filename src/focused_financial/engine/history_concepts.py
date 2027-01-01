"""US-GAAP concept taxonomies and stock-split detection for financial history."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from focused_financial.engine.cashflow_models import CFO_CONCEPTS, SBC_CONCEPTS
from focused_financial.engine.util import parse_date
from focused_financial.engine.xbrl import CompanyFacts, Fact

SPLIT_RATIO_TOL: float = 0.03  # 3% tolerance around canonical split ratios for share rounding.
SPLIT_MERGE_DAYS: int = 400  # Merge duplicate restatement detections of the same split (~13m).

# Income-statement flow concepts in priority order (most canonical US-GAAP tag first).
REVENUE_CONCEPTS: tuple[str, ...] = (
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueGoodsNet",
    "SalesRevenueServicesNet",
    "RevenuesNetOfInterestExpense",
)
GROSS_PROFIT_CONCEPTS: tuple[str, ...] = ("GrossProfit",)
OPERATING_INCOME_CONCEPTS: tuple[str, ...] = ("OperatingIncomeLoss",)
PRETAX_INCOME_CONCEPTS: tuple[str, ...] = (
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxes"
    "MinorityInterestAndIncomeLossFromEquityMethodInvestments",
)
INCOME_TAX_CONCEPTS: tuple[str, ...] = ("IncomeTaxExpenseBenefit",)
NET_INCOME_CONCEPTS: tuple[str, ...] = (
    "NetIncomeLoss",
    "NetIncomeLossAvailableToCommonStockholdersBasic",
    "ProfitLoss",
)
EPS_DILUTED_CONCEPTS: tuple[str, ...] = (
    "EarningsPerShareDiluted",
    "EarningsPerShareBasicAndDiluted",
    "EarningsPerShareBasic",
)
DILUTED_SHARES_CONCEPTS: tuple[str, ...] = (
    "WeightedAverageNumberOfDilutedSharesOutstanding",
    "WeightedAverageNumberOfShareOutstandingBasicAndDiluted",
    "WeightedAverageNumberOfSharesOutstandingBasic",
)
SPLIT_SHARE_CONCEPTS: tuple[str, ...] = (
    "WeightedAverageNumberOfDilutedSharesOutstanding",
    "WeightedAverageNumberOfSharesOutstandingBasic",
)
# Cash interest paid serves as fallback when filers report only net interest income/expense.
INTEREST_EXPENSE_CONCEPTS: tuple[str, ...] = (
    "InterestExpense",
    "InterestExpenseNonoperating",
    "InterestExpenseDebt",
    "InterestAndDebtExpense",
    "InterestPaidNet",
    "InterestPaid",
)
DEPRECIATION_CONCEPTS: tuple[str, ...] = (
    "DepreciationDepletionAndAmortization",
    "DepreciationAndAmortization",
    "DepreciationAmortizationAndAccretionNet",
    "Depreciation",
)
DIVIDENDS_CONCEPTS: tuple[str, ...] = (
    "PaymentsOfDividendsCommonStock",
    "PaymentsOfDividends",
    "PaymentsOfOrdinaryDividends",
)
DPS_CONCEPTS: tuple[str, ...] = (
    "CommonStockDividendsPerShareDeclared",
    "CommonStockDividendsPerShareCashPaid",
)
BUYBACKS_CONCEPTS: tuple[str, ...] = (
    "PaymentsForRepurchaseOfCommonStock",
    "PaymentsForRepurchaseOfEquity",
)

# Balance-sheet instant concepts for annual history and Big Five / red-flag ratios.
CASH_CONCEPTS: tuple[str, ...] = (
    "CashAndCashEquivalentsAtCarryingValue",
    "Cash",
    "CashAndDueFromBanks",
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
)
ASSETS_CONCEPTS: tuple[str, ...] = ("Assets",)
CURRENT_ASSETS_CONCEPTS: tuple[str, ...] = ("AssetsCurrent",)
CURRENT_LIABILITIES_CONCEPTS: tuple[str, ...] = ("LiabilitiesCurrent",)
EQUITY_CONCEPTS: tuple[str, ...] = (
    "StockholdersEquity",
    "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
)
GOODWILL_CONCEPTS: tuple[str, ...] = ("Goodwill",)
RECEIVABLES_CONCEPTS: tuple[str, ...] = (
    "AccountsReceivableNetCurrent",
    "ReceivablesNetCurrent",
)
INVENTORY_CONCEPTS: tuple[str, ...] = ("InventoryNet",)
COVER_SHARES_CONCEPTS: tuple[str, ...] = ("EntityCommonStockSharesOutstanding",)

# Canonical forward/reverse stock-split multipliers checked during restatement detection.
SPLIT_RATIOS: tuple[float, ...] = (
    1.5,
    2.0,
    2.5,
    3.0,
    4.0,
    5.0,
    6.0,
    7.0,
    8.0,
    10.0,
    12.0,
    15.0,
    20.0,
    25.0,
    30.0,
    40.0,
    50.0,
    100.0,
)


def _match_split_ratio(ratio: float) -> float | None:
    """Return canonical forward (>1) or reverse (<1) split factor, or None."""
    for factor in SPLIT_RATIOS:
        if abs(ratio / factor - 1.0) <= SPLIT_RATIO_TOL:
            return float(factor)
        if abs(ratio * factor - 1.0) <= SPLIT_RATIO_TOL:
            return 1.0 / float(factor)
    return None


def _detect_concept_splits(raw: Sequence[Fact]) -> list[tuple[str, float]]:
    """Find (first_restated_filed, factor) jumps across repeated filings of one period."""
    by_period: dict[tuple[date, date], list[Fact]] = {}
    for fact in raw:
        if fact.start is not None and fact.value > 0:
            by_period.setdefault((fact.start, fact.end), []).append(fact)
    found: list[tuple[str, float]] = []
    for reports in by_period.values():
        reports.sort(key=lambda f: f.filed)
        anchor = reports[0]
        for later in reports[1:]:
            factor = _match_split_ratio(later.value / anchor.value)
            if factor is not None:
                found.append((later.filed, factor))
                anchor = later
    return found


def detect_splits(facts: CompanyFacts) -> list[tuple[str, float]]:
    """Detect forward and reverse stock splits as (first_restated_filed, factor) pairs."""
    found: list[tuple[str, float]] = []
    for concept in SPLIT_SHARE_CONCEPTS:
        found = _detect_concept_splits(facts.raw_facts([concept], unit="shares"))
        if found:
            break
    merged: list[tuple[str, float]] = []
    for filed, factor in sorted(found):
        if merged and merged[-1][1] == factor:
            prev_dt, cur_dt = parse_date(merged[-1][0]), parse_date(filed)
            if prev_dt and cur_dt and abs((cur_dt - prev_dt).days) <= SPLIT_MERGE_DAYS:
                continue
        merged.append((filed, factor))
    return merged


def split_factor(splits: Sequence[tuple[str, float]], filed: str) -> float:
    """Compute cumulative split multiplier for a figure filed before later restatements."""
    factor = 1.0
    for first_restated, ratio in splits:
        if filed < first_restated:
            factor *= ratio
    return factor


ANNUAL_FLOW_SPEC: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("revenue", REVENUE_CONCEPTS, "USD"),
    ("gross_profit", GROSS_PROFIT_CONCEPTS, "USD"),
    ("operating_income", OPERATING_INCOME_CONCEPTS, "USD"),
    ("pretax_income", PRETAX_INCOME_CONCEPTS, "USD"),
    ("income_tax", INCOME_TAX_CONCEPTS, "USD"),
    ("net_income", NET_INCOME_CONCEPTS, "USD"),
    ("eps_diluted", EPS_DILUTED_CONCEPTS, "USD/shares"),
    ("diluted_shares", DILUTED_SHARES_CONCEPTS, "shares"),
    ("interest_expense", INTEREST_EXPENSE_CONCEPTS, "USD"),
    ("operating_cashflow", CFO_CONCEPTS, "USD"),
    ("sbc", SBC_CONCEPTS, "USD"),
    ("depreciation", DEPRECIATION_CONCEPTS, "USD"),
    ("dividends_paid", DIVIDENDS_CONCEPTS, "USD"),
    ("buybacks", BUYBACKS_CONCEPTS, "USD"),
    ("dps", DPS_CONCEPTS, "USD/shares"),
)

ANNUAL_INSTANT_SPEC: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("cash", CASH_CONCEPTS),
    ("total_assets", ASSETS_CONCEPTS),
    ("current_assets", CURRENT_ASSETS_CONCEPTS),
    ("current_liabilities", CURRENT_LIABILITIES_CONCEPTS),
    ("equity", EQUITY_CONCEPTS),
    ("goodwill", GOODWILL_CONCEPTS),
    ("receivables", RECEIVABLES_CONCEPTS),
    ("inventory", INVENTORY_CONCEPTS),
)

TTM_METRICS_SPEC: tuple[tuple[str, tuple[str, ...], str, bool], ...] = (
    ("revenue", REVENUE_CONCEPTS, "USD", False),
    ("operating_income", OPERATING_INCOME_CONCEPTS, "USD", False),
    ("interest_expense", INTEREST_EXPENSE_CONCEPTS, "USD", False),
    ("net_income", NET_INCOME_CONCEPTS, "USD", False),
    ("eps_diluted", EPS_DILUTED_CONCEPTS, "USD/shares", False),
    ("sbc", SBC_CONCEPTS, "USD", True),
    ("dividends_paid", DIVIDENDS_CONCEPTS, "USD", False),
)
