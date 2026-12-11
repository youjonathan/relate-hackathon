"""The test results in "Can we demo right now?" (docs/demo-check.md, "Test results"): each step's newest
`TestRun`, what to test again, the state `broken (test failed)`, the `tests` part, `runner_view`, the
command, `./try` and `GET /api/demo`. Copies are built as `test_demo_state.py` builds them (signed demo
steps through the gatekeeper with software passkeys, the gatekeeper's clock replaced); the TestRun items
are written as the laptop's helper writes them, through a slip that grants `demotests.SLIP_LINES`."""

import copy as copylib
import json
import os
import re
import subprocess

import pytest

from gatekeeper import cli, demostate, demotests, keys
from gatekeeper.copy import Copy, install_slip
from test_always_on import ENV, ups  # noqa: F401  (a fixture)
from test_app_writes import Page, free_port
from test_changes import C, HELPER_ALLOW, L, b64
from test_demo_state import (CAL, MATCHING, REPORTS, RUN_AT, S1, S2, S3, S4, V2, clock, demostate as _d,  # noqa: F401
                             put, read, scene, sign_v2, step, states, touch, take, v2_text, world)
from test_demo_statements import sync_both
from test_try import ROOT, try_cmd

assert _d is demostate


@pytest.fixture
def tworld(world):
    """The world, with a second slip for each helper that also grants the demo tests' lines."""
    for name, copy_name in ((L, "laptop"), (C, "cloud")):
        allow = "".join(f'  "{a}",\n' for a in (*HELPER_ALLOW, *demotests.SLIP_LINES))
        data = (f'helper = "{name}"\nversion = 2\nkey = "{b64(world.helper_keys[name][1])}"\ncopy = "{copy_name}"\n'
                f"allow = [\n{allow}]\n").encode()
        for root in (world.laptop, world.cloud):
            install_slip(Copy.open(root), data, keys.sign(world.owner, data))
    return world


def result_of(gk, n, step_id, result="passed", who=L, copy="laptop", **fields):
    """A helper writes a result: the TestRun item (never `at`: the gatekeeper stamps it) and its OF link."""
    item = f"testrun-{copy}-{n}"
    put(gk, who, action="add_item", kind="TestRun", item_id=item, fields={
        "result": result, "commit": "", "dirty": "no", "seconds": "1.5", "exit_code": "0" if result == "passed" else "1",
        "output": "ok", **fields})
    put(gk, who, action="add_link", link="OF", from_id=item, to_id=step_id)
    return item


def tread(gk, **kw):
    return read(gk, tests=True, **kw)


def at(clock, when):
    clock.t = when


# ---- the result of a step --------------------------------------------------------------------

def test_a_step_with_no_result_says_so_and_the_tests_part_counts_nothing(tworld, clock):
    a = tread(scene(tworld, clock))
    assert all(s["test"] is None and s["test_again"] is None for s in a["steps"])
    assert a["tests"] == {"on": True, "line": "0 of 4 steps have a test result: 0 passed, 0 failed, 0 timed out.",
                          "to_test_again": 0, "cannot_see": [
        "A test says what its command returned on that laptop's checkout at that commit, and no more: it is only as good as the test.",
        "A result from another laptop was run on that laptop's checkout, which this laptop cannot see.",
        "Uncommitted work, and work in a commit whose files no task recorded under the step, does not mark a step to test again.",
        "A program on a laptop that can reach that laptop's All-Nighter can record a result it did not get, as for every helper record."]}
    assert demostate.test_lines(a["steps"][0]) == ["No test result yet."]


def test_a_passed_result_is_carried_with_its_words_and_never_makes_a_step_worked(tworld, clock):
    laptop = scene(tworld, clock, runs=())
    at(clock, "2026-11-28T11:21:00Z")
    result_of(laptop, "a1", S1, commit="3f2a9c1e5d7b0a4c8e6f1a2b3c4d5e6f7a8b9c0d", seconds="2.0")
    a = tread(laptop)
    t = step(a, S1)["test"]
    assert t == {"id": "testrun-laptop-a1", "result": "passed", "at": "2026-11-28T11:21:00Z", "laptop": "laptop",
                 "commit": "3f2a9c1e5d7b0a4c8e6f1a2b3c4d5e6f7a8b9c0d", "short": "3f2a9c1", "dirty": False,
                 "seconds": "2.0", "exit_code": "0", "output": "ok",
                 "line": "Test passed at 11:21 on commit 3f2a9c1 on laptop's laptop."}
    assert step(a, S1)["test_again"] == [] and step(a, S1)["state"] == demostate.NEVER_RUN
    assert a["tests"]["line"] == "1 of 4 steps have a test result: 1 passed, 0 failed, 0 timed out."
    assert a["tests"]["to_test_again"] == 0


def test_a_failed_result_breaks_the_step_with_rank_0_and_no_reasons_and_comes_first(tworld, clock):
    laptop = scene(tworld, clock)
    at(clock, "2026-11-28T11:27:00Z")
    result_of(laptop, "a1", S3, "failed", commit="9b8d7e6aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
    a = tread(laptop)
    s = step(a, S3)
    assert (s["state"], s["rank"], s["reasons"]) == (demostate.TEST_FAILED, 0, []) and demostate.TEST_FAILED == "broken (test failed)"
    assert s["test"]["line"] == "Test failed at 11:27 on commit 9b8d7e6 on laptop's laptop (exit 1)."
    assert [x["number"] for x in a["steps"]][0] == 3 and a["steps"][0]["id"] == S3
    assert step(a, S1)["rank"] == 1 and a["tests"]["line"].endswith("0 passed, 1 failed, 0 timed out.")


def test_a_timed_out_result_breaks_the_step_too(tworld, clock):
    laptop = scene(tworld, clock)
    at(clock, "2026-11-28T11:30:00Z")
    result_of(laptop, "a1", S2, "timed out", seconds="60.0", exit_code="", commit="abcdef0123456789abcdef0123456789abcdef01")
    a = tread(laptop)
    assert step(a, S2)["state"] == demostate.TEST_FAILED
    assert step(a, S2)["test"]["line"] == "Test timed out at 11:30 after 60.0 seconds on commit abcdef0 on laptop's laptop."
    assert a["tests"]["line"].endswith("0 passed, 0 failed, 1 timed out.")


def test_a_passing_test_leaves_the_persons_runs_as_they_were(tworld, clock):
    laptop = scene(tworld, clock)
    before = states(tread(laptop))
    result_of(laptop, "a1", S1)
    result_of(laptop, "a2", S3)
    assert states(tread(laptop)) == before


def test_a_cut_and_a_failed_test_keep_broken_by_a_cut_and_carry_the_test(tworld, clock):
    laptop = scene(tworld, clock)
    sign_v2(tworld, laptop, clock, v2_text((REPORTS,)))
    at(clock, "2026-11-28T12:10:00Z")
    result_of(laptop, "a1", S3, "failed")
    s = step(tread(laptop), S3)
    assert s["state"] == demostate.BROKEN and s["reasons"] and s["test"]["result"] == "failed"


def test_the_newest_result_is_the_one_by_at_then_by_the_larger_id(tworld, clock):
    laptop = scene(tworld, clock)
    at(clock, "2026-11-28T11:21:00Z")
    result_of(laptop, "zz", S1, "failed")
    at(clock, "2026-11-28T11:22:00Z")
    result_of(laptop, "aa", S1, "passed")
    assert step(tread(laptop), S1)["test"]["id"] == "testrun-laptop-aa"
    result_of(laptop, "bb", S1, "failed")          # the same time as aa: the larger id wins
    assert step(tread(laptop), S1)["test"]["id"] == "testrun-laptop-bb"
    assert step(tread(laptop), S1)["state"] == demostate.TEST_FAILED


def test_the_laptop_is_read_from_the_id_and_the_line_says_dirty_and_outside_git(tworld, clock):
    laptop = scene(tworld, clock)
    cloud = tworld.open(tworld.cloud)
    sync_both(tworld, laptop, cloud)
    at(clock, "2026-11-28T11:21:00Z")
    result_of(cloud, "k9", S1, who=C, copy="cloud", commit="1234567890abcdef1234567890abcdef12345678", dirty="yes")
    result_of(laptop, "m1", S2, commit="")
    sync_both(tworld, laptop, cloud)
    a = tread(laptop)
    assert step(a, S1)["test"]["laptop"] == "cloud" and step(a, S1)["test"]["dirty"] is True
    assert step(a, S1)["test"]["line"] == ("Test passed at 11:21 on commit 1234567 with uncommitted changes "
                                           "on cloud's laptop.")
    assert step(a, S2)["test"]["short"] == "" and step(a, S2)["test"]["line"] == (
        "Test passed at 11:21 outside git on laptop's laptop.")


def test_a_copy_whose_kinds_have_no_testrun_answers_no_test_for_every_step_and_no_error(world, clock):
    """`world` has no second slip, but the kinds are the same: here the store has TestRun and no item of it."""
    a = tread(scene(world, clock))
    assert all(s["test"] is None and s["test_again"] is None for s in a["steps"])


def test_show_query_lists_the_test_read(tworld, clock):
    a = tread(scene(tworld, clock))
    assert "test_runs" in {q["name"] for q in a["queries"]}


# ---- tests=False is today's answer -------------------------------------------------------------

def test_without_the_switch_the_answer_is_exactly_the_old_one_with_no_new_key(tworld, clock):
    laptop = scene(tworld, clock)
    result_of(laptop, "a1", S1, "failed")
    plain, withkw = read(laptop, now=clock.t), read(laptop, tests=False, now=clock.t)   # one fixed clock: two real-time reads can straddle a second
    assert plain == withkw and "tests" not in plain
    assert all("test" not in s and "test_again" not in s for s in plain["steps"])
    assert states(plain)[S1] != demostate.TEST_FAILED
    assert "test_runs" not in {q["name"] for q in plain["queries"]}
    on = tread(laptop)
    stripped = copylib.deepcopy(on)
    for s in stripped["steps"]:
        del s["test"], s["test_again"]
    del stripped["tests"]
    plain_s, stripped_s = states(plain), states(stripped)
    stripped_s[S1] = plain_s[S1]
    assert stripped_s == plain_s


# ---- test again --------------------------------------------------------------------------------

def test_a_signed_change_after_the_test_is_a_reason_and_one_before_it_is_not(tworld, clock):
    laptop = scene(tworld, clock)
    at(clock, "2026-11-28T11:45:00Z")
    result_of(laptop, "a1", S3)
    sign_v2(tworld, laptop, clock, v2_text((REPORTS,)), when="2026-11-28T12:00:00Z")
    a = tread(laptop)
    s = step(a, S3)
    r = s["test_again"][0]        # Reports and the widget inside it were both dropped
    assert [x["kind"] for x in s["test_again"]] == ["part dropped", "part dropped"]
    assert (r["kind"], r["version"], r["who"], r["at"], r["source"]) == (
        "part dropped", V2, "jonathan", "2026-11-28T12:00:00Z", "the change log")
    assert r["part"]["id"] == REPORTS and demostate.test_lines(s)[1] == (
        "To test again: version version-laptop-v2 dropped Reports (signed by jonathan at 12:00).")
    assert a["tests"]["to_test_again"] == 1 and step(a, S2)["test_again"] is None
    at(clock, "2026-11-28T12:30:00Z")
    result_of(laptop, "a2", S3)                      # a newer result, after the change: nothing to test again
    assert step(tread(laptop), S3)["test_again"] == []


def test_new_work_and_a_new_file_do_not_mark_a_step_to_test_again(tworld, clock):
    laptop = scene(tworld, clock)
    at(clock, "2026-11-28T11:45:00Z")
    result_of(laptop, "a1", S1)
    take(laptop, 2, CAL)
    touch(laptop, "work-laptop-w2", "search.py")
    assert step(tread(laptop), S1)["test_again"] == []


def test_a_result_whose_own_record_is_not_in_the_log_says_so(tworld, clock, tmp_path):
    laptop = scene(tworld, clock)
    result_of(laptop, "a1", S1)
    empty = tmp_path / "empty.jsonl"
    empty.write_text("")
    a = laptop._call(lambda: demostate.demo_state(laptop._store._conn, empty, tests=True))
    [r] = step(a, S1)["test_again"]
    assert r["kind"] == "no record"


def test_two_copies_holding_the_same_records_in_different_orders_give_the_same_answer(tworld, clock):
    laptop = scene(tworld, clock)
    cloud = tworld.open(tworld.cloud)
    sync_both(tworld, laptop, cloud)
    at(clock, "2026-11-28T11:45:00Z")
    result_of(cloud, "c1", S1, "failed", who=C, copy="cloud")        # while apart
    at(clock, "2026-11-28T11:50:00Z")
    result_of(laptop, "l1", S1, "passed")
    sign_v2(tworld, laptop, clock, v2_text((REPORTS,)), when="2026-11-28T12:00:00Z")
    result_of(laptop, "l2", S3, "failed")
    sync_both(tworld, laptop, cloud)
    a, b = tread(laptop), tread(cloud)
    assert a["steps"] == b["steps"] and a["tests"] == b["tests"]
    assert step(a, S1)["test"]["id"] == "testrun-laptop-l1"
    assert [r["kind"] for r in step(a, S1)["test_again"]] == []


# ---- work landed -------------------------------------------------------------------------------

def git(folder, *args, when="2026-11-28T11:00:00Z"):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t", "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when,
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, env=env, check=True)
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path):
    folder = tmp_path / "repo"
    folder.mkdir()
    git(folder, "init", "-q")
    (folder / "watcher.swift").write_text("a\n")
    (folder / "other.py").write_text("a\n")
    git(folder, "add", ".")
    git(folder, "commit", "-q", "-m", "A")
    return folder


def commit_change(folder, name, text, when="2026-11-28T13:00:00Z"):
    (folder / name).write_text(text)
    git(folder, "add", ".")
    git(folder, "commit", "-q", "-m", "B", when=when)
    return git(folder, "rev-parse", "HEAD")


def test_work_landed_names_the_recorded_files_a_later_commit_changed(tworld, clock, repo):
    laptop = scene(tworld, clock)
    a_id = git(repo, "rev-parse", "HEAD")
    at(clock, "2026-11-28T11:45:00Z")
    result_of(laptop, "a1", S1, commit=a_id)
    assert step(tread(laptop, project=repo), S1)["test_again"] == []     # HEAD is the test's commit
    b_id = commit_change(repo, "watcher.swift", "b\n")
    s = step(tread(laptop, project=repo), S1)
    assert s["test_again"] == [{"kind": "work landed", "source": "this laptop's git history", "commit_from": a_id,
                                "commit_to": b_id, "files": ["watcher.swift"], "at": "2026-11-28T13:00:00Z"}]
    assert demostate.test_lines(s)[-1] == f"To test again: work landed in commit {b_id[:7]}: watcher.swift."
    assert step(tread(laptop), S1)["test_again"] == []                   # no project folder: no git reason
    assert step(tread(laptop, project=repo), S2)["test"] is None


def test_a_commit_that_changes_only_a_file_no_task_recorded_under_the_step_marks_nothing(tworld, clock, repo):
    laptop = scene(tworld, clock)
    a_id = git(repo, "rev-parse", "HEAD")
    at(clock, "2026-11-28T11:45:00Z")
    result_of(laptop, "a1", S1, commit=a_id)
    commit_change(repo, "other.py", "b\n")
    assert step(tread(laptop, project=repo), S1)["test_again"] == []


def test_an_uncommitted_edit_never_marks_a_step_and_an_unknown_commit_or_no_git_gives_no_reason(tworld, clock, repo, tmp_path):
    laptop = scene(tworld, clock)
    a_id = git(repo, "rev-parse", "HEAD")
    at(clock, "2026-11-28T11:45:00Z")
    result_of(laptop, "a1", S1, commit=a_id)
    result_of(laptop, "u1", S2, commit="f" * 40)
    (repo / "watcher.swift").write_text("edited, not committed\n")
    a = tread(laptop, project=repo)
    assert step(a, S1)["test_again"] == [] and step(a, S2)["test_again"] == []
    commit_change(repo, "watcher.swift", "b\n")
    a = tread(laptop, project=repo)
    assert step(a, S2)["test_again"] == []                                # unknown commit
    plain = tmp_path / "not-git"
    plain.mkdir()
    assert step(tread(laptop, project=plain), S1)["test_again"] == []     # no git here


# ---- the runner's view -------------------------------------------------------------------------

def test_runner_view_counts_only_this_copys_own_results_in_the_demos_order(tworld, clock, repo):
    laptop = scene(tworld, clock)
    cloud = tworld.open(tworld.cloud)
    sync_both(tworld, laptop, cloud)
    a_id = git(repo, "rev-parse", "HEAD")
    at(clock, "2026-11-28T11:45:00Z")
    result_of(cloud, "c1", S1, "failed", who=C, copy="cloud")
    result_of(laptop, "l1", S2, commit=a_id)
    sync_both(tworld, laptop, cloud)
    commit_change(repo, "other.py", "b\n")
    view = laptop._call(lambda: demostate.runner_view(laptop._store._conn, laptop.copy.changes_path, repo, "laptop"))
    assert [v["number"] for v in view] == [1, 2, 3, 4] and [v["id"] for v in view] == [S1, S2, S3, S4]
    assert view[0]["test"] is None and view[0]["test_again"] is None
    assert view[1]["test"]["id"] == "testrun-laptop-l1" and view[1]["test_again"] == []
    assert set(view[1]) == {"id", "number", "test", "test_again"}
    cloud_view = cloud._call(lambda: demostate.runner_view(cloud._store._conn, cloud.copy.changes_path, None, "cloud"))
    assert cloud_view[0]["test"]["id"] == "testrun-cloud-c1" and cloud_view[1]["test"] is None


# ---- the command, ./try and the page server ----------------------------------------------------

def run_cli(capsys, *argv):
    code = cli.main(["demo", *map(str, argv)])
    out = capsys.readouterr()
    return code, out.out, out.err


def scene_with_results(tworld, clock, failed=True):
    laptop = scene(tworld, clock)
    at(clock, "2026-11-28T11:45:00Z")
    result_of(laptop, "a1", S1, commit="3f2a9c1e5d7b0a4c8e6f1a2b3c4d5e6f7a8b9c0d")
    result_of(laptop, "a3", S3, "failed" if failed else "passed", commit="9b8d7e6aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
    sign_v2(tworld, laptop, clock, v2_text((MATCHING,)), when="2026-11-28T12:00:00Z")
    tworld.close_all()


def test_the_command_with_the_switch_on_prints_each_steps_result_the_reasons_and_the_tests_lines(
        tworld, clock, capsys, monkeypatch):
    scene_with_results(tworld, clock)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "demo_tests")
    code, out, err = run_cli(capsys, tworld.laptop)
    assert code == 0 and err == ""
    lines = out.splitlines()
    assert "   Test passed at 11:45 on commit 3f2a9c1 on laptop's laptop." in lines
    assert "   Test failed at 11:45 on commit 9b8d7e6 on laptop's laptop (exit 1)." in lines
    assert "   No test result yet." in lines
    assert "3. Open the reports  [broken (test failed)]" in lines
    numbered = [ln[0] for ln in lines if ln[:1].isdigit() and ln[1:3] == ". "]
    assert numbered == ["2", "3", "1", "4"]      # both kinds of broken first, then the rest
    assert "2 of 4 steps have a test result: 1 passed, 1 failed, 0 timed out." in lines
    assert lines.index("2 of 4 steps have a test result: 1 passed, 1 failed, 0 timed out.") < lines.index("What this cannot see:")
    for line in demostate.TESTS_CANNOT_SEE:
        assert f"  {line}" in lines
    assert "4 steps, 1 broken by a cut, shown first, 1 broken by a failed test:" in lines


def test_the_command_with_the_switch_off_is_the_old_output_byte_for_byte(tworld, clock, capsys, monkeypatch, demo_tests_off):
    scene_with_results(tworld, clock, failed=False)
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    _, off, _ = run_cli(capsys, tworld.laptop)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "demo_tests")
    _, on, _ = run_cli(capsys, tworld.laptop)
    for word in ("Test passed", "Test failed", "No test result", "To test again", "have a test result",
                 "broken (test failed)", "failed test"):
        assert word not in off
    expected = [ln for ln in on.splitlines()
                if not (ln.startswith("   Test ") or ln.startswith("   No test result") or ln.startswith("   To test again")
                        or "have a test result" in ln or any(ln == f"  {c}" for c in demostate.TESTS_CANNOT_SEE))]
    expected = [ln.replace("broken (test failed)", "run it again") if "[broken (test failed)]" in ln else ln for ln in expected]
    off_lines = off.splitlines()
    assert off_lines == expected
    assert [ln for ln in off_lines if "cannot see" in ln] == ["What this cannot see:"]
    for ln in demostate.CANNOT_SEE:
        assert f"  {ln}" in off_lines


def test_try_prints_the_test_lines_in_its_demo_section_only_with_the_switch_on(monkeypatch, demo_tests_off):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    # `./try` sets its own PYTHONPATH, so the off run goes straight to the module with the switch-off file's
    off = subprocess.run([str(ROOT / ".venv" / "bin" / "python"), "-m", "gatekeeper.trycmd"], capture_output=True, text=True,
                         env=dict(ENV), cwd=ROOT, timeout=120).stdout
    monkeypatch.setenv("RELATE_SWITCHES_ON", "demo_tests")
    r = try_cmd()
    assert r.returncode == 0 and r.stderr == ""
    on = r.stdout
    demo_on = on.partition("\nDEMO (Clipboard)")[2].partition("\nEVENT (")[0]
    demo_off = off.partition("\nDEMO (Clipboard)")[2].partition("\nEVENT (")[0]
    # the saved example has five scripted test results: every step has one (steps 1 and 4 passed; step 2 passed, then failed on
    # emma's laptop; step 3 failed)
    assert demo_on.count("No test result yet.") == 0 and "4 of 4 steps have a test result: 2 passed, 2 failed, 0 timed out" in demo_on
    assert all(c in demo_on for c in demostate.TESTS_CANNOT_SEE)
    for word in ("No test result", "have a test result", "To test again"):
        assert word not in demo_off
    stripped = "\n".join(ln for ln in demo_on.splitlines()
                         if "No test result yet." not in ln and "have a test result" not in ln
                         and ln.strip() not in demostate.TESTS_CANNOT_SEE)
    graph_reads = re.compile(r"\d+ graph reads in all")   # the test read is one more graph read
    # With the example's results in, step 2 reads "broken (test failed)" (its latest result, emma's, failed) where it
    # reads "run it again" with the switch off, and broken steps come first: so the lines are compared apart from their
    # order, with that status and the summary line of counts and the per-step "Test passed/failed at" lines set aside.
    def lines_of(text, on_side):
        out = [graph_reads.sub("N", ln) for ln in text.splitlines()]
        out = [ln.replace("[broken (test failed)]", "[run it again]") if on_side else ln for ln in out]
        return sorted(ln for ln in out if not re.match(r" +(Test (passed|failed|timed out) at |\d+ broken by a cut)", ln))
    assert lines_of(stripped, True) == lines_of(demo_off.rstrip("\n"), False)
    assert on.replace(demo_on, "") == off.replace(demo_off, "")


def _page_answer(tworld, switch_on, monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "demo_tests" if switch_on else "")
    page = Page(tworld.laptop, free_port())
    try:
        status, answer = page.get("/api/demo")
        assert status == 200, answer
        return answer
    finally:
        page.stop()


def test_get_api_demo_carries_tests_and_each_steps_test_only_with_the_switch_on(tworld, clock, ups, monkeypatch, demo_tests_off):
    scene_with_results(tworld, clock)
    up = ups(tworld.laptop, tworld.shared, L, every="30").ready()
    on = _page_answer(tworld, True, monkeypatch)["demo"]
    assert on["tests"]["on"] is True and on["tests"]["line"].startswith("2 of 4 steps have a test result")
    assert [s["test"] is not None for s in sorted(on["steps"], key=lambda s: s["number"])] == [True, False, True, False]
    assert next(s for s in on["steps"] if s["id"] == S3)["state"] == demostate.TEST_FAILED
    off = _page_answer(tworld, False, monkeypatch)["demo"]
    assert up.proc.poll() is None
    assert "tests" not in off and all("test" not in s and "test_again" not in s for s in off["steps"])
