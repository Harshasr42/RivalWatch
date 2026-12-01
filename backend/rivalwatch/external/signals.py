"""Deterministic enrichment of external items: event type (keyword rules) and a simple lexicon sentiment."""
from __future__ import annotations

import re

EVENTS = [  # first match wins
    ("acquisition", r"\b(acquires|acquired|acquisition|to acquire|buys|bought|merges with|merger)\b"),
    ("funding", r"\b(raises|raised|funding|series [a-f]|seed round|pre-seed|valuation|closes .{0,25}round)\b"
                r"|\b(lands|secures) \$|\$\d+(\.\d+)?\s?(m|bn|million|billion)\b"),  # no \b before '$' (non-word)
    ("leadership", r"\b(appoints|appointed|names .{0,40}(ceo|cfo|cto|coo|chief|president|vp)|hires .{0,30}"
                   r"(chief|vp|head)|steps down|joins as|new (ceo|cfo|cto|coo)|chief .{0,20}officer)\b"),
    ("expansion", r"\b(expands|expansion|expanding|opens .{0,30}office|new office|enters|launches in)\b"),
    ("launch", r"\b(launch(es|ed)?|introduc(es|ing|ed)|unveils|releases|released|show hn|now available|announces "
               r"new|rolls out)\b"),
    ("partnership", r"\b(partners with|partnership|teams up|integration with)\b"),
    ("hiring", r"\b(is hiring|we're hiring|hiring|job opening|open roles)\b"),
    ("reputation", r"\b(outage|breach|lawsuit|sued|layoffs|lays off|fined|vulnerability|downtime)\b"),
]
POS = set("love loved great best fast easy excellent amazing awesome solid reliable recommend growth raises launch "
          "launches improved favorite impressive smooth".split())
NEG = set("bug bugs slow outage down expensive layoffs breach lawsuit hate worse worst broken scam fail failed "
          "failing problem issues pricey disappointed".split())


def event_type(title: str, summary: str | None = None) -> str | None:
    t = f"{title} {summary or ''}".lower()
    for name, pat in EVENTS:
        if re.search(pat, t):
            return name
    return None


def sentiment(title: str, summary: str | None = None) -> float:
    toks = re.findall(r"[a-z']+", f"{title} {summary or ''}".lower())
    p, n = sum(t in POS for t in toks), sum(t in NEG for t in toks)
    return round((p - n) / (p + n), 3) if p + n else 0.0


def amount(text: str) -> float | None:
    """'$18M', '18 million', '$1.2bn' -> number (for duplicate-story signatures)."""
    m = re.search(r"\$?\s?(\d+(?:\.\d+)?)\s?(m|mn|million|bn|b|billion)\b", text.lower())
    if not m:
        return None
    mult = 1e9 if m.group(2) in ("bn", "b", "billion") else 1e6
    return float(m.group(1)) * mult
