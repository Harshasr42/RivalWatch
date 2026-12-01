"""Small helpers shared by every router: row serialisation, 404 lookups, the app context and its DB dependency."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session, sessionmaker

from .config import Settings
from .llm_client import LLM


def row(obj) -> dict:
    out = {}
    for c in obj.__table__.columns:
        v = getattr(obj, c.key)
        out[c.key] = v.isoformat() if hasattr(v, "isoformat") else v
    return out


def get_or_404(s: Session, model, id_: int):
    obj = s.get(model, id_)
    if obj is None:
        raise HTTPException(404, f"{model.__name__} {id_} not found")
    return obj


@dataclass
class Ctx:
    """Everything a router needs. `sessions()` returns the ACTIVE workspace's session factory (real or demo)."""
    settings: Settings
    llm_fn: Callable[[], LLM | None]  # real: Gemini (or None without a key); demo: offline replay
    sessions: Callable[[], sessionmaker[Session]]
    workspace: Callable[[], str]
    pipeline_fn: Callable[[], Any] = lambda: None
    screenshot_dir_fn: Callable[[], Path] | None = None

    @property
    def screenshot_dir(self) -> Path:
        return self.screenshot_dir_fn() if self.screenshot_dir_fn else self.settings.screenshot_dir

    @property
    def llm(self) -> LLM | None:
        return self.llm_fn()

    @property
    def pipeline(self):
        return self.pipeline_fn()

    @property
    def online(self) -> bool:
        """Outbound network (connectors, Telegram/SMTP, competitor verification) only in the real workspace."""
        return self.workspace() == "real"


def ctx_of(request: Request) -> Ctx:
    return request.app.state.ctx


def db(request: Request):
    with ctx_of(request).sessions()() as s:
        yield s
