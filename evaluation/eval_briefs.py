"""Decision-brief gate evaluation (Increment C). Real Gemini only: a fake LLM's briefs say nothing about the gate.

  python -m evaluation.eval_briefs --count            # offline: how many blind moves get a brief (cost estimate)
  python -m evaluation.eval_briefs --draws 3          # Gemini: per draw, one brief per gate-passed blind move

Moves come from the deterministic rule engine on the blind tier-2 world (no LLM), so only the brief varies by draw.
Metrics per draw: gate pass rate = kept lines / proposed lines (dropped = uncited, intent claim or directive),
citation precision = valid citations / all citations, and how many briefs fell back to the rule template.
Reported as their own rows: this is not a move-detection metric.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from sqlalchemy import select

from rivalwatch import move_brief, moves, store
from rivalwatch.config import get_settings

from .eval_tier2 import _build_world, moves_gt
from .evaluate import aggregate, load_tuned, make_llm


class ModelUnavailable(RuntimeError):
    pass


MAX_ATTEMPTS = 4  # per call: waits ~2s, 4s, 8s, then the run stops (calls already made stay cached)
OUT = Path(__file__).parent / "results.briefs.json"
SPLIT = "blind"


def _world(tag: str):
    sessions, companies, _, db = _build_world(SPLIT, None, load_tuned(), tag)
    with sessions() as s:
        for cid in companies.values():
            moves.detect(s, None, cid)
    return sessions, db


def _move_ids(sessions) -> list[int]:
    with sessions() as s:
        return list(s.scalars(select(store.Move.id).where(store.Move.gate_passed.is_(True)).order_by(store.Move.id)))


def one_draw(llm, d: int) -> dict:
    llm.draw = d
    sessions, db = _world(f"briefs-d{d}")
    kept = dropped = cites = valid = 0
    sources, reasons = Counter(), Counter()
    with sessions() as s:
        for mid in _move_ids(sessions):
            b = move_brief.build(s, s.get(store.Move, mid), llm)
            if str((b["meta"] or {}).get("error") or "").startswith("model call failed"):
                # Circuit breaker: an API failure (e.g. prolonged 503 overload) must not be scored as a rule fallback.
                raise ModelUnavailable(f"draw {d}, move {mid}: {b['meta']['error']}")
            sources[b["source"]] += 1
            if g := b["gate"]:
                kept += g["kept"]
                dropped += len(g["dropped"])
                cites += g["citations"]
                valid += g["valid_citations"]
                reasons.update(x["reason"].split(":")[0] for x in g["dropped"])
    return {"briefs": sum(sources.values()), "llm_briefs": sources["llm+gate"], "rule_fallbacks": sources["rules"],
            "lines_proposed": kept + dropped, "lines_dropped": dropped,
            "gate_pass_rate": round(kept / (kept + dropped), 4) if kept + dropped else None,
            "citation_precision": round(valid / cites, 4) if cites else None,
            "dropped_by_reason": dict(reasons), "eval_db": str(db)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", action="store_true", help="offline: count briefs a run would make, then stop")
    ap.add_argument("--draws", type=int, default=3)
    a = ap.parse_args()
    if not moves_gt(SPLIT)["companies"]:
        raise SystemExit("no blind moves GT")
    if a.count:
        n = len(_move_ids(_world("briefs-count")[0]))
        print(f"{n} blind moves -> {n * a.draws} Gemini calls for {a.draws} draws (up to 2x with retries)")
        return
    llm = make_llm("gemini", get_settings())
    if getattr(llm, "provider", "") != "gemini":
        raise SystemExit("real Gemini only (set GEMINI_API_KEY)")
    llm.max_attempts = MAX_ATTEMPTS
    per = []
    try:
        for d in range(a.draws):
            per.append(one_draw(llm, d))
    except ModelUnavailable as e:
        raise SystemExit(f"stopped: Gemini unavailable ({e}); {len(per)}/{a.draws} draws complete, nothing written. "
                         f"llm_stats={llm.stats}. Re-run later: finished calls are cached.") from None
    out = {"split": SPLIT, "prompt_version": move_brief.VERSION, "model_id": llm.model_id, "provider": llm.provider,
           "draws": a.draws, "llm_stats": llm.stats, "per_draw": per, "aggregate": aggregate(per)}
    OUT.write_text(json.dumps(out, indent=2), "utf-8")
    print(json.dumps(out["aggregate"], indent=2))


if __name__ == "__main__":
    main()
