"""Feature 16 - Ask RivalWatch: retrieval over stored evidence (embeddings kept in SQLite), answers ONLY from the
retrieved excerpts with citations (source + excerpt + date). Says "I don't have evidence for that." when retrieval
finds nothing relevant or the model cannot ground an answer. Without an LLM it returns the matching excerpts only."""
from __future__ import annotations

import hashlib
import logging
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from . import store
from .api_util import Ctx, ctx_of, db
from .change_detector import cosine
from .errors import Err
from .evidence import change_evidence
from .llm_client import LLM
from .llm_tasks import UNTRUSTED_DATA_RULE, run_json_task
from .schema import Profile

log = logging.getLogger("rivalwatch.ask")
VERSION = "ask-p3"  # p2: trust levels, inline [K] marks, change evidence; p3: untrusted-data rule
NO_EVIDENCE = "I don't have evidence for that."
MIN_SIMILARITY = 0.60  # cosine (embedding mode); below -> refuse. Untuned default, reported as such.
MIN_KEYWORD = 0.15  # keyword mode: fraction of question terms present
STOP = set("a an the of for to in on at by is are was were be what which who whom how when does do did has have had "
           "with about and or vs versus their they them it its this that these those our we us my any there".split())


class AnswerOut(BaseModel):
    answer: str
    citations: list[str] = Field(default_factory=list, description="ids like K12 of the excerpts used")
    insufficient_evidence: bool = False


PROMPT = """Answer the question using ONLY the evidence excerpts below. Each excerpt has an id, a trust level, a source
type and a date. Trust "official" = verified on the competitor's own website (a stored snapshot or a detected change);
"third-party" = news / social / other sites, NOT verified on the official site; "workspace" = facts about the companies
and suggested competitors in this RivalWatch workspace (which exist, schedule, pages, last run, status).
- Put the id of each excerpt you rely on inline, right after the sentence it supports, e.g. "... per month [K12]."
  and list every id you used in "citations".
- Prefer official evidence. When a statement rests only on third-party evidence, say it was reported by a third party.
- If the excerpts do not contain the answer, set insufficient_evidence=true and answer "{no}". Never guess or speculate.
- Never use outside knowledge. Mention dates when the answer could change over time.

Question: {q}

""" + UNTRUSTED_DATA_RULE + """
Evidence:
{ev}
"""
MARK = re.compile(r"\[(K\d+(?:\s*,\s*K\d+)*)\]")  # inline marks: [K12] or grouped [K12, K40]
KID = re.compile(r"K\d+")
OFFICIAL_TYPES = ("snapshot", "change")  # official-site evidence -> verified; external -> downgraded (third-party)


def _key(*parts) -> str:
    return hashlib.sha256("\x1f".join(str(p) for p in parts).encode()).hexdigest()


def _chunks(s: Session) -> list[dict]:
    """Every evidenced item of every extracted snapshot + every matched external item."""
    names = {c.id: c.name for c in s.scalars(select(store.Company))}
    out = []
    q = (select(store.Snapshot, store.Page).join(store.Page, store.Snapshot.page_id == store.Page.id)
         .where(store.Snapshot.status == "ok", store.Snapshot.profile.is_not(None)))
    for snap, p in s.execute(q):
        for f, key, it in Profile.model_validate(snap.profile).items():
            if f == "pricing_tiers":
                price = "custom pricing" if it.price is None else f"{it.currency or ''} {it.price:g} per {it.period or '?'}"
                claim = f"plan {it.name}: {price.strip()}; includes {', '.join(it.included) or '-'}"
            elif f == "open_roles":
                claim = "open role: " + ", ".join(x for x in (it.title, it.department, it.location) if x)
            else:
                claim = f"{f.replace('_', ' ')}: {getattr(it, 'value', key)}"
            text = f"{names.get(p.company_id, '?')} ({p.kind} page) {claim}. Evidence: \"{it.evidence}\""
            out.append({"company_id": p.company_id, "source_type": "snapshot", "source_id": snap.id, "field": f,
                        "text": text, "url": p.url, "ts": snap.fetched_at, "key": _key("s", snap.content_hash, f, text)})
    for cid, name in names.items():  # detected changes (official site, both snapshots, not rejected by a reviewer)
        for e in change_evidence(s, cid):
            text = f"{name} - {e.text}. Evidence: \"{e.excerpt}\""
            out.append({"company_id": cid, "source_type": "change", "source_id": e.ref_id, "field": e.field,
                        "text": text, "url": e.url, "ts": e.ts, "key": _key("c", e.ref_id, text)})
    for x in s.scalars(select(store.ExternalItem).where(store.ExternalItem.resolution == "matched",
                                                        store.ExternalItem.review_status != "rejected")):
        text = f"{names.get(x.company_id, '?')} - {x.publisher or x.source}: {x.title}. {x.summary or ''}".strip()
        out.append({"company_id": x.company_id, "source_type": "external", "source_id": x.id, "field": x.event_type,
                    "text": text, "url": x.url, "ts": x.published_at, "key": _key("x", x.id, text)})
    out.extend(_workspace_chunks(s))
    return out


def _workspace_chunks(s: Session) -> list[dict]:
    """Per-competitor summary card (rebuilt from the database on every reindex, so it never goes stale) and one card per
    suggested competitor. Deterministic: no LLM wording, so every claim is a stored fact."""
    out = []
    for c in s.scalars(select(store.Company)):
        pages = list(s.scalars(select(store.Page).where(store.Page.company_id == c.id)))
        tracked = sum(1 for p in pages if p.tracked)
        last = s.scalars(select(store.Run).where(store.Run.company_id == c.id).order_by(store.Run.id.desc()).limit(1)).first()
        n, latest = s.execute(select(func.count(store.Change.id), func.max(store.Change.created_at))
                              .join(store.Page, store.Change.page_id == store.Page.id)
                              .where(store.Page.company_id == c.id, store.Change.review_status != "rejected")).one()
        role = "your own company (baseline)" if c.is_baseline else "a monitored competitor"
        run = f"last run {last.started_at.date().isoformat()} ({last.status})" if last else "no runs yet"
        changes = f"{n} detected changes" + (f", latest {latest.date().isoformat()}" if latest else "")
        text = (f"{c.name} is {role}, website {c.base_url}; schedule {c.schedule}; {tracked} of {len(pages)} pages "
                f"tracked; {run}; {changes}.")
        out.append({"company_id": c.id, "source_type": "workspace", "source_id": c.id, "field": "company", "text": text,
                    "url": c.base_url, "ts": last.started_at if last else c.created_at, "key": _key("w", c.id, text)})
    for g in s.scalars(select(store.CompetitorSuggestion)):
        text = f"{g.name} is a suggested competitor (status {g.status}), website {g.url}: {g.reason}"
        out.append({"company_id": None, "source_type": "workspace", "source_id": g.id, "field": "suggestion", "text": text,
                    "url": g.url, "ts": g.created_at, "key": _key("g", g.id, g.status, text)})
    return out


def reindex(s: Session, llm: LLM | None) -> dict:
    have = dict(s.execute(select(store.EvidenceChunk.key, store.EvidenceChunk.id)).all())
    current = {c["key"]: c for c in _chunks(s)}
    # the index mirrors stored evidence: rows of deleted companies, pages or snapshots must never be cited again
    stale = [i for k, i in have.items() if k not in current]
    for i in range(0, len(stale), 500):
        s.execute(delete(store.EvidenceChunk).where(store.EvidenceChunk.id.in_(stale[i:i + 500])))
    # one profile can list the same item twice (same key): dedupe, and let a concurrent reindex win the race.
    # DO NOTHING, not UPDATE: the key hashes the text, so an existing row is identical and may already be embedded.
    new = [c for k, c in current.items() if k not in have]
    insert = postgresql.insert if s.get_bind().dialect.name == "postgresql" else sqlite.insert
    added = 0
    for i in range(0, len(new), 500):  # stay under SQLite's bound-parameter limit
        added += s.execute(insert(store.EvidenceChunk).values(new[i:i + 500])
                           .on_conflict_do_nothing(index_elements=["key"])).rowcount
    s.commit()  # release the write lock before any network call: embedding must never run inside a write transaction
    embedded, error = 0, None
    if llm is not None:
        todo = [(i, t) for i, t in s.execute(select(store.EvidenceChunk.id, store.EvidenceChunk.text).where(
            store.EvidenceChunk.source_type != "workspace",  # always shown, never scored: no embedding needed
            (store.EvidenceChunk.embedding.is_(None)) | (store.EvidenceChunk.embed_model_id != llm.embed_model_id)))]
        s.rollback()  # end the read transaction too
        for i in range(0, len(todo), 100):
            batch = todo[i:i + 100]
            res = llm.embed([t for _, t in batch])
            if isinstance(res, Err):
                error = res.reason
                break
            for (cid, _), v in zip(batch, res.value, strict=True):  # short write per batch
                s.execute(update(store.EvidenceChunk).where(store.EvidenceChunk.id == cid)
                          .values(embedding=v, embed_model_id=llm.embed_model_id))
            s.commit()
            embedded += len(batch)
    total = len(list(s.scalars(select(store.EvidenceChunk.id))))
    return {"added": added, "removed": len(stale), "embedded": embedded, "total": total, "embed_error": error}


def _terms(t: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", t.lower()) if w not in STOP and len(w) > 1}


WORKSPACE_INTENT = re.compile(r"\b(which|what|list|all|how many|compan\w*|competitors?|rivals?|suggest\w*|potential|"
                              r"schedul\w*|track\w*|monitor\w*|last run|overview|summar\w*|pages?|our|my|we|us|"
                              r"website|site|baseline|product|you|your)\b", re.I)


def _workspace_hits(s: Session, question: str, company_id: int | None) -> list[tuple[float, store.EvidenceChunk]]:
    """Workspace cards (not scored) for questions about the workspace: which competitors exist, their status, schedule,
    last run, or a company named in the question / selected in the UI."""
    q = select(store.EvidenceChunk).where(store.EvidenceChunk.source_type == "workspace")
    if company_id:
        q = q.where(store.EvidenceChunk.company_id == company_id)
    cards = list(s.scalars(q.order_by(store.EvidenceChunk.id)))
    if company_id or WORKSPACE_INTENT.search(question):
        return [(1.0, c) for c in cards]
    ql = question.lower()
    names = {c.id: (c.name or "").lower() for c in s.scalars(select(store.Company))}  # a company deleted mid-request is skipped
    named = [c for c in cards if c.company_id and names.get(c.company_id, "\0") in ql]
    return [(1.0, c) for c in named]


def retrieve(s: Session, llm: LLM | None, question: str, company_id: int | None, k: int = 8) -> tuple[list, str, str | None]:
    q = select(store.EvidenceChunk).where(store.EvidenceChunk.source_type != "workspace")
    if company_id:
        q = q.where(store.EvidenceChunk.company_id == company_id)
    chunks = list(s.scalars(q))
    if llm is not None and chunks and all(c.embedding for c in chunks):
        res = llm.embed([question])
        if not isinstance(res, Err):
            qv = res.value[0]
            scored = sorted(((cosine(qv, c.embedding), c) for c in chunks), key=lambda x: -x[0])[:k]
            return [(round(sc, 4), c) for sc, c in scored if sc >= MIN_SIMILARITY], "embedding", None
        err = res.reason
    else:
        err = None if llm is None else "evidence index not fully embedded yet"
    qt = _terms(question)
    scored = sorted(((len(qt & _terms(c.text)) / max(1, len(qt)), c) for c in chunks), key=lambda x: -x[0])[:k]
    return [(round(sc, 4), c) for sc, c in scored if sc >= MIN_KEYWORD], "keyword", err


def _label(s: Session, c: store.EvidenceChunk) -> str:
    """Human citation label: [Company Pricing, YYYY-MM-DD] (official) or [Company via Publisher, YYYY-MM-DD]."""
    co = s.get(store.Company, c.company_id) if c.company_id else None
    name, day = (co.name if co else "?"), (c.ts.date().isoformat() if c.ts else "undated")
    if c.source_type == "workspace":
        return f"[RivalWatch suggestions, {day}]" if c.field == "suggestion" else f"[{name} workspace, {day}]"
    if c.source_type in OFFICIAL_TYPES:
        src = s.get(store.Snapshot if c.source_type == "snapshot" else store.Change, c.source_id)
        page = s.get(store.Page, src.page_id) if src else None
        return f"[{name} {(page.kind if page else 'page').replace('_', ' ').title()}, {day}]"
    x = s.get(store.ExternalItem, c.source_id)
    return f"[{name} via {(x.publisher or x.source) if x else 'third party'}, {day}]"


def cite(s: Session, sc: float, c: store.EvidenceChunk) -> dict:
    trusted = c.source_type in OFFICIAL_TYPES or c.source_type == "workspace"  # workspace = the user's own stored data
    old = _superseded(s, c)  # a capture that a newer one replaced is history, not the current state of the page
    return {"id": f"K{c.id}", "score": sc, "source_type": c.source_type, "source_id": c.source_id,
            "company_id": c.company_id, "text": c.text, "url": c.url, "date": c.ts.isoformat() if c.ts else None,
            "label": _label(s, c), "verification": "verified" if trusted and not old else "downgraded",
            "third_party": not trusted, "superseded": old}


def _superseded(s: Session, c: store.EvidenceChunk) -> bool:
    snap = s.get(store.Snapshot, c.source_id) if c.source_type == "snapshot" else None
    newest = store.latest_profile_snapshot(s, snap.page_id) if snap else None
    return bool(newest and newest.id != snap.id)


def trust(c: store.EvidenceChunk) -> str:
    return "workspace" if c.source_type == "workspace" else "official" if c.source_type in OFFICIAL_TYPES else "third-party"


def _evidence_level(cits: list[dict]) -> str:
    return "verified" if any(c["verification"] == "verified" for c in cits) else "third_party_only"


GREETING = re.compile(r"^\s*((hi+|hello|hey|yo|good (morning|afternoon|evening)|thanks|thank you)[\s!.,?]*)+$", re.I)
GREETING_REPLY = "Hi! Ask me about a competitor, for example what changed in their pricing or features."


def ask(s: Session, llm: LLM | None, question: str, company_id: int | None = None) -> dict:
    if GREETING.match(question):  # small talk: no evidence needed, no retrieval
        return {"question": question, "retrieval": "none", "retrieval_note": None, "answer": GREETING_REPLY,
                "grounded": False, "insufficient_evidence": False, "citations": []}
    hits, mode, err = retrieve(s, llm, question, company_id)
    hits = _workspace_hits(s, question, company_id) + hits
    base = {"question": question, "retrieval": mode, "retrieval_note": err}
    if not hits:
        return {**base, "answer": NO_EVIDENCE, "grounded": False, "insufficient_evidence": True, "citations": []}
    if llm is None:
        return {**base, "answer": None, "grounded": False, "citations": [cite(s, sc, c) for sc, c in hits[:3]],
                "setup_hint": "Add GEMINI_API_KEY for written answers; the closest stored evidence is shown instead."}
    ids = {f"K{c.id}": (sc, c) for sc, c in hits}
    ev = "\n".join(f"[K{c.id}] ({trust(c)}, {c.source_type}, "
                   f"{c.ts.date() if c.ts else 'undated'}, {c.url}) {c.text}" for _, c in hits)

    def check(v: AnswerOut) -> str | None:
        bad = [x for x in [*v.citations, *KID.findall(" ".join(MARK.findall(v.answer)))] if x not in ids]
        if bad:
            return f"unknown excerpt ids {sorted(set(bad))}; cite only ids from the list"
        if not v.insufficient_evidence and not v.citations:
            return "an answer needs citations (or insufficient_evidence=true)"
        return None

    res = run_json_task(llm, PROMPT.format(q=question, ev=ev, no=NO_EVIDENCE), AnswerOut, VERSION, check=check)
    if res.value is None and res.error and res.error.startswith("model call failed"):
        # the model is unavailable (quota, outage, offline demo): show the matching evidence instead of guessing
        return {**base, "answer": None, "grounded": False, "citations": [cite(s, sc, c) for sc, c in hits[:3]],
                "model_error": res.error}
    if res.value is None or res.value.insufficient_evidence:
        return {**base, "answer": NO_EVIDENCE, "grounded": False, "insufficient_evidence": True, "citations": [],
                "model_error": res.error, "candidates_considered": len(hits)}
    marks = KID.findall(" ".join(MARK.findall(res.value.answer)))
    cits = [cite(s, *ids[x]) for x in dict.fromkeys([*marks, *res.value.citations])]
    label = {c["id"]: c["label"] for c in cits}
    answer = MARK.sub(lambda m: " ".join(dict.fromkeys(label[x] for x in KID.findall(m.group(1)))), res.value.answer)
    if not marks:  # the model listed citations but placed none inline: attach them to the end
        answer = f"{answer.rstrip()} {' '.join(dict.fromkeys(label.values()))}"
    level = _evidence_level(cits)
    return {**base, "answer": answer, "answer_raw": res.value.answer, "grounded": True, "model_id": llm.model_id,
            "evidence_level": level, "citations": cits,
            "caveat": None if level == "verified" else
            "Only third-party signals support this answer; nothing here was verified on the competitor's own site."}


router = APIRouter(tags=["ask"])


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    company_id: int | None = None


@router.post("/ask")
def ask_route(body: AskIn, s: Session = Depends(db), ctx: Ctx = Depends(ctx_of)):
    llm = ctx.llm
    try:
        reindex(s, llm)  # cheap when nothing new; embeddings are cached on disk by content
    except SQLAlchemyError as e:  # answer from the existing index (keyword fallback) instead of failing the request
        s.rollback()
        log.warning("ask: evidence index sync failed, using the existing index", exc_info=True)
        return {**_answer(s, llm, body), "index_error": f"{type(e).__name__}: {e}"}
    return _answer(s, llm, body)


def _answer(s: Session, llm: LLM | None, body: AskIn) -> dict:
    """ask() with failures turned into a useful response: a busy database is 503 (retry), anything else is logged with its
    traceback (so an intermittent 500 can be diagnosed) and reported without leaking internals."""
    try:
        return ask(s, llm, body.question, body.company_id)
    except SQLAlchemyError as e:
        s.rollback()
        log.warning("ask: database error while answering", exc_info=True)
        raise HTTPException(503, "The evidence store is busy. Try the question again in a moment.") from e
    except Exception as e:  # noqa: BLE001 - last line of defence for a user-facing route; the traceback is logged
        s.rollback()
        log.exception("ask: unexpected error")
        raise HTTPException(500, f"Ask failed ({type(e).__name__}). It was logged; try again or pick one company.") from e


@router.post("/ask/reindex")
def reindex_route(s: Session = Depends(db), ctx: Ctx = Depends(ctx_of)):
    try:
        return reindex(s, ctx.llm)
    except SQLAlchemyError as e:
        s.rollback()
        log.warning("ask: reindex failed", exc_info=True)
        raise HTTPException(503, f"evidence index update failed: {type(e).__name__}") from e


@router.get("/ask/examples")
def examples_route(ctx: Ctx = Depends(ctx_of)):
    """Recorded example questions + answers of the demo workspace (empty in the real workspace)."""
    if ctx.workspace() != "demo":
        return []
    import json

    from .workspace import demo_dir

    try:
        return json.loads((demo_dir(ctx.settings) / "ask_examples.json").read_text("utf-8"))
    except (OSError, ValueError):
        return []
