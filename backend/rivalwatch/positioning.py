"""Feature 10 - positioning vs my company: feature matrix, pricing ladder, "they have / you don't", "only you",
target-market overlap. Deterministic over the latest extracted profiles; embeddings (if available) only decide
whether two differently-worded features are the same capability. Every cell carries its evidence."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import store
from .api_util import Ctx, ctx_of, db
from .change_detector import cosine, jaccard
from .errors import Err
from .evidence import merged_profile
from .schema import MONTHLY_RATE

SIMILAR_JACCARD = 0.5


EMBED_TIMEOUT = 10.0


class Matcher:
    """Same-capability test: normalised equality, token Jaccard, or embedding cosine >= threshold."""

    def __init__(self, embed=None, threshold: float = 0.80, timeout: float = EMBED_TIMEOUT):
        self.timeout = timeout
        self.embed, self.threshold, self.vecs, self.mode = embed, threshold, {}, "jaccard"
        self.error: str | None = None

    def prepare(self, texts: list[str]) -> None:
        todo = sorted({t for t in texts if t not in self.vecs})
        if not self.embed or not todo:
            return
        pool = ThreadPoolExecutor(max_workers=1)
        try:  # a slow embedding service must not hold the page hostage: fall back to word overlap
            res = pool.submit(self.embed, todo).result(timeout=self.timeout)
        except FutureTimeout:
            self.error = f"semantic matching timed out after {self.timeout:g}s; word overlap used"
            return
        finally:
            pool.shutdown(wait=False)
        if isinstance(res, Err):
            self.error = res.reason
            return
        self.vecs.update(zip(todo, res.value, strict=True))
        self.mode = "embedding"

    def score(self, a: str, b: str) -> tuple[float, str]:
        if a.strip().lower() == b.strip().lower():
            return 1.0, "exact"
        j = jaccard(a, b)
        if a in self.vecs and b in self.vecs:
            c = cosine(self.vecs[a], self.vecs[b])
            return (round(c, 4), "embedding") if c >= self.threshold else (round(max(j, 0), 4), "none")
        return (round(j, 4), "jaccard") if j >= SIMILAR_JACCARD else (round(j, 4), "none")

    def best(self, a: str, pool: list[str]) -> tuple[str | None, float, str]:
        best = (None, 0.0, "none")
        for b in pool:
            sc, how = self.score(a, b)
            if how != "none" and sc > best[1]:
                best = (b, sc, how)
        return best


def cite(x: dict) -> dict:
    """Evidence + snapshot citation (id, timestamp) carried by every comparison cell."""
    anchored = bool(x.get("evidence") and x.get("snapshot_id") and x.get("snapshot_ts"))  # Evidence Gate anchor
    return {"evidence": x["evidence"], "url": x["url"], "snapshot_id": x.get("snapshot_id"),
            "snapshot_ts": x.get("snapshot_ts"), "verification": "verified" if anchored else "downgraded"}




def monthly(t: dict) -> float | None:
    p, per = t.get("price"), (t.get("period") or "").lower()
    if p is None:
        return None
    if "year" in per or "annual" in per:
        if MONTHLY_RATE.search(t.get("evidence") or ""):
            return p  # "$12/user/month billed yearly": the number already is the monthly rate, the period is the billing term
        return round(p / 12, 2)
    return p


def terms_summary(t: dict) -> str | None:
    """s4 pricing terms as one short line for the ladder (None for s3 snapshots or when the page states none)."""
    money = lambda v: f"{t.get('currency') or ''} {v:g}".strip()  # noqa: E731
    parts = [t.get("price_qualifier") == "from" and "from", t.get("price_qualifier") == "up_to" and "up to",
             t.get("pricing_model") and t["pricing_model"].replace("_", "-"),
             t.get("list_price") is not None and f"list {money(t['list_price'])}",
             t.get("discount_pct") is not None and f"{t['discount_pct']:g}% off",
             t.get("promotion"), t.get("min_seats") and f"min {t['min_seats']} seats", t.get("min_commitment"),
             t.get("overage") and f"overage {t['overage']}", t.get("trial_days") and f"{t['trial_days']}-day trial",
             t.get("region") and f"region {t['region']}"]
    return " · ".join(x for x in parts if x) or None


def compare(base: dict, comps: dict[int, tuple[str, dict]], matcher: Matcher, base_name: str) -> dict:
    """base / comps values are merged profiles (evidence.merged_profile)."""
    names = {"baseline": base_name, **{cid: n for cid, (n, _) in comps.items()}}
    bf = [f["value"] for f in base["features"]]
    allf = bf + [f["value"] for _, p in comps.values() for f in p["features"]]
    matcher.prepare(allf + [x["value"] for p in [base, *[p for _, p in comps.values()]]
                            for x in (p["target_market"], p["value_proposition"]) if x])
    rows: list[dict] = []
    for f in base["features"]:
        cells = {"baseline": {"has": True, "value": f["value"], **cite(f)}}
        for cid, (_, p) in comps.items():
            m, sc, how = matcher.best(f["value"], [x["value"] for x in p["features"]])
            hit = next((x for x in p["features"] if x["value"] == m), None)
            cells[cid] = ({"has": True, "value": m, **cite(hit), "match": how,
                           "similarity": sc} if hit else {"has": False})
        rows.append({"feature": f["value"], "cells": cells})
    they_have: dict[int, list] = {}
    for cid, (_, p) in comps.items():
        missing = []
        for x in p["features"]:
            m, sc, how = matcher.best(x["value"], bf)
            if m is None:
                missing.append({"feature": x["value"], **cite(x)})
                if not any(r["feature"] == x["value"] for r in rows):
                    rows.append({"feature": x["value"], "cells": {"baseline": {"has": False}}})
            for r in rows:
                if r["feature"] == x["value"]:
                    r["cells"][cid] = {"has": True, "value": x["value"], **cite(x), "match": "exact"}
        they_have[cid] = missing
    for r in rows:
        for cid in comps:
            r["cells"].setdefault(cid, {"has": False})
    only_you = [{"feature": r["feature"], **cite(r["cells"]["baseline"])}
                for r in rows if r["cells"]["baseline"]["has"] and not any(r["cells"][c]["has"] for c in comps)]
    ladder = []
    for key, (name, p) in [("baseline", (base_name, base)), *comps.items()]:
        for t in p["pricing_tiers"]:
            ladder.append({"company": key, "company_name": name, "tier": t["name"], "price": t.get("price"),
                           "currency": t.get("currency"), "period": t.get("period"), "monthly_price": monthly(t),
                           "custom": t.get("price") is None, "terms": terms_summary(t), **cite(t)})
    ladder.sort(key=lambda x: (x["monthly_price"] is None, x["monthly_price"] or 0))
    overlap = {}
    btm = base["target_market"]
    for cid, (_, p) in comps.items():
        ctm = p["target_market"]
        if btm and ctm:
            sc, how = matcher.score(btm["value"], ctm["value"])
            overlap[cid] = {"score": sc if how != "none" else round(jaccard(btm["value"], ctm["value"]), 4),
                            "method": "semantic" if how == "embedding" else "keyword",
                            "level": "high" if sc >= 0.85 and how != "none" else "partial" if how != "none" else "low",
                            "yours": {"value": btm["value"], **cite(btm)},
                            "theirs": {"value": ctm["value"], **cite(ctm)}}
        else:  # each side is reported on its own: only the side that really lacks a target market is "not stated"
            overlap[cid] = {"score": None, "level": "unknown", "method": None,
                            "yours": {"value": btm["value"], **cite(btm)} if btm else None,
                            "theirs": {"value": ctm["value"], **cite(ctm)} if ctm else None,
                            "note": "target market not stated on a monitored page for one of the companies"}
    return {"companies": names, "feature_matrix": rows, "they_have_you_dont": they_have, "only_you": only_you,
            "pricing_ladder": ladder, "target_market_overlap": overlap,
            "matching": {"method": matcher.mode, "embedding_threshold": matcher.threshold,
                         "jaccard_threshold": SIMILAR_JACCARD, "semantic_error": matcher.error}}


router = APIRouter(tags=["positioning"])


@router.get("/positioning")
def positioning(competitor_id: int | None = None, s: Session = Depends(db), ctx: Ctx = Depends(ctx_of)):
    base = s.scalars(select(store.Company).where(store.Company.is_baseline.is_(True))).first()
    if base is None:
        return {"available": False, "hint": "Mark one company as 'my company' (baseline) to compare positioning."}
    q = select(store.Company).where(store.Company.is_baseline.is_(False)).order_by(store.Company.name)
    if competitor_id:
        q = q.where(store.Company.id == competitor_id)
    comps = {c.id: (c.name, merged_profile(s, c.id)) for c in s.scalars(q)}
    bp = merged_profile(s, base.id)
    if not bp["sources"]:
        return {"available": False, "hint": f"Run monitoring on {base.name} first: no extracted profile yet."}
    p = ctx.pipeline.params() if ctx.pipeline else None
    llm = ctx.llm
    m = Matcher(llm.embed if llm else None, max(0.8, p.pair_threshold if p else 0.8))
    out = compare(bp, comps, m, base.name)
    return {"available": True, "baseline_id": base.id, **out,
            "setup_hint": None if llm else "Add GEMINI_API_KEY to match differently-worded features semantically."}
