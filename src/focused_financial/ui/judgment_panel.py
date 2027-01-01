"""Qualitative Judgment editor, direction indicators, and append-only review history."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Mapping
from tkinter import ttk
from typing import Any

from focused_financial.engine.errors import ValidationError
from focused_financial.engine.judgment import DIMENSIONS, summarize_reviews
from focused_financial.ui import judgment_management_rows as jrows
from focused_financial.ui.judgment_management_rows import parse_triggers_text
from focused_financial.ui.services import DesktopServices
from focused_financial.ui.theme import DARK_PALETTE, FONT_BODY
from focused_financial.ui.widgets import ScrollableFrame, SortableTreeview, StatusBadge

INDICATOR_HEIGHT: int = 5  # Compact visible rows for objective direction indicators.
HISTORY_HEIGHT: int = 5  # Compact visible rows for append-only qualitative review history.
TEXT_HEIGHT: int = 3  # Three-line text boxes balancing thesis/trigger readability and space.


class JudgmentPanel(ttk.Frame):
    """Qualitative judgment review form, Part A status banner, indicators, and history."""

    def __init__(
        self,
        master: tk.Misc,
        services: DesktopServices,
        *,
        on_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master, style="TFrame")
        self._services = services
        self._on_changed = on_changed
        self._ticker: str | None = None
        self._basis: str = ""
        self.banner_detail_var = tk.StringVar(value="")
        self.one_dollar_var = tk.StringVar(value="")
        self.conviction_var = tk.StringVar(value="")
        self.ceo_var = tk.StringVar(value="")
        self.next_review_var = tk.StringVar(value="")
        self.error_var = tk.StringVar(value="")
        self.dim_vars: dict[str, tuple[tk.StringVar, tk.StringVar, tk.StringVar]] = {}
        scroll = ScrollableFrame(self)
        scroll.pack(fill="both", expand=True)
        body = scroll.body
        self._build_banner(body)
        self._build_indicators(body)
        self._build_form(body)
        self._build_history(body)
        self.clear()

    def _build_banner(self, parent: ttk.Frame) -> None:
        """Build Part A failing-rating banner, review-due strip, and one-dollar readout."""
        card = ttk.Frame(parent, style="Card.TFrame", padding=10)
        card.pack(fill="x", padx=6, pady=(6, 4))
        top = ttk.Frame(card, style="Card.TFrame")
        top.pack(fill="x")
        ttk.Label(
            top, text="Qualitative Judgment (B1 / B2 / B5 / S1)", style="CardHeading.TLabel"
        ).pack(side="left")
        self.banner_badge = StatusBadge(top, "UNREVIEWED", "info")
        self.banner_badge.pack(side="right")
        ttk.Label(card, textvariable=self.banner_detail_var, style="CardMuted.TLabel").pack(
            anchor="w", pady=(4, 0)
        )
        ttk.Label(card, textvariable=self.one_dollar_var, style="Card.TLabel").pack(
            anchor="w", pady=(2, 0)
        )

    def _build_indicators(self, parent: ttk.Frame) -> None:
        """Build offline business-direction indicators table."""
        box = ttk.LabelFrame(parent, text="Business Direction Indicators", padding=6)
        box.pack(fill="x", padx=6, pady=4)
        self.indicators_tree = SortableTreeview(box, jrows.INDICATOR_COLS)
        self.indicators_tree.tree.configure(height=INDICATOR_HEIGHT)
        self.indicators_tree.pack(fill="x")

    def _build_form(self, parent: ttk.Frame) -> None:
        """Build 7-dimension scoring grid, metadata fields, thesis/triggers, and Save button."""
        box = ttk.LabelFrame(parent, text="Record New Qualitative Review", padding=8)
        box.pack(fill="x", padx=6, pady=4)
        grid = ttk.Frame(box, style="Card.TFrame")
        grid.pack(fill="x")
        grid.columnconfigure(3, weight=1)
        for row_idx, dim in enumerate(DIMENSIONS):
            s_var, t_var, n_var = tk.StringVar(), tk.StringVar(), tk.StringVar()
            self.dim_vars[dim["key"]] = (s_var, t_var, n_var)
            lbl = f"{dim['check']} {dim['label']}"
            ttk.Label(grid, text=lbl, style="Card.TLabel").grid(
                row=row_idx, column=0, sticky="w", pady=2
            )
            ttk.Combobox(grid, textvariable=s_var, values=jrows.SCORE_OPTIONS, width=22).grid(
                row=row_idx, column=1, padx=4, pady=2
            )
            ttk.Combobox(grid, textvariable=t_var, values=jrows.TREND_OPTIONS, width=7).grid(
                row=row_idx, column=2, padx=4, pady=2
            )
            ttk.Entry(grid, textvariable=n_var).grid(row=row_idx, column=3, sticky="ew", pady=2)
        self._build_form_footer(box)

    def _build_form_footer(self, box: ttk.LabelFrame) -> None:
        """Build conviction/CEO/next-review inputs, thesis/triggers text areas, and Save bar."""
        meta = ttk.Frame(box, style="Card.TFrame")
        meta.pack(fill="x", pady=(6, 4))
        fields = (
            ("Conviction:", self.conviction_var, jrows.CONVICTION_OPTIONS),
            ("CEO:", self.ceo_var, None),
            ("Next Review (YYYY-MM-DD):", self.next_review_var, None),
        )
        for idx, (lbl, var, opts) in enumerate(fields):
            ttk.Label(meta, text=lbl, style="CardMuted.TLabel").grid(
                row=0, column=idx * 2, padx=(0, 4)
            )
            widget: ttk.Widget = (
                ttk.Combobox(meta, textvariable=var, values=opts, width=10)
                if opts is not None
                else ttk.Entry(meta, textvariable=var, width=18)
            )
            widget.grid(row=0, column=idx * 2 + 1, padx=(0, 10))
        ttk.Label(box, text="Investment Thesis:", style="CardMuted.TLabel").pack(anchor="w")
        self.thesis_text = self._dark_text(box)
        hint = "I am wrong if (one trigger per line; prefix with [x] when hit):"
        ttk.Label(box, text=hint, style="CardMuted.TLabel").pack(anchor="w", pady=(4, 0))
        self.triggers_text = self._dark_text(box)
        bar = ttk.Frame(box, style="Card.TFrame")
        bar.pack(fill="x", pady=(6, 0))
        ttk.Button(bar, text="Save Review", style="Accent.TButton", command=self.save_review).pack(
            side="left"
        )
        ttk.Button(bar, text="Reset Form", command=self.reset_form).pack(side="left", padx=6)
        ttk.Label(bar, textvariable=self.error_var, style="CardMuted.TLabel").pack(
            side="left", padx=8
        )

    def _dark_text(self, parent: tk.Misc) -> tk.Text:
        """Create a dark-themed multi-line Tk Text widget."""
        widget = tk.Text(
            parent,
            height=TEXT_HEIGHT,
            wrap="word",
            bg=DARK_PALETTE.surface,
            fg=DARK_PALETTE.text,
            insertbackground=DARK_PALETTE.text,
            font=FONT_BODY,
            relief="flat",
        )
        widget.pack(fill="x", pady=(2, 0))
        return widget

    def _build_history(self, parent: ttk.Frame) -> None:
        """Build append-only review history Treeview with Delete Selected action."""
        box = ttk.LabelFrame(parent, text="Append-Only Review History", padding=6)
        box.pack(fill="x", padx=6, pady=(4, 8))
        bar = ttk.Frame(box, style="Card.TFrame")
        bar.pack(fill="x", pady=(0, 4))
        ttk.Button(
            bar,
            text="Delete Selected Review",
            style="Danger.TButton",
            command=self.delete_selected_review,
        ).pack(side="right")
        self.history_tree = SortableTreeview(box, jrows.HISTORY_COLS)
        self.history_tree.tree.configure(height=HISTORY_HEIGHT)
        self.history_tree.pack(fill="x")

    def reset_form(self) -> None:
        """Clear all review form inputs without affecting stored history."""
        for s_var, t_var, n_var in self.dim_vars.values():
            s_var.set("")
            t_var.set("")
            n_var.set("")
        self.conviction_var.set("")
        self.ceo_var.set("")
        self.next_review_var.set("")
        self.thesis_text.delete("1.0", "end")
        self.triggers_text.delete("1.0", "end")

    def load_analysis(self, result: Mapping[str, Any] | None) -> None:
        """Load company indicators, one-dollar test, and stored reviews for ``result``."""
        if not result:
            self.clear()
            return
        self._ticker = str(result.get("ticker") or "")
        self._basis = jrows.analysis_basis(result)
        self.error_var.set("")
        one_d = jrows.compute_one_dollar(result)
        self.one_dollar_var.set(f"One-Dollar Retained Earnings Test: {one_d['text']}")
        self.indicators_tree.set_rows(jrows.indicator_rows(result))
        self.refresh_reviews()

    def refresh_reviews(self) -> None:
        """Reload persisted qualitative reviews and refresh the Part A / due banner."""
        if not self._ticker:
            self.banner_badge.set_status("UNREVIEWED", "info")
            self.banner_detail_var.set("Analyze a company to record qualitative judgment.")
            self.history_tree.set_rows([])
            return
        reviews = self._services.list_judgments(self._ticker)
        cached = self._services.cached_management(self._ticker)
        events = cached.get("events") if isinstance(cached, Mapping) else ()
        summary = summarize_reviews(reviews, current_basis=self._basis, events=events or ())
        badge_text, tone, detail = jrows.banner_state(summary)
        self.banner_badge.set_status(badge_text, tone)
        self.banner_detail_var.set(detail)
        self.history_tree.set_rows([jrows.history_row(rev) for rev in reviews])

    def _collect_payload(self) -> dict[str, Any]:
        """Build raw review dictionary from Tkinter form controls for ``clean_review``."""
        ratings = {
            key: {
                "score": jrows.score_token(s_v.get()),
                "trend": t_v.get().strip() or None,
                "note": n_v.get(),
            }
            for key, (s_v, t_v, n_v) in self.dim_vars.items()
        }
        return {
            "ratings": ratings,
            "conviction": self.conviction_var.get().strip() or None,
            "ceo": self.ceo_var.get(),
            "next_review": self.next_review_var.get().strip() or None,
            "thesis": self.thesis_text.get("1.0", "end"),
            "triggers": parse_triggers_text(self.triggers_text.get("1.0", "end")),
        }

    def save_review(self) -> int | None:
        """Validate via ``DesktopServices.add_judgment``, persist, and refresh parent banner."""
        if not self._ticker:
            self.error_var.set("Analyze a company before saving a review.")
            return None
        try:
            review_id = self._services.add_judgment(
                self._ticker, self._collect_payload(), self._basis
            )
        except ValidationError as exc:
            self.error_var.set(f"Validation error: {exc}")
            return None
        self.reset_form()
        self.refresh_reviews()
        self.error_var.set(f"Saved review #{review_id}.")
        if self._on_changed is not None:
            self._on_changed()
        return review_id

    def delete_selected_review(self) -> bool:
        """Delete the currently selected review row from SQLite and refresh."""
        row_id = self.history_tree.selected_id()
        if not self._ticker or not row_id or not row_id.isdigit():
            self.error_var.set("Select a review in History to delete.")
            return False
        removed = self._services.delete_judgment(self._ticker, int(row_id))
        if removed:
            self.refresh_reviews()
            self.error_var.set(f"Deleted review #{row_id}.")
            if self._on_changed is not None:
                self._on_changed()
        return removed

    def clear(self) -> None:
        """Reset panel state to an empty unreviewed view."""
        self._ticker = None
        self._basis = ""
        self.one_dollar_var.set("")
        self.error_var.set("")
        self.indicators_tree.set_rows([])
        self.reset_form()
        self.refresh_reviews()


__all__ = ["JudgmentPanel", "parse_triggers_text"]
