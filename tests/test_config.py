"""Unit tests for centralized investing policy constants and immutable AppConfig."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from focused_financial.engine import config
from focused_financial.engine.models import CompanyKind
from focused_financial.engine.paths import PathResolveContext, resolve_runtime_paths, save_settings


def test_policy_constants_and_mos_catalog_immutability() -> None:
    """Verify key binding thresholds, DDM kinds, and immutable MOS_POLICIES."""
    assert config.MAX_DEBT_TO_FCF == 4.0
    assert config.REIT_MAX_NET_DEBT_TO_EBITDARE == 5.0
    assert config.BANK_MIN_CET1 == 0.12
    assert config.GOVERNANCE_MIN_CONTROL_PCT == 20.0
    assert config.GOVERNANCE_MAX_CONTROL_PCT == 95.0
    assert config.SEC_MAX_REQUESTS_PER_SECOND == 10.0
    assert CompanyKind.REIT in config.DDM_KINDS
    assert CompanyKind.ORDINARY not in config.DDM_KINDS

    assert set(config.MOS_POLICIES) == {"dcf_25", "dcf_30", "dcf_40", "dcf_50", "town_50"}
    assert config.MOS_POLICIES[config.DEFAULT_MOS_POLICY].discount == 0.40

    with pytest.raises(TypeError):
        config.MOS_POLICIES["custom"] = config.MOS_POLICIES["dcf_40"]  # type: ignore[index]


def test_load_app_config_defaults_and_immutability(tmp_path: Path) -> None:
    """Verify load_app_config returns frozen defaults and reads settings.json identity."""
    paths = resolve_runtime_paths(PathResolveContext(frozen=False, env={}, source_root=tmp_path))
    save_settings(paths.settings_path, {"edgar_identity": "Analyst analyst@example.com"})

    app_cfg = config.load_app_config(paths, env={})

    assert app_cfg.paths == paths
    assert app_cfg.edgar_identity == "Analyst analyst@example.com"
    assert app_cfg.risk_free_rate == config.DEFAULT_RISK_FREE_RATE
    assert app_cfg.equity_risk_premium == config.DEFAULT_EQUITY_RISK_PREMIUM
    assert app_cfg.min_cost_of_equity == config.DEFAULT_MIN_COST_OF_EQUITY
    assert app_cfg.default_mos_policy == config.DEFAULT_MOS_POLICY
    assert app_cfg.cache_limit_mb == config.DEFAULT_CACHE_LIMIT_MB

    with pytest.raises(FrozenInstanceError):
        app_cfg.cache_limit_mb = 500  # type: ignore[misc]


def test_load_app_config_valid_env_overrides(tmp_path: Path) -> None:
    """Verify valid environment overrides replace default valuation and cache settings."""
    paths = resolve_runtime_paths(PathResolveContext(frozen=False, env={}, source_root=tmp_path))
    env = {
        "EDGAR_IDENTITY": "Jane Doe jane@example.com",
        config.ENV_RISK_FREE_RATE: "0.05",
        config.ENV_EQUITY_RISK_PREMIUM: "0.06",
        config.ENV_MIN_COST_OF_EQUITY: "0.095",
        config.ENV_DEFAULT_POLICY: "town_50",
        config.ENV_CACHE_LIMIT_MB: "2048",
    }

    app_cfg = config.load_app_config(paths, env=env)

    assert app_cfg.edgar_identity == "Jane Doe jane@example.com"
    assert app_cfg.risk_free_rate == 0.05
    assert app_cfg.equity_risk_premium == 0.06
    assert app_cfg.min_cost_of_equity == 0.095
    assert app_cfg.default_mos_policy == "town_50"
    assert app_cfg.cache_limit_mb == 2048


def test_load_app_config_invalid_env_values_fall_back_safely(tmp_path: Path) -> None:
    """Verify malformed floats, non-positive ints, and unknown policies fall back to defaults."""
    paths = resolve_runtime_paths(PathResolveContext(frozen=False, env={}, source_root=tmp_path))
    env = {
        config.ENV_RISK_FREE_RATE: "nan",
        config.ENV_EQUITY_RISK_PREMIUM: "-0.02",
        config.ENV_MIN_COST_OF_EQUITY: "not-a-float",
        config.ENV_DEFAULT_POLICY: "invalid_policy",
        config.ENV_CACHE_LIMIT_MB: "0",
    }

    app_cfg = config.load_app_config(paths, env=env)

    assert app_cfg.risk_free_rate == config.DEFAULT_RISK_FREE_RATE
    assert app_cfg.equity_risk_premium == config.DEFAULT_EQUITY_RISK_PREMIUM
    assert app_cfg.min_cost_of_equity == config.DEFAULT_MIN_COST_OF_EQUITY
    assert app_cfg.default_mos_policy == config.DEFAULT_MOS_POLICY
    assert app_cfg.cache_limit_mb == config.DEFAULT_CACHE_LIMIT_MB
