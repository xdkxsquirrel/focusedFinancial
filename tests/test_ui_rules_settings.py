"""Headless Tkinter tests for RulesSettingsView and live rulebook rendering."""

from __future__ import annotations

import gc
import os
import tkinter as tk
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from focused_financial.app import build_app_context
from focused_financial.engine import config as cfg
from focused_financial.engine.analysis_serialize import summarize_analysis
from focused_financial.engine.paths import SETTINGS_IDENTITY_KEY, load_settings
from focused_financial.engine.ranking import SCORE_VERSION
from focused_financial.ui.rules_settings_view import RulesSettingsView, build_rulebook_rows
from focused_financial.ui.services import DesktopServices, ServiceDeps
from focused_financial.ui.theme import apply_dark_theme


@pytest.fixture()
def tk_root() -> Iterator[tk.Tk]:
    """Provide a themed withdrawn Tkinter root with main-thread GC teardown."""
    root = tk.Tk()
    root.withdraw()
    apply_dark_theme(root)
    yield root
    root.destroy()
    gc.collect()


def _minimal_analysis(ticker: str) -> dict[str, Any]:
    """Build a minimal stored analysis record with an outdated score_version for rescore tests."""
    return {
        "ticker": ticker,
        "cik": 12345,
        "name": f"{ticker} Corp",
        "analyzed_at": "2027-01-01T12:00:00+00:00",
        "engine_version": 1,
        "profile": {"sic": "7372", "sic_description": "Software"},
        "classification": {"kind": "ordinary", "label": "Ordinary company"},
        "basis": {"financial": "acc-10k", "governance": "acc-def"},
        "financial_gate": {
            "gate": "financial",
            "status": "PASS",
            "headline": "1.0x",
            "ratio": 1.0,
            "limit": 4.0,
        },
        "governance_gate": {"gate": "governance", "status": "PASS", "headline": "Single class"},
        "decision": {"code": "CANDIDATE", "label": "CANDIDATE", "tone": "pass"},
        "price": 80.0,
        "valuation": {"base_value": 140.0, "mos_price": 84.0, "policy": "dcf_40"},
        "annual": [],
        "roic": [],
        "big_five": {},
        "research": [],
        "ranking": {"version": 0, "score": 10.0, "tier": 1, "pillars": {}},
    }


def test_build_rulebook_rows_reflects_live_engine_config() -> None:
    """Live rulebook rows mirror binding thresholds and every MoS policy from engine.config."""
    rows = build_rulebook_rows()
    rendered = " | ".join(f"{r.values['rule']} {r.values['limit']}" for r in rows)
    assert f"{cfg.MAX_DEBT_TO_FCF:.1f}x" in rendered
    assert f"{cfg.REIT_MAX_NET_DEBT_TO_EBITDARE:.1f}x" in rendered
    assert (
        f"{cfg.GOVERNANCE_MIN_CONTROL_PCT:.0f}%-{cfg.GOVERNANCE_MAX_CONTROL_PCT:.0f}%" in rendered
    )
    for policy_key in cfg.MOS_POLICIES:
        assert policy_key in rendered


def test_rules_settings_view_identity_cache_prune_and_rescore(
    tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RulesSettingsView persists edgar_identity, reports env override, prunes cache, rescores."""
    monkeypatch.delenv("EDGAR_IDENTITY", raising=False)
    ctx = build_app_context(data_dir=tmp_path)
    services = DesktopServices(ctx, deps=ServiceDeps(today_fn=lambda: date(2027, 1, 1)))

    # Seed two gzipped SEC cache files (older and newer) plus one outdated stored analysis.
    old_cache = ctx.paths.sec_cache_dir / "old.gz"
    new_cache = ctx.paths.sec_cache_dir / "new.gz"
    old_cache.write_bytes(b"x" * 2048)
    new_cache.write_bytes(b"y" * 2048)
    os.utime(old_cache, (1_700_000_000, 1_700_000_000))
    os.utime(new_cache, (1_700_001_000, 1_700_001_000))
    rec = _minimal_analysis("ACME")
    ctx.store.analyses.save_analysis(rec, summarize_analysis(rec))

    saved_cfgs: list[cfg.AppConfig] = []
    view = RulesSettingsView(
        tk_root,
        services,
        on_settings_saved=saved_cfgs.append,
        env={},
    )
    view.pack(fill="both", expand=True)

    # Initial state: missing EDGAR identity, live rulebook populated, 2 cached files visible.
    assert view.identity_badge.cget("text") == "NOT SET"
    assert len(view.rulebook_tree.row_ids()) == len(build_rulebook_rows())
    assert view.refresh_stats()["files"] == 2
    assert str(tmp_path) in view.paths_var.get()

    # Saving edgar_identity writes settings.json, reloads live AppConfig, and notifies callback.
    view.identity_var.set("Jane Investor jane@example.com")
    updated = view.save_settings()
    assert updated.edgar_identity == "Jane Investor jane@example.com"
    assert services.config.edgar_identity == "Jane Investor jane@example.com"
    assert load_settings(ctx.paths.settings_path)[SETTINGS_IDENTITY_KEY] == (
        "Jane Investor jane@example.com"
    )
    assert len(saved_cfgs) == 1
    assert view.identity_badge.cget("text") == "CONFIGURED"
    assert "settings.json" in view.identity_source_var.get()

    # Prune SEC cache evicts oldest file cleanly and refreshes stats.
    evicted = view.prune_cache(max_bytes=2500)
    assert evicted == 1
    assert not old_cache.exists()
    assert new_cache.exists()
    assert "Pruned 1" in view.maint_var.get()
    assert view.refresh_stats()["files"] == 1

    # Offline rescore upgrades stored score_version to current SCORE_VERSION.
    rescored = view.rescore_all()
    assert rescored == 1
    assert "Rescored 1" in view.maint_var.get()
    reloaded = ctx.store.analyses.get_analysis("ACME")
    assert reloaded is not None
    assert reloaded["ranking"]["version"] == SCORE_VERSION

    # Explicit EDGAR_IDENTITY env var displays ENV OVERRIDE badge.
    env_view = RulesSettingsView(
        tk_root, services, env={"EDGAR_IDENTITY": "Env User env@example.com"}
    )
    assert env_view.identity_badge.cget("text") == "ENV OVERRIDE"
    assert "EDGAR_IDENTITY" in env_view.identity_source_var.get()
