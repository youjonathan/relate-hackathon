"""The morning summary's reports (switch `part_reports`): the same records Talk reads, one line each, newest first, the full text
under each; with the switch off the summary is as it was. A real running `up` holds the plan; stand-ins only otherwise."""

import json

import pytest

from gatekeeper import partreport
from gatekeeper.overnight import layout, summary
from gatekeeper.pagedata import PageData
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_giveback import one_copy
from test_handout_records import CAL, SIGNIN, world  # noqa: F401  (the `world` fixture)
from test_overnight_summary import CAL as CAL_PART, REM, add_helper, make_run, stand_ins  # noqa: F401  (fixture)

BRANCH = "overnight/r1/01-cal"


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list,part_reports")


def saved_of(copy, rid):
    data = PageData(copy)
    try:
        return partreport.as_saved(partreport.get(data, rid))
    finally:
        data.close()


def run_with_reports(tmp_path, world, ups):  # noqa: F811
    """Four helpers: a report in the plan (done) whose saved copy is stale, one in the plan (failed), one saved with no id
    (given back, the newest), and one with no report."""
    one_copy(world, ups)
    done = partreport.record(world.laptop, part=CAL, end="done", text="# Calendar\n\nDone: the month grid.\n\n- next: reminders",
                             branch=BRANCH, commit="abc1234", tests="3 passed", title="Calendar view")
    failed = partreport.record(world.laptop, part=SIGNIN, end="failed", text="Stopped early.", branch=BRANCH + "b",
                               commit="def5678", tests="", title="Reminder texts")
    run = make_run(tmp_path, copy=str(world.laptop))
    add_helper(run, 1, CAL_PART, report=dict(saved_of(world.laptop, done), text="STALE"))
    add_helper(run, 2, REM, report=saved_of(world.laptop, failed))
    given = dict(saved_of(world.laptop, failed), id=None, end="given-back", at="2999-01-01T00:00:00Z", title="Later part",
                 text="Gave it back.\nSecond line.", commit="9999999", tests="2 failed")
    add_helper(run, 3, {"id": "p-x", "title": "Later part"}, report=given)
    add_helper(run, 4, {"id": "p-y", "title": "No report"})
    return run, done, failed


def test_the_summary_lists_each_report_newest_first_with_its_text(tmp_path, stand_ins, world, ups, on):  # noqa: F811
    run, done, failed = run_with_reports(tmp_path, world, ups)
    s = summary.build(run)
    r = s["reports"]
    data = PageData(world.laptop)
    try:
        plan = partreport.every(data)   # what Talk reads: newest first (the two are recorded in the same second, so ties go by id)
    finally:
        data.close()
    assert sorted([done, failed], reverse=True) == [x["id"] for x in plan] or plan[0]["at"] > plan[1]["at"]
    assert [x["id"] for x in r] == [None] + [x["id"] for x in plan]
    assert [x["end"] for x in r] == ["given-back"] + [x["end"] for x in plan] and {x["end"] for x in r} == {"given-back", "failed", "done"}
    assert [x["n"] for x in r] == [3] + [{done: 1, failed: 2}[x["id"]] for x in plan]
    assert [x["in_plan"] for x in r] == [False, True, True]
    by_id = {x["id"]: x for x in r}
    assert by_id[done]["text"].startswith("# Calendar") and "STALE" not in by_id[done]["text"]   # the plan's words, not the stale copy
    assert r[0]["text"] == "Gave it back.\nSecond line."
    assert set(r[0]) >= {"id", "n", "end", "by", "line", "title", "part", "branch", "commit", "tests", "text", "in_plan"}
    assert [x["line"] for x in r[1:]] == [partreport.line(x) for x in plan]   # the lines Talk shows
    text = summary.as_text(s)
    lines = text.split("\n")
    assert next(i for i, l in enumerate(lines) if l.startswith("Run ")) < lines.index("Reports") < lines.index("Waiting for you")
    assert [l for l in lines if l.startswith("- ") and "“" in l] == [f"- {x['line']}" for x in r]
    assert "    Gave it back.\n    Second line.\n    Branch overnight/r1/01-calb, last commit 9999999; last tests: 2 failed" in text
    assert ("    # Calendar\n\n    Done: the month grid.\n\n    - next: reminders\n"
            "    Branch overnight/r1/01-cal, last commit abc1234; last tests: 3 passed") in text
    assert "last tests: none ran" in text   # the failed report ran no tests
    assert text.index(r[0]["line"]) < text.index(r[1]["line"]) < text.index(r[2]["line"])


def test_an_unreadable_plan_leaves_the_saved_copy_and_no_tests_says_none_ran(tmp_path, stand_ins, on):
    run = make_run(tmp_path)   # the copy folder does not exist: the plan cannot be read
    saved = partreport.as_saved({"id": "partreport-x-0123456789abcdef", "at": "2026-12-05T10:00:00Z", "end": "done",
                                 "by": "program", "title": "T", "branch": "b", "commit": "c1", "tests": "",
                                 "text": "Words.", "part": "p-cal"})
    add_helper(run, 1, CAL_PART, report=saved)
    s = summary.build(run)
    [r] = s["reports"]
    assert r["in_plan"] is False and r["text"] == "Words." and r["id"] == saved["id"]
    assert "    Branch b, last commit c1; last tests: none ran" in summary.as_text(s)


def test_no_reports_means_no_section(tmp_path, stand_ins, on):
    run = make_run(tmp_path)
    add_helper(run, 1, CAL_PART)
    s = summary.build(run)
    assert s["reports"] == [] and "Reports" not in summary.as_text(s).split("\n")


def test_with_the_switch_off_the_summary_is_as_it_was(tmp_path, stand_ins, part_reports_off):
    run = make_run(tmp_path)
    saved = partreport.as_saved({"id": None, "at": "2026-12-05T10:00:00Z", "end": "done", "by": "program", "title": "T",
                                 "branch": "b", "commit": "c1", "tests": "1 passed", "text": "Words.", "part": "p-cal"})
    add_helper(run, 1, CAL_PART, report=saved)
    add_helper(run, 2, REM)
    s = summary.build(run)
    assert "reports" not in s
    text = summary.as_text(s)
    assert "Reports" not in text.split("\n") and "Words." not in text
    path = run.helper(1).record   # the same run with no report saved gives the same JSON and text
    rec = json.loads(path.read_text())
    rec.pop("report")
    layout.write_json(path, rec)
    plain = summary.build(run)
    assert json.dumps(plain, sort_keys=True) == json.dumps(s, sort_keys=True) and summary.as_text(plain) == text
