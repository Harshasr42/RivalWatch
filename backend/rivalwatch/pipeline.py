"""The paper's per-page algorithm. Orchestrates Acquisition -> Data -> Intelligence; never raises out of a run.

collect (fail -> collection_failure / robots_blocked, persisted with reason) -> clean -> SHA-256
-> same hash as previous -> persist `unchanged`, skip model
-> extract with schema + evidence -> validate, retry up to n -> still invalid -> extraction_failure
-> snapshot (url, time, text, hash, profile, model id, prompt/schema version)
-> compare with previous -> persist changes (pending human review)
"""
from __future__ import annotations

import threading
import time
import traceback
from collections.abc import Callable
from contextlib import AbstractContextManager, ExitStack, contextmanager
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from . import netguard, store
from .change_detector import (
    BASELINE_NOTE,
    MEANINGFUL,
    NO_CHANGE,
    Change,
    ChangeDetector,
    apply_baseline_limit,
    conf_key,
    drop_partial_capture_artifacts,
    insufficient_baseline,
    review_routing,
    text_backed_only,
    unsupported_custom_pricing,
)
from .cleaner import clean
from .collector import Collector, PoliteDelay, RobotsPolicy
from .confidence import profile_confidence
from .config import Settings, load_tuned_params
from .documents import extract_document
from .errors import Err, PageStatus
from .extractor import PROMPTS, Extraction, extract
from .ingest.base import ConnectorRegistry
from .ingest.connectors.ats import AtsJobsConnector
from .ingest.connectors.feed import RssChangelogConnector
from .ingest.models import CollectionStatus, RawDocument, SourceType, sha256
from .llm_client import LLM
from .schema import MAX_WATCHES, Profile, ProfileS4
from .validator import norm

NO_KEY = "GEMINI_API_KEY not set - add it to .env to enable extraction"
CONNECTOR_LANES = {SourceType.RSS_CHANGELOG, SourceType.ATS_JOBS}  # collected over HTTP, not Playwright


def collection_status_of(err: Err) -> CollectionStatus:
    """Map a Playwright collector failure onto the ingestion CollectionStatus vocabulary."""
    if err.kind == PageStatus.ROBOTS_BLOCKED:
        return CollectionStatus.ROBOTS_DISALLOWED
    if err.reason.startswith("timeout"):
        return CollectionStatus.TIMEOUT
    if err.kind == PageStatus.BLOCKED_BY_SITE or err.reason.startswith(("HTTP ", "browser error", "robots.txt")):
        return CollectionStatus.HTTP_BLOCKED
    return CollectionStatus.PARSE_ERROR


SKIP_MSG = "Manual capture page (user_snapshot) — update via browser extension"


def company_watches(s: Session, page_id: int) -> list[str]:
    """The competitor's custom watch questions (plain text, at most MAX_WATCHES)."""
    page = s.get(store.Page, page_id)
    company = s.get(store.Company, page.company_id) if page else None
    return [q for q in (company.watches or []) if isinstance(q, str) and q.strip()][:MAX_WATCHES] if company else []


def manual_only(s: Session, page_id: int, lane: str | None) -> bool:
    """A page only the browser extension / manual snapshot can update: its lane is user_snapshot, or robots.txt /
    the site's bot protection blocks us and its latest valid snapshot is a user capture.
    Server runs skip it instead of re-fetching."""
    if lane == SourceType.USER_SNAPSHOT:
        return True
    prev = store.latest_profile_snapshot(s, page_id)
    return bool(prev and prev.source_type == SourceType.USER_SNAPSHOT and s.scalars(
        select(store.Snapshot.id).where(store.Snapshot.page_id == page_id,
                                        store.Snapshot.status.in_(
                                            (PageStatus.ROBOTS_BLOCKED, PageStatus.BLOCKED_BY_SITE))).limit(1)).first())


def http_lanes(settings: Settings) -> AbstractContextManager[ConnectorRegistry]:
    """Feed + ATS connectors on one polite httpx client (robots for our UA, per-host delay), closed after the run."""
    @contextmanager
    def cm():
        with netguard.client(timeout=settings.timeout) as http:  # SSRF guard on every request and redirect hop
            robots = RobotsPolicy(settings.user_agent, min(settings.timeout, 15), client=http)
            delay = PoliteDelay(settings.request_delay)
            reg = ConnectorRegistry()
            reg.register(RssChangelogConnector(http, robots, delay))
            reg.register(AtsJobsConnector(http, robots, delay))
            yield reg
    return cm()


class EventBus:
    """In-memory per-run event lists for SSE; events are also persisted to run_events."""

    def __init__(self):
        self._events: dict[int, list[dict]] = {}
        self._done: set[int] = set()
        self._lock = threading.Lock()

    def emit(self, run_id: int, ev: dict) -> None:
        with self._lock:
            self._events.setdefault(run_id, []).append(ev)

    def finish(self, run_id: int) -> None:
        with self._lock:
            self._done.add(run_id)

    def since(self, run_id: int, idx: int) -> tuple[list[dict], bool]:
        with self._lock:
            evs = self._events.get(run_id, [])
            return evs[idx:], run_id in self._done


@dataclass
class RunParams:
    retry_limit: int
    mode: str = "hybrid"
    reworded_threshold: float = 0.88
    pair_threshold: float = 0.70
    low_confidence_threshold: float = 0.6
    confidence_weights: dict | None = None
    screenshots: bool = True
    extraction_version: str = "p4"  # extractor.PROMPTS key

    @property
    def versions(self) -> dict:
        return {"prompt_version": self.extraction_version, "schema_version": PROMPTS[self.extraction_version][2]}


@dataclass
class PageOutcome:
    page_id: int
    status: str
    snapshot_id: int | None = None
    model_called: bool = False
    changes: list[int] = field(default_factory=list)
    elapsed_ms: int = 0


class Pipeline:
    def __init__(self, settings: Settings, sessions: sessionmaker[Session], llm: LLM | None,
                 bus: EventBus | None = None, collector_factory: Callable[..., Collector] | None = None,
                 lane_factory: Callable[[], AbstractContextManager[ConnectorRegistry]] | None = None):
        self.settings = settings
        self.sessions = sessions
        self.llm = llm
        self.bus = bus or EventBus()
        self.collector_factory = collector_factory or (lambda screenshots: Collector(settings, screenshots))
        self.lane_factory = lane_factory or (lambda: http_lanes(settings))
        self.tuned = load_tuned_params(settings.tuned_params_path) if settings.tuned_params_path else None
        self.post_run: list[Callable[[int], object]] = []  # Tier 2 hooks (visual diff, alerts, moves); never fatal
        self._run_lock = threading.Lock()

    def params(self, **overrides) -> RunParams:
        p = RunParams(retry_limit=self.settings.retry_limit,
                      reworded_threshold=self.settings.reworded_threshold,
                      pair_threshold=self.settings.pair_threshold,
                      low_confidence_threshold=self.settings.low_confidence_threshold,
                      extraction_version=self.settings.extraction_version)
        if self.tuned:  # evaluation/tuned_params.json (tuning split only), then per-install DB overrides
            p.reworded_threshold = self.tuned["reworded_threshold"]
            p.pair_threshold = self.tuned["pair_threshold"]
            p.confidence_weights = self.tuned["weights"]
        with self.sessions() as s:
            for row in s.scalars(select(store.Setting)):
                if hasattr(p, row.key):
                    cur = getattr(p, row.key)
                    setattr(p, row.key, type(cur)(row.value) if cur is not None else row.value)
        for k, v in overrides.items():
            setattr(p, k, v)
        return p

    # ------------------------------------------------------------------------------------------
    def create_run(self, company_id: int | None, trigger: str = "manual", attempt: int = 0) -> int:
        with self.sessions() as s:
            run = store.Run(company_id=company_id, trigger=trigger, attempt=attempt)
            s.add(run)
            s.commit()
            return run.id

    def create_exclusive_run(self, company_id: int, trigger: str = "manual", attempt: int = 0) -> int | None:
        """A new run, or None while another run of this company is still running (overlapping runs would diff
        against the same previous snapshot and store every change twice)."""
        with self._run_lock:
            with self.sessions() as s:
                if s.scalars(select(store.Run.id).where(store.Run.company_id == company_id,
                                                        store.Run.status == "running").limit(1)).first():
                    return None
            return self.create_run(company_id, trigger, attempt)

    def fail_interrupted_runs(self) -> int:
        """At startup no run can still be going: a `running` row was cut off by a restart. Mark it failed."""
        with self.sessions() as s:
            runs = list(s.scalars(select(store.Run).where(store.Run.status == "running")))
            for r in runs:
                r.status, r.finished_at = "failed", store.now()
                s.add(store.RunEvent(run_id=r.id, level="error", message="run interrupted by a server restart",
                                     data={"step": "run", "status": "failed"}))
            s.commit()
            return len(runs)

    def log(self, run_id: int, message: str, level: str = "info", page_id: int | None = None, **data) -> None:
        ev = {"ts": store.now().isoformat(), "level": level, "page_id": page_id, "message": message, "data": data}
        self.bus.emit(run_id, ev)
        with self.sessions() as s:
            s.add(store.RunEvent(run_id=run_id, level=level, page_id=page_id, message=message, data=data))
            s.commit()

    def execute(self, run_id: int, page_ids: list[int] | None = None, params: RunParams | None = None) -> dict:
        """Run every tracked page of the run's company (or the given pages). Always returns stats."""
        params = params or self.params()
        stats = self._new_stats()
        status = "done"
        try:
            with self.sessions() as s:
                run = s.get(store.Run, run_id)
                q = select(store.Page.id)
                q = q.where(store.Page.id.in_(page_ids)) if page_ids else \
                    q.where(store.Page.company_id == run.company_id, store.Page.tracked.is_(True))
                ids = list(s.scalars(q.order_by(store.Page.id)))
                rows = s.execute(select(store.Page.id, store.Page.source_type, store.Page.url)
                                 .where(store.Page.id.in_(ids))).all()
                lane_of = {r.id: r.source_type for r in rows}
                url_of = {r.id: r.url for r in rows}
                skip = {pid for pid in ids if manual_only(s, pid, lane_of.get(pid))}
            self.log(run_id, f"run started: {len(ids)} page(s)", step="run", total=len(ids), page_ids=ids)
            with ExitStack() as stack:  # open Playwright / the HTTP lanes only when a page needs them
                via_lane = [lane_of.get(i) in CONNECTOR_LANES for i in ids if i not in skip]
                collector = stack.enter_context(self.collector_factory(params.screenshots)) \
                    if not all(via_lane) else None
                lanes = stack.enter_context(self.lane_factory()) if any(via_lane) else None
                for i, pid in enumerate(ids, 1):
                    if pid in skip:  # no server fetch, no snapshot: history and diff baseline stay as they are
                        stats["skipped"] += 1
                        self.log(run_id, SKIP_MSG, page_id=pid, step="collect", status="skipped", skip=True,
                                 url=url_of.get(pid))
                        self.log(run_id, f"page {i}/{len(ids)}: skipped", page_id=pid, step="persist", status="skipped",
                                 progress=i / max(1, len(ids)))
                        continue
                    out = self.process_page(collector, pid, run_id, params, lanes)
                    self._count(stats, out)
                    self.log(run_id, f"page {i}/{len(ids)}: {out.status}", page_id=pid, step="persist", status=out.status,
                             progress=i / max(1, len(ids)), snapshot_id=out.snapshot_id)
            self._count_meaningful(stats, run_id)
        except Exception as e:  # a run must never crash the server; the failure is recorded
            status = "failed"
            self.log(run_id, f"run failed: {type(e).__name__}: {e}", level="error", trace=traceback.format_exc())
        return self._finish(run_id, status, stats)

    @staticmethod
    def _new_stats() -> dict:
        return {"attempted": 0, "skipped": 0, "ok": 0, "unchanged": 0, "collection_failure": 0, "robots_blocked": 0,
                "blocked_by_site": 0, "extraction_failure": 0, "model_calls": 0, "model_calls_saved": 0, "changes": 0,
                "meaningful_changes": 0, "page_ms": []}

    @staticmethod
    def _count(stats: dict, out: PageOutcome) -> None:
        stats["attempted"] += 1
        stats[out.status] += 1
        stats["model_calls"] += int(out.model_called)
        stats["model_calls_saved"] += int(out.status == PageStatus.UNCHANGED)
        stats["page_ms"].append(out.elapsed_ms)
        stats["changes"] += len(out.changes)

    def _count_meaningful(self, stats: dict, run_id: int) -> None:
        with self.sessions() as s:
            stats["meaningful_changes"] = len(list(s.scalars(select(store.Change.id).join(
                store.Snapshot, store.Change.new_snapshot_id == store.Snapshot.id).where(
                store.Snapshot.run_id == run_id, store.Change.change_type.in_(MEANINGFUL)))))

    def execute_document(self, run_id: int, page_id: int, doc: RawDocument, params: RunParams | None = None) -> dict:
        """One user-supplied document (manual snapshot / browser capture) through clean -> extract -> diff -> gate.
        Same per-page path and post-run hooks as a collected page; returns stats + the snapshot id."""
        params = params or self.params()
        stats, status, out = self._new_stats(), "done", None
        try:
            with self.sessions() as s:
                kind = s.get(store.Page, page_id).kind
            self.log(run_id, f"manual snapshot: 1 page ({doc.source_type.value})", step="run", total=1, page_ids=[page_id])
            base = dict(page_id=page_id, run_id=run_id, url=doc.source_url, **params.versions)
            out = self._analyse_document(run_id, page_id, kind, doc, base, self._saver(run_id, page_id, time.monotonic()),
                                         params)
            self._count(stats, out)
            self.log(run_id, f"page 1/1: {out.status}", page_id=page_id, step="persist", status=out.status, progress=1.0,
                     snapshot_id=out.snapshot_id)
            self._count_meaningful(stats, run_id)
        except Exception as e:  # recorded, never raised to the API
            status = "failed"
            self.log(run_id, f"run failed: {type(e).__name__}: {e}", level="error", trace=traceback.format_exc())
        stats = self._finish(run_id, status, stats)
        return {**stats, "snapshot_id": out.snapshot_id if out else None, "status": out.status if out else status}

    def _finish(self, run_id: int, status: str, stats: dict) -> dict:
        with self.sessions() as s:
            run = s.get(store.Run, run_id)
            run.status, run.finished_at, run.stats = status, store.now(), stats
            s.commit()
        for hook in self.post_run if status == "done" else []:
            try:
                self.log(run_id, "post-run intelligence", step="intelligence", result=hook(run_id))
            except Exception as e:  # Tier 2 failures are logged, never fail the run
                self.log(run_id, f"post-run step failed: {type(e).__name__}: {e}", level="warn",
                         trace=traceback.format_exc())
        self.log(run_id, f"run {status}", level="info" if status == "done" else "error", step="run", status=status,
                 stats=stats)
        self.bus.finish(run_id)
        return stats

    # ------------------------------------------------------------------------------------------
    def process_page(self, collector: Collector | None, page_id: int, run_id: int, params: RunParams,
                     lanes: ConnectorRegistry | None = None) -> PageOutcome:
        t0 = time.monotonic()
        with self.sessions() as s:
            page = s.get(store.Page, page_id)
            url, kind, lane, company_id = page.url, page.kind, page.source_type or SourceType.WEB_PAGE, page.company_id
        done = self._saver(run_id, page_id, t0)
        base = dict(page_id=page_id, run_id=run_id, url=url, **params.versions, source_type=str(lane))
        try:
            self.log(run_id, f"collecting {url}", page_id=page_id, step="collect", kind=kind, lane=str(lane))
            if lane in CONNECTOR_LANES:
                doc = lanes.collect(company_id, SourceType(lane), url)
                return self._analyse_document(run_id, page_id, kind, doc, base, done, params)
            raw = collector.collect(url)
            if isinstance(raw, Err):
                self.log(run_id, f"{raw.kind}: {raw.reason}", level="warn", page_id=page_id, step="collect", status=str(raw.kind))
                return done(store.Snapshot(**base, status=str(raw.kind), reason=raw.reason,
                                           collection_status=collection_status_of(raw)),
                            PageOutcome(page_id, str(raw.kind)))
            page_clean = clean(raw.value.html)
            self.log(run_id, f"cleaned: {len(page_clean.text)} chars", page_id=page_id, step="clean",
                     chars=len(page_clean.text))
            if not page_clean.text.strip():
                return done(store.Snapshot(**base, status=PageStatus.COLLECTION_FAILURE,
                                           reason="page rendered but no text after cleaning",
                                           collection_status=CollectionStatus.PARSE_ERROR,
                                           screenshot_path=raw.value.screenshot_path),
                            PageOutcome(page_id, PageStatus.COLLECTION_FAILURE))
            common = dict(**base, title=page_clean.title, text=page_clean.text, collection_status=CollectionStatus.FETCHED,
                          content_hash=page_clean.content_hash, screenshot_path=raw.value.screenshot_path,
                          fetched_at=raw.value.fetched_at)

            def run_extract(watches: list[str]) -> Extraction:
                if self.llm is None:
                    return Extraction(None, 0, error=NO_KEY)
                return extract(page_clean.text, url, kind, self.llm, params.retry_limit, watches,
                               params.extraction_version)
            return self._analyse(run_id, page_id, common, run_extract, done, params)
        except Exception as e:  # recorded as a failure for this page; the run continues
            self.log(run_id, f"internal error: {type(e).__name__}: {e}", level="error", page_id=page_id,
                     trace=traceback.format_exc())
            return done(store.Snapshot(**base, status=PageStatus.COLLECTION_FAILURE,
                                       reason=f"internal error: {type(e).__name__}: {e}"),
                        PageOutcome(page_id, PageStatus.COLLECTION_FAILURE))

    def _saver(self, run_id: int, page_id: int, t0: float) -> Callable[..., PageOutcome]:
        def done(snap: store.Snapshot, out: PageOutcome,
                 with_rows: Callable[[Session, store.Snapshot], list[int]] | None = None) -> PageOutcome:
            """Save the snapshot and (with_rows) its change rows in ONE transaction: if the changes can't be
            written, the snapshot isn't either, so the next run still diffs against the older one."""
            out.elapsed_ms = int((time.monotonic() - t0) * 1000)
            snap.elapsed_ms = out.elapsed_ms
            with self.sessions() as s:
                s.add(snap)
                s.flush()
                if with_rows is not None:
                    out.changes = with_rows(s, snap)
                s.commit()
                out.snapshot_id = snap.id
            self.log(run_id, f"snapshot #{snap.id} saved ({snap.status})", page_id=page_id, step="snapshot",
                     status=snap.status, snapshot_id=snap.id)
            return out
        return done

    def _analyse_document(self, run_id: int, page_id: int, kind: str, doc: RawDocument, base: dict, done,
                          params: RunParams) -> PageOutcome:
        """A connector / user-snapshot RawDocument through the same hash -> extract -> diff path as a web page."""
        base = {**base, "source_type": str(doc.source_type), "collection_status": str(doc.status)}
        if doc.status != CollectionStatus.FETCHED or not doc.clean_markdown.strip():
            status = PageStatus.ROBOTS_BLOCKED if doc.status == CollectionStatus.ROBOTS_DISALLOWED \
                else PageStatus.COLLECTION_FAILURE
            reason = doc.metadata.get("reason") or f"{doc.status.value}: no text"
            self.log(run_id, f"{doc.status.value}: {reason}", level="warn", page_id=page_id, step="collect",
                     status=str(status))
            return done(store.Snapshot(**base, status=status, reason=reason), PageOutcome(page_id, status))
        self.log(run_id, f"cleaned: {len(doc.clean_markdown)} chars ({doc.source_type.value})", page_id=page_id,
                 step="clean", chars=len(doc.clean_markdown))
        common = dict(**base, title=doc.canonical_title or None, text=doc.clean_markdown,
                      content_hash=sha256(doc.clean_markdown), fetched_at=doc.collected_at)
        return self._analyse(run_id, page_id, common,
                             lambda w: extract_document(doc, self.llm, kind, params.retry_limit, w), done, params)

    def _analyse(self, run_id: int, page_id: int, common: dict, run_extract: Callable[[list[str]], Extraction], done,
                 params: RunParams) -> PageOutcome:
        with self.sessions() as s:
            prev = store.latest_profile_snapshot(s, page_id)
            watches = company_watches(s, page_id)
        if watches:  # a new / edited watch question must reach the model even when the page text is unchanged
            common["content_hash"] = sha256(common["content_hash"] + "\nwatches:" + "\n".join(sorted(watches)))
        content_hash = common["content_hash"]
        same = bool(prev and prev.content_hash == content_hash)
        self.log(run_id, f"sha256 {content_hash[:12]}… {'same as' if same else 'differs from'} previous",
                 page_id=page_id, step="hash", hash=content_hash, same=same)
        if same:
            self.log(run_id, "unchanged (hash match) - model call skipped", page_id=page_id, step="hash",
                     status=PageStatus.UNCHANGED, skip=True)
            return done(store.Snapshot(**common, status=PageStatus.UNCHANGED, profile=prev.profile,
                                       confidence=prev.confidence, model_id=prev.model_id,
                                       previous_snapshot_id=prev.id),
                        PageOutcome(page_id, PageStatus.UNCHANGED))

        if self.llm is not None:
            self.log(run_id, f"extracting with {self.llm.model_id}", page_id=page_id, step="extract",
                     model_id=self.llm.model_id)
        ex = run_extract(watches)
        if ex.profile is None and ex.attempts == 0:  # never reached the model (no key, nothing to extract)
            return done(store.Snapshot(**common, status=PageStatus.EXTRACTION_FAILURE, reason=ex.error),
                        PageOutcome(page_id, PageStatus.EXTRACTION_FAILURE))
        if ex.rejections:
            self.log(run_id, f"validator rejected {len(ex.rejections)} output(s)", level="warn",
                     page_id=page_id, step="validate", rejections=ex.rejections)
        self.log(run_id, f"validated after {ex.attempts} attempt(s)" if ex.profile is not None else
                 f"extraction failed after {ex.attempts} attempt(s)", page_id=page_id, step="validate",
                 attempts=ex.attempts, ok=ex.profile is not None, **ex.meta)
        if ex.profile is None:
            return done(store.Snapshot(**common, status=PageStatus.EXTRACTION_FAILURE, reason=ex.error,
                                       model_id=ex.model_id, attempts=ex.attempts, rejections=ex.rejections,
                                       extraction_meta=ex.meta,
                                       previous_snapshot_id=prev.id if prev else None),
                        PageOutcome(page_id, PageStatus.EXTRACTION_FAILURE, model_called=True))

        conf = profile_confidence(ex.profile, common["text"], max(1, ex.attempts), params.retry_limit,
                                  params.confidence_weights, params.low_confidence_threshold)
        hybrid = params.mode == "hybrid" and self.llm is not None
        snap = store.Snapshot(**common, status=PageStatus.OK, profile=ex.profile.model_dump(),
                              confidence=conf, model_id=ex.model_id,
                              embed_model_id=self.llm.embed_model_id if hybrid else None,
                              attempts=ex.attempts, rejections=ex.rejections, extraction_meta=ex.meta,
                              previous_snapshot_id=prev.id if prev else None,
                              sampling=self.llm.sampling() if ex.attempts and hasattr(self.llm, "sampling") else None)
        outcome = PageOutcome(page_id, PageStatus.OK, model_called=ex.attempts > 0)
        if prev:  # detect first (may call the embedder), then write snapshot + changes together
            det, changes, conf_by = self._detect_changes(run_id, page_id, prev, ex.profile, conf, params, watches,
                                                         common.get("source_type") or "web_page", common["text"])
            out = done(snap, outcome, lambda s, new: self._write_changes(s, det, changes, conf_by, page_id, prev, new,
                                                                         params))
            self._log_changes(run_id, page_id, changes)
        else:
            out = done(snap, outcome)
            self.log(run_id, "first snapshot of this page: baseline stored, nothing to compare", page_id=page_id,
                     step="compare", meaningful=0, total=0)
        return out

    def detector(self, params: RunParams) -> ChangeDetector:
        embed = self.llm.embed if (self.llm and params.mode == "hybrid") else None
        return ChangeDetector(params.mode, embed, params.reworded_threshold, params.pair_threshold)

    def _detect_changes(self, run_id: int, page_id: int, prev: store.Snapshot, new_profile: Profile, conf: list[dict],
                        params: RunParams, watches: list[str] | None, source_type: str, new_text: str):
        det = self.detector(params)
        old = ProfileS4.model_validate(prev.profile)  # s4 superset: s3 snapshots load too
        asked = {norm(q) for q in watches or []}  # a question the user deleted is not a "Removed" change
        old.watches = [w for w in old.watches if norm(w.question) in asked]
        conf_by = {(c["field"], c["key"]): c["score"] for c in conf}
        changes = det.detect(old, new_profile, source_type, conf_by)
        new_len, prev_len = len(new_text), len(prev.text or "")
        changes, missed = text_backed_only(changes, prev.text or "", new_text)
        if missed:
            self.log(run_id, f"{missed} item(s) still on the page word for word were not reported as Added or Removed "
                             "(the extraction missed them, the page did not change)", level="warn", page_id=page_id,
                     step="compare")
        if unsupported_custom_pricing(changes, new_text, conf_by):
            self.log(run_id, "a price disappeared but the page never says 'contact sales' or 'custom': marked unverified "
                             "(no alert, not used for moves); check the capture", level="warn", page_id=page_id,
                     step="compare")
        changes, dropped = drop_partial_capture_artifacts(changes, prev_len, new_len)
        if dropped and new_len < prev_len:
            self.log(run_id, f"partial capture: this copy has {new_len:,} characters, the previous one {prev_len:,}. "
                             f"{dropped} item(s) missing from it were not reported as Removed. Capture the page again "
                             "once it has fully loaded.", level="warn", page_id=page_id, step="compare")
        elif dropped:
            self.log(run_id, f"the previous copy was partial ({prev_len:,} characters vs {new_len:,} now). {dropped} "
                             "item(s) new in this copy were not reported as Added; this copy is the baseline for the next "
                             "comparison.", level="warn", page_id=page_id, step="compare")
        if insufficient_baseline(prev_len, new_len, prev.source_type):
            changes = apply_baseline_limit(changes, conf_by)
            self.log(run_id, f"insufficient baseline: the previous copy has {prev_len:,} characters (a summary or partial "
                             f"capture), this one {new_len:,}. Nothing is reported as Removed; the current values stand "
                             "and the comparison is unverified (no alerts or moves).", level="warn", page_id=page_id,
                     step="compare")
            if not any(c.change_type in MEANINGFUL for c in changes):
                changes = det.annotate([Change("*", NO_CHANGE, "*", detail=BASELINE_NOTE)], source_type)
        if not changes:
            changes = det.annotate([Change("*", NO_CHANGE, "*", detail="nothing reportable after checking the page text")],
                                   source_type)
        if det.semantic_error:
            self.log(run_id, f"semantic layer unavailable, rule-only used: {det.semantic_error}", level="warn",
                     page_id=page_id, step="compare")
        return det, changes, conf_by

    @staticmethod
    def _write_changes(s: Session, det: ChangeDetector, changes: list, conf_by: dict, page_id: int,
                       prev: store.Snapshot, snap: store.Snapshot, params: RunParams) -> list[int]:
        rows = []
        # the same meaningful change must not reappear on later runs (the extractor may phrase an item differently):
        # a change already recorded for this page, whatever its review status, is not recorded again
        seen = {(f, t, k, o, n) for f, t, k, o, n in s.execute(select(store.Change.field, store.Change.change_type,
                                                                     store.Change.item_key, store.Change.old_value,
                                                                     store.Change.new_value)
                                                               .where(store.Change.page_id == page_id))}
        for ch in changes:
            d = ch.to_dict()
            ident = (d["field"], d["change_type"], d["item_key"], d["old_value"], d["new_value"])
            if d["change_type"] != NO_CHANGE and ident in seen:
                continue
            seen.add(ident)
            c = conf_by.get(conf_key(ch))
            status, priority = review_routing(ch.field, ch.change_type)
            rows.append(store.Change(page_id=page_id, old_snapshot_id=prev.id, new_snapshot_id=snap.id,
                                     detection_mode=det.mode, confidence=c,
                                     low_confidence=c is not None and c < params.low_confidence_threshold,
                                     review_status=status, priority=priority, **d))
        s.add_all(rows)
        s.flush()
        return [r.id for r in rows]

    def _log_changes(self, run_id: int, page_id: int, changes: list) -> None:
        meaningful = sum(1 for c in changes if c.change_type in MEANINGFUL)
        low = sum(1 for c in changes if review_routing(c.field, c.change_type) == ("pending", "low"))
        self.log(run_id, f"{meaningful} meaningful change(s), {low} low-priority for review, "
                         f"{len(changes) - meaningful - low} other", page_id=page_id, step="compare",
                 meaningful=meaningful, total=len(changes))
