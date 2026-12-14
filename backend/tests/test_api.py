import time

import pytest
from fastapi.testclient import TestClient

from rivalwatch.api import create_app, find_spans


@pytest.fixture
def client(settings, oracle_llm):
    app = create_app(settings, llm=oracle_llm, start_scheduler=False)
    with TestClient(app) as c:
        yield c


def wait_run(client, rid, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = client.get(f"/runs/{rid}").json()
        if r["status"] != "running":
            return r
        time.sleep(0.2)
    raise AssertionError("run did not finish")


def test_find_spans_tolerates_whitespace_and_case():
    assert find_spans("Hello   big\nWorld", "big world") == [[8, 17]]


def test_company_baseline_is_unique(client):
    a = client.post("/companies", json={"name": "Me", "base_url": "https://me.example", "is_baseline": True}).json()
    b = client.post("/companies", json={"name": "Me2", "base_url": "https://me2.example", "is_baseline": True}).json()
    companies = {c["id"]: c for c in client.get("/companies").json()}
    assert companies[b["id"]]["is_baseline"] and not companies[a["id"]]["is_baseline"]


def test_input_validation(client):
    assert client.post("/companies", json={"name": "x", "base_url": "javascript:alert(1)"}).status_code == 422
    assert client.put("/settings", json={"gemini_api_key": "x"}).status_code == 422
    assert client.put("/settings", json={"mode": "magic"}).status_code == 422


def test_full_flow_discover_run_review_undo_evidence_export(client, server):
    cid = client.post("/companies", json={"name": "Ledgerly", "base_url": server.origins["ledgerly"]}).json()["id"]
    pages = client.post(f"/companies/{cid}/discover").json()
    assert {p["kind"] for p in pages} >= {"home", "pricing", "features", "changelog", "careers"}
    assert not any(p["tracked"] for p in pages)  # user ticks which to track
    pricing = next(p for p in pages if p["kind"] == "pricing")
    client.patch(f"/pages/{pricing['id']}", json={"tracked": True})
    dup = client.post(f"/companies/{cid}/pages", json={"url": server.url("ledgerly", "/careers?x=1")})
    assert dup.status_code == 409  # normalised to the already-discovered /careers
    careers = next(p for p in pages if p["kind"] == "careers")
    client.patch(f"/pages/{careers['id']}", json={"tracked": True})
    custom = client.post(f"/companies/{cid}/pages", json={"url": server.url("ledgerly", "/internal/roadmap")})
    assert custom.status_code == 201 and custom.json()["custom"]

    server.version = "before"
    rid = client.post("/runs", json={"company_id": cid}).json()["run_id"]
    assert wait_run(client, rid)["status"] == "done"
    server.version = "after"
    rid2 = client.post("/runs", json={"company_id": cid}).json()["run_id"]
    run2 = wait_run(client, rid2)
    assert run2["stats"]["meaningful_changes"] >= 4

    events = client.get(f"/runs/{rid2}/events")
    assert "run done" in events.text and "event: done" in events.text

    pending = client.get("/changes", params={"status": "pending", "company_id": cid}).json()
    ch = next(c for c in pending if c["item_key"] == "Pro")
    assert client.post(f"/changes/{ch['id']}/review", json={"action": "confirm"}).json()["review_status"] == "confirmed"
    assert client.post(f"/changes/{ch['id']}/undo").json()["review_status"] == "pending"
    assert client.post(f"/changes/{ch['id']}/undo").status_code == 409

    ev = client.get(f"/snapshots/{ch['new_snapshot_id']}/evidence").json()
    assert ev["url"] and ev["fetched_at"] and any(i["spans"] for i in ev["items"])
    diff = client.get("/diffs", params={"old": ch["old_snapshot_id"], "new": ch["new_snapshot_id"], "mode": "rule"}).json()
    assert any(c["item_key"] == "Pro" for c in diff["changes"]) and diff["text_diff"]

    csv = client.get("/exports/changes", params={"format": "csv", "company_id": cid})
    assert csv.status_code == 200 and "item_key" in csv.text
    assert client.get("/runlog", params={"run_id": rid2}).json()
    assert client.get("/settings").json()["features"]["extraction"]["hint"]  # no key in test settings


def test_cors_only_for_allowed_origins_and_api_token(settings, oracle_llm):
    from fastapi.testclient import TestClient

    c = TestClient(create_app(settings, llm=oracle_llm, start_scheduler=False))
    ok = c.get("/health", headers={"Origin": "http://localhost:3000"})
    assert ok.headers["access-control-allow-origin"] == "http://localhost:3000"
    evil = c.get("/health", headers={"Origin": "https://evil.test"})
    assert "access-control-allow-origin" not in evil.headers
    pre = c.options("/snapshots/manual", headers={"Origin": "https://evil.test", "Access-Control-Request-Method": "POST"})
    assert pre.status_code == 403

    locked = TestClient(create_app(settings.model_copy(update={"api_token": "t" * 24}), llm=oracle_llm,
                                   start_scheduler=False))
    assert locked.get("/companies").status_code == 401
    assert locked.get("/companies", headers={"Authorization": "Bearer " + "t" * 24}).status_code == 200
    assert locked.get("/health").status_code == 200


def test_duplicate_company_domain_is_rejected(client):
    first = client.post("/companies", json={"name": "Acme", "base_url": "https://acme.com"})
    assert first.status_code == 201
    dup = client.post("/companies", json={"name": "Acme again", "base_url": "https://www.acme.com/pricing"})
    assert dup.status_code == 409 and "Acme" in dup.json()["detail"]
    assert client.post("/companies", json={"name": "Other", "base_url": "https://other.com"}).status_code == 201
