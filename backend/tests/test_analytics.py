"""Analytics: every figure is checked against hand-counted rows or against the routes the UI already uses."""

from collections import Counter
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from rivalwatch import analytics, store
from rivalwatch.api import create_app
from rivalwatch.config import Settings

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)  # a Thursday; 2026-11-02 and 2026-11-23 are Mondays


def _sessions(tmp_path):
    st = Settings(_env_file=None, data_dir=tmp_path, gemini_api_key="", timeout=2.0, request_delay=0.0, tuned_params_path=None)
    return st, store.make_session_factory(st.db_url)


def _seed(sessions):
    with sessions() as s:
        acme = store.Company(name="Acme", base_url="https://acme.test")
        me = store.Company(name="Me", base_url="https://me.test", is_baseline=True)
        s.add_all([acme, me])
        s.flush()
        pa = store.Page(company_id=acme.id, url="https://acme.test/pricing", kind="pricing", tracked=True)
        pb = store.Page(company_id=me.id, url="https://me.test/pricing", kind="pricing", tracked=True)
        s.add_all([pa, pb])
        s.flush()

        def snap(day, price, status="ok", profile=True):
            tiers = [{"name": "Pro", "price": price, "currency": "USD", "period": "month"}, {"name": "Enterprise", "price": None}]
            sn = store.Snapshot(
                page_id=pa.id, url=pa.url, status=status, fetched_at=day, profile={"pricing_tiers": tiers} if profile else None
            )
            s.add(sn)
            s.flush()
            return sn

        s1 = snap(datetime(2026, 11, 2, 9, tzinfo=UTC), 49)
        snap(datetime(2026, 11, 9, 9, tzinfo=UTC), 49, "unchanged")
        s3 = snap(datetime(2026, 11, 23, 9, tzinfo=UTC), 59)
        snap(datetime(2026, 11, 25, 9, tzinfo=UTC), 999, "collection_failure", profile=False)  # failed fetch: must be ignored

        def chg(page, created, ctype, field, status="pending"):
            s.add(
                store.Change(
                    page_id=page.id,
                    old_snapshot_id=s1.id,
                    new_snapshot_id=s3.id,
                    field=field,
                    change_type=ctype,
                    item_key="x",
                    created_at=created,
                    review_status=status,
                )
            )

        chg(pa, datetime(2026, 11, 2, 10, tzinfo=UTC), "Modified", "pricing_tiers")
        chg(pa, datetime(2026, 11, 3, 10, tzinfo=UTC), "Added", "features")
        chg(pa, datetime(2026, 11, 4, 10, tzinfo=UTC), "Reworded", "value_proposition", status="auto")  # not meaningful
        chg(pb, datetime(2026, 11, 24, 10, tzinfo=UTC), "Removed", "features")

        s.add_all(
            [
                store.Run(
                    status="done",
                    stats={
                        "attempted": 4,
                        "ok": 2,
                        "unchanged": 1,
                        "collection_failure": 1,
                        "robots_blocked": 0,
                        "extraction_failure": 0,
                    },
                ),
                store.Run(
                    status="done",
                    stats={
                        "attempted": 3,
                        "ok": 1,
                        "unchanged": 0,
                        "collection_failure": 0,
                        "robots_blocked": 1,
                        "extraction_failure": 1,
                    },
                ),
                store.Run(status="failed", stats={}),
                store.Run(status="running", stats={}),
            ]
        )

        def move(created, gate=True, status="pending"):
            s.add(
                store.Move(
                    company_id=acme.id,
                    type="pricing_change",
                    significance="high",
                    so_what="x",
                    source="rules",
                    gate_passed=gate,
                    review_status=status,
                    created_at=created,
                )
            )

        move(NOW - timedelta(hours=2))
        move(NOW - timedelta(days=5))
        move(NOW - timedelta(days=1), gate=False)  # hidden by the evidence gate: not in the feed, so not counted
        move(NOW - timedelta(days=9), status="confirmed")  # already reviewed
        s.commit()
        return acme.id, me.id


def test_hand_counted_dataset(tmp_path):
    _, sessions = _sessions(tmp_path)
    acme, me = _seed(sessions)
    with sessions() as s:
        a = analytics.build(s, now=NOW)

    weeks = {w["week"]: w for w in a["changes_over_time"]["weeks"]}
    assert list(weeks) == ["2026-11-02", "2026-11-09", "2026-11-16", "2026-11-23"]  # empty weeks inside the range are kept
    assert [w["total"] for w in weeks.values()] == [2, 0, 0, 1]  # Reworded is excluded
    assert weeks["2026-11-02"]["by_company"] == {str(acme): 2} and weeks["2026-11-23"]["by_company"] == {str(me): 1}
    assert {c["name"]: c["is_baseline"] for c in a["changes_over_time"]["companies"]} == {"Acme": False, "Me": True}

    assert a["change_mix"]["total"] == 3
    assert a["change_mix"]["by_field"] == [{"field": "features", "count": 2}, {"field": "pricing_tiers", "count": 1}]
    assert a["change_mix"]["by_type"] == {"Modified": 1, "Added": 1, "Removed": 1}

    plans = a["pricing_history"]["plans"]
    assert len(plans) == 1  # "Enterprise" has no stated price and the failed fetch has no profile
    pro = plans[0]
    assert (pro["plan"], pro["currency"], pro["period"], pro["company_id"]) == ("Pro", "USD", "month", acme)
    assert [(p["date"], p["price"]) for p in pro["points"]] == [("2026-11-02", 49), ("2026-11-09", 49), ("2026-11-23", 59)]
    assert (pro["first"], pro["latest"], pro["delta"], pro["pct"], pro["moved"]) == (49, 59, 10, 20.4, True)

    rel = a["run_reliability"]
    assert rel["runs"] == {"total": 4, "done": 2, "failed": 1, "running": 1}
    assert rel["pages"] == {
        "attempted": 7,
        "ok": 3,
        "unchanged": 1,
        "collection_failure": 1,
        "robots_blocked": 1,
        "blocked_by_site": 0,
        "extraction_failure": 1,
    }
    assert rel["pages"]["attempted"] == sum(
        v for k, v in rel["pages"].items() if k != "attempted"
    )  # outcomes partition attempted
    assert rel["page_success_rate"] == round(4 / 7, 4)

    mv = a["pending_reviews"]["moves"]
    assert mv["total"] == 2 and mv["oldest_days"] == 5.0
    assert {b["label"]: b["count"] for b in mv["buckets"]} == {
        "Under 1 day": 1,
        "1 to 3 days": 0,
        "3 to 7 days": 1,
        "7 days or more": 0,
    }
    ch = a["pending_reviews"]["changes"]
    assert ch["total"] == 3 and ch["oldest_days"] == 31.1  # Nov 2 10:00 -> Dec 3 12:00
    assert {b["label"]: b["count"] for b in ch["buckets"]}["7 days or more"] == 3


def test_empty_database_reports_no_data_not_zeros(tmp_path):
    _, sessions = _sessions(tmp_path)
    with sessions() as s:
        a = analytics.build(s, now=NOW)
    assert a["changes_over_time"]["weeks"] == [] and a["change_mix"]["total"] == 0 and a["pricing_history"]["plans"] == []
    assert a["run_reliability"]["page_success_rate"] is None and a["run_reliability"]["runs"]["total"] == 0
    assert a["pending_reviews"]["moves"]["oldest_days"] is None and a["pending_reviews"]["changes"]["total"] == 0


def test_route_is_served_and_matches_build(tmp_path):
    st, sessions = _sessions(tmp_path)
    _seed(sessions)
    body = TestClient(create_app(st, start_scheduler=False, use_env_llm=False)).get("/analytics")
    assert body.status_code == 200
    assert set(body.json()) == {
        "generated_at",
        "changes_over_time",
        "change_mix",
        "pricing_history",
        "run_reliability",
        "pending_reviews",
    }


def test_numbers_tie_to_the_routes_the_ui_uses(world):
    """Pipeline-seeded database: analytics must agree with /changes, /moves and /runs, which feed the existing screens."""
    st, _, _ = world
    c = TestClient(create_app(st, start_scheduler=False, use_env_llm=False))
    a = c.get("/analytics").json()
    meaningful = c.get("/changes", params={"meaningful": "true"}).json()
    assert meaningful, "fixture must contain meaningful changes or this check proves nothing"
    assert sum(w["total"] for w in a["changes_over_time"]["weeks"]) == len(meaningful) == a["change_mix"]["total"]
    assert {x["field"]: x["count"] for x in a["change_mix"]["by_field"]} == dict(Counter(m["field"] for m in meaningful))
    assert a["pending_reviews"]["changes"]["total"] == len(
        c.get("/changes", params={"status": "pending", "meaningful": "true"}).json()
    )
    assert a["pending_reviews"]["moves"]["total"] == len(c.get("/moves", params={"status": "pending"}).json())
    runs = c.get("/runs", params={"limit": 500}).json()
    assert a["run_reliability"]["runs"]["total"] == len(runs)
    assert a["run_reliability"]["pages"]["attempted"] == sum((r["stats"] or {}).get("attempted", 0) for r in runs)
