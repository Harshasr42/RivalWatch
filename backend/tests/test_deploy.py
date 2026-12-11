"""Production guards: schedules persist across restarts, write rate limit, health."""
from rivalwatch import store


def test_schedules_survive_a_restart(settings):
    from rivalwatch.pipeline import Pipeline
    from rivalwatch.scheduler import Monitor

    sessions = store.make_session_factory(settings.db_url)
    with sessions() as s:
        c = store.Company(name="A", base_url="https://a", schedule="weekly")
        s.add(c)
        s.commit()
        cid = c.id
    app_jobs = {"briefing-weekly": (lambda: None, {"weeks": 1})}
    m = Monitor(Pipeline(settings, sessions, None), app_jobs, persist=True)
    m.start()
    before = {j["id"]: j["next_run"] for j in m.jobs()}
    m.shutdown()
    assert set(before) == {"briefing-weekly", f"company-{cid}"}

    m2 = Monitor(Pipeline(settings, sessions, None), app_jobs, persist=True)  # "restart": fresh process state
    m2.start()
    try:
        assert {j["id"]: j["next_run"] for j in m2.jobs()} == before  # same jobs, next runs not pushed out
    finally:
        m2.shutdown()


def test_write_rate_limit_and_health(settings):
    from fastapi.testclient import TestClient

    from rivalwatch.api import create_app

    c = TestClient(create_app(settings.model_copy(update={"rate_limit_per_min": 3}), llm=None, use_env_llm=False,
                              start_scheduler=False))
    assert c.get("/health").json()["db"] == "ok"
    codes = [c.put("/workspace", json={"name": "real"}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    assert c.get("/workspace").status_code == 200  # reads are never limited


def _company(sessions) -> int:
    with sessions() as s:
        c = store.Company(name="A", base_url="https://a")
        s.add(c)
        s.commit()
        return c.id


def test_no_overlapping_runs_and_restart_fails_stale_runs(settings):
    from fastapi.testclient import TestClient

    from rivalwatch.api import create_app
    from rivalwatch.pipeline import Pipeline

    sessions = store.make_session_factory(settings.db_url)
    cid = _company(sessions)
    pipe = Pipeline(settings, sessions, None)
    first = pipe.create_exclusive_run(cid)
    assert first is not None and pipe.create_exclusive_run(cid) is None  # still running -> refused

    c = TestClient(create_app(settings, llm=None, use_env_llm=False, start_scheduler=False))  # "restart"
    with sessions() as s:
        assert s.get(store.Run, first).status == "failed"
    assert pipe.create_exclusive_run(cid) is not None  # a run in progress again
    assert c.post("/runs", json={"company_id": cid}).status_code == 409


def test_snapshot_is_not_saved_when_its_changes_cannot_be(settings):
    import time

    import pytest

    from rivalwatch.pipeline import PageOutcome, Pipeline

    sessions = store.make_session_factory(settings.db_url)
    cid = _company(sessions)
    pipe = Pipeline(settings, sessions, None)
    run_id = pipe.create_run(cid)
    with sessions() as s:
        p = store.Page(company_id=cid, url="https://a/pricing", kind="pricing")
        s.add(p)
        s.commit()
        pid = p.id

    def broken(_s, _snap):
        raise RuntimeError("database is locked")

    done = pipe._saver(run_id, pid, time.monotonic())
    with pytest.raises(RuntimeError):
        done(store.Snapshot(page_id=pid, run_id=run_id, url="https://a/pricing", status="ok"), PageOutcome(pid, "ok"),
             broken)
    with sessions() as s:
        assert s.query(store.Snapshot).filter_by(page_id=pid).count() == 0  # next run still diffs the older one
