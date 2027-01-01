"""Rules & Settings desktop view with SEC identity, cache tools, and live rulebook."""

from __future__ import annotations

import os
import tkinter as tk
from collections.abc import Callable, Mapping
from tkinter import ttk

from focused_financial.engine import config as cfg
from focused_financial.engine.paths import (
    EDGAR_IDENTITY_ENV_VAR,
    SETTINGS_IDENTITY_KEY,
    RuntimePaths,
    load_settings,
)
from focused_financial.engine.util import fmt_pct
from focused_financial.ui.rulebook_rows import RULEBOOK_COLS, build_rulebook_rows
from focused_financial.ui.services import DesktopServices
from focused_financial.ui.widgets import ScrollableFrame, SortableTreeview, StatCard, StatusBadge

RULEBOOK_HEIGHT: int = 14  # Visible rows for the live investing rulebook table.


def _runtime_mode_label(paths: RuntimePaths) -> str:
    """Return a concise human-readable label describing frozen/portable vs. source mode."""
    if paths.is_frozen:
        return "Frozen Portable (data/ beside .exe)" if paths.is_portable else "Frozen Standard"
    return "Source Checkout (editable dev)"


class RulesSettingsView(ttk.Frame):
    """Settings tab managing SEC EDGAR identity, storage paths, cache tools, and live rulebook."""

    def __init__(
        self,
        master: tk.Misc,
        services: DesktopServices,
        *,
        on_settings_saved: Callable[[cfg.AppConfig], None] | None = None,
        env: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(master, style="TFrame")
        self._services = services
        self._on_settings_saved = on_settings_saved
        self._env = env
        self.identity_var = tk.StringVar(value="")
        self.identity_source_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="")
        self.paths_var = tk.StringVar(value="")
        self.defaults_var = tk.StringVar(value="")
        self.maint_var = tk.StringVar(value="")
        scroll = ScrollableFrame(self)
        scroll.pack(fill="both", expand=True)
        self._build_settings_card(scroll.body)
        self._build_maintenance_card(scroll.body)
        self._build_rulebook_card(scroll.body)
        self.refresh_all()

    def _build_settings_card(self, parent: ttk.Frame) -> None:
        """Build SEC EDGAR identity editor, active source badge, and read-only config summary."""
        card = ttk.LabelFrame(parent, text="SEC EDGAR Identity & Runtime Settings", padding=10)
        card.pack(fill="x", padx=8, pady=(8, 4))
        top = ttk.Frame(card, style="Card.TFrame")
        top.pack(fill="x")
        ttk.Label(top, text="EDGAR Identity (Name email@domain.com):", style="Card.TLabel").pack(
            side="left"
        )
        ttk.Entry(top, textvariable=self.identity_var, width=38).pack(side="left", padx=8)
        ttk.Button(
            top, text="Save Settings", style="Accent.TButton", command=self.save_settings
        ).pack(side="left")
        self.identity_badge = StatusBadge(top, "MISSING", "warn")
        self.identity_badge.pack(side="right")
        ttk.Label(card, textvariable=self.identity_source_var, style="CardMuted.TLabel").pack(
            anchor="w", pady=(6, 0)
        )
        ttk.Label(card, textvariable=self.status_var, style="Card.TLabel").pack(anchor="w")
        ttk.Label(card, textvariable=self.paths_var, style="CardMuted.TLabel").pack(
            anchor="w", pady=(6, 0)
        )
        ttk.Label(card, textvariable=self.defaults_var, style="CardMuted.TLabel").pack(
            anchor="w", pady=(2, 0)
        )

    def _build_maintenance_card(self, parent: ttk.Frame) -> None:
        """Build local SEC cache statistics cards, prune button, and offline rescore button."""
        card = ttk.LabelFrame(parent, text="SEC Cache & Offline Maintenance", padding=10)
        card.pack(fill="x", padx=8, pady=4)
        kpis = ttk.Frame(card, style="Card.TFrame")
        kpis.pack(fill="x")
        self.cache_files_card = StatCard(kpis, "Cached SEC Files")
        self.cache_size_card = StatCard(kpis, "SEC Cache Size")
        self.cache_files_card.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.cache_size_card.grid(row=0, column=1, sticky="ew")
        kpis.columnconfigure(0, weight=1)
        kpis.columnconfigure(1, weight=1)
        bar = ttk.Frame(card, style="Card.TFrame")
        bar.pack(fill="x", pady=(8, 4))
        ttk.Button(bar, text="Refresh Stats", command=self.refresh_stats).pack(side="left")
        ttk.Button(bar, text="Prune SEC Cache", command=self.prune_cache).pack(side="left", padx=6)
        ttk.Button(bar, text="Rescore All Stored Analyses Offline", command=self.rescore_all).pack(
            side="left"
        )
        ttk.Label(card, textvariable=self.maint_var, style="CardMuted.TLabel").pack(anchor="w")

    def _build_rulebook_card(self, parent: ttk.Frame) -> None:
        """Build live read-only table displaying thresholds directly from ``engine.config``."""
        card = ttk.LabelFrame(
            parent, text="Active Investing Rulebook (Live from Config)", padding=8
        )
        card.pack(fill="x", padx=8, pady=(4, 8))
        self.rulebook_tree = SortableTreeview(card, RULEBOOK_COLS)
        self.rulebook_tree.tree.configure(height=RULEBOOK_HEIGHT)
        self.rulebook_tree.pack(fill="x")
        self.rulebook_tree.set_rows(build_rulebook_rows())

    def refresh_all(self) -> None:
        """Refresh SEC identity display, runtime paths, config defaults, and cache metrics."""
        active_env = os.environ if self._env is None else self._env
        paths, app_cfg = self._services.paths, self._services.config
        env_id = active_env.get(EDGAR_IDENTITY_ENV_VAR, "").strip()
        saved_id = load_settings(paths.settings_path).get(SETTINGS_IDENTITY_KEY, "").strip()
        self.identity_var.set(saved_id or (app_cfg.edgar_identity or ""))
        if env_id:
            self.identity_badge.set_status("ENV OVERRIDE", "pass")
            msg = f"Active source: {EDGAR_IDENTITY_ENV_VAR} env ({env_id}) overrides settings.json."
            self.identity_source_var.set(msg)
        elif saved_id:
            self.identity_badge.set_status("CONFIGURED", "pass")
            self.identity_source_var.set(f"Active source: settings.json ({saved_id}).")
        else:
            self.identity_badge.set_status("NOT SET", "warn")
            self.identity_source_var.set("Active source: not configured (required for SEC EDGAR).")
        self.paths_var.set(
            f"Mode: {_runtime_mode_label(paths)} | Data: {paths.data_dir} | "
            f"DB: {paths.db_path.name} | Cache: {paths.sec_cache_dir.name}"
        )
        self.defaults_var.set(
            f"CAPM ({cfg.ASSUMPTIONS_AS_OF}): Rf={fmt_pct(app_cfg.risk_free_rate, 1)}, "
            f"ERP={fmt_pct(app_cfg.equity_risk_premium, 1)}, "
            f"Floor={fmt_pct(app_cfg.min_cost_of_equity, 1)} | "
            f"Default MoS={app_cfg.default_mos_policy} | Cache Cap={app_cfg.cache_limit_mb} MB"
        )
        self.refresh_stats()

    def save_settings(self) -> cfg.AppConfig:
        """Persist ``edgar_identity`` to settings.json and reload live AppConfig."""
        updated = self._services.update_settings(
            {SETTINGS_IDENTITY_KEY: self.identity_var.get().strip()}
        )
        self.refresh_all()
        self.status_var.set("Saved settings to settings.json and reloaded live SEC client.")
        if self._on_settings_saved is not None:
            self._on_settings_saved(updated)
        return updated

    def refresh_stats(self) -> dict[str, object]:
        """Query local SEC cache file count and size and update maintenance KPI cards."""
        stats = self._services.cache_stats()
        self.cache_files_card.update_value(f"{stats['files']:,}", "Gzipped responses", "info")
        cap = self._services.config.cache_limit_mb
        self.cache_size_card.update_value(
            f"{stats['megabytes']:.2f} MB", f"Limit: {cap} MB", "info"
        )
        return stats

    def prune_cache(self, max_bytes: int | None = None) -> int:
        """Evict oldest gzipped SEC cache files exceeding cap and refresh statistics."""
        evicted = self._services.prune_cache(max_bytes=max_bytes)
        self.refresh_stats()
        self.maint_var.set(f"Pruned {evicted} cached SEC file(s).")
        return evicted

    def rescore_all(self) -> int:
        """Recompute investability scores offline for all stored analyses."""
        updated = self._services.rescore(only_outdated=False)
        self.maint_var.set(f"Rescored {updated} stored analysis record(s) offline.")
        return updated


__all__ = ["RULEBOOK_COLS", "RulesSettingsView", "build_rulebook_rows"]
