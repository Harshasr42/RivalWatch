"""Feature 12 - visual change detection: pixel diff of consecutive full-page screenshots on a coarse grid,
connected changed cells -> highlighted regions, plus a diff overlay image for the before/after slider."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import store
from .api_util import Ctx, ctx_of, db, get_or_404, row
from .errors import Err, Ok, Result

CELL = 16  # px
CELL_THRESHOLD = 10.0  # mean absolute RGB difference (0-255) for a grid cell to count as changed
SIGNIFICANT_PCT = 0.5  # % of page area; below this a diff is recorded but not flagged
MAX_REGIONS = 25


@dataclass
class Diff:
    changed_pct: float
    regions: list[dict]
    size: tuple[int, int]
    overlay: Image.Image


def _load(path: str) -> Result[Image.Image]:
    try:
        with Image.open(path) as im:
            return Ok(im.convert("RGB"))
    except (OSError, ValueError) as e:
        return Err("image_error", f"cannot read screenshot {path}: {e}")


def diff_images(a: Image.Image, b: Image.Image, cell: int = CELL, threshold: float = CELL_THRESHOLD) -> Diff:
    w, h = max(a.width, b.width), max(a.height, b.height)
    pa, pb = Image.new("RGB", (w, h), "white"), Image.new("RGB", (w, h), "white")
    pa.paste(a, (0, 0))
    pb.paste(b, (0, 0))
    d = np.abs(np.asarray(pa, dtype=np.int16) - np.asarray(pb, dtype=np.int16)).mean(axis=2)
    gh, gw = -(-h // cell), -(-w // cell)
    padded = np.zeros((gh * cell, gw * cell))
    padded[:h, :w] = d
    grid = padded.reshape(gh, cell, gw, cell).mean(axis=(1, 3)) > threshold
    regions = _components(grid, cell, w, h)
    changed_pct = round(100 * grid.sum() / grid.size, 3) if grid.size else 0.0
    overlay = pb.copy()
    dr = ImageDraw.Draw(overlay, "RGBA")
    for r in regions:
        box = (r["x"], r["y"], r["x"] + r["w"], r["y"] + r["h"])
        dr.rectangle(box, fill=(255, 64, 32, 50), outline=(220, 40, 20, 255), width=3)
    return Diff(changed_pct, regions, (w, h), overlay)


def _components(grid: np.ndarray, cell: int, w: int, h: int) -> list[dict]:
    seen = np.zeros_like(grid, dtype=bool)
    out = []
    gh, gw = grid.shape
    for y0 in range(gh):
        for x0 in range(gw):
            if not grid[y0, x0] or seen[y0, x0]:
                continue
            q, cells = deque([(y0, x0)]), []
            seen[y0, x0] = True
            while q:
                y, x = q.popleft()
                cells.append((y, x))
                for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                    if 0 <= ny < gh and 0 <= nx < gw and grid[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((ny, nx))
            ys, xs = [c[0] for c in cells], [c[1] for c in cells]
            x, y = min(xs) * cell, min(ys) * cell
            out.append({"x": x, "y": y, "w": min(w, (max(xs) + 1) * cell) - x, "h": min(h, (max(ys) + 1) * cell) - y,
                        "cells": len(cells)})
    out.sort(key=lambda r: -r["cells"])
    return out[:MAX_REGIONS]


def compare_snapshots(s: Session, old: store.Snapshot, new: store.Snapshot, out_dir: Path) -> Result[store.VisualChange]:
    existing = s.scalars(select(store.VisualChange).where(store.VisualChange.old_snapshot_id == old.id,
                                                          store.VisualChange.new_snapshot_id == new.id)).first()
    if existing:
        return Ok(existing)
    if not (old.screenshot_path and new.screenshot_path):
        return Err("no_screenshot", "both snapshots need a screenshot")
    if old.screenshot_path == new.screenshot_path:
        return Err("identical", "same screenshot file (page version unchanged)")
    a, b = _load(old.screenshot_path), _load(new.screenshot_path)
    if isinstance(a, Err):
        return a
    if isinstance(b, Err):
        return b
    d = diff_images(a.value, b.value)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"diff_{old.id}_{new.id}.png"
    try:
        d.overlay.save(path)
    except OSError as e:
        return Err("image_error", f"cannot write diff image: {e}")
    vc = store.VisualChange(page_id=new.page_id, old_snapshot_id=old.id, new_snapshot_id=new.id,
                            changed_pct=d.changed_pct, regions=d.regions, diff_path=str(path),
                            significant=d.changed_pct >= SIGNIFICANT_PCT)
    s.add(vc)
    s.commit()
    return Ok(vc)


def compute_for_page(s: Session, page_id: int, out_dir: Path) -> dict:
    snaps = list(s.scalars(select(store.Snapshot).where(store.Snapshot.page_id == page_id,
                                                        store.Snapshot.screenshot_path.is_not(None))
                           .order_by(store.Snapshot.id)))
    made, errors = [], []
    for old, new in zip(snaps, snaps[1:], strict=False):
        r = compare_snapshots(s, old, new, out_dir)
        if isinstance(r, Err):
            if r.kind != "identical":
                errors.append(r.reason)
        else:
            made.append(r.value.id)
    return {"visual_changes": made, "errors": errors}


def compute_for_run(s: Session, run_id: int, out_dir: Path) -> dict:
    pages = set(s.scalars(select(store.Snapshot.page_id).where(store.Snapshot.run_id == run_id,
                                                               store.Snapshot.screenshot_path.is_not(None))))
    out = {"visual_changes": [], "errors": []}
    for pid in sorted(pages):
        r = compute_for_page(s, pid, out_dir)
        out["visual_changes"] += r["visual_changes"]
        out["errors"] += r["errors"]
    return out


# ---- API ---------------------------------------------------------------------------------------------------------
router = APIRouter(tags=["visual"])


@router.post("/pages/{pid}/visual-diff")
def compute_route(pid: int, s: Session = Depends(db), ctx: Ctx = Depends(ctx_of)):
    get_or_404(s, store.Page, pid)
    return compute_for_page(s, pid, ctx.screenshot_dir / "diffs")


@router.get("/visual-changes")
def list_route(page_id: int | None = None, company_id: int | None = None, significant: bool = False,
               s: Session = Depends(db)):
    q = select(store.VisualChange, store.Page).join(store.Page, store.VisualChange.page_id == store.Page.id)
    if page_id:
        q = q.where(store.VisualChange.page_id == page_id)
    if company_id:
        q = q.where(store.Page.company_id == company_id)
    if significant:
        q = q.where(store.VisualChange.significant.is_(True))
    return [{**row(v), "url": p.url, "company_id": p.company_id} for v, p in
            s.execute(q.order_by(store.VisualChange.id.desc()))]


@router.get("/visual-changes/{vid}/image")
def image_route(vid: int, which: Literal["before", "after", "diff"] = "diff", s: Session = Depends(db),
                ctx: Ctx = Depends(ctx_of)):
    v = get_or_404(s, store.VisualChange, vid)
    path = v.diff_path if which == "diff" else get_or_404(
        s, store.Snapshot, v.old_snapshot_id if which == "before" else v.new_snapshot_id).screenshot_path
    p = Path(path or "")
    root = ctx.screenshot_dir.resolve()
    if not path or not p.is_file() or root not in p.resolve().parents:
        raise HTTPException(404, "image not available")
    return FileResponse(p, media_type="image/png")
