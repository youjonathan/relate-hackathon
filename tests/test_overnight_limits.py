"""The All-Nighter never spends past its stop time or its cap: no agent is added to a run that is stopping, a slow
merge test does not hold the other helpers past the stop time, a helper stops when its runner is gone or the stop
time has passed, and a percent cap the week is already past is refused at start. Stand-in `claude` only; no model
is called and the Keychain is never read."""
import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from pathlib import Path

from gatekeeper.overnight import claude, layout, merge, power, procs, runner, summary
from gatekeeper.overnight.__main__ import main as overnight_main
from gatekeeper.overnight.layout import OvernightError
from test_always_on import ups, wait_for  # noqa: F401
from test_hooks import world  # noqa: F401
from test_overnight_run import CALENDAR, CHOICE_MATCH, SIGNIN, kitchen, refused, start_in_process  # noqa: F401


def in_seconds(seconds: float) -> str:
    return (datetime.now() + timedelta(seconds=seconds)).isoformat(timespec="seconds")


def start_held(kitchen, seconds=600, parts=(CHOICE_MATCH,), **more):
    """A detached run whose helper is held by the stand-in; returns (run paths, kit) once the helper is running."""
    done = kitchen.cli(*kitchen.argv(parts=parts, until=in_seconds(seconds), **more), env={"STANDIN_HOLD": "300"})
    assert done.returncode == 0, done.stdout + done.stderr
    run = kitchen.run()
    wait_for(lambda: kitchen.records() and kitchen.records()[0].get("pid"), "the helper to start", 180)
    return run, layout.find_kit(kitchen.repo, kitchen.home)


def stop_run(kitchen):
    done = kitchen.cli("stop", *kitchen.where(), timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr


# ---- 1: nothing is added to a run that is stopping ------------------------------------------------------------

def test_a_start_is_refused_once_the_run_is_stopping(kitchen, monkeypatch):
    monkeypatch.setenv("STANDIN_HOLD", "300")
    run, kit = start_held(kitchen)
    run.stopping.write_text("stopped\n")
    with pytest.raises(OvernightError) as raised:
        runner.start_one(kit, run, CALENDAR, "claude")
    assert str(raised.value) == "The run is stopping, so no agent can be added now."
    assert len(kitchen.records()) == 1
    run.stopping.unlink()
    stop_run(kitchen)


def test_a_start_is_refused_once_the_stop_time_has_passed(kitchen, monkeypatch):
    monkeypatch.setenv("STANDIN_HOLD", "300")
    run, kit = start_held(kitchen)
    data = json.loads(run.run_json.read_text())  # the runner keeps its own copy of the time: only the Start reads this one
    data["settings"]["until"] = "2020-01-01T00:00:00Z"
    run.run_json.write_text(json.dumps(data))
    with pytest.raises(OvernightError, match="stop time has passed, so no agent can be added now"):
        runner.start_one(kit, run, CALENDAR, "claude")
    assert len(kitchen.records()) == 1
    stop_run(kitchen)


def test_a_start_is_refused_once_the_cap_is_reached(kitchen, monkeypatch):
    monkeypatch.setenv("STANDIN_HOLD", "300")
    run, kit = start_held(kitchen, cap="1h")
    data = json.loads(run.run_json.read_text())
    data["settings"]["cap"] = {"kind": "hours", "value": 0.0001}
    run.run_json.write_text(json.dumps(data))
    time.sleep(1.5)  # a little helper time has gone by
    with pytest.raises(OvernightError, match="usage cap has been reached, so no agent can be added now"):
        runner.start_one(kit, run, CALENDAR, "claude")
    assert len(kitchen.records()) == 1
    stop_run(kitchen)


def test_a_start_that_races_the_stop_is_stopped_with_the_rest_or_refused(kitchen, monkeypatch):
    monkeypatch.setenv("STANDIN_HOLD", "300")
    run, kit = start_held(kitchen)
    got: dict = {}

    def start_agent():
        try:
            got["record"] = runner.start_one(kit, run, CALENDAR, "claude")
        except OvernightError as error:
            got["refused"] = str(error)

    with runner.run_lock(run):  # a Start in flight: the stop must wait for it, or the Start must be refused
        agent = threading.Thread(target=start_agent)
        agent.start()
        time.sleep(1)
        stopper = subprocess.Popen([sys.executable, "-m", "gatekeeper.overnight", "stop", *kitchen.where()],
                                   env={**os.environ, **kitchen.env}, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, cwd=kitchen.repo)
        time.sleep(3)  # the runner has seen the request and is stopping
    agent.join(120)
    assert stopper.wait(180) == 0
    assert "record" in got or got["refused"] in ("The run is stopping, so no agent can be added now.", "this run has ended")
    assert kitchen.data()["stopped_at"]
    for record in kitchen.records():
        assert record["ended_at"] and record["end_reason"], record
        assert not procs.any_left(record["pid"]), record


# ---- 2: a slow merge test does not hold the others past the stop time ---------------------------------------

# holds only the parts named in STANDIN_HOLD_TITLES (the run's own stand-in wrapper holds every one or none)
PER_PART_HOLD = """import os, re, runpy, sys
args = sys.argv[1:]
prompt = args[args.index("-p") + 1] if "-p" in args else ""
found = re.search(r"Your part of the team's plan is: (.+)", prompt)
title = found.group(1).strip() if found else "part"
os.environ["STANDIN_HOLD"] = "300" if title in os.environ.get("STANDIN_HOLD_TITLES", "") else "0"
sys.argv = [{wrap!r}] + args
runpy.run_path({wrap!r}, run_name="__main__")
"""


def test_a_slow_merge_test_does_not_let_another_helper_run_past_the_stop_time(kitchen):
    wrap = kitchen.world.tmp / "standin_per_part_hold.py"
    wrap.write_text(PER_PART_HOLD.format(wrap=str(kitchen.world.tmp / "standin_claude_wrap.py")))
    kitchen.claude_cmd = f"{sys.executable} {wrap}"
    kitchen.test_cmd = f'{sys.executable} -c "import time; time.sleep(70)"'
    # the first part finishes at once and its merge test then sleeps 70 s; the second is held until it is stopped
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH, SIGNIN), until=in_seconds(35)),
                       env={"STANDIN_HOLD_TITLES": "Account sign-in"}, timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr
    until_utc = layout.parse_utc(kitchen.data()["settings"]["until"])
    held = next(r for r in kitchen.records() if r["part"]["id"] == SIGNIN)
    late = (layout.parse_utc(held["ended_at"]) - until_utc).total_seconds()
    assert held["end_reason"] == "stop-time" and late < 25, late
    assert kitchen.data()["stop_reason"] == "stop-time"
    assert not procs.any_left(held["pid"])


# holds each part for the seconds `STANDIN_HOLD_SECS` (a json object by title) gives it, else not at all
SECS_HOLD = """import json, os, re, runpy, sys
args = sys.argv[1:]
prompt = args[args.index("-p") + 1] if "-p" in args else ""
found = re.search(r"Your part of the team's plan is: (.+)", prompt)
title = found.group(1).strip() if found else "part"
secs = json.loads(os.environ.get("STANDIN_HOLD_SECS", "{{}}"))
os.environ["STANDIN_HOLD"] = str(next((v for k, v in secs.items() if k in title), 0))
sys.argv = [{wrap!r}] + args
runpy.run_path({wrap!r}, run_name="__main__")
"""


def secs_hold(kitchen):
    wrap = kitchen.world.tmp / "standin_secs_hold.py"
    wrap.write_text(SECS_HOLD.format(wrap=str(kitchen.world.tmp / "standin_claude_wrap.py")))
    kitchen.claude_cmd = f"{sys.executable} {wrap}"


def test_the_stopping_mark_is_written_when_the_stop_comes_during_a_merge_test_so_a_start_is_refused(kitchen):
    secs_hold(kitchen)
    kitchen.test_cmd = f'{sys.executable} -c "import time; time.sleep(45)"'
    done = kitchen.cli(*kitchen.argv(parts=(CHOICE_MATCH, SIGNIN), until=in_seconds(600)),
                       env={"STANDIN_HOLD_SECS": json.dumps({"Account sign-in": 300})})
    assert done.returncode == 0, done.stdout + done.stderr
    run = kitchen.run()
    kit = layout.find_kit(kitchen.repo, kitchen.home)
    wait_for(lambda: any((run.helper(r["n"]).root / "tests.txt").is_file() for r in kitchen.records()), "a merge test", 90)
    time.sleep(1)
    stopper = subprocess.Popen([sys.executable, "-m", "gatekeeper.overnight", "stop", *kitchen.where()],
                               env={**os.environ, **kitchen.env}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               cwd=kitchen.repo)
    try:
        wait_for(lambda: run.stopping.exists(), "the stopping mark while the tests still run", 30)
        assert not kitchen.data().get("stopped_at")  # the run has not finished stopping: the tests are still going
        with pytest.raises(OvernightError) as error:
            runner.start_one(kit, run, CALENDAR, "claude")
        assert str(error.value) == runner.STOPPING_LINE
    finally:
        assert stopper.wait(240) == 0
    wait_for(lambda: kitchen.data().get("stopped_at"), "the run to stop", 120)


def test_a_helper_that_finished_during_a_merge_test_keeps_its_own_end_and_is_merged(kitchen):
    secs_hold(kitchen)
    kitchen.test_cmd = f'{sys.executable} -c "import time; time.sleep(70)"'
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH, SIGNIN), until=in_seconds(50)),
                       env={"STANDIN_HOLD_SECS": json.dumps({"Account sign-in": 4})}, timeout=300)
    assert done.returncode == 0, done.stdout[-800:] + done.stderr[-800:]
    until_utc = layout.parse_utc(kitchen.data()["settings"]["until"])
    signin = next(r for r in kitchen.records() if r["part"]["id"] == SIGNIN)
    exit_at = layout.parse_utc(json.loads(kitchen.run().helper(signin["n"]).exit.read_text())["at"])
    assert exit_at < until_utc  # it ended on its own, before the stop time
    assert signin["end_reason"] == "finished", signin["end_reason"]
    assert layout.parse_utc(signin["ended_at"]) == exit_at
    assert signin.get("merge"), "its finished work was not merged"
    assert kitchen.data()["stop_reason"] == "stop-time"


# ---- 3: a helper never outlives its runner or the stop time ----------------------------------------------------

def test_a_helper_stops_within_seconds_of_its_runner_being_killed(kitchen):
    run, kit = start_held(kitchen)
    (record,) = kitchen.records()
    runner_pid = kitchen.data()["runner_pid"]
    assert procs.any_left(record["pid"])
    os.kill(runner_pid, signal.SIGKILL)
    wait_for(lambda: not procs.any_left(record["pid"]), "the helper to stop after its runner was killed", 25)
    exit_ = json.loads(run.helper(record["n"]).exit.read_text())
    assert exit_["by_wrapper"] == "runner-gone"
    # the morning summary still says the run died, and counts the helper's time to when it really stopped
    built = summary.build(run)
    assert "stopped early" in json.dumps(built)
    hours = built["usage"]["hours"] if isinstance(built.get("usage"), dict) else None
    assert hours is not None and hours < 0.1, built.get("usage")


def test_a_helper_stops_at_the_stop_time_when_its_runner_does_not_(kitchen):
    # the stop time is far enough out that a slow start (a busy machine) still finds the helper running and the
    # runner frozen before it; the wait below has a ceiling well past it
    run, kit = start_held(kitchen, seconds=40)
    (record,) = kitchen.records()
    runner_pid = kitchen.data()["runner_pid"]
    os.kill(runner_pid, signal.SIGSTOP)  # a runner that cannot act
    try:
        wait_for(lambda: not procs.any_left(record["pid"]), "the helper to stop at the stop time", 150)
        wait_for(run.helper(record["n"]).exit.is_file, "the helper's exit.json", 30)
        assert json.loads(run.helper(record["n"]).exit.read_text())["by_wrapper"] == "stop-time"
    finally:
        os.kill(runner_pid, signal.SIGKILL)


# ---- 4: a percent cap the week is already past ----------------------------------------------------------------

def test_a_percent_cap_at_the_weeks_reading_is_refused_and_one_just_under_it_starts(kitchen, capsys, monkeypatch):
    monkeypatch.setattr(claude, "weekly_reading", lambda *a, **k: 80.0)
    text = refused(kitchen, capsys, kitchen.argv(parts=(CHOICE_MATCH,), cap="80%"),
                   "Claude's week is already at 80%, at or past the cap of 80%, so no run starts")
    assert len(text.strip().splitlines()) == 2 or "\n" in text  # one error line, as the other refusals
    monkeypatch.setattr(claude, "weekly_reading", lambda *a, **k: 79.5)
    out = start_in_process(kitchen, monkeypatch, capsys, kitchen.argv(parts=(CHOICE_MATCH,), cap="80%"))
    assert kitchen.data()["settings"]["cap"] == {"kind": "percent", "value": 80}
    assert "at the cap of 80% of Claude's week" in out


# ---- 5: the stop checks hold while the runner's main thread is busy anywhere else -----------------------------
# The checks run on a thread of their own (about once a second), so a merge lock another process holds, a slow
# safety read in a merge or a commit never keeps the cap, the stop time or `stop` waiting.

CLIPBOARD_HISTORY = {"Account sign-in": 300, "History": 5}  # the first part finishes after 5 s; the second is held


def helper_of(kitchen, part_id):
    return next(r for r in kitchen.records() if r["part"]["id"] == part_id)


def ran_seconds(record):
    return (layout.parse_utc(record["ended_at"]) - layout.parse_utc(record["started_at"])).total_seconds()


def test_the_cap_stops_a_helper_while_the_runner_waits_for_the_merge_lock(kitchen):
    secs_hold(kitchen)
    # cap 0.01 h = 36 helper-seconds; the first helper finishes after 5 s and its merge then waits on the lock
    done = kitchen.cli(*kitchen.argv(parts=(CHOICE_MATCH, SIGNIN), until=in_seconds(600), cap="0.01"),
                       env={"STANDIN_HOLD_SECS": json.dumps(CLIPBOARD_HISTORY)})
    assert done.returncode == 0, done.stdout + done.stderr
    run = kitchen.run()
    tree = Path(kitchen.data()["integration_worktree"])
    with merge.merge_lock(tree):  # stands for the Agents screen's Merge click, whose tests run for a long time
        wait_for(lambda: len(kitchen.records()) == 2 and all(r.get("pid") for r in kitchen.records()), "two helpers", 90)
        wait_for(lambda: run.stopping.exists(), "the stopping mark while the merge lock is held", 150)
        held = helper_of(kitchen, SIGNIN)
        wait_for(lambda: not procs.any_left(held["pid"]), "the held helper to stop at the cap", 30)
        assert not kitchen.data().get("stopped_at")  # the runner is still waiting on the lock
    wait_for(lambda: kitchen.data().get("stopped_at"), "the run to stop", 120)
    signin = helper_of(kitchen, SIGNIN)
    assert signin["end_reason"] == "cap" and kitchen.data()["stop_reason"] == "cap"
    assert ran_seconds(signin) < 60, ran_seconds(signin)  # the cap is 36 helper-seconds (the other ran about 5)


def test_the_cap_stops_a_helper_while_a_merge_reads_the_history(kitchen, monkeypatch):
    secs_hold(kitchen)
    monkeypatch.setenv("STANDIN_HOLD_SECS", json.dumps(CLIPBOARD_HISTORY))
    real = merge._history_holds
    slept = []

    def slow(*a, **k):
        if not slept:
            slept.append(1)
            time.sleep(60)  # stands for a long history read (its limit is 300 s)
        return real(*a, **k)

    monkeypatch.setattr(merge, "_history_holds", slow)
    code = overnight_main(kitchen.argv("--foreground", parts=(CHOICE_MATCH, SIGNIN), until=in_seconds(600), cap="0.01"))
    assert code == 0
    signin = helper_of(kitchen, SIGNIN)
    assert signin["end_reason"] == "cap"
    assert ran_seconds(signin) < 55, ran_seconds(signin)  # 36 helper-seconds is the cap; the read took 60 s


def test_a_stop_while_the_merge_lock_is_held_writes_the_mark_and_refuses_a_start(kitchen):
    secs_hold(kitchen)
    done = kitchen.cli(*kitchen.argv(parts=(CHOICE_MATCH, SIGNIN), until=in_seconds(600)),
                       env={"STANDIN_HOLD_SECS": json.dumps(CLIPBOARD_HISTORY)})
    assert done.returncode == 0, done.stdout + done.stderr
    run = kitchen.run()
    kit = layout.find_kit(kitchen.repo, kitchen.home)
    tree = Path(kitchen.data()["integration_worktree"])
    with merge.merge_lock(tree):
        wait_for(lambda: len(kitchen.records()) == 2 and all(r.get("pid") for r in kitchen.records()), "two helpers", 90)
        wait_for(lambda: (helper_of(kitchen, CHOICE_MATCH).get("end_reason") or
                          run.helper(helper_of(kitchen, CHOICE_MATCH)["n"]).exit.is_file()), "the first helper to finish", 60)
        time.sleep(2)  # its merge now waits on the lock
        held = helper_of(kitchen, SIGNIN)
        stopper = subprocess.Popen([sys.executable, "-m", "gatekeeper.overnight", "stop", *kitchen.where()],
                                   env={**os.environ, **kitchen.env}, stdout=subprocess.PIPE, text=True, cwd=kitchen.repo)
        try:
            wait_for(lambda: run.stopping.exists(), "the stopping mark while the lock is held", 15)
            with pytest.raises(OvernightError) as error:
                runner.start_one(kit, run, CALENDAR, "claude")
            assert str(error.value) == runner.STOPPING_LINE
            wait_for(lambda: not procs.any_left(held["pid"]), "the held helper to stop", 15)
            assert not kitchen.data().get("stopped_at")
        finally:
            pass
    out = stopper.communicate(timeout=240)[0]
    assert stopper.returncode == 0 and "Asked the run to stop" in out, out
    wait_for(lambda: kitchen.data().get("stopped_at"), "the run to stop", 120)
    assert kitchen.data()["stop_reason"] == "stopped"


def test_finish_stops_every_running_helper_before_any_helpers_end_steps(kitchen, monkeypatch):
    secs_hold(kitchen)
    done = kitchen.cli(*kitchen.argv(parts=(CHOICE_MATCH, SIGNIN), until=in_seconds(600)),
                       env={"STANDIN_HOLD_SECS": json.dumps({"Account sign-in": 300, "History": 20})})
    assert done.returncode == 0, done.stdout + done.stderr
    run = kitchen.run()
    runner_pid = kitchen.data()["runner_pid"]
    wait_for(lambda: len(kitchen.records()) == 2 and all(r.get("pid") for r in kitchen.records()), "two helpers", 120)
    os.kill(runner_pid, signal.SIGSTOP)  # this test calls `finish` itself: the runner must not (the first helper holds 20 s)
    try:
        first, held = helper_of(kitchen, CHOICE_MATCH), helper_of(kitchen, SIGNIN)
        assert first["n"] < held["n"]
        wait_for(run.helper(first["n"]).exit.is_file, "the first helper to finish", 90)
        assert not first.get("ended_at") and procs.any_left(held["pid"])
        night = runner.Night(run)
        seen = []
        real = merge.try_merge

        def watching(*a, **k):
            seen.append(procs.any_left(held["pid"]))  # is the higher-numbered helper still running at this merge?
            return real(*a, **k)

        monkeypatch.setattr(merge, "try_merge", watching)
        night.finish("stopped")
    finally:
        os.kill(runner_pid, signal.SIGKILL)
    assert seen == [False], seen
    assert helper_of(kitchen, CHOICE_MATCH)["end_reason"] == "finished"
    assert helper_of(kitchen, SIGNIN)["end_reason"] == "stopped"


def test_a_helper_that_finished_during_another_helpers_merge_gets_its_own_end_time(kitchen):
    secs_hold(kitchen)
    kitchen.test_cmd = f'{sys.executable} -c "import time; time.sleep(25)"'
    # the first finishes after 3 s and its merge test runs 25 s; the second finishes after 8 s, during it
    done = kitchen.cli(*kitchen.argv(parts=(CHOICE_MATCH, SIGNIN), until=in_seconds(600)),
                       env={"STANDIN_HOLD_SECS": json.dumps({"Account sign-in": 8, "History": 3})})
    assert done.returncode == 0, done.stdout + done.stderr
    run = kitchen.run()
    try:
        wait_for(lambda: len(kitchen.records()) == 2 and all(r.get("ended_at") for r in kitchen.records()),
                 "both helpers to end", 240)
    finally:
        stop_run(kitchen)
    signin = helper_of(kitchen, SIGNIN)
    exit_at = layout.parse_utc(json.loads(run.helper(signin["n"]).exit.read_text())["at"])
    assert signin["end_reason"] == "finished"
    assert layout.parse_utc(signin["ended_at"]) == exit_at, (signin["ended_at"], exit_at)


# ---- 3: the stop thread, `finish` and the first stop reason (a hand-made run, no `up`, no model) -------------------

HAND_RUN = "20261209-hand"


def hand_run(tmp_path, until_minutes=10):
    """A git project with the kit file, a kit home and a run folder shaped as `start` writes it; returns
    (run paths, project, home)."""
    proj = tmp_path / "proj"
    proj.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=proj, check=True, capture_output=True)
    (proj / "a.txt").write_text("a\n")
    subprocess.run(["git", "add", "-A"], cwd=proj, check=True, capture_output=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c"], cwd=proj,
                   check=True, capture_output=True)
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=proj, check=True, capture_output=True, text=True).stdout.strip()
    home = tmp_path / "kithome"
    copy = home / "copy"
    copy.mkdir(parents=True)
    (proj / ".git" / "relate-kit.env").write_text(f"RELATE_COPY={copy}\nRELATE_MODE=tell\nRELATE_PERSON=p1\n")
    root = layout.run_root(home, HAND_RUN)
    root.mkdir(parents=True)
    until = (datetime.now(timezone.utc) + timedelta(minutes=until_minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
    layout.write_json(root / "run.json", {
        "id": HAND_RUN, "display_name": "All-Nighter", "project": str(proj), "home": str(home), "copy": str(copy),
        "mode": "tell", "person": "p1",
        "settings": {"parts": [{"id": "p1", "title": "P one"}], "until": until, "cap": {"kind": "hours", "value": 6},
                     "test": None, "test_timeout_min": 20, "codex": False, "claude": False, "helpers": 2,
                     "model": "m", "idea": None, "claude_cmd": "claude", "codex_cmd": "codex", "modal": False},
        "started_at": layout.utc_now(), "runner_pid": None, "caffeinate_pid": None, "base_branch": "main",
        "base_commit": base, "integration_branch": f"overnight/{HAND_RUN}/merged",
        "integration_worktree": str(root / "worktrees" / "merged"), "stopped_at": None, "stop_reason": None,
        "notes": []})
    return layout.RunPaths(root), proj, home


def hand_helper(run, n, seconds=120):
    """A helper-shaped process group (the stamp wrapper leading a `sleep`) and its running record."""
    paths = run.helper(n)
    paths.root.mkdir(parents=True, exist_ok=True)
    pid = procs.spawn_stamped(["/bin/sleep", str(seconds)], run.root, dict(os.environ), paths)
    # wait until the wrapper is ready: its pump threads open the stream file only after it has set its SIGTERM
    # handler, so a stop before that (a slow machine) would kill it with no exit note
    ready_by = time.monotonic() + 30
    while not paths.stream.exists() and time.monotonic() < ready_by:
        time.sleep(0.05)
    assert paths.stream.exists(), "the stamp wrapper never got ready"
    record = {"n": n, "part": {"id": f"p{n}", "title": f"P {n}"}, "program": "claude", "session": f"s{n}",
              "branch": f"overnight/{HAND_RUN}/{n:02d}", "worktree": str(run.root / "worktrees" / f"{n:02d}"),
              "pid": pid, "started_at": layout.utc_now()}
    layout.write_json(paths.record, record)
    return record


def reap(pid):
    if isinstance(pid, int) and procs.any_left(pid):
        procs.stop_group(pid, runner.STAMP, grace=1)


@pytest.fixture
def quiet_finish(monkeypatch):
    monkeypatch.setattr(summary, "demo_snapshot", lambda kit, idea: {"steps": [], "note": ""})
    monkeypatch.setattr(summary, "write", lambda run: {})


def test_a_start_that_was_building_its_helper_when_the_stop_came_is_ended_with_the_run(tmp_path, monkeypatch, quiet_finish):
    """The Start holds run_lock and has passed its check; the mark is written without the lock; `finish` waits for
    the Start (one last listing under the lock) and ends the helper it made, before `stopped_at` is written."""
    run, proj, home = hand_run(tmp_path)
    kit = layout.find_kit(proj, home)
    entered, go = threading.Event(), threading.Event()
    monkeypatch.setattr(runner, "up_running", lambda kit: True)
    monkeypatch.setattr(runner.plan, "read_plan", lambda copy, idea=None: {
        "parts": [{"id": "p9", "title": "P nine"}], "versions": [{}], "fork": False})
    monkeypatch.setattr(runner.plan, "why_not", lambda *a, **k: None)

    def slow_ready(cmd, environ):  # stands for `claude --version`, the worktree and the hooks
        entered.set()
        assert go.wait(120)

    monkeypatch.setattr(runner, "_claude_ready", slow_ready)
    made = {}

    def start_helper(self, the_plan, part, program):
        n = self.claim_number()
        made["record"] = hand_helper(self.run, n, seconds=120)
        return made["record"]

    monkeypatch.setattr(runner.Night, "start_helper", start_helper)
    agent = threading.Thread(target=lambda: runner.start_one(kit, run, "p9", "claude"))
    agent.start()
    finisher = None
    try:
        assert entered.wait(60)
        night = runner.Night(run)
        night.stop_reason = "stop-time"
        finisher = threading.Thread(target=lambda: night.finish("stop-time"))
        finisher.start()
        wait_for(run.stopping.exists, "the stopping mark, written without the Start's lock", 30)
        time.sleep(2)
        assert finisher.is_alive()  # `finish` waits for the Start; stopped_at is not written yet
        assert not (layout.read_json(run.run_json) or {}).get("stopped_at")
        go.set()
        finisher.join(120)
        agent.join(120)
        assert not finisher.is_alive()
        record = layout.read_json(run.helper(made["record"]["n"]).record)
        assert record.get("ended_at") and record.get("end_reason") == "stop-time", record
        assert not procs.any_left(record["pid"])
        assert (layout.read_json(run.run_json) or {}).get("stopped_at")
        assert runner.state_of(run)["helpers"][-1]["state"] != "running"
    finally:
        go.set()
        if finisher is not None:
            finisher.join(60)
        agent.join(60)
        reap((made.get("record") or {}).get("pid"))


def test_a_failed_stop_on_the_checker_thread_is_tried_again_by_the_next_check(tmp_path):
    run, proj, home = hand_run(tmp_path)
    record = hand_helper(run, 1)
    try:
        night = runner.Night(run)
        layout.write_json(run.stop_request, {"at": layout.utc_now()})
        real = night.stop_group_of
        calls = []

        def flaky(rec):
            calls.append(rec["n"])
            if len(calls) == 1:
                raise OSError(35, "Resource temporarily unavailable")  # `ps` could not be started
            return real(rec)

        night.stop_group_of = flaky
        with pytest.raises(OSError):
            night.stop_check()  # the checker thread logs this and goes on
        assert night.stop_reason == "stopped"
        wait_for(lambda: (time.sleep(1.1), night.stop_check(), not procs.any_left(record["pid"]))[-1],
                 "the next check to stop the helper", 60)
        assert len(calls) >= 2
        assert 1 in night.stop_done
        before = len(calls)
        night.stop_check()
        assert len(calls) == before  # once the group is gone it is left alone
    finally:
        reap(record["pid"])


def test_watch_leaves_a_helper_the_checker_just_stopped_to_finish_with_the_runs_reason(tmp_path, monkeypatch):
    """Forced interleaving: the main thread's `watch` has passed its stop_reason check for this helper when the
    checker thread stops it; `natural_end` then reads the wrapper's exit note (the signal's code, "error")."""
    run, proj, home = hand_run(tmp_path)
    record = hand_helper(run, 1)
    try:
        night = runner.Night(run)
        real_natural = runner.Night.natural_end
        ended = []

        def natural_with_checker_in_between(self, rec):
            if self.stop_reason is None:  # the checker thread acts here
                self.stop_reason = "stop-time"
                self.stopped_early[int(rec["n"])] = layout.utc_now()
                self.stop_group_of(rec)
            return real_natural(self, rec)

        monkeypatch.setattr(runner.Night, "natural_end", natural_with_checker_in_between)
        monkeypatch.setattr(runner.Night, "end_helper",
                            lambda self, rec, reason, leftovers=True, ended_at=None: ended.append(reason))
        night.watch(runner._records(run))
        assert ended == []
        # and `finish`'s way of ending it uses the run's reason and the exit note's time
        monkeypatch.setattr(runner.Night, "natural_end", real_natural)
        night.stopped_early[1] = "2000-01-01T00:00:00Z"  # the checker's guess, long before the helper really stopped
        record = layout.read_json(run.helper(1).record)
        got = []
        monkeypatch.setattr(runner.Night, "end_helper",
                            lambda self, rec, reason, leftovers=True, ended_at=None: got.append((reason, ended_at)))
        night.stop_and_end(record, "stop-time")
        exit_at = layout.read_json(run.helper(1).exit)["at"]
        assert got == [("stop-time", exit_at)], got
    finally:
        reap(record["pid"])


def test_the_first_stop_reason_wins_in_the_loop_the_run_json_and_the_helpers(tmp_path, monkeypatch, quiet_finish):
    """The checker notes the cap while `tick` is inside `fill`, which then returns "no-parts": the cap stands."""
    run, proj, home = hand_run(tmp_path)
    monkeypatch.setattr(power, "start_caffeinate", lambda pid: None)
    record = hand_helper(run, 1)

    def tick(self):
        self.set_stop_reason("cap", "usage-cap")  # what look_for_stop on the checker thread does
        self.mark_stopping("cap")
        return "no-parts"

    monkeypatch.setattr(runner.Night, "tick", tick)
    try:
        runner.run_loop(run.root)
        data = layout.read_json(run.run_json)
        assert run.stopping.read_text().strip() == "cap"
        assert data["stop_reason"] == "cap" and data.get("stop_cause") == "usage-cap", data
        assert layout.read_json(run.helper(1).record)["end_reason"] == "cap"
    finally:
        reap(record["pid"])


def test_a_signal_or_a_late_reason_never_replaces_the_first_stop_reason(tmp_path):
    run, proj, home = hand_run(tmp_path)
    night = runner.Night(run)
    assert night.set_stop_reason("stopped") == "stopped"
    layout.write_json(run.helper(1).record, {"n": 1})
    night.settings["until"] = "2020-01-01T00:00:00Z"
    night.look_for_stop()  # the stop time has passed too, but the first reason stands
    assert night.set_stop_reason("cap", "usage-cap") == "stopped"
    assert night.stop_reason == "stopped" and night.cause is None
    assert run.stopping.read_text().strip() == "stopped"


def test_the_mark_is_written_once_on_a_disk_without_hard_links(tmp_path, monkeypatch, quiet_finish):
    run, proj, home = hand_run(tmp_path)

    def no_links(src, dst, *a, **k):
        raise OSError(1, "Operation not permitted")  # exFAT, some network shares

    monkeypatch.setattr(runner.os, "link", no_links)
    night = runner.Night(run)
    night.mark_stopping("cap")
    night.mark_stopping("stopped")  # the first reason stays
    assert run.stopping.read_text() == "cap\n"
    assert not list(run.root.glob("stopping.*.tmp"))
    # `finish` goes on to stop the helpers and write the stop record even when the mark cannot be made at all
    run.stopping.unlink()
    record = hand_helper(run, 1)
    def no_mark(self, reason):
        raise OSError(30, "Read-only file system")

    monkeypatch.setattr(runner.Night, "mark_stopping", no_mark)
    try:
        runner.Night(run).finish("stopped")
        assert not procs.any_left(record["pid"])
        assert layout.read_json(run.run_json)["stopped_at"]
    finally:
        reap(record["pid"])


def test_a_start_writing_its_record_again_after_finishs_first_pass_does_not_leave_it_running(tmp_path, monkeypatch, quiet_finish):
    """The Start (holding run_lock) has written its record with a pid; finish's first, lock-free pass ends it; then
    the Start writes its own in-memory copy again, which wipes `ended_at`. The last listing under the lock ends any
    record that still says running, whether or not the first pass tried it."""
    run, proj, home = hand_run(tmp_path)
    kit = layout.find_kit(proj, home)
    monkeypatch.setattr(runner, "up_running", lambda kit: True)
    monkeypatch.setattr(runner.plan, "read_plan", lambda copy, idea=None: {
        "parts": [{"id": "p9", "title": "P nine"}], "versions": [{}], "fork": False})
    monkeypatch.setattr(runner.plan, "why_not", lambda *a, **k: None)
    monkeypatch.setattr(runner, "_claude_ready", lambda cmd, environ: None)
    written, first_pass_done, made = threading.Event(), threading.Event(), {}
    check_refs = runner.Night.check_refs

    def after_first_pass(self):  # `finish` calls this right after its first, lock-free listing
        first_pass_done.set()
        return check_refs(self)

    monkeypatch.setattr(runner.Night, "check_refs", after_first_pass)

    def start_helper(self, the_plan, part, program):
        n = self.claim_number()
        rec = hand_helper(self.run, n, seconds=60)
        made["record"] = rec
        written.set()
        first_pass_done.wait(60)
        layout.write_json(self.run.helper(n).record, dict(rec, start_commit="abc"))  # its second write, from its own copy
        return rec

    monkeypatch.setattr(runner.Night, "start_helper", start_helper)
    agent = threading.Thread(target=lambda: runner.start_one(kit, run, "p9", "claude"))
    agent.start()
    try:
        assert written.wait(30)
        runner.Night(run).finish("stop-time")
        agent.join(60)
        record = layout.read_json(run.helper(made["record"]["n"]).record)
        assert layout.read_json(run.run_json)["stopped_at"]
        assert record.get("ended_at") and record["end_reason"] == "stop-time"
        assert not procs.any_left(record["pid"])
    finally:
        reap((made.get("record") or {}).get("pid"))


def test_a_start_adding_to_its_record_keeps_what_the_run_wrote_to_it_meanwhile(tmp_path):
    run, proj, home = hand_run(tmp_path)
    night = runner.Night(run)
    held = {"n": 1, "pid": 5, "part": {"id": "p1", "title": "P"}}
    layout.write_json(run.helper(1).record, dict(held, ended_at="2026-01-01T00:00:00Z", end_reason="stopped",
                                                 wip_commit="abc123"))
    merged = night.add_to_record(1, held, start_commit="def")
    on_disk = layout.read_json(run.helper(1).record)
    assert merged == on_disk
    assert on_disk["start_commit"] == "def" and on_disk["ended_at"] and on_disk["wip_commit"] == "abc123"


def test_a_helper_ended_twice_keeps_the_work_in_progress_commit_of_the_first_end(tmp_path):
    run, proj, home = hand_run(tmp_path)
    night = runner.Night(run)
    record = hand_helper(run, 1, seconds=1)
    try:
        record["wip_commit"] = "abc123"  # nothing is left to commit now: the worktree does not exist
        record["ended_at"] = "2026-01-01T00:00:00Z"  # it was ended once already
        ended = night.end_helper(record, "stopped")
        assert ended["wip_commit"] == "abc123"
    finally:
        reap(record["pid"])


def test_a_mark_that_cannot_be_written_does_not_keep_the_checker_from_stopping_helpers(tmp_path, monkeypatch):
    run, proj, home = hand_run(tmp_path)
    record = hand_helper(run, 1, seconds=60)
    try:
        night = runner.Night(run)
        layout.write_json(run.stop_request, {"at": layout.utc_now()})
        tries = []

        def no_room(self, reason):
            tries.append(reason)
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(runner.Night, "mark_stopping", no_room)
        night.stop_check()  # does not raise
        assert night.stop_reason == "stopped" and night.stopped_early
        deadline = time.monotonic() + 10
        while procs.any_left(record["pid"]) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not procs.any_left(record["pid"])
        assert "the stopping mark could not be written: [Errno 28]" in run.log.read_text()
        time.sleep(1.05)
        night.stop_check()  # the next check tries the mark again
        assert len(tries) == 2
        assert run.log.read_text().count("the stopping mark could not be written") == 1  # said once
    finally:
        reap(record["pid"])


def test_a_mark_that_cannot_be_written_is_logged_once_even_when_two_threads_try_it_alternately(tmp_path, monkeypatch):
    """The error text holds each thread's own temporary file name, so only the error number may be compared."""
    from concurrent.futures import ThreadPoolExecutor
    run, proj, home = hand_run(tmp_path)
    night = runner.Night(run)
    night.set_stop_reason("stopped")
    real = Path.write_text

    def no_room(self, *args, **kwargs):
        if self.name.startswith("stopping."):
            raise OSError(28, "No space left on device", str(self))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", no_room)
    with ThreadPoolExecutor(max_workers=1) as one, ThreadPoolExecutor(max_workers=1) as other:
        for _ in range(5):
            one.submit(night.look_for_stop).result(30)
            other.submit(night.look_for_stop).result(30)
    assert not run.stopping.exists()
    assert run.log.read_text().count("the stopping mark could not be written") == 1


def test_one_check_stops_every_running_helper_when_the_log_cannot_be_written(tmp_path, monkeypatch):
    run, proj, home = hand_run(tmp_path)
    records = [hand_helper(run, n, seconds=60) for n in (1, 2, 3)]
    try:
        night = runner.Night(run)
        layout.write_json(run.stop_request, {"at": layout.utc_now()})

        def full_disk(run, line):
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(runner, "log", full_disk)
        night.stop_check()  # does not raise
        deadline = time.monotonic() + 15
        while any(procs.any_left(r["pid"]) for r in records) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert [procs.any_left(r["pid"]) for r in records] == [False, False, False]
        assert set(night.stopped_early) == {1, 2, 3}
    finally:
        for r in records:
            reap(r["pid"])


def test_a_helper_that_started_and_was_stopped_at_once_is_not_logged_as_not_started(tmp_path, monkeypatch):
    """The Start's `add_to_record` returns the record as it is on disk; when the run's stop ended the helper between
    its spawn and that call, the returned record has an `end_reason` although the helper did start."""
    run, proj, home = hand_run(tmp_path)
    night = runner.Night(run)
    part = {"id": "p1", "title": "P one"}
    worktree = run.root / "worktrees" / "01"
    worktree.mkdir(parents=True)
    monkeypatch.setattr(runner.workspace, "make_helper_worktree", lambda *a, **k: {
        "worktree": worktree, "branch": "b", "start_commit": "abc"})
    monkeypatch.setattr(runner.workspace, "ensure_hooks", lambda *a, **k: (True, ""))
    removed = []
    monkeypatch.setattr(runner.workspace, "remove_worktree", lambda kit, w: removed.append(w) or (True, "removed"))

    def spawn_then_stop(ctx):
        record = {"n": ctx.n, "part": {"id": "p1", "title": "P one"}, "program": "claude", "pid": 4242,
                  "worktree": str(worktree), "branch": "b", "end_reason": None}
        layout.write_json(run.helper(ctx.n).record, dict(record, ended_at=layout.utc_now(), end_reason="stop-time"))
        return record  # the Start's own copy still says running

    monkeypatch.setattr(runner.claude, "start", spawn_then_stop)
    night.start_helper({"versions": [{}]}, part, "claude")
    text = run.log.read_text()
    assert "not started" not in text
    assert "started claude, process 4242" in text and "stop-time" in text
    assert removed == [] and "p1" not in night.skip_lines


def test_finish_still_ends_helpers_and_writes_the_stop_record_when_the_log_cannot_be_written(tmp_path, monkeypatch, quiet_finish):
    run, proj, home = hand_run(tmp_path)
    record = hand_helper(run, 1, seconds=60)
    try:
        night = runner.Night(run)

        def full_disk(run, line):
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(runner, "log", full_disk)
        night.finish("stop-time")  # does not raise
        assert layout.read_json(run.run_json)["stopped_at"]
        assert layout.read_json(run.helper(1).record)["end_reason"] == "stop-time"
        assert not procs.any_left(record["pid"])
    finally:
        reap(record["pid"])


def test_the_error_note_is_kept_in_run_json_when_the_log_cannot_be_written(tmp_path, monkeypatch, quiet_finish):
    run, proj, home = hand_run(tmp_path)
    night = runner.Night(run)

    def full_disk(run, line):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(runner, "log", full_disk)
    night.finish("error", error="boom")  # does not raise
    assert "the run stopped with an error: boom" in layout.read_json(run.run_json)["notes"]


def test_a_helper_with_a_card_is_recorded_as_ended_when_the_log_cannot_be_written(tmp_path, monkeypatch, quiet_finish):
    """`end_helper` logs the card line before it saves the ended record: a log that raises there must not leave the
    record running."""
    run, proj, home = hand_run(tmp_path)
    record = hand_helper(run, 1, seconds=60)
    try:
        night = runner.Night(run)

        def full_disk(run, line):
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(runner, "log", full_disk)
        monkeypatch.setattr(runner.cards, "from_claude", lambda stream, part, n: ["card"])
        monkeypatch.setattr(runner.cards, "save", lambda run, found: list(found))
        night.finish("stop-time")  # does not raise
        assert layout.read_json(run.run_json)["stopped_at"]
        assert layout.read_json(run.helper(1).record)["end_reason"] == "stop-time"
        assert not procs.any_left(record["pid"])
    finally:
        reap(record["pid"])


def test_a_group_left_running_is_logged_without_stopping_the_loop_when_the_log_cannot_be_written(tmp_path, monkeypatch):
    run, proj, home = hand_run(tmp_path)
    night = runner.Night(run)

    def full_disk(run, line):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(runner, "log", full_disk)
    monkeypatch.setattr(runner, "GROUP_WAIT", 0.2)
    monkeypatch.setattr(runner.procs, "stop_group", lambda pid, stamp, **k: False)
    monkeypatch.setattr(runner.procs, "any_left", lambda pid: True)
    night.stop_group_of({"n": 1, "pid": 4242})  # does not raise


def test_the_stopping_mark_problem_is_logged_once_across_the_checker_and_finish(tmp_path, monkeypatch, quiet_finish):
    run, proj, home = hand_run(tmp_path)
    night = runner.Night(run)
    night.set_stop_reason("stopped")

    def no_room(self, reason):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(runner.Night, "mark_stopping", no_room)
    night.look_for_stop()  # the checker logs it
    night.finish("stopped")  # finish does not log it again
    assert run.log.read_text().count("the stopping mark could not be written") == 1


def test_end_helper_drops_an_earlier_wip_commit_for_a_record_not_ended_before(tmp_path, monkeypatch):
    run, proj, home = hand_run(tmp_path)
    night = runner.Night(run)
    record = {"n": 1, "part": {"id": "p1", "title": "P 1"}, "program": "claude", "session": "s1", "branch": None,
              "worktree": str(run.root / "worktrees" / "01"), "wip_commit": "abc123", "started_at": layout.utc_now()}
    run.helper(1).root.mkdir(parents=True, exist_ok=True)
    layout.write_json(run.helper(1).record, record)
    ended = night.end_helper(dict(record), "stopped", leftovers=False)
    assert ended["wip_commit"] is None
    again = night.end_helper(dict(ended, wip_commit="abc123"), "stopped", leftovers=False)  # ended before: keeps it
    assert again["wip_commit"] == "abc123"


def _full_disk(monkeypatch):
    def full_disk(run, line):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(runner, "log", full_disk)


def test_a_helper_with_a_drafted_done_when_list_is_recorded_as_ended_when_the_log_cannot_be_written(tmp_path, monkeypatch):
    run, proj, home = hand_run(tmp_path)
    night = runner.Night(run)
    record = {"n": 1, "part": {"id": "p1", "title": "P 1"}, "program": "claude", "session": "s1", "branch": None,
              "worktree": str(run.root / "worktrees" / "01"), "started_at": layout.utc_now()}
    run.helper(1).root.mkdir(parents=True, exist_ok=True)
    layout.write_json(run.helper(1).record, record)
    monkeypatch.setattr(night, "last_message", lambda record: "text")
    monkeypatch.setattr(runner.donewhen, "draft_lines", lambda text: ["one"])
    monkeypatch.setattr(runner.donewhen, "save_draft", lambda home, part, items: {"items": items})
    _full_disk(monkeypatch)
    night.end_helper(dict(record), "needs-person", leftovers=False)  # does not raise
    saved = layout.read_json(run.helper(1).record)
    assert saved["end_reason"] == "needs-person" and saved["drafted_done_when"] is True


def test_the_unsafe_result_is_saved_when_the_log_cannot_be_written(tmp_path, monkeypatch):
    run, proj, home = hand_run(tmp_path)
    night = runner.Night(run)
    record = {"n": 1, "part": {"id": "p1", "title": "P 1"}, "program": "claude", "session": "s1", "branch": "b",
              "worktree": str(run.root / "worktrees" / "01"), "started_at": layout.utc_now()}
    run.helper(1).root.mkdir(parents=True, exist_ok=True)
    layout.write_json(run.helper(1).record, record)
    monkeypatch.setattr(runner.merge, "unsafe_check", lambda *a, **k: ("it holds a private key", "tip1"))
    _full_disk(monkeypatch)
    night.check_unsafe(dict(record), record["part"], Path(record["worktree"]))  # does not raise
    assert layout.read_json(run.helper(1).record)["unsafe"]["reason"] == "it holds a private key"


def test_the_ref_changes_are_saved_when_the_log_cannot_be_written(tmp_path, monkeypatch):
    run, proj, home = hand_run(tmp_path)
    night = runner.Night(run)
    night.data["refs_at_start"] = {"refs/heads/x": "a" * 40}
    monkeypatch.setattr(runner, "refs_of", lambda project, run_id: {})
    _full_disk(monkeypatch)
    night.check_refs()  # does not raise
    assert layout.read_json(run.run_json)["ref_changes"][0]["ref"] == "refs/heads/x"
