"""Source-reliability score: official > major news > press wire > other news > blogs > forums/social."""
from __future__ import annotations

import re

TIERS = {"official": 1.0, "major_news": 0.8, "press_release": 0.7, "news": 0.65, "reference": 0.7, "blog": 0.5,
         "social": 0.4}
MAJOR = {"techcrunch.com", "reuters.com", "bloomberg.com", "ft.com", "wsj.com", "nytimes.com", "theverge.com",
         "venturebeat.com", "wired.com", "cnbc.com", "forbes.com", "businessinsider.com", "sifted.eu", "axios.com",
         "theinformation.com", "bbc.co.uk", "bbc.com", "theguardian.com", "economictimes.indiatimes.com",
         "livemint.com", "yourstory.com", "inc42.com", "zdnet.com", "arstechnica.com", "geekwire.com",
         "siliconangle.com", "apnews.com", "fortune.com", "techradar.com", "engadget.com", "protocol.com"}
WIRES = {"businesswire.com", "prnewswire.com", "globenewswire.com", "accesswire.com", "einpresswire.com"}
BLOGS = ("medium.com", "substack.com", "dev.to", "blogspot.", "wordpress.com", "hashnode.", "ghost.io")
SOCIAL = {"hn", "reddit"}


def host(url: str | None) -> str:
    m = re.match(r"https?://([^/]+)", url or "")
    return m.group(1).lower().removeprefix("www.") if m else ""


def _is(h: str, domain: str | None) -> bool:
    return bool(domain) and (h == domain or h.endswith("." + domain))


def score(source: str, url: str, publisher_url: str | None, domain: str | None) -> tuple[str, float]:
    """(tier, score). The publisher URL (RSS <source>) decides for aggregator links like news.google.com."""
    h = host(url)
    ph = host(publisher_url) or h
    if _is(h, domain) or _is(ph, domain) or source == "github":
        return "official", TIERS["official"]
    if source in SOCIAL:
        return "social", TIERS["social"]
    if source == "wikidata":
        return "reference", TIERS["reference"]
    if any(_is(ph, d) for d in MAJOR):
        return "major_news", TIERS["major_news"]
    if any(_is(ph, d) for d in WIRES):
        return "press_release", TIERS["press_release"]
    if any(b in ph for b in BLOGS):
        return "blog", TIERS["blog"]
    return "news", TIERS["news"]
