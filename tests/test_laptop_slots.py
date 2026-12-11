"""This laptop's limits for All-Nighter helpers (switch `laptop_slots`, `src/gatekeeper/overnight/slots.py`): the four
settings, the browser and full-test-run slots (one blocking wait), headless only, the load line in the hand-out, and the
clean-up after a crash. Stand-in helpers only: no model call, the Keychain never read."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from gatekeeper import switches
from gatekeeper.overnight import layout, power, procs, prompt, slots
from gatekeeper.overnight.__main__ import main as overnight_main
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_hooks import CHOICE_MATCH, world  # noqa: F401  (the `world` fixture)
from test_overnight_run import SIGNIN, WRAPPER, kitchen, never_the_real_keychain, say  # noqa: F401  (fixtures)
from test_overnight_takes_next import argv as next_argv, leaves, next_on, taking_rows  # noqa: F401  (the `next_on` fixture)

SRC = str(Path(__file__).resolve().parents[1] / "src")


def _switch_on(monkeypatch, name):
    for env in (ENV, os.environ):
        names = [n for n in env.get("RELATE_SWITCHES_ON", "").split(",") if n.strip()]
        monkeypatch.setitem(env, "RELATE_SWITCHES_ON", ",".join(names + [name]))


@pytest.fixture
def slots_on(monkeypatch):
    """The switch `laptop_slots` on here and in every program a test starts (asked for before `kitchen`)."""
    _switch_on(monkeypatch, slots.SWITCH)


def _slot_cli(home, kind, *step, env=None):
    return subprocess.Popen([sys.executable, "-m", "gatekeeper.overnight", "slot", kind, "--home", str(home), "--", *step],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            env={**os.environ, "PYTHONPATH": SRC, **(env or {})})


# a stand-in step: writes `start`, waits until its gate file is gone (or a time limit), writes `end`
STEP = ("import json, os, sys, time\n"
        "log, name, gate = sys.argv[1:4]\n"
        "open(log, 'a').write(json.dumps(['start', name, time.time()]) + '\\n')\n"
        "end = time.monotonic() + 60\n"
        "while os.path.exists(gate) and time.monotonic() < end:\n"
        "    time.sleep(0.05)\n"
        "open(log, 'a').write(json.dumps(['end', name, time.time()]) + '\\n')\n")


def _events(path):
    try:
        return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    except OSError:
        return []


def _text(path):
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return ""


def _started(path):
    return [e[1] for e in _events(path) if e[0] == "start"]


# ---- the switch and the settings --------------------------------------------------------------------------

def test_the_switch_is_listed_in_the_shipped_file():
    assert "laptop_slots" in json.loads(switches.FILE.read_text())


def test_the_settings_have_their_defaults_and_keep_what_the_owner_sets(tmp_path):
    assert slots.read_settings(tmp_path) == {"helpers": 2, "browsers": 2, "test_runs": 1, "load_line": 1.5}
    values = slots.write_settings(tmp_path, {"browsers": 3, "load_line": 2.5, "helpers": None})
    assert values == {"helpers": 2, "browsers": 3, "test_runs": 1, "load_line": 2.5}
    assert slots.read_settings(tmp_path) == values
    assert [p.name for p in sorted(slots.slot_dir(tmp_path).iterdir())] == [
        "browser-0.lock", "browser-1.lock", "browser-2.lock", "test-0.lock"]
    for bad in ({"helpers": 5}, {"browsers": 0}, {"test_runs": True}, {"load_line": 0}, {"load_line": -1.0}):
        with pytest.raises(slots.SlotError):
            slots.write_settings(tmp_path, bad)
    assert slots.read_settings(tmp_path) == values   # a refused value changes nothing
    slots.settings_path(tmp_path).write_text('{"helpers": 9, "browsers": "two", "test_runs": 2}')
    assert slots.read_settings(tmp_path) == {"helpers": 2, "browsers": 2, "test_runs": 2, "load_line": 1.5}


def test_the_laptop_command_shows_and_sets_the_numbers_and_refuses_while_the_switch_is_off(slots_on, kitchen, capsys):
    assert overnight_main(["laptop", *kitchen.where()]) == 0
    text = say(capsys)
    assert "Helpers at once: 2\n" in text and "Full test runs at once: 1\n" in text
    assert overnight_main(["laptop", "--browsers", "3", "--load-line", "2", *kitchen.where()]) == 0
    assert "Helpers that may run a test browser or a server at once: 3\n" in say(capsys)
    assert slots.read_settings(kitchen.home)["load_line"] == 2.0
    assert overnight_main(["laptop", "--test-runs", "9", *kitchen.where()]) == 1
    assert say(capsys) == "error: test runs must be a whole number from 1 to 4\n"


def test_with_the_switch_off_the_laptop_command_refuses_in_one_line(laptop_slots_off, kitchen, capsys):
    assert overnight_main(["laptop", *kitchen.where()]) == 1
    assert say(capsys) == ("error: this laptop's limits are switched off here (the switch laptop_slots in "
                           "src/gatekeeper/app/switches.json)\n")
    assert not slots.settings_path(kitchen.home).exists()


# ---- the slots ------------------------------------------------------------------------------------------

def test_a_taker_waits_with_one_blocking_wait_and_never_sleeps_and_looks(tmp_path, monkeypatch):
    slots.write_settings(tmp_path, {"test_runs": 1})
    first = slots.take(tmp_path, "test")
    assert first is not None and not first.waited

    def no_sleep(seconds):
        raise AssertionError("a slot wait must not sleep and look again")

    monkeypatch.setattr(slots.time, "sleep", no_sleep)
    got, waited = [], threading.Event()
    taker = threading.Thread(target=lambda: got.append(slots.take(tmp_path, "test", on_wait=waited.set)))
    taker.start()
    assert waited.wait(10)
    threading.Event().wait(0.3)
    assert not got   # still waiting while the first holds the only slot
    first.release()
    taker.join(10)
    assert got and got[0] is not None and got[0].waited
    got[0].release()


def test_a_wait_ends_without_a_slot_when_the_run_stops(tmp_path):
    slots.write_settings(tmp_path, {"test_runs": 1})
    held = slots.take(tmp_path, "test")
    wake, got = threading.Event(), []
    taker = threading.Thread(target=lambda: got.append(slots.take(tmp_path, "test", wake=wake, on_wait=lambda: None)))
    taker.start()
    wake.set()   # what `Night.stop_check` does for each wait going on when the run stops
    taker.join(10)
    assert got == [None]
    held.release()
    again = slots.take(tmp_path, "test")   # the abandoned wait took nothing for good
    assert again is not None
    again.release()


def test_a_third_browser_step_waits_for_a_slot_and_starts_when_one_frees(tmp_path):
    slots.write_settings(tmp_path, {"browsers": 2})
    log = tmp_path / "steps.jsonl"
    gates = {name: tmp_path / f"gate-{name}" for name in ("one", "two", "three")}
    for gate in gates.values():
        gate.write_text("")
    procs_ = {}
    for name in ("one", "two"):
        procs_[name] = _slot_cli(tmp_path, "browser", sys.executable, "-c", STEP, str(log), name, str(gates[name]))
    wait_for(lambda: sorted(_started(log)) == ["one", "two"], "the stand-in", timeout=30)
    procs_["three"] = _slot_cli(tmp_path, "browser", sys.executable, "-c", STEP, str(log), "three", str(gates["three"]))
    time.sleep(1.0)
    assert "three" not in _started(log)   # both slots are taken: the third waits
    gates["one"].unlink()
    procs_["one"].wait(30)
    wait_for(lambda: "three" in _started(log), "the stand-in", timeout=30)
    for name in ("two", "three"):
        gates[name].unlink()
    outs = {name: p.communicate(timeout=30) for name, p in procs_.items()}
    assert all(p.returncode == 0 for p in procs_.values()), outs
    assert "waiting for a test browser or server slot: this laptop allows 2 at once and all are taken" in outs["three"][1]
    assert "waiting" not in outs["one"][1] + outs["two"][1]
    events = _events(log)
    end_one = next(e[2] for e in events if e[:2] == ["end", "one"])
    start_three = next(e[2] for e in events if e[:2] == ["start", "three"])
    assert start_three >= end_one


def test_a_slot_lasts_as_long_as_its_step_and_frees_when_the_step_ends(tmp_path):
    slots.write_settings(tmp_path, {"test_runs": 1})
    gate = tmp_path / "gate"
    gate.write_text("")
    holder = _slot_cli(tmp_path, "test", sys.executable, "-c", STEP, str(tmp_path / "log"), "held", str(gate))
    wait_for(lambda: _started(tmp_path / "log") == ["held"], "the stand-in", timeout=30)
    holder.kill()   # the slot command dies on its own: its step still runs, so the slot is still taken
    holder.wait(30)
    assert slots.take(tmp_path, "test", timeout=0.5) is None
    gate.unlink()   # the step ends (a crash of it too): the kernel frees the lock
    got = slots.take(tmp_path, "test", timeout=30)
    assert got is not None
    got.release()
    holder.communicate(timeout=60)


# ---- headless only ----------------------------------------------------------------------------------------

def test_a_browser_step_runs_with_no_display_and_a_headed_one_is_refused(tmp_path):
    slots.write_settings(tmp_path, {})
    show = "import json, os; print(json.dumps([os.environ.get(k) for k in ('DISPLAY', 'HEADLESS', 'CI', 'BROWSER')]))"
    done = _slot_cli(tmp_path, "browser", sys.executable, "-c", show, env={"DISPLAY": ":0", "PWDEBUG": "1"})
    out, err = done.communicate(timeout=30)
    assert done.returncode == 0, err
    assert json.loads(out) == [None, "1", "1", "none"]
    for step in (["npx", "playwright", "test", "--headed"], ["python3", "shot.py", "--headless=false"], ["open", "-a", "Safari"],
                 ["npx", "playwright", "test", "--debug"], ["sh", "-c", "npm start; open http://localhost:3000"]):
        done = _slot_cli(tmp_path, "browser", *step)
        out, err = done.communicate(timeout=30)
        assert done.returncode == 1 and out == ""
        assert err.startswith("error: ") and "helpers run browsers headless only" in err and err.count("\n") == 1


def test_the_prompt_tells_a_helper_the_slot_commands_only_when_the_run_has_them():
    part = {"id": "p", "title": "Copy history"}
    plain = prompt.helper_prompt(part, {}, "claude", None, "pytest -q")
    assert "slot" not in plain
    assert "Check your work with this command before you end: pytest -q" in plain
    words = {"browser": "/kit/all-nighter slot browser --home /h --", "test": "/kit/all-nighter slot test --home /h --",
             "browser_count": 2, "test_count": 1}
    text = prompt.helper_prompt({**part, "slots": words}, {}, "claude", None, "pytest -q")
    assert ("This laptop runs only 2 test browsers or servers at once." in text
            and "\n/kit/all-nighter slot browser --home /h -- <your command>\n" + prompt.SLOT_HEADLESS in text)
    assert ("This laptop runs only 1 full test run at a time." in text
            and "\n/kit/all-nighter slot test --home /h -- pytest -q\nCheck your work with it before you end.\n" in text)
    assert "Check your work with this command" not in text   # one test instruction, not two


def test_the_prompt_always_tells_a_helper_to_add_tests_before_any_check_command():
    part = {"id": "p", "title": "Copy history"}
    line = "Add or update tests for what you build, and run them."
    work = "Work only on this part, in this folder. Commit nothing: the run commits your work when you end.\n"
    words = {"browser": "/kit/all-nighter slot browser --home /h --", "test": "/kit/all-nighter slot test --home /h --",
             "browser_count": 2, "test_count": 1}
    for given, command in (({}, "pytest -q"), ({}, None), ({"slots": words}, "pytest -q"), ({"slots": words}, None)):
        text = prompt.helper_prompt({**part, **given}, {}, "claude", None, command)
        assert text.count(line) == 1 and work + line + "\n" in text
        if "Check your work" in text:
            assert text.index(line) < text.index("Check your work")


# ---- the runner with stand-in helpers ------------------------------------------------------------------------

BROWSER_STEP = '''
if os.environ.get("STANDIN_BROWSER_LOG"):  # a browser step, through the slot command the prompt gave
    import shlex, subprocess
    line = next((l for l in prompt.splitlines() if l.endswith(" <your command>")), None)
    if line:
        step = [sys.executable, "-c", "import json, sys, time; open(sys.argv[1], 'a').write(json.dumps(['start', sys.argv[2], time.time()]) + '\\\\n'); time.sleep(float(sys.argv[3])); open(sys.argv[1], 'a').write(json.dumps(['end', sys.argv[2], time.time()]) + '\\\\n')",
                os.environ["STANDIN_BROWSER_LOG"], slug, os.environ.get("STANDIN_BROWSER_SECONDS", "2")]
        done = subprocess.run(shlex.split(line[:-len(" <your command>")]) + step, capture_output=True, text=True)
        with open(os.environ["STANDIN_BROWSER_LOG"] + "." + slug + ".err", "w") as handle:
            handle.write(done.stderr)
'''
SLEEP_LINE = 'time.sleep(float(os.environ.get("STANDIN_HOLD", "0")))'


def _browser_wrapper(kitchen):
    assert SLEEP_LINE in WRAPPER
    path = kitchen.world.tmp / "standin_browser_wrap.py"
    path.write_text(WRAPPER.replace(SLEEP_LINE, BROWSER_STEP + SLEEP_LINE, 1))
    return f"{sys.executable} {path}"


def test_three_stand_in_helpers_with_two_browser_slots_the_third_browser_step_waits(slots_on, kitchen):
    slots.write_settings(kitchen.home, {"helpers": 3, "browsers": 2})
    log = kitchen.world.tmp / "browser.jsonl"
    three = leaves(kitchen.world.laptop)
    assert len(three) == 3
    done = kitchen.cli(*kitchen.argv("--foreground", parts=three, helpers=3, claude_cmd=False),
                       "--claude", _browser_wrapper(kitchen),
                       env={"STANDIN_BROWSER_LOG": str(log), "STANDIN_BROWSER_SECONDS": "3"})
    assert done.returncode == 0, done.stdout + done.stderr
    events = sorted(_events(log), key=lambda e: e[2])
    assert sorted(e[1] for e in events if e[0] == "start") == sorted({e[1] for e in events})   # each helper ran its step
    assert len({e[1] for e in events}) == 3
    running, most = 0, 0
    for kind, _, _ in events:
        running += 1 if kind == "start" else -1
        most = max(most, running)
    assert most == 2   # never three browser steps at once
    said = [Path(f"{log}.{name}.err").read_text() for name in {e[1] for e in events}]
    assert sum("waiting for a test browser or server slot" in text for text in said) >= 1
    for record in kitchen.records():
        text = (kitchen.run().helper(record["n"]).prompt).read_text()
        assert "This laptop runs only 2 test browsers or servers at once." in text and prompt.SLOT_HEADLESS in text
        assert "This laptop runs only 1 full test run at a time." in text


def test_a_merges_test_run_waits_while_a_helpers_full_test_run_holds_the_only_slot(slots_on, kitchen):
    slots.write_settings(kitchen.home, {"test_runs": 1})
    marks = kitchen.world.tmp / "tests.jsonl"
    gate = kitchen.world.tmp / "gate"
    gate.write_text("")
    holder = _slot_cli(kitchen.home, "test", sys.executable, "-c", STEP, str(marks), "helper", str(gate))
    wait_for(lambda: _started(marks) == ["helper"], "the stand-in", timeout=30)
    test_cmd = (f"{sys.executable} -c \"import json, time; open({str(marks)!r}, 'a').write(json.dumps(['start', 'merge', "
                f"time.time()]) + chr(10))\"")
    runner_proc = subprocess.Popen([sys.executable, "-m", "gatekeeper.overnight",
                                    *kitchen.argv("--foreground", parts=(CHOICE_MATCH,), helpers=1, test=False),
                                    "--test", test_cmd],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=kitchen.env, cwd=kitchen.repo)
    try:
        wait_for(lambda: kitchen.runs() and "a merge waits for a free full-test-run slot" in _text(kitchen.run().root / "log.txt"),
                 "the merge's wait", timeout=90)
        time.sleep(1.0)
        assert "merge" not in _started(marks)   # the second full test run waits
        gate.unlink()
        out, err = runner_proc.communicate(timeout=120)
    finally:
        if runner_proc.poll() is None:
            runner_proc.terminate()
            runner_proc.communicate(timeout=60)
        if gate.exists():
            gate.unlink()
        holder.communicate(timeout=30)
    assert runner_proc.returncode == 0, out + err
    events = _events(marks)
    end_helper = next(e[2] for e in events if e[:2] == ["end", "helper"])
    start_merge = next(e[2] for e in events if e[:2] == ["start", "merge"])
    assert start_merge >= end_helper
    [record] = kitchen.records()
    assert record["merge"] and record["merge"]["tests_passed"]


def test_an_unsaved_laptop_number_leaves_the_runs_helpers_as_given(slots_on, kitchen):
    done = kitchen.cli(*kitchen.argv("--foreground", helpers=3))
    assert done.returncode == 0, done.stdout + done.stderr
    assert "this laptop allows" not in done.stdout and kitchen.data()["settings"]["helpers"] == 3


def test_without_helpers_given_the_run_takes_the_laptops_number(slots_on, kitchen):
    slots.write_settings(kitchen.home, {"helpers": 3})
    argv = kitchen.argv("--foreground")
    at = argv.index("--helpers")
    done = kitchen.cli(*(argv[:at] + argv[at + 2:]))
    assert done.returncode == 0, done.stdout + done.stderr
    assert kitchen.data()["settings"]["helpers"] == 3


def test_the_runs_helpers_never_pass_the_laptops_own_number(slots_on, kitchen):
    slots.write_settings(kitchen.home, {"helpers": 1})
    done = kitchen.cli(*kitchen.argv("--foreground", helpers=3))
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Note: this laptop allows 1 helper at once (all-nighter laptop), so the run has 1, not 3." in done.stdout
    assert kitchen.data()["settings"]["helpers"] == 1 and kitchen.data()["settings"]["laptop_slots"] is True


def test_with_the_switch_off_the_run_has_no_slots_and_the_prompt_says_nothing_of_them(laptop_slots_off, kitchen):
    slots.write_settings(kitchen.home, {"helpers": 1})   # a saved number counts for nothing with the switch off
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,)), env={"RELATE_TEST_LOAD": "50"})
    assert done.returncode == 0, done.stdout + done.stderr
    data = kitchen.data()
    assert "laptop_slots" not in data["settings"] and data["settings"]["helpers"] == 2
    [record] = kitchen.records()   # the load reading counts for nothing with the switch off
    assert record["merge"]
    assert "slot" not in kitchen.run().helper(record["n"]).prompt.read_text()
    assert not (kitchen.run().root / slots.LEFTOVERS).exists()


def test_a_load_over_the_line_hands_the_laptop_nothing_new(slots_on, next_on, kitchen):
    slots.write_settings(kitchen.home, {"load_line": 1.0})
    until = (datetime.now() + timedelta(seconds=25)).isoformat(timespec="seconds")
    done = kitchen.cli("start", "--until", until, "--cap", "6h", "--test", kitchen.test_cmd, "--claude", kitchen.claude_cmd,
                       *kitchen.where(), "--foreground", env={"RELATE_TEST_LOAD": "3.5"})
    assert done.returncode == 0, done.stdout + done.stderr
    data = kitchen.data()
    assert data["stop_reason"] == "stop-time"
    assert kitchen.records() == [] and not data.get("took")   # nothing was started or handed to this laptop
    text = (kitchen.run().root / "log.txt").read_text()
    assert ("this laptop's load is 3.50 per core, over its load line of 1, so it takes no new part until the load comes down"
            in text)
    assert text.count("over its load line") == 1
    rows = taking_rows(kitchen.world.laptop)
    assert rows and {r["free"] for r in rows} == {"0"}   # every Taking it wrote says no slot is free: other laptops count it full


def test_a_load_under_the_line_takes_parts_as_before(slots_on, next_on, kitchen):
    slots.write_settings(kitchen.home, {"load_line": 4.0})
    done = kitchen.cli(*next_argv(kitchen, "--foreground"), env={"RELATE_TEST_LOAD": "3.5"})
    assert done.returncode == 0, done.stdout + done.stderr
    assert kitchen.data()["stop_reason"] == "no-parts" and len(kitchen.records()) == 3


# ---- clean-up after a crash ------------------------------------------------------------------------------

def _git(repo, *args):
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _dead_pid():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def crashed_run(home, repo, run_id="20200101-000000"):
    """A run folder as a runner that was killed leaves it: no stop time, a gone runner, five worktrees (clean at the
    start, clean with a branch not merged, with uncommitted changes, clean with a branch the run merged, the run's own
    merged branch with a merge not in the base branch) and a helper whose group still runs a process that names the helper's folder."""
    root = layout.run_root(home, run_id)
    (root / "worktrees").mkdir(parents=True)
    base = _git(repo, "symbolic-ref", "--short", "HEAD")
    head = _git(repo, "rev-parse", "HEAD")
    integration = f"overnight/{run_id}/merged"
    _git(repo, "worktree", "add", "-q", "-b", integration, str(root / "worktrees" / "merged"), head)
    trees = {}
    for name in ("01-clean", "02-unmerged", "03-dirty", "04-merged-in"):
        trees[name] = root / "worktrees" / name
        _git(repo, "worktree", "add", "-q", "-b", f"overnight/{run_id}/{name}", str(trees[name]), head)
    (trees["02-unmerged"] / "new.txt").write_text("work\n")
    _git(trees["02-unmerged"], "add", "new.txt")
    _git(trees["02-unmerged"], "-c", "user.name=Emma", "-c", "user.email=emma@example.com", "commit", "-qm", "work")
    (trees["03-dirty"] / "half.txt").write_text("not committed\n")
    (trees["04-merged-in"] / "done.txt").write_text("done\n")
    _git(trees["04-merged-in"], "add", "done.txt")
    _git(trees["04-merged-in"], "-c", "user.name=Emma", "-c", "user.email=emma@example.com", "commit", "-qm", "done")
    # the run merged helper 04's work: its branch is merged, and the run's own branch is not merged into the base branch
    _git(root / "worktrees" / "merged", "-c", "user.name=Emma", "-c", "user.email=emma@example.com",
         "merge", "-q", "--no-ff", "-m", "merge", f"overnight/{run_id}/04-merged-in")
    helper = root / "helpers" / "01"
    helper.mkdir(parents=True)
    leader = subprocess.Popen(["sh", "-c", f'"{sys.executable}" -c "import time; time.sleep(120)" "{helper}" '
                               "</dev/null >/dev/null 2>&1 & exit 0"], start_new_session=True)
    leader.wait()
    pgid = leader.pid
    wait_for(lambda: procs.any_left(pgid), "the stand-in", timeout=10)
    layout.write_json(helper / "record.json", {"n": 1, "part": {"id": "p", "title": "Copy history"}, "pid": pgid,
                                               "worktree": str(trees["01-clean"]), "branch": f"overnight/{run_id}/01-clean",
                                               "started_at": "2020-01-01T00:00:01Z", "ended_at": None})
    layout.write_json(root / "run.json", {
        "id": run_id, "project": str(repo), "home": str(home), "settings": {"helpers": 1}, "started_at": "2020-01-01T00:00:00Z",
        "runner_pid": _dead_pid(), "runner_started": "Wed Jan  1 00:00:00 2020", "base_branch": base, "base_commit": head,
        "integration_branch": integration, "integration_worktree": str(root / "worktrees" / "merged"),
        "stopped_at": None, "stop_reason": None, "notes": [], "boot_at_start": power.boot_time()})
    quiet = time.time() - 600   # its last heartbeat was ten minutes ago
    for name in ("run.json", "heartbeat.jsonl"):
        (root / name).touch()
        os.utime(root / name, (quiet, quiet))
    return root, trees, pgid


def _kill_group(pgid):
    try:
        os.killpg(pgid, 9)
    except (ProcessLookupError, PermissionError):
        pass


def test_after_a_stand_in_crash_clean_merged_worktrees_are_removed_and_the_rest_are_listed(tmp_path):
    from test_shared_hooks import repo_with_commit
    repo = repo_with_commit(tmp_path, "proj")
    home = tmp_path / "home"
    root, trees, pgid = crashed_run(home, repo)
    # a run that ended as it should, and one whose runner never said it began, are left alone
    finished = layout.run_root(home, "20200101-000001")
    finished.mkdir(parents=True)
    layout.write_json(finished / "run.json", {"runner_pid": _dead_pid(), "stopped_at": "2020-01-01T01:00:00Z"})
    starting = layout.run_root(home, "20200101-000002")
    starting.mkdir(parents=True)
    layout.write_json(starting / "run.json", {"runner_pid": None, "stopped_at": None})
    try:
        assert slots.crashed_runs(home) == [root]
        found = slots.clean_leftovers(home, repo)
        assert not procs.any_left(pgid)   # what the earlier helper left running is stopped
        assert found["removed"] == [str(trees["01-clean"]), str(trees["04-merged-in"])]
        assert not trees["01-clean"].exists() and not trees["04-merged-in"].exists()
        assert _git(repo, "rev-parse", "--verify", "-q", "refs/heads/overnight/20200101-000000/01-clean")   # its branch is kept
        listed = {Path(item["path"]).name: item["why"] for item in found["listed"]}
        assert listed == {"02-unmerged": "its branch overnight/20200101-000000/02-unmerged is not merged",
                          "03-dirty": "it has uncommitted changes",
                          "merged": "its branch overnight/20200101-000000/merged is not merged"}
        for name in ("02-unmerged", "03-dirty"):
            assert trees[name].is_dir()
        assert (trees["03-dirty"] / "half.txt").read_text() == "not committed\n"
        assert found["stopped"] == [f"stopped the processes helper 01 of run 20200101-000000 left running (process group {pgid})"]
        assert f"left the working folder {trees['03-dirty']} as it is: it has uncommitted changes" in found["lines"]
        assert json.loads((root / slots.CLEANED).read_text())["listed"] == found["listed"]
        again = slots.clean_leftovers(home, repo)   # done once: a later start does not list the same folders again
        assert again == {"stopped": [], "removed": [], "listed": [], "lines": []}
    finally:
        _kill_group(pgid)


def test_a_group_that_does_not_name_the_helpers_folder_is_left_running_and_said(tmp_path):
    from test_shared_hooks import repo_with_commit
    repo = repo_with_commit(tmp_path, "proj")
    home = tmp_path / "home"
    root, trees, pgid = crashed_run(home, repo)
    leader = subprocess.Popen(["sh", "-c", f'"{sys.executable}" -c "import time; time.sleep(120)" '
                               "</dev/null >/dev/null 2>&1 & exit 0"], start_new_session=True)
    leader.wait()
    other = leader.pid   # its leader is gone and nothing left in the group names the helper's folder
    wait_for(lambda: procs.any_left(other), "the stand-in", timeout=10)
    try:
        record = layout.read_json(root / "helpers" / "01" / "record.json")
        layout.write_json(root / "helpers" / "01" / "record.json", {**record, "pid": other})
        found = slots.clean_leftovers(home, repo)
        assert procs.any_left(other) and found["stopped"] == []
        assert (f"process group {other} of helper 01 of run 20200101-000000 is still running, but "
                                      "nothing in it names that helper's folder, so it was not stopped") in found["lines"]
    finally:
        _kill_group(other)
        _kill_group(pgid)


def test_a_new_run_cleans_up_after_a_crashed_one_when_it_starts(slots_on, kitchen):
    root, trees, pgid = crashed_run(kitchen.home, kitchen.repo)
    try:
        done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,)))
        assert done.returncode == 0, done.stdout + done.stderr
        new = [r for r in kitchen.runs() if r != root]
        assert len(new) == 1
        found = json.loads((new[0] / slots.LEFTOVERS).read_text())
        assert found["removed"] == [str(trees["01-clean"]), str(trees["04-merged-in"])] and len(found["listed"]) == 3
        assert not procs.any_left(pgid)
        text = (new[0] / "log.txt").read_text()
        assert f"removed the left-over working folder {trees['01-clean']}; its branch is kept" in text
        data = json.loads((new[0] / "run.json").read_text())
        assert ("3 working folders of earlier runs that stopped without ending were left as they are "
                f"(see {slots.LEFTOVERS} in this run's folder)") in data["notes"]
    finally:
        _kill_group(pgid)


def test_a_run_whose_runner_still_lives_or_beat_lately_is_never_cleaned_up(tmp_path):
    from test_shared_hooks import repo_with_commit
    repo = repo_with_commit(tmp_path, "proj")
    home = tmp_path / "home"
    root, trees, pgid = crashed_run(home, repo)
    alive = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    try:
        data = layout.read_json(root / "run.json")
        layout.write_json(root / "run.json", {**data, "runner_pid": alive.pid})   # ps may not show it as a runner: its id lives
        assert slots.crashed_runs(home) == []
        layout.write_json(root / "run.json", data)
        (root / "heartbeat.jsonl").write_text('{"at": "now"}\n')   # a recent heartbeat: it may be alive
        assert slots.crashed_runs(home) == []
        assert slots.clean_leftovers(home, repo)["removed"] == [] and procs.any_left(pgid)
    finally:
        alive.kill()
        alive.wait()
        _kill_group(pgid)


def test_a_clean_merged_worktree_with_ignored_files_is_listed_not_removed(tmp_path):
    from test_shared_hooks import repo_with_commit
    repo = repo_with_commit(tmp_path, "proj")
    home = tmp_path / "home"
    root, trees, pgid = crashed_run(home, repo)
    try:
        exclude = Path(_git(repo, "rev-parse", "--absolute-git-dir")) / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text((exclude.read_text() if exclude.exists() else "") + "\n.env\n")   # a helper's local settings
        (trees["01-clean"] / ".env").write_text("LOCAL=1\n")
        found = slots.clean_leftovers(home, repo)
        assert str(trees["01-clean"]) not in found["removed"] and (trees["01-clean"] / ".env").exists()
        assert {"path": str(trees["01-clean"]), "why": "it has files git ignores, which removing it would delete"} in found["listed"]
    finally:
        _kill_group(pgid)


def test_a_slot_wait_with_a_time_limit_ends_without_a_slot(tmp_path):
    slots.write_settings(tmp_path, {"test_runs": 1})
    held = slots.take(tmp_path, "test")
    try:
        began = time.monotonic()
        assert slots.take(tmp_path, "test", timeout=0.5) is None
        assert 0.4 <= time.monotonic() - began < 10
    finally:
        held.release()


def test_the_slot_command_refuses_while_the_switch_is_off(laptop_slots_off, tmp_path):
    slots.write_settings(tmp_path, {})
    done = subprocess.run([sys.executable, "-m", "gatekeeper.overnight", "slot", "browser", "--home", str(tmp_path), "--",
                           sys.executable, "-c", "print('ran')"], capture_output=True, text=True, env=ENV)
    assert done.returncode == 1 and done.stdout == ""
    assert "switched off" in done.stderr
