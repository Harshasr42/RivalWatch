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
