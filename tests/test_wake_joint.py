"""The joint review's fixes of the wake (docs/hooks.md, "Waking an idle session"; docs/always-on.md, "The wake"), behind
the switch `wake`: one ending and one command for an overturn-only wake, a wake that is told only once the session shows
it got it, the local waiting entry's guard, the mode the waiter re-reads, the Codex wake's reads and its aging of a
mid-turn moment, and the switch off changing nothing. Against a real running `up` with the fixtures of `test_hooks.py`."""

import json
import os
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import test_overturn_hooks as ot
import test_wake_hooks as tw
from gatekeeper import codexwake, hooks
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN, second
from test_hooks import SESSION, context, folder_of, heard_versions, hook, rows, sign, started, world  # noqa: F401
from test_wake_hooks import V2, data, run_main, switched_off, wait

LATER = "Kept the laptop link by keyboard and added the saver link as well"


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    kit = tmp_path / "waiter-kit.env"  # the waiter re-reads its mode in the kit file the launcher names; with none it ends
    kit.write_text("RELATE_MODE='tell'\n", encoding="utf-8")
    monkeypatch.setenv(hooks.KIT_ENV, str(kit))
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ATTENDED", raising=False)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "wake")
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "wake")
    monkeypatch.setattr(hooks, "WAKE_POLL", 0.2)
    monkeypatch.setattr(hooks, "WAKE_START_GRACE", 0.5)


def state_of(world, session=SESSION):
    with hooks.State(folder_of(world), session) as st:
        return json.loads(json.dumps(st.data))


# ---- fix 1: one ending, and a command to record the line, for an overturn-only wake ---------------

@pytest.mark.parametrize("kind", ["decided", "saidback"])
def test_an_overturn_only_wake_asks_for_one_line_and_the_command_records_it(world, ups, kind, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "wake,decided")  # the command line shows with the `decided` switch on
    up = ot.with_task(world, ups)
    target = ot.decide(world) if kind == "decided" else ot.say_back(world)
    ot.step(world, name="warm.py")
    hook(world, "Stop")
    oid = ot.overturn(world, up, target)
    text = wait(world)
    assert text.endswith(hooks.WAKE_READ), text[-200:]
    command = f"say-back --copy {world.laptop} --overturn {oid} --session {SESSION} \"one line\""
    assert command in text
    done = hooks.say_back(world.laptop, None, LATER, folder_of(world), SESSION, overturn=oid)
    assert done == [f'Recorded for {oid}: "{LATER}" (3 of 3 steps accepted)']
    got = rows(world, "MATCH (a:Agent)-[:SAID]->(s:SaidBack)-[:OF]->(o:Overturn {id: $o}) RETURN s.line AS line", o=oid)
    assert [r["line"] for r in got] == [LATER]
    assert rows(world, "MATCH (:Heard)-[:OF]->(o:Overturn) RETURN count(o) AS n")[0]["n"] == 0  # an overturn gets no Heard
    with pytest.raises(hooks.HooksError, match="already recorded"):
        hooks.say_back(world.laptop, None, "again", folder_of(world), SESSION, overturn=oid)
    assert not any(oid in v for v in heard_versions(world))
    up.stop()


def test_a_line_about_an_overturn_that_is_not_of_this_helpers_line_is_refused(world, ups):
    up = ot.with_task(world, ups)
    with pytest.raises(hooks.HooksError, match="not an overturn of a line this helper wrote"):
        hooks.say_back(world.laptop, None, LATER, folder_of(world), SESSION, overturn="overturn-laptop-nope")
    assert rows(world, "MATCH (s:SaidBack) RETURN count(s) AS n")[0]["n"] == 0
    up.stop()


def test_the_command_takes_a_version_or_an_overturn_never_both_or_none(world, capsys):
    for line in (["say-back", "--copy", str(world.laptop), "x"],
                 ["say-back", "--copy", str(world.laptop), "--version", "a", "--overturn", "b", "x"]):
        with pytest.raises(SystemExit):
            hooks.main(line)
    capsys.readouterr()


def test_the_pair_is_in_the_kinds_and_the_slip_and_not_a_signed_pair():
    from gatekeeper.kinds import load
    kinds = load(Path(hooks.__file__).resolve().parents[2] / "kinds" / "team.toml")
    assert ("SaidBack", "Overturn") in kinds.links["OF"] and ("SaidBack", "Version") in kinds.links["OF"]
    assert ("OF", "SaidBack", "Overturn") not in kinds.signed_links
    assert "link SaidBack OF Overturn" in hooks.SLIP_LINES and "link SaidBack OF Version" in hooks.SLIP_LINES
    assert hooks.kinds_allow_say_back_overturn(kinds)


def test_the_decided_read_shows_what_the_helper_said_back_about_an_overturn(world, ups):
    from gatekeeper.pagedata import PageData
    up = ot.with_task(world, ups)
    target = ot.decide(world)
    oid = ot.overturn(world, up, target)
    hooks.say_back(world.laptop, None, LATER, folder_of(world), SESSION, overturn=oid)
    up.stop()
    with PageData(world.laptop) as pd:
        shown = pd._read(pd._overturned)
    assert shown[target]["said_back"] == LATER and shown[target]["id"] == oid


# ---- fix 2: a wake told to a session that has closed is not recorded as heard ----------------------

class ClosedPipe:
    def write(self, text):
        raise BrokenPipeError("claude code has closed")

    def flush(self):
        raise BrokenPipeError("claude code has closed")


def test_a_waiter_that_prints_into_a_closed_pipe_leaves_the_record_unheard_and_the_next_start_tells_it(world, ups, monkeypatch):
    up, _ = started(world, ups)
    sign(world, up, second())
    monkeypatch.setattr(hooks, "WAKE_TIMEOUT", 1.5)
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO(json.dumps(data(world))))
    monkeypatch.setattr(sys, "stderr", ClosedPipe())
    assert hooks.main(["wait", "--copy", str(world.laptop), "--mode", "tell", "--person", JONATHAN]) == 0
    monkeypatch.undo()
    assert V2 not in heard_versions(world)  # nobody got it: not heard
    assert state_of(world)["agents"]["main"]["woken"] == [V2] and V2 not in state_of(world)["agents"]["main"]["told"]
    out, code, err = hook(world, "SessionStart", extra={"source": "resume"})  # the session is resumed: told again
    assert code == 0 and "You paste earlier copies from the keyboard" in context(out), err
    assert V2 in heard_versions(world) and state_of(world)["agents"]["main"]["woken"] == []


def test_the_next_hook_that_is_not_a_session_start_confirms_the_wake(world, ups):
    up, _ = started(world, ups)
    sign(world, up, second())
    assert V2 in wait(world)
    assert hook(world, "SessionEnd")[1] == 0  # the close may be the very reason the text went nowhere: no confirmation
    assert V2 not in heard_versions(world)
    out, _, _ = hook(world, "SessionStart", extra={"source": "resume"})
    assert V2 in context(out) and V2 in heard_versions(world)  # a resume is told again, and now it is heard
    sign(world, up, tw.hooks_second_again(world))
    assert "version-laptop-w1" in wait(world)
    assert "version-laptop-w1" not in heard_versions(world)
    assert hook(world, "PreToolUse", extra={"tool_name": "Read", "tool_input": {"file_path": "x"}})[1] == 0
    assert "version-laptop-w1" in heard_versions(world)
    assert state_of(world)["agents"]["main"]["woken"] == []


def test_an_overturn_woken_and_not_confirmed_is_told_again_at_a_session_start(world, ups):
    up = ot.with_task(world, ups)
    target = ot.decide(world)
    ot.step(world, name="warm.py")
    hook(world, "Stop")
    ot.overturn(world, up, target)
    assert "overturned" in wait(world)
    assert "overturned" in context(hook(world, "SessionStart", extra={"source": "resume"})[0])
    assert state_of(world)["agents"]["main"]["woken_overturns"] == []
    assert wait(world, timeout=1.0) is None


# ---- already-built news is never a reason to wake ---------------------------------------------------

def test_already_built_news_never_wakes_the_claude_waiter_and_is_told_at_the_next_step(world, ups, monkeypatch):
    from gatekeeper import alreadybuilt
    up, _ = started(world, ups)
    calls = []
    monkeypatch.setattr(alreadybuilt, "hear", lambda run, view, used, limit, stopped=False: calls.append(run.event) or "BUILT NEWS")
    assert wait(world, timeout=1.5) is None  # nothing but built news: no wake, and the news is not asked for or marked told
    assert calls == []
    sign(world, up, second())
    text = wait(world)
    assert V2 in text and "BUILT NEWS" not in text and calls == []  # a wake for a version does not carry it either
    sent = json.dumps(data(world, event="UserPromptSubmit", prompt="go on"))
    told = hooks.run_hook(world.laptop, "tell", JONATHAN, sent)
    assert told["hookSpecificOutput"]["additionalContext"] == "BUILT NEWS" and calls == ["UserPromptSubmit"]


def test_already_built_news_is_not_in_a_woken_codex_prompt_either(world, ups, monkeypatch):
    from gatekeeper import alreadybuilt
    from test_codex_hooks import CS, begin, project
    up, _ = begin(world, ups)
    top, sub = project(world)
    calls = []
    monkeypatch.setattr(alreadybuilt, "hear", lambda run, view, used, limit, stopped=False: calls.append(run.event) or "BUILT NEWS")

    def prompt(text):
        return hooks.run_hook(world.laptop, "tell", JONATHAN, json.dumps(
            {"session_id": CS, "cwd": str(sub), "hook_event_name": "UserPromptSubmit", "prompt": text, "turn_id": "t-1",
             "model": "gpt-5.5", "permission_mode": "default"}), "codex")
    got = prompt(codexwake.TEXT)
    assert calls == [] and "BUILT NEWS" not in json.dumps(got)
    assert prompt("go on")["hookSpecificOutput"]["additionalContext"] == "BUILT NEWS" and calls == ["UserPromptSubmit"]
    up.stop()


# ---- fix 3: the local entry never wakes with an older checkout's argument error ----------------------

def waiter_entry(folder, event="Stop"):
    data_ = json.loads((folder / hooks.SETTINGS).read_text())
    return next(h for g in data_["hooks"][event] for h in g["hooks"] if hooks.is_wait(h))


def test_the_local_waiting_entry_of_a_checkout_without_wait_exits_0_never_2(world, tmp_path):  # the last step needs `wake` off: it runs a copy of the source whose file has it off
    folder = tmp_path / "work"
    folder.mkdir()
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    hooks.install_one(folder, world.laptop, JONATHAN, "tell")
    command = waiter_entry(folder)["command"]
    old = tmp_path / "old" / "gatekeeper"
    old.mkdir(parents=True)
    (old / "__init__.py").write_text("")
    (old / "hooks.py").write_text(tw.OLD_HOOKS)
    here = str(Path(hooks.__file__).resolve().parents[1])
    older = command.replace(f"PYTHONPATH={shlex.quote(here)}", f"PYTHONPATH={shlex.quote(str(old.parent))}")
    assert older != command
    send = json.dumps({"session_id": SESSION, "hook_event_name": "Stop", "cwd": str(folder)})
    bare = subprocess.run(["sh", "-c", older.split("; exec ", 1)[1].replace("env ", "", 1)], input=send, capture_output=True,
                          text=True, cwd=folder)
    assert bare.returncode == 2  # without the guard: argparse's own code, which Claude Code reads as a wake
    done = subprocess.run(["sh", "-c", older], input=send, capture_output=True, text=True, cwd=folder)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    off = str(tw.off_src(tmp_path))
    mine = subprocess.run(["sh", "-c", command.replace(f"PYTHONPATH={shlex.quote(here)}", f"PYTHONPATH={shlex.quote(off)}")], input=send, capture_output=True, text=True, cwd=folder, timeout=60,
                          env={k: v for k, v in os.environ.items() if k != "RELATE_SWITCHES_ON"})
    assert (mine.returncode, mine.stdout, mine.stderr) == (0, "", "")  # a checkout that has wait runs it: the switch is off, so it ends at once


def test_install_replaces_an_unguarded_waiting_entry_and_uninstall_removes_the_guarded_one(world, tmp_path):
    folder = tmp_path / "work"
    folder.mkdir()
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    hooks.install_one(folder, world.laptop, JONATHAN, "tell")
    path = folder / hooks.SETTINGS
    text = path.read_text()
    guarded = waiter_entry(folder)["command"]
    unguarded = guarded.split("; exec env ", 1)[1].replace("-m gatekeeper.hooks wait", "-m gatekeeper.hooks wait", 1)
    assert guarded != unguarded and "--help" in guarded
    path.write_text(text.replace(json.dumps(guarded)[1:-1], json.dumps(unguarded)[1:-1]))
    assert "--help" not in path.read_text()
    hooks.install_one(folder, world.laptop, JONATHAN, "tell")  # install recognises the old entry and replaces it
    again = json.loads(path.read_text())
    waits = [h for e in again["hooks"].values() for g in e for h in g["hooks"] if hooks.is_wait(h)]
    assert len(waits) == 2 and all("--help" in h["command"] for h in waits)
    assert hooks.uninstall_one(folder).endswith("removed 9 hook entries")
    assert "gatekeeper.hooks" not in path.read_text()


# ---- fix 4: a mode changed in the kit file ends a running waiter -------------------------------------

def test_a_running_waiter_ends_when_the_kit_file_names_another_mode(world, ups, monkeypatch, tmp_path):
    started(world, ups)
    kit = tmp_path / "relate-kit.env"
    kit.write_text("RELATE_MODE='tell'\nRELATE_PERSON='Jonathan'\n")
    monkeypatch.setenv(hooks.KIT_ENV, str(kit))
    got = []
    t = threading.Thread(target=lambda: got.append(wait(world, timeout=60)))
    t.start()
    time.sleep(1.0)
    assert t.is_alive()  # the same mode: it stays
    kit.write_text("RELATE_MODE='record'\nRELATE_PERSON='Jonathan'\n")
    t0 = time.monotonic()
    t.join(30)
    assert got == [None] and time.monotonic() - t0 < 10
    assert "waiter" not in state_of(world)


def test_a_running_waiter_ends_when_the_local_entry_is_installed_in_another_mode(world, ups, monkeypatch):
    monkeypatch.delenv(hooks.KIT_ENV)  # no kit file: the folder's own waiting entry is the one in force
    started(world, ups)
    hooks.install_one(folder_of(world), world.laptop, JONATHAN, "tell")
    got = []
    t = threading.Thread(target=lambda: got.append(wait(world, timeout=60)))
    t.start()
    time.sleep(1.0)
    assert t.is_alive()
    hooks.install_one(folder_of(world), world.laptop, JONATHAN, "stop")
    t0 = time.monotonic()
    t.join(30)
    assert got == [None] and time.monotonic() - t0 < 10


def test_the_launcher_names_its_kit_file_to_the_waiter():
    from gatekeeper.launcher import LAUNCHER
    assert "RELATE_KIT_FILE=$kit" in LAUNCHER and hooks.KIT_ENV == "RELATE_KIT_FILE"


# ---- fix 8: with the switch off, `main`'s behaviour --------------------------------------------------

STATE_KEYS = ("mode", "busy", "start_done", "ended_at", "moment", "waiter", "wake_hooks")  # a Claude Code session writes none of these
CODEX_STATE_KEYS = tuple(k for k in STATE_KEYS if k != "mode")  # (a Codex session's `mode` is written with the switch off too)
AGENT_KEYS = ("woken", "woken_overturns")


def test_with_the_switch_off_no_wake_key_is_written_and_the_waiter_ends_at_once(world, ups, monkeypatch, capsys, wake_off):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    monkeypatch.delitem(ENV, "RELATE_SWITCHES_ON")
    up, _ = started(world, ups)
    for event, extra in (("UserPromptSubmit", {"prompt": "go on"}), ("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "ls"}}),
                         ("PostToolUse", {"tool_name": "Read", "tool_input": {"file_path": "x"}}), ("Stop", {}),
                         ("SessionStart", {"source": "resume"}), ("SessionEnd", {})):
        assert hook(world, event, extra=extra)[1] == 0
    st = state_of(world)
    assert not [k for k in STATE_KEYS if k in st], st.keys()
    assert not [k for k in AGENT_KEYS if k in st["agents"]["main"]]
    sign(world, up, second())
    t0 = time.monotonic()
    code, seen = run_main(world, monkeypatch, capsys, timeout=30)
    assert (code, seen.out, seen.err) == (0, "", "") and time.monotonic() - t0 < 5
    assert V2 not in heard_versions(world) and "waiter" not in state_of(world)
    hook(world, "UserPromptSubmit", extra={"prompt": "go on"})  # the other moments tell it as before
    assert V2 in heard_versions(world)


def test_with_the_switch_off_a_codex_session_writes_mode_but_no_moment(world, ups, monkeypatch, wake_off):
    from test_codex_hooks import CS, begin, chook, project
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    monkeypatch.delitem(ENV, "RELATE_SWITCHES_ON")
    up, _ = begin(world, ups)
    for event, extra in (("UserPromptSubmit", {"prompt": "go on"}), ("Stop", {"stop_hook_active": False, "last_assistant_message": "x"})):
        assert chook(world, event, extra=extra)[1] == 0
    path = project(world)[0] / hooks.CODEX_STATE_DIR / f"{hooks.sha16(CS)}.json"
    st = json.loads(path.read_text())
    assert not [k for k in CODEX_STATE_KEYS if k in st], st.keys()
    assert st["mode"] == "tell"  # kept so a wake turned on later skips a `record` session
    up.stop()


def test_with_the_switch_on_the_moments_are_written(world, ups):
    started(world, ups)
    hook(world, "UserPromptSubmit", extra={"prompt": "go on"})
    assert state_of(world)["busy"] > 0
    hook(world, "Stop")
    st = state_of(world)
    assert "busy" not in st and st["start_done"] > 0


# ---- fixes 5, 6, 7 and 10: the Codex wake -------------------------------------------------------------

def test_a_state_file_of_nested_brackets_is_not_a_state_file_and_stops_nothing(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("[" * 400_000)
    assert path.stat().st_size > 399_000
    assert codexwake.read_json_file(path) is None  # (it raised RecursionError)
    (tmp_path / "ok.json").write_text('{"a": 1}')
    assert codexwake.read_json_file(tmp_path / "ok.json") == {"a": 1}


def test_one_sessions_error_skips_that_session_only(tmp_path):
    waker = codexwake.Waker(tmp_path)
    seen = []

    def session(c, read, kinds, copy_name, stop):
        if c["session"] == "a":
            raise RuntimeError("broken state")
        seen.append(c["session"])
    waker._session = session
    waker.run(lambda fn: [{"session": "a"}, {"session": "b"}, {"session": "c"}], None, "laptop")
    assert seen == ["b", "c"] and "broken state" in waker.last_error


def test_the_woken_message_carries_the_rule_by_itself():
    text = codexwake.TEXT.lower()
    assert "arrived from your team" in text and "one line" in text and "then stop" in text
    assert "do not start new work" in text and "adds nothing, stop" in text and len(codexwake.TEXT) < 300


def moment_state(event, age):
    return {"mode": "tell", "moment": {"event": event, "at": time.time() - age}}


def candidate():
    return {"agent": "agent-a", "versions": ["version-laptop-v2"], "overturns": []}


def test_a_mid_turn_moment_nobody_renewed_for_busy_stale_counts_as_idle(tmp_path):
    waker = codexwake.Waker(tmp_path)
    how, new = waker._look(candidate(), moment_state("PostToolUse", 5))
    assert how == "defer" and new  # fresh: it hears at its next step, and the 2-second look goes on
    how, new = waker._look(candidate(), moment_state("PostToolUse", hooks.BUSY_STALE + 1))
    assert how == "ready" and new  # a crashed or interrupted turn
    assert waker._look(candidate(), moment_state("Stop", 5))[0] == "ready"
    assert waker._look(candidate(), moment_state("StopContinues", hooks.BUSY_STALE - 5))[0] == "defer"


def test_only_a_fresh_mid_turn_session_keeps_the_two_second_poll(tmp_path, monkeypatch):
    waker = codexwake.Waker(tmp_path)
    monkeypatch.setattr(codexwake, "session_state", lambda folder, session: moment_state("PreToolUse", hooks.BUSY_STALE + 5))
    monkeypatch.setattr(codexwake.shutil, "which", lambda name: None)  # (no `codex`: the record stays pending, as it should)
    c = {**candidate(), "folder": str(tmp_path), "session": "s1", "thread": "t1"}
    waker.run(lambda fn: [c], None, "laptop")
    assert waker.deferred is True and "codex was not found" in waker.last_error  # it got as far as queueing: idle
    waker2 = codexwake.Waker(tmp_path)
    monkeypatch.setattr(codexwake, "session_state", lambda folder, session: moment_state("PreToolUse", 3))
    waker2.run(lambda fn: [c], None, "laptop")
    assert waker2.deferred is True and waker2.last_error is None  # fresh: waits for its next step, polling


def test_the_stale_kinds_fix_the_wake_reads_the_kinds_in_force_not_the_ones_up_started_with(world, monkeypatch):
    import dataclasses
    from gatekeeper.always_on import AlwaysOn
    from gatekeeper.gatekeeper import Gatekeeper
    gk = Gatekeeper.open(world.laptop, lock_attempts=2)
    try:
        ao = AlwaysOn(gk, world.shared, "laptop-helper", 30.0)
        old = gk.copy.kinds
        newer = object()
        gk.copy = dataclasses.replace(gk.copy, kinds=newer)  # a kinds upgrade made while `up` runs replaces the copy
        got = []
        done = threading.Event()

        def run(self, read, kinds, copy_name, stop):
            got.append(kinds)
            done.set()
        monkeypatch.setattr(codexwake.Waker, "run", run)
        t = threading.Thread(target=ao._wake_loop)
        t.start()
        ao.wake_now.set()
        assert done.wait(30)
        ao.stop_event.set()
        ao.wake_now.set()
        t.join(30)
        assert got[0] is newer and got[0] is not old
    finally:
        gk.close()


# ---- round 4: the switches off change nothing, one reader, hooks that outlive nothing ---------------------

MAIN_EVENTS = {"SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "SessionEnd", "SubagentStop"}  # what is installed for Claude Code with every switch off (main's, and the end)


def installed_events(path) -> dict:
    """{event: [handler commands that are waiting entries?]} of one settings file: the events and how many waiting entries each holds."""
    found = json.loads(Path(path).read_text())["hooks"]
    return {e: sum(1 for g in groups for h in g["hooks"] if hooks.is_wait(h) or h["command"].endswith(" wait")) for e, groups in found.items()}


def test_with_the_switches_off_the_installed_events_are_main_s_and_switch_on_adds_stop_and_the_end(world, monkeypatch, tmp_path, wake_off):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    folder = tmp_path / "work"
    folder.mkdir()
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    hooks.install_one(folder, world.laptop, JONATHAN, "tell")
    assert installed_events(folder / hooks.SETTINGS) == {e: 0 for e in MAIN_EVENTS}  # no `Stop`, no waiting entry; the end is there
    assert hooks.uninstall_one(folder).endswith("removed 6 hook entries")
    assert [e for e, _ in hooks.shared_groups(False)] == list(e for e in hooks.EVENTS if e in MAIN_EVENTS)
    assert all(len(g["hooks"]) == 1 for _, g in hooks.shared_groups(False))
    assert "Stop" in [e for e, _ in hooks.shared_groups(True)] and "SessionEnd" in [e for e, _ in hooks.shared_groups(True)]  # Codex: `Stop` and the end
    monkeypatch.setenv("RELATE_SWITCHES_ON", "wake")
    hooks.install_one(folder, world.laptop, JONATHAN, "tell")
    assert installed_events(folder / hooks.SETTINGS) == {"SessionStart": 1, "UserPromptSubmit": 0, "PreToolUse": 0, "PostToolUse": 0,
                                                         "Stop": 1, "SessionEnd": 0, "SubagentStop": 0}


def test_the_sayback_ask_alone_adds_a_stop_entry_and_no_waiter(world, monkeypatch, tmp_path, wake_off):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "sayback_ask")
    folder = tmp_path / "work"
    folder.mkdir()
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    hooks.install_one(folder, world.laptop, JONATHAN, "tell")
    assert installed_events(folder / hooks.SETTINGS) == {**{e: 0 for e in MAIN_EVENTS}, "Stop": 0}


def test_a_change_of_the_switch_puts_the_entries_in_and_takes_them_out_through_the_shared_install(world, monkeypatch, tmp_path, wake_off):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    shared = repo / hooks.SHARED_SETTINGS
    hooks.install_shared(repo, world.laptop, JONATHAN, "tell", False)
    off = shared.read_text()
    assert set(json.loads(off)["hooks"]) == MAIN_EVENTS and "wait" not in off
    assert hooks.shared_current(repo, hooks.SHARED_SETTINGS, False, world.laptop)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "wake")
    assert not hooks.shared_current(repo, hooks.SHARED_SETTINGS, False, world.laptop)  # `start` and `join` see the files are not this run's
    hooks.install_shared(repo, world.laptop, JONATHAN, "tell", False)  # what `start` runs
    assert installed_events(shared) == {"SessionStart": 1, "UserPromptSubmit": 0, "PreToolUse": 0, "PostToolUse": 0, "Stop": 1, "SessionEnd": 0, "SubagentStop": 0}
    assert hooks.shared_current(repo, hooks.SHARED_SETTINGS, False, world.laptop)
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    hooks.install_shared(repo, world.laptop, JONATHAN, "tell", False)
    assert shared.read_text() == off  # taken out again: the bytes are what they were


# ---- round 4: one place for the switch ----------------------------------------------------------------------

def test_the_one_reader_reads_the_file_the_environment_and_the_copys_run_file(world, monkeypatch, tmp_path, wake_off):
    from gatekeeper import switches
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    assert switches.is_on("wake", world.laptop) is False and switches.is_on("research") is True  # the file's own line
    monkeypatch.setenv("RELATE_SWITCHES_ON", "wake")
    assert switches.write_run(world.laptop) is True
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    assert switches.is_on("wake", world.laptop) is True and switches.is_on("wake") is False  # a hook that knows the copy reads the run's names
    (world.laptop / switches.RUN_FILE).write_text('{"on": "wake"}')  # not what `write_run` writes: nothing on
    assert switches.is_on("wake", world.laptop) is False
    monkeypatch.setenv("RELATE_SWITCHES_ON", "")
    assert switches.write_run(world.laptop) is False and not (world.laptop / switches.RUN_FILE).exists()  # none given: an older file goes


def test_a_run_switched_on_for_up_alone_writes_the_marks_every_hook_reads(world, ups, monkeypatch):
    from gatekeeper import switches
    up, _ = started(world, ups)  # `up` has RELATE_SWITCHES_ON=wake in its environment (this file's fixture)
    assert json.loads((world.laptop / switches.RUN_FILE).read_text()) == {"on": ["wake"]}
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)  # the hooks run in their program's own environment: no switch there
    sign(world, up, second())
    hook(world, "UserPromptSubmit", extra={"prompt": "go"}, env={"RELATE_SWITCHES_ON": ""})
    state = state_of(world)
    assert state["busy"] and state["wake_hooks"] == hooks.WAKE_HOOKS  # the Claude Code half marks the session busy
    up.stop()
    assert not (world.laptop / switches.RUN_FILE).exists()  # the run is over


def test_an_up_with_no_switch_leaves_no_run_file_and_the_hooks_write_no_marks(world, ups, monkeypatch, wake_off):
    from gatekeeper import switches
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    monkeypatch.delitem(ENV, "RELATE_SWITCHES_ON")
    up, _ = started(world, ups)
    assert not (world.laptop / switches.RUN_FILE).exists()
    hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    state = state_of(world)
    assert "busy" not in state and "wake_hooks" not in state  # no marks at all, not even the version mark
    up.stop()


# ---- round 4: a damaged wake.json ---------------------------------------------------------------------

@pytest.mark.parametrize("text", ['{"woken": null}', '{"woken": []}', '{"woken": {"a|b": 3}}', '[]', 'null', '{"woken": ', '{}x', ""])
def test_a_damaged_wake_file_reads_as_empty_and_says_so_once(world, text, capsys):
    (world.laptop / codexwake.FILE).write_text(text)
    waker = codexwake.Waker(world.laptop)
    assert waker.woken == {}
    if text:  # an empty file is a file with no `woken` key too: damaged
        pass
    err = capsys.readouterr().err
    assert err.count("warning: wake:") == 1 and "wake.json" in err and "read as empty" in err
    assert waker.last_error and waker.info()["woken"] == 0


def test_a_damaged_wake_file_does_not_stop_the_wake_thread_or_the_state_file(world, ups, monkeypatch):
    (world.laptop / codexwake.FILE).write_text('{"woken": null}')
    up, _ = started(world, ups)
    sign(world, up, second())
    up.call({"op": "sync"})
    status = up.call({"op": "status"})["status"]
    assert status["wake"]["on"] is True and status["wake"]["woken"] == 0 and "damaged" in status["wake"]["last_error"]
    assert json.loads((world.laptop / "state.json").read_text())["up"] is True
    up.stop()


def test_a_good_wake_file_is_read_without_a_word(world, capsys):
    (world.laptop / codexwake.FILE).write_text('{"woken": {"agent|version:v1": "2026-12-06T10:00:00Z"}}')
    waker = codexwake.Waker(world.laptop)
    assert waker.woken == {"agent|version:v1": "2026-12-06T10:00:00Z"} and capsys.readouterr().err == "" and waker.last_error is None


# ---- round 4: the wake thread starts when the switch reads on ------------------------------------------------

@pytest.fixture
def optional_threads_off(monkeypatch, tmp_path_factory):
    """Every switch that starts a thread of its own off: wake, no_double_take and orchestrator_decides (its hand-out thread)."""
    from conftest import _switches_off
    _switches_off(monkeypatch, tmp_path_factory, "wake", "no_double_take", "orchestrator_decides")


def test_the_wake_thread_does_not_start_with_the_switch_off_and_starts_when_it_reads_on(world, monkeypatch, optional_threads_off):
    from gatekeeper.always_on import AlwaysOn
    from gatekeeper.gatekeeper import Gatekeeper
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    gk = Gatekeeper.open(world.laptop, lock_attempts=2)
    ao = AlwaysOn(gk, world.shared, "laptop-helper", 30.0)
    try:
        ao.start()
        assert ao._wake_thread is None   # this AlwaysOn's own thread, not every thread in the process
        assert [t.name for t in ao._threads] == ["gatekeeper-accept", "gatekeeper-sync"]
        assert not (world.laptop / "switches-on.json").exists()  # nothing is written with every switch off
        monkeypatch.setenv("RELATE_SWITCHES_ON", "wake")  # read on at the next round
        ao.sync_round()
        first = ao._wake_thread
        assert first is not None and first.is_alive() and first.name == "gatekeeper-wake"
        ao.sync_round()
        assert ao._wake_thread is first and [t.name for t in ao._threads].count("gatekeeper-wake") == 1  # once
    finally:
        ao.stop()
    assert first is not None and not first.is_alive()


# ---- round 4: a waiter whose hooks are gone ends --------------------------------------------------------------

def test_a_running_waiter_ends_when_the_kit_file_is_gone(world, ups, monkeypatch, tmp_path):
    started(world, ups)
    kit = tmp_path / "relate-kit.env"
    kit.write_text("RELATE_MODE='tell'\nRELATE_PERSON='Jonathan'\n")
    monkeypatch.setenv(hooks.KIT_ENV, str(kit))
    got = []
    t = threading.Thread(target=lambda: got.append(wait(world, timeout=60)))
    t.start()
    time.sleep(1.0)
    assert t.is_alive()
    kit.unlink()  # the hooks were taken out
    t0 = time.monotonic()
    t.join(30)
    assert got == [None] and time.monotonic() - t0 < 10
    assert "waiter" not in state_of(world)


def test_a_waiter_with_no_hooks_in_force_at_all_ends_at_its_first_look(world, ups, monkeypatch):
    started(world, ups)
    monkeypatch.delenv(hooks.KIT_ENV)  # no kit file named, and this folder has no waiting entry of its own
    t0 = time.monotonic()
    assert wait(world, timeout=60) is None and time.monotonic() - t0 < 10


# ---- round 4: a line about an overturn needs the slip's line, and the `decided` switch -------------------------

def test_a_slip_without_the_overturn_line_makes_say_back_overturn_false(world, ups):
    from test_decided import install_slip_without
    from test_hooks import agent_id
    install_slip_without(world, ("link SaidBack OF Overturn",))
    up, _ = started(world, ups)
    answer = up.call({"op": "start", "agent": agent_id(world), "person": None, "all": False})
    assert answer["say_back"] is True and answer["say_back_overturn"] is False
    up.stop()


@pytest.mark.parametrize("switches_on,line", [("wake,decided", True), ("wake", False)])
def test_the_fourth_line_of_the_overturn_facts_shows_only_with_the_decided_switch_on(world, ups, monkeypatch, request, switches_on, line):
    if not line:
        request.getfixturevalue("decided_off")   # the file has `decided` on: one run with it off
    up = ot.with_task(world, ups)
    target = ot.decide(world)
    ot.step(world, name="warm.py")
    hook(world, "Stop")
    oid = ot.overturn(world, up, target)
    monkeypatch.setenv("RELATE_SWITCHES_ON", switches_on)
    text = wait(world)
    assert "overturned a choice you logged" in text  # the overturn facts are told either way
    assert (f"say-back --copy {world.laptop} --overturn {oid}" in text) is line  # only the say-back line (the command) needs `decided`
    assert ("Your one line about it is recorded by running" in text) is line
    assert text.endswith(hooks.WAKE_READ if line else hooks.WAKE_QUIET)  # with the line gone there is no one line to ask for
    up.stop()


def test_a_prompt_with_the_switch_off_imports_no_wake_module(world, tmp_path, wake_off):
    """A Codex prompt (even the wake's own text) runs without importing `codexwake`, `sessions` or `sorting`."""
    script = (
        "import json, sys\n"
        "from gatekeeper import hooks\n"
        "d = json.loads(sys.argv[3])\n"
        "for prompt in ('hello', hooks.WAKE_PROMPT):\n"
        "    hooks.run_hook(sys.argv[1], 'tell', 'jonathan', json.dumps({**d, 'prompt': prompt}), 'codex')\n"
        "print(json.dumps(sorted(m for m in sys.modules if m in ('gatekeeper.codexwake', 'gatekeeper.sessions', 'gatekeeper.sorting'))))\n"
    )
    folder = tmp_path / "w"
    folder.mkdir()
    env = {k: v for k, v in ENV.items() if k != "RELATE_SWITCHES_ON"}
    d = {"session_id": "s1", "cwd": str(folder), "hook_event_name": "UserPromptSubmit"}
    done = subprocess.run([sys.executable, "-c", script, str(world.laptop), "x", json.dumps(d)], capture_output=True, text=True,
                          env=env, cwd=folder, timeout=120)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout.strip().splitlines()[-1]) == []
    assert codexwake.TEXT == hooks.WAKE_PROMPT
