"""Extract / diff / Evidence Gate upgrade: multi-currency schema, JSON repair + metadata, RawDocument diffing across
lanes, and rejection of uncited strategic claims."""
import json
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from rivalwatch import moves, store
from rivalwatch.change_detector import ADDED, MODIFIED, NO_CHANGE, ChangeDetector
from rivalwatch.documents import diff_documents, extract_document
from rivalwatch.errors import Err
from rivalwatch.evidence import DOWNGRADED, REJECTED, VERIFIED, Ev, gate_lines, verify_citations
from rivalwatch.extractor import extract
from rivalwatch.ingest.models import CollectionStatus, SourceType, make_doc
from rivalwatch.llm_client import FakeLLM
from rivalwatch.schema import PricingTier, Profile

T0, T1 = datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 11, 8, tzinfo=UTC)


# ---- multi-currency extraction schema ---------------------------------------------------------------------------
@pytest.mark.parametrize(("given", "iso"), [("INR", "INR"), ("₹", "INR"), ("eur", "EUR"), ("€", "EUR"),
                                            ("£", "GBP"), ("GBP", "GBP"), ("US$", "USD"), (None, None)])
def test_currency_normalised_to_iso_4217(given, iso):
    assert PricingTier(name="Pro", price=10, currency=given, evidence="Pro").currency == iso


@pytest.mark.parametrize("bad", ["$", "dollars", "¥", "E1R", 5])
def test_ambiguous_or_invalid_currency_rejected(bad):
    with pytest.raises(ValidationError):
        PricingTier(name="Pro", price=10, currency=bad, evidence="Pro")


def test_pricing_aliases_and_billing_period():
    t = PricingTier.model_validate({"plan_name": "Team", "amount": 999, "currency": "₹", "billing_period": "Annual",
                                    "usage_unit": "per user", "included_limits": ["10 seats"],
                                    "target_segment": "Startups", "source_quote": "Team ₹999 per user / year"})
    assert (t.name, t.price, t.currency, t.period, t.billing_period) == ("Team", 999, "INR", "year", "annual")
    assert t.included_limits == ["10 seats"] and t.source_quote == "Team ₹999 per user / year"
    assert PricingTier(name="Ent", period="Contact sales", evidence="x").billing_period == "custom"
    assert PricingTier(name="Pro", period="monthly", evidence="x").billing_period == "monthly"
    stored = t.model_dump()  # stored / evaluated keys are unchanged
    assert {"name", "price", "period", "included", "evidence"} <= set(stored) and "plan_name" not in stored


def test_s1_profiles_still_validate_and_facts_carry_tags():
    s1 = {"value_proposition": {"value": "Close books fast", "evidence": "Close your books fast"},
          "features": [{"value": "SSO", "evidence": "SAML SSO"}],
          "pricing_tiers": [{"name": "Pro", "price": 29, "currency": "USD", "period": "month", "included": [],
                             "evidence": "Pro $29/mo"}]}
    p = Profile.model_validate(s1)
    assert p.features[0].category is None and p.pricing_tiers[0].usage_unit is None
    f = Profile.model_validate({"features": [{"value": "SSO", "source_quote": "SAML SSO", "category": "security",
                                              "claim": "Enterprise-grade SAML SSO", "target_persona": "IT admins",
                                              "differentiator_tag": "table_stakes"}]}).features[0]
    assert (f.category, f.target_persona, f.source_quote) == ("security", "IT admins", "SAML SSO")


# ---- Gemini response repair + metadata --------------------------------------------------------------------------
PAGE = "Pro\n€29 per user per month\nSAML SSO"
GOOD = {"pricing_tiers": [{"name": "Pro", "price": 29, "currency": "EUR", "period": "month", "usage_unit": "per user",
                           "evidence": "€29 per user per month"}],
        "features": [{"value": "SSO", "evidence": "SAML SSO", "category": "security"}]}


def test_wrapped_json_is_repaired_locally_without_a_retry():
    wrapped = "Here you go:\n```json\n" + json.dumps(GOOD)[:-1] + ",}\n```"
    llm = FakeLLM(lambda _p: wrapped)
    ex = extract(PAGE, "https://x.test/pricing", "pricing", llm)
    assert ex.profile is not None and ex.attempts == 1 and llm.stats["api_calls"] == 1
    assert ex.meta["repaired"] == 1 and ex.meta["latency_ms"] >= 0
    assert ex.profile.pricing_tiers[0].currency == "EUR"


def test_unrepairable_json_still_rejected_and_retried():
    answers = iter(["not json at all", json.dumps(GOOD)])
    ex = extract(PAGE, "u", "pricing", FakeLLM(lambda _p: next(answers)))
    assert ex.attempts == 2 and ex.rejections[0].startswith("R1_invalid_json") and ex.meta["repaired"] == 0


def test_token_usage_is_summed_when_the_client_reports_it():
    llm = FakeLLM(lambda _p: json.dumps(GOOD))
    llm.last_usage = lambda: {"prompt_tokens": 100, "output_tokens": 20, "total_tokens": 120, "cached": False}
    ex = extract(PAGE, "u", "pricing", llm)
    assert (ex.meta["prompt_tokens"], ex.meta["total_tokens"], ex.meta["cached_calls"]) == (100, 120, 0)


# ---- RawDocument -> extraction -> hybrid diff, across lanes -----------------------------------------------------
def _ats(roles):
    md = "\n".join(f"- {r['title']} | {r['department']} | mid | {r['location']}" for r in roles)
    return make_doc(7, SourceType.ATS_JOBS, "https://boards-api.greenhouse.io/v1/boards/acme/jobs",
                    CollectionStatus.FETCHED, raw=md, markdown=md,
                    metadata={"roles": [{**r, "seniority": "mid"} for r in roles]})


def test_ats_documents_diff_deterministically():
    eng = {"title": "Backend Engineer", "department": "Engineering", "location": "Berlin"}
    sales = {"title": "Account Executive", "department": "Sales", "location": "Bengaluru"}
    old_doc, new_doc = _ats([eng]), _ats([eng, sales])
    old_ex, new_ex = extract_document(old_doc, None), extract_document(new_doc, None)  # no LLM needed
    assert old_ex.model_id == "deterministic:ats" and new_ex.profile.open_roles[1].location == "Bengaluru"
    res = diff_documents(old_doc, old_ex.profile, new_doc, new_ex.profile, ChangeDetector("rule"))
    [c] = res.value
    assert (c.change_type, c.diff_type, c.item_key, c.source_type) == (ADDED, "added", "Account Executive", "ats_jobs")
    assert c.after_snippet in new_doc.clean_markdown and c.before_snippet is None
    assert c.impact_severity == "low" and c.confidence_score == 0.9


def _web(md, src=SourceType.WEB_PAGE):
    return make_doc(7, src, "https://acme.test/pricing", CollectionStatus.FETCHED, raw=f"<p>{md}</p>", markdown=md)


def _tier_llm(price, unit):
    return FakeLLM(lambda _p: json.dumps({"pricing_tiers": [
        {"name": "Pro", "price": price, "currency": "EUR", "period": "monthly", "usage_unit": unit,
         "evidence": f"Pro €{price} per month"}]}))


@pytest.mark.parametrize("lane", [SourceType.WEB_PAGE, SourceType.SITEMAP_PAGE, SourceType.USER_SNAPSHOT,
                                  SourceType.RSS_CHANGELOG])
def test_text_lanes_extract_and_classify_price_change(lane):
    old_doc, new_doc = _web("Pro €29 per month", lane), _web("Pro €35 per month", lane)
    old_p = extract_document(old_doc, _tier_llm(29, None)).profile  # pre-s2 snapshot: no usage_unit
    new_p = extract_document(new_doc, _tier_llm(35, "per user")).profile
    [c] = diff_documents(old_doc, old_p, new_doc, new_p, ChangeDetector("rule"),
                         item_conf={("pricing_tiers", "Pro"): 0.8}).value
    assert (c.change_type, c.diff_type, c.source_type) == (MODIFIED, "modified", lane.value)
    assert c.price_pct == 20.7 and "usage_unit" not in c.detail  # a newly stated qualifier is not a change
    assert c.impact_severity == "high" and c.confidence_score == 0.8
    assert (c.before_snippet, c.after_snippet) == ("Pro €29 per month", "Pro €35 per month")


def test_big_price_cut_is_critical_and_identical_text_is_no_change():
    a, b = _web("Pro €100 per month"), _web("Pro €50 per month")
    pa, pb = (extract_document(d, _tier_llm(p, None)).profile for d, p in ((a, 100), (b, 50)))
    [c] = diff_documents(a, pa, b, pb, ChangeDetector("rule")).value
    assert c.impact_severity == "critical"
    [same] = diff_documents(a, pa, _web("Pro €100 per month"), pa, ChangeDetector("rule")).value
    assert same.change_type == NO_CHANGE and same.diff_type == "none" and same.confidence_score is None


def test_unfetched_or_mismatched_documents_are_not_diffed():
    ok = _web("Pro €29 per month")
    blocked = make_doc(7, SourceType.WEB_PAGE, "https://acme.test/pricing", CollectionStatus.HTTP_BLOCKED,
                       http_status=403, metadata={"reason": "HTTP 403"})
    ex = extract_document(blocked, _tier_llm(29, None))
    assert ex.profile is None and "http_blocked" in ex.error and ex.attempts == 0
    p = Profile()
    assert isinstance(diff_documents(ok, p, blocked, p, ChangeDetector("rule")), Err)
    assert isinstance(diff_documents(ok, p, _web("x", SourceType.RSS_CHANGELOG), p, ChangeDetector("rule")), Err)


# ---- Evidence Gate ----------------------------------------------------------------------------------------------
def _ev(ref, kind, ts=T1, **meta):
    return Ev(ref=ref, kind=kind, ref_id=int(ref[1:].split(".")[0]), text=ref, excerpt=ref, url=None, ts=ts,
              reliability=1.0 if kind != "external" else 0.8, source="t", meta=meta)


POOL = {e.ref: e for e in [_ev("C1", "change"), _ev("X2", "external"), _ev("X3", "external", ts=None),
                           _ev("P4.0", "profile"), _ev("M5", "move"), _ev("M6", "move", verified=True)]}


@pytest.mark.parametrize(("refs", "require_change", "status"), [
    ([], True, REJECTED), (["C999"], True, REJECTED), (["X3"], True, REJECTED),  # uncited / unknown / undated
    (["X2"], True, DOWNGRADED), (["P4.0"], True, DOWNGRADED), (["C1", "X3"], True, VERIFIED),
    (["P4.0"], False, VERIFIED), (["M5"], False, DOWNGRADED), (["M6"], False, VERIFIED), (["X2"], False, DOWNGRADED)])
def test_verify_citations(refs, require_change, status):
    v = verify_citations(refs, POOL, require_change=require_change)
    assert v.status == status
    assert all(POOL[r].ts is not None for r in v.valid)


def test_gate_lines_drops_uncited_claims_and_keeps_only_valid_refs():
    sections = {"pricing": [{"text": "Pro is €35", "citations": ["C1", "X3", "C999"]},
                            {"text": "They are cheaper", "citations": []},
                            {"text": "Rumoured raise", "citations": ["X2"]}]}
    out, report = gate_lines(sections, list(POOL.values()))
    assert [ln["text"] for ln in out["pricing"]] == ["Pro is €35", "Rumoured raise"]
    assert out["pricing"][0]["citations"] == ["C1"] and out["pricing"][0]["verification"] == VERIFIED
    assert out["pricing"][1]["verification"] == DOWNGRADED
    assert report["dropped"][0]["text"] == "They are cheaper"


def test_moves_are_change_cited_and_pending_human_review(world):
    _, sessions, ids = world
    with sessions() as s:
        out = moves.detect(s, None, ids["ledgerly"])
        shown = [s.get(store.Move, i) for i in out["created"]]
        assert shown and all(m.review_status == "pending" for m in shown)
        assert all(m.gate["evidence_gate"] == VERIFIED for m in shown)
        for m in shown:
            evs = s.scalars(select(store.MoveEvidence).where(store.MoveEvidence.move_id == m.id)).all()
            assert any(e.kind == "change" and e.ts is not None for e in evs)


def test_llm_move_citing_only_undated_evidence_is_hidden(world):
    _, sessions, ids = world
    with sessions() as s:
        s.add(store.ExternalItem(company_id=ids["ledgerly"], source="gdelt", kind="news", url="https://n.test/a",
                                 canonical_url="https://n.test/a", title="Ledgerly raises $40M", publisher="Wire",
                                 published_at=None, event_type="funding", reliability=0.9, reliability_tier="high",
                                 resolution="matched", resolution_score=0.9))
        s.commit()
        xid = s.scalars(select(store.ExternalItem.id)).first()
        llm = FakeLLM(lambda _p: json.dumps({"moves": [{"type": "funding_event", "significance": "high",
                                                        "so_what": "They raised money.", "evidence": [f"X{xid}"],
                                                        "self_confidence": 0.9}]}))
        out = moves.detect(s, llm, ids["ledgerly"])
        m = s.scalars(select(store.Move).where(store.Move.type == "funding_event")).one()
    assert m.id not in out["created"] and not m.gate_passed and m.gate["evidence_gate"] == REJECTED
