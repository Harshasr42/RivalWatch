"""Intelligence layer: per-field confidence in [0, 1].

score = w_e*evidence_present + w_m*excerpt_match + w_r*retry_score + w_s*self_rating
  evidence_present: 1 if a non-empty excerpt exists
  excerpt_match:    1 if verbatim in cleaned page text, else longest-common-run ratio (validator.excerpt_match)
  retry_score:      1 - retries_used / (retry_limit + 1)
  self_rating:      model's self_confidence (0.5 if missing)
Weights are tuned on the tuning fixture set only (evaluation/tuned_params.json).
"""
from .schema import Profile
from .validator import excerpt_match

DEFAULT_WEIGHTS = {"evidence": 0.2, "match": 0.4, "retry": 0.15, "self": 0.25}


def components(evidence: str, self_conf: float | None, page_text: str, attempts: int, retry_limit: int) -> dict:
    return {
        "evidence": 1.0 if evidence and evidence.strip() else 0.0,
        "match": round(excerpt_match(evidence, page_text), 4),
        "retry": 1.0 - (attempts - 1) / (retry_limit + 1),
        "self": self_conf if self_conf is not None else 0.5,
    }


def score(comp: dict, weights: dict | None = None) -> float:
    w = weights or DEFAULT_WEIGHTS
    total = sum(w.values()) or 1.0
    return round(sum(w[k] * comp[k] for k in w) / total, 4)


def profile_confidence(profile: Profile, page_text: str, attempts: int, retry_limit: int,
                       weights: dict | None = None, low_threshold: float = 0.6) -> list[dict]:
    out = []
    for field, key, it in profile.items():
        comp = components(it.evidence, it.self_confidence, page_text, attempts, retry_limit)
        s = score(comp, weights)
        out.append({"field": field, "key": key, "score": s, "low": s < low_threshold, "components": comp})
    return out
