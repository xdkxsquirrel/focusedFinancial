"""Unit tests for the offline plain-English 'Why this decision?' explainer."""

from __future__ import annotations

from typing import Any

from focused_financial.engine.explain import explain_decision


def _base_result(**overrides: Any) -> dict[str, Any]:
    """Build a minimal stored analysis dictionary for explain_decision tests."""
    doc: dict[str, Any] = {
        "ticker": "ACME",
        "name": "Acme Corp",
        "analyzed_at": "2026-03-01T12:00:00Z",
        "price": 80.0,
        "classification": {"kind": "ordinary", "commodity": None},
        "financial_gate": {
            "kind": "ordinary",
            "status": "PASS",
            "headline": "Total debt / TTM FCF = 1.50x is within the 4.0x limit.",
            "blockers": [],
            "notes": [],
        },
        "governance_gate": {
            "kind": "ordinary",
            "status": "PASS",
            "headline": "One class of common stock.",
            "notes": [],
            "signals": [],
        },
        "valuation": {
            "mos_price": 100.0,
            "policy_label": "DCF - 40%",
            "shares_uncertain": False,
            "notes": [],
        },
        "decision": {
            "code": "CANDIDATE",
            "label": "CANDIDATE - PRICE MEETS POLICY",
            "tone": "pass",
            "reasons": ["Both gates pass."],
            "next_steps": [],
        },
        "ranking": {"commodity": None},
    }
    doc.update(overrides)
    return doc


def test_explain_candidate_and_watch_list_price_drop() -> None:
    """Verify CANDIDATE cautions and WATCH_LIST percentage drop math."""
    cand = explain_decision(_base_result())
    assert cand["code"] == "CANDIDATE"
    assert "$80.00" in cand["price"] and "$100.00" in cand["price"]
    assert any("B1-B12" in c for c in cand["cautions"])

    watch = explain_decision(
        _base_result(
            price=200.0,
            decision={"code": "WATCH_LIST", "label": "WATCH-LIST", "tone": "info", "reasons": []},
            valuation={
                "mos_price": 120.0,
                "policy_label": "DCF - 40%",
                "notes": ["TTM cash flow is cyclical."],
            },
            ranking={"commodity": "Oil & Gas"},
        )
    )
    assert watch["code"] == "WATCH_LIST"
    assert "fall 40%" in watch["price"]
    assert any("Oil & Gas" in c for c in watch["cautions"])
    assert any("TTM cash flow" in c for c in watch["cautions"])


def test_explain_unverified_surfaces_blockers_and_orders_gates() -> None:
    """Verify UNVERIFIED orders unverified gate before PASS and lists blockers."""
    res = explain_decision(
        _base_result(
            financial_gate={
                "kind": "ordinary",
                "status": "UNVERIFIED",
                "headline": "Latest filing is stale.",
                "blockers": ["Filing older than 200 days.", "Verify debt note."],
            },
            decision={"code": "DO_NOT_INVEST_YET", "label": "DO NOT INVEST YET", "tone": "warn"},
        )
    )
    assert res["code"] == "DO_NOT_INVEST_YET"
    assert res["gates"][0]["status"] == "UNVERIFIED"
    assert res["gates"][1]["status"] == "PASS"
    assert "Filing older than 200 days." in res["gates"][0]["points"]
    assert res["price"] is None


def test_explain_fail_surfaces_debt_threshold_and_governance_quotes() -> None:
    """Verify DO_NOT_INVEST shows arithmetic pass threshold and counted governance excerpts."""
    res = explain_decision(
        _base_result(
            financial_gate={
                "kind": "ordinary",
                "status": "FAIL",
                "headline": "Debt/FCF = 5.00x exceeds 4.0x. No investment at any price.",
            },
            governance_gate={
                "kind": "ordinary",
                "status": "FAIL",
                "headline": "Controlled company. Personal rule: do not invest.",
                "signals": [
                    {
                        "kind": "controlled_company",
                        "label": "Declares 'controlled company' status",
                        "source": "10-K",
                        "snippet": "We are a controlled company under Nasdaq rules.",
                        "detail": "",
                        "counted": True,
                    },
                    {
                        "kind": "super_voting",
                        "label": "Super-voting shares",
                        "source": "Proxy",
                        "snippet": "Class B has ten votes per share.",
                        "detail": "ten votes per share",
                        "counted": True,
                    },
                ],
            },
            decision={
                "code": "DO_NOT_INVEST",
                "label": "DO NOT INVEST",
                "tone": "fail",
                "next_steps": ["Holding the other input constant: annual FCF >= $125.0M (+25%)."],
            },
        )
    )
    assert res["code"] == "DO_NOT_INVEST"
    assert "Both mandatory gates failed" in res["summary"]
    fin_gate, gov_gate = res["gates"][0], res["gates"][1]
    assert any("To pass, holding other constant" in p for p in fin_gate["points"])
    assert any("controlled company" in p.lower() for p in gov_gate["points"])
    assert any("ten votes per share" in p for p in gov_gate["points"])


def test_explain_judgment_failure_overrides_mechanical_candidate() -> None:
    """Verify failing qualitative judgment overrides mechanical CANDIDATE verdict."""
    res = explain_decision(
        _base_result(),
        judgment={"reviewed": True, "failed": ["B2 Moat"]},
    )
    assert res["code"] == "DO_NOT_INVEST"
    assert res["mechanical"] == {"code": "CANDIDATE", "label": "CANDIDATE - PRICE MEETS POLICY"}
    assert "B2 Moat" in res["summary"]
