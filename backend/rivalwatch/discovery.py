"""Acquisition layer: discover monitorable pages from sitemap.xml + homepage navigation."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

import httpx
from bs4 import BeautifulSoup

from . import netguard
from .collector import RobotsPolicy
from .config import Settings
from .errors import Err, Ok, Result
from .llm_client import LLM

# Synonyms + common non-English words per kind (EN, DE, FR, ES, IT, NL, PT). Order matters: the first match wins,
# so specific kinds (pricing, security, integrations, customers) come before broad ones (features).
KEYWORDS: dict[str, tuple[str, ...]] = {
    "pricing": ("pric", r"plans?\b", "billing", "preise", "tarif", "precios", "prezzi", "prijzen", "preços", "precos",
                "abonnement", "suscripci"),
    "security": ("security", r"\btrust", "compliance", r"\bgdpr", r"soc-?2", "sicherheit", "sécurité", "securite",
                 "seguridad", "sicurezza", "datenschutz"),
    "integrations": ("integrat", "marketplace", r"\bapps\b", r"\bconnectors?\b", "integraciones", "intégrations"),
    "customers": ("customer", r"case-?stud", "success-?stor", "testimonial", "kunden", "referenzen", r"\bclients?\b",
                  "clientes", "clienti", "klanten"),
    "features": ("feature", "product", "platform", "capabilit", "funktion", "fonctionnalit", "produit", "producto",
                 "funcionalidad", "funzionalit", "produkt"),
    "changelog": ("changelog", "release", r"what-?s-?new", "updates", "neuigkeiten", "nouveaut", "novedades",
                  "novità"),
    "blog": (r"\bblog", "news", r"\bpress", "articles", "presse", "actualit", "noticias", "notizie"),
    "careers": ("career", "jobs", r"join-?us", "hiring", "work-with-us", "karriere", "stellen", "carrière", "carriere",
                "emplois", "empleo", "trabaja", "lavora", "vacature", "vagas"),
}
KIND_PATTERNS: list[tuple[str, re.Pattern]] = [(k, re.compile("|".join(v), re.IGNORECASE)) for k, v in KEYWORDS.items()]
KIND_ORDER = ["home", "pricing", "features", "integrations", "customers", "security", "changelog", "blog", "careers"]
LLM_LINK_CAP = 40  # unclassified nav links sent to the one fallback call per site
CLASSIFY_SCHEMA = {"type": "object", "properties": {"links": {"type": "array", "items": {"type": "object", "properties": {
    "i": {"type": "integer"}, "kind": {"type": "string", "enum": [*KIND_ORDER[1:], "other"]}},
    "required": ["i", "kind"]}}}, "required": ["links"]}


@dataclass
class DiscoveredPage:
    url: str
    kind: str  # one of KIND_ORDER
    source: str  # sitemap | nav | root | nav-llm


def normalize_url(url: str) -> str:
    p = urlsplit(url)
    path = p.path.rstrip("/") or "/"
    return urlunsplit((p.scheme, p.netloc.lower(), path, "", ""))


def classify(url: str, anchor_text: str = "") -> str | None:
    path = unquote(urlsplit(url).path)
    if path in ("", "/"):
        return "home"
    for kind, pat in KIND_PATTERNS:
        if pat.search(path) or (anchor_text and pat.search(anchor_text)):
            return kind
    return None


def _sitemap_urls(client: httpx.Client, origin: str) -> list[str]:
    try:
        r = client.get(f"{origin}/sitemap.xml")
    except httpx.HTTPError:
        return []
    if r.status_code != 200:
        return []
    return re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", r.text)


def classify_links_llm(llm: LLM, links: list[tuple[str, str]]) -> dict[str, str]:
    """One cheap call: page kind per (url, link text) the keyword map could not place. Failures -> {} (keywords only)."""
    if not links:
        return {}
    listing = "\n".join(f"{i}. {text[:80]} -> {urlsplit(url).path[:120]}" for i, (url, text) in enumerate(links))
    prompt = ("Classify each website navigation link of a B2B software company by what page it opens. Kinds: "
              f"{', '.join(KIND_ORDER[1:])}, or other. The text may be in any language. Answer with the index and "
              f"kind of every link.\n\n{listing}")
    res = llm.generate_json(prompt, CLASSIFY_SCHEMA, "discover-links-v1")
    if not isinstance(res, Ok):
        return {}
    try:
        rows = json.loads(res.value).get("links", [])
        return {links[r["i"]][0]: r["kind"] for r in rows
                if isinstance(r, dict) and isinstance(r.get("i"), int) and 0 <= r["i"] < len(links)
                and r.get("kind") in KIND_ORDER[1:]}
    except (ValueError, AttributeError, KeyError, TypeError):
        return {}


def discover(base_url: str, settings: Settings, llm: LLM | None = None) -> Result[list[DiscoveredPage]]:
    parts = urlsplit(base_url if "://" in base_url else f"https://{base_url}")
    origin = f"{parts.scheme}://{parts.netloc}"
    host = parts.netloc.lower()
    robots = RobotsPolicy(settings.user_agent, min(settings.timeout, 15))
    candidates: list[tuple[str, str, str]] = [(origin + "/", "", "root")]
    with netguard.client(timeout=settings.timeout, follow_redirects=True,
                      headers={"User-Agent": settings.user_agent}) as client:
        if robots.allowed(origin + "/sitemap.xml"):  # robots.txt first: nothing is fetched before it allows it
            candidates += [(u, "", "sitemap") for u in _sitemap_urls(client, origin)]
        if robots.allowed(origin + "/"):
            try:
                r = client.get(origin + "/")
                if r.status_code < 400:
                    soup = BeautifulSoup(r.text, "lxml")
                    for a in soup.find_all("a", href=True):
                        candidates.append((urljoin(origin + "/", a["href"]), a.get_text(" ", strip=True), "nav"))
            except httpx.HTTPError as e:
                if len(candidates) == 1:
                    return Err("discovery_failed", f"homepage unreachable: {e}")
    best: dict[str, DiscoveredPage] = {}
    rows: list[tuple[str, str | None, str]] = []
    unknown: dict[str, str] = {}
    for url, text, source in candidates:
        if urlsplit(url).netloc.lower() != host or urlsplit(url).scheme not in ("http", "https"):
            continue
        url = normalize_url(url)
        kind = classify(url, text)
        rows.append((url, kind, source))
        if kind is None and source == "nav" and text and len(unknown) < LLM_LINK_CAP:
            unknown.setdefault(url, text)
    if llm is not None and unknown:  # fallback for words the keyword map misses (other languages, brand names)
        guessed = classify_links_llm(llm, list(unknown.items()))
        rows = [(u, k or guessed.get(u), "nav-llm" if k is None and u in guessed else src) for u, k, src in rows]
    for url, kind, source in rows:
        if not kind or not robots.allowed(url):
            continue
        cur = best.get(kind)
        # prefer the shortest path per kind (e.g. /pricing over /pricing/enterprise)
        if cur is None or len(urlsplit(url).path) < len(urlsplit(cur.url).path):
            best[kind] = DiscoveredPage(url=url, kind=kind, source=source)
    return Ok(sorted(best.values(), key=lambda d: KIND_ORDER.index(d.kind)))
