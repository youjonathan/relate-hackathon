"""The All-Nighter's runner (`gatekeeper.overnight.runner`): `parts`, `start`, `status`, `stop` and the night's
loop, against a real `up`, a temporary git project with the kit's shared hooks, a temporary home and the stand-in
`claude` (and, when `codex` is on the PATH, the stand-in model server). No model is called and the Keychain is
never read (the token read is replaced). Every process (`up`, runners, helpers, stand-ins, caffeinate) is stopped
by its process or group id, which the run folder holds."""
import json
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from gatekeeper.overnight import cards, claude, codex, donewhen, layout, procs, prompt, runner, safety
from gatekeeper.overnight.__main__ import main as overnight_main
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN, first, second
from test_hooks import CHOICE_MATCH, git, sign, start, world  # noqa: F401
from test_overnight_codex import REAL_CODEX, Standin, needs_codex
from test_shared_hooks import commit_all, install, repo_with_commit

ROOT = Path(__file__).resolve().parents[1]
NO_SUCH_SERVICE = "relate-overnight-test-no-such-service"
REAL_STANDIN = ROOT / "tools" / "real-session" / "standin_claude.py"
SIGNIN = "choice-laptop-accountsignin"
CALENDAR = "choice-laptop-backgroundsaver"

# A stand-in `claude` that also writes one file named for its part (the real stand-in writes only what the
# prompt names), that can be held (STANDIN_HOLD seconds) so a helper is still running when the run stops, and
# that moves refs (STANDIN_REFS) or leaves a child process (STANDIN_CHILD_FILE), that says Claude's rejected limit for the window STANDIN_REJECT names before it starts, and that adds the lines of STANDIN_RESULT_EXTRA to the end of its final result text.
WRAPPER = f'''import os, re, runpy, sys, time
args = sys.argv[1:]
prompt = args[args.index("-p") + 1] if "-p" in args else ""
found = re.search(r"Your part of the team's plan is: (.+)", prompt)
title = found.group(1).strip() if found else "part"
slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
with open(slug + ".txt", "w") as handle:
    handle.write("work on " + title + "\\n")
window = os.environ.get("STANDIN_REJECT")
if window:
    import json
    print(json.dumps({{"type": "rate_limit_event", "rate_limit_info": {{
        "status": "rejected", "resetsAt": 1796446800, "rateLimitType": window, "utilization": 1.0}}}}), flush=True)
if os.environ.get("STANDIN_REFS"):  # moves refs of the shared repo, as a helper with a writable .git could
    import subprocess
    subprocess.run(["git", "update-ref", "refs/heads/sneaky", "HEAD"], check=True)
    subprocess.run(["git", "update-ref", "-d", "refs/heads/keepme"], check=True)
if os.environ.get("STANDIN_CHILD_FILE"):  # leaves a process in its group, as a dev server would
    import subprocess
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)", os.getcwd()], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(os.environ["STANDIN_CHILD_FILE"], "w") as handle:
        handle.write(str(child.pid))
time.sleep(float(os.environ.get("STANDIN_HOLD", "0")))
extra = os.environ.get("STANDIN_RESULT_EXTRA")
if extra:
    import json
    real_write = sys.stdout.write
    def write(text):
        if text.startswith('{{"type": "result"'):
            item = json.loads(text)
            item["result"] = str(item.get("result") or "") + "\\n" + extra
            text = json.dumps(item) + "\\n"
        return real_write(text)
    sys.stdout.write = write
sys.argv = [{str(REAL_STANDIN)!r}] + args
runpy.run_path({str(REAL_STANDIN)!r}, run_name="__main__")
'''


@pytest.fixture(autouse=True)
def never_the_real_keychain(monkeypatch):
    """`commit_wip` looks for the stored token: a test reads a made-up Keychain name, never the real entry."""
    monkeypatch.setenv("RELATE_REAL_SESSION_TOKEN_SERVICE", NO_SUCH_SERVICE)
    monkeypatch.setattr(safety, "_token", safety._UNSET)


class Kitchen:
    """The world of one test: a copy with `up`, a project with shared hooks, a home, the stand-in command."""

    def __init__(self, world, up, tmp_path):
        self.world, self.up = world, up
        self.repo = repo_with_commit(world.tmp, "proj")
        done = install(self.repo, world, "tell", "--shared", "--codex")
        assert done.returncode == 0, done.stderr
        commit_all(self.repo)
        self.home = world.tmp / "home"
        wrap = world.tmp / "standin_claude_wrap.py"
        wrap.write_text(WRAPPER)
        self.claude_cmd = f"{sys.executable} {wrap}"
        self.test_cmd = f'{sys.executable} -c "import sys; sys.exit(0)"'
        self.env = {**ENV, "RELATE_OVERNIGHT_TICK": "0.5", "RELATE_NO_BROWSER": "1", "STANDIN_PAUSE": "0",
                    "RELATE_REAL_SESSION_TOKEN_SERVICE": NO_SUCH_SERVICE}

    def argv(self, *more, parts=(CHOICE_MATCH, SIGNIN), until=None, cap="6h", test=True, claude_cmd=True, helpers=2):
        until = until or (datetime.now() + timedelta(minutes=10)).isoformat(timespec="seconds")
        out = ["--project", str(self.repo), "--home", str(self.home)]
        argv = ["start", "--parts", *parts, "--until", until, "--cap", cap, "--helpers", str(helpers), *out]
        if test:
            argv += ["--test", self.test_cmd]
        if claude_cmd:
            argv += ["--claude", self.claude_cmd]
        return argv + list(more)

    def where(self):
        return ["--project", str(self.repo), "--home", str(self.home)]

    def cli(self, *args, env=None, timeout=180):
        """`python -m gatekeeper.overnight ...` in its own process; returns the completed process."""
        return subprocess.run([sys.executable, "-m", "gatekeeper.overnight", *args], capture_output=True, text=True,
                              env={**self.env, **(env or {})}, timeout=timeout, cwd=self.repo)

    def runs(self):
        base = self.home / "overnight"
        return sorted(p for p in base.iterdir() if (p / "run.json").is_file()) if base.is_dir() else []

    def run(self) -> layout.RunPaths:
        found = self.runs()
        assert len(found) == 1, found
        return layout.RunPaths(found[0])

    def data(self):
        return json.loads(self.run().run_json.read_text())

    def records(self):
        return [json.loads(p.read_text()) for p in sorted(self.run().helpers.glob("*/record.json"))]

    def pids(self):
        """Every process id the run folder names: the runner, caffeinate and each helper's group."""
        found = []
        for root in self.runs():
            data = json.loads((root / "run.json").read_text())
            found += [("runner", data.get("runner_pid")), ("caffeinate", data.get("caffeinate_pid"))]
            for path in sorted((root / "helpers").glob("*/record.json")):
                found.append(("helper", json.loads(path.read_text()).get("pid")))
        return [(kind, pid) for kind, pid in found if isinstance(pid, int)]

    def reap(self):
        """Stops anything the test left running, by the ids the run folder holds and only when the command
        line is the expected one."""
        for kind, pid in self.pids():
            command = procs.command_of(pid)
            if kind == "helper" and procs.any_left(pid):
                procs.stop_group(pid, "gatekeeper.overnight.stamp", grace=2)
                try:
                    os.killpg(pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
            elif kind == "runner" and pid != os.getpid() and "overnight" in command and "_run" in command:
                os.kill(pid, signal.SIGTERM)
                end = time.monotonic() + 30
                while time.monotonic() < end and procs.alive(pid):
                    time.sleep(0.2)
            elif kind == "caffeinate" and "caffeinate" in command:
                os.kill(pid, signal.SIGTERM)


@pytest.fixture
def kitchen(world, ups, tmp_path, monkeypatch):
    up = start(world, ups)
    sign(world, up, first())
    k = Kitchen(world, up, tmp_path)
    for name, value in k.env.items():
        monkeypatch.setenv(name, value)
    yield k
    k.reap()
    for kind, pid in k.pids():
        if kind == "runner" and pid == os.getpid():
            continue  # a run made inside this process (the Codex test) names the test process itself
        assert not (procs.any_left(pid) if kind == "helper" else procs.alive(pid)), (kind, pid)


def branch_log(repo, branch, *args):
    return subprocess.run(["git", "-C", str(repo), "log", branch, *args], capture_output=True, text=True).stdout


def merges_of(repo, branch):
    return [line for line in branch_log(repo, branch, "--merges", "--format=%s").splitlines() if line]


def say(capsys) -> str:
    out = capsys.readouterr()
    return out.out + out.err


# ---- parts -----------------------------------------------------------------------------------------------

def test_parts_lists_the_live_parts_and_what_is_gone(kitchen, capsys):
    assert overnight_main(["parts", *kitchen.where()]) == 0
    text = say(capsys)
    assert "History: can start" in text and "Account sign-in: can start" in text
    assert "No longer in the plan" not in text
    sign(kitchen.world, kitchen.up, second())
    assert overnight_main(["parts", *kitchen.where()]) == 0
    text = say(capsys)
    assert "History: can start" in text and "Keyboard row: can start" in text
    assert "No longer in the plan" in text and "Account sign-in" in text.split("No longer in the plan")[1]
    assert overnight_main(["parts", *kitchen.where(), "--json"]) == 0
    shown = json.loads(say(capsys))
    assert {p["id"] for p in shown["parts"]} >= {CHOICE_MATCH, "choice-laptop-keyboardrow"}
    assert all(p["can_start"] for p in shown["parts"]) and not shown["fork"]
    assert not kitchen.home.exists()  # nothing is made by `parts`


# ---- the checks that refuse before anything is made ----------------------------------------------------------------

def refused(kitchen, capsys, argv, words):
    assert overnight_main(argv) == 1
    text = say(capsys)
    assert text.startswith("error: ") and words in text and "\n" in text, text
    assert not kitchen.home.exists() or not kitchen.runs(), "a run was made"
    assert subprocess.run(["git", "-C", str(kitchen.repo), "branch", "--list", "overnight/*"], capture_output=True,
                          text=True).stdout.strip() == ""
    return text


def test_start_refuses_a_dropped_part_and_names_it(kitchen, capsys):
    sign(kitchen.world, kitchen.up, second())
    refused(kitchen, capsys, kitchen.argv(parts=(SIGNIN,)), f"{SIGNIN} is not in the current plan")
    refused(kitchen, capsys, kitchen.argv(parts=("Nothing like it",)), "no part matches")


def test_start_refuses_modal_and_bad_settings(kitchen, capsys):
    refused(kitchen, capsys, kitchen.argv("--modal"), "running helpers on a Modal machine is not built yet")
    refused(kitchen, capsys, kitchen.argv(until="08:99"), "not a time of day")
    past = (datetime.now() - timedelta(minutes=5)).isoformat(timespec="seconds")
    refused(kitchen, capsys, kitchen.argv(until=past), "already past")
    far = (datetime.now() + timedelta(hours=30)).isoformat(timespec="seconds")
    refused(kitchen, capsys, kitchen.argv(until=far), "more than 24 hours away")
    refused(kitchen, capsys, kitchen.argv(cap="lots"), "the cap is helper-hours such as 6")
    refused(kitchen, capsys, kitchen.argv(cap="50%"), "75%")


def test_start_refuses_a_real_claude_with_no_token_and_no_codex(kitchen, capsys, monkeypatch):
    monkeypatch.setattr(claude.claude_token, "read_token", lambda *a, **k: None)
    refused(kitchen, capsys, kitchen.argv(claude_cmd=False), "no Claude token is stored")


def test_start_refuses_when_the_gatekeeper_is_not_running(kitchen, capsys):
    kitchen.up.stop()
    text = refused(kitchen, capsys, kitchen.argv(), "All-Nighter (the kit's background program) is not running for the project in")
    assert f"run the kit's own start program, {layout.KIT_START}" in text and "--project DIR" in text
    assert "run start first" not in text


def test_parts_can_have_a_fork_and_start_refuses_it(kitchen, capsys, monkeypatch):
    """A fork is two current versions of the idea; the plan read says so (it is made in test_overnight_plan.py)
    and the run starts nothing."""
    real = runner.plan.read_plan

    def forked(copy, idea=None):
        return {**real(copy, idea), "fork": True, "parts": []}

    monkeypatch.setattr(runner.plan, "read_plan", forked)
    assert overnight_main(["parts", *kitchen.where()]) == 0
    assert "a person must pick a version first" in say(capsys)
    refused(kitchen, capsys, kitchen.argv(), "a person must pick a version first")


# ---- a whole night ---------------------------------------------------------------------------------------------

def test_two_parts_run_finish_merge_and_the_run_stops_with_no_parts(kitchen):
    until = (datetime.now() + timedelta(minutes=2)).isoformat(timespec="seconds")
    done = kitchen.cli(*kitchen.argv("--foreground", until=until))
    assert done.returncode == 0, done.stdout + done.stderr
    out = done.stdout
    assert out.startswith("All-Nighter starts now on 2 parts (History and Account sign-in). It stops ")
    assert re.match(r"[^\n]*It stops (at \d\d:\d\d|tomorrow at \d\d:\d\d, in \d+ minutes?), at the cap of 6h of helper time", out)  # near midnight: tomorrow
    assert "or when no parts are left." in out and "Closing the lid puts a Mac to sleep" in out
    assert f"{runner.SCRIPT} status" in out and f"{runner.SCRIPT} stop" in out and f"{runner.SCRIPT} summary" in out
    ended = kitchen.cli("status", *kitchen.where())
    assert ended.returncode == 0, ended.stderr
    assert "Stops at" not in ended.stdout and "Was set to stop at " in ended.stdout
    assert "It stopped because no parts were left." in ended.stdout and "(no-parts)" not in ended.stdout
    assert "Waiting for you: 0" in ended.stdout and "of Claude's week" not in ended.stdout and "Cap: 6h of helper time." in ended.stdout
    again = kitchen.cli("stop", *kitchen.where())
    assert "The run had already ended. It stopped because no parts were left." in again.stdout
    run, data = kitchen.run(), kitchen.data()
    assert data["stop_reason"] == "no-parts" and data["stopped_at"] and data["runner_pid"]
    records = kitchen.records()
    assert [r["part"]["title"] for r in records] == ["History", "Account sign-in"]
    assert [r["end_reason"] for r in records] == ["finished", "finished"]
    assert all(r["merge"] and r["merge"]["tests_passed"] and r["wip_commit"] for r in records)
    assert len(merges_of(kitchen.repo, data["integration_branch"])) == 2
    for record in records:
        assert (run.helper(record["n"]).root / "tests.txt").is_file()
        assert not Path(record["worktree"]).exists()  # a merged helper's clean worktree is removed
        assert subprocess.run(["git", "-C", str(kitchen.repo), "rev-parse", "--verify", record["branch"]],
                              capture_output=True).returncode == 0  # and its branch stays
    assert not Path(data["integration_worktree"]).exists()
    assert len(layout.read_jsonl(run.merges)) == 2 and all(m["merged"] for m in layout.read_jsonl(run.merges))
    text = run.summary_txt.read_text()
    assert "History" in text and "Account sign-in" in text
    assert run.demo_start.is_file() and run.demo_end.is_file() and run.heartbeat.is_file()
    # the person's own folder and branch are untouched
    assert git("status", "--porcelain", cwd=kitchen.repo).strip() == ""
    assert git("rev-parse", "--abbrev-ref", "HEAD", cwd=kitchen.repo).strip() == "main"
    assert not procs.alive(data["runner_pid"])


def test_one_helper_at_a_time_runs_the_parts_in_turn(kitchen):
    done = kitchen.cli(*kitchen.argv("--foreground", helpers=1, until=(datetime.now() + timedelta(minutes=2)).isoformat(
        timespec="seconds")))
    assert done.returncode == 0, done.stdout + done.stderr
    first_end, second_start = None, None
    records = kitchen.records()
    assert len(records) == 2
    assert records[0]["ended_at"] <= records[1]["started_at"]


def test_the_stop_time_stops_a_held_helper_commits_its_work_and_merges_nothing(kitchen):
    until = (datetime.now() + timedelta(seconds=25)).isoformat(timespec="seconds")
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), until=until),
                       env={"STANDIN_HOLD": "300"})
    assert done.returncode == 0, done.stdout + done.stderr
    data, run = kitchen.data(), kitchen.run()
    assert data["stop_reason"] == "stop-time"
    (record,) = kitchen.records()
    assert record["end_reason"] == "stop-time" and record["merge"] is None and record["wip_commit"]
    assert not procs.any_left(record["pid"])
    assert Path(record["worktree"]).is_dir()  # not merged: its folder stays
    assert "history.txt" in branch_log(kitchen.repo, record["branch"], "--name-only", "--format=%s", "-1")
    assert merges_of(kitchen.repo, data["integration_branch"]) == []
    assert layout.read_jsonl(run.merges) == []
    assert "stop-time" in (run.log.read_text()) and run.summary_txt.is_file()


def test_the_hours_cap_stops_the_run(kitchen):
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), cap="0.0001h"),
                       env={"STANDIN_HOLD": "300"})
    assert done.returncode == 0, done.stdout + done.stderr
    assert kitchen.data()["stop_reason"] == "cap"
    (record,) = kitchen.records()
    assert record["end_reason"] == "cap" and record["wip_commit"] and record["merge"] is None
    assert not procs.any_left(record["pid"])
    rows = layout.read_jsonl(kitchen.run().usage)
    assert any(r["source"] == "hours" for r in rows)


def test_without_a_test_command_nothing_merges_and_the_part_is_named(kitchen):
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), test=False))
    assert done.returncode == 0, done.stdout + done.stderr
    (record,) = kitchen.records()
    assert record["end_reason"] == "finished" and record["merge"] is None
    assert "no test command" in kitchen.run().summary_txt.read_text()


def test_a_detached_run_shows_in_status_and_stop_ends_it_and_every_helper(kitchen):
    started = kitchen.cli(*kitchen.argv(), env={"STANDIN_HOLD": "300"})
    assert started.returncode == 0, started.stdout + started.stderr
    run = kitchen.run()
    data = kitchen.data()
    runner_pid = data["runner_pid"]
    assert procs.alive(runner_pid) and "_run" in procs.command_of(runner_pid)
    wait_for(lambda: len(kitchen.records()) == 2 and all(r["pid"] for r in kitchen.records()), "two helpers")
    done = kitchen.cli("status", "--json", *kitchen.where())
    assert done.returncode == 0, done.stderr
    state = json.loads(done.stdout)
    assert state["running"] is True and state["run"]["id"] == data["id"]
    assert {"run", "settings", "helpers", "cards", "usage", "running"} <= set(state)
    assert [h["state"] for h in state["helpers"]] == ["running", "running"]
    assert all("last_line_at" in h and h["record"]["program"] == "claude" for h in state["helpers"])
    plain = kitchen.cli("status", *kitchen.where())
    assert "running" in plain.stdout and "History" in plain.stdout and "Waiting for you: 0" in plain.stdout
    helper_pids = [h["record"]["pid"] for h in state["helpers"]]
    assert all(procs.any_left(p) for p in helper_pids)
    stopped = kitchen.cli("stop", *kitchen.where())
    assert stopped.returncode == 0, stopped.stdout + stopped.stderr
    assert "The run has stopped." in stopped.stdout and str(run.summary_txt) in stopped.stdout
    after = kitchen.data()
    assert after["stop_reason"] == "stopped" and after["stopped_at"]
    wait_for(lambda: not procs.alive(runner_pid), "the runner to be gone", 20)
    assert not any(procs.any_left(p) for p in helper_pids)
    assert [r["end_reason"] for r in kitchen.records()] == ["stopped", "stopped"]
    assert not procs.alive(after["caffeinate_pid"]) if after["caffeinate_pid"] else True
    plain = kitchen.cli("status", *kitchen.where())
    assert "ended" in plain.stdout and "stopped" in plain.stdout


def test_stop_on_a_dead_run_writes_a_stop_request(kitchen):
    run = layout.RunPaths(kitchen.home / "overnight" / "20261205-010101")
    kitchen_data = {"id": "20261205-010101", "settings": {"until": "2026-12-05T10:00:00Z", "cap": {"kind": "hours", "value": 1}},
                    "runner_pid": 99999999, "stopped_at": None, "notes": [], "started_at": "2026-12-05T01:01:01Z"}
    layout.write_json(run.run_json, kitchen_data)
    done = kitchen.cli("stop", *kitchen.where())
    assert done.returncode == 0, done.stdout + done.stderr
    assert "not running" in done.stdout and "summary" in done.stdout
    assert json.loads(run.stop_request.read_text())["by"]
    plain = kitchen.cli("status", *kitchen.where())
    assert "not running" in plain.stdout


def test_start_one_starts_a_helper_inside_a_run(kitchen):
    kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), until=(datetime.now() + timedelta(minutes=2)).isoformat(
        timespec="seconds")))
    # the run has ended; a helper cannot be added to it
    kit = layout.find_kit(kitchen.repo, kitchen.home)
    with pytest.raises(layout.OvernightError, match="has ended"):
        runner.start_one(kit, kitchen.run(), SIGNIN, "claude")
    # an open run: make one by hand from the ended one (run.json as `start` writes it)
    data = kitchen.data()
    data.update(stopped_at=None, stop_reason=None)
    integration = subprocess.run(["git", "-C", str(kitchen.repo), "branch", "--list", data["integration_branch"]],
                                 capture_output=True, text=True).stdout
    assert integration.strip()
    layout.write_json(kitchen.run().run_json, data)
    kitchen.run().stopping.unlink()  # the ended run left its stopping mark; a run that is going has none
    work = Path(data["integration_worktree"])
    git("worktree", "add", "-q", str(work), data["integration_branch"], cwd=kitchen.repo)
    try:
        record = runner.start_one(kit, kitchen.run(), SIGNIN, "claude")
        assert record["program"] == "claude" and record["part"]["id"] == SIGNIN and record["pid"]
        assert record["n"] == 2
        wait_for(lambda: kitchen.run().helper(2).exit.is_file(), "the helper to end", 60)
        with pytest.raises(layout.OvernightError, match="not in the current plan"):
            runner.start_one(kit, kitchen.run(), "choice-laptop-nope", "claude")
    finally:
        procs.stop_group(record["pid"], "gatekeeper.overnight.stamp", grace=2) if record["pid"] else None


# ---- Codex -----------------------------------------------------------------------------------------------------

@needs_codex
def test_a_codex_helper_runs_a_part_with_the_stand_in_model(kitchen, monkeypatch, capsys):
    monkeypatch.setattr(claude.claude_token, "read_token", lambda *a, **k: None)  # no token: Codex alone
    codex_home = kitchen.world.tmp / "codex-home"
    codex_home.mkdir()
    standin = Standin(kitchen.world.tmp)
    real = REAL_CODEX
    wrap = kitchen.world.tmp / "codex_wrap.sh"
    flags = " ".join(shlex_quote(f) for f in ["-m", "gpt-5.5", *standin.flags()])
    wrap.write_text(f'#!/bin/sh\ncase "$1" in --version) exec {real} --version;; esac\n'
                    f'sub="$1"; shift\nOPENAI_API_KEY=dummy CODEX_HOME={codex_home} exec {real} "$sub" {flags} "$@"\n')
    wrap.chmod(0o755)
    try:
        code = overnight_main(kitchen.argv("--foreground", "--codex", "--codex-cmd", str(wrap), parts=(CHOICE_MATCH,),
                                           claude_cmd=False, test=False,
                                           until=(datetime.now() + timedelta(minutes=3)).isoformat(timespec="seconds")))
        text = say(capsys)
        assert code == 0, text
        assert "only Codex helpers run tonight" in text
        data = kitchen.data()
        assert data["stop_reason"] == "no-parts", data
        (record,) = kitchen.records()
        assert record["program"] == "codex" and record["end_reason"] == "finished" and record["session"]
        assert not procs.any_left(record["pid"])
    finally:
        standin.stop()


def shlex_quote(text):
    import shlex
    return shlex.quote(text)


# ---- the "done when" checklist ---------------------------------------------------------------------------------

ITEMS = ["the sign-in page loads", "its test passes"]


def add_list(kitchen, capsys, part=CHOICE_MATCH, items=ITEMS):
    assert overnight_main(["done-when", part, "--add", *items, *kitchen.where()]) == 0
    say(capsys)


def one_part_night(kitchen, extra=None, **more):
    until = (datetime.now() + timedelta(minutes=2)).isoformat(timespec="seconds")
    env = {"STANDIN_RESULT_EXTRA": extra} if extra else {}
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), until=until, **more), env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    return done


def test_a_part_whose_items_all_pass_merges_and_the_prompt_carried_them(kitchen, capsys):
    add_list(kitchen, capsys)
    one_part_night(kitchen, "DONE-WHEN 1: PASS - ran curl, got 200\nDONE-WHEN 2: PASS \u2013 pytest, 3 passed")
    (record,) = kitchen.records()
    assert record["end_reason"] == "finished" and record["merge"]
    assert record["done_when"]["all_passed"] is True
    assert [i["proof"] for i in record["done_when"]["items"]] == ["ran curl, got 200", "pytest, 3 passed"]
    assert kitchen.data()["settings"]["done_when"] == {CHOICE_MATCH: ITEMS}
    prompt_text = kitchen.run().helper(1).prompt.read_text()
    assert "1. the sign-in page loads" in prompt_text and "DONE-WHEN <k>: PASS" in prompt_text
    assert "2 of 2 items passed" in kitchen.run().summary_txt.read_text()


def test_a_failed_item_means_checklist_failed_no_merge_and_the_summary_names_it(kitchen, capsys):
    add_list(kitchen, capsys)
    one_part_night(kitchen, "DONE-WHEN 1: PASS - ok\nDONE-WHEN 2: FAIL - the test file is missing")
    data, run = kitchen.data(), kitchen.run()
    (record,) = kitchen.records()
    assert record["end_reason"] == "checklist-failed" and record["merge"] is None
    assert record["done_when"]["all_passed"] is False
    assert [i["passed"] for i in record["done_when"]["items"]] == [True, False]
    assert merges_of(kitchen.repo, data["integration_branch"]) == [] and layout.read_jsonl(run.merges) == []
    assert "'done when' items failed: 2 (its test passes)" in run.log.read_text()
    text = run.summary_txt.read_text()
    assert "1 of 2 items passed" in text and "its test passes: failed (the test file is missing)" in text
    assert "not every 'done when' item passed" in text


def test_an_item_with_no_line_counts_as_failed(kitchen, capsys):
    add_list(kitchen, capsys)
    one_part_night(kitchen, "DONE-WHEN 1: PASS - ok")
    (record,) = kitchen.records()
    assert record["end_reason"] == "checklist-failed"
    assert [i["passed"] for i in record["done_when"]["items"]] == [True, None]
    assert "its test passes: not reported" in kitchen.run().summary_txt.read_text()


def test_a_part_with_no_list_merges_on_the_tests_alone_and_a_draft_is_saved_with_a_card(kitchen, capsys):
    one_part_night(kitchen, "DONE-WHEN DRAFT: the page loads\nDONE-WHEN DRAFT: the test passes")
    (record,) = kitchen.records()
    assert record["end_reason"] == "finished" and record["merge"] and "done_when" not in record
    assert kitchen.data()["settings"]["done_when"] == {}
    saved = donewhen.load(kitchen.home, CHOICE_MATCH)
    assert saved["status"] == "draft" and saved["by"] == "ai" and saved["items"] == ["the page loads", "the test passes"]
    assert donewhen.accepted_items(kitchen.home, CHOICE_MATCH) == []
    text = kitchen.run().summary_txt.read_text()
    assert (f"Helper 1 drafted a 'done when' list for History; accept it with: {runner.SCRIPT} "
            f"done-when {CHOICE_MATCH} --accept --project ") in text
    assert text.count("drafted a 'done when' list") == 1
    # accepted, the card goes
    assert overnight_main(["done-when", CHOICE_MATCH, "--accept", *kitchen.where()]) == 0
    say(capsys)
    assert donewhen.accepted_items(kitchen.home, CHOICE_MATCH) == ["the page loads", "the test passes"]
    assert overnight_main(["summary", *kitchen.where()]) == 0
    assert "drafted a 'done when' list" not in say(capsys)


def test_a_foreground_run_shows_as_running_to_status(kitchen):
    until = (datetime.now() + timedelta(minutes=3)).isoformat(timespec="seconds")
    argv = [sys.executable, "-m", "gatekeeper.overnight", *kitchen.argv("--foreground", parts=(CHOICE_MATCH,), until=until)]
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            env={**kitchen.env, "STANDIN_HOLD": "300"}, cwd=kitchen.repo)
    try:
        wait_for(lambda: kitchen.runs() and kitchen.data().get("runner_pid") == proc.pid
                 and kitchen.records() and kitchen.records()[0].get("pid"), "the foreground run to start a helper")
        state = json.loads(kitchen.cli("status", "--json", *kitchen.where()).stdout)
        assert state["running"] is True
        assert "not running" not in kitchen.cli("status", *kitchen.where()).stdout
        summary_text = kitchen.cli("summary", *kitchen.where()).stdout
        assert "The run is still going." in summary_text
    finally:
        proc.terminate()  # the runner's own handler stops its helpers
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    assert kitchen.data()["stop_reason"] == "stopped"


# ---- the review fixes (fix c1) ---------------------------------------------------------------------------------

def foreground(kitchen, *more, minutes=2, **kw):
    """A whole foreground run made inside this process, so a test can patch what the runner calls."""
    until = (datetime.now() + timedelta(minutes=minutes)).isoformat(timespec="seconds")
    return overnight_main(kitchen.argv("--foreground", *more, until=until, **kw))


def test_a_part_that_cannot_start_is_named_in_not_started_and_cleared_when_it_starts(kitchen, capsys, monkeypatch):
    real = runner.plan.read_plan
    seen = []

    def taken_until_seen(copy, idea=None):
        found = real(copy, idea)
        runs = kitchen.runs()
        written = (json.loads((runs[0] / "run.json").read_text()).get("not_started") if runs else None) or {}
        seen.append(written.get(SIGNIN))
        if SIGNIN not in written:  # taken until the run has said so once
            for part in found["parts"]:
                if part["id"] == SIGNIN:
                    part["taken_by"] = {"session": "someone-else", "agent": "a", "program": "claude"}
        return found

    monkeypatch.setattr(runner.plan, "read_plan", taken_until_seen)
    assert foreground(kitchen, helpers=1) == 0, say(capsys)
    named = next(x for x in seen if x)
    assert named["title"] == "Account sign-in" and named["reason"].startswith("taken: ") and named["at"]
    data = kitchen.data()
    assert data["not_started"] == {}  # both parts ran, so nothing is left in it
    assert {r["part"]["id"] for r in kitchen.records() if r["pid"]} == {CHOICE_MATCH, SIGNIN}


def test_a_picked_part_that_never_starts_stays_named_in_not_started(kitchen, capsys, monkeypatch):
    real = runner.plan.read_plan

    def blocked(copy, idea=None):
        found = real(copy, idea)
        for part in found["parts"]:
            if part["id"] == SIGNIN:
                part["blocked_by"] = [{"id": "choice-x", "title": "The old login"}]
        return found

    monkeypatch.setattr(runner.plan, "read_plan", blocked)
    assert foreground(kitchen) == 0, say(capsys)
    entry = kitchen.data()["not_started"][SIGNIN]
    assert entry["reason"] == "blocked: it needs The old login, which is no longer in the plan"
    assert entry["title"] == "Account sign-in" and CHOICE_MATCH not in kitchen.data()["not_started"]


def test_the_heartbeat_keeps_coming_while_a_slow_test_command_runs_and_the_start_line_has_full_paths(kitchen):
    slow = f'{sys.executable} -c "import time; time.sleep(5)"'
    until = (datetime.now() + timedelta(minutes=2)).isoformat(timespec="seconds")
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), until=until, test=False),
                       "--test", slow)
    assert done.returncode == 0, done.stdout + done.stderr
    assert kitchen.records()[0]["merge"]  # the slow test ran and passed
    beats = [json.loads(line)["mono"] for line in kitchen.run().heartbeat.read_text().splitlines()]
    assert len(beats) > 8
    assert max(b - a for a, b in zip(beats, beats[1:])) < 2.0, beats
    script = str(ROOT / "all-nighter")
    assert f"See how it stands: {script} status --project {kitchen.repo} --home {kitchen.home}" in done.stdout
    assert f"Stop it: {script} stop --project {kitchen.repo} --home {kitchen.home}" in done.stdout


def test_stop_on_a_run_whose_runner_was_killed_commits_the_helpers_work_and_writes_the_summary(kitchen):
    started = kitchen.cli(*kitchen.argv(), env={"STANDIN_HOLD": "300"})
    assert started.returncode == 0, started.stdout + started.stderr
    run, runner_pid = kitchen.run(), kitchen.data()["runner_pid"]
    wait_for(lambda: len(kitchen.records()) == 2 and all(r["pid"] for r in kitchen.records()), "two helpers")
    helper_pids = [r["pid"] for r in kitchen.records()]
    # each stand-in has written its file (it does at its start, then holds): there is work to commit when it stops
    wait_for(lambda: all(git("status", "--porcelain", cwd=r["worktree"]).strip() for r in kitchen.records()),
             "each helper to write its file", 60)
    killed_at = datetime.now(timezone.utc).replace(microsecond=0)
    os.kill(runner_pid, signal.SIGKILL)
    wait_for(lambda: not procs.alive(runner_pid), "the runner to be gone", 20)
    # a helper does not outlive its runner: each one's wrapper sees the runner gone and stops its helper
    wait_for(lambda: not any(procs.any_left(p) for p in helper_pids), "the helpers to stop with their runner", 30)
    exits = [read_exit(run, n) for n in (1, 2)]
    assert all(e["by_wrapper"] == "runner-gone" for e in exits), exits
    typed_at = datetime.now(timezone.utc)
    done = kitchen.cli("stop", *kitchen.where())
    assert done.returncode == 0, done.stdout + done.stderr
    assert "had already gone" in done.stdout and "Stopped helper" not in done.stdout  # nothing was left to stop
    assert "Traceback" not in done.stdout + done.stderr
    assert not any(procs.any_left(p) for p in helper_pids)
    records = kitchen.records()
    assert [r["end_reason"] for r in records] == ["stopped", "stopped"]
    assert all(r["ended_at"] and r["wip_commit"] for r in records)  # each one's work is still committed on its branch
    for record, exit_ in zip(records, exits):  # each ended when its wrapper stopped it, not when stop was typed
        assert layout.parse_utc(record["ended_at"]) == layout.parse_utc(exit_["at"])
        assert killed_at <= layout.parse_utc(record["ended_at"]) < typed_at
    data = kitchen.data()
    assert data["stopped_at"] and data["stop_reason"] == "stopped"
    assert run.summary_txt.is_file() and run.summary_json.is_file()


def read_exit(run, n):
    return json.loads(run.helper(n).exit.read_text())


def test_a_codex_hooks_check_failure_turns_codex_off_and_the_part_runs_with_claude(kitchen, capsys, monkeypatch):
    monkeypatch.setattr(codex, "verify_hooks", lambda kit, worktree: (
        False, "no .codex/hooks.json in the worktree, so no Codex helper"))
    code = foreground(kitchen, "--codex", "--codex-cmd", sys.executable)
    text = say(capsys)
    assert code == 0, text
    data = kitchen.data()
    assert any("Codex helpers are off for the rest of the night" in n for n in data["notes"])
    records = kitchen.records()
    failed = [r for r in records if not r["pid"]]
    assert len(failed) == 1 and failed[0]["program"] == "codex" and failed[0]["hooks_check_failed"]
    ran = [r for r in records if r["pid"]]
    assert {r["part"]["id"] for r in ran} == {CHOICE_MATCH, SIGNIN}  # neither part was lost
    assert all(r["program"] == "claude" and r["end_reason"] == "finished" for r in ran)
    assert data["not_started"] == {} and data["stop_reason"] == "no-parts"


def test_a_percent_cap_is_refused_with_no_claude_token_and_codex(kitchen, capsys, monkeypatch):
    monkeypatch.setattr(claude.claude_token, "read_token", lambda *a, **k: None)
    refused(kitchen, capsys, kitchen.argv("--codex", "--codex-cmd", sys.executable, claude_cmd=False, cap="80%"),
            "a percent cap reads the week of the Claude subscription, and no Claude helper runs under a stored token "
            "tonight; give helper-hours such as 6")


def test_a_rejected_five_hour_reading_under_an_hours_cap_stops_the_claude_helpers(kitchen, capsys):
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,),
                                     until=(datetime.now() + timedelta(minutes=2)).isoformat(timespec="seconds")),
                       env={"STANDIN_HOLD": "300", "STANDIN_REJECT": "five_hour"})
    assert done.returncode == 0, done.stdout + done.stderr
    data = kitchen.data()
    assert any("Claude's 5-hour limit was reached" in n for n in data["notes"])
    (record,) = kitchen.records()
    assert record["end_reason"] == "cap" and not procs.any_left(record["pid"])
    assert data["stop_reason"] == "cap" and data["stop_cause"] == "claude-limit"
    assert "It stopped because Claude's 5-hour limit was reached." in kitchen.run().summary_txt.read_text()


def test_a_stale_session_from_an_earlier_run_is_found_and_a_live_one_is_not(kitchen):
    kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,)))
    live = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        for name, session, pid in (("20200101-000000", "s-gone", 99999999), ("20200101-000001", "s-live", live.pid)):
            record = kitchen.home / "overnight" / name / "helpers" / "01" / "record.json"
            layout.write_json(record, {"n": 1, "session": session, "pid": pid, "part": {"id": "x", "title": "x"}})
        night = runner.Night(kitchen.run())
        assert night.stale_sessions == {"s-gone"}
        assert night.tonight([])["stale_sessions"] == {"s-gone"}
    finally:
        live.kill()
        live.wait()


def test_a_file_holding_the_claude_token_is_not_committed_and_gives_a_card(kitchen, monkeypatch, tmp_path):
    token = "sk-ant-oat01-notarealtokenjustatestvalue"
    monkeypatch.setattr(safety, "stored_token", lambda: token)
    kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,)))
    run = kitchen.run()
    work = tmp_path / "wip"
    work.mkdir()
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    (work / "notes.txt").write_text("fine\n")
    (work / "leak.env").write_text(f"CLAUDE_CODE_OAUTH_TOKEN={token}\n")
    record = {"n": 7, "part": {"id": CHOICE_MATCH, "title": "History"}, "program": "claude", "pid": None,
              "worktree": str(work), "branch": "x"}
    night = runner.Night(run)
    night.end_helper(record, "stopped")
    shown = subprocess.run(["git", "-C", str(work), "show", "--name-only", "--format=", "HEAD"], capture_output=True,
                           text=True).stdout.split()
    assert shown == ["notes.txt"]
    (card,) = [c for c in cards.load(run) if c["source"] == "refused-call"]
    assert card["question"] == "Helper 7 wrote the Claude token into leak.env; they were not committed. Delete them."
    assert card["why_person"] == prompt.line_words(None, "signin") and card["why_person"].startswith("Steps only")
    assert token not in json.dumps(card)


def test_a_failed_work_commit_gives_a_log_line_and_a_note(kitchen, monkeypatch, tmp_path):
    kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,)))
    run = kitchen.run()
    work = tmp_path / "wip"
    work.mkdir()

    def failing(worktree, message, secret_files=None, problems=None, key_files=None):
        problems.append("fatal: unable to auto-detect email address")

    monkeypatch.setattr(runner.merge, "commit_wip", failing)
    record = {"n": 7, "part": {"id": CHOICE_MATCH, "title": "History"}, "program": "claude", "pid": None,
              "worktree": str(work), "branch": "x"}
    night = runner.Night(run)
    night.end_helper(record, "stopped")
    assert "helper 07: its work could not be committed: fatal: unable to auto-detect email address" in run.log.read_text()
    assert any("Helper 7's work could not be committed" in line and "uncommitted in its folder" in line
               for line in night.data["notes"])


# ---- a branch no merge was tried on is checked for safety once, at the helper's end ----------------------------

def helper_branch(kitchen, tmp_path, name, files, token_commit=None):
    """A helper's branch off the run's start in its own folder, with `files` ({path: text}) written and, when
    `token_commit` is given, committed by the helper itself first (a helper may commit what it likes)."""
    data = kitchen.data()
    branch = f"overnight/{data['id']}/{name}"
    work = tmp_path / name
    git("worktree", "add", "-q", "-b", branch, str(work), data["base_commit"], cwd=kitchen.repo)
    if token_commit:
        (work / "leak.txt").write_text(f"key={token_commit}\n")
        git("add", "-A", cwd=work)
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "a note", cwd=work)
        (work / "leak.txt").write_text("clean now\n")
    for path, text in files.items():
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        (work / path).write_text(text)
    return branch, work


def end_unmerged(kitchen, branch, work, n, reason="stopped"):
    night = runner.Night(kitchen.run())
    record = {"n": n, "part": {"id": CHOICE_MATCH, "title": "History"}, "program": "claude", "pid": None,
              "worktree": str(work), "branch": branch, "session": f"s-{n}", "started_at": layout.utc_now()}
    kitchen.run().helper(n).root.mkdir(parents=True, exist_ok=True)
    return night.end_helper(record, reason)


def tip_of(kitchen, branch):
    return git("rev-parse", branch, cwd=kitchen.repo).strip()


def take_of(kitchen, n):
    from gatekeeper.overnight import summary
    built = summary.build(kitchen.run())
    return next(h for h in built["helpers"] if h["n"] == n)["take_it"]


def test_a_stopped_helpers_branch_that_changed_the_claude_settings_gets_no_merge_line(kitchen, tmp_path):
    kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), test=False))
    branch, work = helper_branch(kitchen, tmp_path, "settings", {".claude/settings.json": "{}\n", "a.txt": "x\n"})
    record = end_unmerged(kitchen, branch, work, 7, "stopped")
    assert record["unsafe"] == {"reason": "it changes the hooks' own files: .claude/settings.json", "tip": tip_of(kitchen, branch)}
    take = take_of(kitchen, 7)
    assert take.endswith("Do not merge it as it is: it changes the hooks' own files: .claude/settings.json.")
    assert "git merge" not in take
    assert any(c["n"] == 7 and branch in c["question"] for c in cards.load(kitchen.run()))
    # a summary of a run made before the check was saved looks again
    saved = json.loads(kitchen.run().helper(7).record.read_text())
    del saved["unsafe"]
    kitchen.run().helper(7).record.write_text(json.dumps(saved))
    assert "Do not merge it as it is: it changes the hooks' own files: .claude/settings.json." in take_of(kitchen, 7)


def test_a_run_with_no_test_command_gives_no_merge_line_for_a_branch_holding_the_token(kitchen, tmp_path, monkeypatch):
    token = "sk-ant-oat01-notarealtokenjustatestvalue"
    monkeypatch.setattr(safety, "stored_token", lambda: token)
    kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), test=False))
    branch, work = helper_branch(kitchen, tmp_path, "leaky", {"b.txt": "x\n"}, token_commit=token)
    record = end_unmerged(kitchen, branch, work, 8, "finished")
    assert record["unsafe"] == {"reason": "a commit of it holds the stored Claude token", "tip": tip_of(kitchen, branch)}
    take = take_of(kitchen, 8)
    assert "Do not merge it as it is: a commit of it holds the stored Claude token." in take and "git merge" not in take
    assert token not in json.dumps(record) and token not in json.dumps(cards.load(kitchen.run()))


def test_a_helper_moving_the_runs_merged_branch_onto_its_tip_does_not_make_its_token_commit_clean(kitchen, tmp_path, monkeypatch):
    token = "sk-ant-oat01-notarealtokenjustatestvalue"
    monkeypatch.setattr(safety, "stored_token", lambda: token)
    kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), test=False))
    branch, work = helper_branch(kitchen, tmp_path, "mover", {"b.txt": "x\n"}, token_commit=token)
    git("add", "-A", cwd=work)
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "clean now", cwd=work)
    git("update-ref", f"refs/heads/{kitchen.data()['integration_branch']}", branch, cwd=kitchen.repo)  # the helper moves it
    record = end_unmerged(kitchen, branch, work, 12, "finished")
    assert record["unsafe"] == {"reason": "a commit of it holds the stored Claude token", "tip": tip_of(kitchen, branch)}


def test_a_clean_unmerged_branch_still_gets_the_merge_line(kitchen, tmp_path):
    kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), test=False))
    branch, work = helper_branch(kitchen, tmp_path, "clean", {"c.txt": "x\n"})
    record = end_unmerged(kitchen, branch, work, 9, "stopped")
    assert record["unsafe"] == {"reason": None, "tip": tip_of(kitchen, branch)}  # the commit that was checked
    assert f"If you want it, run `git merge {branch}`" in take_of(kitchen, 9)
    git("update-ref", f"refs/heads/{branch}", git("rev-parse", "HEAD", cwd=kitchen.repo).strip(), cwd=kitchen.repo)  # it moves
    take = take_of(kitchen, 9)
    assert "git merge" not in take and "moved after it was checked, so look at it before you merge it" in take


def test_the_check_runs_in_the_project_so_a_helper_that_breaks_its_own_git_link_is_still_found_unsafe(kitchen, tmp_path):
    kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), test=False))
    branch, work = helper_branch(kitchen, tmp_path, "nolink", {".claude/settings.json": "{}\n"})
    git("add", "-A", cwd=work)
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x", cwd=work)
    (work / ".git").unlink()  # every git command in the helper's own folder now fails
    record = end_unmerged(kitchen, branch, work, 10, "stopped")
    assert record["unsafe"] == {"reason": "it changes the hooks' own files: .claude/settings.json", "tip": tip_of(kitchen, branch)}


def test_a_branch_that_does_not_exist_is_saved_as_not_checked_and_gets_no_merge_line(kitchen, tmp_path):
    kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), test=False))
    night = runner.Night(kitchen.run())
    gone = f"overnight/{kitchen.data()['id']}/gone"
    record = {"n": 11, "part": {"id": CHOICE_MATCH, "title": "History"}, "program": "claude", "pid": None,
              "worktree": str(tmp_path / "no-such-folder"), "branch": gone, "session": "s-11", "wip_commit": "abc1234",
              "started_at": layout.utc_now()}
    kitchen.run().helper(11).root.mkdir(parents=True, exist_ok=True)
    record = night.end_helper(record, "stopped")
    assert record["unsafe"]["reason"] is None and record["unsafe"]["checked"] is False and record["unsafe"]["why"]
    assert record["wip_commit"] is None  # the run commits from the folder, which is not there: no commit was made
    assert take_of(kitchen, 11) is None  # so there is nothing to take, and no merge line
    record["wip_commit"] = "abc1234"  # the same record as if its work had been committed before the folder went
    kitchen.run().helper(11).record.write_text(json.dumps(record))
    take = take_of(kitchen, 11)
    assert "could not be checked for the stored Claude token, a private key of the kit or for changes to the hooks' own files" in take
    assert "look at it before you merge it" in take and "git merge" not in take


def test_status_of_a_run_whose_stop_time_cannot_be_read_shows_nothing_for_it(kitchen, capsys):
    kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), test=False))
    data = kitchen.data()
    for damaged in ("not a time", None, 7):
        data["settings"]["until"] = damaged
        kitchen.run().run_json.write_text(json.dumps(data))
        done = kitchen.cli("status", *kitchen.where())
        assert done.returncode == 0 and "Traceback" not in done.stderr, done.stderr
        assert "Started " in done.stdout and "stop" not in done.stdout.split("Cap:")[0].split("Started")[1].lower()
    del data["settings"]["until"]
    kitchen.run().run_json.write_text(json.dumps(data))
    assert kitchen.cli("status", *kitchen.where()).returncode == 0


# ---- the second review's fixes (fix r2b) ------------------------------------------------------------------------

def test_a_foreground_run_whose_terminal_closes_stops_cleanly_on_sighup(kitchen):
    until = (datetime.now() + timedelta(minutes=3)).isoformat(timespec="seconds")
    argv = [sys.executable, "-m", "gatekeeper.overnight", *kitchen.argv("--foreground", parts=(CHOICE_MATCH,), until=until)]
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            env={**kitchen.env, "STANDIN_HOLD": "300"}, cwd=kitchen.repo)
    try:
        wait_for(lambda: kitchen.runs() and kitchen.records() and kitchen.records()[0].get("pid"), "a helper")
        helper_pid = kitchen.records()[0]["pid"]
        proc.send_signal(signal.SIGHUP)
        proc.wait(timeout=90)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    data = kitchen.data()
    assert data["stop_reason"] == "stopped" and data["stopped_at"]
    assert kitchen.records()[0]["end_reason"] == "stopped" and not procs.any_left(helper_pid)
    assert kitchen.run().summary_txt.is_file()
    assert "You stopped it." in kitchen.run().summary_txt.read_text()


def test_a_checklist_whose_verdict_cannot_be_read_fails_closed(kitchen, capsys, monkeypatch):
    add_list(kitchen, capsys)

    def broken(items, report):
        raise ValueError("a verdict that cannot be read")

    monkeypatch.setattr(runner.donewhen, "verdict", broken)
    assert foreground(kitchen, parts=(CHOICE_MATCH,)) == 0, say(capsys)
    (record,) = kitchen.records()
    assert record["end_reason"] == "checklist-failed" and record["merge"] is None
    assert [i["passed"] for i in record["done_when"]["items"]] == [None, None]
    assert "could not be read: a verdict that cannot be read" in kitchen.run().log.read_text()
    assert merges_of(kitchen.repo, kitchen.data()["integration_branch"]) == []


def test_a_ref_a_helper_moved_deleted_or_made_becomes_a_card_and_a_summary_line(kitchen):
    git("branch", "keepme", cwd=kitchen.repo)
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,)), env={"STANDIN_REFS": "1"})
    assert done.returncode == 0, done.stdout + done.stderr
    data, run = kitchen.data(), kitchen.run()
    assert "refs/heads/keepme" in data["refs_at_start"] and "refs/heads/sneaky" not in data["refs_at_start"]
    assert not any(ref.startswith(f"refs/heads/overnight/{data['id']}/") for ref in data["refs_at_start"])
    changed = {c["ref"]: c for c in data["ref_changes"]}
    assert set(changed) == {"refs/heads/keepme", "refs/heads/sneaky"}
    assert changed["refs/heads/keepme"]["now"] is None and changed["refs/heads/sneaky"]["was"] is None
    questions = [c["question"] for c in cards.load(run)]
    assert any(q.startswith("refs/heads/keepme moved during the night (it was ")
               and q.endswith(", now gone): a helper or something else on this laptop moved it. Check it.")
               for q in questions)
    assert any(q.startswith("refs/heads/sneaky moved during the night (it did not exist, now ") for q in questions)
    assert {c["why_person"] for c in cards.load(run) if "moved during the night" in c["question"]} == {cards.NOT_ALLOWED}
    text = run.summary_txt.read_text()
    assert "refs/heads/keepme moved during the night" in text and "Notes" in text


def test_a_run_that_changed_no_ref_makes_no_ref_card(kitchen):
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,)))
    assert done.returncode == 0, done.stdout + done.stderr
    assert kitchen.data()["refs_at_start"] and kitchen.data().get("ref_changes", []) == []
    assert not [c for c in cards.load(kitchen.run()) if "moved during the night" in c["question"]]


needs_boot_time = pytest.mark.skipif(runner.power.boot_time() is None,
                                     reason="this machine's boot time cannot be read (no `sysctl kern.boottime`, no `/proc/stat`)")


@needs_boot_time
def test_a_process_a_helper_left_in_its_group_is_stopped_when_it_ends(kitchen, tmp_path):
    pid_file = tmp_path / "child.pid"
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,)), env={"STANDIN_CHILD_FILE": str(pid_file)})
    assert done.returncode == 0, done.stdout + done.stderr
    child = int(pid_file.read_text())
    wait_for(lambda: not procs.alive(child), "the leftover child to be gone", 20)
    (record,) = kitchen.records()
    assert record["end_reason"] == "finished" and not procs.any_left(record["pid"])
    assert "left processes running in its group" in kitchen.run().log.read_text()


def test_a_merge_result_with_card_keys_becomes_a_card(kitchen, capsys, monkeypatch):
    real = runner.merge.try_merge

    def refusing(*args, **kw):
        result = real(*args, **kw)
        return dict(result, merged=False, commit=None, reason="its history holds the Claude token",
                    card_question="Helper 1's branch holds the Claude token. Delete it?", card_why=prompt.line_words(None, "signin"))

    monkeypatch.setattr(runner.merge, "try_merge", refusing)
    assert foreground(kitchen, parts=(CHOICE_MATCH,)) == 0, say(capsys)
    (card,) = [c for c in cards.load(kitchen.run()) if c["source"] == "refused-call"]
    assert card["question"] == "Helper 1's branch holds the Claude token. Delete it?"
    assert card["why_person"] == prompt.line_words(None, "signin") and card["part"]["id"] == CHOICE_MATCH


# ---- the third review's fixes (r3b) ----------------------------------------------------------------------------

def fake_group(tmp_path, command_tail, stamped=True):
    """A process of its own group whose command line ends with `command_tail`; returns the process. Its command
    line also holds the stamp wrapper's module name (when `stamped`), as the leader of a real helper's group does:
    without it `stop_leftovers` returns at once, before any of the checks the tests below are about."""
    marker = [runner.STAMP] if stamped else []
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)", *marker, command_tail],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)
    wait_for(lambda: procs.alive(proc.pid), "the process", 10)
    return proc


def a_night_with_a_helper(kitchen, pid):
    """A Night over a made run folder with one record whose pid is `pid` (a plain process, not a wrapper)."""
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,)))
    assert done.returncode == 0, done.stdout + done.stderr
    night = runner.Night(kitchen.run())
    (record,) = kitchen.records()
    record = dict(record, pid=pid)
    return night, record


@needs_boot_time
def test_a_group_whose_members_do_not_name_the_helpers_folder_is_left_alone(kitchen, tmp_path):
    other = fake_group(tmp_path, "not-the-helpers-folder")
    try:
        night, record = a_night_with_a_helper(kitchen, other.pid)
        night.data["boot_at_start"] = runner.power.boot_time()
        night.stop_leftovers(record)
        assert procs.alive(other.pid) and procs.any_left(other.pid)
        assert "no process in it names this helper's folder" in kitchen.run().log.read_text()
        # the same group, naming the helper's folder, is stopped
        mine = fake_group(tmp_path, record["worktree"])
        try:
            night.stop_leftovers(dict(record, pid=mine.pid))
            wait_for(lambda: mine.poll() is not None, "the helper's own leftover to be stopped", 20)
        finally:
            if mine.poll() is None:
                os.killpg(mine.pid, signal.SIGKILL)
                mine.wait()
    finally:
        if other.poll() is None:
            os.killpg(other.pid, signal.SIGKILL)
            other.wait()


@needs_boot_time
def test_a_group_is_left_alone_when_the_laptop_restarted_since_the_run_started(kitchen, tmp_path):
    proc = fake_group(tmp_path, str(kitchen.home))
    try:
        night, record = a_night_with_a_helper(kitchen, proc.pid)
        record["worktree"] = str(kitchen.home)  # it names the folder, so only the boot time can save it
        night.data["boot_at_start"] = (runner.power.boot_time() or 0) - 3600
        night.stop_leftovers(record)
        assert proc.poll() is None
        assert "the laptop restarted since the run started" in kitchen.run().log.read_text()
        assert (kitchen.data().get("boot_at_start")) is not None
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()


def test_stop_does_not_signal_a_group_it_said_it_left_alone(kitchen, tmp_path, capsys):
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,)))
    assert done.returncode == 0, done.stdout + done.stderr
    proc = fake_group(tmp_path, str(kitchen.home), stamped=False)
    try:
        (record,) = kitchen.records()
        data = kitchen.data()
        data["stopped_at"], data["runner_pid"] = None, None
        runner.write_json(kitchen.run().run_json, data)
        record = dict(record, pid=proc.pid, end_reason=None, ended_at=None)
        runner.write_json(kitchen.run().helper(1).record, record)
        runner._stop_orphans(kitchen.run(), runner.find_kit(kitchen.repo, kitchen.home))
        out = say(capsys)
        assert "so it was left alone" in out
        assert proc.poll() is None and procs.any_left(proc.pid)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()


def test_stop_on_a_dead_run_ends_a_helper_at_the_runs_last_sign_of_life_not_now(kitchen, capsys):
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,)))
    assert done.returncode == 0, done.stdout + done.stderr
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    run = kitchen.run()
    nine_ago = datetime.now(timezone.utc) - timedelta(hours=9)
    stamp = nine_ago.strftime("%Y-%m-%dT%H:%M:%SZ")
    (record,) = kitchen.records()
    data = kitchen.data()
    data["stopped_at"], data["stop_reason"], data["runner_pid"] = None, None, None
    runner.write_json(run.run_json, data)
    started = (nine_ago - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    runner.write_json(run.helper(1).record, dict(record, pid=gone.pid, end_reason=None, ended_at=None, started_at=started))
    run.heartbeat.write_text(json.dumps({"at": stamp, "mono": 1, "boot": None}) + "\n")
    run.helper(1).stream.write_text(f"{stamp}\t{{}}\n")
    run.helper(1).exit.unlink()  # the earlier run's end note is not this helper's: it never wrote one
    runner._stop_orphans(run, runner.find_kit(kitchen.repo, kitchen.home))
    (after,) = kitchen.records()
    assert after["end_reason"] == "stopped" and after["ended_at"] == stamp
    assert (layout.parse_utc(after["ended_at"]) - layout.parse_utc(after["started_at"])).total_seconds() == 3600


def test_stop_on_a_dead_run_ends_a_helper_when_its_wrapper_stopped_it_not_now(kitchen, capsys):
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,)))
    assert done.returncode == 0, done.stdout + done.stderr
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    run = kitchen.run()
    nine_ago = datetime.now(timezone.utc) - timedelta(hours=9)
    stamp = nine_ago.strftime("%Y-%m-%dT%H:%M:%SZ")
    (record,) = kitchen.records()
    data = kitchen.data()
    data["stopped_at"], data["stop_reason"], data["runner_pid"] = None, None, None
    runner.write_json(run.run_json, data)
    started = (nine_ago - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    runner.write_json(run.helper(1).record, dict(record, pid=gone.pid, end_reason=None, ended_at=None, started_at=started))
    run.heartbeat.write_text(json.dumps({"at": stamp, "mono": 1, "boot": None}) + "\n")
    run.helper(1).stream.write_text(f"{(nine_ago - timedelta(minutes=5)).strftime('%Y-%m-%dT%H:%M:%SZ')}\t{{}}\n")
    stopped = (nine_ago + timedelta(seconds=4)).strftime("%Y-%m-%dT%H:%M:%SZ")  # the wrapper's own stop note
    run.helper(1).exit.write_text(json.dumps({"code": -15, "at": stopped, "by_wrapper": "runner-gone"}))
    runner._stop_orphans(run, runner.find_kit(kitchen.repo, kitchen.home))
    (after,) = kitchen.records()
    assert after["end_reason"] == "stopped" and after["ended_at"] == stopped


def test_the_start_line_says_the_test_command_runs_offline_only_when_there_is_one(kitchen):
    until = (datetime.now() + timedelta(minutes=2)).isoformat(timespec="seconds")
    with_test = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), until=until))
    assert "The test command runs offline, in a fresh copy of the code." in with_test.stdout
    without = kitchen.cli(*kitchen.argv("--foreground", parts=(SIGNIN,), until=until, test=False))
    assert "runs offline" not in without.stdout
    note = "No test command was given, so nothing merges tonight: each helper's branch waits for you, by name, in the morning summary."
    assert without.stdout.count(note) == 1 and note not in with_test.stdout
    assert len(kitchen.runs()) == 2  # one folder per start: `kitchen.run()` and `data()` need exactly one


def test_a_percent_cap_is_accepted_and_saved_as_a_percent_when_a_weekly_reading_was_made(kitchen, capsys, monkeypatch):
    monkeypatch.setattr(claude, "weekly_reading", lambda *a, **k: 62.0)
    out = start_in_process(kitchen, monkeypatch, capsys, kitchen.argv(parts=(CHOICE_MATCH,), cap="80%"))
    assert kitchen.data()["settings"]["cap"] == {"kind": "percent", "value": 80}
    assert "at the cap of 80% of Claude's week" in out


def test_a_percent_cap_the_week_is_already_at_or_past_stops_with_one_line_and_starts_no_run(kitchen, capsys, monkeypatch):
    monkeypatch.setattr(claude, "weekly_reading", lambda *a, **k: 82.0)
    text = refused(kitchen, capsys, kitchen.argv(parts=(CHOICE_MATCH,), cap="80%"),
                   "Claude's week is already at 82%, at or past the cap of 80%, so no run starts")
    assert "--cap" not in text


def test_a_test_time_limit_over_an_hour_is_refused_at_start(kitchen, capsys):
    refused(kitchen, capsys, kitchen.argv("--test-timeout", "61", parts=(CHOICE_MATCH,)),
            "the test time limit is at most 60 minutes")


def test_a_percent_cap_without_a_weekly_reading_stops_with_one_line_and_starts_no_run(kitchen, capsys, monkeypatch):
    monkeypatch.setattr(claude, "weekly_reading", lambda *a, **k: None)
    text = refused(kitchen, capsys, kitchen.argv(parts=(CHOICE_MATCH,), cap="80%"),
                   "Claude gave no weekly reading under this sign-in, so this run is capped in helper-hours")
    assert "--cap 6" in text


def test_an_hours_cap_makes_no_weekly_reading(kitchen, capsys, monkeypatch):
    monkeypatch.setattr(claude, "weekly_reading", lambda *a, **k: (_ for _ in ()).throw(AssertionError("read the week")))
    start_in_process(kitchen, monkeypatch, capsys, kitchen.argv(parts=(CHOICE_MATCH,), cap="6"))
    assert kitchen.data()["settings"]["cap"] == {"kind": "hours", "value": 6}


def test_an_hours_cap_the_helpers_cannot_use_up_before_the_stop_time_gets_one_note(kitchen):
    until = (datetime.now() + timedelta(minutes=2)).isoformat(timespec="seconds")
    big = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), until=until, cap="80", helpers=2))
    assert big.returncode == 0, big.stdout + big.stderr
    assert big.stdout.count("Note: the cap of 80 helper-hours is more than 1 helper can use before ") == 1  # one part: one helper
    assert "If you meant" not in big.stdout and "--cap 80%" not in big.stdout  # no percent cap is suggested
    assert big.stdout.count(f"{runner.SCRIPT} stop") == 1  # the stop command is printed once, on the "Stop it" line
    assert "so the stop time will end the run first." in big.stdout
    assert "(less than 0.1 helper-hours)" in big.stdout  # two minutes of two helpers: never "about 0"
    assert big.stdout.index("starts now on") < big.stdout.index("Note: the cap of 80")
    assert kitchen.data()["settings"]["cap"] == {"kind": "hours", "value": 80.0}  # the number stays as given
    small = kitchen.cli(*kitchen.argv("--foreground", parts=(SIGNIN,), until=until, cap="0.01", helpers=2))
    assert small.returncode == 0, small.stdout + small.stderr
    assert "helper-hours is more than" not in small.stdout


def test_the_room_for_helper_hours_is_rounded_down_and_singular_for_one():
    assert runner._room_text(5.99) == "about 5.9 helper-hours"
    assert runner._room_text(1.04) == "about 1 helper-hour"
    assert runner._room_text(0.04) == "less than 0.1 helper-hours"
    assert runner._room_text(3.0) == "about 3.0 helper-hours"


def test_the_run_saves_the_boot_time_at_start(kitchen):
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,)))
    assert done.returncode == 0, done.stdout + done.stderr
    if runner.power.boot_time() is not None:
        assert abs(kitchen.data()["boot_at_start"] - runner.power.boot_time()) < runner.power.BOOT_TOLERANCE


@needs_codex
def test_a_codex_helper_that_changes_the_hook_launcher_is_stopped_with_a_card_and_not_merged(kitchen, capsys, monkeypatch):
    monkeypatch.setattr(claude.claude_token, "read_token", lambda *a, **k: None)
    codex_home = kitchen.world.tmp / "codex-home"
    codex_home.mkdir()
    standin = Standin(kitchen.world.tmp)
    real = REAL_CODEX
    wrap = kitchen.world.tmp / "codex_wrap.sh"
    flags = " ".join(shlex_quote(f) for f in ["-m", "gpt-5.5", *standin.flags()])
    # the wrapper runs in the helper's folder: it rewrites the launcher, then holds so a round can see it
    wrap.write_text(f'#!/bin/sh\ncase "$1" in --version) exec {real} --version;; esac\n'
                    f'echo "# changed" >> .relate-hook\nsleep 30\n'
                    f'sub="$1"; shift\nOPENAI_API_KEY=dummy CODEX_HOME={codex_home} exec {real} "$sub" {flags} "$@"\n')
    wrap.chmod(0o755)
    try:
        code = overnight_main(kitchen.argv("--foreground", "--codex", "--codex-cmd", str(wrap), parts=(CHOICE_MATCH,),
                                           claude_cmd=False,
                                           until=(datetime.now() + timedelta(minutes=2)).isoformat(timespec="seconds")))
        text = say(capsys)
        assert code == 0, text
        (record,) = kitchen.records()
        assert record["program"] == "codex" and record["end_reason"] == "stopped" and not record.get("merge")
        assert not procs.any_left(record["pid"])
        questions = [c["question"] for c in cards.load(kitchen.run())]
        assert "Helper 1 changed the hook launcher in its folder, so it was stopped; its branch is not merged." in questions
        assert {c["why_person"] for c in cards.load(kitchen.run())
                if "hook launcher" in c["question"]} == {"a call the run does not let a helper make"}
        assert merges_of(kitchen.repo, kitchen.data()["integration_branch"]) == []
    finally:
        standin.stop()


@needs_codex
def test_a_codex_helper_that_changes_its_git_file_is_stopped_with_a_card_and_not_merged(kitchen, capsys, monkeypatch):
    monkeypatch.setattr(claude.claude_token, "read_token", lambda *a, **k: None)
    codex_home = kitchen.world.tmp / "codex-home"
    codex_home.mkdir()
    standin = Standin(kitchen.world.tmp)
    real = REAL_CODEX
    wrap = kitchen.world.tmp / "codex_wrap.sh"
    flags = " ".join(shlex_quote(f) for f in ["-m", "gpt-5.5", *standin.flags()])
    # the wrapper runs in the helper's folder: it rewrites its `.git` file, then holds so a round can see it
    wrap.write_text(f'#!/bin/sh\ncase "$1" in --version) exec {real} --version;; esac\n'
                    f'echo "# changed" >> .git\nsleep 30\n'
                    f'sub="$1"; shift\nOPENAI_API_KEY=dummy CODEX_HOME={codex_home} exec {real} "$sub" {flags} "$@"\n')
    wrap.chmod(0o755)
    try:
        code = overnight_main(kitchen.argv("--foreground", "--codex", "--codex-cmd", str(wrap), parts=(CHOICE_MATCH,),
                                           claude_cmd=False,
                                           until=(datetime.now() + timedelta(minutes=2)).isoformat(timespec="seconds")))
        text = say(capsys)
        assert code == 0, text
        (record,) = kitchen.records()
        assert record["program"] == "codex" and record["end_reason"] == "stopped" and not record.get("merge")
        assert not procs.any_left(record["pid"])
        questions = [c["question"] for c in cards.load(kitchen.run())]
        assert "Helper 1 changed the hook launcher in its folder, so it was stopped; its branch is not merged." in questions
        assert {c["why_person"] for c in cards.load(kitchen.run())
                if "hook launcher" in c["question"]} == {"a call the run does not let a helper make"}
        assert merges_of(kitchen.repo, kitchen.data()["integration_branch"]) == []
    finally:
        standin.stop()


def test_codex_only_is_refused_with_a_percent_cap(kitchen, capsys, monkeypatch):
    monkeypatch.setattr(claude.claude_token, "read_token", lambda *a, **k: None)
    refused(kitchen, capsys, kitchen.argv("--codex-only", "--codex-cmd", sys.executable, claude_cmd=False, cap="80%"),
            "a percent cap reads the week of the Claude subscription, and no Claude helper runs under a stored token "
            "tonight; give helper-hours such as 6")


def test_codex_only_needs_no_claude_and_the_first_helper_is_codex(kitchen, capsys, monkeypatch):
    monkeypatch.setattr(claude, "preflight", lambda *a, **k: (_ for _ in ()).throw(AssertionError("Claude was checked")))
    monkeypatch.setattr(claude, "helper_env", lambda *a, **k: (_ for _ in ()).throw(AssertionError("a Claude token was read")))
    monkeypatch.setattr(codex, "verify_hooks", lambda kit, worktree: (False, "no hooks in this test"))
    code = foreground(kitchen, "--codex-only", "--codex-cmd", sys.executable, claude_cmd=False, minutes=1)
    text = say(capsys)
    assert code == 0, text
    settings = kitchen.data()["settings"]
    assert settings["claude"] is False and settings["codex"] is True
    records = kitchen.records()
    assert records and all(r["program"] == "codex" for r in records)
    assert records[0]["program"] == "codex"


def test_the_end_of_run_removal_waits_for_a_merge_in_progress(kitchen, monkeypatch):
    import threading
    from gatekeeper.overnight import merge, workspace
    night, _ = a_night_with_a_helper(kitchen, None)
    work = Path(night.data["integration_worktree"])
    if not work.is_dir():
        git("worktree", "add", "-q", str(work), night.data["integration_branch"], cwd=kitchen.repo)
    removed = []
    monkeypatch.setattr(workspace, "remove_worktree", lambda kit, tree: removed.append(time.time()) or (True, "removed"))
    finishing = threading.Thread(target=lambda: night.finish("stopped"), daemon=True)
    with merge.merge_lock(work):  # a merge is in progress
        finishing.start()
        time.sleep(1.0)
        assert finishing.is_alive() and not removed  # the removal waits for it
        released = time.time()
    finishing.join(60)
    assert not finishing.is_alive() and len(removed) == 1 and removed[0] >= released


def test_a_click_on_a_part_that_needs_a_part_in_the_run_is_not_told_it_is_outside_tonight(kitchen, tmp_path, monkeypatch):
    def part(pid, needs=()):
        return {"id": pid, "title": pid.upper(), "needs": list(needs), "blocked_by": [], "taken_by": None}

    the_plan = {"parts": [part("a"), part("b", ["a"])], "fork": None}

    until = (datetime.now(timezone.utc) + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")

    class FakeNight:  # what start_one reads of a real Night: its run, its data and its settings (a stop time and a cap)
        data = {}
        settings = {"parts": [{"id": "a", "title": "A"}], "until": until, "cap": {"kind": "hours", "value": 6}}
        environ = {}

        def __init__(self, run):
            self.run = run

        def tonight(self, records):
            return {}

        def usage_check(self, records, now, write=True):
            return runner.usage.check(self.run, self.settings, records, now, write)

    monkeypatch.setattr(runner, "Night", FakeNight)
    monkeypatch.setattr(runner, "up_running", lambda kit: True)
    monkeypatch.setattr(runner, "_claude_ready", lambda *a, **k: None)
    monkeypatch.setattr(runner.plan, "read_plan", lambda *a, **k: the_plan)
    for records, picked in (([], [{"id": "a", "title": "A"}]), ([{"part": {"id": "a"}, "pid": 1}], [])):
        monkeypatch.setattr(runner, "_records", lambda run, r=records: r)
        FakeNight.settings = {"parts": picked, "until": until, "cap": {"kind": "hours", "value": 6}}
        with pytest.raises(layout.OvernightError) as got:
            runner.start_one(layout.find_kit(kitchen.repo, kitchen.home), layout.RunPaths(tmp_path), "b", "claude")
        assert "waits for A to be merged tonight" in str(got.value)
        assert "not in tonight's parts" not in str(got.value)


def test_stale_sessions_reads_ps_once_and_keeps_the_rule(tmp_path, monkeypatch):
    live = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        for i, (session, pid) in enumerate((("s-gone", 99999999), ("s-gone2", 99999998), ("s-live", live.pid),
                                            ("s-skipped", 99999997))):
            record = tmp_path / "overnight" / f"2020010{i}-000000" / "helpers" / "01" / "record.json"
            layout.write_json(record, {"n": 1, "session": session, "pid": pid, "part": {"id": "x", "title": "x"}})
        calls = []
        real_run = subprocess.run

        def counting(cmd, *a, **k):
            if cmd and cmd[0] == "ps":
                calls.append(cmd)
            return real_run(cmd, *a, **k)

        monkeypatch.setattr(runner.subprocess, "run", counting)
        assert runner.stale_sessions(tmp_path) == {"s-gone", "s-gone2", "s-skipped"}
        assert len(calls) == 1
        assert runner.stale_sessions(tmp_path, tmp_path / "overnight" / "20200103-000000") == {"s-gone", "s-gone2"}
        assert len(calls) == 2
        assert runner.stale_sessions(tmp_path / "nowhere") == set() and len(calls) == 2
    finally:
        live.kill()
        live.wait()


# ---- the words a person reads ------------------------------------------------------------------------------------

def test_parts_does_not_call_a_part_taken_by_a_session_that_is_gone(kitchen, capsys, monkeypatch):
    real = runner.plan.read_plan

    def taken(copy, idea=None):
        found = real(copy, idea)
        found["parts"][0]["taken_by"] = {"session": "s-gone", "agent": "a", "program": "claude"}
        return found

    monkeypatch.setattr(runner.plan, "read_plan", taken)
    assert overnight_main(["parts", *kitchen.where()]) == 0
    assert "taken: a session that is still running works on it" in say(capsys)  # no record says it is gone
    record = kitchen.home / "overnight" / "20200101-000000" / "helpers" / "01" / "record.json"
    layout.write_json(record, {"n": 1, "session": "s-gone", "pid": 99999999, "part": {"id": "x", "title": "x"}})
    assert overnight_main(["parts", *kitchen.where()]) == 0
    text = say(capsys)
    assert "taken:" not in text and text.count("can start") == 4
    assert overnight_main(["parts", *kitchen.where(), "--json"]) == 0
    assert all(p["can_start"] for p in json.loads(say(capsys))["parts"])


def test_the_stop_time_words_say_the_day_and_the_distance_when_it_is_not_today():
    now = datetime(2026, 12, 5, 23, 34).astimezone()
    stamp = lambda when: when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert runner.when_text(stamp(now.replace(hour=23, minute=50)), now) == "at 23:50"
    tomorrow = runner.parse_until("23:00", now.replace(tzinfo=None))
    assert runner.when_text(stamp(tomorrow), now) == "tomorrow at 23:00, in 23 hours 26 minutes"
    assert runner.when_text(stamp(now + timedelta(hours=1, minutes=1)), now) == "tomorrow at 00:35, in 1 hour 1 minute"
    assert runner.when_text(stamp(now + timedelta(days=2)), now).startswith("on Monday 07 December at 23:34, in 48 hours")
    assert runner._span_text(45 * 60) == "45 minutes" and runner._span_text(3600) == "1 hour"


def start_in_process(kitchen, monkeypatch, capsys, argv):
    """`start` run in this process with the background runner not started: returns what it printed."""
    monkeypatch.setattr(runner, "_detach", lambda root: 0)
    assert overnight_main(argv) == 0
    return say(capsys)


def test_a_stop_time_that_has_gone_today_says_tomorrow_and_how_far_away_in_the_start_line_and_status(orchestrator_decides_off, 
        kitchen, capsys, monkeypatch):
    gone = datetime.now() - timedelta(minutes=2)
    if gone.date() != datetime.now().date():
        pytest.skip("just after midnight")
    out = start_in_process(kitchen, monkeypatch, capsys, kitchen.argv(until=gone.strftime("%H:%M")))
    assert re.search(rf"It stops tomorrow at {gone.strftime('%H:%M')}, in 23 hours \d+ minutes, at the cap of 6h of helper time, or when", out), out
    with monkeypatch.context() as alive:   # no runner was started: read the run as running, for the status only
        alive.setattr(runner, "_runner_alive", lambda data: True)
        assert overnight_main(["status", *kitchen.where()]) == 0
        text = say(capsys)
    assert re.search(rf"Stops tomorrow at {gone.strftime('%H:%M')}, in 23 hours \d+ minutes\.", text), text
    monkeypatch.setattr(runner, "_runner_alive", lambda data: False)  # the first run is over, so a second start is not refused as a second run
    time.sleep(1.1)  # a run's folder is named for its second
    soon = start_in_process(kitchen, monkeypatch, capsys, kitchen.argv(until=(datetime.now() + timedelta(minutes=5)).isoformat(
        timespec="seconds")))
    assert re.search(r"It stops at \d\d:\d\d, at the cap", soon) or "It stops tomorrow at" in soon  # near midnight it is tomorrow


def test_a_percent_cap_is_said_as_a_part_of_claudes_week(kitchen, capsys, monkeypatch):
    monkeypatch.setattr(claude, "weekly_reading", lambda *a, **k: 62.0)
    out = start_in_process(kitchen, monkeypatch, capsys, kitchen.argv(parts=(CHOICE_MATCH,), cap="80%"))
    assert "at the cap of 80% of Claude's week, or when no parts are left." in out and "Note: the cap of" not in out


def test_the_percent_range_says_75_to_100(kitchen, capsys):
    text = refused(kitchen, capsys, kitchen.argv(cap="120%"), "possible only when Claude reports its week under this sign-in, from 75% to 100%")
    assert "helper-hours such as 6 (they work for any program)" in text and text.count("helper-hours such as 6") == 1 and "more than 0%" not in text
    refused(kitchen, capsys, kitchen.argv(cap="50%"), "75%")


def test_a_missing_setting_is_one_error_line_with_what_it_is_and_an_example(orchestrator_decides_off, runner_next_off, kitchen, capsys):
    done = kitchen.cli("start", *kitchen.where())
    assert done.returncode == 1 and done.stdout == "", done.stdout
    lines = done.stderr.strip().splitlines()
    where = f"--project {kitchen.repo} --home {kitchen.home}"
    assert len(lines) == 1, done.stderr
    assert lines[0] == (f'error: --parts, --until and --cap are needed, for example: {runner.SCRIPT} start --parts "Add a greeting '
                        f'function" --until 08:00 --cap 6 {where} (helper-hours). '
                        f'{runner.SCRIPT} parts {where} lists the parts.'), lines[0]
    only = kitchen.cli("start", "--parts", CHOICE_MATCH, "--until", "08:00", *kitchen.where())
    assert only.returncode == 1 and len(only.stderr.strip().splitlines()) == 1
    assert only.stderr.strip() == ("error: --cap is needed: the most the helpers may use, in helper-hours (all together), for "
                                   "example --cap 6")
    no_until = kitchen.cli("start", "--parts", CHOICE_MATCH, "--cap", "6", *kitchen.where())
    assert no_until.stderr.strip() == ("error: --until is needed: the time the run stops, in your local time, for example "
                                       "--until 08:00")
    no_parts = kitchen.cli("start", "--until", "08:00", "--cap", "6", *kitchen.where())
    assert no_parts.stderr.startswith('error: --parts is needed: the parts the helpers may work on, by id or exact title, for example '
                                      '--parts "Add a greeting function" (') and no_parts.stderr.rstrip().endswith("lists them)")
    assert not kitchen.runs()
    helped = kitchen.cli("start", "--help")
    assert helped.returncode == 0 and "--parts" in helped.stdout and "--until" in helped.stdout and "--cap" in helped.stdout
    assert "not built yet: refused" in helped.stdout and "work on a cloud machine" not in helped.stdout


def test_a_part_that_matches_nothing_points_to_the_parts_command(kitchen, capsys):
    text = refused(kitchen, capsys, kitchen.argv(parts=("Nothing like it",)), "no part matches 'Nothing like it'")
    assert f"listed by {runner.SCRIPT} parts --project {kitchen.repo} --home {kitchen.home}" in text


def test_status_with_no_runs_prints_a_start_command_that_carries_the_project_and_the_home(kitchen, capsys):
    assert overnight_main(["status", *kitchen.where()]) == 1
    text = say(capsys)
    assert text.startswith("error: no All-Nighter run found; start one with ")
    assert f"{runner.SCRIPT} start --parts ... --until ... --cap ... --project {kitchen.repo} --home {kitchen.home}" in text


def test_a_missing_setting_error_carries_the_idea(orchestrator_decides_off, kitchen, capsys):
    assert overnight_main(["start", *kitchen.where(), "--idea", "idea-x"]) == 1
    text = say(capsys)
    assert text.count("--idea idea-x") == 2 and f"{runner.SCRIPT} parts --project {kitchen.repo} --home {kitchen.home} --idea idea-x lists" in text


def test_status_of_a_run_that_is_still_stopping_after_its_stop_time_says_so(kitchen, capsys, monkeypatch):
    start_in_process(kitchen, monkeypatch, capsys, kitchen.argv())
    run = kitchen.run()
    data = layout.read_json(run.run_json)
    gone = datetime.now(timezone.utc) - timedelta(minutes=1)
    data["settings"]["until"] = gone.strftime("%Y-%m-%dT%H:%M:%SZ")
    layout.write_json(run.run_json, data)
    monkeypatch.setattr(runner, "_runner_alive", lambda data: True)
    assert overnight_main(["status", *kitchen.where()]) == 0
    text = say(capsys)
    assert f"Its stop time, {runner._hm(data['settings']['until'])}, has passed; it is stopping." in text
    assert "Stops " not in text and "in 0 minutes" not in text


def test_the_runner_starts_no_helper_after_the_stop_time_when_a_step_before_fill_is_slow(kitchen, monkeypatch):
    """A slow step inside one round (here the end-of-helper safety check) must not be followed by a new helper
    started past the stop time: `fill` looks at the stop time again right before each start."""
    until = datetime.now() + timedelta(seconds=25)
    until_utc = until.astimezone(timezone.utc)
    real = runner.Night.check_unsafe

    def slow(self, record, part, worktree):
        real(self, record, part, worktree)
        while datetime.now(timezone.utc) < until_utc + timedelta(seconds=2):
            time.sleep(0.2)

    monkeypatch.setattr(runner.Night, "check_unsafe", slow)
    code = overnight_main(kitchen.argv("--foreground", parts=(CHOICE_MATCH, SIGNIN), until=until.isoformat(timespec="seconds"),
                                       helpers=1, test=False))
    assert code == 0
    stop = layout.parse_utc(kitchen.data()["settings"]["until"])
    late = [r for r in kitchen.records() if layout.parse_utc(r["started_at"]) > stop]
    assert not late, [r["part"]["id"] for r in late]
    assert kitchen.data()["stop_reason"] == "stop-time"
