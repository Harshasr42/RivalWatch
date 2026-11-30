"""Render results.json as RESULTS.md (paper-ready tables). Only called for real-Gemini runs."""
from __future__ import annotations

from pathlib import Path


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
        f"Split: **{r['split']}** ({r['fixture_pages']} tracked fixture pages × before/after). "
        f"Params source: {p['source']} — reworded threshold {p['reworded_threshold']}, pair threshold "
        f"{p['pair_threshold']}, confidence weights {p['weights']}.",
        f"LLM usage: {r['llm_stats']}. Wall time {r['wall_time_s']} s.",
        "",
        "> Ground truth must be signed off in `GROUND_TRUTH_REVIEW.md` before these numbers are quoted.",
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
    L += ["", "## Not measured in Sprint 1", ""] + [f"- {x}" for x in r["not_measured_in_sprint_1"]]
    path.write_text("\n".join(L) + "\n", "utf-8")
