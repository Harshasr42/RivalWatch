"""Settings loaded from the repo-root .env. Missing keys disable features; they never crash."""
import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    gemini_api_key: str = ""
    model_id: str = "gemini-3.5-flash-lite"
    embed_model_id: str = "gemini-embedding-2"
    retry_limit: int = 2
    timeout: float = 30.0
    request_delay: float = 1.5
    max_rpm: int = 10
    llm_seed: int | None = 42  # fixed sampling seed (dropped automatically if a model rejects it)
    grounding_enabled: bool = False
    grounding_monthly_cap: int = 300  # hard stop well below the free grounded-request allowance
    external_after_run: bool = True  # refresh external intelligence for a company right after each of its runs

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_to: str = ""
    reddit_client_id: str = ""
    reddit_client_secret: str = ""
    github_token: str = ""
    contact_email: str = ""  # sent ONLY to Wikimedia APIs, which require a contact in the User-Agent
    capture_token: str = ""  # bearer token for POST /api/snapshots/manual (browser-capture extension / bookmarklet)
    api_token: str = ""  # shared bearer token for the whole API; empty = no auth (local dev). The Next proxy sends it.
    # extraction prompt/schema: p4/s3 (paper numbers) or p5/s4 (pricing terms). Default stays p4 until the p5 blind2
    # evaluation is run and reported (evaluation/RESULTS.md); stored per snapshot either way.
    extraction_version: Literal["p4", "p5"] = "p4"
    alert_immediate_min: float = 0.6  # ranked alerts at/above this score are pushed now; the rest wait for the digest
    allow_private_hosts: str = ""  # SSRF allowlist for local targets: "127.0.0.1:8201-8210,[::1]:9000"; empty = none
    allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000"  # browser origins allowed to call the API
    rate_limit_per_min: int = 120  # write requests (POST/PUT/PATCH/DELETE) per client IP per minute; 0 = off

    @property
    def origins(self) -> set[str]:
        return {o.strip().rstrip("/") for o in self.allowed_origins.split(",") if o.strip()}

    # Change detection / confidence (overridable via tuned_params.json or /settings)
    reworded_threshold: float = 0.88
    pair_threshold: float = 0.70
    low_confidence_threshold: float = 0.6

    tuned_params_path: Path | None = ROOT / "evaluation" / "tuned_params.json"
    data_dir: Path = ROOT / "data"
    database_url: str = ""
    user_agent: str = "RivalWatchBot/0.1 (+academic research project; respects robots.txt)"

    @property
    def db_url(self) -> str:
        return self.database_url.strip() or f"sqlite:///{(self.data_dir / 'rivalwatch.db').as_posix()}"

    @property
    def screenshot_dir(self) -> Path:
        return self.data_dir / "screenshots"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    def feature_status(self) -> dict[str, dict]:
        """Which optional features are configured, with a setup hint for each missing one."""

        def f(ok: bool, hint: str) -> dict:
            return {"enabled": ok, "hint": None if ok else hint}

        return {
            "extraction": f(bool(self.gemini_api_key), "Add GEMINI_API_KEY to .env (free key at aistudio.google.com)."),
            "semantic_layer": f(bool(self.gemini_api_key), "Needs GEMINI_API_KEY for embeddings."),
            "grounding": f(self.grounding_enabled and bool(self.gemini_api_key),
                           "Set GROUNDING_ENABLED=true (requires billing on the Gemini project)."),
            "telegram": f(bool(self.telegram_bot_token and self.telegram_chat_id),
                          "Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID."),
            "email": f(bool(self.smtp_host), "Set SMTP_* variables."),
            "reddit": f(bool(self.reddit_client_id and self.reddit_client_secret),
                        "Set REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET."),
            "github": f(True, None),
            "browser_capture": f(len(self.capture_token) >= 16,
                                 "Set CAPTURE_TOKEN (16+ random characters) to enable the browser-capture extension."),
        }


log = logging.getLogger("rivalwatch.config")


def load_tuned_params(path: Path) -> dict | None:
    """Thresholds + confidence weights tuned on the TUNING split. Missing/invalid -> None + warning (defaults used)."""
    try:
        t = json.loads(Path(path).read_text("utf-8"))
        chosen = t["thresholds"]["chosen"]
        out = {"reworded_threshold": float(chosen["reworded_threshold"]),
               "pair_threshold": float(chosen["pair_threshold"]),
               "weights": {k: float(v) for k, v in t["weights"]["chosen"].items()},
               "source": str(path), "tuned_at": t.get("generated_at"), "provider": t.get("provider")}
    except FileNotFoundError:
        log.warning("tuned params not found at %s - using config defaults (run: python -m evaluation.evaluate --tune)",
                    path)
        return None
    except (OSError, ValueError, KeyError, TypeError) as e:
        log.warning("tuned params at %s unreadable (%s) - using config defaults", path, e)
        return None
    if out["provider"] != "gemini":
        log.warning("tuned params at %s came from provider %r, not gemini - using config defaults", path, out["provider"])
        return None
    return out


@lru_cache
def get_settings() -> Settings:
    return Settings()
