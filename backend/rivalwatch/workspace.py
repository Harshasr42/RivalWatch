"""Real vs Demo workspace: two separate SQLite databases behind one switch. Never mixed: every request resolves its
session factory, LLM and pipeline from the ACTIVE workspace only. The demo workspace is fully offline (seeded data,
replayed model outputs, no connectors/alerts/collection over the network)."""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Literal

from sqlalchemy.orm import Session, sessionmaker

from . import store
from .config import Settings
from .llm_client import LLM

log = logging.getLogger("rivalwatch.workspace")
Name = Literal["real", "demo"]


def demo_dir(settings: Settings) -> Path:
    return settings.data_dir / "demo"


def demo_db_path(settings: Settings) -> Path:
    return demo_dir(settings) / "rivalwatch-demo.db"


class Workspaces:
    def __init__(self, settings: Settings, real_sessions: sessionmaker[Session], real_llm: LLM | None, real_pipeline):
        self.settings = settings
        self._real = (real_sessions, real_llm, real_pipeline)
        self._demo: tuple | None = None
        self._lock = threading.Lock()
        self._state = settings.data_dir / "workspace.json"
        self.active: Name = self._load()

    def _load(self) -> Name:
        try:
            v = json.loads(self._state.read_text("utf-8")).get("active", "real")
        except FileNotFoundError:
            return "real"
        except (OSError, ValueError) as e:
            log.warning("workspace.json unreadable (%s) - using the real workspace", e)
            return "real"
        if v == "demo" and not demo_db_path(self.settings).exists():
            return "real"
        return "demo" if v == "demo" else "real"

    def demo_available(self) -> bool:
        return demo_db_path(self.settings).exists()

    def _demo_parts(self) -> tuple:
        with self._lock:
            if self._demo is None:
                from .demo.replay import ReplayLLM
                from .pipeline import Pipeline

                sessions = store.make_session_factory(f"sqlite:///{demo_db_path(self.settings).as_posix()}")
                llm = ReplayLLM.load(demo_dir(self.settings))
                demo_settings = self.settings.model_copy(update={"data_dir": demo_dir(self.settings),
                                                                 "tuned_params_path": None})
                self._demo = (sessions, llm, Pipeline(demo_settings, sessions, llm))
            return self._demo

    def switch(self, name: Name) -> None:
        if name == "demo" and not self.demo_available():
            raise FileNotFoundError("demo workspace not built yet: run  backend\\.venv\\Scripts\\python -m "
                                    "rivalwatch.demo.seed")
        self.active = name
        try:
            self._state.parent.mkdir(parents=True, exist_ok=True)
            self._state.write_text(json.dumps({"active": name}), "utf-8")
        except OSError as e:
            log.warning("could not persist workspace choice: %s", e)

    def _parts(self) -> tuple:
        return self._demo_parts() if self.active == "demo" else self._real

    def sessions(self) -> sessionmaker[Session]:
        return self._parts()[0]

    def llm(self) -> LLM | None:
        return self._parts()[1]

    def pipeline(self):
        return self._parts()[2]

    def screenshot_dir(self) -> Path:
        return (demo_dir(self.settings) if self.active == "demo" else self.settings.data_dir) / "screenshots"
