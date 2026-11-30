import time

from rivalwatch.confidence import components, profile_confidence, score
from rivalwatch.llm_client import DiskCache, RateLimiter
from rivalwatch.schema import Profile

TEXT = "Unlimited bank accounts\nEmail support"


def test_confidence_components_and_low_flag():
    good = components("Email support", 0.9, TEXT, attempts=1, retry_limit=2)
    assert good == {"evidence": 1.0, "match": 1.0, "retry": 1.0, "self": 0.9}
    bad = components("Phone support 24/7 worldwide", None, TEXT, attempts=3, retry_limit=2)
    assert bad["match"] < 0.6 and bad["retry"] < 0.5 and bad["self"] == 0.5
    assert score(good) > 0.9 > score(bad)
    prof = Profile.model_validate({"features": [{"value": "Phone", "evidence": "Phone support 24/7 worldwide",
                                                 "self_confidence": 0.2}]})
    [c] = profile_confidence(prof, TEXT, 3, 2)
    assert c["low"] is True and 0 <= c["score"] <= 1


def test_disk_cache_roundtrip(tmp_path):
    c = DiskCache(tmp_path)
    k = DiskCache.key("gen", "model", "v1", "prompt")
    assert c.get(k) is None
    c.put(k, "value")
    assert c.get(k) == "value"
    assert DiskCache.key("gen", "model", "v2", "prompt") != k


def test_rate_limiter_allows_burst_up_to_max():
    rl = RateLimiter(5)
    t0 = time.monotonic()
    for _ in range(5):
        rl.acquire()
    assert time.monotonic() - t0 < 0.5
