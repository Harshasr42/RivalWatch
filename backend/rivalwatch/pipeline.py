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
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from . import store
from .change_detector import MEANINGFUL, ChangeDetector, review_routing
from .cleaner import clean
from .collector import Collector
from .confidence import profile_confidence
from .config import Settings, load_tuned_params
from .errors import Err, PageStatus
from .extractor import extract
from .llm_client import LLM
from .schema import PROMPT_VERSION, SCHEMA_VERSION, Profile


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
                 bus: EventBus | None = None, collector_factory: Callable[..., Collector] | None = None):
        self.settings = settings
        self.sessions = sessions
        self.llm = llm
        self.bus = bus or EventBus()
        self.collector_factory = collector_factory or (lambda screenshots: Collector(settings, screenshots))
        self.tuned = load_tuned_params(settings.tuned_params_path) if settings.tuned_params_path else None
        self.post_run: list[Callable[[int], object]] = []  # Tier 2 hooks (visual diff, alerts, moves); never fatal

    def params(self, **overrides) -> RunParams:
        p = RunParams(retry_limit=self.settings.retry_limit,
                      reworded_threshold=self.settings.reworded_threshold,
                      pair_threshold=self.settings.pair_threshold,
                      low_confidence_threshold=self.settings.low_confidence_threshold)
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

    def log(self, run_id: int, message: str, level: str = "info", page_id: int | None = None, **data) -> None:
        ev = {"ts": store.now().isoformat(), "level": level, "page_id": page_id, "message": message, "data": data}
        self.bus.emit(run_id, ev)
        with self.sessions() as s:
            s.add(store.RunEvent(run_id=run_id, level=level, page_id=page_id, message=message, data=data))
            s.commit()

    def execute(self, run_id: int, page_ids: list[int] | None = None, params: RunParams | None = None) -> dict:
        """Run every tracked page of the run's company (or the given pages). Always returns stats."""
        params = params or self.params()
        stats = {"attempted": 0, "ok": 0, "unchanged": 0, "collection_failure": 0, "robots_blocked": 0,
                 "extraction_failure": 0, "model_calls": 0, "model_calls_saved": 0, "changes": 0,
                 "meaningful_changes": 0, "page_ms": []}
        status = "done"
        try:
            with self.sessions() as s:
                run = s.get(store.Run, run_id)
                q = select(store.Page.id)
                q = q.where(store.Page.id.in_(page_ids)) if page_ids else \
                    q.where(store.Page.company_id == run.company_id, store.Page.tracked.is_(True))
                ids = list(s.scalars(q.order_by(store.Page.id)))
            self.log(run_id, f"run started: {len(ids)} page(s)", step="run", total=len(ids), page_ids=ids)
            with self.collector_factory(params.screenshots) as collector:
                for i, pid in enumerate(ids, 1):
                    out = self.process_page(collector, pid, run_id, params)
                    stats["attempted"] += 1
                    stats[out.status] += 1
                    stats["model_calls"] += int(out.model_called)
                    stats["model_calls_saved"] += int(out.status == PageStatus.UNCHANGED)
                    stats["page_ms"].append(out.elapsed_ms)
                    stats["changes"] += len(out.changes)
                    self.log(run_id, f"page {i}/{len(ids)}: {out.status}", page_id=pid, step="persist", status=out.status,
                             progress=i / max(1, len(ids)), snapshot_id=out.snapshot_id)
            with self.sessions() as s:
                stats["meaningful_changes"] = len(list(s.scalars(select(store.Change.id).join(
                    store.Snapshot, store.Change.new_snapshot_id == store.Snapshot.id).where(
                    store.Snapshot.run_id == run_id, store.Change.change_type.in_(MEANINGFUL)))))
        except Exception as e:  # a run must never crash the server; the failure is recorded
            status = "failed"
            self.log(run_id, f"run failed: {type(e).__name__}: {e}", level="error", trace=traceback.format_exc())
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
    def process_page(self, collector: Collector, page_id: int, run_id: int, params: RunParams) -> PageOutcome:
        t0 = time.monotonic()
        with self.sessions() as s:
            page = s.get(store.Page, page_id)
            url, kind = page.url, page.kind

        def done(snap: store.Snapshot, out: PageOutcome) -> PageOutcome:
            out.elapsed_ms = int((time.monotonic() - t0) * 1000)
            snap.elapsed_ms = out.elapsed_ms
            with self.sessions() as s:
                s.add(snap)
                s.commit()
                out.snapshot_id = snap.id
            self.log(run_id, f"snapshot #{snap.id} saved ({snap.status})", page_id=page_id, step="snapshot",
                     status=snap.status, snapshot_id=snap.id)
            return out

        base = dict(page_id=page_id, run_id=run_id, url=url, prompt_version=PROMPT_VERSION,
                    schema_version=SCHEMA_VERSION)
        try:
            self.log(run_id, f"collecting {url}", page_id=page_id, step="collect", kind=kind)
            raw = collector.collect(url)
            if isinstance(raw, Err):
                self.log(run_id, f"{raw.kind}: {raw.reason}", level="warn", page_id=page_id, step="collect", status=str(raw.kind))
                return done(store.Snapshot(**base, status=str(raw.kind), reason=raw.reason),
                            PageOutcome(page_id, str(raw.kind)))
            page_clean = clean(raw.value.html)
            self.log(run_id, f"cleaned: {len(page_clean.text)} chars", page_id=page_id, step="clean",
                     chars=len(page_clean.text))
            if not page_clean.text.strip():
                return done(store.Snapshot(**base, status=PageStatus.COLLECTION_FAILURE,
                                           reason="page rendered but no text after cleaning",
                                           screenshot_path=raw.value.screenshot_path),
                            PageOutcome(page_id, PageStatus.COLLECTION_FAILURE))
            common = dict(**base, title=page_clean.title, text=page_clean.text,
                          content_hash=page_clean.content_hash, screenshot_path=raw.value.screenshot_path,
                          fetched_at=raw.value.fetched_at)

            with self.sessions() as s:
                prev = store.latest_profile_snapshot(s, page_id)
            same = bool(prev and prev.content_hash == page_clean.content_hash)
            self.log(run_id, f"sha256 {page_clean.content_hash[:12]}… {'same as' if same else 'differs from'} previous",
                     page_id=page_id, step="hash", hash=page_clean.content_hash, same=same)
            if same:
                self.log(run_id, "unchanged (hash match) - model call skipped", page_id=page_id, step="hash",
                         status=PageStatus.UNCHANGED, skip=True)
                return done(store.Snapshot(**common, status=PageStatus.UNCHANGED, profile=prev.profile,
                                           confidence=prev.confidence, model_id=prev.model_id,
                                           previous_snapshot_id=prev.id),
                            PageOutcome(page_id, PageStatus.UNCHANGED))

            if self.llm is None:
                return done(store.Snapshot(**common, status=PageStatus.EXTRACTION_FAILURE,
                                           reason="GEMINI_API_KEY not set - add it to .env to enable extraction"),
                            PageOutcome(page_id, PageStatus.EXTRACTION_FAILURE))

            self.log(run_id, f"extracting with {self.llm.model_id}", page_id=page_id, step="extract",
                     model_id=self.llm.model_id)
            ex = extract(page_clean.text, url, kind, self.llm, params.retry_limit)
            if ex.rejections:
                self.log(run_id, f"validator rejected {len(ex.rejections)} output(s)", level="warn",
                         page_id=page_id, step="validate", rejections=ex.rejections)
            self.log(run_id, f"validated after {ex.attempts} attempt(s)" if ex.profile is not None else
                     f"extraction failed after {ex.attempts} attempt(s)", page_id=page_id, step="validate",
                     attempts=ex.attempts, ok=ex.profile is not None)
            if ex.profile is None:
                return done(store.Snapshot(**common, status=PageStatus.EXTRACTION_FAILURE, reason=ex.error,
                                           model_id=ex.model_id, attempts=ex.attempts, rejections=ex.rejections,
                                           previous_snapshot_id=prev.id if prev else None),
                            PageOutcome(page_id, PageStatus.EXTRACTION_FAILURE, model_called=True))

            conf = profile_confidence(ex.profile, page_clean.text, ex.attempts, params.retry_limit,
                                      params.confidence_weights, params.low_confidence_threshold)
            snap = store.Snapshot(**common, status=PageStatus.OK, profile=ex.profile.model_dump(),
                                  confidence=conf, model_id=ex.model_id,
                                  embed_model_id=self.llm.embed_model_id if params.mode == "hybrid" else None,
                                  attempts=ex.attempts, rejections=ex.rejections,
                                  previous_snapshot_id=prev.id if prev else None,
                                  sampling=self.llm.sampling() if hasattr(self.llm, "sampling") else None)
            out = done(snap, PageOutcome(page_id, PageStatus.OK, model_called=True))
            if prev:
                out.changes = self._persist_changes(run_id, page_id, prev, snap, ex.profile, conf, params)
            else:
                self.log(run_id, "first snapshot of this page: baseline stored, nothing to compare", page_id=page_id,
                         step="compare", meaningful=0, total=0)
            return out
        except Exception as e:  # recorded as a failure for this page; the run continues
            self.log(run_id, f"internal error: {type(e).__name__}: {e}", level="error", page_id=page_id,
                     trace=traceback.format_exc())
            return done(store.Snapshot(**base, status=PageStatus.COLLECTION_FAILURE,
                                       reason=f"internal error: {type(e).__name__}: {e}"),
                        PageOutcome(page_id, PageStatus.COLLECTION_FAILURE))

    def detector(self, params: RunParams) -> ChangeDetector:
        embed = self.llm.embed if (self.llm and params.mode == "hybrid") else None
        return ChangeDetector(params.mode, embed, params.reworded_threshold, params.pair_threshold)

    def _persist_changes(self, run_id: int, page_id: int, prev: store.Snapshot, snap: store.Snapshot,
                         new_profile: Profile, conf: list[dict], params: RunParams) -> list[int]:
        det = self.detector(params)
        changes = det.detect(Profile.model_validate(prev.profile), new_profile)
        if det.semantic_error:
            self.log(run_id, f"semantic layer unavailable, rule-only used: {det.semantic_error}", level="warn",
                     page_id=page_id, step="compare")
        conf_by = {(c["field"], c["key"]): c["score"] for c in conf}
        ids = []
        with self.sessions() as s:
            for ch in changes:
                top_field = ch.field.split(".")[0]
                key = ch.item_key.split(": ")[0] if ch.field == "pricing_tiers.included" else ch.item_key
                c = conf_by.get((top_field, key))
                status, priority = review_routing(ch.field, ch.change_type)
                row = store.Change(page_id=page_id, old_snapshot_id=prev.id, new_snapshot_id=snap.id,
                                   detection_mode=det.mode, confidence=c,
                                   low_confidence=c is not None and c < params.low_confidence_threshold,
                                   review_status=status, priority=priority,
                                   **ch.to_dict())
                s.add(row)
                s.flush()
                ids.append(row.id)
            s.commit()
        meaningful = sum(1 for c in changes if c.change_type in MEANINGFUL)
        low = sum(1 for c in changes if review_routing(c.field, c.change_type) == ("pending", "low"))
        self.log(run_id, f"{meaningful} meaningful change(s), {low} low-priority for review, "
                         f"{len(changes) - meaningful - low} other", page_id=page_id, step="compare",
                 meaningful=meaningful, total=len(changes))
        return ids
