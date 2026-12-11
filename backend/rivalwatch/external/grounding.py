"""Google Search ONLY via Gemini "Grounding with Google Search" (official; google.com is never scraped).
Off unless GROUNDING_ENABLED=true (needs billing on the Gemini project). Monthly usage is counted in the DB and the
connector stops at GROUNDING_MONTHLY_CAP, well before the free allowance runs out. Only events whose source URL
(or its domain) is among the grounding chunks returned by the API are kept (the model cannot invent a citation)."""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from .. import store
from ..config import Settings
from ..errors import Err, Ok, Result
from .base import CompanyCtx, Http, MockHttp, RawItem

PROMPT = """Search the web for news from the last 12 months about the company {name} (official website {domain}).
Report only: funding rounds, acquisitions, leadership changes (executive hires/departures), product launches,
partnerships, and notable reputation events. Return ONLY a JSON array, each element:
{{"event_type": "funding|acquisition|leadership|launch|partnership|reputation", "title": "...",
  "date": "YYYY-MM-DD or null", "summary": "one sentence", "source_url": "the URL of the article you used"}}
Return [] if you find nothing about THIS company (beware of other companies with similar names)."""


def month() -> str:
    return datetime.now(UTC).strftime("%Y-%m")


def usage(s: Session) -> int:
    u = s.get(store.GroundingUsage, month())
    return u.calls if u else 0


def bump(s: Session) -> None:
    """Count a paid call and commit at once, so a refresh that fails later can never under-count usage against
    the cap. Grounding is the first connector of a refresh (service.connectors), so nothing else is pending yet."""
    u = s.get(store.GroundingUsage, month())
    if u is None:
        s.add(store.GroundingUsage(month=month(), calls=1))
    else:
        u.calls += 1
    s.commit()


def gemini_caller(settings: Settings) -> Callable[[str], Result[dict]]:
    def call(prompt: str) -> Result[dict]:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=settings.gemini_api_key, http_options=types.HttpOptions(timeout=60_000))
            r = client.models.generate_content(
                model=settings.model_id, contents=prompt,
                config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())],
                                                   temperature=0))
        except Exception as e:  # SDK / API errors -> typed error
            return Err("error", f"grounding: {type(e).__name__}: {str(e)[:200]}")
        chunks = []
        for cand in r.candidates or []:
            gm = getattr(cand, "grounding_metadata", None)
            for ch in getattr(gm, "grounding_chunks", None) or []:
                web = getattr(ch, "web", None)
                if web and web.uri:
                    chunks.append({"uri": web.uri, "title": web.title})
        return Ok({"text": r.text or "", "chunks": chunks})
    return call


class Grounding:
    name, requires, tier = "grounding", "GROUNDING_ENABLED=true + billing", "news"

    def __init__(self, s: Session | None = None, caller: Callable[[str], Result[dict]] | None = None):
        self.s, self.caller = s, caller

    def available(self, settings: Settings):
        if not settings.gemini_api_key:
            return False, "Needs GEMINI_API_KEY."
        if not settings.grounding_enabled:
            return False, "Set GROUNDING_ENABLED=true (requires billing on the Gemini project)."
        return True, None

    def capped(self, settings: Settings) -> str | None:
        if self.s is not None and usage(self.s) >= settings.grounding_monthly_cap:
            return f"monthly cap reached ({settings.grounding_monthly_cap} grounded calls in {month()})"
        return None

    def fetch(self, c: CompanyCtx, http: Http) -> Result[list[RawItem]]:
        if isinstance(http, MockHttp):
            res = http.get("grounding", "grounding")
            res = res if isinstance(res, Err) else Ok(json.loads(res.value))
        else:
            if http.settings and (why := self.capped(http.settings)):
                return Err("capped", why)
            caller = self.caller or gemini_caller(http.settings)
            res = caller(PROMPT.format(name=c.name, domain=c.domain or "unknown"))
            if self.s is not None:
                bump(self.s)
        if isinstance(res, Err):
            return res
        return Ok(parse(res.value))


def parse(payload: dict) -> list[RawItem]:
    text = payload.get("text") or ""
    m = re.search(r"\[.*\]", text, re.S)
    try:
        events = json.loads(m.group(0)) if m else []
    except json.JSONDecodeError:
        events = []
    chunks = payload.get("chunks", [])
    grounded = {c["uri"]: c.get("title") for c in chunks}
    # Gemini's chunk URIs are usually vertexaisearch redirect links whose title is the source domain, so a cited URL
    # also counts when its domain is one of the grounded sources. A domain no search result came from is dropped.
    by_domain = {_domain(c.get("title") or ""): c for c in chunks} | \
                {_domain(c["uri"]): c for c in chunks if REDIRECT not in c["uri"]}
    by_domain.pop("", None)
    out = []
    for e in events if isinstance(events, list) else []:
        url = (e or {}).get("source_url")
        chunk = {"uri": url, "title": grounded[url]} if url in grounded else by_domain.get(_domain(url or ""))
        if not url or chunk is None:  # citation must come from a real grounding chunk
            continue
        try:
            ts = datetime.fromisoformat(e["date"]).replace(tzinfo=UTC) if e.get("date") else None
        except ValueError:
            ts = None
        out.append(RawItem("grounding", "news", url, e.get("title") or chunk.get("title") or url, e.get("summary"),
                           chunk.get("title"), None, ts,
                           raw={"event_type": e.get("event_type"), "grounding_uri": chunk["uri"]}))
    return out


REDIRECT = "grounding-api-redirect"


def _domain(s: str) -> str:
    """'https://www.TechCrunch.com/x' or 'techcrunch.com' -> 'techcrunch.com'; '' when it is not a domain."""
    host = (urlsplit(s).hostname if "://" in s else s.strip().split("/")[0]) or ""
    host = host.lower().removeprefix("www.")
    return host if "." in host and " " not in host else ""
