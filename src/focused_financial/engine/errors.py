"""Narrow domain exception hierarchy for the Focused Financial engine."""

from __future__ import annotations


class FocusedFinancialError(Exception):
    """Base exception for all domain-level errors in Focused Financial."""


class SecClientError(FocusedFinancialError):
    """Raised when SEC EDGAR requests, rate limits, or cache operations fail."""


class AnalysisError(FocusedFinancialError):
    """Raised when end-to-end company analysis cannot proceed."""


class ValuationError(FocusedFinancialError):
    """Raised when valuation model inputs or discount calculations are invalid."""


class ValidationError(FocusedFinancialError):
    """Raised when user inputs, manual overrides, or configuration values are invalid."""


class StorageError(FocusedFinancialError):
    """Raised when local SQLite database initialization or queries fail."""
