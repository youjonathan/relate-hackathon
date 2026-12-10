"""Waking an idle Claude Code session, `wake` (docs/hooks.md, "Waking an idle session"): the waiting hook (`python -m
gatekeeper.hooks wait`, run with `asyncRewake`) asks the running gatekeeper every few seconds whether its session has a
record it has not heard, and when it has, writes the facts on stderr, records `Heard` and exits 2. Against a real running
`up` with the fixtures of `test_hooks.py`; the waiter itself is run in this process (its time limit and its look interval
made short by the test), the install entries are read from the files.

Behind its own switch, `wake` (on in the shipped file; a test of the off case asks for `wake_off`)."""

import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import test_overturn_hooks as ot
from gatekeeper import hooks
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN, second
from test_hooks import (CHOICE_MATCH, SESSION, claim, folder_of, heard_versions, hook, sign, started,  # noqa: F401
                        world)

V2 = "version-laptop-v2"


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    kit = tmp_path / "waiter-kit.env"  # the waiter re-reads its mode in the kit file the launcher names; with none it ends
    kit.write_text("RELATE_MODE='tell'\n", encoding="utf-8")
    monkeypatch.setenv(hooks.KIT_ENV, str(kit))
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ATTENDED", raising=False)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "wake")
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "wake")  # (the hooks and `up` the test starts are separate programs)
    monkeypatch.setattr(hooks, "WAKE_POLL", 0.2)
    monkeypatch.setattr(hooks, "WAKE_START_GRACE", 0.5)


def switched_off(world, monkeypatch):
    """The switch off for everything: this process, and the run `up` holds (its run file in the copy folder)."""
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)  # (a test of the off case asks for `wake_off`: the file says off too)
    (world.laptop / "switches-on.json").unlink(missing_ok=True)


def off_src(tmp_path):
    """A copy of the source in `tmp_path / "off-src"` whose switch file has `wake` off, for a test that runs a launcher or a
    hook entry (they set their own PYTHONPATH to one source folder, so the shipped file would be the one read). Its folder."""
    here = Path(hooks.__file__).resolve().parents[1]
    shutil.copytree(here / "gatekeeper", tmp_path / "off-src" / "gatekeeper", ignore=shutil.ignore_patterns("__pycache__"))
    shipped = json.loads((here / "gatekeeper" / "app" / "switches.json").read_text())
    (tmp_path / "off-src" / "gatekeeper" / "app" / "switches.json").write_text(json.dumps({**shipped, "wake": False}))
    return tmp_path / "off-src"


def data(world, event="Stop", session=SESSION, **more):
    return {"session_id": session, "cwd": str(folder_of(world)), "hook_event_name": event, **more}


def wait(world, timeout=1.5, mode="tell", **more):
    if hooks.KIT_ENV in os.environ:
        Path(os.environ[hooks.KIT_ENV]).write_text(f"RELATE_MODE='{mode}'\n", encoding="utf-8")
    return hooks.wait_for(world.laptop, mode, JONATHAN, data(world, **more), timeout=timeout)


def run_main(world, monkeypatch, capsys, timeout=1.5, **more):
    monkeypatch.setattr(hooks, "WAKE_TIMEOUT", timeout)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(data(world, **more))))
    code = hooks.main(["wait", "--copy", str(world.laptop), "--mode", "tell", "--person", JONATHAN])
    return code, capsys.readouterr()


def test_the_waiter_wakes_on_a_new_version_with_the_facts_and_the_next_hook_records_heard(world, ups):
    up, _ = started(world, ups)
    sign(world, up, second())
    text = wait(world)
    assert 'Sentence from Jonathan, word for word: "You paste earlier copies from the keyboard, not from an app."' in text
    assert text.endswith(hooks.WAKE_READ)
    assert "say-back" in text and f"--version {V2}" in text
    assert V2 not in heard_versions(world)  # printed, not yet confirmed: the session may be gone
    assert hook(world, "UserPromptSubmit", extra={"prompt": "go on"})[0] is None  # the next hook confirms, and tells nothing again
    assert V2 in heard_versions(world)


def test_the_waiter_started_before_the_record_wakes_when_it_comes(world, ups):
    up, _ = started(world, ups)
    got = []
    t = threading.Thread(target=lambda: got.append(wait(world, timeout=20)))
    t.start()
    time.sleep(0.8)
    assert not got  # nothing unheard: it waits
    sign(world, up, second())
    t.join(30)
    assert got and "You paste earlier copies from the keyboard" in got[0]


def test_one_wake_per_record(world, ups):
    up, _ = started(world, ups)
    sign(world, up, second())
    assert wait(world) is not None
    assert wait(world, timeout=1.0) is None  # woken, not yet confirmed: not woken again
    assert hook(world, "UserPromptSubmit", extra={"prompt": "go on"})[0] is None  # nor told again at the next step
    assert wait(world, timeout=1.0) is None  # the Heard record and the session state: told once


def test_the_waiter_ends_quietly_at_its_time_limit(world, ups, monkeypatch, capsys):
    started(world, ups)
    code, seen = run_main(world, monkeypatch, capsys, timeout=1.0)
    assert code == 0 and seen.err == "" and seen.out == ""


def test_the_command_exits_2_with_the_facts_on_stderr_and_nothing_else(world, ups, monkeypatch, capsys):
    up, _ = started(world, ups)
    sign(world, up, second())
    code, seen = run_main(world, monkeypatch, capsys)
    assert code == 2 and seen.out == ""
    assert "You paste earlier copies from the keyboard" in seen.err and seen.err.rstrip().endswith(hooks.WAKE_READ)
    assert hooks.WAIT_MARK  # the command line names the waiting hook, not the run hook


def test_nothing_with_the_switch_off(world, ups, monkeypatch, capsys, wake_off):
    up, _ = started(world, ups)
    sign(world, up, second())
    switched_off(world, monkeypatch)
    t0 = time.monotonic()
    assert wait(world, timeout=30) is None and time.monotonic() - t0 < 5  # at once, not at the limit
    assert V2 not in heard_versions(world)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "sayback_ask")
    assert wait(world, timeout=30) is None


def test_record_mode_an_inner_helper_and_a_headless_run_are_not_woken(world, ups, monkeypatch):
    up, _ = started(world, ups)
    sign(world, up, second())
    assert wait(world, mode="record") is None
    assert wait(world, agent_id="inner-1") is None
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ATTENDED", "0")
    assert wait(world) is None
    assert V2 not in heard_versions(world)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ATTENDED")
    assert wait(world, event="PostToolUse") is None  # armed at SessionStart and Stop only


def fake_waiter():
    """A process that is a waiting hook as far as its command line goes."""
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", "-m gatekeeper.hooks wait"])


def test_one_waiter_per_session(world, ups):
    up, _ = started(world, ups)
    sign(world, up, second())
    other = fake_waiter()  # another waiter, alive, holds the place
    try:
        with hooks.State(folder_of(world), SESSION) as st:
            st.data["waiter"] = {"pid": other.pid, "until": time.time() + 600}
        assert wait(world) is None
        assert V2 not in heard_versions(world)
        with hooks.State(folder_of(world), SESSION) as st:
            assert st.data["waiter"]["pid"] == other.pid  # the holder's place is left alone
    finally:
        other.kill()
        other.wait()
    with hooks.State(folder_of(world), SESSION) as st:
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        st.data["waiter"] = {"pid": gone.pid, "until": time.time() + 600}  # a holder that is gone
    assert wait(world) is not None
    with hooks.State(folder_of(world), SESSION) as st:
        assert "waiter" not in st.data  # a waiter gives its place up when it ends
    with hooks.State(folder_of(world), SESSION) as st:
        st.data["waiter"] = {"pid": os.getppid(), "until": time.time() - 5}  # a holder past its time
    sign(world, up, hooks_second_again(world))
    assert wait(world) is not None


def test_a_stale_place_counts_as_free(world, ups):
    up, _ = started(world, ups)
    sign(world, up, second())
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])  # alive, but not a waiting hook
    try:
        with hooks.State(folder_of(world), SESSION) as st:  # the holder's process number now belongs to another command
            st.data["waiter"] = {"pid": other.pid, "until": time.time() + 600}
        assert V2 in wait(world)
        sign(world, up, hooks_second_again(world))
        with hooks.State(folder_of(world), SESSION) as st:  # a real waiting hook, but another program's (its parent differs)
            st.data["waiter"] = {"pid": other.pid, "ppid": os.getppid() + 1, "until": time.time() + 600}
        assert wait(world) is not None
    finally:
        other.kill()
        other.wait()
    assert hooks.holds_place({"pid": 2 ** 22 + 7, "until": time.time() + 600}, os.getppid()) is False  # no such process
    assert hooks.holds_place({"pid": 1, "until": time.time() + 600}, os.getppid()) is False  # init is not a waiter
    assert hooks.holds_place({"pid": os.getpid(), "until": time.time() + 600}, os.getppid()) is False  # our own is not another's


def hooks_second_again(world):
    from test_changes import first
    return first(version="version-laptop-w1", idea="idea-laptop-j1", sentence="Another idea.",
                 adds=[("choice-laptop-c1", "version-laptop-w1", "c1")])


def test_an_overturn_of_its_own_line_wakes_it_and_asks_for_one_line_with_its_command(world, ups, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "wake,decided")  # the command line shows with the `decided` switch on
    up = ot.with_task(world, ups)
    target = ot.decide(world)
    ot.step(world, name="warm.py")
    hook(world, "Stop")  # the turn ends: idle
    oid = ot.overturn(world, up, target)
    text = wait(world)
    assert "Jonathan overturned a choice you logged" in text and f'word for word: "{ot.SHOWN}"' in text
    assert text.endswith(hooks.WAKE_READ)  # the one ending of a woken helper, whatever woke it
    assert f"say-back --copy {world.laptop} --overturn {oid}" in text
    assert wait(world, timeout=1.0) is None


def test_a_session_idle_from_its_start_is_covered_at_session_start(world, ups):
    up = ot.with_task(world, ups)
    sign(world, up, second())
    assert "You paste earlier copies" in wait(world, event="SessionStart")


def test_an_older_gatekeeper_still_wakes_and_its_notes_stay_out_of_the_text(world, ups, monkeypatch, capsys):
    up, _ = started(world, ups)
    sign(world, up, second())
    real = hooks.client.call

    def old_up(copy_dir, request, timeout=2.0):
        if request.get("op") in ("start", "unheard"):
            return {"ok": False, "error": "unknown op 'unheard'"}
        return real(copy_dir, request, timeout=timeout)
    monkeypatch.setattr(hooks.client, "call", old_up)
    code, seen = run_main(world, monkeypatch, capsys)
    assert code == 2 and "You paste earlier copies from the keyboard" in seen.err
    assert "restart `up`" not in seen.err


def test_a_gatekeeper_that_is_down_wakes_nothing_and_ends_quietly(world, monkeypatch, capsys):
    code, seen = run_main(world, monkeypatch, capsys, timeout=0.8)  # no `up` is running
    assert code == 0 and seen.err == ""


# ---- the install entries --------------------------------------------------------------------

def handlers(data_, event):
    return [h for g in data_["hooks"][event] for h in g["hooks"]]


def test_the_local_install_adds_the_waiting_entry_to_stop_and_session_start(world, tmp_path):
    folder = tmp_path / "work"
    folder.mkdir()
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    hooks.install_one(folder, world.laptop, JONATHAN, "tell")
    data_ = json.loads((folder / hooks.SETTINGS).read_text())
    for event in ("SessionStart", "Stop"):
        run, waiter = handlers(data_, event)
        assert "-m gatekeeper.hooks run" in run["command"] and "asyncRewake" not in run
        assert "-m gatekeeper.hooks wait" in waiter["command"]
        assert waiter["asyncRewake"] is True and waiter["timeout"] == hooks.WAKE_TIMEOUT == 21600
        assert "--copy" in waiter["command"] and f"--mode tell" in waiter["command"]
    for event in ("UserPromptSubmit", "PostToolUse", "SessionEnd", "SubagentStop"):
        assert not any("asyncRewake" in h for h in handlers(data_, event))
    assert "Stop" in data_["hooks"] and "matcher" not in data_["hooks"]["Stop"][0]
    assert hooks.status_in(folder, hooks.SETTINGS)["entries"] == 7  # the run entries only: one per moment
    assert hooks.uninstall_one(folder).endswith("removed 9 hook entries")  # and the waiting ones go with them
    assert not (folder / hooks.SETTINGS).read_text().count("gatekeeper.hooks")


def test_the_shared_files_hold_the_same_entries_whatever_the_switch(world):
    groups = dict(hooks.shared_groups(False))
    for event in ("SessionStart", "Stop"):
        run, waiter = groups[event]["hooks"]
        assert run["command"] == hooks.SHARED_CLAUDE_COMMAND and "asyncRewake" not in run
        assert waiter == {"type": "command", "command": f'"$CLAUDE_PROJECT_DIR"/.relate-hook claude-code wait',
                          "timeout": 21600, "asyncRewake": True}
    assert len(groups["Stop"]["hooks"]) == 2 and "matcher" not in groups["Stop"]
    assert not any("asyncRewake" in json.dumps(g) for e, g in hooks.shared_groups(True))  # Codex: none


def test_the_launcher_passes_the_wait_moment_on():
    from gatekeeper.launcher import LAUNCHER
    assert '[ "$moment" = wait ]' in LAUNCHER and "-m gatekeeper.hooks wait" in LAUNCHER
    assert "(run|wait)" in LAUNCHER  # a folder whose local entries run the waiter is served by them


# ---- a headless Codex run: no reach, no Ended (docs/sessions.md, "Headless Codex") -----------

def parent_says(monkeypatch, args):
    monkeypatch.setattr(hooks, "_HEADLESS", None)
    monkeypatch.setattr(hooks.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=args, stderr=""))
    return hooks.codex_headless()


def test_a_codex_process_is_headless_when_the_subcommand_is_exec_e_or_review(monkeypatch):
    assert parent_says(monkeypatch, "/x/bin/codex exec --skip-git-repo-check -s workspace-write do it\n") is True
    assert parent_says(monkeypatch, "/x/bin/codex e do it\n") is True
    assert parent_says(monkeypatch, "/x/bin/codex review --uncommitted\n") is True
    assert parent_says(monkeypatch, "node /x/lib/codex.js exec do it\n") is True
    assert parent_says(monkeypatch, "/x/bin/codex app-server\n") is False
    assert parent_says(monkeypatch, "\n") is False
    monkeypatch.setattr(hooks, "_HEADLESS", None)
    monkeypatch.setattr(hooks.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("no ps")))
    assert hooks.codex_headless() is False  # unreadable: interactive, as before


def test_words_of_a_prompt_are_not_the_subcommand(monkeypatch):
    assert parent_says(monkeypatch, "/x/bin/codex fix the review comments\n") is False
    assert parent_says(monkeypatch, "/x/bin/codex please exec the plan\n") is False
    assert parent_says(monkeypatch, "/x/bin/codex -c check_for_update_on_startup=false --no-daemon\n") is False


def test_an_option_before_the_subcommand_is_passed_over(monkeypatch):
    assert parent_says(monkeypatch, "/x/bin/codex -c check_for_update_on_startup=false e do it\n") is True
    assert parent_says(monkeypatch, "/x/bin/codex -c check_for_update_on_startup=false exec do it\n") is True
    assert parent_says(monkeypatch, "/x/bin/codex --config=a=b --model gpt-5.5 exec do it\n") is True
    assert parent_says(monkeypatch, "/x/bin/codex --yolo exec do it\n") is True
    assert parent_says(monkeypatch, "/x/bin/codex -m gpt-5.5 fix the exec path\n") is False


def test_a_headless_codex_session_has_no_reach_but_records_its_end_like_an_interactive_one(world, ups, monkeypatch):
    from test_codex_hooks import CS, begin, chook, project
    up, _ = begin(world, ups)
    top, sub = project(world)
    for headless, other in ((True, "cdx00009-aaaa-bbbb-cccc-222222222222"), (False, "cdx00008-aaaa-bbbb-cccc-222222222222")):
        monkeypatch.setattr(hooks, "codex_headless", lambda h=headless: h)
        base = {"session_id": other, "cwd": str(sub), "model": "gpt-5.5", "permission_mode": "default"}
        for event in ("SessionStart", "SessionEnd"):
            hooks.run_hook(world.laptop, "tell", JONATHAN, json.dumps({**base, "hook_event_name": event}), "codex")
    from test_hooks import rows
    got = {r["session"]: r["reach"] for r in rows(world, "MATCH (s:Session) RETURN s.session AS session, s.reach AS reach")}
    assert got["cdx00009-aaaa-bbbb-cccc-222222222222"] == ""
    assert got["cdx00008-aaaa-bbbb-cccc-222222222222"] == "codex-thread:cdx00008-aaaa-bbbb-cccc-222222222222"
    ended = {r["session"] for r in rows(world, "MATCH (a:Agent)-[:REGISTERED]->(s:Session) "
                                              "MATCH (a)-[:ENDED]->(:Ended) RETURN s.session AS session")}
    assert ended == {"cdx00008-aaaa-bbbb-cccc-222222222222", "cdx00009-aaaa-bbbb-cccc-222222222222"}


# ---- only an idle session is woken; the waiter ends with its session ---------------------------

def test_a_busy_session_is_never_woken_an_idle_one_is(world, ups):
    up, _ = started(world, ups)
    for event, extra in (("UserPromptSubmit", {"prompt": "go on"}), ("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "ls"}}),
                         ("PostToolUse", {"tool_name": "Read", "tool_input": {"file_path": "x"}})):
        with hooks.State(folder_of(world), SESSION) as st:
            st.data.pop("busy", None)
        hook(world, event, extra=extra)
        with hooks.State(folder_of(world), SESSION) as st:
            assert st.data["busy"] > 0, event  # the hook that is already running marks the session busy
    sign(world, up, second())
    assert wait(world, timeout=1.5) is None  # busy: the record waits
    assert V2 not in heard_versions(world)
    hook(world, "Stop")  # the turn ends: idle
    with hooks.State(folder_of(world), SESSION) as st:
        assert "busy" not in st.data
    assert V2 in wait(world)


def test_a_busy_mark_nobody_renewed_stops_counting(world, ups, monkeypatch):
    up, _ = started(world, ups)
    hook(world, "UserPromptSubmit", extra={"prompt": "go on"})  # then the turn was interrupted: no Stop came
    sign(world, up, second())
    assert wait(world, timeout=1.0) is None
    with hooks.State(folder_of(world), SESSION) as st:
        st.data["busy"] = time.time() - hooks.BUSY_STALE - 1
    assert V2 in wait(world)


def test_the_waiter_never_takes_what_the_session_start_hook_is_telling(world, ups, monkeypatch):
    start_up = ups(world.laptop, world.shared, "laptop", every="30").ready()
    sign(world, start_up, first_version())
    monkeypatch.setattr(hooks, "WAKE_START_GRACE", 30.0)
    # the session start hook has not finished: the waiter looks at nothing (before: it took the version first)
    assert wait(world, timeout=1.5, event="SessionStart") is None
    assert not heard_versions(world)
    # once that hook has told and marked itself done, the waiter is free to look
    out, code, err = hook(world, "SessionStart", extra={"source": "startup"})
    assert code == 0 and "version-laptop-v1" in out["hookSpecificOutput"]["additionalContext"]


def first_version():
    from test_changes import first
    return first()


def test_the_session_start_race_never_gives_the_waiter_the_start_text(world, ups, monkeypatch):
    up = ups(world.laptop, world.shared, "laptop", every="30").ready()
    sign(world, up, first_version())
    monkeypatch.setattr(hooks, "WAKE_START_GRACE", 30.0)
    for trial in range(10):
        session = f"2222222{trial}-aaaa-bbbb-cccc-333333333333"
        sent = json.dumps(data(world, event="SessionStart", session=session, source="startup"))
        got = {}
        waiter = threading.Thread(target=lambda: got.update(w=hooks.wait_for(world.laptop, "tell", JONATHAN, json.loads(sent), timeout=2.0)))
        waiter.start()
        time.sleep(0.05 * (trial % 3))
        told = hooks.run_hook(world.laptop, "tell", JONATHAN, sent)
        waiter.join(30)
        assert told and "version-laptop-v1" in told["hookSpecificOutput"]["additionalContext"], trial
        assert got["w"] is None, (trial, got["w"])
        with hooks.State(folder_of(world), session) as st:
            assert st.data["agents"]["main"]["told"] == ["version-laptop-v1"]  # told once, by the start hook


def test_a_session_start_hook_that_never_runs_is_waited_for_only_a_while(world, ups, monkeypatch):
    up = ups(world.laptop, world.shared, "laptop", every="30").ready()
    sign(world, up, first_version())
    monkeypatch.setattr(hooks, "WAKE_START_GRACE", 0.6)
    assert "version-laptop-v1" in wait(world, timeout=10, event="SessionStart")


def test_a_failed_look_is_not_counted_as_seen(world, ups, monkeypatch):
    up, _ = started(world, ups)
    sign(world, up, second())
    real = hooks.client.call
    seen_ops = []

    def flaky(copy_dir, request, timeout=2.0):
        if request.get("op") == "unheard" and not seen_ops:  # the first look at the version gets no answer
            seen_ops.append(request["op"])
            raise hooks.GatekeeperDown("down")
        return real(copy_dir, request, timeout=timeout)
    monkeypatch.setattr(hooks.client, "call", flaky)
    text = wait(world, timeout=10)
    assert seen_ops == ["unheard"], "the failing look did not happen"
    assert text and "You paste earlier copies from the keyboard" in text  # the same change is looked at again
    hook(world, "UserPromptSubmit", extra={"prompt": "go on"})
    assert V2 in heard_versions(world)


def test_the_session_end_marks_the_state_and_the_waiter_gives_up_its_place(world, ups):
    started(world, ups)
    got = []
    t = threading.Thread(target=lambda: got.append(wait(world, timeout=60)))
    t.start()
    time.sleep(1.0)
    with hooks.State(folder_of(world), SESSION) as st:
        assert st.data["waiter"]["pid"] == os.getpid() and "ended_at" not in st.data
    t0 = time.monotonic()
    hook(world, "SessionEnd")
    with hooks.State(folder_of(world), SESSION) as st:
        assert st.data["ended_at"] > 0
    t.join(30)
    assert got == [None] and time.monotonic() - t0 < 10  # long before its own limit
    with hooks.State(folder_of(world), SESSION) as st:
        assert "waiter" not in st.data
    # a session that is resumed (the same id, a later start) gets a fresh waiter: the old end mark does not end it
    assert wait(world, timeout=1.5, event="SessionStart") is None
    with hooks.State(folder_of(world), SESSION) as st:
        assert "waiter" not in st.data  # it ran its whole time and left


def test_a_waiter_whose_parent_is_gone_or_changed_ends(world, ups, monkeypatch):
    started(world, ups)
    real = os.getppid()
    calls = []

    def ppid():
        calls.append(1)
        return real if len(calls) <= 2 else 1  # the program that started it has gone
    monkeypatch.setattr(hooks.os, "getppid", ppid)
    t0 = time.monotonic()
    assert wait(world, timeout=60) is None and time.monotonic() - t0 < 10
    with hooks.State(folder_of(world), SESSION) as st:
        assert "waiter" not in st.data


def test_the_switch_is_read_at_each_look(world, ups, monkeypatch, wake_off):
    up, _ = started(world, ups)
    got = []
    t = threading.Thread(target=lambda: got.append(wait(world, timeout=60)))
    t.start()
    time.sleep(0.8)
    switched_off(world, monkeypatch)  # switched off while it waits
    t0 = time.monotonic()
    t.join(30)
    assert got == [None] and time.monotonic() - t0 < 10
    sign(world, up, second())
    assert V2 not in heard_versions(world)


def test_in_stop_mode_a_stopped_helper_is_woken_without_being_told_to_write_a_line(world, ups):
    from test_hooks import stopped_helper
    stopped_helper(world, ups, "stop")
    hook(world, "Stop", "stop")
    text = wait(world, mode="stop")
    assert "You paste earlier copies from the keyboard" in text
    assert text.endswith(hooks.WAKE_QUIET) and "say-back" not in text


# ---- an older checkout, argument errors: only the waiter's own decision exits 2 ---------------

def kit_for(tmp_path, source_files):
    """A git clone with the launcher and a kit file that points at a source folder holding `source_files`."""
    from gatekeeper.launcher import LAUNCHER
    clone = tmp_path / "clone"
    clone.mkdir()
    subprocess.run(["git", "init", "-q", str(clone)], check=True)
    (clone / ".relate-hook").write_text(LAUNCHER)
    (clone / ".relate-hook").chmod(0o755)
    src = tmp_path / "src"
    (src / "gatekeeper").mkdir(parents=True)
    for name, text in source_files.items():
        (src / "gatekeeper" / name).write_text(text)
    kit = (f"RELATE_PY='{sys.executable}'\nRELATE_SRC='{src}'\nRELATE_PROGRAM=''\nRELATE_COPY='{tmp_path / 'copy'}'\n"
           "RELATE_MODE='tell'\nRELATE_PERSON='Jonathan'\n")
    (clone / ".git" / "relate-kit.env").write_text(kit)
    return clone


OLD_HOOKS = """import argparse, sys
p = argparse.ArgumentParser()
sub = p.add_subparsers(dest="cmd", required=True)
sub.add_parser("run")
p.parse_args()
"""


def test_the_launcher_pointed_at_a_kit_without_wait_exits_0_never_2(tmp_path):
    clone = kit_for(tmp_path, {"__init__.py": "", "hooks.py": OLD_HOOKS})
    bare = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "wait"], capture_output=True, text=True, cwd=tmp_path,
                          env={**os.environ, "PYTHONPATH": str(tmp_path / "src")})
    assert bare.returncode == 2  # what argparse of an older checkout does with it: Claude Code would read it as "wake"
    done = subprocess.run([str(clone / ".relate-hook"), "claude-code", "wait"], input=json.dumps(
        {"session_id": SESSION, "hook_event_name": "Stop", "cwd": str(clone)}), capture_output=True, text=True, cwd=clone)
    assert done.returncode == 0 and done.stdout == ""


def test_the_launcher_runs_the_waiter_of_a_kit_that_has_wait(tmp_path):
    src = str(Path(hooks.__file__).resolve().parents[1])
    clone = kit_for(tmp_path, {"__init__.py": ""})
    off_src(tmp_path)
    kit = (clone / ".git" / "relate-kit.env")
    kit.write_text(kit.read_text().replace(f"RELATE_SRC='{tmp_path / 'src'}'", f"RELATE_SRC='{tmp_path / 'off-src'}'"))
    done = subprocess.run([str(clone / ".relate-hook"), "claude-code", "wait"], input=json.dumps(
        {"session_id": SESSION, "hook_event_name": "Stop", "cwd": str(clone)}), capture_output=True, text=True, cwd=clone, timeout=60,
        env={k: v for k, v in os.environ.items() if k != "RELATE_SWITCHES_ON"})
    assert done.returncode == 0  # the `wake` switch is off: it ends at once, quietly
    assert done.stderr == ""


@pytest.mark.parametrize("line", [["wait"], ["wait", "--mode", "nonsense", "--copy", "x"], ["wait", "--bogus"],
                                  ["wait", "--copy", "x", "--mode", "tell", "--program", "codex"]])
def test_the_waiters_own_argument_errors_exit_0(line, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO("{}"))
    assert hooks.main(line) == 0
    assert capsys.readouterr().out == ""


def test_any_unexpected_error_of_the_waiter_exits_0(monkeypatch, capsys):
    monkeypatch.setattr(hooks, "wait_for", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"session_id": "x", "hook_event_name": "Stop"})))
    assert hooks.main(["wait", "--copy", "c", "--mode", "tell"]) == 0
