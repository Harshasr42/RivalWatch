"""Entity resolution + reliability + dedupe on recorded (mock) connector responses with hand-written ground truth.
Deterministic (no LLM): rules ER-a..f and DD-1..3 in rivalwatch/external/. Matching rules ER1 / DD1 in the GT files.

  python -m evaluation.eval_connectors --split tuning   # inspect / tune
  (the blind split is only run from evaluate.py --split blind)
"""
from __future__ import annotations

import argparse
import itertools
import json
from pathlib import Path

from rivalwatch.external.base import CompanyCtx, MockHttp
from rivalwatch.external.connectors import ALL
from rivalwatch.external.dedupe import Story, cluster
from rivalwatch.external.entity_resolution import resolve
from rivalwatch.external.reliability import score
from rivalwatch.external.signals import event_type

from . import gt

FIX = Path(__file__).parent / "fixtures"
DIRS = {"tuning": FIX / "tuning" / "connectors", "heldout": FIX / "heldout" / "connectors",
        "blind": FIX / "blind" / "connectors"}


def _gt_id(item, gt_items: list[dict]) -> dict | None:
    keys = {item.url, item.native_id or ""}
    return next((g for g in gt_items if g["source"] == item.source and g["url"] in keys), None)


def run_split(split: str) -> dict:
    root = DIRS[split]
    gfile = root / "connectors_gt.json"
    if not gfile.exists():
        return {"available": False}
    G = json.loads(gfile.read_text("utf-8"))["companies"]
    rows, unmatched_items = [], []
    er = {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "possible_on_match": 0, "possible_on_no_match": 0}
    dd = {"tp": 0, "fp": 0, "fn": 0}
    events = {"correct": 0, "n": 0}
    for name, g in G.items():
        cc = CompanyCtx(0, g["name"], g["domain"], [], [g["context"]])
        http = MockHttp(root / name)
        items = []
        for con in ALL:
            if not any((root / name).glob(f"{con.name}*")):
                continue  # nothing recorded for this connector
            res = con.fetch(cc, http)
            if hasattr(res, "value"):
                items += res.value
        stories, labels = [], {}
        for i, it in enumerate(items):
            gi = _gt_id(it, g["items"])
            if gi is None:
                if it.kind not in ("repo", "release"):  # repos/releases inherit their org's label
                    unmatched_items.append({"company": name, "source": it.source, "url": it.url})
                continue
            r = resolve(it, cc)
            tier, rel = score(it.source, it.url, it.publisher_url, cc.domain)
            truth = gi["label"] == "match"
            pred = r.status == "matched"
            er["tp" if truth and pred else "fn" if truth else "fp" if pred else "tn"] += 1
            if r.status == "possible":
                er["possible_on_match" if truth else "possible_on_no_match"] += 1
            ev = event_type(it.title, it.summary) if it.kind in ("news", "social") else None
            if gi.get("event") and truth:
                events["n"] += 1
                events["correct"] += ev == gi["event"]
            rows.append({"company": name, "id": gi["id"], "label": gi["label"], "status": r.status, "score": r.score,
                         "reasons": r.reasons, "tier": tier, "reliability": rel, "event": ev,
                         "gt_event": gi.get("event")})
            if it.kind in ("news", "social") and r.status in ("matched", "possible") and truth:
                stories.append(Story(i, it.url, it.title, ev, it.published_at, rel, it.source))
                labels[i] = gi.get("cluster") or f"solo-{gi['id']}"
        groups = cluster(stories, g["name"])
        for a, b in itertools.combinations([s.idx for s in stories], 2):
            same_truth = labels[a] == labels[b]
            same_pred = groups[a][0] == groups[b][0]
            if same_truth and same_pred:
                dd["tp"] += 1
            elif same_pred:
                dd["fp"] += 1
            elif same_truth:
                dd["fn"] += 1
    n = er["tp"] + er["fp"] + er["fn"] + er["tn"]
    return {
        "available": True, "deterministic": True, "items": n,
        "entity_resolution": {**gt.prf(er["tp"], er["fp"], er["fn"]), "tn": er["tn"],
                              "accuracy": round((er["tp"] + er["tn"]) / n, 4) if n else None,
                              "possible_on_match": er["possible_on_match"],
                              "possible_on_no_match": er["possible_on_no_match"],
                              "rule": "ER1: predicted match only when status == matched; 'possible' = abstention"},
        "dedupe_pairwise": {**gt.prf(dd["tp"], dd["fp"], dd["fn"]), "rule": "DD1 pairwise over match-labelled stories"},
        "event_type_accuracy": {**events, "accuracy": round(events["correct"] / events["n"], 4) if events["n"] else None},
        "detail": rows, "ungraded_items": unmatched_items,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["tuning", "heldout"], default="tuning")
    r = run_split(ap.parse_args().split)
    for x in r.get("detail", []):
        print(f"{x['id']:<12} {x['label']:<9} -> {x['status']:<9} {x['score']:.2f} {x['tier']:<12} ev={x['event']}"
              f"/{x['gt_event']}  {'; '.join(x['reasons'])}")
    print({k: v for k, v in r.items() if k not in ("detail",)})
