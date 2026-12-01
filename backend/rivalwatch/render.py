"""HTML -> PDF with the Chromium we already ship for collection (no extra dependency). Used by battlecards + briefings."""
from __future__ import annotations

import html

from .errors import Err, Ok, Result

CSS = """
body{font-family:Georgia,'Times New Roman',serif;color:#1a1a1a;margin:36px 44px;font-size:11.5pt;line-height:1.45}
h1{font-size:20pt;margin:0 0 4px} h2{font-size:12.5pt;margin:20px 0 6px;border-bottom:1px solid #999;padding-bottom:2px}
.meta{color:#555;font-size:9.5pt} ul{margin:4px 0 0 18px;padding:0} li{margin:3px 0}
sup{font-size:7.5pt;color:#555} .src{font-size:8.5pt;color:#444;margin-top:24px} .src li{margin:2px 0}
.badge{display:inline-block;border:1px solid #777;border-radius:3px;padding:0 4px;font-size:8.5pt;margin-left:4px}
"""


def esc(x) -> str:
    return html.escape(str(x if x is not None else ""))


def page(title: str, body: str) -> str:
    return f"<!doctype html><html><head><meta charset='utf-8'><title>{esc(title)}</title><style>{CSS}</style></head>" \
           f"<body>{body}</body></html>"


def sections_html(sections: dict[str, list[dict]], labels: dict[str, str], evidence: dict[str, dict]) -> str:
    """Lines with citation superscripts + a numbered source list (ref -> excerpt, url, date)."""
    order: list[str] = []
    out = []
    for key, label in labels.items():
        lines = sections.get(key) or []
        out.append(f"<h2>{esc(label)}</h2>")
        if not lines:
            out.append("<p class='meta'>No evidence yet.</p>")
            continue
        out.append("<ul>")
        for ln in lines:
            nums = []
            for r in ln.get("citations", []):
                if r not in order:
                    order.append(r)
                nums.append(str(order.index(r) + 1))
            out.append(f"<li>{esc(ln['text'])} <sup>[{','.join(nums)}]</sup></li>")
        out.append("</ul>")
    src = []
    for i, r in enumerate(order, 1):
        e = evidence.get(r, {})
        date = (e.get("ts") or "")[:10]
        src.append(f"<li>[{i}] {esc(e.get('source', ''))} {esc(date)} — “{esc((e.get('excerpt') or '')[:220])}” "
                   f"<br><span class='meta'>{esc(e.get('url') or '')}</span></li>")
    out.append(f"<div class='src'><h2>Sources</h2><ol style='list-style:none;margin-left:0'>{''.join(src)}</ol></div>")
    return "".join(out)


def to_pdf(doc_html: str) -> Result[bytes]:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            b = p.chromium.launch()
            try:
                pg = b.new_page()
                pg.set_content(doc_html, wait_until="load")
                return Ok(pg.pdf(format="A4", print_background=True,
                                 margin={"top": "14mm", "bottom": "14mm", "left": "12mm", "right": "12mm"}))
            finally:
                b.close()
    except Exception as e:  # browser missing / launch failure -> typed error, the HTML export still works
        return Err("pdf_error", f"{type(e).__name__}: {str(e)[:200]}")
