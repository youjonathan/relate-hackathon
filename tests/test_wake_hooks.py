"""Waking an idle Claude Code session, `wake` (docs/hooks.md, "Waking an idle session"): the waiting hook (`python -m
gatekeeper.hooks wait`, run with `asyncRewake`) asks the running gatekeeper every few seconds whether its session has a
record it has not heard, and when it has, writes the facts on stderr, records `Heard` and exits 2. Against a real running
`up` with the fixtures of `test_hooks.py`; the waiter itself is run in this process (its time limit and its look interval
made short by the test), the install entries are read from the files.

Behind its own switch, off by default (`RELATE_SWITCHES_ON=wake`)."""

import io
import json
import os
import subprocess
import sys
import threading
import time

import pytest

import test_overturn_hooks as ot
from gatekeeper import hooks
from test_always_on import ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import MAYA, second
from test_hooks import (CHOICE_MATCH, SESSION, claim, folder_of, heard_versions, hook, sign, started,  # noqa: F401
                        world)

V2 = "version-laptop-v2"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ATTENDED", raising=False)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "wake")
    monkeypatch.setattr(hooks, "WAKE_POLL", 0.2)


def data(world, event="Stop", session=SESSION, **more):
    return {"session_id": session, "cwd": str(folder_of(world)), "hook_event_name": event, **more}


def wait(world, timeout=1.5, mode="tell", **more):
    return hooks.wait_for(world.laptop, mode, MAYA, data(world, **more), timeout=timeout)


def run_main(world, monkeypatch, capsys, timeout=1.5, **more):
    monkeypatch.setattr(hooks, "WAKE_TIMEOUT", timeout)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(data(world, **more))))
    code = hooks.main(["wait", "--copy", str(world.laptop), "--mode", "tell", "--person", MAYA])
    return code, capsys.readouterr()


def test_the_waiter_wakes_on_a_new_version_with_the_facts_and_records_heard(world, ups):
    up, _ = started(world, ups)
    sign(world, up, second())
    text = wait(world)
    assert 'Sentence from Maya, word for word: "Volunteers sign up by text message, not in an app."' in text
    assert text.endswith(hooks.WAKE_READ)
    assert "say-back" in text and f"--version {V2}" in text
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
    assert got and "Volunteers sign up by text message" in got[0]


def test_one_wake_per_record(world, ups):
    up, _ = started(world, ups)
    sign(world, up, second())
    assert wait(world) is not None
    assert wait(world, timeout=1.0) is None  # the Heard record and the session state: told once
    assert hook(world, "UserPromptSubmit", extra={"prompt": "go on"})[0] is None  # nor again at the next step


def test_the_waiter_ends_quietly_at_its_time_limit(world, ups, monkeypatch, capsys):
    started(world, ups)
    code, seen = run_main(world, monkeypatch, capsys, timeout=1.0)
    assert code == 0 and seen.err == "" and seen.out == ""


def test_the_command_exits_2_with_the_facts_on_stderr_and_nothing_else(world, ups, monkeypatch, capsys):
    up, _ = started(world, ups)
    sign(world, up, second())
    code, seen = run_main(world, monkeypatch, capsys)
    assert code == 2 and seen.out == ""
    assert "Volunteers sign up by text message" in seen.err and seen.err.rstrip().endswith(hooks.WAKE_READ)
    assert hooks.WAIT_MARK  # the command line names the waiting hook, not the run hook


def test_nothing_with_the_switch_off(world, ups, monkeypatch, capsys):
    up, _ = started(world, ups)
    sign(world, up, second())
    monkeypatch.delenv("RELATE_SWITCHES_ON")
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


def test_one_waiter_per_session(world, ups):
    up, _ = started(world, ups)
    sign(world, up, second())
    with hooks.State(folder_of(world), SESSION) as st:  # another waiter, alive (this test's parent), holds the place
        st.data["waiter"] = {"pid": os.getppid(), "until": time.time() + 600}
    assert wait(world) is None
    assert V2 not in heard_versions(world)
    with hooks.State(folder_of(world), SESSION) as st:
        assert st.data["waiter"]["pid"] == os.getppid()  # the holder's place is left alone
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


def hooks_second_again(world):
    from test_changes import first
    return first(version="version-laptop-w1", idea="idea-laptop-j1", sentence="Another idea.",
                 adds=[("choice-laptop-c1", "version-laptop-w1", "c1")])


def test_an_overturn_of_its_own_line_wakes_it_and_asks_nothing_more(world, ups):
    up = ot.with_task(world, ups)
    target = ot.decide(world)
    ot.step(world, name="warm.py")
    ot.overturn(world, up, target)
    text = wait(world)
    assert "Maya overturned a choice you logged" in text and f'word for word: "{ot.WORDS}"' in text
    assert text.endswith(hooks.WAKE_QUIET)
    assert wait(world, timeout=1.0) is None


def test_a_session_idle_from_its_start_is_covered_at_session_start(world, ups):
    up = ot.with_task(world, ups)
    sign(world, up, second())
    assert "Volunteers sign up" in wait(world, event="SessionStart")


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
    assert code == 2 and "Volunteers sign up by text message" in seen.err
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
    hooks.install_one(folder, world.laptop, MAYA, "tell")
    data_ = json.loads((folder / hooks.SETTINGS).read_text())
    for event in ("SessionStart", "Stop"):
        run, waiter = handlers(data_, event)
        assert "-m gatekeeper.hooks run" in run["command"] and "asyncRewake" not in run
        assert "-m gatekeeper.hooks wait" in waiter["command"]
        assert waiter["asyncRewake"] is True and waiter["timeout"] == hooks.WAKE_TIMEOUT == 21600
        assert "--copy" in waiter["command"] and f"--mode tell" in waiter["command"]
    for event in ("UserPromptSubmit", "PostToolUse", "SessionEnd"):
        assert not any("asyncRewake" in h for h in handlers(data_, event))
    assert "Stop" in data_["hooks"] and "matcher" not in data_["hooks"]["Stop"][0]
    assert hooks.status_in(folder, hooks.SETTINGS)["entries"] == 6  # the run entries only: one per moment
    assert hooks.uninstall_one(folder).endswith("removed 8 hook entries")  # and the waiting ones go with them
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

def test_a_codex_process_is_headless_when_its_command_line_has_the_exec_subcommand(monkeypatch):
    def parent(args):
        monkeypatch.setattr(hooks, "_HEADLESS", None)
        monkeypatch.setattr(hooks.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=args, stderr=""))
        return hooks.codex_headless()
    assert parent("/x/bin/codex exec --skip-git-repo-check -s workspace-write do it\n") is True
    assert parent("/x/bin/codex -c check_for_update_on_startup=false e do it\n") is True
    assert parent("/x/bin/codex review --uncommitted\n") is True
    assert parent("/x/bin/codex -c check_for_update_on_startup=false --no-daemon\n") is False
    assert parent("/x/bin/codex app-server\n") is False
    assert parent("\n") is False
    monkeypatch.setattr(hooks, "_HEADLESS", None)
    monkeypatch.setattr(hooks.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("no ps")))
    assert hooks.codex_headless() is False  # unreadable: interactive, as before


def test_a_headless_codex_session_has_no_reach_and_records_no_end_an_interactive_one_has_both(world, ups, monkeypatch):
    from test_codex_hooks import CS, begin, chook, project
    up, _ = begin(world, ups)
    top, sub = project(world)
    for headless, other in ((True, "cdx00009-aaaa-bbbb-cccc-222222222222"), (False, "cdx00008-aaaa-bbbb-cccc-222222222222")):
        monkeypatch.setattr(hooks, "codex_headless", lambda h=headless: h)
        base = {"session_id": other, "cwd": str(sub), "model": "gpt-5.5", "permission_mode": "default"}
        for event in ("SessionStart", "SessionEnd"):
            hooks.run_hook(world.laptop, "tell", MAYA, json.dumps({**base, "hook_event_name": event}), "codex")
    from test_hooks import rows
    got = {r["session"]: r["reach"] for r in rows(world, "MATCH (s:Session) RETURN s.session AS session, s.reach AS reach")}
    assert got["cdx00009-aaaa-bbbb-cccc-222222222222"] == ""
    assert got["cdx00008-aaaa-bbbb-cccc-222222222222"] == "codex-thread:cdx00008-aaaa-bbbb-cccc-222222222222"
    ended = {r["session"] for r in rows(world, "MATCH (:Agent)-[:REGISTERED]->(s:Session) MATCH (a:Agent)-[:REGISTERED]->(s) "
                                              "MATCH (a)-[:ENDED]->(:Ended) RETURN s.session AS session")}
    assert ended == {"cdx00008-aaaa-bbbb-cccc-222222222222"}
