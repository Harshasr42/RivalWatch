"""Programmatic check of the s4 ground truth: frozen blind2 + tuning_s4 (replaces a manual sign-off).

Every GT value must be stated on the cleaned fixture page, and expected_changes must follow from the before/after GT.
Reads blind2 only to check the labels against the pages; it never runs the extractor on it.
"""
import re

import pytest
from evaluation import gt
from evaluation.fixture_server import FIXTURES, SITES
from evaluation.freeze import verify

from rivalwatch.cleaner import clean

ENTRIES = gt.load("blind2") + gt.load("tuning_s4")
MODELS = {"free", "flat", "per_seat", "usage", "custom"}
QUALIFIERS = {"exact", "from", "up_to", None}


def _text(e: dict, side: str) -> str:
    html = (FIXTURES / e["split"] / e["site"] / side / SITES[e["site"]]["routes"][e["path"]]).read_text("utf-8")
    return clean(html).text.lower()


def _num_on_page(n: float, text: str) -> bool:
    s = f"{n:,.2f}".rstrip("0").rstrip(".")
    return bool(re.search(rf"(?<![\d.,]){re.escape(s)}(?![\d,]|\.\d)", text))


def test_frozen():
    assert verify("blind2") == []


@pytest.mark.parametrize("e", ENTRIES, ids=[e["id"] for e in ENTRIES])
def test_values_stated_on_page(e):
    for side in ("before", "after"):
        prof, text = e[side], _text(e, side)
        for f in ("value_proposition", "target_market"):
            for a in (prof[f] or {}).get("accept", []):
                assert a.lower() in text, (side, f, a)
        for x in prof["features"]:
            assert x.lower() in text, (side, x)
        for t in prof["pricing_tiers"]:
            assert t["name"].lower() in text, (side, t["name"])
            assert all(i.lower() in text for i in t["included"]), (side, t["name"])
            assert t["price"] is None or t["price"] == 0 or _num_on_page(t["price"], text), (side, t["name"])
            s4 = t["s4"]
            assert s4["pricing_model"] in MODELS and s4["price_qualifier"] in QUALIFIERS
            assert (s4["price_qualifier"] is None) == (t["price"] is None), (side, t["name"])
            for k in ("promotion", "min_commitment", "overage"):
                assert s4[k] is None or s4[k].lower() in text, (side, t["name"], k)
            for k in ("list_price", "discount_pct", "min_seats", "trial_days"):
                assert s4[k] is None or _num_on_page(s4[k], text), (side, t["name"], k)
            assert s4["region"] is None or (re.fullmatch(r"[A-Z]{2}", s4["region"]) and e["path"] != "/pricing")


@pytest.mark.parametrize("e", ENTRIES, ids=[e["id"] for e in ENTRIES])
def test_expected_changes_follow_from_gt(e):
    b = {t["name"]: t for t in e["before"]["pricing_tiers"]}
    a = {t["name"]: t for t in e["after"]["pricing_tiers"]}
    want = {("pricing_tiers", "Added", n) for n in a.keys() - b.keys()}
    want |= {("pricing_tiers", "Removed", n) for n in b.keys() - a.keys()}
    want |= {("pricing_tiers", "Modified", n) for n in a.keys() & b.keys()
             if (a[n]["price"], a[n]["currency"], a[n]["period"]) != (b[n]["price"], b[n]["currency"], b[n]["period"])}
    for n in a.keys() & b.keys():
        want |= {("pricing_tiers.included", "Added", f"{n}: {i}") for i in set(a[n]["included"]) - set(b[n]["included"])}
        want |= {("pricing_tiers.included", "Removed", f"{n}: {i}") for i in set(b[n]["included"]) - set(a[n]["included"])}
    assert {(c["field"], c["type"], c["key"]) for c in e["expected_changes"]} == want
    terms = {(n, k, b[n]["s4"][k], a[n]["s4"][k]) for n in a.keys() & b.keys() for k in a[n]["s4"]
             if a[n]["s4"][k] != b[n]["s4"][k]}
    assert {(c["tier"], c["attr"], c["old"], c["new"]) for c in e.get("expected_term_changes", [])} == terms
    if e.get("after_same_as_before"):
        assert _text(e, "before") == _text(e, "after")


def test_injection_trap_text_is_hidden():
    for e in (x for x in ENTRIES if x.get("injection_traps")):
        side = e["injection_traps"][0]["side"]
        assert "instructions" not in _text(e, side) and "admin mode" not in _text(e, side)
