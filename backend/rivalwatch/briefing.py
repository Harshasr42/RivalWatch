"""Feature 14 - weekly AI briefing across all competitors. Every line cites evidence refs (changes, external items,
moves) from the period; output with an uncited line or unknown ref is rejected and retried. Without an LLM a
deterministic digest is produced from the same evidence. Export: Markdown, HTML, PDF."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import render, store
from .api_util import Ctx, ctx_of, db, get_or_404, row
from .battlecards import Line, check_lines
from .errors import Err
from .evidence import VERIFIED, Ev, change_evidence, external_evidence, gate_lines
from .llm_client import LLM
from .llm_tasks import UNTRUSTED_DATA_RULE, run_json_task

VERSION = "briefing-p2"  # p2: untrusted-data rule
SECTIONS = {"summary": "This week in one minute", "moves": "Strategic moves", "website_changes": "Website changes",
            "news": "External news", "hiring": "Hiring", "actions": "Recommended actions"}


class BriefOut(BaseModel):
    summary: list[Line] = Field(default_factory=list)
    moves: list[Line] = Field(default_factory=list)
    website_changes: list[Line] = Field(default_factory=list)
    news: list[Line] = Field(default_factory=list)
    hiring: list[Line] = Field(default_factory=list)
    actions: list[Line] = Field(default_factory=list)


PROMPT = """Write the weekly competitive-intelligence briefing for {base} covering {start} to {end}.
Use ONLY the evidence below (each line starts with its ref). EVERY line you write must cite the refs that support it.
Sections: summary (max 3 lines: the most important things), moves (strategic moves), website_changes (notable changes
on competitor websites), news (external news), hiring (hiring changes), actions (2-4 recommended actions for {base},
each grounded in cited evidence). Short, concrete lines; name the competitor in each line. Empty section -> [].

""" + UNTRUSTED_DATA_RULE + """
Evidence:
{evidence}
"""


def pool_for(s: Session, start: datetime, end: datetime) -> list[Ev]:
    pool: list[Ev] = []
    for c in s.scalars(select(store.Company).where(store.Company.is_baseline.is_(False)).order_by(store.Company.name)):
        for e in change_evidence(s, c.id, start) + external_evidence(s, c.id, start):
            if e.ts is None or e.ts.replace(tzinfo=e.ts.tzinfo or UTC) <= end:
                e.text = f"{c.name}: {e.text}"
                e.meta["company"] = c.name
                pool.append(e)
        for m in s.scalars(select(store.Move).where(store.Move.company_id == c.id, store.Move.gate_passed.is_(True),
                                                    store.Move.review_status != "rejected")):
            ts = m.occurred_at or m.created_at
            ts = ts.replace(tzinfo=ts.tzinfo or UTC)
            if start <= ts <= end:
                pool.append(Ev(ref=f"M{m.id}", kind="move", ref_id=m.id,
                               text=f"{c.name}: move [{m.type}, {m.significance}]: {m.so_what}", excerpt=m.so_what,
                               url=None, ts=ts, reliability=m.confidence or 0.5, source="RivalWatch move",
                               meta={"type": m.type, "significance": m.significance, "company": c.name,
                                     "verified": (m.gate or {}).get("evidence_gate") == VERIFIED}))
    return pool


def digest(pool: list[Ev]) -> dict:
    sec: dict[str, list[dict]] = {k: [] for k in SECTIONS}
    moves = sorted([e for e in pool if e.kind == "move"], key=lambda e: ["high", "medium", "low"].index(
        e.meta.get("significance", "low")))
    for e in moves[:8]:
        sec["moves"].append({"text": e.text, "citations": [e.ref]})
    for e in [e for e in pool if e.kind == "change"][:10]:
        (sec["hiring"] if e.field == "open_roles" else sec["website_changes"]).append({"text": e.text,
                                                                                       "citations": [e.ref]})
    for e in sorted([e for e in pool if e.kind == "external"], key=lambda e: -e.reliability)[:8]:
        sec["news"].append({"text": e.text, "citations": [e.ref]})
    sec["summary"] = [dict(x) for x in (sec["moves"] or sec["website_changes"] or sec["news"])[:3]]
    return sec


def build(s: Session, llm: LLM | None, days: int = 7, end: datetime | None = None) -> store.Briefing:
    end = end or datetime.now(UTC)
    start = end - timedelta(days=days)
    base = s.scalars(select(store.Company).where(store.Company.is_baseline.is_(True))).first()
    pool = pool_for(s, start, end)
    meta: dict = {"evidence_items": len(pool)}
    sections, source = None, "digest"
    if llm is not None and pool:
        refs = {e.ref for e in pool}
        res = run_json_task(llm, PROMPT.format(base=base.name if base else "our company", start=start.date(),
                                               end=end.date(), evidence="\n".join(e.line() for e in pool)),
                            BriefOut, VERSION, check=lambda v: check_lines(v.model_dump(), refs))
        meta |= {"attempts": res.attempts, "rejections": res.rejections, "error": res.error}
        if res.value:
            sections, source = res.value.model_dump(), "llm"
    if sections is None:
        sections = digest(pool)
        if llm is None:
            meta["setup_hint"] = "Add GEMINI_API_KEY for a written briefing; this is a cited digest."
    sections, meta["evidence_gate"] = gate_lines(sections, pool)
    used = {r for lines in sections.values() for ln in lines for r in ln["citations"]}
    content = {"sections": sections, "evidence": {e.ref: e.public() for e in pool if e.ref in used}, "meta": meta,
               "baseline": base.name if base else None}
    # the same calendar period is one briefing: regenerating it replaces the content instead of piling up copies
    b = next((x for x in s.scalars(select(store.Briefing).order_by(store.Briefing.id.desc()))
              if x.period_start.date() == start.date() and x.period_end.date() == end.date()), None)
    if b is None:
        b = store.Briefing(period_start=start, period_end=end)
        s.add(b)
    b.period_start, b.period_end, b.content, b.source = start, end, content, source
    b.model_id, b.created_at = (llm.model_id if source == "llm" else None), datetime.now(UTC)
    s.commit()
    return b


def markdown(b: store.Briefing) -> str:
    c = b.content
    order: list[str] = []
    out = [f"# Weekly briefing {b.period_start:%Y-%m-%d} – {b.period_end:%Y-%m-%d}", "",
           f"_Source: {b.source}. Every line cites its evidence._", ""]
    for k, label in SECTIONS.items():
        out += [f"## {label}", ""]
        for ln in c["sections"].get(k) or []:
            nums = []
            for r in ln["citations"]:
                if r not in order:
                    order.append(r)
                nums.append(str(order.index(r) + 1))
            out.append(f"- {ln['text']} [{','.join(nums)}]")
        out.append("")
    out += ["## Sources", ""]
    for i, r in enumerate(order, 1):
        e = c["evidence"].get(r, {})
        out.append(f"{i}. {e.get('source', '')} {(e.get('ts') or '')[:10]} — \"{(e.get('excerpt') or '')[:200]}\" "
                   f"{e.get('url') or ''}")
    return "\n".join(out) + "\n"


def html_of(b: store.Briefing) -> str:
    head = (f"<h1>Weekly briefing</h1><p class='meta'>{b.period_start:%Y-%m-%d} – {b.period_end:%Y-%m-%d} · "
            f"source {b.source} · every line cites its evidence</p>")
    return render.page("RivalWatch weekly briefing", head + render.sections_html(b.content["sections"], SECTIONS,
                                                                                 b.content["evidence"]))


router = APIRouter(tags=["briefings"])


class BriefIn(BaseModel):
    days: int = Field(7, ge=1, le=92)
    end: datetime | None = None


@router.post("/briefings", status_code=201)
def create_route(body: BriefIn, s: Session = Depends(db), ctx: Ctx = Depends(ctx_of)):
    end = body.end.replace(tzinfo=body.end.tzinfo or UTC) if body.end else None
    return row(build(s, ctx.llm, body.days, end))


@router.get("/briefings")
def list_route(s: Session = Depends(db)):
    return [{k: v for k, v in row(b).items() if k != "content"} for b in
            s.scalars(select(store.Briefing).order_by(store.Briefing.created_at.desc(), store.Briefing.id.desc()))]


@router.get("/briefings/latest")
def latest_route(s: Session = Depends(db)):
    b = s.scalars(select(store.Briefing).order_by(store.Briefing.created_at.desc(), store.Briefing.id.desc()).limit(1)).first()
    if b is None:
        raise HTTPException(404, "no briefing yet - POST /briefings")
    return row(b)


@router.get("/briefings/{bid}")
def get_route(bid: int, s: Session = Depends(db)):
    return row(get_or_404(s, store.Briefing, bid))


@router.get("/briefings/{bid}/export")
def export_route(bid: int, format: Literal["md", "json", "html", "pdf"] = "md", s: Session = Depends(db)):
    b = get_or_404(s, store.Briefing, bid)
    if format == "json":
        return row(b)
    if format == "md":
        return PlainTextResponse(markdown(b), media_type="text/markdown",
                                 headers={"Content-Disposition": f"attachment; filename=briefing-{bid}.md"})
    doc = html_of(b)
    if format == "html":
        return HTMLResponse(doc)
    pdf = render.to_pdf(doc)
    if isinstance(pdf, Err):
        raise HTTPException(503, f"PDF export unavailable ({pdf.reason}); use format=md or html")
    return Response(pdf.value, media_type="application/pdf",
                    headers={"Content-Disposition": f"attachment; filename=briefing-{bid}.pdf"})
