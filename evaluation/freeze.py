"""Blind-set freeze: SHA-256 manifest over every fixture file of a blind split + its ground-truth entries.

  python -m evaluation.freeze [--split blind|blind2] --write   # once, when the set is authored (before any tuning)
  python -m evaluation.freeze [--split blind|blind2]           # verify; evaluate.py refuses a blind split that fails
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from . import gt

FIXTURES = Path(__file__).parent / "fixtures"
SPLITS = ("blind", "blind2")


def manifest(split: str = "blind") -> Path:
    return FIXTURES / split / "MANIFEST.sha256"


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def compute(split: str = "blind") -> dict[str, str]:
    root, out = FIXTURES / split, {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and p != manifest(split):
            out[p.relative_to(root).as_posix()] = _sha(p.read_bytes().replace(b"\r\n", b"\n"))
    raw = json.loads(gt.GT_PATH.read_text("utf-8"))["pages"]
    entries = [e for e in raw if e["split"] == split]
    out[f"<ground_truth.json split={split}>"] = _sha(json.dumps(entries, sort_keys=True).encode())
    return out


def verify(split: str = "blind") -> list[str]:
    """Returns the list of problems (empty = frozen set intact)."""
    if not manifest(split).exists():
        return [f"{split}/MANIFEST.sha256 missing"]
    want = dict(line.split("  ", 1)[::-1] for line in manifest(split).read_text("utf-8").splitlines() if line.strip())
    have = compute(split)
    probs = [f"changed: {k}" for k in want if k in have and have[k] != want[k]]
    probs += [f"missing: {k}" for k in want if k not in have]
    probs += [f"added: {k}" for k in have if k not in want]
    return probs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=SPLITS, default="blind")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    if args.write:
        if manifest(args.split).exists():
            sys.exit(f"{manifest(args.split)} exists: a frozen set is never re-frozen")
        manifest(args.split).write_text("".join(f"{h}  {k}\n" for k, h in compute(args.split).items()), "utf-8",
                                        newline="\n")
        print(f"wrote {manifest(args.split)}")
        return
    probs = verify(args.split)
    print(f"{args.split} set intact" if not probs else "\n".join(probs))
    sys.exit(1 if probs else 0)


if __name__ == "__main__":
    main()
