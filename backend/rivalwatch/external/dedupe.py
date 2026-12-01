"""Cross-source duplicate-story removal. Two items are the same story when (DD-1) their canonical URLs match, or
(DD-2) their titles are near-identical (token Jaccard >= 0.6), or (DD-3) they report the same event type within
3 days AND share the money amount or most salient title words (overlap coefficient >= 0.5, company name excluded).
Clusters are the connected components; the most reliable (then earliest) item is the primary, the others are listed
as `also_reported_by`."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC
from urllib.parse import parse_qsl, urlencode, urlsplit

from .entity_resolution import STOP, compact, words
from .signals import amount

TITLE_JACCARD, OVERLAP, DAYS = 0.6, 0.5, 3
TRACKING = ("utm_", "ref", "fbclid", "gclid", "oc", "mc_")


def canonical(url: str) -> str:
    p = urlsplit(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith(TRACKING)]
    path = re.sub(r"/(amp)?/?$", "", p.path) or "/"
    return f"{p.netloc.lower().removeprefix('www.')}{path}{'?' + urlencode(q) if q else ''}"


@dataclass
class Story:
    idx: int
    url: str
    title: str
    event: str | None
    ts: object  # datetime | None
    reliability: float
    source: str


def _utc(ts):
    """SQLite returns naive datetimes (stored as UTC); freshly fetched items are aware."""
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


def _salient(title: str, cname: str) -> set[str]:
    return {w for w in words(title) if w not in STOP and w != cname and len(w) > 2}


def same_story(a: Story, b: Story, cname: str) -> str | None:
    if canonical(a.url) == canonical(b.url):
        return "DD-1 same canonical URL"
    ta, tb = set(words(a.title)), set(words(b.title))
    if ta and tb and len(ta & tb) / len(ta | tb) >= TITLE_JACCARD:
        return "DD-2 near-identical titles"
    if a.event and a.event == b.event and a.ts and b.ts and abs((_utc(a.ts) - _utc(b.ts)).days) <= DAYS:
        ma, mb = amount(a.title), amount(b.title)
        if ma and ma == mb:
            return "DD-3 same event + same amount"
        sa, sb = _salient(a.title, cname), _salient(b.title, cname)
        if sa and sb and len(sa & sb) / min(len(sa), len(sb)) >= OVERLAP:
            return "DD-3 same event + shared key words"
    return None


def cluster(stories: list[Story], company_name: str) -> dict[int, tuple[str, bool, list[str]]]:
    """idx -> (cluster_id, is_primary, reasons)."""
    cname = compact(company_name)
    parent = {s.idx: s.idx for s in stories}
    why: dict[int, list[str]] = {s.idx: [] for s in stories}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, a in enumerate(stories):
        for b in stories[i + 1:]:
            r = same_story(a, b, cname)
            if r:
                why[a.idx].append(f"{r} (with item {b.idx})")
                why[b.idx].append(f"{r} (with item {a.idx})")
                parent[find(a.idx)] = find(b.idx)
    groups: dict[int, list[Story]] = {}
    for s in stories:
        groups.setdefault(find(s.idx), []).append(s)
    out = {}
    for members in groups.values():
        members.sort(key=lambda s: (-s.reliability, str(s.ts or "9999")))  # most reliable, then earliest
        cid = hashlib.sha1("|".join(sorted(canonical(m.url) for m in members)).encode()).hexdigest()[:16]
        for k, m in enumerate(members):
            out[m.idx] = (cid, k == 0, why[m.idx])
    return out
