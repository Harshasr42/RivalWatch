from threading import Lock

from google.genai.errors import APIError

from rivalwatch.errors import Err
from rivalwatch.llm_client import GeminiClient


def test_gemini_429_fails_fast_without_retry_or_sleep(monkeypatch):
    client = GeminiClient.__new__(GeminiClient)
    client.max_attempts = 6
    client.limiter = type("Limiter", (), {"acquire": lambda self: None})()
    client.stats = {"api_calls": 0, "retries_429_503": 0, "cache_hits": 0}
    client._stats_lock = Lock()
    calls = 0

    def limited_call():
        nonlocal calls
        calls += 1
        raise APIError(429, {"error": {"message": "Please retry in 60s"}})

    monkeypatch.setattr("rivalwatch.llm_client.time.sleep", lambda _: (_ for _ in ()).throw(AssertionError("must not sleep")))
    result = client._call(limited_call)

    assert isinstance(result, Err)
    assert result.kind == "rate_limited"
    assert "rate limit" in result.reason.lower()
    assert calls == 1
    assert client.stats["api_calls"] == 1
    assert client.stats["retries_429_503"] == 0
