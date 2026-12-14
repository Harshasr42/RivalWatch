"""HTML -> markdown for the ingestion lanes. Drops boilerplate (nav/footer/cookie banners), keeps headings,
lists and tables (pricing grids). Shared by WebPageConnector, UserSnapshotConnector and changelog pages."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup, Comment, Tag

from ..cleaner import BLOCK_TAGS

DROP_TAGS = ["script", "style", "noscript", "svg", "iframe", "template", "head", "nav", "footer", "aside", "form"]
NOISE_RE = re.compile(r"cookie|consent|gdpr", re.IGNORECASE)
_WS = re.compile(r"\s+")


def _text(el: Tag) -> str:
    return _WS.sub(" ", el.get_text(" ")).strip()


def _table(t: Tag) -> str:
    rows = [[_text(c) for c in tr.find_all(["th", "td"])] for tr in t.find_all("tr")]
    rows = [r for r in rows if any(r)]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    out = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * width]
    out += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(out)


RENDERED = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "table", "pre"}


def _render(el: Tag) -> str:
    if el.name == "table":
        return _table(el)
    t = _text(el)
    if not t:
        return ""
    if el.name == "li":
        return f"- {t}"
    if el.name[0] == "h":
        return f"{'#' * int(el.name[1])} {t}"
    return t


def html_to_markdown(html: str) -> tuple[str, str]:
    """Returns (title, markdown). Deterministic: formatting-only edits give identical output."""
    soup = BeautifulSoup(html, "lxml")
    title = soup.title.get_text(strip=True) if soup.title else ""
    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    for tag in soup.find_all(DROP_TAGS) + soup.find_all(attrs={"role": "navigation"}) + soup.find_all(
            attrs={"aria-hidden": "true"}):
        if not tag.decomposed:
            tag.decompose()
    for tag in soup.find_all(attrs={"id": NOISE_RE}) + soup.find_all(attrs={"class": NOISE_RE}):
        if not tag.decomposed:
            tag.decompose()
    root = soup.body or soup
    lines: list[str] = []

    def emit(block: str) -> None:
        if block and (not lines or lines[-1] != block):
            lines.append(block)

    def walk(node: Tag) -> None:
        # text directly inside a block container (pricing cards: <div><span>$</span><span>15</span></div>) is kept as a
        # paragraph, joined as the browser renders inline elements, so the manual/extension lanes see what Playwright sees
        inline: list[str] = []

        def flush() -> None:
            emit(_WS.sub(" ", "".join(inline)).strip())
            inline.clear()

        for child in node.children:
            if not isinstance(child, Tag):
                inline.append(str(child))
            elif child.name in RENDERED:
                flush()
                emit(_render(child))
            elif child.name in BLOCK_TAGS:
                flush()
                walk(child)
            else:
                inline.append(child.get_text(""))
        flush()

    walk(root)
    if not title:
        h1 = root.find("h1")
        title = _text(h1) if h1 else ""
    return title, "\n\n".join(lines)
