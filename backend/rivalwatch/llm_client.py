"""Intelligence layer: the single non-deterministic dependency.

GeminiClient adds: MAX_RPM limiter, exponential backoff (+jitter, Retry-After) on 429/503,
and an on-disk cache keyed by sha256(kind, model id, version, content) so re-runs repeat no calls.
FakeLLM / HashEmbedder are deterministic test doubles - never used for reported accuracy.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import random
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from .errors import Err, Ok, Result

log = logging.getLogger("rivalwatch.llm")


class LLM(Protocol):
    provider: str
    model_id: str
    embed_model_id: str
    stats: dict

    def generate_json(self, prompt: str, json_schema: dict, version: str) -> Result[str]: ...

    def embed(self, texts: list[str]) -> Result[list[list[float]]]: ...


class RateLimiter:
    def __init__(self, max_per_minute: int):
        self.max = max(1, max_per_minute)
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()

    def acquire(self) -> None:
        while True:
            with self._lock:
                now = time.monotonic()
                while self._calls and now - self._calls[0] >= 60:
                    self._calls.popleft()
                if len(self._calls) < self.max:
                    self._calls.append(now)
                    return
                wait = 60 - (now - self._calls[0]) + 0.05
            time.sleep(wait)


class DiskCache:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def key(*parts: str) -> str:
        return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()

    def get(self, key: str):
        p = self.root / key[:2] / f"{key}.json"
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            return None  # corrupt entry -> treat as miss, it will be rewritten

    def put(self, key: str, value) -> None:
        p = self.root / key[:2] / f"{key}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(value), "utf-8")


RETRYABLE = {429, 500, 503, 504}


class GeminiClient:
    provider = "gemini"

    temperature = 0.0  # lowest supported: minimises run-to-run variance (Sprint 1 finding F5)

    def __init__(self, api_key: str, model_id: str, embed_model_id: str, max_rpm: int, cache_dir: Path,
                 max_attempts: int = 6, seed: int | None = 42, draw: int = 0):
        from google import genai

        self._genai = genai
        self.client = genai.Client(api_key=api_key, http_options=genai.types.HttpOptions(timeout=60_000))
        self.model_id = model_id
        self.embed_model_id = embed_model_id
        self.limiter = RateLimiter(max_rpm)
        self.cache = DiskCache(cache_dir / "llm")
        self.max_attempts = max_attempts
        self.seed = seed
        self.seed_supported: bool | None = None if seed is not None else False  # None = not yet known
        # Draw index is part of every cache key: draw i never reads draw j's answers (independent evaluation runs),
        # while re-running the same draw is fully cached.
        self.draw = draw
        self.stats = {"api_calls": 0, "cache_hits": 0, "retries_429_503": 0}
        self._stats_lock = threading.Lock()

    _local = threading.local()  # per-thread usage of the last generate_json call

    def last_usage(self) -> dict | None:
        """Token usage of this thread's last generate_json call ({prompt,output,total}_tokens, cached)."""
        return getattr(self._local, "usage", None)

    def sampling(self) -> dict:
        """Settings recorded in results.json / snapshot metadata."""
        return {"temperature": self.temperature, "seed": self.seed, "seed_supported": self.seed_supported,
                "draw": self.draw}

    def _bump(self, k: str, n: int = 1) -> None:
        with self._stats_lock:
            self.stats[k] += n

    def _call(self, fn: Callable[[], object]) -> Result[object]:
        from google.genai import errors

        for attempt in range(self.max_attempts):
            self.limiter.acquire()
            try:
                self._bump("api_calls")
                return Ok(fn())
            except errors.APIError as e:
                code = getattr(e, "code", None)
                # A quota/rate-limit response often asks clients to wait ~60s. Keeping an
                # interactive request open that long exceeds the browser proxy timeout;
                # return promptly so the caller can show a retryable, useful message.
                if code == 429:
                    retry_after = self._retry_after(e)
                    suffix = f" Retry after {max(1, math.ceil(retry_after))} seconds." if retry_after else " Try again shortly."
                    return Err("rate_limited", f"Gemini rate limit reached.{suffix}")
                if code not in RETRYABLE or attempt == self.max_attempts - 1:
                    return Err("llm_error", f"Gemini API error {code}: {str(e)[:300]}")
                self._bump("retries_429_503")
                wait = self._backoff(e, attempt)
                log.warning("Gemini %s on attempt %d/%d; retrying in %.1fs", code, attempt + 1, self.max_attempts, wait)
                time.sleep(wait)
            except Exception as e:  # network errors / timeouts from the SDK's transport
                if attempt == self.max_attempts - 1:
                    return Err("llm_error", f"{type(e).__name__}: {str(e)[:300]}")
                wait = self._backoff(None, attempt)
                log.warning("Gemini transport error %s; retrying in %.1fs", type(e).__name__, wait)
                time.sleep(wait)
        return Err("llm_error", "exhausted retries")

    @staticmethod
    def _retry_after(e) -> float | None:
        resp = getattr(e, "response", None)
        headers = getattr(resp, "headers", None)
        retry_after = None
        if headers:
            try:
                retry_after = float(headers.get("retry-after"))
            except (TypeError, ValueError):
                retry_after = None
        if retry_after is None and e is not None:
            m = re.search(r"retry in ([\d.]+)s", str(e), re.IGNORECASE)
            retry_after = float(m.group(1)) if m else None

        return retry_after

    @classmethod
    def _backoff(cls, e, attempt: int) -> float:
        retry_after = cls._retry_after(e)
        base = retry_after if retry_after is not None else min(60.0, 2.0 * 2 ** attempt)
        return base + random.uniform(0, 1.0)

    def generate_json(self, prompt: str, json_schema: dict, version: str) -> Result[str]:
        key = DiskCache.key("gen", self.model_id, version, f"draw{self.draw}", prompt)
        self._local.usage = None
        if (hit := self.cache.get(key)) is not None:
            self._bump("cache_hits")
            self._local.usage = {"prompt_tokens": 0, "output_tokens": 0, "total_tokens": 0, "cached": True}
            return Ok(hit)
        types = self._genai.types

        def call():
            cfg = types.GenerateContentConfig(response_mime_type="application/json", response_json_schema=json_schema,
                                              temperature=self.temperature, seed=self.seed)
            return self._call(lambda: self.client.models.generate_content(model=self.model_id, contents=prompt,
                                                                         config=cfg))

        res = call()
        if isinstance(res, Err) and self.seed is not None and "seed" in res.reason.lower():
            log.warning("model %s rejected the seed parameter (%s); continuing without a seed", self.model_id,
                        res.reason[:120])
            self.seed, self.seed_supported = None, False
            res = call()
        if isinstance(res, Err):
            return res
        if self.seed is not None:
            self.seed_supported = True
        text = res.value.text or ""
        um = getattr(res.value, "usage_metadata", None)
        self._local.usage = {"prompt_tokens": getattr(um, "prompt_token_count", None) or 0,
                             "output_tokens": getattr(um, "candidates_token_count", None) or 0,
                             "total_tokens": getattr(um, "total_token_count", None) or 0, "cached": False}
        self.cache.put(key, text)
        return Ok(text)

    def embed(self, texts: list[str]) -> Result[list[list[float]]]:
        out: list[list[float] | None] = []
        missing: list[int] = []
        keys = [DiskCache.key("emb", self.embed_model_id, f"draw{self.draw}", t) for t in texts]
        for i, k in enumerate(keys):
            hit = self.cache.get(k)
            out.append(hit)
            if hit is None:
                missing.append(i)
            else:
                self._bump("cache_hits")
        types = self._genai.types
        cfg = types.EmbedContentConfig(task_type="SEMANTIC_SIMILARITY")
        for start in range(0, len(missing), 50):
            batch = missing[start:start + 50]
            # One Content per text: multimodal embedding models merge a bare list of strings into ONE embedding.
            contents = [types.Content(parts=[types.Part(text=texts[i])]) for i in batch]
            res = self._call(lambda c=contents: self.client.models.embed_content(
                model=self.embed_model_id, contents=c, config=cfg))
            if isinstance(res, Err):
                return res
            got = res.value.embeddings or []
            if len(got) != len(batch):
                return Err("llm_error", f"embedding count mismatch: sent {len(batch)}, got {len(got)}")
            for i, emb in zip(batch, got, strict=True):
                out[i] = list(emb.values)
                self.cache.put(keys[i], out[i])
        return Ok(out)  # type: ignore[arg-type]


class FakeLLM:
    """Deterministic test double. `responder(prompt) -> json str`. Tests only."""

    provider = "fake"
    model_id = "fake-llm"
    embed_model_id = "fake-hash-embed"

    def __init__(self, responder: Callable[[str], str]):
        self.responder = responder
        self.stats = {"api_calls": 0, "cache_hits": 0, "retries_429_503": 0}
        self.draw = 0

    def sampling(self) -> dict:
        return {"temperature": None, "seed": None, "seed_supported": False, "draw": self.draw, "note": "deterministic fake"}

    def generate_json(self, prompt: str, json_schema: dict, version: str) -> Result[str]:
        self.stats["api_calls"] += 1
        return Ok(self.responder(prompt))

    def embed(self, texts: list[str]) -> Result[list[list[float]]]:
        return Ok([hash_embed(t) for t in texts])


def hash_embed(text: str, dim: int = 256) -> list[float]:
    """Bag-of-words hashing embedding (deterministic, for tests)."""
    v = [0.0] * dim
    for tok in re.findall(r"[a-z0-9]+", text.lower()):
        v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % dim] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def make_llm(settings) -> LLM | None:
    if not settings.gemini_api_key:
        return None
    return GeminiClient(settings.gemini_api_key, settings.model_id, settings.embed_model_id,
                        settings.max_rpm, settings.cache_dir, seed=settings.llm_seed)
