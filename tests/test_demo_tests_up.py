"""A step's test run again by `up` after a change that touches the step (docs/demo-tests.md, "Running again after a
change"): a real `up` with the switch `demo_tests` on and `--project` given, the tests file in a temporary git
repository, short commands (`echo`, `exit`, `sleep`). Every `up` here is a subprocess stopped by the test through
its own process id. Passkeys are software passkeys; no network, no model, no browser."""

import json
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

import test_changes
from gatekeeper import cli, keys, start
from gatekeeper.copy import Copy, install_slip
from test_always_on import ENV, Up, wait_for
from test_changes import C, HELPER_ALLOW, L, b64
from test_demo_state import CAL, MATCHING, REPORTS, S1, S2, S3, S4, clock, put, scene, v2_text  # noqa: F401  (clock: a fixture)
from test_demo_state import world  # noqa: F401  (a fixture, used through `tworld`)
from test_demo_statements import sync_both
from test_demo_test_state import result_of, tworld  # noqa: F401  (tworld: a fixture)
from test_demo_tests_cli import graph_testruns
from test_demo_tests_runner import alive

NEW = "choice-laptop-new"
SEEDED = {f"testrun-laptop-a{n}" for n in range(1, 5)} | {f"testrun-cloud-c{n}" for n in range(1, 5)}  # made by the scene; a re-run's id is 8 hex digits


class UpProject(Up):
    """An `up` started with a project folder and the switch on (or off)."""

    def __init__(self, root, shared, helper, project=None, every="0.3", on=True):
        self.root, self.helper = Path(root), helper
        self.log = self.root.parent / f"{self.root.name}-up-{time.monotonic_ns()}.log"
        env = {**ENV, **({"RELATE_SWITCHES_ON": "demo_tests"} if on else {})}
        argv = [sys.executable, "-m", "gatekeeper", "up", str(root), "--shared", str(shared), "--helper", helper,
                "--every", every, *(["--project", str(project)] if project is not None else [])]
        self.proc = subprocess.Popen(argv, env=env, stdout=subprocess.DEVNULL, stderr=open(self.log, "w"))
        self.pid = self.proc.pid


@pytest.fixture
def ups():
    started = []

    def start_one(*args, **kw):
        up = UpProject(*args, **kw)
        started.append(up)
        return up

    yield start_one
    for up in started:
        if up.proc.poll() is None:
            up.proc.send_signal(signal.SIGTERM)
            try:
                up.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                up.proc.kill()
                up.proc.wait()
    assert all(up.proc.poll() is not None for up in started)


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def make_project(tmp_path, tests: dict[str, str]):
    """A git repository whose tests file holds `{step id: run command}`."""
    repo = tmp_path / "project"
    (repo / "demo-tests").mkdir(parents=True)
    text = "".join(f'[steps."{step}"]\nrun = "{run}"\nlimit = 60\n\n' for step, run in tests.items())
    (repo / "demo-tests" / "tests.toml").write_text(text, encoding="utf-8")
    git(repo, "init", "-q")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "tests")
    return repo


def echo_to(marker, word):
    return f"echo {word} >> {marker}"


def ran(marker) -> list[str]:
    return marker.read_text().split() if marker.exists() else []


def scene_tested(tworld, clock, steps=(S1, S2), cloud_steps=(), change=True):
    """The laptop with a demo of four steps; this laptop has a result for each of `steps`, the cloud copy one for
    each of `cloud_steps`; then (with `change`) a signed change adds a part under the calendar, the shift tables and
    the reports, so each of those three steps has a reason to be tested again. Every copy is closed."""
    laptop = scene(tworld, clock, runs=())
    cloud = tworld.open(tworld.cloud)
    sync_both(tworld, laptop, cloud)
    clock.t = "2026-11-28T11:45:00Z"
    for n, step in enumerate(steps, 1):
        result_of(laptop, f"a{n}", step)
    for n, step in enumerate(cloud_steps, 1):
        result_of(cloud, f"c{n}", step, who=C, copy="cloud")
    sync_both(tworld, laptop, cloud)
    if change:
        clock.t = "2026-11-28T12:00:00Z"
        text = v2_text((), adds=[(NEW, CAL, "New view"), ("choice-laptop-new2", MATCHING, "More tables"),
                                 ("choice-laptop-new3", REPORTS, "More reports")])
        assert tworld.submit(laptop, text).outcome == "accepted"
        sync_both(tworld, laptop, cloud)
    tworld.close_all()


def status(up):
    return up.call({"op": "status"})["status"]


def rounds(up, n=4):
    """Several sync rounds (each is followed by a look at the tests), then a moment for a wrongly started run."""
    for _ in range(n):
        assert up.call({"op": "sync"}, timeout=30)["ok"]
    time.sleep(1.0)


def log_text(root) -> str:
    return (Path(root) / "changes.jsonl").read_text(encoding="utf-8")


def new_testruns(root):
    return [r for r in graph_testruns(root) if r["id"] not in SEEDED]


# ---- nothing runs -----------------------------------------------------------------------------

def test_with_the_switch_off_nothing_runs_and_state_has_no_demo_tests_part(tworld, clock, tmp_path, ups, demo_tests_off):
    scene_tested(tworld, clock)
    marker = tmp_path / "marker"
    repo = make_project(tmp_path, {S1: echo_to(marker, "s1"), S2: echo_to(marker, "s2")})
    up = ups(tworld.laptop, tworld.shared, L, project=repo, on=False).ready()
    rounds(up)
    assert ran(marker) == [] and "demo_tests" not in status(up)
    assert up.stop() == 0
    assert "gatekeeper-demo-tests" not in up.stderr()
    assert new_testruns(tworld.laptop) == []


def test_with_no_project_nothing_runs_and_state_has_no_demo_tests_part(tworld, clock, tmp_path, ups):
    scene_tested(tworld, clock)
    marker = tmp_path / "marker"
    make_project(tmp_path, {S1: echo_to(marker, "s1")})
    up = ups(tworld.laptop, tworld.shared, L).ready()  # the switch is on, no --project
    rounds(up)
    assert ran(marker) == [] and "demo_tests" not in status(up)
    assert up.stop() == 0
    assert new_testruns(tworld.laptop) == []


def test_a_project_that_is_not_a_folder_is_refused_before_up_starts(tworld, tmp_path, capsys):
    code = cli.main(["up", str(tworld.laptop), "--shared", str(tworld.shared), "--helper", L,
                     "--project", str(tmp_path / "nowhere")])
    assert code == 1 and "is not a folder" in capsys.readouterr().err
    assert not (tworld.laptop / "state.json").exists()


# ---- a change that touches a step -------------------------------------------------------------

def test_a_signed_change_under_a_tested_step_runs_that_steps_test_once_and_records_it(tworld, clock, tmp_path, ups):
    # S1 and S2 tested here; S3 tested only on the cloud copy; the change touches S1, S2 and S3; the tests file has
    # no test for S2; S4 is not touched
    scene_tested(tworld, clock, steps=(S1, S2), cloud_steps=(S3,))
    marker = tmp_path / "marker"
    repo = make_project(tmp_path, {S1: echo_to(marker, "s1"), S3: echo_to(marker, "s3"), S4: echo_to(marker, "s4")})
    up = ups(tworld.laptop, tworld.shared, L, project=repo).ready()
    wait_for(lambda: ran(marker), "the test of step 1 to run")
    wait_for(lambda: (status(up)["demo_tests"]["last"] or {}).get("recorded"), "its result to be recorded")
    rounds(up, 6)
    assert ran(marker) == ["s1"]  # never S3 (another laptop's result), S2 (no test here) or S4 (no result, no change)
    state = status(up)["demo_tests"]
    assert state["on"] is True and state["project"] == str(repo.resolve()) and state["running"] is None
    assert state["last"]["step"] == S1 and state["last"]["result"] == "passed" and state["last"]["recorded"] is True
    assert state["last"]["at"].endswith("Z") and state["error"] is None
    assert set(state) == {"on", "project", "running", "last", "error"}
    on_disk = json.loads((tworld.laptop / "state.json").read_text())["demo_tests"]
    assert on_disk["last"]["step"] == S1
    assert up.stop() == 0
    [run] = new_testruns(tworld.laptop)
    assert run["step"] == S1 and run["result"] == "passed" and run["id"].startswith("testrun-laptop-")
    assert run["at"] and run["exit_code"] == "0"
    # the record holds a result, never the command, the limit or the marker's path
    log = log_text(tworld.laptop)
    for secret in ("echo s1", str(marker), "limit", "tests.toml"):
        assert secret not in log


def test_no_loop_after_the_rerun_several_more_rounds_run_nothing(tworld, clock, tmp_path, ups):
    scene_tested(tworld, clock)
    marker = tmp_path / "marker"
    repo = make_project(tmp_path, {S1: echo_to(marker, "s1"), S2: echo_to(marker, "s2")})
    up = ups(tworld.laptop, tworld.shared, L, project=repo).ready()
    wait_for(lambda: len(ran(marker)) == 2, "both tests to run")
    wait_for(lambda: (status(up)["demo_tests"]["last"] or {}).get("recorded"), "the results to be recorded")
    rounds(up, 8)
    assert sorted(ran(marker)) == ["s1", "s2"]
    assert up.stop() == 0
    assert sorted(r["step"] for r in new_testruns(tworld.laptop)) == [S1, S2]


def test_a_failing_test_is_a_result_and_not_a_reason_to_run_again(tworld, clock, tmp_path, ups):
    scene_tested(tworld, clock, steps=(S1,))
    marker = tmp_path / "marker"
    repo = make_project(tmp_path, {S1: f"{echo_to(marker, 's1')}; exit 3"})
    up = ups(tworld.laptop, tworld.shared, L, project=repo).ready()
    wait_for(lambda: (status(up)["demo_tests"]["last"] or {}).get("recorded"), "the failed result to be recorded")
    rounds(up, 6)
    assert ran(marker) == ["s1"]
    assert status(up)["demo_tests"]["last"]["result"] == "failed"
    assert up.stop() == 0
    [run] = new_testruns(tworld.laptop)
    assert (run["result"], run["exit_code"]) == ("failed", "3")


def test_a_change_signed_while_up_runs_runs_the_test_straight_away(tworld, clock, tmp_path, ups):
    scene_tested(tworld, clock, steps=(S1,), change=False)
    marker = tmp_path / "marker"
    repo = make_project(tmp_path, {S1: echo_to(marker, "s1")})
    up = ups(tworld.laptop, tworld.shared, L, project=repo, every="60").ready()
    time.sleep(1.0)
    assert ran(marker) == []  # nothing has changed under any step
    text = v2_text((), adds=[(NEW, CAL, "New view")])
    answer = up.call({"op": "change", "person": test_changes.MAYA, "statement": text,
                      "assertion": tworld.sign(text), "credential": tworld.credential()})
    assert answer["outcome"]["outcome"] == "accepted", answer
    wait_for(lambda: ran(marker), "the test to run after the change (the timer is 60 s)", timeout=25)
    wait_for(lambda: (status(up)["demo_tests"]["last"] or {}).get("recorded"), "the result to be recorded")
    time.sleep(1.0)
    assert ran(marker) == ["s1"]
    assert up.stop() == 0
    assert [r["step"] for r in new_testruns(tworld.laptop)] == [S1]


def test_a_result_that_cannot_be_recorded_does_not_run_the_test_again_until_a_new_reason_comes(tworld, clock, tmp_path, ups):
    scene_tested(tworld, clock, steps=(S1,))
    # a newer slip for the helper that no longer lets it write a TestRun
    allow = "".join(f'  "{a}",\n' for a in HELPER_ALLOW)
    data = (f'helper = "{L}"\nversion = 3\nkey = "{b64(tworld.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{allow}]\n").encode()
    install_slip(Copy.open(tworld.laptop), data, keys.sign(tworld.owner, data))
    marker = tmp_path / "marker"
    repo = make_project(tmp_path, {S1: echo_to(marker, "s1")})
    up = ups(tworld.laptop, tworld.shared, L, project=repo).ready()
    wait_for(lambda: ran(marker), "the test to run")
    wait_for(lambda: (status(up)["demo_tests"]["last"] or {}).get("recorded") is False, "the failure to record")
    assert "did not take the result" in status(up)["demo_tests"]["error"]
    rounds(up, 8)
    assert ran(marker) == ["s1"]  # not over and over
    # a new reason: another signed change under the step
    text = v2_text((), adds=[("choice-laptop-new4", CAL, "Yet another view")], version="version-laptop-v3",
                   replaces="version-laptop-v2")
    answer = up.call({"op": "change", "person": test_changes.MAYA, "statement": text,
                      "assertion": tworld.sign(text), "credential": tworld.credential()})
    assert answer["outcome"]["outcome"] == "accepted", answer
    wait_for(lambda: len(ran(marker)) == 2, "the test to run for the new reason")
    rounds(up, 4)
    assert ran(marker) == ["s1", "s1"]
    assert up.stop() == 0
    assert new_testruns(tworld.laptop) == []


# ---- stopping up -------------------------------------------------------------------------------

def test_stopping_up_during_a_long_test_leaves_no_process_of_its_group(tworld, clock, tmp_path, ups):
    scene_tested(tworld, clock, steps=(S1,))
    pids = tmp_path / "pids"
    repo = make_project(tmp_path, {S1: f"echo $$ > {pids}; sleep 120 & echo $! >> {pids}; wait"})
    up = ups(tworld.laptop, tworld.shared, L, project=repo).ready()
    wait_for(lambda: len(pids.read_text().split()) == 2 if pids.exists() else False, "the test to write its pids")
    assert status(up)["demo_tests"]["running"] == S1
    shell, child = map(int, pids.read_text().split())
    assert alive(shell) and alive(child)
    started = time.monotonic()
    assert up.stop() == 0
    assert time.monotonic() - started < 30
    for pid in (shell, child):
        deadline = time.monotonic() + 5
        while alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not alive(pid)
    assert new_testruns(tworld.laptop) == []  # a stopped test has no result
    assert json.loads((tworld.laptop / "state.json").read_text())["up"] is False


# ---- start and the seam ------------------------------------------------------------------------

def test_start_passes_the_project_folder_to_up(tmp_path, monkeypatch):
    seen = []

    class Gone:
        pid = 1

        def poll(self):
            return 0

    monkeypatch.setattr(start, "spawn", lambda argv, log, cwd: seen.append(argv) or Gone())
    home = start.Home(tmp_path / "home")
    home.logs.mkdir(parents=True)
    project = tmp_path / "proj"
    project.mkdir()
    with pytest.raises(start.StartError):  # the stand-in never runs, so `start_up` gives up; the command it spawned is seen
        start.start_up(home, Copy.__new__(Copy), "laptop-helper", project)
    [argv] = seen
    assert argv[argv.index("--project") + 1] == str(project)
    assert argv[argv.index("up") + 1] == str(home.copy)
