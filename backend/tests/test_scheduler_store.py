import pytest
from sqlalchemy.exc import IntegrityError

from rivalwatch import store
from rivalwatch.pipeline import Pipeline
from rivalwatch.scheduler import Monitor


def test_one_baseline_enforced_by_db(settings):
    sessions = store.make_session_factory(settings.db_url)
    with sessions() as s:
        s.add_all([store.Company(name="A", base_url="https://a", is_baseline=True),
                   store.Company(name="B", base_url="https://b", is_baseline=True)])
        with pytest.raises(IntegrityError):
            s.commit()


def test_scheduler_sync_and_backoff_retry(settings):
    sessions = store.make_session_factory(settings.db_url)
    with sessions() as s:
        c = store.Company(name="A", base_url="https://a", schedule="daily")
        s.add(c)
        s.commit()
        cid = c.id
    pipe = Pipeline(settings, sessions, None)
    calls = []

    def fake_execute(run_id, page_ids=None, params=None):
        calls.append(run_id)
        return {"attempted": 2, "collection_failure": 2}

    pipe.execute = fake_execute
    m = Monitor(pipe)
    m.scheduler.start(paused=True)
    try:
        m.sync()
        assert [j["id"] for j in m.jobs()] == [f"company-{cid}"]
        m.job(cid, 0)  # every page failed -> a retry is scheduled with backoff
        retry = m.scheduler.get_job(f"retry-{cid}-1")
        assert retry is not None and retry.args == (cid, 1)
        m.job(cid, 3)  # max retries reached -> no further retry
        assert m.scheduler.get_job(f"retry-{cid}-4") is None
        with sessions() as s:
            c = s.get(store.Company, cid)
            c.schedule = "manual"
            s.commit()
        m.sync()
        assert not [j for j in m.jobs() if j["id"].startswith("company-")]
    finally:
        m.shutdown()


def test_catch_up_runs_only_overdue_companies(settings):
    from datetime import UTC, datetime, timedelta

    sessions = store.make_session_factory(settings.db_url)
    now = datetime.now(UTC)
    with sessions() as s:
        old = store.Company(name="Old", base_url="https://old", schedule="weekly")
        fresh = store.Company(name="Fresh", base_url="https://fresh", schedule="weekly")
        s.add_all([old, fresh])
        s.flush()
        for c, days in ((old, 10), (fresh, 1)):
            s.add(store.Page(company_id=c.id, url=f"{c.base_url}/pricing", kind="pricing", tracked=True))
            s.add(store.Run(company_id=c.id, status="done", started_at=now - timedelta(days=days)))
        s.commit()
        old_id, fresh_id = old.id, fresh.id
    m = Monitor(Pipeline(settings, sessions, None))
    m.scheduler.start(paused=True)
    try:
        m._catch_up()
        assert m.scheduler.get_job(f"catchup-{old_id}") is not None
        assert m.scheduler.get_job(f"catchup-{fresh_id}") is None
    finally:
        m.shutdown()


def test_same_change_is_not_recorded_again_on_a_later_run(settings):
    from types import SimpleNamespace

    from sqlalchemy import select

    from rivalwatch.change_detector import ADDED, ChangeDetector
    from rivalwatch.change_detector import Change as Ch

    sessions = store.make_session_factory(settings.db_url)
    with sessions() as s:
        c = store.Company(name="A", base_url="https://a")
        s.add(c)
        s.flush()
        p = store.Page(company_id=c.id, url="https://a/features", kind="features", tracked=True)
        s.add(p)
        s.flush()
        snaps = [store.Snapshot(page_id=p.id, url=p.url, status="ok") for _ in range(2)]
        s.add_all(snaps)
        s.flush()
        change = [Ch("features", ADDED, "bags", None, "bags", None, "bags, apparel")]
        det, params = ChangeDetector("rule"), SimpleNamespace(low_confidence_threshold=0.5)
        Pipeline._write_changes(s, det, change, {}, p.id, snaps[0], snaps[1], params)
        Pipeline._write_changes(s, det, change, {}, p.id, snaps[0], snaps[1], params)  # the next run reports it again
        assert len(s.scalars(select(store.Change).where(store.Change.page_id == p.id)).all()) == 1
