"""Evaluation trust status, shared by the report generator (evaluation/report.py) and GET /evaluation: is the ground truth
signed off, and was a results file generated on the prompt/schema version the code ships today? Never infers approval."""
from __future__ import annotations

import re
from pathlib import Path

from .schema import PROMPT_VERSION, SCHEMA_VERSION

SIGNOFF_DOC = "GROUND_TRUTH_REVIEW.md"


def signoff_status(eval_dir: Path) -> dict:
    """Ground-truth sign-off as written in GROUND_TRUTH_REVIEW.md (the single source of truth).

    Approval is never inferred: an unreadable file or a missing sign-off section counts as not signed off."""
    try:
        text = (eval_dir / SIGNOFF_DOC).read_text("utf-8")
    except OSError as exc:
        return {"readable": False, "error": str(exc), "reviewers": 0, "reviewers_total": 0, "rows": 0, "rows_total": 0}
    section = text.split("## Sign-off", 1)[1] if "## Sign-off" in text else ""
    boxes = re.findall(r"^- \[( |x|X)\] ", section, flags=re.M)
    # Per-page table rows look like `| ledgerly/home | tuning | ☐ | … | <initials / date> | <notes> |`.
    rows = [ln.split("|") for ln in text.splitlines() if re.match(r"\|\s*\w+/\w+", ln)]
    return {"readable": True, "error": None, "reviewers": sum(b != " " for b in boxes), "reviewers_total": len(boxes),
            "rows": sum(len(c) > 10 and bool(c[9].strip()) for c in rows), "rows_total": len(rows)}


def signoff_complete(s: dict) -> bool:
    return (s["readable"] and s["reviewers_total"] > 0 and s["reviewers"] == s["reviewers_total"]
            and s["rows_total"] > 0 and s["rows"] == s["rows_total"])  # every reviewer ticked AND every page row reviewed


def evaluation_status(eval_dir: Path, results: dict) -> dict:
    """What the Evaluation page must say next to the numbers: sign-off state and whether they match the shipped code."""
    s = signoff_status(eval_dir)
    generated = (results.get("prompt_version"), results.get("schema_version"))
    return {"signoff": {**s, "complete": signoff_complete(s), "doc": SIGNOFF_DOC},
            "generated_on": {"prompt_version": generated[0], "schema_version": generated[1]},
            "current": {"prompt_version": PROMPT_VERSION, "schema_version": SCHEMA_VERSION},
            "stale": generated != (PROMPT_VERSION, SCHEMA_VERSION)}
