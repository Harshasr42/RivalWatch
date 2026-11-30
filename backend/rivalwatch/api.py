"""Presentation boundary: FastAPI routes for every Tier 1 feature."""
from __future__ import annotations

import asyncio
import csv
import difflib
import io
import json
import re
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from . import store
from .change_detector import MEANINGFUL
from .config import ROOT, Settings, get_settings
from .discovery import discover, normalize_url
from .errors import Err
from .llm_client import LLM, make_llm
from .pipeline import EventBus, Pipeline
from .scheduler import Monitor
from .schema import Profile

TUNABLE = {"retry_limit": int, "request_delay": float, "reworded_threshold": float, "pair_threshold": float,
           "low_confidence_threshold": float, "mode": str}


def row(obj) -> dict:
    out = {}
    for c in obj.__table__.columns:
        v = getattr(obj, c.key)
        out[c.key] = v.isoformat() if hasattr(v, "isoformat") else v
    return out


def _http_url(v: str) -> str:
    v = v.strip()
    if not re.match(r"^https?://[^\s/]+", v):
        raise ValueError("must be an http(s) URL")
    return v


class CompanyIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    base_url: str
    is_baseline: bool = False
    schedule: Literal["manual", "daily", "weekly"] = "manual"
    _v = field_validator("base_url")(classmethod(lambda cls, v: _http_url(v)))


class CompanyPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    is_baseline: bool | None = None
    schedule: Literal["manual", "daily", "weekly"] | None = None


class PageIn(BaseModel):
    url: str
    kind: str = "other"
    tracked: bool = True
    _v = field_validator("url")(classmethod(lambda cls, v: _http_url(v)))


class PagePatch(BaseModel):
    tracked: bool | None = None
    kind: str | None = None


class RunIn(BaseModel):
    company_id: int
    page_ids: list[int] | None = None


class ReviewIn(BaseModel):
    action: Literal["confirm", "reject"]


def find_spans(text: str, excerpt: str) -> list[list[int]]:
    words = (excerpt or "").split()
    if not words or not text:
        return []
    pat = re.compile(r"\s+".join(re.escape(w) for w in words), re.IGNORECASE)
    return [[m.start(), m.end()] for m in pat.finditer(text)]


def create_app(settings: Settings | None = None, llm: LLM | None = None, collector_factory=None,
               start_scheduler: bool = True, use_env_llm: bool = True) -> FastAPI:
    settings = settings or get_settings()
    sessions = store.make_session_factory(settings.db_url)
    if llm is None and use_env_llm:
        llm = make_llm(settings)
    bus = EventBus()
    pipeline = Pipeline(settings, sessions, llm, bus, collector_factory)
    monitor = Monitor(pipeline)

    @asynccontextmanager
    async def lifespan(_app):
        if start_scheduler:
            monitor.start()
        yield
        monitor.shutdown()

    app = FastAPI(title="RivalWatch API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
                       allow_methods=["*"], allow_headers=["*"])
    app.state.pipeline = pipeline
    app.state.monitor = monitor

    def db():
        with sessions() as s:
            yield s

    def get_or_404(s: Session, model, id_: int):
        obj = s.get(model, id_)
        if obj is None:
            raise HTTPException(404, f"{model.__name__} {id_} not found")
        return obj

    # -- health / settings ---------------------------------------------------------------------
    @app.get("/health")
    def health():
        return {"ok": True, "llm": llm.provider if llm else None}

    @app.get("/settings")
    def get_settings_route():
        p = pipeline.params()
        return {"effective": p.__dict__, "model_id": settings.model_id, "embed_model_id": settings.embed_model_id,
                "max_rpm": settings.max_rpm, "timeout": settings.timeout, "request_delay": settings.request_delay,
                "features": settings.feature_status(),
                "tuned_params": pipeline.tuned or "defaults (tuned_params.json missing or not from gemini)",
                "schedules": monitor.jobs() if start_scheduler else []}

    @app.put("/settings")
    def put_settings(values: dict[str, str | int | float], s: Session = Depends(db)):
        for k, v in values.items():
            if k not in TUNABLE:
                raise HTTPException(422, f"unknown or non-editable setting: {k}")
            try:
                TUNABLE[k](v)
            except (TypeError, ValueError):
                raise HTTPException(422, f"invalid value for {k}") from None
            if k == "mode" and v not in ("rule", "hybrid"):
                raise HTTPException(422, "mode must be rule or hybrid")
            s.merge(store.Setting(key=k, value=str(v)))
        s.commit()
        return pipeline.params().__dict__

    # -- companies -----------------------------------------------------------------------------
    def _unset_baseline(s: Session, keep: int | None = None):
        for c in s.scalars(select(store.Company).where(store.Company.is_baseline.is_(True))):
            if c.id != keep:
                c.is_baseline = False
        s.flush()

    @app.get("/companies")
    def list_companies(s: Session = Depends(db)):
        return [row(c) for c in s.scalars(select(store.Company).order_by(store.Company.is_baseline.desc(),
                                                                         store.Company.name))]

    @app.post("/companies", status_code=201)
    def create_company(body: CompanyIn, s: Session = Depends(db)):
        if body.is_baseline:
            _unset_baseline(s)
        c = store.Company(**body.model_dump())
        s.add(c)
        s.commit()
        monitor.sync() if start_scheduler else None
        return row(c)

    @app.get("/companies/{cid}")
    def get_company(cid: int, s: Session = Depends(db)):
        c = get_or_404(s, store.Company, cid)
        pages = s.scalars(select(store.Page).where(store.Page.company_id == cid).order_by(store.Page.id))
        return {**row(c), "pages": [row(p) for p in pages]}

    @app.patch("/companies/{cid}")
    def patch_company(cid: int, body: CompanyPatch, s: Session = Depends(db)):
        c = get_or_404(s, store.Company, cid)
        data = body.model_dump(exclude_none=True)
        if data.get("is_baseline"):
            _unset_baseline(s, keep=cid)
        for k, v in data.items():
            setattr(c, k, v)
        s.commit()
        monitor.sync() if start_scheduler else None
        return row(c)

    @app.delete("/companies/{cid}", status_code=204)
    def delete_company(cid: int, s: Session = Depends(db)):
        s.delete(get_or_404(s, store.Company, cid))
        s.commit()
        monitor.sync() if start_scheduler else None

    @app.post("/companies/{cid}/discover")
    def discover_pages(cid: int, s: Session = Depends(db)):
        c = get_or_404(s, store.Company, cid)
        res = discover(c.base_url, settings)
        if isinstance(res, Err):
            raise HTTPException(502, res.reason)
        existing = {p.url for p in s.scalars(select(store.Page).where(store.Page.company_id == cid))}
        for d in res.value:
            if d.url not in existing:
                s.add(store.Page(company_id=cid, url=d.url, kind=d.kind, tracked=False, discovered_via=d.source))
        s.commit()
        return [row(p) for p in s.scalars(select(store.Page).where(store.Page.company_id == cid))]

    # -- pages ---------------------------------------------------------------------------------
    @app.post("/companies/{cid}/pages", status_code=201)
    def add_page(cid: int, body: PageIn, s: Session = Depends(db)):
        get_or_404(s, store.Company, cid)
        p = store.Page(company_id=cid, url=normalize_url(body.url), kind=body.kind, tracked=body.tracked,
                       custom=True, discovered_via="custom")
        s.add(p)
        try:
            s.commit()
        except IntegrityError:
            raise HTTPException(409, "page already exists for this company") from None
        return row(p)

    @app.patch("/pages/{pid}")
    def patch_page(pid: int, body: PagePatch, s: Session = Depends(db)):
        p = get_or_404(s, store.Page, pid)
        for k, v in body.model_dump(exclude_none=True).items():
            setattr(p, k, v)
        s.commit()
        return row(p)

    @app.delete("/pages/{pid}", status_code=204)
    def delete_page(pid: int, s: Session = Depends(db)):
        s.delete(get_or_404(s, store.Page, pid))
        s.commit()

    # -- runs + SSE ----------------------------------------------------------------------------
    @app.post("/runs", status_code=202)
    def start_run(body: RunIn, s: Session = Depends(db)):
        get_or_404(s, store.Company, body.company_id)
        run_id = pipeline.create_run(body.company_id, "manual")
        threading.Thread(target=pipeline.execute, args=(run_id, body.page_ids), daemon=True).start()
        return {"run_id": run_id}

    @app.get("/runs")
    def list_runs(limit: int = Query(50, le=500), s: Session = Depends(db)):
        return [row(r) for r in s.scalars(select(store.Run).order_by(store.Run.id.desc()).limit(limit))]

    @app.get("/runs/{rid}")
    def get_run(rid: int, s: Session = Depends(db)):
        r = get_or_404(s, store.Run, rid)
        snaps = s.scalars(select(store.Snapshot).where(store.Snapshot.run_id == rid))
        return {**row(r), "snapshots": [{k: v for k, v in row(x).items() if k not in ("text",)} for x in snaps]}

    @app.get("/runs/{rid}/events")
    async def run_events(rid: int):
        async def gen():
            idx = 0
            while True:
                evs, finished = bus.since(rid, idx)
                for ev in evs:
                    yield {"event": "progress", "data": json.dumps(ev)}
                idx += len(evs)
                if finished and not evs:
                    yield {"event": "done", "data": "{}"}
                    return
                if not finished and idx == 0:
                    with sessions() as s:  # run from a previous process: replay persisted log
                        r = s.get(store.Run, rid)
                        if r is None or r.status != "running":
                            for e in s.scalars(select(store.RunEvent).where(store.RunEvent.run_id == rid)):
                                yield {"event": "progress", "data": json.dumps(row(e))}
                            yield {"event": "done", "data": "{}"}
                            return
                await asyncio.sleep(0.3)
        return EventSourceResponse(gen())

    @app.get("/runlog")
    def runlog(run_id: int | None = None, limit: int = Query(200, le=2000), s: Session = Depends(db)):
        q = select(store.RunEvent).order_by(store.RunEvent.id.desc()).limit(limit)
        if run_id:
            q = q.where(store.RunEvent.run_id == run_id)
        return [row(e) for e in s.scalars(q)]

    # -- snapshots / evidence / diffs ----------------------------------------------------------
    @app.get("/pages/{pid}/snapshots")
    def page_snapshots(pid: int, s: Session = Depends(db)):
        q = select(store.Snapshot).where(store.Snapshot.page_id == pid).order_by(store.Snapshot.id.desc())
        return [{k: v for k, v in row(x).items() if k != "text"} for x in s.scalars(q)]

    @app.get("/snapshots/{sid}")
    def get_snapshot(sid: int, s: Session = Depends(db)):
        return row(get_or_404(s, store.Snapshot, sid))

    @app.get("/snapshots/{sid}/screenshot")
    def screenshot(sid: int, s: Session = Depends(db)):
        snap = get_or_404(s, store.Snapshot, sid)
        path = Path(snap.screenshot_path or "")
        if not snap.screenshot_path or not path.is_file() or settings.screenshot_dir.resolve() not in path.resolve().parents:
            raise HTTPException(404, "no screenshot for this snapshot")
        return FileResponse(path, media_type="image/png")

    @app.get("/snapshots/{sid}/evidence")
    def evidence(sid: int, excerpt: str | None = None, s: Session = Depends(db)):
        """Cleaned text + character spans of each evidence excerpt (or of the given excerpt)."""
        snap = get_or_404(s, store.Snapshot, sid)
        text = snap.text or ""
        items = []
        if excerpt is not None:
            items.append({"field": None, "key": None, "excerpt": excerpt, "spans": find_spans(text, excerpt)})
        elif snap.profile:
            for field, key, it in Profile.model_validate(snap.profile).items():
                items.append({"field": field, "key": key, "excerpt": it.evidence,
                              "spans": find_spans(text, it.evidence)})
        return {"snapshot_id": sid, "url": snap.url, "fetched_at": snap.fetched_at.isoformat(), "text": text,
                "items": items}

    @app.get("/diffs")
    def diff(old: int, new: int, mode: Literal["rule", "hybrid"] = "hybrid", s: Session = Depends(db)):
        a, b = get_or_404(s, store.Snapshot, old), get_or_404(s, store.Snapshot, new)
        text_diff = list(difflib.unified_diff((a.text or "").splitlines(), (b.text or "").splitlines(),
                                              "old", "new", lineterm="", n=1))
        changes = []
        if a.profile and b.profile:
            det = pipeline.detector(pipeline.params(mode=mode))
            changes = [c.to_dict() for c in det.detect(Profile.model_validate(a.profile),
                                                        Profile.model_validate(b.profile))]
        return {"old": old, "new": new, "mode": mode, "text_diff": text_diff, "changes": changes}

    # -- changes + review queue ----------------------------------------------------------------
    def _changes_query(status, company_id, page_id, meaningful):
        q = select(store.Change, store.Page).join(store.Page, store.Change.page_id == store.Page.id)
        if status:
            q = q.where(store.Change.review_status == status)
        if company_id:
            q = q.where(store.Page.company_id == company_id)
        if page_id:
            q = q.where(store.Change.page_id == page_id)
        if meaningful:
            q = q.where(store.Change.change_type.in_(MEANINGFUL))
        return q.order_by(store.Change.priority.desc(), store.Change.id.desc())  # 'normal' before 'low'

    @app.get("/changes")
    def list_changes(status: str | None = None, company_id: int | None = None, page_id: int | None = None,
                     meaningful: bool = False, s: Session = Depends(db)):
        return [{**row(c), "url": p.url, "page_kind": p.kind, "company_id": p.company_id}
                for c, p in s.execute(_changes_query(status, company_id, page_id, meaningful))]

    @app.post("/changes/{chid}/review")
    def review(chid: int, body: ReviewIn, s: Session = Depends(db)):
        c = get_or_404(s, store.Change, chid)
        new = "confirmed" if body.action == "confirm" else "rejected"
        s.add(store.Review(change_id=chid, action=body.action, prev_status=c.review_status, new_status=new))
        c.review_status = new
        s.commit()
        return row(c)

    @app.post("/changes/{chid}/undo")
    def undo(chid: int, s: Session = Depends(db)):
        c = get_or_404(s, store.Change, chid)
        last = s.scalars(select(store.Review).where(store.Review.change_id == chid,
                                                    store.Review.action.in_(["confirm", "reject"]))
                         .order_by(store.Review.id.desc()).limit(1)).first()
        if last is None or last.new_status != c.review_status:
            raise HTTPException(409, "nothing to undo")
        s.add(store.Review(change_id=chid, action="undo", prev_status=c.review_status, new_status=last.prev_status))
        c.review_status = last.prev_status
        last.action = "undone"  # history stays append-only; the undone action is marked, not deleted
        s.commit()
        return row(c)

    @app.get("/reviews")
    def reviews(limit: int = Query(100, le=1000), s: Session = Depends(db)):
        return [row(r) for r in s.scalars(select(store.Review).order_by(store.Review.id.desc()).limit(limit))]

    # -- exports / evaluation ------------------------------------------------------------------
    @app.get("/exports/changes")
    def export_changes(format: Literal["json", "csv"] = "json", company_id: int | None = None,
                       s: Session = Depends(db)):
        rows = [{**row(c), "url": p.url} for c, p in s.execute(_changes_query(None, company_id, None, False))]
        if format == "json":
            return Response(json.dumps(rows, indent=2), media_type="application/json",
                            headers={"Content-Disposition": "attachment; filename=changes.json"})
        buf = io.StringIO()
        if rows:
            w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        return Response(buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=changes.csv"})

    @app.get("/exports/snapshots/{sid}")
    def export_snapshot(sid: int, s: Session = Depends(db)):
        return Response(json.dumps(row(get_or_404(s, store.Snapshot, sid)), indent=2),
                        media_type="application/json",
                        headers={"Content-Disposition": f"attachment; filename=snapshot-{sid}.json"})

    @app.get("/evaluation")
    def evaluation():
        p = ROOT / "evaluation" / "results.json"
        if not p.exists():
            return {"available": False, "hint": "Run: backend\\.venv\\Scripts\\python -m evaluation.evaluate"}
        try:
            return {"available": True, "results": json.loads(p.read_text("utf-8"))}
        except (OSError, json.JSONDecodeError) as e:
            raise HTTPException(500, f"results.json unreadable: {e}") from None

    return app
