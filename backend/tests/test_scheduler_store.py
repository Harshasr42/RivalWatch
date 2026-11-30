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
