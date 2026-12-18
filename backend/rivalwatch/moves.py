"""Feature 9 - strategic move detection. The LLM proposes moves over the evidence pool; deterministic rules + an
evidence gate decide what is shown. Weak or unsupported proposals are stored with gate_passed=False and never shown.
Without an LLM, the rule engine below proposes the moves itself (source='rules').
Every move also passes evidence.verify_citations (require_change): no timestamped citation -> hidden; no Change
citation (external-only, e.g. funding news) -> kept but gate['evidence_gate'] = 'downgraded'. All stored moves start
pending human review; nothing is auto-confirmed."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import store
from .api_util import Ctx, ctx_of, db, get_or_404, row
from .evidence import PENDING_HUMAN_REVIEW, REJECTED, Ev, change_evidence, external_evidence, verify_citations
from .llm_client import LLM
from .llm_tasks import UNTRUSTED_DATA_RULE, run_json_task

VERSION = "moves-p2"  # p2: untrusted-data rule
TYPES = ["pricing_move", "repositioning", "product_launch", "feature_removal", "market_expansion", "hiring_signal",
         "funding_event", "leadership_event"]
MoveType = Literal["pricing_move", "repositioning", "product_launch", "feature_removal", "market_expansion",
                   "hiring_signal", "funding_event", "leadership_event"]
SIG = ["low", "medium", "high"]
MIN_RELIABILITY = 0.6  # external evidence weaker than this cannot carry a move on its own


class MoveOut(BaseModel):
    type: MoveType
    significance: Literal["low", "medium", "high"]
    so_what: str = Field(min_length=5, description="One line: why this matters to us as a competitor")
    evidence: list[str] = Field(min_length=1, description="Evidence refs like C12 or X3, copied from the list")
    self_confidence: float = Field(ge=0, le=1)


class MovesOut(BaseModel):
    moves: list[MoveOut] = Field(default_factory=list)


PROMPT = """You are a competitive-intelligence analyst. Below is dated evidence about ONE competitor ({name}):
changes detected on its own website (official) and external news/community items (with a reliability score).

Identify the strategic moves this evidence supports. Allowed types:
- pricing_move: a plan price changed, a plan was added/removed, or what a plan includes was cut (packaging).
- repositioning: the value proposition or target market changed meaning (not mere rewording).
- product_launch: a new capability appeared (new feature, capability added to plans, or a launch announcement).
- feature_removal: a capability disappeared from the product pages.
- market_expansion: entering a new region or customer segment (e.g. several new roles in a new location).
- hiring_signal: a notable hiring push (several new roles, or a new department).
- funding_event: a funding round or acquisition reported by reliable sources.
- leadership_event: an executive hire or departure reported by reliable sources.

Rules:
- Use ONLY the evidence below; cite every ref you rely on in "evidence" (copy refs exactly, e.g. "C12", "X3").
- One move per distinct strategic action; group evidence that describes the same action.
- Do not report a move when the evidence is weak (a single low-reliability item) or merely cosmetic.
- significance: high = changes how we compete now (big price change, repositioning, funding); medium = notable;
  low = minor. so_what: one sentence on why it matters to a company competing with {name}.
- If nothing qualifies, return {{"moves": []}}.

""" + UNTRUSTED_DATA_RULE + """
Evidence:
{evidence}
"""


@dataclass
class Draft:
    type: str
    significance: str
    so_what: str
    refs: list[str]
    confidence: float
    source: str
    gate_passed: bool = True
    gate: dict = field(default_factory=dict)


# ---- rules: requirement per move type (used as the gate AND as the no-LLM proposer) -----------------------------
def _supports(t: str, e: Ev) -> bool:
    f, ct, et = e.field or "", e.change_type, (e.meta.get("event_type") or "")
    return {
        "pricing_move": f in ("pricing_tiers", "pricing_tiers.terms") or (f == "pricing_tiers.included" and ct == "Removed")
                        or et == "pricing",
        "repositioning": f in ("value_proposition", "target_market") and ct == "Modified",
        "product_launch": (f == "features" and ct == "Added") or (f == "pricing_tiers.included" and ct == "Added")
                          or et == "launch",
        "feature_removal": f == "features" and ct == "Removed",
        "market_expansion": (f == "open_roles" and ct == "Added" and bool(e.meta.get("new_location")))
                            or et == "expansion",
        "hiring_signal": (f == "open_roles" and ct == "Added") or et == "hiring",
        "funding_event": et in ("funding", "acquisition"),
        "leadership_event": et == "leadership",
    }[t]


def gate(t: str, refs: list[str], pool: dict[str, Ev]) -> dict:
    evs = [pool[r] for r in refs if r in pool]
    sup = [e for e in evs if _supports(t, e)]
    checks = {"refs_exist": len(evs) == len(refs) and bool(evs), "type_supported": bool(sup)}
    if t == "hiring_signal":
        checks["min_two_new_roles"] = sum(1 for e in sup if e.kind == "change") >= 2 or any(e.kind == "external"
                                                                                          for e in sup)
    if t == "market_expansion":
        locs = {e.meta.get("new_location") for e in sup if e.kind == "change"}
        checks["min_two_roles_in_new_location"] = any(e.kind == "external" for e in sup) or \
            any(sum(1 for e in sup if e.meta.get("new_location") == loc) >= 2 for loc in locs if loc)
    checks["evidence_strength"] = any(e.reliability >= MIN_RELIABILITY for e in sup) or len(sup) >= 2
    if t in ("funding_event", "leadership_event"):
        checks["reliable_external"] = any(e.kind == "external" and e.reliability >= MIN_RELIABILITY for e in sup)
    return {"passed": all(checks.values()), "checks": checks, "supporting": [e.ref for e in sup]}


def rule_moves(pool: list[Ev]) -> list[Draft]:
    by_type: dict[str, list[Ev]] = defaultdict(list)
    for e in pool:
        for t in TYPES:
            if _supports(t, e):
                by_type[t].append(e)
    pd = {e.ref: e for e in pool}
    out = []
    for t, evs in by_type.items():
        refs = [e.ref for e in evs]
        g = gate(t, refs, pd)
        if not g["passed"]:
            continue
        sig = _rule_significance(t, evs)
        rel = max(e.reliability for e in evs)
        conf = round(0.6 * rel + 0.4 * min(1.0, len(evs) / 3), 3)
        out.append(Draft(t, sig, _rule_so_what(t, evs), refs, conf, "rules", True, g))
    return out


def _rule_significance(t: str, evs: list[Ev]) -> str:
    if t == "pricing_move":
        pct = [abs(e.meta.get("price_pct") or 0) for e in evs]
        if any(p >= 25 for p in pct) or any(e.field == "pricing_tiers" and e.change_type == "Removed" for e in evs):
            return "high"
        return "medium" if any(e.field == "pricing_tiers" for e in evs) else "low"
    if t == "repositioning":
        return "high" if len({e.field for e in evs}) >= 2 else "medium"
    if t in ("funding_event",):
        return "high"
    if t == "hiring_signal":
        return "medium" if len(evs) >= 3 else "low"
    return "medium"


def _rule_so_what(t: str, evs: list[Ev]) -> str:
    keys = sorted({e.meta.get("item_key") or e.text for e in evs})[:3]
    lead = {
        "pricing_move": "Pricing changed", "repositioning": "Positioning shifted", "product_launch": "New capability",
        "feature_removal": "Capability removed", "market_expansion": "Expanding into a new market",
        "hiring_signal": "Hiring push", "funding_event": "Funding event", "leadership_event": "Leadership change",
    }[t]
    return f"{lead}: {'; '.join(k[:80] for k in keys)} - check how this affects our deals."


# ---- LLM proposal + gate -----------------------------------------------------------------------------------------
def llm_moves(pool: list[Ev], llm: LLM, name: str) -> tuple[list[Draft], dict]:
    pd = {e.ref: e for e in pool}
    prompt = PROMPT.format(name=name, evidence="\n".join(e.line() for e in pool))

    def check(v: MovesOut) -> str | None:
        bad = sorted({r for m in v.moves for r in m.evidence if r not in pd})
        return f"unknown evidence refs {bad}; cite only refs from the list" if bad else None

    res = run_json_task(llm, prompt, MovesOut, VERSION, check=check)
    meta = {"attempts": res.attempts, "rejections": res.rejections, "error": res.error, "model_id": llm.model_id}
    if res.value is None:
        return [], meta
    out = []
    for m in res.value.moves:
        g = gate(m.type, m.evidence, pd)
        rel = max((pd[r].reliability for r in m.evidence if r in pd), default=0.0)
        n = len(g["supporting"])
        conf = round(0.4 * m.self_confidence + 0.3 * rel + 0.3 * min(1.0, n / 3), 3) if g["passed"] else 0.0
        out.append(Draft(m.type, m.significance, m.so_what, m.evidence, conf, "llm+gate", g["passed"], g))
    return out, meta


def annotate_locations(pool: list[Ev], prior_locations: set[str]) -> None:
    """Mark Added open-role evidence (meta['location']) whose location was never hired for before."""
    seen = {x.lower() for x in prior_locations}
    for e in pool:
        loc = e.meta.get("location")
        if e.field == "open_roles" and loc:
            new = e.change_type == "Added" and loc.lower() not in seen
            if new:
                e.meta["new_location"] = loc
            e.text += f" [location: {loc}{' - a location not hired for before' if new else ''}]"


# ---- persistence ------------------------------------------------------------------------------------------------
def detect(s: Session, llm: LLM | None, company_id: int, since: datetime | None = None,
           until: datetime | None = None) -> dict:
    """Propose + gate + persist moves for one company. Never raises for LLM problems (falls back to rules)."""
    c = s.get(store.Company, company_id)
    pool = change_evidence(s, company_id, since, until) + external_evidence(s, company_id, since, until)
    annotate_locations(pool, prior_role_locations(s, company_id, pool))
    meta: dict = {"evidence_items": len(pool)}
    if not pool:
        return {"created": [], "hidden": 0, "meta": meta, "source": None}
    if llm is not None:
        drafts, m = llm_moves(pool, llm, c.name)
        meta |= m
        source = "llm+gate" if m["error"] is None else "rules"
        if m["error"] is not None:
            drafts = rule_moves(pool)
            meta["fallback"] = f"LLM failed ({m['error']}); rule engine used"
    else:
        drafts, source = rule_moves(pool), "rules"
        meta["setup_hint"] = "Add GEMINI_API_KEY for LLM-proposed moves; rule-based moves are shown meanwhile."
    pd = {e.ref: e for e in pool}
    existing = {(m.type, ev.kind, ev.ref_id) for m, ev in s.execute(
        select(store.Move, store.MoveEvidence).join(store.MoveEvidence, store.MoveEvidence.move_id == store.Move.id)
        .where(store.Move.company_id == company_id))}
    created, hidden = [], 0
    for d in drafts:
        evs = [pd[r] for r in d.refs if r in pd]
        if any((d.type, e.kind, e.ref_id) in existing for e in evs):
            continue  # already reported
        when = max((e.ts for e in evs if e.ts), default=None)
        v = verify_citations(d.refs, pd, require_change=True)  # Evidence Gate: timestamped Change citations
        passed = d.gate_passed and v.status != REJECTED
        g = {**d.gate, "evidence_gate": v.status, "evidence_gate_reasons": v.reasons}
        mv = store.Move(company_id=company_id, type=d.type, significance=d.significance, so_what=d.so_what,
                        confidence=d.confidence, source=d.source, model_id=llm.model_id if d.source != "rules" else None,
                        gate_passed=passed, gate=g, occurred_at=when, review_status=PENDING_HUMAN_REVIEW)
        s.add(mv)
        s.flush()
        for e in evs:
            s.add(store.MoveEvidence(move_id=mv.id, kind=e.kind, ref_id=e.ref_id, excerpt=e.excerpt, url=e.url,
                                     ts=e.ts, reliability=e.reliability))
            existing.add((d.type, e.kind, e.ref_id))
        if passed:
            created.append(mv.id)
        else:
            hidden += 1
    s.commit()
    return {"created": created, "hidden": hidden, "meta": meta, "source": source}


def prior_role_locations(s: Session, company_id: int, pool: list[Ev]) -> set[str]:
    """Fill meta['location'] of role changes from the new snapshot; return the locations of the OLD snapshots
    (where the company hired before)."""
    by_id = {e.ref_id: e for e in pool if e.field == "open_roles" and e.kind == "change"}
    locs: set[str] = set()
    for ch in s.scalars(select(store.Change).where(store.Change.id.in_(list(by_id)))) if by_id else []:
        old, new = s.get(store.Snapshot, ch.old_snapshot_id), s.get(store.Snapshot, ch.new_snapshot_id)
        locs |= {r["location"] for r in ((old.profile or {}).get("open_roles", []) if old else []) if r.get("location")}
        role = next((r for r in ((new.profile or {}).get("open_roles", []) if new else [])
                     if r.get("title") == ch.item_key), None)
        if role and role.get("location"):
            by_id[ch.id].meta["location"] = role["location"]
    return locs


def move_dict(s: Session, m: store.Move) -> dict:
    evs = list(s.scalars(select(store.MoveEvidence).where(store.MoveEvidence.move_id == m.id)))
    # Change evidence: attach the change's before/after page text so the UI can show both sides (no schema change).
    cids = [e.ref_id for e in evs if e.kind == "change"]
    changes = {c.id: c for c in s.scalars(select(store.Change).where(store.Change.id.in_(cids)))} if cids else {}
    out = []
    for e in evs:
        d = row(e)
        c = changes.get(e.ref_id) if e.kind == "change" else None
        if c is not None:
            d.update(change_type=c.change_type, field=c.field,
                     snapshot_id=c.new_snapshot_id if c.new_evidence else c.old_snapshot_id,
                     before=c.old_evidence or c.old_value, after=c.new_evidence or c.new_value)
        out.append(d)
    d = row(m)
    d["has_brief"] = d.pop("brief") is not None  # the brief itself is served by GET /moves/{id}/brief
    return {**d, "evidence": out}


# ---- API ---------------------------------------------------------------------------------------------------------
router = APIRouter(tags=["moves"])


class MoveReview(BaseModel):
    action: Literal["confirm", "reject"]


@router.post("/companies/{cid}/moves/detect")
def detect_route(cid: int, since: datetime | None = None, s: Session = Depends(db), ctx: Ctx = Depends(ctx_of)):
    get_or_404(s, store.Company, cid)
    out = detect(s, ctx.llm, cid, since)
    from . import alerts

    out["alerts"] = alerts.on_moves(s, ctx, out["created"])
    return out


@router.get("/moves")
def list_moves(company_id: int | None = None, include_hidden: bool = False, status: str | None = None,
               s: Session = Depends(db)):
    q = select(store.Move).order_by(store.Move.occurred_at.desc().nullslast(), store.Move.id.desc())
    if company_id:
        q = q.where(store.Move.company_id == company_id)
    if not include_hidden:
        q = q.where(store.Move.gate_passed.is_(True))  # weak evidence -> not shown
    if status:
        q = q.where(store.Move.review_status == status)
    return [move_dict(s, m) for m in s.scalars(q)]


@router.post("/moves/{mid}/review")
def review_move(mid: int, body: MoveReview, s: Session = Depends(db)):
    m = get_or_404(s, store.Move, mid)
    m.review_status = "confirmed" if body.action == "confirm" else "rejected"
    s.commit()
    return move_dict(s, m)


def _brief(mid: int, s: Session, ctx: Ctx, refresh: bool) -> dict:
    from . import move_brief

    m = get_or_404(s, store.Move, mid)
    if not m.gate_passed:
        raise HTTPException(409, "This move did not pass the evidence gate, so it has no brief.")
    return move_brief.get_brief(s, m, ctx.llm if ctx.online else None, refresh)  # demo: offline rule template


@router.get("/moves/{mid}/brief")
def get_move_brief(mid: int, s: Session = Depends(db), ctx: Ctx = Depends(ctx_of)):
    """Decision brief, generated on first view and cached on the move."""
    return _brief(mid, s, ctx, refresh=False)


@router.post("/moves/{mid}/brief")
def refresh_move_brief(mid: int, s: Session = Depends(db), ctx: Ctx = Depends(ctx_of)):
    return _brief(mid, s, ctx, refresh=True)
