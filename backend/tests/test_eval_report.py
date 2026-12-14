"""Evaluation report guards: sign-off is read from the checklist, never inferred; stale runs are flagged; timing is honest."""

import json

from evaluation.report import _status_block, _timing_line
from fastapi.testclient import TestClient

from rivalwatch.api import create_app
from rivalwatch.config import Settings
from rivalwatch.eval_status import SIGNOFF_DOC, evaluation_status, signoff_complete, signoff_status
from rivalwatch.schema import PROMPT_VERSION, SCHEMA_VERSION

ROW = "| {page} | blind | ☐ | ☐ | n/a | ☐ | ☐ | ☐ | {who} | |"


def _doc(tmp_path, reviewers, rows):
    lines = [
        "# Ground-truth review checklist",
        "",
        "| Page id | Split | 1 | 2 | 3 | 4 | 5 | 6 | Reviewer initials / date | Notes |",
        "|---|---|---|---|---|---|---|---|---|---|",
        *[ROW.format(page=p, who=w) for p, w in rows],
        "",
        "## Sign-off",
        *[f"- [{'x' if ok else ' '}] {n} — date:" for n, ok in reviewers],
        "",
    ]
    (tmp_path / SIGNOFF_DOC).write_text("\n".join(lines), "utf-8")


def test_signoff_counts_ticked_reviewers_and_reviewed_rows(tmp_path):
    _doc(tmp_path, [("A", True), ("B", False), ("C", False)], [("s/home", "AB 1 Dec"), ("s/pricing", ""), ("s/careers", "")])
    s = signoff_status(tmp_path)
    assert (s["reviewers"], s["reviewers_total"], s["rows"], s["rows_total"]) == (1, 3, 1, 3)
    assert not signoff_complete(s)


def test_signoff_complete_only_when_every_reviewer_signed_and_every_row_reviewed(tmp_path):
    _doc(tmp_path, [("A", True), ("B", True), ("C", True)], [("s/home", "AB")])
    assert signoff_complete(signoff_status(tmp_path))
    _doc(tmp_path, [("A", True), ("B", True), ("C", True)], [("s/home", "AB"), ("s/pricing", "")])  # 3/3 reviewers, 1/2 rows
    assert not signoff_complete(signoff_status(tmp_path))


def test_missing_or_sectionless_checklist_is_never_signed_off(tmp_path):
    s = signoff_status(tmp_path)  # file does not exist
    assert not s["readable"] and not signoff_complete(s)
    (tmp_path / SIGNOFF_DOC).write_text("# no sign-off section here\n", "utf-8")
    assert not signoff_complete(signoff_status(tmp_path))


def test_stale_prompt_version_is_flagged_and_current_is_not(tmp_path):
    _doc(tmp_path, [("A", False)], [])
    stale = {"prompt_version": "p0", "schema_version": "s0"}
    fresh = {"prompt_version": PROMPT_VERSION, "schema_version": SCHEMA_VERSION}
    text = "\n".join(_status_block(tmp_path, [("Blind", stale), ("Dev", fresh)]))
    assert "STALE — Blind" in text and "STALE — Dev" not in text
    assert "NOT YET QUOTABLE" in text


def test_evaluation_status_reports_staleness_and_signoff(tmp_path):
    _doc(tmp_path, [("A", True), ("B", False)], [])
    stale = evaluation_status(tmp_path, {"prompt_version": "p0", "schema_version": "s0"})
    assert stale["stale"] is True and stale["generated_on"] == {"prompt_version": "p0", "schema_version": "s0"}
    sign = stale["signoff"]
    assert sign["complete"] is False and (sign["reviewers"], sign["reviewers_total"]) == (1, 2)
    fresh = evaluation_status(tmp_path, {"prompt_version": PROMPT_VERSION, "schema_version": SCHEMA_VERSION})
    assert fresh["stale"] is False and fresh["current"] == {"prompt_version": PROMPT_VERSION, "schema_version": SCHEMA_VERSION}


def test_evaluation_route_carries_the_status(tmp_path):
    settings = Settings(_env_file=None, data_dir=tmp_path, gemini_api_key="")
    body = TestClient(create_app(settings, start_scheduler=False, use_env_llm=False)).get("/evaluation").json()
    assert body["available"] is True
    r, s = body["results"], body["status"]
    assert s["stale"] == ((r["prompt_version"], r["schema_version"]) != (PROMPT_VERSION, SCHEMA_VERSION))
    assert s["signoff"]["complete"] == signoff_complete(s["signoff"])
    assert s["generated_on"] == {"prompt_version": r["prompt_version"], "schema_version": r["schema_version"]}


def test_timing_comes_from_per_draw_and_missing_is_reported_not_zero():
    r = {
        "llm_stats": {"cache_hits": 7},
        "per_draw": [
            {"end_to_end": {"time_per_page": {"with_model_call": {"n": 4, "mean_ms": 1000}}}},
            {"end_to_end": {"time_per_page": {"with_model_call": {"n": 4, "mean_ms": 3000}}}},
        ],
    }
    line = _timing_line(r)
    assert "2000 ms" in line and "1000–3000" in line and "7 in this run" in line
    assert (
        _timing_line({"llm_stats": {}, "per_draw": [{"end_to_end": {}}]})
        == "Mean time per page: not recorded in the results file."
    )


def test_benchmark_json_roundtrips_through_markdown_without_a_model_call():
    from evaluation.run_benchmark import EVAL_DIR, markdown

    r = json.loads((EVAL_DIR / "benchmark.json").read_text("utf-8"))
    assert "## Ground-truth sign-off" in markdown(r)
