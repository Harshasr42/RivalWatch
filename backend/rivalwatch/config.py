"""Settings loaded from the repo-root .env. Missing keys disable features; they never crash."""
from functools import lru_cache
from pathlib import Path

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
    grounding_enabled: bool = False

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    smtp_host: str = ""
    reddit_client_id: str = ""
    reddit_client_secret: str = ""
    github_token: str = ""

    # Change detection / confidence (overridable via tuned_params.json or /settings)
    reworded_threshold: float = 0.88
    pair_threshold: float = 0.70
    low_confidence_threshold: float = 0.6

    data_dir: Path = ROOT / "data"
    database_url: str = ""
    user_agent: str = "RivalWatchBot/0.1 (+academic research project; respects robots.txt)"

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{(self.data_dir / 'rivalwatch.db').as_posix()}"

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
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
