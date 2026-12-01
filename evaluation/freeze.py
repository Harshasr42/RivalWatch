"""Blind-set freeze: SHA-256 manifest over every blind fixture file + the blind ground-truth entries.

  python -m evaluation.freeze --write    # once, when the blind set is authored (before any Sprint 2 tuning)
  python -m evaluation.freeze            # verify; evaluate.py --split blind refuses to run if this fails
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from . import gt

BLIND = Path(__file__).parent / "fixtures" / "blind"
MANIFEST = BLIND / "MANIFEST.sha256"


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def compute() -> dict[str, str]:
    out = {}
    for p in sorted(BLIND.rglob("*")):
        if p.is_file() and p != MANIFEST:
            out[p.relative_to(BLIND).as_posix()] = _sha(p.read_bytes().replace(b"\r\n", b"\n"))
    raw = json.loads(gt.GT_PATH.read_text("utf-8"))["pages"]
    entries = [e for e in raw if e["split"] == "blind"]
    out["<ground_truth.json split=blind>"] = _sha(json.dumps(entries, sort_keys=True).encode())
    return out


def verify() -> list[str]:
    """Returns the list of problems (empty = frozen set intact)."""
    if not MANIFEST.exists():
        return ["MANIFEST.sha256 missing"]
    want = dict(line.split("  ", 1)[::-1] for line in MANIFEST.read_text("utf-8").splitlines() if line.strip())
    have = compute()
    probs = [f"changed: {k}" for k in want if k in have and have[k] != want[k]]
    probs += [f"missing: {k}" for k in want if k not in have]
    probs += [f"added: {k}" for k in have if k not in want]
    return probs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    if ap.parse_args().write:
        MANIFEST.write_text("".join(f"{h}  {k}\n" for k, h in compute().items()), "utf-8", newline="\n")
        print(f"wrote {MANIFEST}")
        return
    probs = verify()
    print("blind set intact" if not probs else "\n".join(probs))
    sys.exit(1 if probs else 0)


if __name__ == "__main__":
    main()
