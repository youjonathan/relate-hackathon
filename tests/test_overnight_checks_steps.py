"""The demo steps that show a part and their tests run inside the pending merge (second half of `overnight/checks.py`)."""

import subprocess
from pathlib import Path

import pytest

from gatekeeper import demotests
from gatekeeper.overnight import checks, merge
from test_demo_tests_cli import CAL, MATCHING, S1, S2, make_demo, world  # noqa: F401  (world: a fixture)
from test_overnight_checks import COMMIT, branch_with, git, make_repo

OPEN = "Open the calendar"


@pytest.fixture(autouse=True)
def no_keychain(monkeypatch):
    monkeypatch.setattr(merge.safety, "stored_token", lambda: None)
    monkeypatch.setattr(merge.safety, "key_texts", lambda copy, config=None: [])


def step(n, step_id=S1, title=OPEN):
    return {"id": step_id, "n": n, "title": title}


def plan_of(*pairs, test_cmd=None):
    return checks.StepPlan(runs=[(s, demotests.Test(s["id"], run, limit)) for s, run, limit in pairs], test_cmd=test_cmd)


def project_with(tmp_path, text):
    project = tmp_path / "project"
    (project / "demo-tests").mkdir(parents=True)
    if text is not None:
        (project / "demo-tests" / "tests.toml").write_text(text, encoding="utf-8")
    return project


# ---- demo_steps ----------------------------------------------------------------------------

def test_demo_steps_returns_only_the_steps_that_show_the_part_in_order(world):
    make_demo(world, [(S1, [CAL], "Open the calendar"), (S2, [MATCHING], "See the shift tables"),
                      ("demostep-laptop-s3", [CAL, MATCHING], "Compare both")])
    assert checks.demo_steps(world.laptop, CAL, None) == [
        {"id": S1, "n": 1, "title": "Open the calendar"}, {"id": "demostep-laptop-s3", "n": 3, "title": "Compare both"}]
    assert checks.demo_steps(world.laptop, MATCHING, None) == [
        {"id": S2, "n": 2, "title": "See the shift tables"}, {"id": "demostep-laptop-s3", "n": 3, "title": "Compare both"}]
    assert checks.demo_steps(world.laptop, "choice-laptop-nothing", None) == []


def test_a_copy_with_no_demo_raises_a_quiet_check_error(world):
    gk = world.open(world.laptop)
    world.close_all()
    with pytest.raises(checks.CheckError) as raised:
        checks.demo_steps(world.laptop, CAL, None)
    assert raised.value.quiet is True


def test_a_folder_that_is_no_copy_raises_a_check_error_with_a_line(tmp_path):
    with pytest.raises(checks.CheckError) as raised:
        checks.demo_steps(tmp_path / "nothing", CAL, None)
    assert str(raised.value) and raised.value.quiet is False


# ---- step_plan -----------------------------------------------------------------------------

def test_step_plan_holds_the_test_of_each_step_that_shows_the_part(world, tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "demo_tests")
    make_demo(world)
    project = project_with(tmp_path, f'[steps."{S1}"]\nrun = "true"\nlimit = 30\n')
    plan = checks.step_plan(world.laptop, project, CAL, None, "pytest")
    assert plan.notes == [] and [(s["id"], t.run) for s, t in plan.runs] == [(S1, "true")]
    assert plan.test_cmd == "pytest" and plan.copy == world.laptop


def test_step_plan_counts_a_step_served_only_by_the_catch_all_table(world, tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "demo_tests")
    make_demo(world)
    project = project_with(tmp_path, '[steps."*"]\nrun = "true"\nlimit = 30\n')
    plan = checks.step_plan(world.laptop, project, CAL, None, "pytest")
    assert plan.notes == [] and plan.runs and all(t.run == "true" and t.step == s["id"] for s, t in plan.runs)


def test_step_plan_says_when_the_switch_is_off(world, tmp_path, demo_tests_off):
    make_demo(world)
    plan = checks.step_plan(world.laptop, project_with(tmp_path, None), CAL, None, None)
    assert plan.runs == [] and plan.notes == [
        {"kind": "note", "passed": None, "line": "the demo tests are switched off here, so no demo step test was run"}]


def test_step_plan_says_when_there_is_no_tests_file(world, tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "demo_tests")
    make_demo(world)
    plan = checks.step_plan(world.laptop, project_with(tmp_path, None), CAL, None, None)
    assert plan.runs == [] and [n["line"] for n in plan.notes] == [
        "demo step 1 (“Open the background saver”) shows this part but this project has no demo-tests/tests.toml, so its test was not run"]
    assert all(n["kind"] == "note" and n["passed"] is None for n in plan.notes)


def test_step_plan_says_when_a_step_has_no_table(world, tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "demo_tests")
    make_demo(world)
    plan = checks.step_plan(world.laptop, project_with(tmp_path, f'[steps."{S2}"]\nrun = "true"\n'), CAL, None, None)
    assert plan.runs == [] and [n["line"] for n in plan.notes] == [
        "demo step 1 (“Open the background saver”) has no test in demo-tests/tests.toml"]


def test_step_plan_says_when_the_tests_file_cannot_be_read(world, tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "demo_tests")
    make_demo(world)
    plan = checks.step_plan(world.laptop, project_with(tmp_path, "this is [not toml"), CAL, None, None)
    assert plan.runs == [] and len(plan.notes) == 1 and "not valid TOML" in plan.notes[0]["line"]


def test_step_plan_has_no_note_when_no_step_shows_the_part_or_there_is_no_demo(world, tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "demo_tests")
    project = project_with(tmp_path, None)
    world.open(world.laptop)
    world.close_all()
    plan = checks.step_plan(world.laptop, project, CAL, None, None)  # no demo at all
    assert plan.runs == [] and plan.notes == []
    make_demo(world)
    plan = checks.step_plan(world.laptop, project, "choice-laptop-nothing", None, None)  # no step shows it
    assert plan.runs == [] and plan.notes == []


# ---- StepPlan.run --------------------------------------------------------------------------

def test_a_passing_step_and_a_failing_step_make_results_and_fill_the_log(tmp_path):
    plan = plan_of((step(1), "echo fine-output", 30), (step(2, S2, "See the tables"), "echo bad-line; exit 3", 30))
    log = tmp_path / "t.log"
    got = plan.run(tmp_path, log, None)
    assert [r["kind"] for r in got] == ["step", "step"]
    a, b = got
    assert (a["step"], a["n"], a["title"], a["passed"], a["result"], a["exit_code"]) == (S1, 1, OPEN, True, "passed", "")
    assert a["line"] == f"demo step 1 (“{OPEN}”): its test passed in {a['seconds']} s" and isinstance(a["seconds"], float)
    assert (b["passed"], b["result"]) == (False, "failed")
    assert b["line"] == "the test of demo step 2 (“See the tables”) failed: bad-line"
    text = log.read_text()
    assert "$ echo fine-output" in text and "fine-output" in text and "bad-line" in text
    assert checks.failing_lines(got) == [b["line"]] and checks.count_passed(got) == 1


def test_a_failing_step_with_no_output_has_no_colon(tmp_path):
    got = plan_of((step(1), "exit 1", 30)).run(tmp_path, tmp_path / "t.log", None)
    assert got[0]["line"] == f"the test of demo step 1 (“{OPEN}”) failed"


def test_a_step_that_runs_past_its_limit_is_timed_out(tmp_path):
    got = plan_of((step(1), "sleep 5", 1)).run(tmp_path, tmp_path / "t.log", None)
    assert (got[0]["passed"], got[0]["result"]) == (False, "timed out")
    assert got[0]["line"] == f"the test of demo step 1 (“{OPEN}”) ran past its limit of 1 s"


def test_a_step_with_the_run_test_command_is_not_run_again(tmp_path):
    plan = plan_of((step(1), "  touch marker.txt  ", 30), test_cmd="touch marker.txt")
    got = plan.run(tmp_path, tmp_path / "t.log", None)
    assert not (tmp_path / "marker.txt").exists()
    assert (got[0]["passed"], got[0]["result"]) == (True, "same as the test command")
    assert got[0]["line"] == f"demo step 1 (“{OPEN}”): its test is the run's test command, which passed"


def test_the_step_and_checkout_reach_the_command_and_a_long_title_is_cut(tmp_path):
    long = "x" * 100
    plan = plan_of((step(1, S1, long), 'echo "$DEMO_TEST_STEP|$DEMO_TEST_CHECKOUT|$CI|$RELATE_NO_BROWSER" > env.txt', 30))
    got = plan.run(tmp_path, tmp_path / "t.log", None)
    assert (tmp_path / "env.txt").read_text().strip() == f"{S1}|{tmp_path}|1|1"
    assert "x" * 60 in got[0]["line"] and "x" * 61 not in got[0]["line"]


def test_notes_come_first_and_a_note_is_never_a_fail(tmp_path):
    note = {"kind": "note", "passed": None, "line": "something"}
    plan = plan_of((step(1), "true", 30))
    plan.notes.append(note)
    got = plan.run(tmp_path, tmp_path / "t.log", None)
    assert got[0] == note and got[1]["kind"] == "step" and checks.passed(got)


# ---- through the merge ---------------------------------------------------------------------

def test_a_failing_step_test_keeps_the_merge_out_and_its_line_is_the_reason(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    before = git("rev-parse", "HEAD", cwd=repo).strip()
    plan = plan_of((step(1), "test -f b.txt && echo found-b && exit 1", 30), test_cmd="true")
    got = merge.try_merge(repo, "h1", "true", 5, tmp_path / "t.log", more_checks=plan.run)
    line = f"the test of demo step 1 (“{OPEN}”) failed: found-b"
    assert got["merged"] is False and got["reason"] == line and got["checks_failed"] is True
    assert got["checks"][0]["line"] == line
    assert git("rev-parse", "HEAD", cwd=repo).strip() == before and git("status", "--porcelain", cwd=repo).strip() == ""
    ok = plan_of((step(1), "test -f b.txt", 30), test_cmd="true")
    got = merge.try_merge(repo, "h1", "true", 5, tmp_path / "t2.log", more_checks=ok.run)
    assert got["merged"] is True and got["checks"][0]["passed"] is True
