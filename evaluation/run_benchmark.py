"""Blind held-out benchmark for ground-truth sign-off: 3 independent runs, mean + min-max.

  backend\\.venv\\Scripts\\python -m evaluation.run_benchmark --provider fake     # smoke (never for the paper)
  backend\\.venv\\Scripts\\python -m evaluation.run_benchmark --provider gemini   # paper numbers

Verifies fixtures/blind/MANIFEST.sha256 first (read-only, no network) and refuses to run on any mismatch.
Metrics per run: extraction P/R/F1, diff classification accuracy (added/removed/modified/reworded), Evidence Gate
citation validity, source-lane coverage. FakeLLM runs write *.smoke.* files with not_for_paper=true.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time

from sqlalchemy import select

from rivalwatch import moves, store
from rivalwatch.change_detector import ChangeDetector
from rivalwatch.config import ROOT, get_settings
from rivalwatch.eval_status import SIGNOFF_DOC, signoff_complete, signoff_status
from rivalwatch.schema import PROMPT_VERSION, SCHEMA_VERSION, Profile

from . import gt
from .eval_tier2 import _build_world, moves_gt
from .evaluate import (
    EVAL_DIR,
    SPLIT_LABELS,
    SPLIT_NOTES,
    aggregate,
    load_tuned,
    make_llm,
    now_iso,
    one_draw,
)
from .fixture_server import FixtureServer
from .freeze import verify

SPLIT = "blind"
RUNS = 3
CLASSES = ("added", "removed", "modified", "reworded")


# ---- metric blocks (one run each) -----------------------------------------------------------------------------------
def diff_classification(entries: list[dict], e2e: dict, llm, params: dict) -> dict:
    """Per GT expected change: predicted type = type of the first detected change (any type, incl. Reworded) on the
    same field whose key matches (M6 key rule); no candidate = 'missed'."""
    per = {c: {"n": 0, "correct": 0} for c in CLASSES}
    confusion: dict[str, dict[str, int]] = {}
    for e in entries:
        if not e["before"] or not e["after"] or not e["expected_changes"]:
            continue
        pid = e2e["page_of"][e["id"]]
        b, a = e2e["snaps"][("before", pid)], e2e["snaps"][("after", pid)]
        detected = []
        if b.status == "ok" and a.status == "ok":
            det = ChangeDetector("hybrid", llm.embed, params["reworded_threshold"], params["pair_threshold"])
            detected = [c.to_dict() for c in det.detect(Profile.model_validate(b.profile),
                                                        Profile.model_validate(a.profile))]
        used: set[int] = set()
        for x in e["expected_changes"]:
            truth = x["type"].lower()
            hit = next((i for i, d in enumerate(detected) if i not in used and d["field"] == x["field"]
                        and gt.change_key_match(x["field"], x["key"], d)), None)
            pred = "missed" if hit is None else detected[hit]["change_type"].lower()
            if hit is not None:
                used.add(hit)
            confusion.setdefault(truth, {}).setdefault(pred, 0)
            confusion[truth][pred] += 1
            if truth in per:
                per[truth]["n"] += 1
                per[truth]["correct"] += pred == truth
    for v in per.values():
        v["accuracy"] = gt._r(v["correct"] / v["n"]) if v["n"] else None  # no support -> null, not 0
    n = sum(v["n"] for v in per.values())
    ok = sum(v["correct"] for v in per.values())
    return {"per_class": per, "overall": {"n": n, "correct": ok, "accuracy": gt._r(ok / n) if n else None},
            "confusion": confusion, "rule": "same field + M6 key match; type compared case-insensitively"}


def evidence_gate(llm, params: dict, draw: int) -> dict:
    """Shown moves (LLM proposer + gate) on GT-profile worlds: a citation is valid when its MoveEvidence (kind, ref_id)
    resolves to a real change record or external item built for this world."""
    if not moves_gt(SPLIT)["companies"]:
        return {"available": False}
    llm.draw = draw
    embed = llm.embed if getattr(llm, "provider", "") == "gemini" else None
    sessions, companies, refmap, db = _build_world(SPLIT, embed, params, f"bench-d{draw}")
    total = valid = shown = fully = hidden = 0
    with sessions() as s:
        for cid in companies.values():
            r = moves.detect(s, llm, cid)
            hidden += r["hidden"]
            for mid in r["created"]:
                ev = list(s.scalars(select(store.MoveEvidence).where(store.MoveEvidence.move_id == mid)))
                ok = sum((x.kind, x.ref_id) in refmap for x in ev)
                shown += 1
                total += len(ev)
                valid += ok
                fully += bool(ev) and ok == len(ev)
    return {"available": True, "moves_shown": shown, "hidden_by_gate": hidden, "citations": total,
            "valid_citations": valid, "citation_validity": gt._r(valid / total) if total else None,
            "moves_fully_cited": fully, "full_citation_rate": gt._r(fully / shown) if shown else None,
            "eval_db": str(db.relative_to(ROOT))}


def lane_coverage(entries: list[dict], collection: dict) -> dict:
    """Per page kind (lane): fetches whose status matched GT / fetches attempted."""
    kind = {e["id"]: e["kind"] for e in entries}
    lanes: dict[str, dict] = {}
    for row in collection["detail"]:
        lane = lanes.setdefault(kind[row["page"]], {"attempted": 0, "status_correct": 0})
        lane["attempted"] += 1
        lane["status_correct"] += row["expected"] == row["actual"]
    for v in lanes.values():
        v["coverage"] = gt._r(v["status_correct"] / v["attempted"])
    return {"lanes": lanes, "lanes_present": len(lanes),
            "lanes_covered": sum(v["status_correct"] > 0 for v in lanes.values())}


# ---- report ---------------------------------------------------------------------------------------------------------
def _cell(x) -> str:
    return "—" if x is None else f"{x:.3f}" if isinstance(x, float) and not float(x).is_integer() else f"{x:g}"


def _row(agg: dict, label: str, path: str) -> str:
    x = agg.get(path)
    if x is None:
        return f"| {label} | — | — | " + " | ".join("—" for _ in range(RUNS)) + " |"
    return (f"| {label} | {_cell(x['mean'])} | {_cell(x['min'])}–{_cell(x['max'])} | "
            + " | ".join(_cell(v) for v in x["values"]) + " |")


def markdown(r: dict) -> str:
    a = r["aggregate"]
    L = ["# RivalWatch — Blind held-out benchmark", ""]
    if r["not_for_paper"]:
        L += ["> **SMOKE RUN — NOT FOR THE PAPER.** FakeLLM (ground-truth oracle) numbers never count.", ""]
    signoff = signoff_status(EVAL_DIR)
    if not signoff_complete(signoff):
        L += [f"> **Status: not yet quotable in the paper.** `for_paper` below only means the numbers came from a real "
              f"model run rather than a smoke test; it does not mean ground truth is signed off. Sign-off: "
              f"{signoff['reviewers']} of {signoff['reviewers_total']} reviewers, {signoff['rows']} of "
              f"{signoff['rows_total']} per-page rows reviewed (`{SIGNOFF_DOC}`).", ""]
    L += [(f"Generated **{r['generated_at']}** · provider **{r['provider']}** · model `{r['model_id']}` · embeddings "
          f"`{r['embed_model_id']}` · prompt/schema `{r['prompt_version']}/{r['schema_version']}` · **{r['runs']} "
          f"independent runs** · for_paper **{not r['not_for_paper']}**"),
          f"Split: **{r['split_label']}** ({r['fixture_pages']} pages). Manifest verified at {r['freeze_verified_at']}.",
          f"> {r['split_note']}", "",
          f"| Metric | Mean | Min–Max | {' | '.join(f'Run {i + 1}' for i in range(r['runs']))} |",
          "|---|---|---|" + "---|" * r["runs"]]
    for k in ("precision", "recall", "f1"):
        L.append(_row(a, f"Extraction micro {k}", f"extraction.micro.{k}"))
    L.append(_row(a, "Diff classification accuracy (overall)", "diff_classification.overall.accuracy"))
    for c in CLASSES:
        n = a.get(f"diff_classification.per_class.{c}.n")
        L.append(_row(a, f"Diff accuracy — {c} (n={_cell(n['max']) if n else 0})",
                      f"diff_classification.per_class.{c}.accuracy"))
    L += [_row(a, "Evidence Gate citation validity", "evidence_gate.citation_validity"),
          _row(a, "Evidence Gate moves fully cited", "evidence_gate.full_citation_rate"),
          _row(a, "Evidence Gate proposals hidden", "evidence_gate.hidden_by_gate")]
    lanes = sorted({k for p in r["per_run"] for k in p["source_lane_coverage"]["lanes"]})
    for lane in lanes:
        L.append(_row(a, f"Lane coverage — {lane}", f"source_lane_coverage.lanes.{lane}.coverage"))
    L.append(_row(a, "Lanes with ≥1 correct fetch", "source_lane_coverage.lanes_covered"))
    L += ["", ("Diff accuracy: type of the matched detected change (same field + M6 key) vs GT type; classes with no GT "
          "support show —. Citation validity: MoveEvidence rows resolving to a real change/external record."), "",
          "## Ground-truth sign-off", "",
          f"{signoff['reviewers']} of {signoff['reviewers_total']} reviewers have signed. Sign-off is recorded only in "
          f"`{SIGNOFF_DOC}`; this file does not record it.", ""]
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", choices=["auto", "gemini", "fake"], default="auto")
    ap.add_argument("--model", help="extraction model id (default: MODEL_ID from .env)")
    ap.add_argument("--embed-model", help="embedding model id (default: EMBED_MODEL_ID from .env)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if probs := verify():  # read-only hash check, zero network calls
        sys.exit("blind set does not match MANIFEST.sha256 - refusing to run:\n  " + "\n  ".join(probs))
    verified_at = now_iso()
    print("blind set intact")

    update = {"timeout": 5.0, "request_delay": 0.1, "tuned_params_path": None}
    if args.model:
        update["model_id"] = args.model
    if args.embed_model:
        update["embed_model_id"] = args.embed_model
    settings = get_settings().model_copy(update=update)
    llm = make_llm(args.provider, settings)
    for_paper = llm.provider == "gemini"
    print(f"provider={llm.provider} model={llm.model_id} runs={RUNS} for_paper={for_paper}")
    tuned = load_tuned()
    params = {k: tuned[k] for k in ("reworded_threshold", "pair_threshold", "weights")}
    entries = gt.load(SPLIT)
    t0 = time.monotonic()

    per_run = []
    with FixtureServer(slow_seconds=8.0, base_port=8201) as server:
        for d in range(RUNS):
            res, _, e2e = one_draw(entries, server, settings, llm, params, d)
            per_run.append({
                "run": d,
                "extraction": {k: res["end_to_end"]["extraction"][k] for k in ("micro", "per_field")},
                "diff_classification": diff_classification(entries, e2e, llm, params),
                "source_lane_coverage": lane_coverage(entries, res["end_to_end"]["collection"]),
            })
            print(f"run {d + 1}/{RUNS} done")
    for d, p in enumerate(per_run):  # outside the fixture server: GT-profile worlds + recorded connectors only
        p["evidence_gate"] = evidence_gate(llm, params, d)

    report = {
        "generated_at": now_iso(), "freeze_verified": True, "freeze_verified_at": verified_at,
        "provider": llm.provider, "model_id": llm.model_id, "embed_model_id": llm.embed_model_id,
        "prompt_version": PROMPT_VERSION, "schema_version": SCHEMA_VERSION,
        "sampling": {**llm.sampling(), "draw": list(range(RUNS))}, "runs": RUNS, "not_for_paper": not for_paper,
        "split": SPLIT, "split_label": SPLIT_LABELS[SPLIT], "split_note": SPLIT_NOTES[SPLIT],
        "fixture_pages": len(entries), "params": tuned, "llm_stats": llm.stats,
        "wall_time_s": round(time.monotonic() - t0, 1),
        "per_run": per_run, "aggregate": aggregate(per_run),
    }
    stem = "" if for_paper else ".smoke"
    jpath, mpath = EVAL_DIR / f"benchmark{stem}.json", EVAL_DIR / f"BENCHMARK{stem}.md"
    try:
        jpath.write_text(json.dumps(report, indent=2, default=str), "utf-8")
        mpath.write_text(markdown(report) + "\n", "utf-8")
    except OSError as exc:
        sys.exit(f"failed to write benchmark report: {exc}")
    print(f"wrote evaluation/{jpath.name} and evaluation/{mpath.name}")


if __name__ == "__main__":
    main()
