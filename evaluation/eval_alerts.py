"""Alert ranking evaluation (Increment B). Deterministic, no LLM, no network.

  python -m evaluation.eval_alerts export   # writes/merges evaluation/alerts_labels.csv from the demo workspace
  python -m evaluation.eval_alerts score    # volume always; ranking metrics only from human labels

Labels are written by people, never by this script: set `label` to interrupt | digest | ignore. Each row has a fixed
split (tuning | test, by a hash of its stable key), so weights can be tuned on `tuning` and reported on `test` only.
Baseline = the pre-ranking rules: every eligible alert is pushed immediately, newest first.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

from sqlalchemy import select

from rivalwatch import store
from rivalwatch.config import get_settings
from rivalwatch.workspace import demo_db_path

OUT = Path(__file__).parent
CSV_PATH = OUT / "alerts_labels.csv"
RESULTS = OUT / "results.alerts.json"
LABELS = ("interrupt", "digest", "ignore")
GAIN = {"interrupt": 2, "digest": 1, "ignore": 0}
COLS = ["key", "split", "label", "alert_id", "created_at", "company", "topic", "title", "body", "score", "delivery",
        "score_parts"]


def _key(a: store.Alert) -> str:
    """Stable across demo rebuilds (alert ids are not): company + ref + rule."""
    return f"{a.company_id}|{a.ref_type}|{a.title}|{a.created_at:%Y-%m-%d}|{a.rule_id}"


def _split(key: str) -> str:
    return "test" if int(hashlib.sha256(key.encode()).hexdigest(), 16) % 2 else "tuning"


def export() -> int:
    db = demo_db_path(get_settings())
    if not db.exists():
        raise SystemExit(f"no demo workspace at {db}: build it with python -m rivalwatch.demo.seed (offline)")
    sessions = store.make_session_factory(f"sqlite:///{db.as_posix()}")
    old = {r["key"]: r for r in _read()}
    rows = []
    with sessions() as s:
        names = {c.id: c.name for c in s.scalars(select(store.Company))}
        for a in s.scalars(select(store.Alert).order_by(store.Alert.created_at, store.Alert.id)):
            k = _key(a)
            rows.append({"key": k, "split": _split(k), "label": (old.get(k) or {}).get("label", ""), "alert_id": a.id,
                         "created_at": a.created_at.isoformat(), "company": names.get(a.company_id, ""),
                         "topic": a.topic or "", "title": a.title, "body": a.body[:300].replace("\n", " | "),
                         "score": a.score, "delivery": a.delivery or "", "score_parts": json.dumps(a.score_parts)})
    with CSV_PATH.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, COLS)
        w.writeheader()
        w.writerows(rows)
    kept = sum(1 for r in rows if r["label"])
    print(f"{len(rows)} candidate alerts -> {CSV_PATH} ({kept} existing labels kept)")
    return len(rows)


def _read() -> list[dict]:
    if not CSV_PATH.exists():
        return []
    with CSV_PATH.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _ndcg(labels: list[str], k: int) -> float | None:
    gains = [GAIN[x] for x in labels]
    ideal = sorted(gains, reverse=True)
    dcg = sum(g / math.log2(i + 2) for i, g in enumerate(gains[:k]))
    idcg = sum(g / math.log2(i + 2) for i, g in enumerate(ideal[:k]))
    return round(dcg / idcg, 3) if idcg else None


def _metrics(rows: list[dict], order: str) -> dict:
    ranked = sorted(rows, key=lambda r: (-(float(r["score"] or 0)), r["created_at"])) if order == "score" \
        else sorted(rows, key=lambda r: r["created_at"], reverse=True)
    labels = [r["label"] for r in ranked]
    top5 = labels[:5]
    pushed = [r for r in rows if (r["delivery"] == "immediate" if order == "score" else True)]
    want = [r for r in rows if r["label"] == "interrupt"]
    return {"precision_at_5": round(sum(x == "interrupt" for x in top5) / len(top5), 3) if top5 else None,
            "ndcg_at_10": _ndcg(labels, 10),
            "interruption_rate": round(len(pushed) / len(rows), 3) if rows else None,
            "interrupt_recall": round(sum(r["label"] == "interrupt" for r in pushed) / len(want), 3) if want else None,
            "unwanted_interruptions": sum(r["label"] == "ignore" for r in pushed)}


def score(split: str = "test") -> dict:
    rows = _read()
    if not rows:
        raise SystemExit(f"{CSV_PATH} not found: run `export` first")
    by = {d: sum(r["delivery"] == d for r in rows) for d in ("immediate", "digest", "inbox")}
    out: dict = {"candidates": len(rows), "delivery": by,
                 "volume": {"baseline_pushed": len(rows), "ranked_pushed": by["immediate"],
                            "interruption_rate_ranked": round(by["immediate"] / len(rows), 3)},
                 "labelled": sum(1 for r in rows if r["label"] in LABELS)}
    bad = sorted({r["label"] for r in rows if r["label"] and r["label"] not in LABELS})
    if bad:
        raise SystemExit(f"unknown labels {bad}: use {LABELS}")
    test = [r for r in rows if r["split"] == split and r["label"] in LABELS]
    if not test:
        out["ranking"] = f"no human labels on the {split} split yet: only alert volume is reported"
    else:
        out["ranking"] = {"split": split, "n": len(test), "ranked": _metrics(test, "score"),
                          "baseline_rules": _metrics(test, "recent")}
    RESULTS.write_text(json.dumps(out, indent=2), "utf-8")
    print(json.dumps(out, indent=2))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["export", "score"])
    ap.add_argument("--split", choices=["tuning", "test"], default="test")
    a = ap.parse_args()
    export() if a.cmd == "export" else score(a.split)


if __name__ == "__main__":
    main()
