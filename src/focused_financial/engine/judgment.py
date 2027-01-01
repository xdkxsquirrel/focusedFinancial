"""Qualitative judgment validator, score-1 override, and review-due detection engine."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from focused_financial.engine.errors import ValidationError
from focused_financial.engine.judgment_indicators import direction_indicators, one_dollar_test
from focused_financial.engine.models import ConvictionLevel, DecisionCode, TrendDirection
from focused_financial.engine.util import is_number, parse_date, utcnow

MAX_NOTE: int = 2000  # Maximum characters per qualitative dimension note or source list.
MAX_THESIS: int = 4000  # Maximum characters for written investment thesis.
MAX_TRIGGERS: int = 12  # Maximum 'I am wrong if' thesis invalidation triggers per review.
MAX_TRIGGER: int = 300  # Maximum characters per single invalidation trigger.
MAX_CEO_LEN: int = 120  # Maximum characters for recorded CEO name field.
MAX_DUE_REASONS: int = 6  # Cap surfaced review-due reasons for UI readability.
FAILING_SCORE: int = 1  # Part A binding rule: any 1/5 qualitative rating -> DO_NOT_INVEST.
CONCERN_SCORE: int = 2  # 2/5 rating highlights an area needing investigation.

DIMENSIONS: tuple[dict[str, str], ...] = (
    {
        "key": "meaning",
        "check": "B1",
        "label": "Understandable business",
        "section": "Section 4",
        "question": "Can you explain how it makes money in 2-3 sentences and its 10-year shape?",
    },
    {
        "key": "moat",
        "check": "B2",
        "label": "Moat",
        "section": "Section 5",
        "question": "Is there a durable competitive advantage confirmed by returns and margins?",
    },
    {
        "key": "mgmt_candor",
        "check": "B5",
        "label": "Management candor and integrity",
        "section": "Section 6",
        "question": "Do shareholder letters admit mistakes plainly with conservative accounting?",
    },
    {
        "key": "mgmt_capital",
        "check": "B5",
        "label": "Capital allocation",
        "section": "Section 6",
        "question": "Has retained capital created >= $1 of market value without poor M&A?",
    },
    {
        "key": "mgmt_owner",
        "check": "B5",
        "label": "Owner orientation",
        "section": "Section 6",
        "question": "Are insiders aligned with long-term per-share value and ROIC incentives?",
    },
    {
        "key": "ceo_direction",
        "check": "B5",
        "label": "CEO and strategy",
        "section": "Section 6",
        "question": "Is the CEO executing reliably with disciplined focus and succession?",
    },
    {
        "key": "business_direction",
        "check": "S1",
        "label": "Where the business is going",
        "section": "Section 11 S1",
        "question": "Are moat, customers, margins, and returns strengthening or deteriorating?",
    },
)
DIMENSION_KEYS: tuple[str, ...] = tuple(d["key"] for d in DIMENSIONS)
SCORES: dict[int, str] = {
    5: "Excellent",
    4: "Good",
    3: "Adequate",
    2: "Concerns: investigate",
    1: "Fails: do not invest",
}
TRENDS: dict[str, str] = {
    TrendDirection.UP.value: "Improving",
    TrendDirection.FLAT.value: "Stable",
    TrendDirection.DOWN.value: "Deteriorating",
}
CONVICTION: dict[str, str] = {
    ConvictionLevel.HIGH.value: "High",
    ConvictionLevel.MEDIUM.value: "Medium",
    ConvictionLevel.LOW.value: "Low",
}
MANAGEMENT_KEYS: tuple[str, ...] = ("mgmt_candor", "mgmt_capital", "mgmt_owner", "ceo_direction")
REVIEW_EVENT_TAGS: frozenset[str] = frozenset({"CEO", "CFO", "Auditor change", "Restatement"})


def _clean_text(value: Any, limit: int) -> str:
    """Trim text input and enforce maximum character length."""
    text = str(value or "").strip()
    if len(text) > limit:
        raise ValidationError(f"Text exceeds the {limit}-character limit.")
    return text


def _parse_score(key: str, raw_score: Any) -> int | None:
    """Validate an optional 1-5 integer dimension score, rejecting bools."""
    if raw_score in ("", None):
        return None
    if isinstance(raw_score, bool):
        raise ValidationError(f"Rating for '{key}' must be an integer 1-5.")
    try:
        score = int(raw_score)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"Rating for '{key}' must be an integer 1-5.") from exc
    if score not in SCORES:
        raise ValidationError(f"Rating for '{key}' must be between 1 and 5.")
    return score


def _clean_ratings(raw_ratings: Any) -> dict[str, dict[str, Any]]:
    """Validate per-dimension 1-5 scores, trends, and notes."""
    if not isinstance(raw_ratings, Mapping):
        raise ValidationError("Ratings must be a mapping.")
    cleaned: dict[str, dict[str, Any]] = {}
    for key in DIMENSION_KEYS:
        entry = raw_ratings.get(key) or {}
        if not isinstance(entry, Mapping):
            raise ValidationError(f"Rating for '{key}' must be an object.")
        score = _parse_score(key, entry.get("score"))
        trend = entry.get("trend") or None
        if trend is not None and trend not in TRENDS:
            raise ValidationError(f"Trend for '{key}' must be one of {', '.join(TRENDS)}.")
        note = _clean_text(entry.get("note"), MAX_NOTE)
        if score is not None or trend or note:
            cleaned[key] = {"score": score, "trend": trend, "note": note}
    return cleaned


def _clean_triggers(raw_triggers: Any) -> list[dict[str, Any]]:
    """Validate thesis invalidation triggers list and character bounds."""
    if not isinstance(raw_triggers, list) or len(raw_triggers) > MAX_TRIGGERS:
        raise ValidationError(f"Provide a list of at most {MAX_TRIGGERS} triggers.")
    triggers: list[dict[str, Any]] = []
    for item in raw_triggers:
        entry = item if isinstance(item, Mapping) else {"text": item}
        text = _clean_text(entry.get("text"), MAX_TRIGGER)
        if text:
            triggers.append({"text": text, "hit": bool(entry.get("hit"))})
    return triggers


def clean_review(data: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and normalize a qualitative review payload; raises ValidationError."""
    if not isinstance(data, Mapping):
        raise ValidationError("Review payload must be a mapping.")
    ratings = _clean_ratings(data.get("ratings") or {})
    conviction = data.get("conviction") or None
    if conviction is not None and conviction not in CONVICTION:
        raise ValidationError("Conviction must be high, medium, or low.")
    triggers = _clean_triggers(data.get("triggers") or [])
    raw_next = data.get("next_review") or None
    next_review: str | None = None
    if raw_next is not None:
        parsed = parse_date(str(raw_next))
        if parsed is None:
            raise ValidationError("Next review date must use ISO format YYYY-MM-DD.")
        next_review = parsed.isoformat()
    review = {
        "ratings": ratings,
        "conviction": conviction,
        "thesis": _clean_text(data.get("thesis"), MAX_THESIS),
        "triggers": triggers,
        "next_review": next_review,
        "sources": _clean_text(data.get("sources"), MAX_NOTE),
        "ceo": _clean_text(data.get("ceo"), MAX_CEO_LEN),
    }
    if not ratings and not review["thesis"] and not triggers:
        raise ValidationError("Rate at least one dimension, write a thesis, or add a trigger.")
    return review


def _review_data(review: Mapping[str, Any] | None) -> Mapping[str, Any]:
    """Unwrap either a raw review dict or a stored {'data': ...} wrapper."""
    if not review:
        return {}
    nested = review.get("data")
    return nested if isinstance(nested, Mapping) else review


def has_failing_rating(review: Mapping[str, Any] | None) -> bool:
    """Return True if any rated qualitative dimension has a failing 1/5 score."""
    ratings = _review_data(review).get("ratings") or {}
    return any(
        isinstance(entry, Mapping) and entry.get("score") == FAILING_SCORE
        for entry in ratings.values()
    )


def effective_decision(
    base_code: DecisionCode, latest_review: Mapping[str, Any] | None
) -> DecisionCode:
    """Downgrade any mechanical decision to DO_NOT_INVEST when a review has a 1/5 score."""
    return DecisionCode.DO_NOT_INVEST if has_failing_rating(latest_review) else base_code


def _event_due_reasons(reviewed_dt: date | None, events: Sequence[Mapping[str, Any]]) -> list[str]:
    """Return review-due notices for tracked 8-K events filed after reviewed_dt."""
    if reviewed_dt is None:
        return []
    out: list[str] = []
    for ev in events:
        ev_dt = parse_date(ev.get("date"))
        tags = [str(t) for t in (ev.get("tags") or ()) if str(t) in REVIEW_EVENT_TAGS]
        if ev_dt is not None and ev_dt > reviewed_dt and tags:
            out.append(f"{', '.join(tags)} 8-K event on {ev_dt.isoformat()} after review.")
    return out


def review_due(
    latest_review: Mapping[str, Any] | None,
    *,
    current_basis: str,
    events: Sequence[Mapping[str, Any]] = (),
    today: date,
) -> tuple[bool, list[str]]:
    """Return (is_due, reasons) across date, filing basis, 8-K events, and hit triggers."""
    if not latest_review:
        return False, []
    data = _review_data(latest_review)
    reasons: list[str] = []
    next_dt = parse_date(data.get("next_review"))
    if next_dt is not None and next_dt <= today:
        reasons.append(f"Scheduled review date {next_dt.isoformat()} has arrived.")
    review_basis = str(latest_review.get("basis") or "")
    if current_basis and review_basis and current_basis != review_basis:
        reasons.append("A newer 10-K, 10-Q, or proxy filing arrived after your last review.")
    reviewed_dt = parse_date(str(latest_review.get("reviewed_at") or "")[:10])
    reasons.extend(_event_due_reasons(reviewed_dt, events))
    reasons.extend(
        f"Thesis trigger hit: {trig.get('text', '')} (reassess under S1)."
        for trig in (data.get("triggers") or ())
        if isinstance(trig, Mapping) and trig.get("hit")
    )
    return bool(reasons), reasons[:MAX_DUE_REASONS]


def summarize_reviews(
    reviews: Sequence[Mapping[str, Any]],
    *,
    current_basis: str = "",
    events: Sequence[Mapping[str, Any]] = (),
    today: date | None = None,
) -> dict[str, Any]:
    """Summarize newest-first reviews for ranking, explanation, and worksheet screens."""
    if not reviews:
        return {"reviewed": False}
    latest = reviews[0]
    data = _review_data(latest)
    ratings = data.get("ratings") or {}
    dims = {d["key"]: d for d in DIMENSIONS}
    scored = {
        k: ratings.get(k, {}).get("score")
        for k in DIMENSION_KEYS
        if isinstance(ratings.get(k), Mapping)
    }
    nums = [float(s) for s in scored.values() if is_number(s)]
    mgmt_nums = [float(scored[k]) for k in MANAGEMENT_KEYS if is_number(scored.get(k))]
    due, due_reasons = review_due(
        latest, current_basis=current_basis, events=events, today=today or utcnow().date()
    )
    return {
        "reviewed": True,
        "id": latest.get("id"),
        "reviewed_at": latest.get("reviewed_at"),
        "count": len(reviews),
        "average": round(sum(nums) / len(nums), 2) if nums else None,
        "management": round(sum(mgmt_nums) / len(mgmt_nums), 2) if mgmt_nums else None,
        "direction": (ratings.get("business_direction") or {}).get("trend"),
        "conviction": data.get("conviction"),
        "failed": [
            f"{dims[k]['check']} {dims[k]['label']}"
            for k, s in scored.items()
            if s == FAILING_SCORE
        ],
        "concerns": [dims[k]["label"] for k, s in scored.items() if s == CONCERN_SCORE],
        "due": due,
        "due_reasons": due_reasons,
        "next_review": data.get("next_review"),
    }


__all__ = [
    "CONVICTION",
    "DIMENSIONS",
    "DIMENSION_KEYS",
    "MANAGEMENT_KEYS",
    "REVIEW_EVENT_TAGS",
    "SCORES",
    "TRENDS",
    "clean_review",
    "direction_indicators",
    "effective_decision",
    "has_failing_rating",
    "one_dollar_test",
    "review_due",
    "summarize_reviews",
]
