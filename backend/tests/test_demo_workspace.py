"""Demo workspace: built fully offline (network blocked), clearly labelled, one switch, never mixed with real data,
and every Tier 2 / Company 360 endpoint answers from it."""
import socket

import pytest
from fastapi.testclient import TestClient

from rivalwatch.api import create_app


@pytest.fixture(scope="module")
def demo_root(tmp_path_factory):
    """Seed the demo into a temp data dir with every non-loopback connection refused."""
    import rivalwatch.config as cfg
    from rivalwatch.demo import seed

    root = tmp_path_factory.mktemp("demo-data")
    real_connect = socket.socket.connect

    def guard(self, addr):
        host = addr[0] if isinstance(addr, tuple) else addr
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise OSError(f"network blocked in the offline demo test: {addr}")
        return real_connect(self, addr)

    mp = pytest.MonkeyPatch()
    mp.setattr(socket.socket, "connect", guard)
    base = cfg.Settings(_env_file=None, data_dir=root, gemini_api_key="", tuned_params_path=None)
    mp.setattr(seed, "get_settings", lambda: base)
    try:
        out = seed.build(record=False)
    finally:
        mp.undo()
    assert out["llm"]["api_calls"] == 0
    return root, base, out


def test_seed_counts(demo_root):
    _, _, out = demo_root
    c = out["counts"]
    assert c["companies"] == 5 and c["snapshots"] > 200 and c["changes"] >= 20 and c["moves"] >= 10
    assert c["visual_changes"] >= 5 and c["external_items"] >= 10 and c["alerts"] >= 10
    assert c["battlecards"] == 4 and c["briefings"] == 2 and c["evidence_index"] > 50


def test_switch_never_mixes_and_everything_answers(demo_root, server):
    root, base, _ = demo_root
    app = create_app(base, start_scheduler=False, use_env_llm=False)
    c = TestClient(app)
    assert c.get("/workspace").json()["active"] == "real"
    c.post("/companies", json={"name": "RealCo", "base_url": server.origins["quillbase"]})
    assert [x["name"] for x in c.get("/companies").json()] == ["RealCo"]
    try:
        r = c.put("/workspace", json={"name": "demo"})
        assert r.json()["active"] == "demo" and r.headers["X-RivalWatch-Workspace"] == "demo"
        names = [x["name"] for x in c.get("/companies").json()]
        assert names[0] == "Rotaly" and "RealCo" not in names and len(names) == 5  # baseline first, no real rows
        by = {x["name"]: x["id"] for x in c.get("/companies").json()}
        sw = by["Shiftwell"]
        assert c.get("/health").json()["workspace"] == "demo"
        assert c.post("/runs", json={"company_id": sw}).status_code == 409  # no collection in the offline demo
        assert c.post(f"/companies/{sw}/discover").status_code == 409
        assert {m["type"] for m in c.get("/moves", params={"company_id": sw}).json()} >= {
            "pricing_move", "repositioning", "funding_event", "market_expansion"}
        assert c.get("/positioning").json()["available"]
        bc = c.get(f"/companies/{sw}/battlecard").json()
        assert c.get(f"/battlecards/{bc['id']}/export", params={"format": "html"}).status_code == 200
        assert c.get("/briefings/latest").json()["content"]["sections"]
        vis = c.get("/visual-changes", params={"company_id": by["Crewloop"], "significant": True}).json()
        assert vis and c.get(f"/visual-changes/{vis[0]['id']}/image").status_code == 200
        h = c.get(f"/companies/{sw}/hiring").json()
        assert h["trend"]["label"] == "growing" and "Boston" in h["trend"]["new_locations"]
        c360 = c.get(f"/companies/{sw}/360").json()
        assert c360["events"] and c360["possible_matches"] and c360["coverage"]["total"] >= 6
        assert c.get(f"/companies/{by['Clockyard']}/360").json()["facts"]["founded"][0]["value"] == "2018"
        assert any(e["type"] == "move" for e in c.get(f"/companies/{sw}/timeline").json())
        assert c.get("/alerts").json()
        ex = c.get("/ask/examples").json()
        assert len(ex) == 6 and ex[-1]["answer"] == "I don't have evidence for that."
        refreshed = c.post(f"/companies/{sw}/external/refresh").json()  # recorded responses, offline
        assert {x["status"] for x in refreshed["coverage"]} <= {"ok", "offline", "needs_key"}
    finally:  # a failure above must not leave the demo workspace active for the next test
        c.put("/workspace", json={"name": "real"})
    c.put("/workspace", json={"name": "real"})
    assert [x["name"] for x in c.get("/companies").json()] == ["RealCo"]


def test_preview_reads_demo_from_any_workspace(demo_root):
    """Landing-page preview (Sprint 3): demo sample while REAL is active, read-only, ranked by significance."""
    _, base, _ = demo_root
    c = TestClient(create_app(base, start_scheduler=False, use_env_llm=False))
    assert c.get("/workspace").json()["active"] == "real"
    p = c.get("/preview").json()
    assert p["available"] and p["counts"]["companies"] == 5
    sig = [m["significance"] for m in p["moves"]]
    assert sig and sig == sorted(sig, key=["high", "medium", "low"].index) and all(m["company"] for m in p["moves"])
    assert p["price_moves"] and all(x["price_old"] != x["price_new"] for x in p["price_moves"])
    assert p["briefing"]["summary"]
    assert c.get("/workspace").json()["active"] == "real"  # preview never switches the workspace
