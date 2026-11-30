"""Render results.json as RESULTS.md (paper-ready tables). Only called for real-Gemini runs."""
from __future__ import annotations

from pathlib import Path

DISCUSSION = [
    "**F1 - Hybrid vs rule-only is a precision/recall trade-off, not a free win.** The semantic layer removes false alarms "
    "from rewording (rule-only flags every paraphrase as Modified). But embedding similarity is high for any two "
    "sentences about the same product, so a real repositioning can score above the 'Reworded' threshold and be masked. "
    "In the live run, Stackpulse's value-proposition shift ('Observability for platform teams' -> 'AI incident response for "
    "SREs') scored 0.88 cosine similarity. **Design response:** strategic fields (value proposition, target market) are never "
    "auto-hidden; a Reworded verdict on them goes to human review at low priority with the similarity shown. That keeps the "
    "system assistive rather than autonomous.",
    "",
    "**F2 - Identity items must not be paired semantically.** Job titles embed close together ('Developer Advocate' vs "
    "'Machine Learning Engineer': 0.75), so pairing them produced a bogus 'Modified' role. "
    "Open roles are now Added/Removed only.",
    "",
    "**F3 - The development set is no longer blind.** F1 and F2 were decided after inspecting held-out results, so that set "
    "is relabelled 'development set (not blind)'. Final paper numbers come only from a fresh blind set built in Sprint 2.",
    "",
    "**F4 - The fixtures were too easy to measure calibration.** Every extracted item was correct, so confidence weights "
    "could not be tuned (one label class) and ECE = 0 is degenerate. Harder tuning pages are planned for Sprint 2.",
    "",
    "**F5 - Run-to-run variance of the LLM dominates end-to-end numbers.** Three independent extraction draws on this "
    "development set (2026-11-30, gemini-3.5-flash-lite, temperature 0) gave hybrid end-to-end change detection of "
    "10/2/1 (detected/missed/false alarms; F1 0.870, before the F1-F2 detector changes), 12/0/10 (F1 0.706) and "
    "12/0/0 (F1 1.000). The bad draw copied every pricing-plan item on one page into `features` as well, causing 10 "
    "extraction false positives and 10 'Added feature' false alarms. The table above is the latest draw, frozen in the "
    "disk cache so re-runs are reproducible (0 model calls). It is NOT a mean. Sprint 2 will report k repeated draws as "
    "mean +/- range on the blind set.",
]


def _f(x) -> str:
    return "—" if x is None else (f"{x:.3f}" if isinstance(x, float) else str(x))


def write_markdown(r: dict, path: Path) -> None:
    m, e = r["module_level"], r["end_to_end"]
    p = r["params"]
    L = [
        "# RivalWatch — Evaluation results",
        "",
        f"Generated **{r['generated_at']}** · provider **{r['provider']}** · model `{r['model_id']}` · "
        f"embeddings `{r['embed_model_id']}` · prompt/schema `{r['prompt_version']}/{r['schema_version']}`",
        f"Split: **{r.get('split_label', r['split'])}** ({r['fixture_pages']} tracked fixture pages × before/after). "
        f"Params source: {p['source']} — reworded threshold {p['reworded_threshold']}, pair threshold "
        f"{p['pair_threshold']}, confidence weights {p['weights']}.",
        f"LLM usage: {r['llm_stats']}. Wall time {r['wall_time_s']} s.",
        "",
        "> Ground truth must be signed off in `GROUND_TRUTH_REVIEW.md` before these numbers are quoted.",
        *([f"> **{r['split_label'].upper()}.** {r['split_note']}"] if r.get("split_note") else []),
        f"> **Model choice.** {r['model_note']}" if r.get("model_note") else "",
        "> Matching rules M1–M6 are documented in `evaluation/gt.py`.",
        "",
        "## 1. Module-level (each component in isolation)",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Validator: malformed outputs rejected | {m['validator']['malformed_rejected']}/{m['validator']['malformed_cases']} |",
        f"| Validator: valid outputs falsely rejected | "
        f"{m['validator']['valid_falsely_rejected']}/{m['validator']['valid_cases']} |",
        f"| Cleaner hash stability (formatting/visual-only same hash, seeded changes different) | "
        f"{m['hash_stability']['correct']}/{m['hash_stability']['pages']} |",
        f"| Page discovery P / R / F1 | {_f(m['discovery']['precision'])} / {_f(m['discovery']['recall'])} / "
        f"{_f(m['discovery']['f1'])} |",
        "",
        "### Change detection on ground-truth profiles (detector alone)",
        "",
        "| Mode | Detected | Missed | False alarms | Precision | Recall | F1 |",
        "|---|---|---|---|---|---|---|",
    ]
    cd = m["change_detection_on_ground_truth_profiles"]
    for mode in ("rule", "hybrid"):
        x = cd[mode]
        L.append(f"| {mode} | {x['tp']} | {x['fn']} | {x['fp']} | {_f(x['precision'])} | {_f(x['recall'])} | {_f(x['f1'])} |")
    c = e["collection"]
    L += [
        "",
        "## 2. End-to-end (fixture server → collector → cleaner → hash → Gemini → validator → detector)",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Pages rendered / attempted | {c['rendered']}/{c['page_fetches_attempted']} |",
        f"| Page status correct (ok / unchanged / robots_blocked / collection_failure) | "
        f"{c['status_correct']}/{c['page_fetches_attempted']} |",
        f"| JS-rendered pages with content | {c['js_pages_rendered_with_content']}/{c['js_pages']} |",
        f"| Validator rejections of real model outputs | {e['extraction']['validator_rejections_of_model_outputs']} "
        f"(of {e['extraction']['model_attempts']} attempts) |",
        f"| Model calls saved by hashing | {e['hashing']['total_saved']}/{e['hashing']['total_without_hashing']} "
        f"({_f(e['hashing']['saved_pct'])}%) |",
        f"| Mean time per page — with model call | {_f(e['time_per_page']['with_model_call']['mean_ms'])} ms |",
        f"| Mean time per page — unchanged (hash skip) | {_f(e['time_per_page']['unchanged_hash_skip']['mean_ms'])} ms |",
        "",
        "### Extraction per field",
        "",
        "| Field | TP | FP | FN | Precision | Recall | F1 |",
        "|---|---|---|---|---|---|---|",
    ]
    for f, x in e["extraction"]["per_field"].items():
        L.append(f"| {f} | {x['tp']} | {x['fp']} | {x['fn']} | {_f(x['precision'])} | {_f(x['recall'])} | {_f(x['f1'])} |")
    mi, tv = e["extraction"]["micro"], e["extraction"]["tier_values"]
    L += [
        f"| **micro** | {mi['tp']} | {mi['fp']} | {mi['fn']} | {_f(mi['precision'])} | {_f(mi['recall'])} | {_f(mi['f1'])} |",
        "",
        f"Matched pricing tiers: {tv['matched']} — price accuracy {_f(tv['price_accuracy'])}, period accuracy "
        f"{_f(tv['period_accuracy'])}, currency accuracy {_f(tv['currency_accuracy'])}.",
        "",
        "### Change detection end-to-end: rule-only vs hybrid (same extractions)",
        "",
        "| Mode | Detected | Missed | False alarms | Precision | Recall | F1 |",
        "|---|---|---|---|---|---|---|",
    ]
    for mode in ("rule", "hybrid"):
        x = e["change_detection"][mode]
        L.append(f"| {mode} | {x['tp']} | {x['fn']} | {x['fp']} | {_f(x['precision'])} | {_f(x['recall'])} | {_f(x['f1'])} |")
    h = e["change_detection"]["hybrid"]
    L += ["", f"Hybrid also routed {h.get('low_priority_review_items', 0)} strategic-field 'Reworded' item(s) to the review "
              f"queue at low priority; {h.get('missed_but_in_low_priority_queue', 0)} missed change(s) were among them, "
              f"so recall counting the low-priority queue is {_f(h.get('recall_including_low_priority_queue'))}."]
    cal = e["confidence_calibration"]
    L += ["", "### Confidence calibration", ""]
    if cal.get("items"):
        L += [f"{cal['items']} extracted items, accuracy {_f(cal['accuracy'])}, ECE {_f(cal['ece'])}, "
              f"Brier {_f(cal['brier'])}. Flagged low (<{cal['low_conf_threshold']}): {cal['flagged']} "
              f"({cal['flagged_that_were_wrong']} of them wrong; {cal['wrong_total']} wrong items in total).", "",
              "| Confidence bin | n | Mean confidence | Accuracy |", "|---|---|---|---|"]
        L += [f"| {b['range']} | {b['n']} | {_f(b['mean_conf'])} | {_f(b['accuracy'])} |" for b in cal["bins"]]
    else:
        L.append("No extracted items.")
    L += ["", "## Findings for the Discussion section", "", *DISCUSSION]
    L += ["", "## Not measured in Sprint 1", ""] + [f"- {x}" for x in r["not_measured_in_sprint_1"]]
    path.write_text("\n".join(L) + "\n", "utf-8")
