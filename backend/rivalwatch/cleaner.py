"""Acquisition layer: HTML -> stable cleaned text.

Formatting-only edits (classes, inline tags, indentation, CSS) must produce identical text,
so the SHA-256 hash stays the same and the model is skipped.
"""
import hashlib
import re
from dataclasses import dataclass

from bs4 import BeautifulSoup, Comment

DROP_TAGS = ["script", "style", "noscript", "svg", "iframe", "template", "head", "nav", "footer", "form"]
BLOCK_TAGS = {
    "address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt", "fieldset", "figcaption",
    "figure", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li", "main", "ol", "p", "pre",
    "section", "table", "tbody", "td", "th", "thead", "tr", "ul", "summary", "details",
}
NOISE_RE = re.compile(r"cookie|consent|gdpr", re.IGNORECASE)


@dataclass
class CleanPage:
    title: str
    text: str
    content_hash: str


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def clean(html: str) -> CleanPage:
    soup = BeautifulSoup(html, "lxml")
    title = soup.title.get_text(strip=True) if soup.title else ""
    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    for tag in soup.find_all(DROP_TAGS):
        tag.decompose()
    for tag in soup.find_all(attrs={"role": "navigation"}):
        tag.decompose()
    for tag in soup.find_all(attrs={"aria-hidden": "true"}):
        tag.decompose()
    for tag in soup.find_all(attrs={"id": NOISE_RE}) + soup.find_all(attrs={"class": NOISE_RE}):
        if not tag.decomposed:
            tag.decompose()
    for tag in soup.find_all(BLOCK_TAGS):
        tag.insert_before("\n")
        tag.insert_after("\n")
    raw = soup.get_text(" ")  # a space between adjacent nodes: "Plus" "Add Notetaker" must not fuse
    lines: list[str] = []
    for line in raw.split("\n"):
        line = re.sub(r"\s+", " ", line).strip()
        if line and (not lines or lines[-1] != line):
            lines.append(line)
    text = "\n".join(lines)
    return CleanPage(title=title, text=text, content_hash=sha256(text))
