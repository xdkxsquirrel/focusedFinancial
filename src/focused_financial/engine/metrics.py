"""Big Five growth table, annual ROIC series, and Section 14 research prompts API."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from focused_financial.engine.config import (
    DEFAULT_OPERATING_TAX_RATE,
    TOWN_MIN_GROWTH,
    TOWN_MIN_ROIC,
)
from focused_financial.engine.metrics_prompts import research_prompts
from focused_financial.engine.util import cagr, fmt_money, is_number, safe_div

GROWTH_METRICS: tuple[tuple[str, str], ...] = (
    ("revenue", "Sales"),
    ("eps_diluted", "EPS (diluted)"),
    ("equity", "Equity (book value)"),
    ("bvps", "Book value per share"),
    ("free_cashflow", "Free cash flow"),
    ("operating_cashflow", "Operating cash flow"),
)
SPANS: tuple[int, ...] = (10, 5, 3, 1)  # Section 7.1 Big Five CAGR horizons (years).
MAX_EFFECTIVE_TAX_RATE: float = 0.50  # Clamp extreme effective tax distortions to fallback 25%.


def _fmt_metric(key: str, val: float | None) -> str:
    """Format a growth-table endpoint as per-share currency or compact USD."""
    if key in {"eps_diluted", "bvps"}:
        return f"${float(val):,.2f}" if is_number(val) else "n/a"
    return fmt_money(val)


def _equity_value(row: Mapping[str, Any]) -> float | None:
    """Read book equity from an annual row (supporting 'equity' and 'total_equity')."""
    val = row.get("equity")
    if not is_number(val):
        val = row.get("total_equity")
    return float(val) if is_number(val) else None


def growth_table(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Compute Big Five 10/5/3/1-year CAGR table against Town's 10% benchmark."""
    if not rows:
        return []
    by_year = {int(r["fiscal_year"]): r for r in rows}
    latest = int(rows[0]["fiscal_year"])
    out: list[dict[str, Any]] = []
    for key, label in GROWTH_METRICS:
        cells: list[dict[str, Any]] = []
        for span in SPANS:
            start, end = by_year.get(latest - span), by_year.get(latest)
            if start is None or end is None:
                cells.append(
                    {"years": span, "value": None, "note": "insufficient history", "meets": None}
                )
                continue
            val, note = cagr(start.get(key), end.get(key), span)
            if note and note.startswith("n/m"):
                note = (
                    f"n/m: {_fmt_metric(key, start.get(key))} -> {_fmt_metric(key, end.get(key))}"
                )
            meets = None if val is None else val >= TOWN_MIN_GROWTH
            cells.append({"years": span, "value": val, "note": note, "meets": meets})
        out.append({"key": key, "label": label, "cells": cells})
    return out


def _invested_capital(row: Mapping[str, Any]) -> float | None:
    """Compute invested capital = total_debt + equity - cash."""
    eq = _equity_value(row)
    if eq is None:
        return None
    debt = float(row["total_debt"]) if is_number(row.get("total_debt")) else 0.0
    cash = float(row["cash"]) if is_number(row.get("cash")) else 0.0
    return debt + eq - cash


def _roic_entry(row: Mapping[str, Any], prev_row: Mapping[str, Any] | None) -> dict[str, Any]:
    """Compute one year's ROIC dict from EBIT, bounded tax rate, and average capital."""
    fy = int(row["fiscal_year"])
    ebit = row.get("ebit")
    if not is_number(ebit):
        return {"fiscal_year": fy, "roic": None, "note": "operating income not reported"}
    pretax = row.get("pretax_income")
    rate = safe_div(row.get("income_tax"), pretax)
    if (
        rate is None
        or not (0.0 <= rate <= MAX_EFFECTIVE_TAX_RATE)
        or not (is_number(pretax) and float(pretax) > 0)
    ):
        rate = DEFAULT_OPERATING_TAX_RATE
    nopat = float(ebit) * (1.0 - rate)
    cur = _invested_capital(row)
    prev = _invested_capital(prev_row) if prev_row is not None else None
    base = (cur + prev) / 2.0 if cur is not None and prev is not None else cur
    if base is None or base <= 0.0:
        return {
            "fiscal_year": fy,
            "roic": None,
            "nopat": nopat,
            "invested_capital": cur,
            "note": "n/m (invested capital <= 0)",
        }
    roic = nopat / base
    note = "average invested capital" if prev is not None else "closing invested capital"
    return {
        "fiscal_year": fy,
        "roic": roic,
        "nopat": nopat,
        "invested_capital": cur,
        "tax_rate": rate,
        "meets": roic >= TOWN_MIN_ROIC,
        "note": note,
    }


def roic_series(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Compute annual ROIC = NOPAT / average invested capital (newest-first)."""
    return [
        _roic_entry(row, rows[idx + 1] if idx + 1 < len(rows) else None)
        for idx, row in enumerate(rows)
    ]


__all__ = ["GROWTH_METRICS", "SPANS", "growth_table", "research_prompts", "roic_series"]
