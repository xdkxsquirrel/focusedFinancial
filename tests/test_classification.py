"""Unit tests for company scope classification, SIC sector map, and commodity detector."""

from __future__ import annotations

from focused_financial.engine.classification import (
    classify,
    commodity_exposure,
    sector_from_sic,
    text_flags,
)
from focused_financial.engine.models import CompanyKind


def test_ordinary_software_and_missing_sic() -> None:
    """Verify ordinary companies and malformed/blank SIC codes classify cleanly."""
    msft = classify("7372", "SERVICES-PREPACKAGED SOFTWARE")
    assert msft.kind is CompanyKind.ORDINARY
    assert msft.sector == "Information Technology"
    assert msft.commodity is None

    unknown = classify("", "")
    assert unknown.kind is CompanyKind.ORDINARY
    assert unknown.sector is None
    assert unknown.commodity is None
    assert sector_from_sic("abc") is None


def test_reit_equity_vs_mortgage_disambiguation() -> None:
    """Verify equity REITs vs. mortgage REITs split cleanly on 10-K text flags."""
    equity_text = "We have elected to be taxed as a real estate investment trust for federal taxes."
    equity = classify("6798", "REAL ESTATE INVESTMENT TRUSTS", text_flags(equity_text))
    assert equity.kind is CompanyKind.REIT
    assert equity.sector == "Real Estate"

    mortgage_text = (
        "We elected to be treated as a REIT and operate as a mortgage REIT investing "
        "primarily in residential mortgage-backed securities."
    )
    mreit = classify("6798", "REAL ESTATE INVESTMENT TRUSTS", text_flags(mortgage_text))
    assert mreit.kind is CompanyKind.REIT_MORTGAGE


def test_bank_insurer_and_other_financial_classification() -> None:
    """Verify banks, bank holding companies, insurers, and other financials classify accurately."""
    bank = classify("6021", "NATIONAL COMMERCIAL BANKS")
    assert bank.kind is CompanyKind.BANK
    assert bank.sector == "Financials"

    bhc_flags = text_flags("The Company operates as a bank holding company under federal law.")
    bhc = classify("6199", "FINANCE SERVICES", bhc_flags)
    assert bhc.kind is CompanyKind.BANK

    insurer = classify("6331", "FIRE, MARINE & CASUALTY INSURANCE")
    assert insurer.kind is CompanyKind.INSURER
    assert insurer.sector == "Financials"

    broker = classify("6211", "SECURITY BROKERS, DEALERS & FLOTATION COMPANIES")
    assert broker.kind is CompanyKind.FINANCIAL


def test_commodity_exposure_detection() -> None:
    """Verify commodity producers are tagged by SIC while non-commodity peers are None."""
    exxon = classify("2911", "PETROLEUM REFINING")
    assert exxon.kind is CompanyKind.ORDINARY
    assert exxon.sector == "Energy"
    assert exxon.commodity == "petroleum refining"

    assert commodity_exposure("1311") == "oil and gas production"
    assert commodity_exposure("2874") == "fertilizers"
    assert commodity_exposure("3312") == "steel"
    assert commodity_exposure("3334") == "aluminum"
    assert commodity_exposure("2621") == "paper"
    assert commodity_exposure("4922") is None  # Natural gas transmission pipeline (fee-based)
    assert commodity_exposure("7372") is None
