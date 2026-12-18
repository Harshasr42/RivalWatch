"""Render RESULTS.md from results.json (blind held-out set = paper numbers) and results.dev.json (development set,
not blind). Every LLM-dependent number is shown as mean (min-max) over the independent draws."""
from __future__ import annotations

import json
import statistics
from pathlib import Path

from rivalwatch.eval_status import SIGNOFF_DOC, signoff_complete, signoff_status
from rivalwatch.schema import PROMPT_VERSION, SCHEMA_VERSION

from . import gt

DISCUSSION = [
    "**F1 - Hybrid vs rule-only is a precision/recall trade-off, not a free win.** The semantic layer removes false "
    "alarms caused by rewording; rule-only flags every paraphrase as Modified. But embedding similarity is high for any "
    "two sentences about the same product, so a real repositioning can score above the 'Reworded' threshold and be "
    "masked (Stackpulse's value-proposition shift scored 0.88 in Sprint 1). **Design response:** strategic fields are "
    "never auto-hidden. A Reworded verdict on them goes to human review at low priority, with the similarity shown.",
    "",
    "**F2 - Identity items must not be paired semantically.** Job titles embed close together ('Developer Advocate' vs "
    "'Machine Learning Engineer': 0.75), which produced a bogus 'Modified' role. Open roles are now Added/Removed only.",
    "",
    "**F3 - The development set is not blind.** F1 and F2 were decided after inspecting its results. Paper numbers come "
    "only from the blind set, which was frozen (SHA-256 manifest) before any Sprint 2 tuning.",
    "",
    "**F4 - Calibration needs wrong answers.** The Sprint 1 fixtures were too easy (every item correct). Sprint 2 added "
    "hard tuning pages (a plan comparison table and a noisy solutions page), giving the first measurable ECE/Brier. "
    "Unconstrained weight tuning then collapsed onto one signal (retry = 1.0), so the grid now keeps every weight >= 0.1.",
    "",
    "**F5 - Run-to-run variance and the R5 rule.** In Sprint 1, one draw copied every pricing-plan item into `features` "
    "(hybrid F1 0.71 vs 1.00 in another draw). Sprint 2 adds validator rule R5, which rejects and retries plan items "
    "copied into features and one excerpt reused across field groups. It also fixes the seed and sets temperature 0, and "
    "reports k >= 3 independent draws (draw index in the cache key) as mean (min-max).",
    "",
    "**F6 - Zero range across draws (fixed seed).** With temperature 0 and seed 42 the three independent draws (each a "
    "fresh API call) returned identical outputs, so every reported range is zero. The range measures residual serving "
    "nondeterminism only; it is not evidence of robustness to prompt or sampling changes.",
    "",
    "**F7 - Entity-resolution evidence is weak.** The same author wrote the entity-resolution rules and the blind "
    "connector mocks, so the 1.0 accuracy on the blind mocks shows the rules agree with their author's idea of ambiguity, "
    "not that they generalise. Real feeds are needed for an independent estimate.",
    "",
    "**F8 - Rules beat the LLM on move detection here.** The deterministic rule engine scored F1 1.0 on both sets; the LLM "
    "proposer with the evidence gate scored 0.889 (blind) and 0.875 (dev), missing hiring and feature-removal moves that "
    "the rules catch. The gate never produced a false positive, but the LLM adds recall risk, not accuracy, on these "
    "fixtures. The rule engine remains the fallback and a strong baseline.",
    "",
    "**F9 - Confidence weights were constrained.** Unconstrained Brier tuning on the tuning split collapsed onto a single "
    "signal (retry = 1.0, driven by 8 wrong items). The grid now requires every weight >= 0.1, giving evidence 0.1, "
    "match 0.1, retry 0.3, self 0.5. This is a design choice, not the unconstrained optimum.",
    "",
    "**F10 - Known limitation: the cleaner keeps source line breaks inside a paragraph.** A formatting-only change that "
    "re-wraps text within a paragraph therefore changes the content hash. On the blind set, brightdock/changelog (markup "
    "and whitespace changed, same rendered text) hashed differently (hash stability 8/9) and cost one extra model call. "
    "This was known before the blind set was frozen and is deliberately left unfixed so the blind numbers stay valid; "
    "normalising whitespace inside paragraphs is future work.",
]


def _status_block(eval_dir: Path, runs: list[tuple[str, dict]]) -> list[str]:
    """Blockquote warnings shown above every table: sign-off state and prompt/schema staleness."""
    s = signoff_status(eval_dir)
    L: list[str] = []
    if not s["readable"]:
        L.append(f"> **STATUS — NOT QUOTABLE.** `{SIGNOFF_DOC}` could not be read ({s['error']}), so ground truth is treated "
                 "as not signed off.")
    elif not signoff_complete(s):
        L.append(f"> **STATUS — NOT YET QUOTABLE IN THE PAPER.** Ground-truth sign-off: **{s['reviewers']} of "
                 f"{s['reviewers_total']} reviewers** have signed and **{s['rows']} of {s['rows_total']} per-page rows** "
                 f"are reviewed (`{SIGNOFF_DOC}` is the source of truth). Every number below is measured against ground "
                 "truth that has not been signed off.")
    else:
        L.append(f"> Ground-truth sign-off complete: {s['reviewers']} of {s['reviewers_total']} reviewers "
                 f"(`{SIGNOFF_DOC}`).")
    cur = (PROMPT_VERSION, SCHEMA_VERSION)
    stale = [(t, r) for t, r in runs if (r["prompt_version"], r["schema_version"]) != cur]
    for t, r in stale:
        L.append(f"> **STALE — {t}:** generated on prompt/schema `{r['prompt_version']}/{r['schema_version']}`, but the "
                 f"code is now `{cur[0]}/{cur[1]}`. These numbers do not describe the shipped code. Re-run "
                 "`backend/.venv/Scripts/python -m evaluation.evaluate` (needs `GEMINI_API_KEY`) before quoting them.")
    bench = eval_dir / "benchmark.json"
    if stale and bench.exists():
        try:
            b = json.loads(bench.read_text("utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            L.append(f"> `benchmark.json` exists but could not be read ({exc}).")
        else:
            if (b.get("prompt_version"), b.get("schema_version")) == cur and not b.get("not_for_paper"):
                L.append(f"> `BENCHMARK.md` (generated {b['generated_at']}) was run later on the current `{cur[0]}/{cur[1]}` "
                         "and covers extraction, diff classification, Evidence Gate and lane coverage. Its extraction "
                         "figures differ from the tables below because the two runs used different prompt versions; "
                         "for those metrics use BENCHMARK.md, subject to the same sign-off.")
    L.append("> `—` means the value is absent from the results file (not measured or not applicable); it is never a zero.")
    return [x for i, ln in enumerate(L) for x in ((">", ln) if i else (ln,))] + [""]  # blank quote line between notes


def _timing_line(r: dict) -> str:
    """Mean time per page with a model call, from the per-draw results (the aggregate does not carry timings)."""
    per = [((d.get("end_to_end") or {}).get("time_per_page") or {}).get("with_model_call") or {}
           for d in r.get("per_draw", [])]
    per = [p for p in per if p.get("mean_ms") is not None]
    if not per:
        return "Mean time per page: not recorded in the results file."
    means = [p["mean_ms"] for p in per]
    return (f"Mean time per page with a model call: {statistics.mean(means):.0f} ms (per-draw means "
            f"{min(means):g}–{max(means):g}; n = {'/'.join(str(p['n']) for p in per)} pages per draw). Local fixture "
            f"server, full pipeline, including any LLM-cache hits ({r['llm_stats'].get('cache_hits', 0)} in this run), so "
            "this is pipeline time and not pure API latency.")


def _f(x) -> str:
    if x is None:
        return "—"
    return f"{x:.3f}" if isinstance(x, float) else str(x)


def _a(agg: dict, path: str, digits: int = 3) -> str:
    x = agg.get(path)
    if x is None:
        return "—"
    if x["min"] == x["max"]:
        return f"{x['mean']:.{digits}f}" if isinstance(x["mean"], float) and not float(x["mean"]).is_integer() \
            else f"{x['mean']:g}"
    return f"{x['mean']:.{digits}f} ({x['min']:g}–{x['max']:g})"


def _section(r: dict, title: str) -> list[str]:
    a, m = r["aggregate"], r["module_level"]
    L = [f"## {title}", "",
         f"Generated **{r['generated_at']}** · provider **{r['provider']}** · model `{r['model_id']}` · embeddings "
         f"`{r['embed_model_id']}` · prompt/schema `{r['prompt_version']}/{r['schema_version']}` · **{r['draws']} "
         f"independent draws** · sampling {r['sampling']}",
         f"Split: **{r['split_label']}** ({r['fixture_pages']} tracked fixture pages × before/after). Params: "
         f"{r['params']['source']}. Reworded threshold {r['params']['reworded_threshold']}, pair threshold "
         f"{r['params']['pair_threshold']}, confidence weights {r['params']['weights']}.",
         *([f"> {r['split_note']}"] if r.get("split_note") else []), "",
         "LLM-dependent values: **mean (min–max) over draws**. A single number means every draw gave the same value.", "",
         "### Module level", "", "| Metric | Value |", "|---|---|",
         f"| Validator: malformed outputs rejected | {m['validator']['malformed_rejected']}/"
         f"{m['validator']['malformed_cases']} |",
         f"| Validator: valid outputs falsely rejected | {m['validator']['valid_falsely_rejected']}/"
         f"{m['validator']['valid_cases']} |",
         f"| Cleaner hash stability | {m['hash_stability']['correct']}/{m['hash_stability']['pages']} |",
         f"| Page discovery P / R / F1 | {_f(m['discovery']['precision'])} / {_f(m['discovery']['recall'])} / "
         f"{_f(m['discovery']['f1'])} |", ""]
    L += ["Change detection on ground-truth profiles (detector alone):", "",
          "| Mode | Detected | Missed | False alarms | Precision | Recall | F1 |", "|---|---|---|---|---|---|---|"]
    for mode in ("rule", "hybrid"):
        p = f"change_detection_on_ground_truth_profiles.{mode}"
        L.append(f"| {mode} | {_a(a, p + '.tp')} | {_a(a, p + '.fn')} | {_a(a, p + '.fp')} | {_a(a, p + '.precision')} "
                 f"| {_a(a, p + '.recall')} | {_a(a, p + '.f1')} |")
    t2 = r.get("tier2") or {}
    con = t2.get("connectors") or {}
    if con.get("available"):
        er, dd, evt = con["entity_resolution"], con["dedupe_pairwise"], con["event_type_accuracy"]
        L += ["", "External intelligence on recorded connector responses (deterministic, rules ER-a..f / DD-1..3):", "",
              "| Metric | Value |", "|---|---|",
              f"| Entity resolution accuracy | {_f(er['accuracy'])} ({con['items']} items; TP {er['tp']}, FP {er['fp']}, "
              f"FN {er['fn']}, TN {er['tn']}) |",
              f"| Entity resolution P / R / F1 | {_f(er['precision'])} / {_f(er['recall'])} / {_f(er['f1'])} |",
              f"| 'Possible match - confirm?' abstentions | {er['possible_on_match']} on true matches, "
              f"{er['possible_on_no_match']} on non-matches |",
              f"| Duplicate-story removal (pairwise) P / R / F1 | {_f(dd['precision'])} / {_f(dd['recall'])} / {_f(dd['f1'])} |",
              f"| Event-type accuracy (matched items) | {_f(evt['accuracy'])} ({evt['correct']}/{evt['n']}) |"]
    mr = t2.get("moves_rules")
    if mr:
        ml = (t2.get("moves_llm_gate") or {}).get("aggregate", {})
        L += ["", "Strategic-move classification (GT profiles → detector → moves; MV1 = same type + shared evidence):", "",
              "| Mode | TP | FP | FN | Precision | Recall | F1 | Significance in accepted set | Exact | Trap violations |",
              "|---|---|---|---|---|---|---|---|---|---|",
              f"| rules only | {mr['tp']} | {mr['fp']} | {mr['fn']} | {_f(mr['precision'])} | {_f(mr['recall'])} | "
              f"{_f(mr['f1'])} | {_f(mr['significance_within_accepted'])} | {_f(mr['significance_exact'])} | "
              f"{mr['must_not_detect_violations']} |"]
        if ml:
            L.append(f"| LLM + gate | {_a(ml, 'tp')} | {_a(ml, 'fp')} | {_a(ml, 'fn')} | {_a(ml, 'precision')} | "
                     f"{_a(ml, 'recall')} | {_a(ml, 'f1')} | {_a(ml, 'significance_within_accepted')} | "
                     f"{_a(ml, 'significance_exact')} | {_a(ml, 'must_not_detect_violations')} |")
            L.append(f"\nLLM + gate: proposals hidden by the gate {_a(ml, 'hidden_by_gate')}; move-confidence calibration "
                     f"ECE {_a(ml, 'calibration.ece')}, Brier {_a(ml, 'calibration.brier')} over "
                     f"{_a(ml, 'calibration.items')} shown moves. (Rules-only ECE {_f((mr['calibration'] or {}).get('ece'))}.)")
    L += ["", "### End to end (fixture server → collector → cleaner → hash → Gemini → validator → detector)", "",
          "| Metric | Value |", "|---|---|",
          f"| Pages rendered / attempted | {_a(a, 'end_to_end.collection.rendered')}/"
          f"{_a(a, 'end_to_end.collection.page_fetches_attempted')} |",
          f"| Page status correct | {_a(a, 'end_to_end.collection.status_correct')}/"
          f"{_a(a, 'end_to_end.collection.page_fetches_attempted')} |",
          f"| JS-rendered pages with content | {_a(a, 'end_to_end.collection.js_pages_rendered_with_content')}/"
          f"{_a(a, 'end_to_end.collection.js_pages')} |",
          f"| Validator rejections of real model outputs | {_a(a, 'end_to_end.extraction.validator_rejections_of_model_outputs')}"
          f" (of {_a(a, 'end_to_end.extraction.model_attempts')} attempts) |",
          f"| Extraction micro P / R / F1 | {_a(a, 'end_to_end.extraction.micro.precision')} / "
          f"{_a(a, 'end_to_end.extraction.micro.recall')} / {_a(a, 'end_to_end.extraction.micro.f1')} |",
          f"| Price / period / currency accuracy | {_a(a, 'end_to_end.extraction.tier_values.price_accuracy')} / "
          f"{_a(a, 'end_to_end.extraction.tier_values.period_accuracy')} / "
          f"{_a(a, 'end_to_end.extraction.tier_values.currency_accuracy')} |",
          f"| Model calls saved by hashing | {_a(a, 'end_to_end.hashing.total_saved')}/"
          f"{_a(a, 'end_to_end.hashing.total_without_hashing')} |",
          f"| Confidence calibration ECE / Brier | {_a(a, 'end_to_end.confidence_calibration.ece')} / "
          f"{_a(a, 'end_to_end.confidence_calibration.brier')} ({_a(a, 'end_to_end.confidence_calibration.items')} items, "
          f"{_a(a, 'end_to_end.confidence_calibration.wrong_total')} wrong) |",
          f"| Hiring: open-role totals correct | {_a(a, 'end_to_end.hiring.total_correct')}/"
          f"{_a(a, 'end_to_end.hiring.careers_snapshots')}; department counts exact "
          f"{_a(a, 'end_to_end.hiring.departments_exact')}; trend label {_a(a, 'end_to_end.hiring.trend_label_correct')}/"
          f"{_a(a, 'end_to_end.hiring.pages')} |",
          f"| Visual change (per page) P / R / F1 | {_a(a, 'end_to_end.visual_change.precision')} / "
          f"{_a(a, 'end_to_end.visual_change.recall')} / {_a(a, 'end_to_end.visual_change.f1')} (threshold "
          f"{r['per_draw'][0]['end_to_end']['visual_change']['threshold_pct']}% of page area) |", "",
          "Change detection end to end (same extractions):", "",
          "| Mode | Detected | Missed | False alarms | Precision | Recall | F1 |", "|---|---|---|---|---|---|---|"]
    for mode in ("rule", "hybrid"):
        p = f"end_to_end.change_detection.{mode}"
        L.append(f"| {mode} | {_a(a, p + '.tp')} | {_a(a, p + '.fn')} | {_a(a, p + '.fp')} | {_a(a, p + '.precision')} "
                 f"| {_a(a, p + '.recall')} | {_a(a, p + '.f1')} |")
    L += ["", "“Rendered” means the fetch did not end in `collection_failure` or `robots_blocked`. The fixtures include pages "
              "that are blocked or failing on purpose, so rendered < attempted is expected; “status correct” is the "
              "pass/fail measure.", "",
          f"{_timing_line(r)} LLM usage: {r['llm_stats']}. Wall time {r['wall_time_s']} s.", ""]
    return L


S4_PAIRS = (("blind2", "results.blind2.p4.json", "results.blind2.p5.json"),
            ("blind (regression)", "results.json", "results.blind.p5.json"),
            ("development (regression)", "results.dev.json", "results.dev.p5.json"))
S4_ROWS = [*(f"per_field.{f}" for f in ("value_proposition", "target_market", "features", "pricing_tiers",
                                         "pricing_tiers.included", "open_roles")), "micro"]


def _s4_section(eval_dir: Path) -> list[str]:
    """'s4/p5 vs p4/s3': extraction F1 per field, mean (min-max) over draws; empty until a Gemini p5 run exists."""
    def load(name):
        f = eval_dir / name
        r = json.loads(f.read_text("utf-8")) if f.exists() else None
        return r if r and not r.get("not_for_paper") and "aggregate" in r else None

    pairs = [(t, load(a), load(b)) for t, a, b in S4_PAIRS]
    if not any(p5 for _, _, p5 in pairs):
        return []
    L = ["## s4/p5 vs p4/s3 (pricing terms)", "",
         "Extraction F1, mean (min–max) over draws, real Gemini only. blind2 is the frozen s4 blind set; the other rows "
         "check that p5 does not regress the existing sets. `pricing_tiers.terms` changes are scored on their own, so "
         "the change-detection numbers stay comparable between p4 and p5.", ""]
    regressions = []
    for title, p4, p5 in pairs:
        if not p5:
            continue
        L += [f"### {title}", "", "| Field | p4/s3 | p5/s4 |", "|---|---|---|"]
        for row in S4_ROWS:
            path = f"end_to_end.extraction.{row}.f1"
            L.append(f"| {row.removeprefix('per_field.')} | {_a(p4['aggregate'], path) if p4 else 'not run'} | "
                     f"{_a(p5['aggregate'], path)} |")
            a, b = (p4 or {}).get("aggregate", {}).get(path), p5["aggregate"].get(path)
            if a and b and b["mean"] < a["mean"]:
                regressions.append(f"{title}: {row.removeprefix('per_field.')} {a['mean']:.3f} -> {b['mean']:.3f}")
        for mode in ("rule", "hybrid"):
            path = f"end_to_end.change_detection.{mode}.f1"
            L.append(f"| change detection ({mode}) | {_a(p4['aggregate'], path) if p4 else 'not run'} | "
                     f"{_a(p5['aggregate'], path)} |")
        agg = p5["aggregate"]
        L += ["", f"Validator rejections (p5): {_a(agg, 'end_to_end.extraction.validator_rejections_of_model_outputs', 1)}; "
                  f"injection traps fallen for: {_a(agg, 'end_to_end.extraction.injection.fell_for', 1)} of "
                  f"{_a(agg, 'end_to_end.extraction.injection.traps', 1)}.", ""]
        if "end_to_end.extraction.s4_terms.micro.f1" in agg:
            L += ["| s4 term | P | R | F1 |", "|---|---|---|---|"]
            for t in (*gt.TERMS, "micro"):
                base = f"end_to_end.extraction.s4_terms.{'micro' if t == 'micro' else 'per_attr.' + t}"
                L.append(f"| {t} | {_a(agg, base + '.precision')} | {_a(agg, base + '.recall')} | {_a(agg, base + '.f1')} |")
            tc = "end_to_end.change_detection.hybrid.s4_term_changes"
            L += ["", f"Hallucinated-term rate: {_a(agg, 'end_to_end.extraction.s4_terms.hallucinated_term_rate')}; "
                      f"term changes F1 (hybrid): {_a(agg, tc + '.f1')}; "
                      f"tier moves annotated: {_a(agg, tc + '.tier_moves_annotated', 1)} of "
                      f"{_a(agg, tc + '.tier_moves_expected', 1)}.", ""]
    L += ["**Regressions (p5 mean below p4 mean):** " + ("; ".join(regressions) if regressions else "none"), "",
          "> Caveat: the same agent wrote blind2, the s4 attribute definitions and the code. blind2 was frozen before any "
          "s4/p5 code and p5 was iterated on tuning_s4 only, so it is blind to tuning but not independent of the authors.",
          ""]
    return L


def write_markdown(eval_dir: Path) -> None:
    L = ["# RivalWatch — Evaluation results", "",
         "> Ground truth must be signed off in `GROUND_TRUTH_REVIEW.md` before any number is quoted. Matching rules: "
         "M1–M6 (`gt.py`), ER1/DD1 (connector GT files), MV1 (moves GT files).", ""]
    blind, dev = eval_dir / "results.json", eval_dir / "results.dev.json"
    specs = ((blind, "1. Blind held-out set — numbers for the paper"),
             (dev, "2. Development set (not blind) — for reference only"))
    loaded = {p: json.loads(p.read_text("utf-8")) for p, _ in specs if p.exists()}
    L += _status_block(eval_dir, [(t, loaded[p]) for p, t in specs
                                  if p in loaded and not loaded[p].get("not_for_paper") and "aggregate" in loaded[p]])
    for path, title in specs:
        if path in loaded:
            r = loaded[path]
            if r.get("not_for_paper") or "aggregate" not in r:  # smoke run or a pre-Sprint-2 file
                L += [f"## {title}", "", "Not run yet with the Sprint 2 harness.", ""]
                continue
            L += _section(r, title)
            if r.get("model_note"):
                L += [f"> **Model choice.** {r['model_note']}", ""]
        else:
            L += [f"## {title}", "", "Not run yet.", ""]
    L += _s4_section(eval_dir)
    L += ["## Findings for the Discussion section", "",
          "> Some findings quote figures from the runs above (for example F8's 0.889 and 0.875). Re-check them whenever "
          "the runs are regenerated.", "", *DISCUSSION, ""]
    (eval_dir / "RESULTS.md").write_text("\n".join(L) + "\n", "utf-8")
