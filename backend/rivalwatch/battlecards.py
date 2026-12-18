"""Feature 11 - battlecards. Every line must cite evidence refs from the pool (validator drops nothing silently:
an output with an uncited line or an unknown ref is rejected and retried). Editable (edits must keep citations);
exported as HTML or PDF. Without an LLM a deterministic template is built from the same evidence."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import render, store
from .api_util import Ctx, ctx_of, db, get_or_404, row
from .errors import Err
from .evidence import (
    VERIFIED,
    Ev,
    ev_from_public,
    external_evidence,
    gate_lines,
    merged_profile,
    profile_evidence,
)
from .llm_client import LLM
from .llm_tasks import UNTRUSTED_DATA_RULE, run_json_task
from .positioning import Matcher, compare

VERSION = "battlecard-p2"  # p2: untrusted-data rule
SECTIONS = {"targets": "Who they target", "strengths": "Their strengths", "weaknesses": "Their weaknesses",
            "pricing": "Pricing", "recent_moves": "Recent moves", "how_to_win": "How to win against them"}


class Line(BaseModel):
    text: str = Field(min_length=3)
    citations: list[str] = Field(min_length=1, description="evidence refs from the list, e.g. P12.3, X4, M7")


class CardOut(BaseModel):
    targets: list[Line] = Field(default_factory=list)
    strengths: list[Line] = Field(default_factory=list)
    weaknesses: list[Line] = Field(default_factory=list)
    pricing: list[Line] = Field(default_factory=list)
    recent_moves: list[Line] = Field(default_factory=list)
    how_to_win: list[Line] = Field(default_factory=list)


PROMPT = """Write a sales battlecard about the competitor {name}, for the team at {base} (our company).

Use ONLY the evidence below. EVERY line must cite the refs that support it in "citations" (copy refs exactly).
Evidence about {base} (our company) is marked OURS; everything else is about {name}.
- targets: who {name} sells to.     - strengths: what {name} does well / has that we lack.
- weaknesses: gaps or limits of {name} (e.g. capabilities only we have, missing plans).
- pricing: their plans and prices, compared with ours where evidence exists.
- recent_moves: their recent strategic moves.
- how_to_win: 2-4 concrete talking points for our sales team, each grounded in cited evidence.
Max 5 short lines per section. No claims without evidence. If a section has no evidence, return [].

""" + UNTRUSTED_DATA_RULE + """
Evidence:
{evidence}
"""


def pool_for(s: Session, cid: int, base_id: int | None) -> list[Ev]:
    pool = profile_evidence(s, cid) + external_evidence(s, cid)
    for m in s.scalars(select(store.Move).where(store.Move.company_id == cid, store.Move.gate_passed.is_(True),
                                                store.Move.review_status != "rejected")):
        pool.append(Ev(ref=f"M{m.id}", kind="move", ref_id=m.id, text=f"move [{m.type}, {m.significance}]: {m.so_what}",
                       excerpt=m.so_what, url=None, ts=m.occurred_at, reliability=m.confidence or 0.5,
                       source=f"RivalWatch move ({m.source})",
                       meta={"type": m.type, "verified": (m.gate or {}).get("evidence_gate") == VERIFIED}))
    if base_id:
        for e in profile_evidence(s, base_id):
            e.meta["ours"] = True
            e.text = "OURS - " + e.text
            pool.append(e)
    return pool


def check_lines(card: dict[str, list[dict]], refs: set[str]) -> str | None:
    for sec, lines in card.items():
        for ln in lines:
            if not ln.get("citations"):
                return f"line in {sec} has no citation: {ln.get('text', '')[:60]!r}"
            bad = [r for r in ln["citations"] if r not in refs]
            if bad:
                return f"unknown evidence refs {bad} in {sec}; cite only refs from the list"
    return None


def llm_card(pool: list[Ev], llm: LLM, name: str, base: str) -> tuple[dict | None, dict]:
    refs = {e.ref for e in pool}
    res = run_json_task(llm, PROMPT.format(name=name, base=base, evidence="\n".join(e.line() for e in pool)), CardOut,
                        VERSION, check=lambda v: check_lines(v.model_dump(), refs))
    return (res.value.model_dump() if res.value else None), {"attempts": res.attempts, "rejections": res.rejections,
                                                             "error": res.error}


def template_card(s: Session, cid: int, base_id: int | None, pool: list[Ev]) -> dict:
    by_key = {(e.ref_id, e.meta.get("key"), e.field): e.ref for e in pool if e.kind == "profile"}
    prof = merged_profile(s, cid)

    def ref(item: dict, field: str, key: str) -> str | None:
        return by_key.get((item["snapshot_id"], key, field))

    card: dict[str, list[dict]] = {k: [] for k in SECTIONS}
    for f in ("target_market", "value_proposition"):
        if prof[f] and (r := ref(prof[f], f, f)):
            card["targets"].append({"text": f"{'Targets' if f == 'target_market' else 'Promise'}: {prof[f]['value']}",
                                    "citations": [r]})
    for t in prof["pricing_tiers"]:
        if r := ref(t, "pricing_tiers", t["name"]):
            price = ("custom pricing" if t.get("price") is None
                     else f"{t.get('currency') or ''} {t['price']:g}/{t.get('period') or '?'}")
            card["pricing"].append({"text": f"{t['name']}: {price.strip()}", "citations": [r]})
    if base_id:
        bprof = merged_profile(s, base_id)
        if bprof["sources"]:
            cmp = compare(bprof, {cid: ("them", prof)}, Matcher(), "us")
            for x in cmp["they_have_you_dont"].get(cid, [])[:5]:
                r = next((e.ref for e in pool if e.kind == "profile" and not e.meta.get("ours")
                          and e.field == "features" and e.meta.get("key") == x["feature"]), None)
                if r:
                    card["strengths"].append({"text": f"Has {x['feature']} (we don't)", "citations": [r]})
            for x in cmp["only_you"][:5]:
                r = next((e.ref for e in pool if e.meta.get("ours") and e.field == "features"
                          and e.meta.get("key") == x["feature"]), None)
                if r:
                    card["weaknesses"].append({"text": f"No {x['feature']} (only we have it)", "citations": [r]})
                    card["how_to_win"].append({"text": f"Lead with {x['feature']}: they don't offer it.",
                                               "citations": [r]})
    for e in pool:
        if e.kind == "move":
            card["recent_moves"].append({"text": e.text.split(": ", 1)[-1], "citations": [e.ref]})
    card["recent_moves"] = card["recent_moves"][:5]
    return card


def build(s: Session, llm: LLM | None, cid: int) -> store.Battlecard:
    c = get_or_404(s, store.Company, cid)
    base = s.scalars(select(store.Company).where(store.Company.is_baseline.is_(True))).first()
    base_id = base.id if base and base.id != cid else None
    pool = pool_for(s, cid, base_id)
    meta: dict = {}
    card, source = None, "template"
    if llm is not None and pool:
        card, meta = llm_card(pool, llm, c.name, base.name if base_id else "our company")
        source = "llm" if card else "template"
    if card is None:
        card = template_card(s, cid, base_id, pool)
        if llm is None:
            meta["setup_hint"] = "Add GEMINI_API_KEY for written battlecards; this one is a cited template."
    card, meta["evidence_gate"] = gate_lines(card, pool)
    used = {r for lines in card.values() for ln in lines for r in ln["citations"]}
    content = {"company": c.name, "baseline": base.name if base_id else None, "sections": card,
               "evidence": {e.ref: e.public() for e in pool if e.ref in used}, "meta": meta}
    bc = store.Battlecard(company_id=cid, content=content, source=source,
                          model_id=llm.model_id if source == "llm" else None)
    s.add(bc)
    s.commit()
    return bc


def newer_evidence(s: Session, bc: store.Battlecard) -> list[dict]:
    """Snapshots of this company's pages captured after the card was built: the card never saw them, so claims it makes
    (e.g. "pricing requires contacting sales") may be contradicted by them."""
    q = (select(store.Snapshot.id, store.Page.url, store.Page.kind)
         .join(store.Page, store.Snapshot.page_id == store.Page.id)
         .where(store.Page.company_id == bc.company_id, store.Snapshot.status == "ok",
                store.Snapshot.fetched_at > bc.created_at).order_by(store.Snapshot.id))
    return [{"snapshot_id": i, "url": u, "kind": k} for i, u, k in s.execute(q)][:20]


def staleness(s: Session, bc: store.Battlecard) -> dict:
    """Evidence the card cites that has since been superseded (a newer snapshot of the page) or rejected by a reviewer."""
    ev = bc.content.get("evidence", {})
    latest: dict[int, int | None] = {}  # snapshot id -> id of the newest snapshot of the same page (ours or theirs)
    bad: dict[str, str] = {}
    for ref, e in ev.items():
        kind, rid = e.get("kind"), e.get("ref_id")
        if kind == "profile":
            snap = s.get(store.Snapshot, rid)
            if snap is None:
                bad[ref] = "no longer exists"
                continue
            newest = latest.setdefault(snap.page_id, getattr(store.latest_profile_snapshot(s, snap.page_id), "id", None))
            if newest is not None and newest != rid:
                bad[ref] = "a newer snapshot of this page replaced it"
        elif kind in ("move", "change"):
            o = s.get(store.Move if kind == "move" else store.Change, rid)
            if o is None or o.review_status == "rejected":
                bad[ref] = "rejected or removed" if o else "no longer exists"
    newer = newer_evidence(s, bc)
    return {"stale": bool(bad) or bool(newer), "refs": sorted(bad), "reasons": bad, "newer_evidence": newer}


def card_dict(s: Session, bc: store.Battlecard) -> dict:
    return {**row(bc), "staleness": staleness(s, bc)}


def markdown(bc: store.Battlecard) -> str:
    c = bc.content
    out = [f"# Battlecard: {c['company']}", "", f"vs {c.get('baseline') or '—'} · generated {bc.created_at:%Y-%m-%d} · "
           f"source {bc.source}", ""]
    for key, label in SECTIONS.items():
        out += [f"## {label}", ""]
        lines = c["sections"].get(key) or []
        out += [f"- {ln['text']} [{', '.join(ln.get('citations', []))}]" for ln in lines] or ["No evidence yet."]
        out.append("")
    return "\n".join(out)


def html_of(bc: store.Battlecard, stale: dict | None = None) -> str:
    c = bc.content
    head = (f"<h1>Battlecard: {render.esc(c['company'])}</h1><p class='meta'>vs {render.esc(c.get('baseline') or '—')} · "
            f"generated {bc.created_at:%Y-%m-%d} · source {bc.source}{' (edited)' if bc.edited else ''} · "
            "every line cites its evidence</p>")
    if stale and stale["stale"]:
        parts = []
        if stale["refs"]:
            parts.append(f"it cites evidence that has been superseded or rejected ({render.esc(', '.join(stale['refs']))})")
        if stale.get("newer_evidence"):
            parts.append(f"{len(stale['newer_evidence'])} capture(s) were taken after it was built")
        why = "This card is out of date: " + "; ".join(parts)
        head += ("<p style='border:2px solid #b45309;background:#fef3c7;padding:8px'>"
                 f"<strong>Outdated, rebuild recommended.</strong> {why}. Its claims may no longer be true.</p>")
    return render.page(f"Battlecard {c['company']}", head + render.sections_html(c["sections"], SECTIONS, c["evidence"]))


# ---- API ---------------------------------------------------------------------------------------------------------
router = APIRouter(tags=["battlecards"])


class CardEdit(BaseModel):
    sections: dict[Literal["targets", "strengths", "weaknesses", "pricing", "recent_moves", "how_to_win"], list[Line]]


@router.post("/companies/{cid}/battlecard", status_code=201)
def create_route(cid: int, s: Session = Depends(db), ctx: Ctx = Depends(ctx_of)):
    return card_dict(s, build(s, ctx.llm, cid))


@router.get("/companies/{cid}/battlecard")
def latest_route(cid: int, s: Session = Depends(db)):
    bc = s.scalars(select(store.Battlecard).where(store.Battlecard.company_id == cid)
                   .order_by(store.Battlecard.id.desc()).limit(1)).first()
    if bc is None:
        raise HTTPException(404, "no battlecard yet - POST /companies/{cid}/battlecard to build one")
    return card_dict(s, bc)


@router.put("/battlecards/{bid}")
def edit_route(bid: int, body: CardEdit, s: Session = Depends(db)):
    bc = get_or_404(s, store.Battlecard, bid)
    sections = {**bc.content["sections"], **{k: [ln.model_dump() for ln in v] for k, v in body.sections.items()}}
    if err := check_lines(sections, set(bc.content["evidence"])):
        raise HTTPException(422, f"every line must keep citations to this card's evidence: {err}")
    sections, report = gate_lines(sections, [ev_from_public(d) for d in bc.content["evidence"].values()])
    if report["dropped"]:
        raise HTTPException(422, f"lines fail the evidence gate: {report['dropped']}")
    bc.content = {**bc.content, "sections": sections}
    bc.edited, bc.updated_at = True, datetime.now(UTC)
    s.commit()
    return card_dict(s, bc)


@router.get("/battlecards/{bid}/export")
def export_route(bid: int, format: Literal["md", "json", "html", "pdf"] = "pdf", s: Session = Depends(db)):
    bc = get_or_404(s, store.Battlecard, bid)
    if format == "json":
        return card_dict(s, bc)
    if format == "md":
        return PlainTextResponse(markdown(bc), media_type="text/markdown",
                                 headers={"Content-Disposition": f"attachment; filename=battlecard-{bid}.md"})
    doc = html_of(bc, staleness(s, bc))
    if format == "html":
        return HTMLResponse(doc)
    pdf = render.to_pdf(doc)
    if isinstance(pdf, Err):
        raise HTTPException(503, f"PDF export unavailable ({pdf.reason}); use format=html")
    return Response(pdf.value, media_type="application/pdf",
                    headers={"Content-Disposition": f"attachment; filename=battlecard-{bid}.pdf"})
