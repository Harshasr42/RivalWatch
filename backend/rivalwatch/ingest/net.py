"""One polite GET shared by every network lane: robots check, per-host delay, typed outcome. Never raises."""
from __future__ import annotations

import httpx

from ..collector import PoliteDelay, RobotsPolicy
from .models import CollectionStatus


def polite_get(url: str, *, http: httpx.Client, robots: RobotsPolicy,
               delay: PoliteDelay) -> tuple[CollectionStatus, httpx.Response | None, str]:
    """Returns (status, response, reason). FETCHED means 2xx; any other status carries a reason.
    A block (403/429/...) is reported as HTTP_BLOCKED and never retried around."""
    if not robots.allowed(url):
        return CollectionStatus.ROBOTS_DISALLOWED, None, "disallowed by robots.txt (or robots.txt unreachable)"
    delay.wait(url)
    try:
        r = http.get(url, follow_redirects=True, headers={"User-Agent": robots.user_agent})
    except httpx.TimeoutException:
        return CollectionStatus.TIMEOUT, None, "timeout"
    except httpx.HTTPError as e:
        return CollectionStatus.HTTP_BLOCKED, None, f"network error: {type(e).__name__}"
    if r.status_code >= 400:
        return CollectionStatus.HTTP_BLOCKED, r, f"HTTP {r.status_code}"
    return CollectionStatus.FETCHED, r, ""
