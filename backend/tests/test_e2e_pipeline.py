"""End-to-end: the paper's algorithm on fixtures (before -> after -> after again) with the GT oracle LLM."""
from evaluation import gt
from sqlalchemy import select

from rivalwatch import store
from rivalwatch.change_detector import MEANINGFUL
from rivalwatch.errors import PageStatus
from rivalwatch.llm_client import FakeLLM
from rivalwatch.pipeline import Pipeline


def setup_site(sessions, server, site):
    with sessions() as s:
        c = store.Company(name=site, base_url=server.origins[site])
        s.add(c)
        s.flush()
        ids = {}
        for e in gt.load():
            if e["site"] == site:
                p = store.Page(company_id=c.id, url=server.url(site, e["path"]), kind=e["kind"], tracked=True)
                s.add(p)
                s.flush()
                ids[e["page"]] = p.id
        s.commit()
        return c.id, ids


def test_algorithm_end_to_end(server, settings, oracle_llm):
    sessions = store.make_session_factory(settings.db_url)
    pipe = Pipeline(settings, sessions, oracle_llm)
    cid, ids = setup_site(sessions, server, "ledgerly")
    params = pipe.params(mode="rule", screenshots=False)

    server.version = "before"
    s1 = pipe.execute(pipe.create_run(cid), params=params)
    assert s1["ok"] == 7 and s1["robots_blocked"] == 1 and s1["collection_failure"] == 1

    server.version = "after"
    r2 = pipe.create_run(cid)
    s2 = pipe.execute(r2, params=params)
    assert s2["unchanged"] == 2 and s2["model_calls_saved"] == 2  # visual-only changelog + unchanged agencies page

    s3 = pipe.execute(pipe.create_run(cid), params=params)
    assert s3["unchanged"] == 7 and s3["model_calls"] == 0  # nothing changed -> zero model calls

    with sessions() as s:
        snap = s.scalars(select(store.Snapshot).where(store.Snapshot.run_id == r2,
                                                     store.Snapshot.page_id == ids["pricing"])).one()
        assert snap.content_hash and snap.model_id == "fake-llm" and snap.prompt_version and snap.schema_version
        assert snap.confidence and all(0 <= c["score"] <= 1 for c in snap.confidence)
        changes = list(s.scalars(select(store.Change).where(store.Change.new_snapshot_id == snap.id)))
        meaningful = {(c.field, c.change_type, c.item_key) for c in changes if c.change_type in MEANINGFUL}
        assert ("pricing_tiers", "Modified", "Pro") in meaningful
        assert ("pricing_tiers", "Added", "Scale") in meaningful
        pro = next(c for c in changes if c.item_key == "Pro")
        assert pro.price_old == 29 and pro.price_new == 35 and pro.review_status == "pending"
        assert pro.old_evidence and pro.new_evidence  # evidence from both snapshots
        failed = s.scalars(select(store.Snapshot).where(store.Snapshot.page_id == ids["status"])).first()
        assert failed.status == PageStatus.COLLECTION_FAILURE and failed.reason == "HTTP 500" and failed.profile is None


def test_extraction_failure_is_persisted_not_empty(server, settings):
    sessions = store.make_session_factory(settings.db_url)
    pipe = Pipeline(settings, sessions, FakeLLM(lambda p: "garbage"))
    cid, ids = setup_site(sessions, server, "ledgerly")
    server.version = "before"
    stats = pipe.execute(pipe.create_run(cid), [ids["pricing"]], pipe.params(screenshots=False))
    assert stats["extraction_failure"] == 1
    with sessions() as s:
        snap = s.scalars(select(store.Snapshot).where(store.Snapshot.page_id == ids["pricing"])).one()
        assert snap.status == "extraction_failure" and snap.attempts == 3 and len(snap.rejections) == 3
        assert snap.profile is None and snap.text  # text kept for debugging/evidence


def test_missing_api_key_is_a_setup_hint_not_a_crash(server, settings):
    sessions = store.make_session_factory(settings.db_url)
    pipe = Pipeline(settings, sessions, None)
    cid, ids = setup_site(sessions, server, "ledgerly")
    stats = pipe.execute(pipe.create_run(cid), [ids["pricing"]], pipe.params(screenshots=False))
    assert stats["extraction_failure"] == 1
    with sessions() as s:
        snap = s.scalars(select(store.Snapshot).where(store.Snapshot.page_id == ids["pricing"])).one()
        assert "GEMINI_API_KEY" in snap.reason
