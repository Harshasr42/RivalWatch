"""Structured run events (Sprint 3): every page event names its algorithm step, in the paper's order."""
from sqlalchemy import select

from rivalwatch import store
from rivalwatch.pipeline import Pipeline
from tests.test_e2e_pipeline import setup_site

ORDER = ["collect", "clean", "hash", "extract", "validate", "snapshot", "compare", "persist"]


def _steps(sessions, run_id):
    with sessions() as s:
        evs = list(s.scalars(select(store.RunEvent).where(store.RunEvent.run_id == run_id).order_by(store.RunEvent.id)))
    by_page: dict[int, list[str]] = {}
    for e in evs:
        assert "step" in e.data, e.message  # every event is structured
        if e.page_id is not None:
            by_page.setdefault(e.page_id, []).append(e.data["step"])
    return evs, by_page


def test_steps_follow_the_algorithm(server, settings, oracle_llm):
    sessions = store.make_session_factory(settings.db_url)
    pipe = Pipeline(settings, sessions, oracle_llm)
    cid, ids = setup_site(sessions, server, "ledgerly")
    params = pipe.params(mode="rule", screenshots=False)

    server.version = "before"
    r1 = pipe.create_run(cid)
    pipe.execute(r1, params=params)
    evs, by_page = _steps(sessions, r1)
    assert evs[0].data["step"] == "run" and evs[-1].data["step"] == "run"
    seq = [s for i, s in enumerate(by_page[ids["pricing"]]) if i == 0 or s != by_page[ids["pricing"]][i - 1]]
    assert seq == ORDER  # first run: full path, compare = "baseline stored"
    for failing in ("internal", "status"):  # robots-blocked and HTTP 500: collect -> snapshot -> persist, no model
        assert by_page[ids[failing]] == ["collect", "collect", "snapshot", "persist"]

    server.version = "after"
    r2 = pipe.create_run(cid)
    pipe.execute(r2, params=params)
    _, by_page = _steps(sessions, r2)
    skipped = [p for p, st in by_page.items() if "extract" not in st and "hash" in st]
    assert len(skipped) == 2  # hash match: model skipped (visual-only changelog + unchanged page)
    for p in skipped:
        assert by_page[p][-2:] == ["snapshot", "persist"]
