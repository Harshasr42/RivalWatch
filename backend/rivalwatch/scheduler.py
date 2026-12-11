"""Scheduled monitoring: manual | daily | weekly per company, with retry + exponential backoff, plus app-wide
jobs (weekly briefing, daily external-intelligence refresh) registered by the API."""
from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select

from . import store
from .pipeline import Pipeline

INTERVALS = {"daily": {"days": 1}, "weekly": {"weeks": 1}}
MAX_RETRIES = 3
BACKOFF_BASE_MIN = 5  # 5, 10, 20 minutes


class Monitor:
    def __init__(self, pipeline: Pipeline, app_jobs: dict[str, tuple[Callable[[], object], dict]] | None = None):
        self.pipeline = pipeline
        self.app_jobs = app_jobs or {}  # job id -> (function, interval kwargs)
        self.scheduler = BackgroundScheduler(timezone="UTC", job_defaults={"coalesce": True, "max_instances": 1})

    def start(self) -> None:
        self.scheduler.start()
        for job_id, (fn, every) in self.app_jobs.items():
            self.scheduler.add_job(self._safe(job_id, fn), "interval", id=job_id, replace_existing=True, **every)
        self.sync()

    @staticmethod
    def _safe(job_id: str, fn: Callable[[], object]) -> Callable[[], None]:
        def run() -> None:
            try:
                fn()
            except Exception:  # noqa: BLE001 - a failing app job must not stop the scheduler; it is logged
                import logging

                logging.getLogger("rivalwatch.scheduler").exception("scheduled job %s failed", job_id)
        return run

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
                self.scheduler.add_job(self.job, "interval", id=job_id, replace_existing=True,
                                       args=[c.id, 0], **INTERVALS[c.schedule])
        for job in self.scheduler.get_jobs():
            if job.id.startswith("company-") and job.id not in wanted:
                job.remove()

    def jobs(self) -> list[dict]:
        return [{"id": j.id, "next_run": j.next_run_time.isoformat() if j.next_run_time else None}
                for j in self.scheduler.get_jobs()]

    def job(self, company_id: int, attempt: int = 0) -> None:
        run_id = self.pipeline.create_run(company_id, "scheduled" if attempt == 0 else "retry", attempt)
        stats = self.pipeline.execute(run_id)
        failed = stats.get("collection_failure", 0)
        whole_run_failed = stats.get("attempted", 0) > 0 and failed == stats["attempted"]
        if whole_run_failed and attempt < MAX_RETRIES:
            delay = BACKOFF_BASE_MIN * 2 ** attempt
            when = datetime.now(UTC) + timedelta(minutes=delay)
            self.pipeline.log(run_id, f"all pages failed; retry {attempt + 1}/{MAX_RETRIES} in {delay} min",
                              level="warn")
            self.scheduler.add_job(self.job, "date", run_date=when, args=[company_id, attempt + 1],
                                   id=f"retry-{company_id}-{attempt + 1}", replace_existing=True)
