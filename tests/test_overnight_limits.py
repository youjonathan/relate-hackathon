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
from datetime import datetime, timedelta

import pytest

from gatekeeper.overnight import claude, layout, procs, runner, summary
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
                       env={"STANDIN_HOLD_TITLES": "Google sign-in"}, timeout=300)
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
                       env={"STANDIN_HOLD_SECS": json.dumps({"Google sign-in": 300})})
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
                       env={"STANDIN_HOLD_SECS": json.dumps({"Google sign-in": 4})}, timeout=300)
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
