"""Evaluation report guards: sign-off is read from the checklist, never inferred; stale runs are flagged; timing is honest."""

import json

from evaluation.report import SIGNOFF_DOC, _current_versions, _status_block, _timing_line, signoff_complete, signoff_status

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


def test_signoff_complete_only_when_every_reviewer_signed(tmp_path):
    _doc(tmp_path, [("A", True), ("B", True), ("C", True)], [("s/home", "AB")])
    assert signoff_complete(signoff_status(tmp_path))


def test_missing_or_sectionless_checklist_is_never_signed_off(tmp_path):
    s = signoff_status(tmp_path)  # file does not exist
    assert not s["readable"] and not signoff_complete(s)
    (tmp_path / SIGNOFF_DOC).write_text("# no sign-off section here\n", "utf-8")
    assert not signoff_complete(signoff_status(tmp_path))


def test_stale_prompt_version_is_flagged_and_current_is_not(tmp_path):
    _doc(tmp_path, [("A", False)], [])
    cur = _current_versions()
    assert cur is not None
    stale = {"prompt_version": "p0", "schema_version": "s0"}
    fresh = {"prompt_version": cur[0], "schema_version": cur[1]}
    text = "\n".join(_status_block(tmp_path, [("Blind", stale), ("Dev", fresh)]))
    assert "STALE — Blind" in text and "STALE — Dev" not in text
    assert "NOT YET QUOTABLE" in text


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
