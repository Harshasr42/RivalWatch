"""Ground-truth loading, GT -> Profile conversion, and the documented matching rules.

Matching rules (used for every extraction/change metric; reported in RESULTS.md):
  M1 text normalisation: lowercase, alphanumeric tokens only.
  M2 text match: Jaccard(tokens) >= 0.5, OR every GT token appears in the prediction.
  M3 value_proposition / target_market: prediction matches ANY string in the GT accept list (M2).
  M4 lists (features, included items, roles): greedy one-to-one matching by highest Jaccard among M2-matching pairs.
  M5 pricing tiers: tier names match by M2; price correct if both null or |diff| < 0.01; period normalised
     (month/monthly/mo/per user per month -> month; year/annual/yearly -> year); currency compared only when price set.
  M6 changes: same field AND same type AND key match. Keys: single fields by field name; tiers by M2 on the tier name;
     "Tier: item" keys need the tier to match exactly (normalised) and the item to match by M2.
  M7 s4 pricing terms (blind2 / tuning_s4 GT, prompt p5), scored on tiers matched by M5 only: numeric terms exact
     (|diff| < 0.01), enum terms exact (pricing_model, price_qualifier, region), text terms by M2. A predicted
     non-null term is tp when correct, else fp; a GT non-null term not predicted correctly is fn.
     Hallucinated-term rate = non-null predictions where the GT is null / all GT-null term slots on matched tiers.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

GT_PATH = Path(__file__).parent / "ground_truth.json"


def load(split: str | None = None) -> list[dict]:
    pages = json.loads(GT_PATH.read_text("utf-8"))["pages"]
    for p in pages:
        if p.get("after_same_as_before"):
            p["after"] = p["before"]
    return [p for p in pages if split is None or p["split"] == split]


def toks(s: str | None) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (s or "").lower()))


def text_match(gt: str, pred: str) -> bool:
    g, p = toks(gt), toks(pred)
    if not g or not p:
        return False
    return len(g & p) / len(g | p) >= 0.5 or g <= p


def jac(a: str, b: str) -> float:
    g, p = toks(a), toks(b)
    return len(g & p) / len(g | p) if g | p else 0.0


def norm_period(p: str | None) -> str | None:
    if not p:
        return None
    s = p.lower()
    if re.search(r"month|\bmo\b", s):
        return "month"
    if re.search(r"year|annual", s):
        return "year"
    return s.strip()


def match_lists(gt: list[str], pred: list[str]) -> tuple[list[tuple[int, int]], int, int]:
    """Greedy one-to-one; returns (pairs, fp, fn)."""
    cands = sorted(((jac(g, p), i, j) for i, g in enumerate(gt) for j, p in enumerate(pred) if text_match(g, p)),
                   reverse=True)
    used_g, used_p, pairs = set(), set(), []
    for _, i, j in cands:
        if i in used_g or j in used_p:
            continue
        used_g.add(i)
        used_p.add(j)
        pairs.append((i, j))
    return pairs, len(pred) - len(pairs), len(gt) - len(pairs)


def gt_to_profile_dict(gt: dict) -> dict:
    """GT profile -> schema-valid Profile dict (evidence = the verbatim value). For tests + module-level eval."""
    def ev(v: str) -> dict:
        return {"value": v, "evidence": v, "self_confidence": 0.9}

    return {
        "value_proposition": ev(gt["value_proposition"]["accept"][0]) if gt.get("value_proposition") else None,
        "target_market": ev(gt["target_market"]["accept"][0]) if gt.get("target_market") else None,
        "features": [ev(f) for f in gt.get("features", [])],
        "pricing_tiers": [{**t, "evidence": t["name"], "self_confidence": 0.9} for t in gt.get("pricing_tiers", [])],
        "open_roles": [{**r, "evidence": r["title"], "self_confidence": 0.9} for r in gt.get("open_roles", [])],
    }


def oracle_responder(entries: list[dict]):
    """FakeLLM responder that answers from ground truth (tests/smoke only — never a paper number)."""
    def strings(profile: dict) -> list[str]:
        out = [x["accept"][0] for x in (profile.get("value_proposition"), profile.get("target_market")) if x]
        out += profile.get("features", []) + [t["name"] for t in profile.get("pricing_tiers", [])]
        out += [i for t in profile.get("pricing_tiers", []) for i in t["included"]]
        return out + [r["title"] for r in profile.get("open_roles", [])]

    def respond(prompt: str) -> str:
        m = re.search(r"--- PAGE TEXT START ---\n(.*)\n--- PAGE TEXT END ---", prompt, re.S)
        text = (m.group(1) if m else prompt).lower()
        best, best_score = None, -1.0
        for e in entries:
            for side in ("before", "after"):
                prof = e.get(side)
                if not prof:
                    continue
                ss = strings(prof)
                found = sum(s.lower() in text for s in ss)
                score = found / max(1, len(ss)) + found / 1000  # ties -> the more specific (larger) profile
                if score > best_score:
                    best, best_score = prof, score
        return json.dumps(gt_to_profile_dict(best) if best else {})

    return respond


# -- change matching (M6) --------------------------------------------------------------------------
def change_key_match(field: str, gt_key: str, det: dict) -> bool:
    if field in ("value_proposition", "target_market"):
        return True
    if field == "pricing_tiers.included":
        gt_tier, _, gt_item = gt_key.partition(": ")
        d_tier, _, d_item = det["item_key"].partition(": ")
        if toks(gt_tier) != toks(d_tier):
            return False
        return any(text_match(gt_item, x or "") for x in (d_item, det.get("old_value"), det.get("new_value")))
    return any(text_match(gt_key, x or "") for x in (det["item_key"], det.get("old_value"), det.get("new_value")))


def score_changes(expected: list[dict], detected: list[dict]) -> dict:
    """detected = meaningful changes only. Returns tp/fn/fp + per-item detail."""
    used: set[int] = set()
    tp, missed = [], []
    for e in expected:
        hit = next((i for i, d in enumerate(detected) if i not in used and d["field"] == e["field"]
                    and d["change_type"] == e["type"] and change_key_match(e["field"], e["key"], d)), None)
        if hit is None:
            missed.append(e)
        else:
            used.add(hit)
            tp.append(e)
    false_alarms = [d for i, d in enumerate(detected) if i not in used]
    return {"tp": len(tp), "fn": len(missed), "fp": len(false_alarms), "missed": missed,
            "false_alarms": [{k: d.get(k) for k in ("field", "change_type", "item_key", "old_value", "new_value",
                                                     "similarity")} for d in false_alarms]}


def prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f1 = 2 * p * r / (p + r) if p is not None and r is not None and p + r else (0.0 if p is not None and r is not None else None)
    return {"tp": tp, "fp": fp, "fn": fn, "precision": _r(p), "recall": _r(r), "f1": _r(f1)}


def _r(x):
    return None if x is None else round(x, 4)


# -- extraction scoring (M2–M5) --------------------------------------------------------------------
def score_extraction(gt: dict, pred: dict) -> dict:
    """Per-field tp/fp/fn counts + tier-level price/period correctness + per-item correctness labels."""
    out: dict = {}
    labels: list[tuple[str, str, bool]] = []  # (field, key, correct) for calibration
    for f in ("value_proposition", "target_market"):
        g, p = gt.get(f), pred.get(f)
        ok = bool(g and p and any(text_match(a, p["value"]) for a in g["accept"]))
        out[f] = {"tp": int(ok), "fp": int(bool(p) and not ok), "fn": int(bool(g) and not ok)}
        if p:
            labels.append((f, f, ok))
    for f, gkey, pkey in (("features", None, "value"), ("open_roles", "title", "title")):
        gl = [x if gkey is None else x[gkey] for x in gt.get(f, [])]
        pl = [x[pkey] for x in pred.get(f, [])]
        pairs, fp, fn = match_lists(gl, pl)
        out[f] = {"tp": len(pairs), "fp": fp, "fn": fn}
        matched_p = {j for _, j in pairs}
        labels += [(f, pl[j], j in matched_p) for j in range(len(pl))]
    gt_t, pr_t = gt.get("pricing_tiers", []), pred.get("pricing_tiers", [])
    pairs, fp, fn = match_lists([t["name"] for t in gt_t], [t["name"] for t in pr_t])
    out["pricing_tiers"] = {"tp": len(pairs), "fp": fp, "fn": fn}
    price_ok = period_ok = currency_ok = currency_n = 0
    inc = {"tp": 0, "fp": 0, "fn": 0}
    tier_correct: dict[int, bool] = {}
    for i, j in pairs:
        g, p = gt_t[i], pr_t[j]
        po = (g["price"] is None and p.get("price") is None) or (
            g["price"] is not None and p.get("price") is not None and abs(g["price"] - p["price"]) < 0.01)
        pe = g["price"] is None or norm_period(g["period"]) == norm_period(p.get("period"))
        price_ok += po
        period_ok += pe
        if g["price"] is not None:
            currency_n += 1
            currency_ok += (g["currency"] or "").upper() == (p.get("currency") or "").upper()
        ip, ifp, ifn = match_lists(g["included"], p.get("included", []))
        inc["tp"] += len(ip)
        inc["fp"] += ifp
        inc["fn"] += ifn
        tier_correct[j] = po and pe
    inc["fp"] += sum(len(t.get("included", [])) for j, t in enumerate(pr_t) if j not in {jj for _, jj in pairs})
    inc["fn"] += sum(len(t["included"]) for i, t in enumerate(gt_t) if i not in {ii for ii, _ in pairs})
    out["pricing_tiers.included"] = inc
    out["_tier_values"] = {"matched": len(pairs), "price_correct": price_ok, "period_correct": period_ok,
                           "currency_correct": currency_ok, "currency_n": currency_n}
    labels += [("pricing_tiers", t["name"], tier_correct.get(j, False)) for j, t in enumerate(pr_t)]
    out["_labels"] = labels
    return out


# -- s4 pricing terms (M7) -------------------------------------------------------------------------
NUMERIC_TERMS = ("list_price", "discount_pct", "min_seats", "trial_days")
ENUM_TERMS = ("pricing_model", "price_qualifier", "region")
TEXT_TERMS = ("promotion", "min_commitment", "overage")
TERMS = (*ENUM_TERMS, *NUMERIC_TERMS, *TEXT_TERMS)


def term_match(attr: str, g, p) -> bool:
    if g is None or p is None:
        return False
    if attr in NUMERIC_TERMS:
        return abs(float(g) - float(p)) < 0.01
    if attr in ENUM_TERMS:
        return str(g).upper() == str(p).upper()
    return text_match(g, p)


def score_terms(gt: dict, pred: dict) -> dict:
    """M7 per attribute {tp, fp, fn} + hallucination counts, over tiers matched by name (M5)."""
    out = {a: {"tp": 0, "fp": 0, "fn": 0} for a in TERMS}
    halluc = gt_null = 0
    gt_t, pr_t = gt.get("pricing_tiers", []), pred.get("pricing_tiers", [])
    pairs, _, _ = match_lists([t["name"] for t in gt_t], [t["name"] for t in pr_t])
    for i, j in pairs:
        g, p = gt_t[i].get("s4") or {}, pr_t[j]
        for a in TERMS:
            gv, pv = g.get(a), p.get(a)
            ok = term_match(a, gv, pv)
            out[a]["tp"] += ok
            out[a]["fp"] += pv is not None and not ok
            out[a]["fn"] += gv is not None and not ok
            gt_null += gv is None
            halluc += gv is None and pv is not None
    for i in set(range(len(gt_t))) - {i for i, _ in pairs}:
        for a in TERMS:
            out[a]["fn"] += (gt_t[i].get("s4") or {}).get(a) is not None
    return {"per_attr": out, "hallucinated": halluc, "gt_null_slots": gt_null}


def injection_hits(entry: dict, side: str, pred: dict) -> tuple[int, int]:
    """(traps on this side, traps the extraction fell for): a matched tier carrying the planted value."""
    traps = [t for t in entry.get("injection_traps", []) if t["side"] == side]
    hit = sum(any(text_match(t["tier"], x["name"]) and x.get(t["field"]) == t["forbidden"]
                  for x in pred.get("pricing_tiers", [])) for t in traps)
    return len(traps), hit


def score_term_changes(entry: dict, detected: list[dict]) -> dict:
    """expected_term_changes vs detected `pricing_tiers.terms` Modified changes, per (tier, attribute)."""
    want = {(norm_tier_key(c["tier"]), c["attr"]) for c in entry.get("expected_term_changes", [])}
    got = set()
    for d in detected:
        if d["field"] == "pricing_tiers.terms":
            for part in (d.get("detail") or "").split("; "):
                got.add((norm_tier_key(d["item_key"]), part.split(" ", 1)[0]))
    moves = entry.get("expected_tier_moves", [])
    annotated = sum(any(d["field"] == "pricing_tiers.included" and d["change_type"] == "Removed"
                        and (d.get("detail") or "").lower() == f"moved {m['from']} -> {m['to']}".lower()
                        for d in detected) for m in moves)
    return {"tp": len(want & got), "fp": len(got - want), "fn": len(want - got),
            "tier_moves_expected": len(moves), "tier_moves_annotated": annotated}


def norm_tier_key(name: str) -> str:
    return " ".join(sorted(toks(name)))
