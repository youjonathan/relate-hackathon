"""`python -m gatekeeper demo test` (docs/demo-tests.md): --init, --list, every refusal, and a run through a real
`up` that records each result as a TestRun OF its step. Passkeys are software passkeys; no network, no model, no
browser."""

import json
import py_compile
from pathlib import Path

import pytest

import test_changes
from gatekeeper import demotests
from gatekeeper.copy import Copy
from gatekeeper import cli
from test_always_on import ups  # noqa: F401  (a fixture)
from test_changes import L, World
from test_demo_state import CAL, MATCHING, v1_text
from test_demo_statements import IDEA, sign, steps_text

S1, S2 = "demostep-laptop-s1", "demostep-laptop-s2"
STEPS = [(S1, [CAL], "Open the calendar"), (S2, [MATCHING], "See the shift tables")]
PASS_CMD = "echo out-$((1+1))"
FAIL_CMD = "echo bad-$((2+2)); exit 7"
TESTS = (f'[steps."{S1}"]\nrun = "{PASS_CMD}"\nlimit = 30\n\n'
         f'[steps."{S2}"]\nrun = "{FAIL_CMD}"\nlimit = 30\n')


@pytest.fixture(autouse=True)
def lock_folder(tmp_path_factory, monkeypatch):
    """The lock files go in a folder of the test's own, never in the real home; every `up` a test starts too."""
    from test_always_on import ENV
    folder = str(tmp_path_factory.mktemp("locks") / "demo-tests")
    monkeypatch.setenv(demotests.LOCK_DIR_ENV, folder)
    monkeypatch.setitem(ENV, demotests.LOCK_DIR_ENV, folder)


@pytest.fixture
def world(tmp_path, monkeypatch):
    # the helper may write what the runner records
    monkeypatch.setattr(test_changes, "HELPER_ALLOW", [*test_changes.HELPER_ALLOW, *demotests.SLIP_LINES])
    w = World(tmp_path)
    yield w
    w.close_all()


def make_demo(world, steps=STEPS):
    gk = world.open(world.laptop)
    assert world.submit(gk, v1_text()).outcome == "accepted"
    assert sign(world, gk, steps_text(steps=steps)).outcome == "accepted"
    world.close_all()


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "demo_tests")


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "project"
    (p / "demo-tests").mkdir(parents=True)
    (p / "demo-tests" / "tests.toml").write_text(TESTS, encoding="utf-8")
    return p


def cmd(capsys, *argv):
    code = cli.main(["demo", "test", *map(str, argv)])
    out = capsys.readouterr()
    return code, out.out, out.err


def graph_testruns(copy_dir):
    conn = cli._open_read_only(Copy.open(copy_dir))
    try:
        rows = conn.execute("MATCH (t:TestRun)-[:OF]->(s:DemoStep) RETURN t.id AS id, t.result AS result, "
                            "t.at AS at, t.exit_code AS exit_code, t.commit AS commit, s.id AS step").fetchall()
        return sorted((dict(r) for r in rows), key=lambda r: r["step"])
    finally:
        conn.close()


# ---- a run through a real up -----------------------------------------------------------------

def test_a_run_prints_each_step_exits_1_and_records_two_testruns(world, project, capsys, on, ups):
    make_demo(world)
    up = ups(world.laptop, world.shared, L, every="30").ready()
    code, out, err = cmd(capsys, world.laptop, "--project", project)
    assert err == ""
    lines = out.splitlines()
    assert lines[0].startswith("step 1: passed in ") and lines[0].endswith(" s outside git")
    assert lines[1].startswith("step 2: failed (exit 7) in ") and lines[1].endswith("outside git; last line: bad-4")
    assert lines[2] == "2 tests: 1 passed, 1 failed, 0 timed out; 0 steps have no test."
    assert code == 1
    runs = graph_testruns(world.laptop) if up.stop() == 0 else None
    assert [(r["step"], r["result"], r["exit_code"]) for r in runs] == [(S1, "passed", "0"), (S2, "failed", "7")]
    assert all(r["at"] and r["id"].startswith("testrun-laptop-") for r in runs)
    log = (world.laptop / "changes.jsonl").read_text(encoding="utf-8")
    assert "testrun-laptop-" in log
    for secret in (PASS_CMD, FAIL_CMD, "$((1+1))", "$((2+2))", "exit 7", "limit"):
        assert secret not in log


def test_a_passing_run_exits_0_and_a_step_without_a_test_is_counted(world, project, capsys, on, ups):
    make_demo(world)
    (project / "demo-tests" / "tests.toml").write_text(f'[steps."{S1}"]\nrun = "true"\n', encoding="utf-8")
    ups(world.laptop, world.shared, L, every="30").ready()
    code, out, _ = cmd(capsys, world.laptop, "--project", project)
    assert code == 0 and "step 2: no test" in out
    assert out.splitlines()[-1] == "1 tests: 1 passed, 0 failed, 0 timed out; 1 steps have no test."


def test_a_timed_out_test_is_said_and_recorded(world, project, capsys, on, ups):
    make_demo(world)
    (project / "demo-tests" / "tests.toml").write_text(f'[steps."{S1}"]\nrun = "sleep 30"\nlimit = 1\n', encoding="utf-8")
    up = ups(world.laptop, world.shared, L, every="30").ready()
    code, out, _ = cmd(capsys, world.laptop, "--project", project, "--step", S1)
    assert code == 1 and out.splitlines()[0].startswith("step 1: timed out after 1 s ")
    assert "step 2" not in out
    up.stop()
    assert [(r["result"], r["exit_code"]) for r in graph_testruns(world.laptop)] == [("timed out", "")]


def test_step_ids_that_are_not_steps_are_refused_before_anything_runs(world, project, capsys, on, ups, tmp_path):
    make_demo(world)
    marker = tmp_path / "marker"
    (project / "demo-tests" / "tests.toml").write_text(f'[steps."{S1}"]\nrun = "touch {marker}"\n', encoding="utf-8")
    ups(world.laptop, world.shared, L, every="30").ready()
    code, out, err = cmd(capsys, world.laptop, "--project", project, "--step", S1, "--step", "demostep-nope")
    assert (code, out) == (1, "") and err == "error: no such step in the current demo: demostep-nope; nothing was run\n"
    assert not marker.exists()


def test_with_the_switch_off_it_refuses_and_records_nothing(world, project, capsys, demo_tests_off, ups, tmp_path):
    make_demo(world)
    marker = tmp_path / "marker"
    (project / "demo-tests" / "tests.toml").write_text(f'[steps."{S1}"]\nrun = "touch {marker}"\n', encoding="utf-8")
    up = ups(world.laptop, world.shared, L, every="30").ready()
    for extra in ([], ["--list"], ["--init"]):
        code, out, err = cmd(capsys, world.laptop, "--project", project, *extra)
        assert (code, out) == (1, "")
        assert err == ("error: the demo tests are switched off here (the switch demo_tests in "
                       "src/gatekeeper/app/switches.json)\n")
    assert not marker.exists()
    up.stop()
    assert graph_testruns(world.laptop) == []


def test_with_up_stopped_it_refuses_before_running_anything(world, project, capsys, on, tmp_path):
    make_demo(world)
    marker = tmp_path / "marker"
    (project / "demo-tests" / "tests.toml").write_text(f'[steps."{S1}"]\nrun = "touch {marker}"\n', encoding="utf-8")
    code, out, err = cmd(capsys, world.laptop, "--project", project)
    assert (code, out) == (1, "")
    assert err == "error: the gatekeeper is not running, so no test was run (start it with ./start)\n"
    assert not marker.exists()


# ---- refusals that need a running gatekeeper but no test ------------------------------------

def test_a_missing_or_bad_tests_file_is_one_line_and_runs_nothing(world, tmp_path, capsys, on, ups):
    make_demo(world)
    ups(world.laptop, world.shared, L, every="30").ready()
    empty = tmp_path / "empty"
    empty.mkdir()
    code, out, err = cmd(capsys, world.laptop, "--project", empty)
    assert (code, out) == (1, "")
    assert err == "error: no demo tests in this checkout: demo-tests/tests.toml is missing\n"
    (empty / "demo-tests").mkdir()
    (empty / "demo-tests" / "tests.toml").write_text('[x]\n', encoding="utf-8")
    code, out, err = cmd(capsys, world.laptop, "--project", empty)
    assert code == 1 and err.startswith("error: ") and err.count("\n") == 1 and "top-level key" in err


def test_no_demo_and_two_ideas_are_one_line_each(world, project, capsys, on, ups):
    gk = world.open(world.laptop)
    assert world.submit(gk, v1_text()).outcome == "accepted"
    world.close_all()
    ups(world.laptop, world.shared, L, every="30").ready()
    code, out, err = cmd(capsys, world.laptop, "--project", project)
    assert (code, out) == (1, "") and "has no demo" in err and err.count("\n") == 1
    code, out, err = cmd(capsys, world.laptop, "--project", project, "--idea", "idea-laptop-zz")
    assert code == 1 and "there is no idea idea-laptop-zz" in err


def test_a_project_that_is_not_a_folder_is_refused(world, tmp_path, capsys, on):
    make_demo(world)
    code, out, err = cmd(capsys, world.laptop, "--project", tmp_path / "nope")
    assert code == 1 and err == f"error: the project folder {tmp_path / 'nope'} is not a folder\n"


# ---- --list and --init (no gatekeeper needed) ------------------------------------------------

def test_list_shows_each_step_with_its_test_or_none(world, project, capsys, on):
    make_demo(world)
    (project / "demo-tests" / "tests.toml").write_text(f'[steps."{S2}"]\nrun = "pytest -q"\nlimit = 60\n', encoding="utf-8")
    code, out, err = cmd(capsys, world.laptop, "--project", project, "--list")
    assert (code, err) == (0, "")
    assert out.splitlines() == ["step 1: Open the calendar", "   no test",
                                "step 2: See the shift tables", "   run: pytest -q (limit 60 s)"]


def test_init_writes_the_file_and_the_template_and_refuses_to_overwrite(world, tmp_path, capsys, on):
    make_demo(world)
    proj = tmp_path / "fresh"
    proj.mkdir()
    code, out, err = cmd(capsys, world.laptop, "--project", proj, "--init")
    assert (code, err) == (0, "") and "tests.toml" in out and "web_step.py" in out
    text = (proj / "demo-tests" / "tests.toml").read_text(encoding="utf-8")
    assert f'# [steps."{S1}"]' in text and "# step 2: See the shift tables" in text and '# run = "..."' in text
    assert "# limit = 120" in text
    assert demotests.load_tests(proj) == {}  # every table is commented out: valid, and nothing to run
    copied = proj / "demo-tests" / "web_step.py"
    assert copied.read_bytes() == demotests.TEMPLATE.read_bytes()
    py_compile.compile(str(copied), cfile=str(tmp_path / "web_step.pyc"), doraise=True)
    # a second time: refused, nothing changed
    text_before = text
    code, out, err = cmd(capsys, world.laptop, "--project", proj, "--init")
    assert (code, out) == (1, "") and err.startswith("error: demo-tests/tests.toml already exists") and err.count("\n") == 1
    assert (proj / "demo-tests" / "tests.toml").read_text(encoding="utf-8") == text_before
    # an existing template is kept
    (proj / "demo-tests" / "tests.toml").unlink()
    copied.write_text("# mine\n", encoding="utf-8")
    code, out, _ = cmd(capsys, world.laptop, "--project", proj, "--init")
    assert code == 0 and "kept" in out and copied.read_text() == "# mine\n"


def test_the_template_is_headless_only(tmp_path):
    py_compile.compile(str(demotests.TEMPLATE), cfile=str(tmp_path / "t.pyc"), doraise=True)
    text = demotests.TEMPLATE.read_text(encoding="utf-8")
    assert "headless=True" in text and "headless=False" not in text and "DEMO_URL" in text


# ---- waiting for another test, and Ctrl-C ----------------------------------------------------

def test_a_run_says_it_is_waiting_when_another_test_holds_the_checkout(world, project, capsys, on, ups):
    import os
    import threading
    make_demo(world)
    (project / "demo-tests" / "tests.toml").write_text(f'[steps."{S1}"]\nrun = "echo done"\n', encoding="utf-8")
    ups(world.laptop, world.shared, L, every="30").ready()
    held = demotests._take_lock(demotests.checkout_of(project), None)
    threading.Timer(0.7, lambda: os.close(held)).start()
    code, out, err = cmd(capsys, world.laptop, "--project", project)
    assert code == 0 and err == ""
    lines = out.splitlines()
    assert lines[0] == "waiting for another test on this checkout to finish"
    assert lines[1].startswith("step 1: passed") and lines[-1].startswith("1 tests: 1 passed")


def test_a_run_with_the_checkout_free_prints_no_waiting_line(world, project, capsys, on, ups):
    make_demo(world)
    (project / "demo-tests" / "tests.toml").write_text(f'[steps."{S1}"]\nrun = "true"\n', encoding="utf-8")
    ups(world.laptop, world.shared, L, every="30").ready()
    _, out, _ = cmd(capsys, world.laptop, "--project", project)
    assert "waiting" not in out


def test_ctrl_c_during_a_run_ends_it_in_one_line_with_code_130(world, project, capsys, on, ups, monkeypatch):
    from gatekeeper import demotestscmd
    make_demo(world)
    ups(world.laptop, world.shared, L, every="30").ready()

    def interrupted(*a, **k):
        raise KeyboardInterrupt
    monkeypatch.setattr(demotestscmd, "run_test", interrupted)
    code, out, err = cmd(capsys, world.laptop, "--project", project)
    assert code == 130 and out == ""
    assert err == "interrupted: the running test was stopped, and nothing more was recorded\n"
