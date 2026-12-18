"""Tier 2 + external-intelligence evaluation.

Module-level (isolates each component):
  - moves: hand-written GT profiles (before/after) -> change detector -> recorded connector responses through ER/dedupe
    -> move detection, rule engine vs LLM+gate (k draws). Matching rule MV1 (fixtures/*/moves_gt.json): same type and
    at least one overlapping evidence ref. Also move-confidence calibration (ECE/Brier) and significance agreement.
  - connectors: entity-resolution accuracy/P/R, duplicate-story removal (pairwise P/R/F1), event-type accuracy.
End-to-end (called per draw from evaluate.one_draw, on the real pipeline's snapshots):
  - hiring: open-role totals, department counts and trend label from extracted careers pages vs GT.
  - visual: significant visual change per page (screenshot pixel diff) vs GT visual_changed.
"""
from __future__ import annotations

import json
import statistics
import time
from pathlib import Path

from sqlalchemy import select

from rivalwatch import hiring, moves, store
from rivalwatch.change_detector import ChangeDetector, review_routing
from rivalwatch.config import ROOT, get_settings
from rivalwatch.external.base import MockHttp
from rivalwatch.external.service import refresh
from rivalwatch.schema import Profile
from rivalwatch.visual_diff import SIGNIFICANT_PCT, diff_images

from . import gt
from .eval_connectors import DIRS
from .eval_connectors import run_split as connectors_split

FIX = Path(__file__).parent / "fixtures"


def moves_gt(split: str) -> dict:
    if split in ("blind", "blind2"):
        d = json.loads((FIX / split / "moves_gt.json").read_text("utf-8"))
        return {"companies": d["companies"], "must_not_detect": d["must_not_detect"]}
    d = json.loads((FIX / "moves_gt.json").read_text("utf-8"))
    return {"companies": {k: v for k, v in d["companies"].items() if v["split"] == split},
            "must_not_detect": d["must_not_detect"]}


def _build_world(split: str, embed, params: dict, tag: str):
    """GT profiles -> snapshots -> detected changes (hybrid if embeddings) + recorded connectors. Returns maps."""
    db = ROOT / "data" / "eval" / f"tier2-{split}-{tag}-{int(time.time())}.db"
    sessions = store.make_session_factory(f"sqlite:///{db.as_posix()}")
    settings = get_settings().model_copy(update={"tuned_params_path": None})
    G = moves_gt(split)["companies"]
    cgt_file = DIRS[split] / "connectors_gt.json" if split in DIRS else None  # blind2 has no connector fixtures
    cgt = json.loads(cgt_file.read_text("utf-8"))["companies"] if cgt_file and cgt_file.exists() else {}
    refmap: dict[tuple[str, int], str] = {}  # (kind, ref_id) -> GT ref
    companies = {}
    with sessions() as s:
        for site in G:
            g = cgt.get(site, {})
            c = store.Company(name=g.get("name", site.title()), base_url=f"https://{g.get('domain', site + '.example')}",
                              domain=g.get("domain"))
            s.add(c)
            s.flush()
            companies[site] = c.id
            for e in [x for x in gt.load(split) if x["site"] == site and x["before"] and x.get("after")]:
                p = store.Page(company_id=c.id, url=f"https://{g.get('domain', site)}{e['path']}", kind=e["kind"])
                s.add(p)
                s.flush()
                b = store.Snapshot(page_id=p.id, url=p.url, status="ok", profile=gt.gt_to_profile_dict(e["before"]))
                a = store.Snapshot(page_id=p.id, url=p.url, status="ok", profile=gt.gt_to_profile_dict(e["after"]))
                s.add_all([b, a])
                s.flush()
                det = ChangeDetector("hybrid" if embed else "rule", embed, params["reworded_threshold"],
                                     params["pair_threshold"])
                for ch in det.detect(Profile.model_validate(b.profile), Profile.model_validate(a.profile)):
                    status, prio = review_routing(ch.field, ch.change_type)
                    row = store.Change(page_id=p.id, old_snapshot_id=b.id, new_snapshot_id=a.id, review_status=status,
                                       priority=prio, detection_mode=det.mode, **ch.to_dict())
                    s.add(row)
                    s.flush()
                    refmap[("change", row.id)] = f"{e['id']}|{ch.field}|{ch.item_key}"
            if g:
                cc_ctx = None
                refresh(s, c, MockHttp(DIRS[split] / site, settings), cc_ctx)
                for x in s.scalars(select(store.ExternalItem).where(store.ExternalItem.company_id == c.id)):
                    keys = {x.url, (x.raw or {}).get("native_id") or ""}
                    gi = next((i for i in g["items"] if i["source"] == x.source and i["url"] in keys), None)
                    if gi:
                        refmap[("external", x.id)] = gi["id"]
        s.commit()
    return sessions, companies, refmap, db


def _score(sessions, companies, refmap, split: str, move_ids_by_company: dict[str, list[int]]) -> dict:
    G = moves_gt(split)
    tp = fp = fn = 0
    sig_ok = sig_strict = 0
    conf_items = []
    detail = {}
    violations = []
    with sessions() as s:
        for site in companies:
            exp = G["companies"][site]
            preds = []
            for mid in move_ids_by_company.get(site, []):
                m = s.get(store.Move, mid)
                refs = {refmap.get((e.kind, e.ref_id)) for e in
                        s.scalars(select(store.MoveEvidence).where(store.MoveEvidence.move_id == mid))} - {None}
                preds.append((m, refs))
            used = set()
            matched_rows = []
            for e in exp["expected"]:
                hit = next((i for i, (m, refs) in enumerate(preds) if i not in used and m.type == e["type"]
                            and refs & set(e["evidence"])), None)
                if hit is None:
                    fn += 1
                    matched_rows.append({"expected": e["type"], "hit": None})
                    continue
                used.add(hit)
                tp += 1
                m = preds[hit][0]
                sig_ok += m.significance in e["significance_accept"]
                sig_strict += m.significance == e["significance"]
                matched_rows.append({"expected": e["type"], "hit": m.id, "significance": m.significance,
                                     "gt_significance": e["significance"]})
            extra = []
            for i, (m, refs) in enumerate(preds):
                correct = i in used
                conf_items.append((m.confidence or 0.0, correct))
                if correct:
                    continue
                if m.type in exp.get("also_acceptable", []):
                    extra.append({"type": m.type, "counted": False, "reason": "also_acceptable"})
                    continue
                fp += 1
                extra.append({"type": m.type, "counted": True, "evidence": sorted(refs)})
            for t in (t for t in G["must_not_detect"] if t["company"] == site):
                ev = t.get("evidence")
                for m, refs in preds:
                    if t["type"] not in ("*", m.type):
                        continue
                    if ev is None or any(r == x or r.startswith(x + "|") for r in refs for x in ev):
                        violations.append(f"{t['reason']} (predicted {m.type})")
            detail[site] = {"expected": matched_rows, "unmatched_predictions": extra}
    p = gt.prf(tp, fp, fn)
    n = len(conf_items)
    cal = None
    if n:
        bins = []
        for lo in (0.0, 0.2, 0.4, 0.6, 0.8):
            b = [(c, ok) for c, ok in conf_items if lo <= c < lo + 0.2 or (lo == 0.8 and c == 1.0)]
            if b:
                bins.append((len(b), statistics.mean(c for c, _ in b), sum(ok for _, ok in b) / len(b)))
        cal = {"items": n, "ece": round(sum(k / n * abs(mc - acc) for k, mc, acc in bins), 4),
               "brier": round(sum((c - ok) ** 2 for c, ok in conf_items) / n, 4),
               "accuracy": round(sum(ok for _, ok in conf_items) / n, 4)}
    return {**p, "significance_within_accepted": round(sig_ok / tp, 4) if tp else None,
            "significance_exact": round(sig_strict / tp, 4) if tp else None,
            "must_not_detect_violations": len(violations), "violations": violations,
            "calibration": cal, "detail": detail}


def run(split: str, llm, draws: int) -> dict:
    if not moves_gt(split)["companies"]:
        return {}
    from .evaluate import load_tuned

    params = load_tuned()
    out: dict = {"connectors": connectors_split(split) if split in DIRS else {"available": False}}
    embed = llm.embed if llm and getattr(llm, "provider", "") == "gemini" else None
    # rule engine (no LLM for moves; detector still uses embeddings when available) - deterministic given changes
    sessions, companies, refmap, db = _build_world(split, embed, params, "rules")
    ids = {}
    with sessions() as s:
        for site, cid in companies.items():
            ids[site] = moves.detect(s, None, cid)["created"]
    out["moves_rules"] = {**_score(sessions, companies, refmap, split, ids), "eval_db": str(db.relative_to(ROOT))}
    if llm is not None:
        per = []
        for d in range(draws):
            llm.draw = d
            sessions, companies, refmap, db = _build_world(split, embed, params, f"llm-d{d}")
            ids, hidden = {}, 0
            with sessions() as s:
                for site, cid in companies.items():
                    r = moves.detect(s, llm, cid)
                    ids[site] = r["created"]
                    hidden += r["hidden"]
            sc = _score(sessions, companies, refmap, split, ids)
            sc["hidden_by_gate"] = hidden
            sc["eval_db"] = str(db.relative_to(ROOT))
            per.append(sc)
        from .evaluate import aggregate

        out["moves_llm_gate"] = {"per_draw": per, "aggregate": aggregate(per), "provider": llm.provider,
                                 "depends_on_llm": True}
    ag = (out.get("moves_llm_gate") or {}).get("aggregate", {})
    f1 = ag.get("f1")
    out["headline"] = (f"moves rules F1 {out['moves_rules']['f1']}; LLM+gate F1 "
                       f"{f1['mean'] if f1 else '-'} ({f1['min'] if f1 else '-'}-{f1['max'] if f1 else '-'}); "
                       f"ER acc {out['connectors'].get('entity_resolution', {}).get('accuracy')}; "
                       f"dedupe F1 {out['connectors'].get('dedupe_pairwise', {}).get('f1')}")
    return out


# ---- end-to-end pieces called from evaluate.one_draw ----------------------------------------------------------------
def hiring_metrics(entries, e2e) -> dict:
    rows, tot_ok, dept_ok, n, trend_ok, tn = [], 0, 0, 0, 0, 0
    for e in entries:
        if e["kind"] != "careers" or not e["before"]:
            continue
        pid = e2e["page_of"][e["id"]]
        sides = {}
        for run, side in (("before", "before"), ("after", "after")):
            snap = e2e["snaps"][(run, pid)]
            truth = (e.get(side) or e["before"])["open_roles"]
            got = (snap.profile or {}).get("open_roles", []) if snap.status in ("ok", "unchanged") else None
            g, p = hiring.summarize(truth), hiring.summarize(got or [])
            norm = lambda d: {k.lower(): v for k, v in d.items()}  # noqa: E731
            ok_t, ok_d = got is not None and g["total"] == p["total"], got is not None and norm(
                g["by_department"]) == norm(p["by_department"])
            n += 1
            tot_ok += ok_t
            dept_ok += ok_d
            sides[side] = (g, p)
            rows.append({"page": e["id"], "side": side, "gt_total": g["total"], "total": p["total"],
                         "gt_departments": g["by_department"], "departments": p["by_department"]})
        tn += 1
        trend_ok += hiring.trend(*[sides[x][0] for x in ("before", "after")])["label"] == \
            hiring.trend(*[sides[x][1] for x in ("before", "after")])["label"]
    return {"careers_snapshots": n, "total_correct": tot_ok, "departments_exact": dept_ok,
            "total_accuracy": round(tot_ok / n, 4) if n else None,
            "department_accuracy": round(dept_ok / n, 4) if n else None,
            "trend_label_correct": trend_ok, "pages": tn, "detail": rows, "depends_on_llm": True}


def visual_truth(e: dict) -> bool | None:
    if "visual_changed" in e:
        return e["visual_changed"]
    if not e["before"] or not e.get("after"):
        return None
    if "visual-only" in e["variant"]:
        return True
    if e["expected_status"]["after"] == "unchanged":
        return False
    return True  # seeded text changes are visible


def visual_metrics(entries, e2e) -> dict:
    from PIL import Image

    tp = fp = fn = tn = 0
    rows = []
    for e in entries:
        truth = visual_truth(e)
        if truth is None:
            continue
        pid = e2e["page_of"][e["id"]]
        a, b = e2e["snaps"][("before", pid)], e2e["snaps"][("after", pid)]
        if not (a.screenshot_path and b.screenshot_path):
            continue
        with Image.open(a.screenshot_path) as ia, Image.open(b.screenshot_path) as ib:
            d = diff_images(ia.convert("RGB"), ib.convert("RGB"))
        pred = bool(d.changed_pct >= SIGNIFICANT_PCT)
        tp, fp, fn, tn = tp + (pred and truth), fp + (pred and not truth), fn + (truth and not pred), \
            tn + (not pred and not truth)
        rows.append({"page": e["id"], "truth": truth, "changed_pct": d.changed_pct, "regions": len(d.regions)})
    return {**gt.prf(tp, fp, fn), "tn": tn, "threshold_pct": SIGNIFICANT_PCT, "detail": rows, "deterministic": True,
            "note": "per page: significant pixel change between the before and after screenshots"}
