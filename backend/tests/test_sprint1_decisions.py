"""Checkpoint decisions (2026-11-30): roles never paired, strategic Reworded -> low-priority review, tuned params load."""
import json
import logging

import sqlalchemy as sa

from rivalwatch import store
from rivalwatch.change_detector import ADDED, REMOVED, REWORDED, ChangeDetector, review_routing
from rivalwatch.config import load_tuned_params
from rivalwatch.errors import Ok
from rivalwatch.schema import Profile


def roles(*titles):
    return Profile.model_validate({"open_roles": [{"title": t, "evidence": t} for t in titles]})


def test_roles_are_never_paired_even_when_embeddings_are_close():
    same_vec = lambda texts: Ok([[1.0, 0.0] for _ in texts])  # noqa: E731 - every title "identical" to the embedder
    det = ChangeDetector("hybrid", same_vec, 0.84, 0.70)
    got = sorted((c.change_type, c.item_key) for c in det.detect(roles("Developer Advocate"),
                                                                   roles("Machine Learning Engineer")))
    assert got == [(ADDED, "Machine Learning Engineer"), (REMOVED, "Developer Advocate")]


def test_review_routing():
    assert review_routing("value_proposition", REWORDED) == ("pending", "low")
    assert review_routing("target_market", REWORDED) == ("pending", "low")
    assert review_routing("features", REWORDED) == ("auto", "normal")
    assert review_routing("pricing_tiers", "Modified") == ("pending", "normal")
    assert review_routing("*", "No meaningful change") == ("auto", "normal")


def test_load_tuned_params(tmp_path, caplog):
    caplog.set_level(logging.WARNING)
    assert load_tuned_params(tmp_path / "missing.json") is None
    assert "using config defaults" in caplog.text
    body = {"provider": "gemini", "generated_at": "x",
            "thresholds": {"chosen": {"reworded_threshold": 0.84, "pair_threshold": 0.7}},
            "weights": {"chosen": {"evidence": 0.2, "match": 0.4, "retry": 0.15, "self": 0.25}}}
    p = tmp_path / "t.json"
    p.write_text(json.dumps(body))
    t = load_tuned_params(p)
    assert t["reworded_threshold"] == 0.84 and t["weights"]["match"] == 0.4
    p.write_text(json.dumps({**body, "provider": "fake"}))
    assert load_tuned_params(p) is None  # never run the app on smoke-tuned params


def test_migration_adds_priority_to_an_old_database(tmp_path):
    db = tmp_path / "old.db"
    eng = sa.create_engine(f"sqlite:///{db.as_posix()}")
    with eng.begin() as c:
        c.execute(sa.text("CREATE TABLE changes (id INTEGER PRIMARY KEY, review_status VARCHAR(12))"))
        c.execute(sa.text("INSERT INTO changes (id, review_status) VALUES (1, 'pending')"))
    store.make_session_factory(f"sqlite:///{db.as_posix()}")
    with eng.connect() as c:
        assert c.execute(sa.text("SELECT priority FROM changes WHERE id = 1")).scalar() == "normal"
