"""Scheduled monitoring: manual | daily | weekly per company, with retry + exponential backoff, plus app-wide
jobs (weekly briefing, daily external-intelligence refresh) registered by the API."""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select

from . import store
from .pipeline import Pipeline

INTERVALS = {"daily": {"days": 1}, "weekly": {"weeks": 1}}
MAX_RETRIES = 3
BACKOFF_BASE_MIN = 5  # 5, 10, 20 minutes


_active: Monitor | None = None  # the started Monitor: persisted jobs reference module functions, not bound methods


def _run_company(company_id: int, attempt: int = 0) -> None:
    if _active is not None:
        _active.job(company_id, attempt)


def _run_app_job(job_id: str) -> None:
    entry = _active.app_jobs.get(job_id) if _active is not None else None
    if entry is None:
        return
    try:
        entry[0]()
    except Exception:  # noqa: BLE001 - a failing app job must not stop the scheduler; it is logged
        logging.getLogger("rivalwatch.scheduler").exception("scheduled job %s failed", job_id)


class Monitor:
    def __init__(self, pipeline: Pipeline, app_jobs: dict[str, tuple[Callable[[], object], dict]] | None = None,
                 persist: bool = False):
        self.pipeline = pipeline
        self.app_jobs = app_jobs or {}  # job id -> (function, interval kwargs)
        # persist=True keeps jobs (and their next run times / pending retries) in the app database, so a restart
        # neither loses a retry nor pushes a weekly run another week out; runs missed while down fire once on start.
        stores = {"default": SQLAlchemyJobStore(engine=pipeline.sessions.kw["bind"])} if persist else {}
        self.scheduler = BackgroundScheduler(timezone="UTC", jobstores=stores, job_defaults={
            "coalesce": True, "max_instances": 1, "misfire_grace_time": 12 * 3600})

    def start(self) -> None:
        global _active
        _active = self
        self.scheduler.start()
        for job_id, (_fn, every) in self.app_jobs.items():
            self._ensure(job_id, _run_app_job, every, [job_id])
        self.sync()
        self._catch_up()

    def _catch_up(self) -> None:
        """Run each scheduled company whose last run is older than its interval (the app was off or asleep for too long
        for the misfire grace to fire the missed run). Runs once now; the regular schedule resumes after it."""
        now = datetime.now(UTC)
        with self.pipeline.sessions() as s:
            for c in s.scalars(select(store.Company)):
                if c.schedule not in INTERVALS or not s.scalars(select(store.Page.id).where(
                        store.Page.company_id == c.id, store.Page.tracked.is_(True))).first():
                    continue
                last = s.scalars(select(store.Run.started_at).where(store.Run.company_id == c.id)
                                 .order_by(store.Run.started_at.desc()).limit(1)).first()
                if last is not None and last.tzinfo is None:  # SQLite returns naive datetimes
                    last = last.replace(tzinfo=UTC)
                if last is None or now - last >= timedelta(**INTERVALS[c.schedule]):
                    self.scheduler.add_job(_run_company, "date", run_date=now, args=[c.id, 0],
                                           id=f"catchup-{c.id}", replace_existing=True)

    def _ensure(self, job_id: str, func: Callable, every: dict, args: list) -> None:
        """Add or update an interval job; an unchanged persisted job keeps its next run time."""
        trigger = IntervalTrigger(**every, timezone=UTC)
        job = self.scheduler.get_job(job_id)
        if job is None or getattr(job.trigger, "interval", None) != trigger.interval:
            self.scheduler.add_job(func, trigger, id=job_id, args=args, replace_existing=True)

    def shutdown(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)

    def sync(self) -> None:
        """(Re)create interval jobs from company schedules."""
        with self.pipeline.sessions() as s:
            companies = list(s.scalars(select(store.Company)))
        wanted = set()
        for c in companies:
            job_id = f"company-{c.id}"
            if c.schedule in INTERVALS:
                wanted.add(job_id)
                self._ensure(job_id, _run_company, INTERVALS[c.schedule], [c.id, 0])
        for job in self.scheduler.get_jobs():
            if job.id.startswith("company-") and job.id not in wanted:
                job.remove()

    def jobs(self) -> list[dict]:
        return [{"id": j.id, "next_run": j.next_run_time.isoformat() if j.next_run_time else None}
                for j in self.scheduler.get_jobs()]

    def job(self, company_id: int, attempt: int = 0) -> None:
        run_id = self.pipeline.create_exclusive_run(company_id, "scheduled" if attempt == 0 else "retry", attempt)
        if run_id is None:  # a manual run of this company is still going: skip this turn, the next one follows
            logging.getLogger("rivalwatch.scheduler").info("company %s busy; scheduled run skipped", company_id)
            return
        stats = self.pipeline.execute(run_id)
        failed = stats.get("collection_failure", 0)
        whole_run_failed = stats.get("attempted", 0) > 0 and failed == stats["attempted"]
        if whole_run_failed and attempt < MAX_RETRIES:
            delay = BACKOFF_BASE_MIN * 2 ** attempt
            when = datetime.now(UTC) + timedelta(minutes=delay)
            self.pipeline.log(run_id, f"all pages failed; retry {attempt + 1}/{MAX_RETRIES} in {delay} min",
                              level="warn")
            self.scheduler.add_job(_run_company, "date", run_date=when, args=[company_id, attempt + 1],
                                   id=f"retry-{company_id}-{attempt + 1}", replace_existing=True)
