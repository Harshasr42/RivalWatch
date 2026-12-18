"""Presentation boundary: FastAPI routes for every Tier 1 feature."""
from __future__ import annotations

import asyncio
import csv
import difflib
import hmac
import io
import json
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from . import alerts, analytics, ask, battlecards, briefing, competitor_discovery, hiring, moves, positioning, store, visual_diff
from .api_util import Ctx, db, get_or_404, row
from .change_detector import MEANINGFUL
from .config import ROOT, Settings, get_settings
from .discovery import discover, normalize_url
from .errors import Err
from .eval_status import evaluation_status
from .external.service import http_for as external_http
from .external.service import refresh as external_refresh
from .external.service import router as external_router
from .ingest import UserSnapshotConnector, discover_competitor_sources
from .ingest.discover import _kind_of
from .ingest.models import CollectionStatus, DiscoveryReport, SourceType
from .llm_client import LLM, make_llm
from .netguard import check_url
from .pipeline import EventBus, Pipeline
from .scheduler import Monitor
from .schema import MAX_WATCHES, Profile, ProfileS4
from .workspace import Workspaces

TUNABLE = {"retry_limit": int, "reworded_threshold": float, "pair_threshold": float,
           "low_confidence_threshold": float, "mode": str}
MAX_SNAPSHOT_CHARS = 5_000_000
CAPTURE_PATH = "/api/snapshots/manual"  # token-authenticated twin of /snapshots/manual for the browser extension
LANE_PAGE_KIND = {SourceType.ATS_JOBS: "careers", SourceType.RSS_CHANGELOG: "changelog"}


def _host(url: str) -> str:
    return urlsplit(url).netloc.lower().removeprefix("www.")


def store_discovered(s: Session, cid: int, report: DiscoveryReport) -> list[store.Page]:
    """Discovered sources become untracked pages (one click in the UI tracks them). Existing URLs are kept as is."""
    existing = {p.url for p in s.scalars(select(store.Page).where(store.Page.company_id == cid))}
    added = []
    for d in report.sources:
        url = normalize_url(d.url) if d.source_type == SourceType.SITEMAP_PAGE else d.url  # API URLs keep their query
        if url in existing:
            continue
        existing.add(url)
        p = store.Page(company_id=cid, url=url, kind=LANE_PAGE_KIND.get(d.source_type, d.kind)[:20], tracked=False,
                       discovered_via=d.kind[:20], source_type=str(d.source_type))
        s.add(p)
        added.append(p)
    s.commit()
    return added


def _http_url(v: str) -> str:
    v = v.strip()
    if not re.match(r"^https?://[^\s/]+", v):
        raise ValueError("must be an http(s) URL")
    r = check_url(v, unresolvable_ok=True)  # SSRF: no private/loopback/metadata targets; fetches re-check
    if isinstance(r, Err):
        raise ValueError(r.reason)
    return v


class CompanyIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    base_url: str
    is_baseline: bool = False
    schedule: Literal["manual", "daily", "weekly"] = "manual"
    discover_sources: bool = False  # probe sitemap / feeds / public ATS boards right away (real workspace only)
    _v = field_validator("base_url")(classmethod(lambda cls, v: _http_url(v)))


class CompanyPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    is_baseline: bool | None = None
    schedule: Literal["manual", "daily", "weekly"] | None = None
    # custom watches: plain questions ("Do they offer SSO on the Starter plan?"), answered from every page as cited
    # facts and diffed like a field. Sent whole; [] clears them.
    watches: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]] | None = \
        Field(default=None, max_length=MAX_WATCHES)


class PageIn(BaseModel):
    url: str
    kind: str = "other"
    tracked: bool = True
    source_type: Literal["web_page", "rss_changelog", "ats_jobs"] = "web_page"
    _v = field_validator("url")(classmethod(lambda cls, v: _http_url(v)))


class ManualSnapshotIn(BaseModel):
    """Pasted page copy or the HTML of a page (uploaded .html, browser capture) + the URL it came from."""
    url: str
    content: str = Field(min_length=1, max_length=MAX_SNAPSHOT_CHARS)
    title: str | None = Field(default=None, max_length=500)
    page_id: int | None = None
    company_id: int | None = None
    _v = field_validator("url")(classmethod(lambda cls, v: _http_url(v)))


class PagePatch(BaseModel):
    tracked: bool | None = None
    kind: str | None = None


class RunIn(BaseModel):
    company_id: int
    page_ids: list[int] | None = None


class ReviewIn(BaseModel):
    action: Literal["confirm", "reject"]


class WorkspaceIn(BaseModel):
    name: Literal["real", "demo"]


def find_spans(text: str, excerpt: str) -> list[list[int]]:
    words = (excerpt or "").split()
    if not words or not text:
        return []
    pat = re.compile(r"\s+".join(re.escape(w) for w in words), re.IGNORECASE)
    return [[m.start(), m.end()] for m in pat.finditer(text)]


def create_app(settings: Settings | None = None, llm: LLM | None = None, collector_factory=None,
               start_scheduler: bool = True, use_env_llm: bool = True, lane_factory=None,
               discover_sources_fn: Callable[[str], DiscoveryReport] | None = None) -> FastAPI:
    settings = settings or get_settings()
    sessions = store.make_session_factory(settings.db_url)
    if llm is None and use_env_llm:
        llm = make_llm(settings)
    bus = EventBus()
    pipeline = Pipeline(settings, sessions, llm, bus, collector_factory, lane_factory)
    pipeline.fail_interrupted_runs()  # a run left `running` by a restart would never finish
    discover_sources_fn = discover_sources_fn or (lambda domain: discover_competitor_sources(
        domain, user_agent=settings.user_agent, delay=settings.request_delay, timeout=min(settings.timeout, 15)))
    real_ctx = Ctx(settings, lambda: llm, lambda: sessions, lambda: "real", lambda: pipeline)
    monitor = Monitor(pipeline, {  # schedules run in the REAL workspace only
        "briefing-weekly": (lambda: weekly_briefing(real_ctx), {"weeks": 1}),
        "external-daily": (lambda: refresh_external(real_ctx), {"days": 1}),
        "alerts-digest": (lambda: send_alert_digest(real_ctx), {"days": 1})}, persist=True)
    spaces = Workspaces(settings, sessions, llm, pipeline)
    ctx = Ctx(settings, spaces.llm, spaces.sessions, lambda: spaces.active, spaces.pipeline, spaces.screenshot_dir)
    pipeline.post_run.append(lambda run_id: after_run(real_ctx, run_id))

    @asynccontextmanager
    async def lifespan(_app):
        if start_scheduler:
            monitor.start()
        yield
        monitor.shutdown()

    app = FastAPI(title="RivalWatch API", version="0.1.0", lifespan=lifespan)
    app.state.pipeline = pipeline
    app.state.monitor = monitor
    app.state.ctx = ctx
    app.state.workspaces = spaces

    @app.middleware("http")
    async def workspace_header(request, call_next):
        resp = await call_next(request)
        resp.headers["X-RivalWatch-Workspace"] = spaces.active
        return resp

    @app.middleware("http")
    async def capture_cors(request: Request, call_next):
        """The capture endpoint is called from the extension / a bookmarklet on any site: open CORS (no cookies are
        used; the bearer token is the credential), including Chrome's private-network preflight for localhost."""
        if request.url.path != CAPTURE_PATH:
            return await call_next(request)
        hdrs = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "POST, OPTIONS",
                "Access-Control-Allow-Headers": "Authorization, Content-Type",
                "Access-Control-Allow-Private-Network": "true", "Access-Control-Max-Age": "600"}
        if request.method == "OPTIONS":
            return Response(status_code=204, headers=hdrs)
        resp = await call_next(request)
        resp.headers.update(hdrs)
        return resp

    def real_only(what: str):
        if spaces.active != "real":
            raise HTTPException(409, f"{what} is disabled in the demo workspace (offline, seeded data). "
                                     "Switch to the real workspace: PUT /workspace {\"name\": \"real\"}")

    # -- workspace switch ----------------------------------------------------------------------
    @app.get("/workspace")
    def get_workspace():
        return {"active": spaces.active, "demo_available": spaces.demo_available(),
                "label": "Sandbox: fictional companies, offline" if spaces.active == "demo" else "Live: public pages only"}

    @app.put("/workspace")
    def put_workspace(body: WorkspaceIn):
        try:
            spaces.switch(body.name)
        except FileNotFoundError as e:
            raise HTTPException(409, str(e)) from None
        return get_workspace()

    @app.get("/preview")
    def preview():
        """Read-only sample from the DEMO workspace for the landing page, whichever workspace is active."""
        if not spaces.demo_available():
            return {"available": False, "hint": r"Build the demo: backend\.venv\Scripts\python -m rivalwatch.demo.seed"}
        with spaces._demo_parts()[0]() as s:
            names = {c.id: c.name for c in s.scalars(select(store.Company))}
            mv = list(s.scalars(select(store.Move).where(store.Move.gate_passed.is_(True))
                                .order_by(store.Move.occurred_at.desc()).limit(40)))
            rank = {"high": 0, "medium": 1, "low": 2}
            mv.sort(key=lambda m: (rank.get(m.significance, 3), -(m.occurred_at.timestamp() if m.occurred_at else 0)))
            prices = s.execute(select(store.Change, store.Page).join(store.Page, store.Change.page_id == store.Page.id)
                               .where(store.Change.price_old.is_not(None), store.Change.price_new.is_not(None))
                               .order_by(store.Change.id.desc()).limit(8)).all()
            brief = s.scalars(select(store.Briefing).order_by(store.Briefing.period_end.desc()).limit(1)).first()
            sections = ((brief.content or {}).get("sections", {}) if brief else {})
            return {
                "available": True,
                "moves": [moves.move_dict(s, m) | {"company": names.get(m.company_id)} for m in mv[:4]],
                "price_moves": [{"company": names.get(p.company_id), "item_key": c.item_key, "price_old": c.price_old,
                                 "price_new": c.price_new, "price_pct": c.price_pct} for c, p in prices],
                "briefing": None if brief is None else {"period_end": brief.period_end.isoformat(),
                                                        "summary": sections.get("summary", [])[:3],
                                                        "actions": sections.get("actions", [])[:2]},
                "counts": {"companies": len(names), "moves": len(mv)},
            }

    # -- health / settings ---------------------------------------------------------------------
    @app.get("/health")
    def health():
        cur = ctx.llm
        try:
            with ctx.sessions()() as s:
                s.execute(text("SELECT 1"))
        except SQLAlchemyError as e:
            return JSONResponse({"ok": False, "db": f"unreachable: {type(e).__name__}"}, status_code=503)
        return {"ok": True, "db": "ok", "llm": cur.provider if cur else None, "workspace": spaces.active}

    @app.get("/settings")
    def get_settings_route():
        p = ctx.pipeline.params()
        return {"effective": p.__dict__, "model_id": settings.model_id, "embed_model_id": settings.embed_model_id,
                "max_rpm": settings.max_rpm, "timeout": settings.timeout, "request_delay": settings.request_delay,
                "features": settings.feature_status(),
                "workspace": spaces.active,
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
        return ctx.pipeline.params().__dict__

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

    def _discover_sources(s: Session, c: store.Company) -> dict:
        """discover_competitor_sources(domain) -> untracked pages. Never raises: a failure is reported, not hidden."""
        try:
            report = discover_sources_fn(c.domain or _host(c.base_url))
        except Exception as e:  # noqa: BLE001 - discovery is best-effort; the company is still created
            return {"ok": False, "error": f"{type(e).__name__}: {e}", "added": [], "sources": [], "skipped": []}
        added = store_discovered(s, c.id, report)
        return {"ok": True, "error": None, "robots_status": report.robots_status,
                "sitemaps_checked": report.sitemaps_checked, "skipped": report.skipped,
                "sources": [d.model_dump(mode="json") for d in report.sources], "added": [row(p) for p in added]}

    @app.post("/companies", status_code=201)
    def create_company(body: CompanyIn, s: Session = Depends(db)):
        host = _host(body.base_url)
        twin = next((x for x in s.scalars(select(store.Company)) if _host(x.base_url) == host), None)
        if twin:
            raise HTTPException(409, f"{twin.name} already tracks {host}. Open it instead of adding a duplicate.")
        if body.is_baseline:
            _unset_baseline(s)
        c = store.Company(**body.model_dump(exclude={"discover_sources"}))
        s.add(c)
        s.commit()
        monitor.sync() if start_scheduler else None
        out = row(c)
        if body.discover_sources and spaces.active == "real":
            out["discovery"] = _discover_sources(s, c)
        return out

    @app.post("/companies/{cid}/sources/discover")
    def discover_sources(cid: int, s: Session = Depends(db)):
        real_only("Source discovery (network)")
        res = _discover_sources(s, get_or_404(s, store.Company, cid))
        if not res["ok"]:
            raise HTTPException(502, f"source discovery failed: {res['error']}")
        return res

    def _latest(s: Session, pid: int) -> dict | None:
        snap = s.scalars(select(store.Snapshot).where(store.Snapshot.page_id == pid)
                         .order_by(store.Snapshot.id.desc()).limit(1)).first()
        if snap is None:
            return None
        return {"id": snap.id, "status": snap.status, "collection_status": snap.collection_status,
                "source_type": snap.source_type, "reason": snap.reason, "fetched_at": snap.fetched_at.isoformat()}

    @app.get("/companies/{cid}")
    def get_company(cid: int, s: Session = Depends(db)):
        c = get_or_404(s, store.Company, cid)
        pages = s.scalars(select(store.Page).where(store.Page.company_id == cid).order_by(store.Page.id))
        return {**row(c), "pages": [{**row(p), "latest": _latest(s, p.id)} for p in pages]}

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

    @app.post("/competitors/suggestions/{sid}")
    def decide_suggestion(sid: int, body: competitor_discovery.Decision, s: Session = Depends(db)):
        sug = competitor_discovery.decide(s, sid, body.action)
        if body.action == "approve" and spaces.active == "real":
            # Approval = the human decision: discover the competitor's sources and track them so extraction runs.
            _discover_sources(s, get_or_404(s, store.Company, sug.company_id))
            for p in s.scalars(select(store.Page).where(store.Page.company_id == sug.company_id, store.Page.tracked.is_(False))):
                p.tracked = True
            s.commit()
            monitor.sync() if start_scheduler else None
        return row(sug)

    @app.post("/companies/{cid}/discover")
    def discover_pages(cid: int, s: Session = Depends(db)):
        real_only("Page discovery (network)")
        c = get_or_404(s, store.Company, cid)
        res = discover(c.base_url, settings, ctx.llm)  # LLM only labels links the keyword map misses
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
        web = body.source_type == "web_page"  # feed / ATS URLs keep their query string (it selects the payload)
        p = store.Page(company_id=cid, url=normalize_url(body.url) if web else body.url.strip(), kind=body.kind,
                       tracked=body.tracked, custom=True, discovered_via="custom", source_type=body.source_type)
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
        real_only("Running the collector")
        get_or_404(s, store.Company, body.company_id)
        run_id = pipeline.create_exclusive_run(body.company_id, "manual")
        if run_id is None:
            raise HTTPException(409, "a run for this company is already in progress; wait for it to finish")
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
            idx = polls = 0
            while True:
                evs, finished = ctx.pipeline.bus.since(rid, idx)
                for ev in evs:
                    yield {"event": "progress", "data": json.dumps(ev)}
                idx += len(evs)
                if finished and not evs:
                    yield {"event": "done", "data": "{}"}
                    return
                if not finished and idx == 0:
                    with ctx.sessions()() as s:  # run from a previous process: replay persisted log
                        r = s.get(store.Run, rid)
                        if r is None or r.status != "running":
                            for e in s.scalars(select(store.RunEvent).where(store.RunEvent.run_id == rid)):
                                yield {"event": "progress", "data": json.dumps(row(e))}
                            yield {"event": "done", "data": "{}"}
                            return
                elif not finished:  # the bus can miss the end of a run (restart, lost thread): the database decides
                    polls += 1
                    if polls % 17 == 0:
                        with ctx.sessions()() as s:
                            r = s.get(store.Run, rid)
                            if r is not None and r.status != "running":
                                yield {"event": "done", "data": "{}"}
                                return
                await asyncio.sleep(0.3)
        # no-transform / no buffering: a proxy that batches the stream makes a finished run look stuck
        return EventSourceResponse(gen(), headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})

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

    def _resolve_page(s: Session, body: ManualSnapshotIn) -> tuple[int, store.Page | None]:
        """(company_id, existing page or None). Explicit page/company first, then exact URL, then the company whose
        domain matches the URL's host."""
        if body.page_id:
            p = get_or_404(s, store.Page, body.page_id)
            return p.company_id, p
        url = normalize_url(body.url)
        q = select(store.Page).where(store.Page.url == url)
        if body.company_id:
            q = q.where(store.Page.company_id == get_or_404(s, store.Company, body.company_id).id)
        if p := s.scalars(q.limit(1)).first():
            return p.company_id, p
        if body.company_id:
            return body.company_id, None
        host = _host(body.url)
        for c in s.scalars(select(store.Company)):
            dom = (c.domain or _host(c.base_url)).lower().removeprefix("www.")
            if host == dom or host.endswith("." + dom):
                return c.id, None
        raise HTTPException(404, f"no company in this workspace matches {host}; add the company first "
                                 "(or pass company_id)")

    def manual_snapshot(body: ManualSnapshotIn, s: Session) -> dict:
        real_only("Manual snapshots")
        cid, page = _resolve_page(s, body)
        doc = UserSnapshotConnector().collect(cid, body.content, source_url=body.url)
        if doc.status != CollectionStatus.FETCHED:
            raise HTTPException(422, f"snapshot not usable: {doc.metadata.get('reason') or doc.status.value}")
        if body.title and not doc.canonical_title:
            doc.canonical_title = body.title.strip()
        if page is None:
            page = store.Page(company_id=cid, url=normalize_url(body.url), kind=_kind_of(body.url) or "other",
                              tracked=False, custom=True, discovered_via="user_snapshot")
            s.add(page)
            s.commit()
        run_id = pipeline.create_run(cid, "manual_snapshot")
        res = pipeline.execute_document(run_id, page.id, doc)
        s.expire_all()
        snap = s.get(store.Snapshot, res["snapshot_id"]) if res.get("snapshot_id") else None
        changes = [{**row(c), "before_snippet": c.before_snippet, "after_snippet": c.after_snippet}
                   for c in s.scalars(select(store.Change).where(store.Change.new_snapshot_id == snap.id))] if snap else []
        return {"run_id": run_id, "page_id": page.id, "company_id": cid, "status": res["status"],
                "snapshot": {k: v for k, v in row(snap).items() if k != "text"} if snap else None,
                "changes": changes, "meaningful_changes": res.get("meaningful_changes", 0)}

    @app.post("/snapshots/manual", status_code=201)
    def manual_snapshot_app(body: ManualSnapshotIn, s: Session = Depends(db)):
        """From the RivalWatch UI: CORS allows only ALLOWED_ORIGINS, and API_TOKEN applies when set."""
        return manual_snapshot(body, s)

    @app.post(CAPTURE_PATH, status_code=201)
    def manual_snapshot_capture(body: ManualSnapshotIn, s: Session = Depends(db),
                                authorization: str | None = Header(default=None)):
        """From the browser-capture extension / bookmarklet: requires `Authorization: Bearer <CAPTURE_TOKEN>`."""
        token = settings.capture_token
        if len(token) < 16:
            raise HTTPException(503, "browser capture is off: set CAPTURE_TOKEN (16+ characters) in .env and restart")
        given = (authorization or "").removeprefix("Bearer ").strip()
        if not hmac.compare_digest(given.encode(), token.encode()):
            raise HTTPException(401, "missing or invalid capture token")
        return manual_snapshot(body, s)

    @app.get("/snapshots/{sid}")
    def get_snapshot(sid: int, s: Session = Depends(db)):
        return row(get_or_404(s, store.Snapshot, sid))

    @app.get("/snapshots/{sid}/screenshot")
    def screenshot(sid: int, s: Session = Depends(db)):
        snap = get_or_404(s, store.Snapshot, sid)
        path = Path(snap.screenshot_path or "")
        if not snap.screenshot_path or not path.is_file() or ctx.screenshot_dir.resolve() not in path.resolve().parents:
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
            det = ctx.pipeline.detector(ctx.pipeline.params(mode=mode))
            changes = [{**c.to_dict(), "before_snippet": c.before_snippet, "after_snippet": c.after_snippet}
                       for c in det.detect(ProfileS4.model_validate(a.profile), ProfileS4.model_validate(b.profile),
                                           b.source_type or "web_page")]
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
        return [{**row(c), "url": p.url, "page_kind": p.kind, "company_id": p.company_id,
                 "before_snippet": c.before_snippet, "after_snippet": c.after_snippet}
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
            results = json.loads(p.read_text("utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            raise HTTPException(500, f"results.json unreadable: {e}") from None
        return {"available": True, "results": results, "status": evaluation_status(p.parent, results)}

    for r in (moves.router, positioning.router, battlecards.router, visual_diff.router, hiring.router,
              briefing.router, alerts.router, ask.router, competitor_discovery.router, external_router, analytics.router):
        app.include_router(r)

    write_limiter = RateLimiter()

    @app.middleware("http")
    async def global_cors(request: Request, call_next):
        """Outermost layer: CORS for ALLOWED_ORIGINS only, then the API_TOKEN check (skipped when it is empty).
        The capture endpoint keeps its own headers and token (incl. private-network preflight)."""
        if request.url.path == CAPTURE_PATH:
            return await call_next(request)
        origin = (request.headers.get("origin") or "").rstrip("/")
        hdrs = {"Access-Control-Allow-Origin": origin, "Vary": "Origin",
                "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
                "Access-Control-Allow-Headers": "Authorization, Content-Type"} if origin in settings.origins else {}
        if request.method == "OPTIONS":
            return Response(status_code=204 if hdrs else 403, headers=hdrs)
        token = settings.api_token
        if token and request.url.path != "/health":
            given = (request.headers.get("authorization") or "").removeprefix("Bearer ").strip()
            if not hmac.compare_digest(given.encode(), token.encode()):
                return Response('{"detail":"missing or invalid API token"}', status_code=401,
                                media_type="application/json", headers=hdrs)
        if settings.rate_limit_per_min and request.method in WRITE_METHODS:
            ip = request.client.host if request.client else "?"
            if token:  # authenticated, so it came through our Next proxy, whose X-Forwarded-For names the browser
                ip = (request.headers.get("x-forwarded-for") or ip).split(",")[0].strip()
            if not write_limiter.allow(ip, settings.rate_limit_per_min):
                return Response('{"detail":"too many write requests; retry in a minute"}', status_code=429,
                                media_type="application/json", headers=hdrs | {"Retry-After": "60"})
        resp = await call_next(request)
        resp.headers.update(hdrs)
        return resp

    return app


WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class RateLimiter:
    """Per-key sliding one-minute window, in memory (single API process)."""

    def __init__(self) -> None:
        self.hits: dict[str, deque[float]] = {}

    def allow(self, key: str, per_min: int) -> bool:
        now = time.monotonic()
        if len(self.hits) > 10_000:  # forget idle keys so the table can't grow without bound
            self.hits = {k: q for k, q in self.hits.items() if q and now - q[-1] < 60}
        q = self.hits.setdefault(key, deque())
        while q and now - q[0] >= 60:
            q.popleft()
        if len(q) >= per_min:
            return False
        q.append(now)
        return True


def after_run(ctx: Ctx, run_id: int) -> dict:
    """Post-run intelligence for the real workspace: visual diffs, change alerts, strategic moves (+ alerts)."""
    out: dict = {}
    with ctx.sessions()() as s:
        out["visual"] = visual_diff.compute_for_run(s, run_id, ctx.screenshot_dir / "diffs")
        ids = list(s.scalars(select(store.Change.id).join(store.Snapshot, store.Change.new_snapshot_id == store.Snapshot.id)
                             .where(store.Snapshot.run_id == run_id, store.Change.change_type.in_(MEANINGFUL))))
        out["change_alerts"] = alerts.on_changes(s, ctx, ids)
        cid = s.get(store.Run, run_id).company_id
        if ids and cid:
            mv = moves.detect(s, ctx.llm, cid)
            out["moves"] = mv["created"]
            out["move_alerts"] = alerts.on_moves(s, ctx, mv["created"])
    if cid and ctx.settings.external_after_run:  # same company's external intelligence (failures = coverage rows)
        out["external"] = refresh_external(ctx, [cid])
    return out


def refresh_external(ctx: Ctx, company_ids: list[int] | None = None) -> dict:
    """External-intelligence refresh (all companies by default). One company's failure never stops the rest."""
    out: dict = {}
    with ctx.sessions()() as s:
        q = select(store.Company)
        if company_ids is not None:
            q = q.where(store.Company.id.in_(company_ids))
        for c in s.scalars(q).all():
            try:
                res = external_refresh(s, c, external_http(ctx, c), ctx)
                out[c.id] = {"new": len(res["new_items"])}
            except Exception as e:  # noqa: BLE001 - recorded, never raised into a run or the scheduler
                s.rollback()
                out[c.id] = {"error": f"{type(e).__name__}: {e}"[:300]}
    return out


def send_alert_digest(ctx: Ctx) -> dict:
    with ctx.sessions()() as s:
        return alerts.send_digest(s, ctx)


def weekly_briefing(ctx: Ctx) -> int:
    """Build the 7-day briefing and send it to the channels configured for alerts (Telegram / email)."""
    with ctx.sessions()() as s:
        b = briefing.build(s, ctx.llm, 7)
        alerts.deliver(ctx, alerts.default_channels(ctx.settings), "Weekly competitor briefing",
                       briefing.markdown(b))
        return b.id

