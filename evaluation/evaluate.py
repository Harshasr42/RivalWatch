"""RivalWatch evaluation harness.

  python -m evaluation.evaluate --tune      # tune thresholds + confidence weights on the TUNING split only
  python -m evaluation.evaluate             # report every metric on the HELD-OUT split with the tuned params
  python -m evaluation.evaluate --provider fake   # smoke run with the ground-truth oracle (never for the paper)
  python -m evaluation.evaluate --split blind2 --extraction p5   # s4/p5 pricing terms -> results.blind2.p5.json
  python -m evaluation.evaluate --model gemini-3.8-flash --embed-model gemini-embedding-2   # re-run on another model
     (add --tune first if thresholds should be re-tuned for that model; caches are keyed per model id)

Honesty rules: results.json is only written by a real-Gemini run; fake runs go to results.smoke.json with
not_for_paper=true. Module-level (deterministic) and end-to-end blocks are reported separately.
"""
from __future__ import annotations

import argparse
import itertools
import json
import platform
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from rivalwatch import store
from rivalwatch.change_detector import MEANINGFUL, ChangeDetector, review_routing
from rivalwatch.cleaner import clean
from rivalwatch.confidence import DEFAULT_WEIGHTS, score
from rivalwatch.config import ROOT, get_settings
from rivalwatch.discovery import discover
from rivalwatch.errors import Err
from rivalwatch.extractor import PROMPTS
from rivalwatch.llm_client import FakeLLM, GeminiClient
from rivalwatch.pipeline import Pipeline
from rivalwatch.schema import PROMPT_VERSION, Profile, ProfileS4
from rivalwatch.validator import validate

from . import gt
from .eval_tier2 import hiring_metrics, visual_metrics
from .fixture_server import FIXTURES, SITES, FixtureServer

EVAL_DIR = Path(__file__).parent
SPLIT_LABELS = {
    "tuning": "tuning set",
    "heldout": "development set (not blind)",
    "blind": "blind held-out set",
    "blind2": "blind set 2 (s4 pricing terms)",
    "tuning_s4": "s4 tuning set",
}
SPLIT_NOTES = {
    "heldout": ("Detector design decisions (roles never paired; strategic fields never auto-hidden; tuned params loaded "
                "at startup) were made on 2026-11-30 AFTER inspecting results on this set, so it is no longer blind. "
                "Paper numbers come only from the blind held-out set."),
    "blind": ("Authored and frozen (fixtures/blind/MANIFEST.sha256, verified before this run) on 2026-12-01 before any "
              "Sprint 2 tuning; never used for tuning or design decisions. Caveat: written by the same team/agent that "
              "built the system, so it is blind to tuning, not independent of the authors."),
    "blind2": ("Authored and frozen (fixtures/blind2/MANIFEST.sha256, verified before this run) on 2026-12-18 before any "
               "s4/p5 code; p5 was iterated on tuning_s4 only. Ground truth checked programmatically "
               "(backend/tests/test_ground_truth_s4.py: every value stated on the page, changes follow from the GT). "
               "Caveat: the same agent wrote this set, the s4 attribute definitions and the code."),
}
MODEL_NOTE = ("Extraction used gemini-3.5-flash-lite and embeddings gemini-embedding-2: gemini-2.5-flash is retired for "
              "new keys (404), and every full flash model (3.5-3.8) returned 503 'high demand' on 2026-11-30; "
              "gemini-3.8-flash was probed again on 2026-12-01 and still returned 503. Re-run on another model with: "
              "backend/.venv/Scripts/python -m evaluation.evaluate --model <id> --embed-model <id>")
TUNED = EVAL_DIR / "tuned_params.json"
FIELDS = ["value_proposition", "target_market", "features", "pricing_tiers", "pricing_tiers.included", "open_roles"]
EXPECTED_DISCOVERY = {
    "ledgerly": {"home": "/", "pricing": "/pricing", "features": "/features", "changelog": "/changelog",
                 "careers": "/careers"},
    "stackpulse": {"home": "/", "pricing": "/pricing", "features": "/product/features", "changelog": "/changelog",
                   "careers": "/jobs"},
    "quillbase": {"home": "/", "pricing": "/pricing", "features": "/features", "changelog": "/releases",
                  "careers": "/careers"},
    "tallyforge": {"home": "/", "pricing": "/pricing", "features": "/platform", "changelog": "/updates",
                   "careers": "/careers"},
    "brightdock": {"home": "/", "pricing": "/plans", "features": "/features", "changelog": "/changelog",
                   "careers": "/join-us"},
}


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# =============================================================================================
# Module-level, deterministic (no LLM)
# =============================================================================================
def validator_suite() -> dict:
    text = clean((FIXTURES / "tuning/ledgerly/before/pricing.html").read_text("utf-8")).text
    tier = {"name": "Pro", "price": 29, "currency": "USD", "period": "month", "included": ["Email support"],
            "evidence": "Pro"}
    good = {"pricing_tiers": [tier]}
    malformed = {
        "invalid JSON": "{pricing_tiers: [}",
        "truncated JSON": json.dumps(good)[:-5],
        "top-level array": json.dumps([good]),
        "price is a word": json.dumps({"pricing_tiers": [{**tier, "price": "twenty-nine"}]}),
        "negative price": json.dumps({"pricing_tiers": [{**tier, "price": -29}]}),
        "currency not ISO": json.dumps({"pricing_tiers": [{**tier, "currency": "dollars"}]}),
        "missing evidence key": json.dumps({"features": [{"value": "SSO"}]}),
        "empty evidence": json.dumps({"features": [{"value": "SSO", "evidence": ""}]}),
        "features as string": json.dumps({"features": "SSO, audit trail"}),
        "self_confidence > 1": json.dumps({"features": [{"value": "SSO", "evidence": "SSO", "self_confidence": 7}]}),
        "hallucinated evidence": json.dumps({"features": [
            {"value": "AI forecasting", "evidence": "Forecast cash flow with AI"},
            {"value": "Payroll", "evidence": "Run payroll in 120 countries"}]}),
        "R5a plan items copied into features": json.dumps({
            "pricing_tiers": [{**tier, "included": ["Unlimited bank accounts", "Email support"]}],
            "features": [{"value": "Unlimited bank accounts", "evidence": "Unlimited bank accounts"},
                         {"value": "Email support", "evidence": "Email support"}]}),
        "R5b evidence reused across fields": json.dumps({
            "value_proposition": {"value": "Unlimited accounts", "evidence": "Unlimited bank accounts"},
            "features": [{"value": "Unlimited bank accounts", "evidence": "Unlimited bank accounts"}]}),
    }
    valid = {
        "correct profile": json.dumps(good),
        "empty profile (all absent)": "{}",
        "slightly paraphrased excerpt": json.dumps({"features": [
            {"value": "Unlimited bank accounts", "evidence": "Unlimited bank accounts"},
            {"value": "Email support", "evidence": "Support by email"}]}),
    }
    rej = {k: validate(v, text) for k, v in malformed.items()}
    acc = {k: validate(v, text) for k, v in valid.items()}
    return {
        "malformed_cases": len(malformed),
        "malformed_rejected": sum(isinstance(r, Err) for r in rej.values()),
        "valid_cases": len(valid),
        "valid_falsely_rejected": sum(isinstance(r, Err) for r in acc.values()),
        "detail": {**{k: (r.kind if isinstance(r, Err) else "ACCEPTED") for k, r in rej.items()},
                   **{f"[valid] {k}": (r.kind if isinstance(r, Err) else "accepted") for k, r in acc.items()}},
    }


def hash_stability(split: str | None = None) -> dict:
    """Static HTML only: pages whose after-text must equal before-text vs pages with seeded text changes."""
    rows = []
    for e in gt.load(split):
        if e["before"] is None or e.get("js_rendered"):
            continue
        root = FIXTURES / e["split"] / e["site"]
        rel = SITES[e["site"]]["routes"][e["path"]]
        b, a = root / "before" / rel, root / "after" / rel
        a = a if a.exists() else b
        same = clean(b.read_text("utf-8")).content_hash == clean(a.read_text("utf-8")).content_hash
        expect_same = e["expected_status"]["after"] == "unchanged"
        rows.append({"page": e["id"], "variant": e["variant"], "expected_same_hash": expect_same,
                     "same_hash": same, "correct": same == expect_same})
    return {"pages": len(rows), "correct": sum(r["correct"] for r in rows), "detail": rows}


def discovery_eval(server: FixtureServer, settings, split: str | None = None) -> dict:
    tp = fp = fn = 0
    detail = {}
    for site, exp in EXPECTED_DISCOVERY.items():
        if split and SITES[site]["split"] != split:
            continue
        res = discover(server.origins[site], settings)
        found = {} if isinstance(res, Err) else {d.kind: d.url.removeprefix(server.origins[site]) or "/"
                                                 for d in res.value}
        hit = {k for k, v in exp.items() if found.get(k) == v}
        tp += len(hit)
        fn += len(exp) - len(hit)
        fp += len([k for k in found if k not in hit])
        detail[site] = {"found": found, "expected": exp}
    return {**gt.prf(tp, fp, fn), "detail": detail}


# =============================================================================================
# Change detection on ground-truth profiles (module-level; semantic layer uses the embedding model)
# =============================================================================================
def detect_on_gt(entries: list[dict], mode: str, embed, rt: float, pt: float) -> dict:
    tp = fp = fn = 0
    per_page = {}
    for e in entries:
        if not e["before"] or not e["after"] or e["expected_status"]["after"] == "unchanged":
            continue
        det = ChangeDetector(mode, embed, rt, pt)
        changes = [c.to_dict() for c in det.detect(Profile.model_validate(gt.gt_to_profile_dict(e["before"])),
                                                    Profile.model_validate(gt.gt_to_profile_dict(e["after"])))]
        meaningful = [c for c in changes if c["change_type"] in MEANINGFUL]
        s = gt.score_changes(e["expected_changes"], meaningful)
        tp, fp, fn = tp + s["tp"], fp + s["fp"], fn + s["fn"]
        per_page[e["id"]] = {"tp": s["tp"], "fn": s["fn"], "fp": s["fp"], "missed": s["missed"],
                             "false_alarms": s["false_alarms"],
                             "reworded": [{"key": c["item_key"], "similarity": c["similarity"]} for c in changes
                                          if c["change_type"] == "Reworded"],
                             "semantic_error": det.semantic_error}
    return {**gt.prf(tp, fp, fn), "per_page": per_page}


def tune_thresholds(entries, embed) -> dict:
    grid = []
    for rt in [round(0.80 + 0.02 * i, 2) for i in range(9)]:
        for pt in [round(0.50 + 0.05 * i, 2) for i in range(7)]:
            if pt >= rt:
                continue
            r = detect_on_gt(entries, "hybrid", embed, rt, pt)
            grid.append({"reworded_threshold": rt, "pair_threshold": pt, "f1": r["f1"] or 0.0,
                         "tp": r["tp"], "fp": r["fp"], "fn": r["fn"]})
    best = max(grid, key=lambda g: (g["f1"], -abs(g["reworded_threshold"] - 0.88), -abs(g["pair_threshold"] - 0.70)))
    return {"chosen": best, "grid_size": len(grid), "objective": "max hybrid change-detection F1 on tuning split; "
            "ties -> closest to defaults (0.88 / 0.70)", "grid": grid}


# =============================================================================================
# End-to-end: fixture server -> real pipeline (collector, cleaner, hash, extractor, validator, detector)
# =============================================================================================
def run_end_to_end(entries: list[dict], server: FixtureServer, settings, llm, params: dict, tag: str = "") -> dict:
    db = ROOT / "data" / "eval" / f"eval-{int(time.time())}{'-' + tag if tag else ''}.db"
    sessions = store.make_session_factory(f"sqlite:///{db.as_posix()}")
    pipe = Pipeline(settings, sessions, llm)
    run_params = pipe.params(mode="hybrid", reworded_threshold=params["reworded_threshold"],
                             pair_threshold=params["pair_threshold"], confidence_weights=params["weights"])
    page_of: dict[str, int] = {}
    with sessions() as s:
        for site in sorted({e["site"] for e in entries}):
            c = store.Company(name=site.title(), base_url=server.origins[site])
            s.add(c)
            s.flush()
            for e in [x for x in entries if x["site"] == site]:
                p = store.Page(company_id=c.id, url=server.url(site, e["path"]), kind=e["kind"], tracked=True)
                s.add(p)
                s.flush()
                page_of[e["id"]] = p.id
        s.commit()
    all_ids = list(page_of.values())
    runs = {}
    for label, version in (("before", "before"), ("after", "after"), ("after_repeat", "after")):
        server.version = version
        rid = pipe.create_run(None, "eval")
        t0 = time.monotonic()
        stats = pipe.execute(rid, all_ids, run_params)
        runs[label] = {"run_id": rid, "wall_s": round(time.monotonic() - t0, 2), "stats": stats}
    with sessions() as s:
        snaps = {(r, pid): s.scalars(select(store.Snapshot).where(store.Snapshot.run_id == runs[r]["run_id"],
                                                                 store.Snapshot.page_id == pid)).one()
                 for r in runs for pid in all_ids}
    return {"db": str(db.relative_to(ROOT)), "runs": runs, "snaps": snaps, "page_of": page_of, "pipe": pipe}


def collection_metrics(entries, e2e) -> dict:
    rows, correct = [], 0
    attempted = rendered = js_ok = js_n = 0
    for e in entries:
        pid = e2e["page_of"][e["id"]]
        for run, side in (("before", "before"), ("after", "after")):
            snap = e2e["snaps"][(run, pid)]
            exp = e["expected_status"][side]
            ok = snap.status == exp
            correct += ok
            attempted += 1
            rendered += snap.status not in ("collection_failure", "robots_blocked")
            if e.get("js_rendered") and e[side]:
                js_n += 1
                needle = (e[side]["features"] or [""])[0].lower()
                js_ok += bool(snap.text and needle and needle in snap.text.lower())
            rows.append({"page": e["id"], "run": run, "expected": exp, "actual": snap.status, "reason": snap.reason})
    return {"page_fetches_attempted": attempted, "rendered": rendered, "status_correct": correct,
            "js_pages_rendered_with_content": js_ok, "js_pages": js_n, "detail": rows}


def extraction_metrics(entries, e2e) -> tuple[dict, list[dict]]:
    tot = {f: {"tp": 0, "fp": 0, "fn": 0} for f in FIELDS}
    tiers = {"matched": 0, "price_correct": 0, "period_correct": 0, "currency_correct": 0, "currency_n": 0}
    items = []  # for calibration: components + correct label
    rejections = attempts = extracted = 0
    terms = {a: {"tp": 0, "fp": 0, "fn": 0} for a in gt.TERMS}
    halluc = gt_null = traps = trap_hits = 0
    rejected_by: dict[str, int] = {}
    for e in entries:
        pid = e2e["page_of"][e["id"]]
        for run, side in (("before", "before"), ("after", "after")):
            snap = e2e["snaps"][(run, pid)]
            if snap.status in ("ok", "extraction_failure"):
                rejections += len(snap.rejections or [])
                attempts += snap.attempts or 0
                for r in snap.rejections or []:
                    rejected_by[r.split(":", 1)[0]] = rejected_by.get(r.split(":", 1)[0], 0) + 1
            if snap.status != "ok" or not e[side]:
                if e[side] and snap.status == "extraction_failure":  # all GT items count as missed
                    s = gt.score_extraction(e[side], {})
                    for f in FIELDS:
                        tot[f]["fn"] += s[f]["fn"]
                continue
            extracted += 1
            n, h = gt.injection_hits(e, side, snap.profile)
            traps, trap_hits = traps + n, trap_hits + h
            if snap.schema_version == "s4" and any("s4" in t for t in e[side]["pricing_tiers"]):
                st = gt.score_terms(e[side], snap.profile)
                for a in gt.TERMS:
                    for k in ("tp", "fp", "fn"):
                        terms[a][k] += st["per_attr"][a][k]
                halluc, gt_null = halluc + st["hallucinated"], gt_null + st["gt_null_slots"]
            s = gt.score_extraction(e[side], snap.profile)
            for f in FIELDS:
                for k in ("tp", "fp", "fn"):
                    tot[f][k] += s[f][k]
            for k in tiers:
                tiers[k] += s["_tier_values"][k]
            conf = {(c["field"], c["key"]): c for c in (snap.confidence or [])}
            for field, key, correct in s["_labels"]:
                c = conf.get((field, key))
                if c:
                    items.append({"page": e["id"], "field": field, "key": key, "correct": correct,
                                  "components": c["components"]})
    per_field = {f: gt.prf(**tot[f]) for f in FIELDS}
    micro = gt.prf(*(sum(tot[f][k] for f in FIELDS) for k in ("tp", "fp", "fn")))
    m = tiers["matched"] or 1
    return ({"pages_extracted": extracted, "per_field": per_field, "micro": micro,
             "tier_values": {**tiers, "price_accuracy": round(tiers["price_correct"] / m, 4),
                             "period_accuracy": round(tiers["period_correct"] / m, 4),
                             "currency_accuracy": round(tiers["currency_correct"] / (tiers["currency_n"] or 1), 4)},
             "validator_rejections_of_model_outputs": rejections, "validator_rejections_by_rule": rejected_by,
             "model_attempts": attempts,
             "injection": {"traps": traps, "fell_for": trap_hits},
             **({"s4_terms": {"per_attr": {a: gt.prf(**terms[a]) for a in gt.TERMS},
                              "micro": gt.prf(*(sum(terms[a][k] for a in gt.TERMS) for k in ("tp", "fp", "fn"))),
                              "hallucinated_terms": halluc, "gt_null_term_slots": gt_null,
                              "hallucinated_term_rate": gt._r(halluc / gt_null) if gt_null else None}}
                if gt_null or any(v["tp"] + v["fn"] for v in terms.values()) else {})}, items)


def e2e_detection(entries, e2e, llm, params) -> dict:
    out = {}
    for mode in ("rule", "hybrid"):
        tp = fp = fn = 0
        low_total = low_rescued = 0
        per_page, per_cat = {}, {}
        tc = {"tp": 0, "fp": 0, "fn": 0, "tier_moves_expected": 0, "tier_moves_annotated": 0}
        for e in entries:
            if not e["before"] or not e["after"]:
                continue
            pid = e2e["page_of"][e["id"]]
            b, a = e2e["snaps"][("before", pid)], e2e["snaps"][("after", pid)]
            meaningful, low = [], []
            if a.status == "ok" and b.status == "ok":
                det = ChangeDetector(mode, llm.embed if mode == "hybrid" else None,
                                     params["reworded_threshold"], params["pair_threshold"])
                for c in det.detect(ProfileS4.model_validate(b.profile), ProfileS4.model_validate(a.profile)):
                    if c.change_type in MEANINGFUL:
                        meaningful.append(c.to_dict())
                    elif review_routing(c.field, c.change_type) == ("pending", "low"):
                        low.append(c.to_dict())
            terms = [m for m in meaningful if m["field"] == "pricing_tiers.terms"]  # s4: scored on their own, so the
            meaningful = [m for m in meaningful if m["field"] != "pricing_tiers.terms"]  # s3 metrics stay comparable
            for k, v in gt.score_term_changes(e, meaningful + terms).items():
                tc[k] += v
            s = gt.score_changes(e["expected_changes"], meaningful)
            for x in e["expected_changes"]:
                cat = per_cat.setdefault(f'{x["field"]}:{x["type"]}', {"expected": 0, "detected": 0})
                cat["expected"] += 1
                cat["detected"] += x not in s["missed"]
            # A missed expected change that still reached the review queue at low priority (as Reworded)
            surfaced = [m for m in s["missed"] if any(d["field"] == m["field"] for d in low)]
            low_total += len(low)
            low_rescued += len(surfaced)
            tp, fp, fn = tp + s["tp"], fp + s["fp"], fn + s["fn"]
            per_page[e["id"]] = {"statuses": [b.status, a.status], "tp": s["tp"], "fn": s["fn"], "fp": s["fp"],
                                 "missed": s["missed"], "false_alarms": s["false_alarms"]}
        out[mode] = {**gt.prf(tp, fp, fn), "per_page": per_page, "per_category": per_cat,
                     **({"s4_term_changes": {**gt.prf(tc["tp"], tc["fp"], tc["fn"]),
                                             "tier_moves_expected": tc["tier_moves_expected"],
                                             "tier_moves_annotated": tc["tier_moves_annotated"]}}
                        if tc["tp"] + tc["fp"] + tc["fn"] + tc["tier_moves_expected"] else {}),
                     "low_priority_review_items": low_total,
                     "missed_but_in_low_priority_queue": low_rescued,
                     "recall_including_low_priority_queue": gt._r((tp + low_rescued) / (tp + fn)) if tp + fn else None}
    return out


def calibration(items: list[dict], weights: dict, low: float) -> dict:
    if not items:
        return {"items": 0}
    scored = [(score(i["components"], weights), i["correct"]) for i in items]
    bins = []
    for lo in (0.0, 0.2, 0.4, 0.6, 0.8):
        hi = lo + 0.2
        b = [(s, c) for s, c in scored if lo <= s < hi or (hi >= 1.0 and s == 1.0)]
        if b:
            bins.append({"range": f"{lo:.1f}-{hi:.1f}", "n": len(b), "mean_conf": round(statistics.mean(s for s, _ in b), 4),
                         "accuracy": round(sum(c for _, c in b) / len(b), 4)})
    n = len(scored)
    ece = sum(x["n"] / n * abs(x["mean_conf"] - x["accuracy"]) for x in bins)
    brier = sum((s - c) ** 2 for s, c in scored) / n
    flagged = [c for s, c in scored if s < low]
    return {"items": n, "accuracy": round(sum(c for _, c in scored) / n, 4), "bins": bins, "ece": round(ece, 4),
            "brier": round(brier, 4), "low_conf_threshold": low, "flagged": len(flagged),
            "flagged_that_were_wrong": sum(1 for c in flagged if not c),
            "wrong_total": sum(1 for _, c in scored if not c)}


def tune_weights(items: list[dict]) -> dict:
    if not items:
        return {"chosen": DEFAULT_WEIGHTS, "note": "no items - defaults kept"}
    n_wrong = sum(1 for i in items if not i["correct"])
    if n_wrong == 0 or n_wrong == len(items):
        return {"chosen": DEFAULT_WEIGHTS, "items": len(items), "wrong_items": n_wrong,
                "note": "NOT TUNABLE: tuning split has only one label class (all items correct or all wrong), "
                        "so every weighting fits equally; documented defaults kept"}
    keys = list(DEFAULT_WEIGHTS)
    best = None
    for combo in itertools.product(range(11), repeat=3):
        if sum(combo) > 9 or min(combo) < 1:  # every signal keeps weight >= 0.1 (no degenerate single-signal fit)
            continue
        w = dict(zip(keys, [c / 10 for c in combo] + [(10 - sum(combo)) / 10], strict=True))
        b = sum((score(i["components"], w) - i["correct"]) ** 2 for i in items) / len(items)
        if best is None or b < best[0] - 1e-9:
            best = (b, w)
    default_b = sum((score(i["components"], DEFAULT_WEIGHTS) - i["correct"]) ** 2 for i in items) / len(items)
    if best[0] >= default_b - 1e-9:
        best = (default_b, DEFAULT_WEIGHTS)  # no strict improvement -> keep documented defaults
    return {"chosen": best[1], "brier": round(best[0], 4), "items": len(items),
            "default_brier": round(sum((score(i["components"], DEFAULT_WEIGHTS) - i["correct"]) ** 2
                                       for i in items) / len(items), 4),
            "objective": "min Brier score on tuning-split extracted items (grid step 0.1 on the simplex, every weight >= 0.1)"}


def timing(entries, e2e) -> dict:
    model, skipped, failed = [], [], []
    for (_run, _pid), s in e2e["snaps"].items():
        if s.elapsed_ms is None:
            continue
        (model if s.status in ("ok", "extraction_failure") else skipped if s.status == "unchanged" else failed).append(
            s.elapsed_ms)

    def st(x):
        return {"n": len(x), "mean_ms": round(statistics.mean(x)) if x else None,
                "median_ms": round(statistics.median(x)) if x else None}

    return {"with_model_call": st(model), "unchanged_hash_skip": st(skipped), "failed_or_blocked": st(failed),
            "all": st(model + skipped + failed)}


def hashing(e2e) -> dict:
    out = {}
    for label, r in e2e["runs"].items():
        st = r["stats"]
        collected = st["ok"] + st["unchanged"] + st["extraction_failure"]
        out[label] = {"pages_collected": collected, "model_calls_without_hashing": collected,
                      "pages_sent_to_model": st["model_calls"], "model_calls_saved": st["model_calls_saved"]}
    tot_c = sum(v["model_calls_without_hashing"] for v in out.values())
    tot_s = sum(v["model_calls_saved"] for v in out.values())
    return {"per_run": out, "total_saved": tot_s, "total_without_hashing": tot_c,
            "saved_pct": round(100 * tot_s / tot_c, 1) if tot_c else None}


# =============================================================================================
def make_llm(provider: str, settings):  # settings already carry any --model / --embed-model override
    if provider == "fake" or (provider == "auto" and not settings.gemini_api_key):
        return FakeLLM(gt.oracle_responder(gt.load()))
    if not settings.gemini_api_key:
        sys.exit("GEMINI_API_KEY is not set in .env - cannot run a real-Gemini evaluation.")
    return GeminiClient(settings.gemini_api_key, settings.model_id, settings.embed_model_id, settings.max_rpm,
                        settings.cache_dir, seed=settings.llm_seed)


def load_tuned() -> dict:
    if TUNED.exists():
        t = json.loads(TUNED.read_text("utf-8"))
        return {"reworded_threshold": t["thresholds"]["chosen"]["reworded_threshold"],
                "pair_threshold": t["thresholds"]["chosen"]["pair_threshold"],
                "weights": t["weights"]["chosen"], "source": "tuned_params.json", "tuned_at": t["generated_at"],
                "tuned_provider": t["provider"]}
    s = get_settings()
    return {"reworded_threshold": s.reworded_threshold, "pair_threshold": s.pair_threshold,
            "weights": DEFAULT_WEIGHTS, "source": "UNTUNED defaults (run --tune first)"}


def tier2_metrics(split: str, llm, draws: int) -> dict:
    """Tier 2 + external-intelligence metrics (moves, hiring, visual, entity resolution, dedupe)."""
    from .eval_tier2 import run as run_tier2

    return run_tier2(split, llm, draws)


# =============================================================================================
# Repeated draws (Sprint 2): k independent runs, reported as mean and range (min-max)
# =============================================================================================
SKIP_KEYS = {"detail", "per_page", "grid", "false_alarms", "missed", "bins", "eval_db", "per_run", "chosen",
             "with_model_call", "unchanged_hash_skip", "failed_or_blocked", "all"}


def _leaves(d, prefix=""):
    if isinstance(d, dict):
        for k, v in d.items():
            if k not in SKIP_KEYS:
                yield from _leaves(v, f"{prefix}.{k}" if prefix else k)
    elif isinstance(d, (int, float)) and not isinstance(d, bool):
        yield prefix, d


def aggregate(per_draw: list[dict]) -> dict:
    """Every numeric metric -> {mean, min, max, values} across draws (None-valued draws are listed, not averaged)."""
    paths: dict[str, list] = {}
    for i, d in enumerate(per_draw):
        for path, v in _leaves(d):
            paths.setdefault(path, [None] * len(per_draw))[i] = v
    out = {}
    for path, vals in paths.items():
        xs = [v for v in vals if v is not None]
        out[path] = {"mean": round(statistics.mean(xs), 4), "min": min(xs), "max": max(xs), "values": vals,
                     "n": len(xs)}
    return out


def one_draw(entries, server, settings, llm, params, draw: int):
    llm.draw = draw
    before = dict(llm.stats)
    t0 = time.monotonic()
    cd = {"note": "detector alone, fed hand-written GT profiles (isolates detection from extraction)",
          "rule": detect_on_gt(entries, "rule", None, params["reworded_threshold"], params["pair_threshold"]),
          "hybrid": detect_on_gt(entries, "hybrid", llm.embed, params["reworded_threshold"], params["pair_threshold"]),
          "depends_on_llm": True}
    e2e = run_end_to_end(entries, server, settings, llm, params, tag=f"d{draw}")
    extraction, items = extraction_metrics(entries, e2e)
    out = {
        "draw": draw,
        "change_detection_on_ground_truth_profiles": cd,
        "end_to_end": {
            "collection": collection_metrics(entries, e2e),
            "extraction": {**extraction, "depends_on_llm": True},
            "change_detection": {**e2e_detection(entries, e2e, llm, params), "depends_on_llm": True},
            "confidence_calibration": {**calibration(items, params["weights"], settings.low_confidence_threshold),
                                       "depends_on_llm": True},
            "time_per_page": timing(entries, e2e),
            "hashing": hashing(e2e),
            "hiring": hiring_metrics(entries, e2e),
            "visual_change": visual_metrics(entries, e2e),
            "eval_db": e2e["db"],
        },
        "llm_calls": {k: llm.stats[k] - before.get(k, 0) for k in llm.stats},
        "wall_time_s": round(time.monotonic() - t0, 1),
    }
    return out, items, e2e


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tune", action="store_true", help="tune on the TUNING split only")
    ap.add_argument("--split", choices=["heldout", "blind", "blind2", "tuning_s4"], default="heldout",
                    help="heldout = development set (not blind); blind = frozen blind set (paper numbers); "
                         "blind2 = frozen s4 pricing blind set; tuning_s4 = s4 tuning pages")
    ap.add_argument("--extraction", choices=sorted(PROMPTS), default="p4",
                    help="extraction prompt/schema: p4/s3 (committed numbers) or p5/s4 (pricing terms)")
    ap.add_argument("--draws", type=int, default=3, help="independent LLM draws (>=3 for any reported number)")
    ap.add_argument("--provider", choices=["auto", "gemini", "fake"], default="auto")
    ap.add_argument("--model", help="extraction model id (default: MODEL_ID from .env)")
    ap.add_argument("--embed-model", help="embedding model id (default: EMBED_MODEL_ID from .env)")
    args = ap.parse_args()
    import logging

    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    split = "tuning" if args.tune else args.split
    if split in ("blind", "blind2"):
        from .freeze import verify

        if probs := verify(split):
            sys.exit(f"{split} set does not match its MANIFEST.sha256 - refusing to run:\n  " + "\n  ".join(probs))

    base = get_settings()
    update = {"timeout": 5.0, "request_delay": 0.1, "tuned_params_path": None,  # eval passes params explicitly
              "extraction_version": args.extraction}
    if args.model:
        update["model_id"] = args.model
    if args.embed_model:
        update["embed_model_id"] = args.embed_model
    settings = base.model_copy(update=update)
    llm = make_llm(args.provider, settings)
    for_paper = llm.provider == "gemini" and args.draws >= 3
    print(f"provider={llm.provider} model={llm.model_id} embed={llm.embed_model_id} split={split} extraction={args.extraction} "
          f"draws={args.draws} for_paper={for_paper}")
    entries = gt.load(split)
    t_start = time.monotonic()

    # Fixed ports -> identical URLs in prompts -> disk-cache hits when the same draw is re-run.
    with FixtureServer(slow_seconds=8.0, base_port=8201) as server:
        if args.tune:
            grids, items = [], []
            for d in range(args.draws):
                llm.draw = d
                grids.append(tune_thresholds(entries, llm.embed)["grid"])
            mean_grid = []
            for cells in zip(*grids, strict=True):
                c0 = cells[0]
                mean_grid.append({"reworded_threshold": c0["reworded_threshold"], "pair_threshold": c0["pair_threshold"],
                                  "f1": round(statistics.mean(c["f1"] for c in cells), 4),
                                  "f1_per_draw": [c["f1"] for c in cells]})
            best = max(mean_grid, key=lambda g: (g["f1"], -abs(g["reworded_threshold"] - 0.88),
                                                  -abs(g["pair_threshold"] - 0.70)))
            thr = {"chosen": best, "grid_size": len(mean_grid), "grid": mean_grid,
                   "objective": f"max MEAN hybrid change-detection F1 over {args.draws} draws on the tuning split; "
                                "ties -> closest to defaults (0.88 / 0.70)"}
            print("thresholds:", best)
            params = {"reworded_threshold": best["reworded_threshold"], "pair_threshold": best["pair_threshold"],
                      "weights": DEFAULT_WEIGHTS}
            per_draw = []
            for d in range(args.draws):
                res, its, _ = one_draw(entries, server, settings, llm, params, d)
                per_draw.append(res)
                items += its
            w = tune_weights(items)
            print("weights:", w["chosen"])
            out = {"generated_at": now_iso(), "split": "tuning", "provider": llm.provider, "model_id": llm.model_id,
                   "embed_model_id": llm.embed_model_id, "prompt_version": PROMPT_VERSION, "draws": args.draws,
                   "sampling": {**llm.sampling(), "draw": list(range(args.draws))},
                   "not_for_paper": not for_paper, "thresholds": thr, "weights": w,
                   "tuning_split_aggregate": aggregate([{"end_to_end": p["end_to_end"]} for p in per_draw]),
                   "llm_stats": llm.stats}
            target = TUNED if llm.provider == "gemini" else EVAL_DIR / "tuned_params.smoke.json"
            target.write_text(json.dumps(out, indent=2, default=str), "utf-8")
            print(f"wrote {target.relative_to(ROOT)}")
            return

        tuned = load_tuned()
        params = {k: tuned[k] for k in ("reworded_threshold", "pair_threshold", "weights")}
        deterministic = {"validator": validator_suite(), "hash_stability": hash_stability(split),
                         "discovery": discovery_eval(server, settings, split), "deterministic": True}
        per_draw = [one_draw(entries, server, settings, llm, params, d)[0] for d in range(args.draws)]

    tier2 = tier2_metrics(split, llm, args.draws)
    results = {
        "generated_at": now_iso(),
        "provider": llm.provider,
        "model_id": llm.model_id,
        "embed_model_id": llm.embed_model_id,
        "prompt_version": args.extraction,
        "schema_version": PROMPTS[args.extraction][2],
        "sampling": {**llm.sampling(), "draw": list(range(args.draws))},
        "draws": args.draws,
        "not_for_paper": not for_paper,
        "split": split,
        "split_label": SPLIT_LABELS[split],
        "split_note": SPLIT_NOTES.get(split),
        "model_note": MODEL_NOTE,
        "fixture_pages": len(entries),
        "params": tuned,
        "settings": {"retry_limit": settings.retry_limit, "timeout_s": settings.timeout, "max_rpm": settings.max_rpm},
        "llm_stats": llm.stats,
        "wall_time_s": round(time.monotonic() - t_start, 1),
        "environment": {"python": platform.python_version(), "os": platform.platform()},
        "module_level": deterministic,
        "per_draw": per_draw,
        "aggregate": aggregate(per_draw),
        "tier2": tier2,
    }
    # A model call that gave up (e.g. prolonged 503 overload) is scored as an extraction failure: such a run says
    # nothing about the model, so it is kept as .incomplete.json, never quoted. Re-run later: finished calls are cached.
    results["api_failures"] = json.dumps(results, default=str).count("model call failed")
    name = result_name(split, args.extraction, for_paper)
    if results["api_failures"]:
        name = name.replace(".json", ".incomplete.json")
        print(f"WARNING: {results['api_failures']} model calls failed after retries; results are NOT valid")
    (EVAL_DIR / name).write_text(json.dumps(results, indent=2, default=str), "utf-8")
    print(f"wrote evaluation/{name}")
    if for_paper and not results["api_failures"]:
        from .report import write_markdown

        write_markdown(EVAL_DIR)
        print("wrote evaluation/RESULTS.md")
    summary(results)


def result_name(split: str, extraction: str, for_paper: bool) -> str:
    """The committed p4 files (results.json, results.dev.json) are never overwritten by another prompt version."""
    if extraction == "p4" and split in ("blind", "heldout"):
        return {"blind": "results.json", "heldout": "results.dev.json"}[split] if for_paper else f"results.{split}.smoke.json"
    stem = {"heldout": "dev"}.get(split, split)
    return f"results.{stem}.{extraction}.json" if for_paper else f"results.{stem}.{extraction}.smoke.json"


def summary(r: dict) -> None:
    a = r["aggregate"]

    def s(path):
        x = a.get(path)
        return "-" if x is None else f"{x['mean']:.3f} ({x['min']:.3f}-{x['max']:.3f})"

    m = r["module_level"]
    print(f"\n== {r['provider']} / {r['model_id']} / {r['split_label']} / {r['draws']} draws "
          f"(not_for_paper={r['not_for_paper']}) ==  sampling={r['sampling']}")
    print(f"validator: {m['validator']['malformed_rejected']}/{m['validator']['malformed_cases']} malformed rejected, "
          f"{m['validator']['valid_falsely_rejected']}/{m['validator']['valid_cases']} valid falsely rejected; "
          f"hash stability {m['hash_stability']['correct']}/{m['hash_stability']['pages']}; "
          f"discovery F1 {m['discovery']['f1']}")
    print("detector on GT   rule F1", s("change_detection_on_ground_truth_profiles.rule.f1"),
          " hybrid F1", s("change_detection_on_ground_truth_profiles.hybrid.f1"))
    print("extraction micro F1", s("end_to_end.extraction.micro.f1"))
    if "end_to_end.extraction.s4_terms.micro.f1" in a:
        print("s4 terms micro F1", s("end_to_end.extraction.s4_terms.micro.f1"), " hallucinated-term rate",
              s("end_to_end.extraction.s4_terms.hallucinated_term_rate"), " term changes F1",
              s("end_to_end.change_detection.hybrid.s4_term_changes.f1"))
    print("injection traps fallen for", s("end_to_end.extraction.injection.fell_for"), "of",
          s("end_to_end.extraction.injection.traps"))
    for mode in ("rule", "hybrid"):
        print(f"e2e {mode:>6}: F1 {s(f'end_to_end.change_detection.{mode}.f1')}  "
              f"tp {s(f'end_to_end.change_detection.{mode}.tp')}  fp {s(f'end_to_end.change_detection.{mode}.fp')}  "
              f"fn {s(f'end_to_end.change_detection.{mode}.fn')}")
    print("calibration ECE", s("end_to_end.confidence_calibration.ece"), " Brier",
          s("end_to_end.confidence_calibration.brier"))
    for k, v in (r.get("tier2") or {}).items():
        print(f"tier2 {k}: {v.get('headline', '') if isinstance(v, dict) else v}")


if __name__ == "__main__":
    main()
