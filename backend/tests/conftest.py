import os

import pytest

os.environ.setdefault("EXTERNAL_AFTER_RUN", "false")  # tests never reach live news/status APIs after a run
from evaluation import gt
from evaluation.fixture_server import FixtureServer

from rivalwatch.config import Settings
from rivalwatch.llm_client import FakeLLM


@pytest.fixture(scope="session")
def server():
    with FixtureServer(slow_seconds=4.0) as s:
        yield s


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, data_dir=tmp_path, gemini_api_key="", timeout=2.0, request_delay=0.0,
                    tuned_params_path=None)


@pytest.fixture
def oracle_llm():
    return FakeLLM(gt.oracle_responder(gt.load()))


@pytest.fixture(scope="session")
def world_template(tmp_path_factory, server):
    """Ledgerly (competitor) + Stackpulse (baseline), before -> after through the real pipeline (oracle LLM)."""
    from rivalwatch import store
    from rivalwatch.pipeline import Pipeline

    root = tmp_path_factory.mktemp("world")
    st = Settings(_env_file=None, data_dir=root, gemini_api_key="", timeout=2.0, request_delay=0.0,
                  tuned_params_path=None)
    sessions = store.make_session_factory(st.db_url)
    pipe = Pipeline(st, sessions, FakeLLM(gt.oracle_responder(gt.load())))
    ids: dict = {}
    with sessions() as s:
        for site, base in (("ledgerly", False), ("stackpulse", True)):
            c = store.Company(name=site.title(), base_url=server.origins[site], is_baseline=base)
            s.add(c)
            s.flush()
            ids[site] = c.id
            for e in gt.load():
                if e["site"] == site:
                    s.add(store.Page(company_id=c.id, url=server.url(site, e["path"]), kind=e["kind"], tracked=True))
        s.commit()
    params = pipe.params(mode="rule", screenshots=False)
    for version in ("before", "after"):
        server.version = version
        for cid in ids.values():
            pipe.execute(pipe.create_run(cid), params=params)
    server.version = "before"
    from sqlalchemy import text

    with sessions() as s:  # WAL mode: fold the log into the main file before tests copy it
        s.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))
    return root, ids


@pytest.fixture
def world(world_template, tmp_path):
    """A private copy of the seeded DB: (settings, sessions, company ids)."""
    import shutil

    from rivalwatch import store

    root, ids = world_template
    shutil.copy(root / "rivalwatch.db", tmp_path / "rivalwatch.db")
    st = Settings(_env_file=None, data_dir=tmp_path, gemini_api_key="", timeout=2.0, request_delay=0.0,
                  tuned_params_path=None)
    return st, store.make_session_factory(st.db_url), ids


def ctx_for(settings, sessions, llm=None, workspace="real"):
    from rivalwatch.api_util import Ctx

    return Ctx(settings, lambda: llm, lambda: sessions, lambda: workspace)
