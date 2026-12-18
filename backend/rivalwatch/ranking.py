"""Alert ranking: a deterministic, explainable score in [0, 1] for every alert the rules make eligible.

score = feedback x (0.35 severity + 0.25 relevance + 0.15 trust + 0.10 confidence + 0.15 novelty)
Every part is stored on the alert (Alert.score_parts), so the UI can show why it was raised. No LLM is involved.
Weights are a documented prior, not fitted: tune them only on the labelled tuning split (evaluation/eval_alerts.py).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import store

TOPICS = ("pricing", "product", "positioning", "hiring", "funding_leadership", "expansion")
WEIGHTS = {"severity": 0.35, "relevance": 0.25, "trust": 0.15, "confidence": 0.10, "novelty": 0.15}
SEVERITY = {"low": 0.25, "medium": 0.5, "high": 0.8, "critical": 1.0}
NOVELTY_DAYS = 14
FEEDBACK_DOWN, FEEDBACK_UP, FEEDBACK_MIN, FEEDBACK_MAX = 0.8, 1.1, 0.3, 1.2
DEFAULT_IMMEDIATE_MIN = 0.6
DEFAULT_PRIORITIES: dict = {
    "topics": {"pricing": 1.0, "product": 0.7, "positioning": 0.7, "hiring": 0.3, "funding_leadership": 0.6,
               "expansion": 0.5},
    "keywords": [],  # extra terms that make an alert more relevant (e.g. "SSO", "enterprise", "India")
    "competitors": {},  # str(company_id) -> weight 0..1.5 (1 = neutral)
    "delivery": {"mode": "immediate", "frequency": "daily"},  # immediate | digest ; daily | weekly
}
clock = store.now  # "now" for novelty; the demo seed points it at its simulated week
FEEDBACK_REASONS = ("not_my_market", "cosmetic", "duplicate", "inaccurate", "already_known", "other")

FIELD_TOPIC = {"pricing_tiers": "pricing", "trial": "pricing", "features": "product", "integrations": "product",
               "compliance": "product", "value_proposition": "positioning", "target_market": "positioning",
               "customers": "positioning", "open_roles": "hiring", "watches": "product"}
MOVE_TOPIC = {"pricing_move": "pricing", "repositioning": "positioning", "product_launch": "product",
              "feature_removal": "product", "market_expansion": "expansion", "hiring_signal": "hiring",
              "funding_event": "funding_leadership", "leadership_event": "funding_leadership"}
EVENT_TOPIC = {"funding": "funding_leadership", "acquisition": "funding_leadership",
               "leadership": "funding_leadership", "launch": "product", "expansion": "expansion"}


def topic_for(ref_type: str, kind: str | None) -> str:
    if ref_type == "change":
        return FIELD_TOPIC.get((kind or "").split(".")[0], "product")
    if ref_type == "move":
        return MOVE_TOPIC.get(kind or "", "product")
    return EVENT_TOPIC.get(kind or "", "expansion")


def priorities(s: Session) -> dict:
    """Stored on the baseline company (my company); defaults when there is none or a key is missing."""
    base = s.scalars(select(store.Company).where(store.Company.is_baseline.is_(True))).first()
    p = (base.priorities if base else None) or {}
    return {k: ({**v, **(p.get(k) or {})} if isinstance(v, dict) else (p.get(k) if p.get(k) is not None else v))
            for k, v in DEFAULT_PRIORITIES.items()}


def baseline_terms(s: Session) -> list[str]:
    """Names of my own features: an alert that mentions one of them touches what I sell."""
    from .evidence import merged_profile
    base = s.scalars(select(store.Company).where(store.Company.is_baseline.is_(True))).first()
    if not base:
        return []
    prof = merged_profile(s, base.id)
    return sorted({f["value"].strip().lower() for f in prof["features"] if len(f.get("value", "").strip()) >= 4})[:200]


@dataclass
class Candidate:
    company_id: int | None
    topic: str
    severity: str  # low | medium | high | critical
    text: str  # what the alert is about (title + detail + evidence), for keyword overlap
    trust: float  # 1.0 official page / verified; else the external source reliability
    confidence: float | None  # detection/move confidence; None = unknown (scored 0.5)
    key: str  # what "the same alert" means for novelty: topic|item


def _hits(text: str, terms: list[str]) -> list[str]:
    low = text.lower()
    return [t for t in terms if t and re.search(rf"(?<!\w){re.escape(t.lower())}(?!\w)", low)]


def feedback_factor(s: Session, company_id: int | None, topic: str) -> tuple[float, dict]:
    rows = s.execute(select(store.AlertFeedback.relevant, func.count())
                     .where(store.AlertFeedback.company_id == company_id, store.AlertFeedback.topic == topic)
                     .group_by(store.AlertFeedback.relevant)).all()
    n = {bool(r): c for r, c in rows}
    up, down = n.get(True, 0), n.get(False, 0)
    f = min(FEEDBACK_MAX, max(FEEDBACK_MIN, (FEEDBACK_UP ** up) * (FEEDBACK_DOWN ** down)))
    return f, {"relevant": up, "not_relevant": down}


def is_novel(s: Session, c: Candidate, days: int = NOVELTY_DAYS) -> bool:
    at = clock()
    return s.scalars(select(store.Alert.id).where(store.Alert.company_id == c.company_id,
                                                  store.Alert.dedupe_key == c.key[:300],
                                                  store.Alert.created_at >= at - timedelta(days=days),
                                                  store.Alert.created_at <= at).limit(1)).first() is None


def score(s: Session, c: Candidate, prio: dict, terms: list[str]) -> tuple[float, dict]:
    sev = SEVERITY.get(c.severity, 0.5)
    topic_w = float(prio["topics"].get(c.topic, 0.5))
    kw = _hits(c.text, [*prio.get("keywords", []), *terms])
    comp_w = float(prio["competitors"].get(str(c.company_id), 1.0))
    relevance = min(1.0, (0.8 * topic_w + (0.2 if kw else 0.0)) * comp_w)
    trust = max(0.0, min(1.0, c.trust))
    conf = 0.5 if c.confidence is None else max(0.0, min(1.0, c.confidence))
    novelty = 1.0 if is_novel(s, c) else 0.0
    parts = {"severity": sev, "relevance": relevance, "trust": trust, "confidence": conf, "novelty": novelty}
    base = sum(WEIGHTS[k] * v for k, v in parts.items())
    fb, fb_counts = feedback_factor(s, c.company_id, c.topic)
    total = round(max(0.0, min(1.0, base * fb)), 3)
    return total, {**{k: round(v, 3) for k, v in parts.items()}, "weights": WEIGHTS, "feedback": round(fb, 3),
                   "feedback_counts": fb_counts, "topic": c.topic, "topic_weight": topic_w,
                   "competitor_weight": comp_w, "keyword_hits": kw[:5], "severity_label": c.severity}


def delivery_for(total: float, prio: dict, immediate_min: float) -> str:
    """immediate: pushed now (Telegram/email); digest: bundled into the next digest; inbox: in-app only."""
    if total >= immediate_min and prio["delivery"].get("mode", "immediate") == "immediate":
        return "immediate"
    return "digest" if total >= immediate_min / 2 else "inbox"
