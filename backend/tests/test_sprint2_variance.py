"""Sprint 2 variance controls: validator rule R5, draw-indexed cache keys, sampling metadata."""
import json
from pathlib import Path

from evaluation.fixture_server import FIXTURES

from rivalwatch.cleaner import clean
from rivalwatch.errors import Err, Ok
from rivalwatch.extractor import extract
from rivalwatch.llm_client import DiskCache, FakeLLM
from rivalwatch.validator import validate

QB_TEXT = clean((FIXTURES / "heldout/quillbase/after/pricing.html").read_text("utf-8")).text


def _tier(name, price, inc):
    return {"name": name, "price": price, "currency": "USD" if price is not None else None,
            "period": "month" if price is not None else None, "included": inc, "evidence": name}


TIERS = [_tier("Free", 0, ["Up to 10 members", "Unlimited pages"]),
         _tier("Plus", 8, ["Unlimited members", "Full version history", "Slack integration"]),
         _tier("Business", 15, ["SAML SSO", "Advanced permissions", "Audit log"])]


def test_r5a_replay_of_the_sprint1_bad_draw_is_rejected():
    """The 0.71 draw: every Quillbase plan item was also emitted as a feature."""
    copied = [{"value": i, "evidence": i} for t in TIERS for i in t["included"]]
    res = validate(json.dumps({"features": copied, "pricing_tiers": TIERS}), QB_TEXT)
    assert isinstance(res, Err) and res.kind == "R5_plan_items_in_features"


def test_r5a_allows_a_single_legitimate_overlap():
    """One plan item that is also a genuine feature, next to other features, is overlap - not contamination."""
    feats = [{"value": "Slack integration", "evidence": "Slack integration"},
             {"value": "AI search across docs", "evidence": "AI search across docs"}]
    assert isinstance(validate(json.dumps({"features": feats, "pricing_tiers": TIERS}), QB_TEXT), Ok)
    # ...but a plan's own evidence counts as a plan item too: two copies -> rejected
    feats[1] = {"value": "Plus plan", "evidence": "Plus"}
    assert isinstance(validate(json.dumps({"features": feats, "pricing_tiers": TIERS}), QB_TEXT), Err)


def test_r5a_catches_decorated_plan_rows():
    """ledgerly/compare (tuning): table row headers emitted as features, plan items decorated ('Included ...')."""
    tiers = [_tier("Pro", 35, ["Unlimited Bank accounts", "Included Month-end close checklist", "Email Support"])]
    feats = [{"value": v, "evidence": v} for v in ("Bank accounts", "Month-end close checklist", "Support")]
    res = validate(json.dumps({"features": feats, "pricing_tiers": tiers}), QB_TEXT + " Bank accounts Support")
    assert isinstance(res, Err) and res.kind == "R5_plan_items_in_features"


def test_r5b_same_evidence_in_two_field_groups_is_rejected():
    raw = json.dumps({"value_proposition": {"value": "Unlimited pages", "evidence": "Unlimited pages"},
                      "features": [{"value": "Unlimited pages", "evidence": "Unlimited pages"}]})
    res = validate(raw, QB_TEXT)
    assert isinstance(res, Err) and res.kind == "R5_evidence_reused_across_fields"


def test_r5_rejection_is_retried_with_feedback():
    bad = json.dumps({"features": [{"value": i, "evidence": i} for t in TIERS for i in t["included"]],
                      "pricing_tiers": TIERS})
    good = json.dumps({"pricing_tiers": TIERS})
    prompts = []

    def responder(p):
        prompts.append(p)
        return bad if len(prompts) == 1 else good

    ex = extract(QB_TEXT, "http://x/pricing", "pricing", FakeLLM(responder), retry_limit=2)
    assert ex.profile is not None and ex.attempts == 2
    assert ex.rejections[0].startswith("R5_plan_items_in_features")
    assert "copied into features" in prompts[1]


def test_draw_index_isolates_cache_entries(tmp_path: Path):
    """Draw i must never read draw j's cached answer; the same draw re-reads its own."""
    from rivalwatch.llm_client import GeminiClient

    c = GeminiClient.__new__(GeminiClient)  # no network: only the cache-key logic is exercised
    c.model_id, c.cache, c.stats, c.draw = "m", DiskCache(tmp_path), {"cache_hits": 0}, 0
    c._stats_lock = __import__("threading").Lock()
    k0 = DiskCache.key("gen", "m", "v", "draw0", "prompt")
    c.cache.put(k0, '{"a": 1}')
    assert c.generate_json("prompt", {}, "v") == Ok('{"a": 1}')
    c.draw = 1
    k1 = DiskCache.key("gen", "m", "v", "draw1", "prompt")
    assert k1 != k0 and c.cache.get(k1) is None


def test_sampling_settings_are_recorded():
    from rivalwatch.llm_client import GeminiClient

    c = GeminiClient.__new__(GeminiClient)
    c.seed, c.seed_supported, c.draw = 42, True, 2
    assert c.sampling() == {"temperature": 0.0, "seed": 42, "seed_supported": True, "draw": 2}
