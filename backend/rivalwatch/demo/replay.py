"""Offline LLM for the demo workspace.

- Extraction prompts: answered from the hand-authored profile of that exact page version (registered by seed.py by
  the hash of the cleaned page text). Labelled provider 'demo-replay'; NEVER used for evaluation numbers.
- Every other task prompt (moves, battlecards, briefing, Ask): answered from `llm_replay.json`, responses recorded once
  from Gemini (`python -m rivalwatch.demo.seed --record`). A prompt that was not recorded returns Err, so the feature
  falls back to its deterministic path (rules / template / extractive) - the demo never needs the network.
- Embeddings: unavailable offline (Err) -> change detection runs rule-only and Ask uses keyword retrieval.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ..errors import Err, Ok, Result

REPLAY_FILE = Path(__file__).parent / "llm_replay.json"
# Task-prompt versions that only added llm_tasks.UNTRUSTED_DATA_RULE: their recordings are reused (no re-recording,
# no Gemini calls). Re-record with `--record` to drop this mapping.
PRE_RULE_VERSIONS = {"moves-p2": "moves-p1", "battlecard-p2": "battlecard-p1", "briefing-p2": "briefing-p1",
                     "ask-p3": "ask-p2", "discover-p2": "discover-p1"}
TEXT_RE = re.compile(r"--- PAGE TEXT START ---\n(.*)\n--- PAGE TEXT END ---", re.S)


def key(version: str, prompt: str) -> str:
    return hashlib.sha256(f"{version}\x1f{prompt}".encode()).hexdigest()


def text_key(text: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", " ", text).strip().encode()).hexdigest()


class ReplayLLM:
    provider = "demo-replay"
    model_id = "demo-replay (recorded gemini-3.5-flash-lite outputs)"
    embed_model_id = "none (offline)"

    def __init__(self, replay: dict[str, str] | None = None, profiles: dict[str, str] | None = None, recorder=None):
        self.replay = replay or {}
        self.profiles = profiles or {}  # text_key -> profile JSON (seed time only)
        self.recorder = recorder  # a real LLM used ONLY by `seed --record` for non-extraction prompts
        self.recorded: dict[str, str] = {}
        self.stats = {"api_calls": 0, "cache_hits": 0, "retries_429_503": 0, "replay_hits": 0, "replay_misses": 0}
        self.draw = 0

    @classmethod
    def load(cls, _demo_dir: Path | None = None) -> ReplayLLM:
        try:
            data = json.loads(REPLAY_FILE.read_text("utf-8"))
        except (OSError, ValueError):
            data = {}
        return cls(data)

    def sampling(self) -> dict:
        return {"temperature": None, "seed": None, "seed_supported": False, "draw": 0, "note": "offline demo replay"}

    def generate_json(self, prompt: str, json_schema: dict, version: str) -> Result[str]:
        m = TEXT_RE.search(prompt)
        if m and "Page URL:" in prompt:
            prof = self.profiles.get(text_key(m.group(1)))
            if prof is not None:
                self.stats["replay_hits"] += 1
                return Ok(prof)
            self.stats["replay_misses"] += 1
            return Err("replay_miss", "demo page version has no authored profile")
        k = key(version, prompt)
        if k not in self.replay and version in PRE_RULE_VERSIONS:  # recorded before the untrusted-data rule existed
            from ..llm_tasks import UNTRUSTED_DATA_RULE
            legacy = key(PRE_RULE_VERSIONS[version], prompt.replace(UNTRUSTED_DATA_RULE + "\n", "", 1))
            k = legacy if legacy in self.replay else k
        if k in self.replay:
            self.stats["replay_hits"] += 1
            return Ok(self.replay[k])
        if self.recorder is not None:
            res = self.recorder.generate_json(prompt, json_schema, version)
            if isinstance(res, Ok):
                self.recorded[k] = res.value
                self.replay[k] = res.value
            return res
        self.stats["replay_misses"] += 1
        return Err("replay_miss", "not recorded for the offline demo")

    def embed(self, texts: list[str]) -> Result[list[list[float]]]:
        return Err("offline", "embeddings are not available in the offline demo")
