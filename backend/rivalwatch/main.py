"""ASGI entry point: `uvicorn rivalwatch.main:app` (no --reload on Windows; Playwright runs in worker threads)."""
from .api import create_app

app = create_app()
