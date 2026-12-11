"""The Codex wake (docs/always-on.md, "The wake"): a real running `up` with the switch `wake` on and a fake
`codex` program on the PATH that records its arguments. Codex sessions are registered through the real
Codex hooks. No real Codex runs here (`tools/codex-check/` and the vault's Evidence/Wake 2026-12-06 hold
the check with the real binary and the stand-in model)."""

import json
import stat
import subprocess
import sys
import time

import pytest

from gatekeeper import codexwake, hooks
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN, build_statement, first, second
from test_codex_hooks import CS, CS2, chook, claim_cmd, project
from test_hooks import CHOICE_MATCH, rows, sign, start, world  # noqa: F401
from test_overturn_hooks import codex_decide, overturn
from test_hooks import claim as claude_claim, hook as claude_hook

QUEUE = ["-c", "check_for_update_on_startup=false", "queue", "--thread", CS, "--message", codexwake.TEXT]  # every Codex call carries the flag, before the subcommand

FAKE = """#!/bin/sh
printf '%s\\t' "$@" >> "$FAKE_CODEX_LOG"
printf '\\n' >> "$FAKE_CODEX_LOG"
if [ -f "$FAKE_CODEX_LOG.fail" ]; then echo "boom" >&2; exit 3; fi
if [ -f "$FAKE_CODEX_LOG.sleep" ]; then exec sleep 4; fi
if [ -f "$FAKE_CODEX_LOG.slow" ]; then sleep 25; fi
echo "Queued message m1 for thread t"
"""


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """A fake `codex` first on the PATH of every program this test starts; returns a reader of its calls."""
    bin_ = tmp_path / "fakebin"
    bin_.mkdir()
    prog = bin_ / "codex"
    prog.write_text(FAKE)
    prog.chmod(prog.stat().st_mode | stat.S_IXUSR)
    log = tmp_path / "codex-calls.txt"
    monkeypatch.setitem(ENV, "PATH", f"{bin_}:{ENV['PATH']}")
    monkeypatch.setitem(ENV, "FAKE_CODEX_LOG", str(log))
    monkeypatch.delitem(ENV, "RELATE_SWITCHES_ON", raising=False)

    class Calls:
        path = log

        def all(self):
            return [l.rstrip("\t").split("\t") for l in log.read_text().splitlines()] if log.exists() else []

        def fail(self, on=True):
            f = log.with_name(log.name + ".fail")
            f.write_text("x") if on else f.unlink()

        def hang(self):
            log.with_name(log.name + ".sleep").write_text("x")

        def slow(self):
            """Each call takes 25 s, then succeeds: longer than the stop's own limit."""
            log.with_name(log.name + ".slow").write_text("x")
    return Calls()


def wake_on(monkeypatch, names="wake", **timings):
    """The switch on (more names with `names`), and the wake's timings (short, so a test stays fast) in the environment of every `up`."""
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", names)
    for name, value in {"POLL": 0.2, **timings}.items():
        monkeypatch.setitem(ENV, f"RELATE_WAKE_{name}", str(value))


def state_file(world, session=CS):
    return project(world)[0] / hooks.CODEX_STATE_DIR / f"{hooks.sha16(session)}.json"


def edit_state(world, fn, session=CS):
    path = state_file(world, session)
    data = json.loads(path.read_text())
    fn(data)
    path.write_text(json.dumps(data))


def woken_file(world):
    try:
        return json.loads((world.laptop / codexwake.FILE).read_text())["woken"]
    except (OSError, ValueError, KeyError):
        return {}


def calls_after(fake, n, what, timeout=40.0):
    return wait_for(lambda: len(fake.all()) >= n and fake.all(), what, timeout)


V3 = build_statement(JONATHAN, "laptop", "version-laptop-v3", "idea-laptop-i1", "Keyboard row only, no background saver.",
                     "keep it simple", "version-laptop-v2", ("choice-laptop-history", "choice-laptop-keyboardrow"),
                     (), [("choice-laptop-extra", "version-laptop-v3", "Extra")])


def quiet(up, seconds=1.5):
    """Let a sync round and a wake round happen, then return."""
    up.call({"op": "sync"})
    time.sleep(seconds)


def begun(world, ups, session=CS, claim=CHOICE_MATCH, mode="tell"):
    """`up` running, version 1 signed, a Codex session started with a task taken (it has heard version 1)."""
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = chook(world, "SessionStart", mode, session, extra={"source": "startup"})
    assert code == 0, err
    if claim:
        done = claim_cmd(world, claim, "the task", session)
        assert done.returncode == 0, done.stderr
    return up


def test_a_signed_version_wakes_the_open_codex_once_and_a_new_one_wakes_it_again(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)
    up = begun(world, ups)
    quiet(up)
    assert fake.all() == []  # it has heard everything: nothing to wake for
    sign(world, up, second())
    got = wait_for(lambda: fake.all(), "a queue call")
    assert got == [QUEUE], got
    assert "--resume" not in got[0] and "--trust" not in got[0]
    quiet(up)
    quiet(up)
    assert len(fake.all()) == 1  # not again for the same record, through two more rounds
    sign(world, up, V3)
    # (the v2 record is still unheard, the hook never ran: only v3 is new, so one more call)
    wait_for(lambda: len(fake.all()) == 2, "a second queue call")
    quiet(up)
    assert len(fake.all()) == 2
    assert up.call({"op": "status"})["status"]["wake"]["woken"] == 2
    up.stop()


def test_a_restart_does_not_wake_for_a_record_it_woke_for(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)
    up = begun(world, ups)
    sign(world, up, second())
    wait_for(lambda: fake.all(), "a queue call")
    up.stop()
    up2 = start(world, ups)
    quiet(up2)
    assert len(fake.all()) == 1
    up2.stop()


def test_nothing_is_woken_with_the_switch_off(world, ups, fake, wake_off):
    up = begun(world, ups)
    sign(world, up, second())
    quiet(up)
    assert fake.all() == []
    assert "wake" not in up.call({"op": "status"})["status"]  # no key with the switch off
    assert "wake" not in json.loads((world.laptop / "state.json").read_text())
    up.stop()


def test_an_ended_session_is_not_woken(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)
    up = begun(world, ups)
    out, code, err = chook(world, "SessionEnd")
    assert code == 0, err
    assert rows(world, "MATCH (:Agent)-[:ENDED]->(e:Ended) RETURN e.id AS id")
    sign(world, up, second())
    quiet(up)
    assert fake.all() == []
    up.stop()


def test_a_claude_code_session_is_not_woken(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = claude_hook(world, "SessionStart", extra={"source": "startup"},
                                 env={"CLAUDE_CODE_HOST_SESSION_ID": "local_h", "CLAUDE_CODE_SESSION_ID": "11111111-aaaa-bbbb-cccc-222222222222"})
    assert code == 0, err
    got = rows(world, "MATCH (a:Agent)-[:REGISTERED]->(s:Session) RETURN a.tool AS tool, s.reach AS reach")
    assert [g["tool"] for g in got] == ["claude-code"], got
    claim = claude_claim(world, CHOICE_MATCH, "the task", session="11111111-aaaa-bbbb-cccc-222222222222")
    assert claim.returncode == 0, claim.stderr
    sign(world, up, second())
    quiet(up)
    assert fake.all() == []
    up.stop()


def test_another_copys_session_is_not_woken(world, ups, fake, monkeypatch):
    """A helper cannot make an Agent for another copy (its id must carry its own copy's name), so the
    filter is shown on the read: the same session, read as if this copy were `cloud`, is not listed."""
    from gatekeeper.copy import Copy
    from gatekeeper.pagedata import ReadOnlyConnection
    up = begun(world, ups)
    sign(world, up, second())
    conn = ReadOnlyConnection(world.laptop / "graph")
    try:
        kinds = Copy.open(world.laptop).kinds
        mine = codexwake.candidates(conn, "laptop", kinds)
        assert [(w["thread"], w["versions"]) for w in mine] == [(CS, ["version-laptop-v2"])], mine
        assert codexwake.candidates(conn, "cloud", kinds) == []
    finally:
        conn.close()
    up.stop()


def test_a_failing_codex_is_logged_and_noted_and_up_goes_on(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)  # (the retry is 30 s away)
    fake.fail()
    up = begun(world, ups)
    sign(world, up, second())
    wait_for(lambda: fake.all(), "a queue call")
    st = wait_for(lambda: up.call({"op": "status"})["status"]["wake"]["last_error"] and up.call({"op": "status"})["status"],
                  "the failure in state.json")
    assert "boom" in st["wake"]["last_error"] and "exit 3" in st["wake"]["last_error"]
    assert "warning: wake:" in up.stderr()
    assert up.proc.poll() is None and up.call({"op": "ping"})["pong"]
    # a record that failed is not tried again at once; once codex works again a later round wakes it
    quiet(up)
    assert len(fake.all()) == 1
    up.stop()


def test_a_codex_that_is_not_there_keeps_the_record_pending_until_it_is(world, ups, fake, tmp_path, monkeypatch):
    wake_on(monkeypatch)
    late = tmp_path / "late"
    late.mkdir()
    monkeypatch.setitem(ENV, "PATH", f"{late}:/usr/bin:/bin")
    up = begun(world, ups)
    sign(world, up, second())
    st = wait_for(lambda: up.call({"op": "status"})["status"]["wake"]["last_error"] and up.call({"op": "status"})["status"],
                  "a note that codex is missing")
    assert "not found" in st["wake"]["last_error"] and st["wake"]["codex"] is None
    assert st["wake"]["woken"] == 0  # not saved as given up
    assert up.call({"op": "ping"})["pong"]
    (late / "codex").write_text(FAKE)
    (late / "codex").chmod(0o755)
    got = calls_after(fake, 1, "a call once codex is there")
    assert got == [QUEUE]
    up.stop()


def test_the_thread_id_is_never_an_option():
    assert codexwake.THREAD.match("0199abcd-1234") and not codexwake.THREAD.match("--resume")
    assert not codexwake.THREAD.match("-x") and not codexwake.THREAD.match("a b")


# ---- what the woken helper is told, and which sessions are woken ----------------------------

def woken_prompt(world):
    return chook(world, "UserPromptSubmit", extra={"prompt": codexwake.TEXT})[0]


def test_the_woken_prompt_ends_with_the_line_the_claude_half_ends_with(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)
    up = begun(world, ups)
    sign(world, up, second())
    calls_after(fake, 1, "a queue call")
    text = woken_prompt(world)["hookSpecificOutput"]["additionalContext"]
    assert "version-laptop-v2" in text and text.endswith(hooks.WAKE_READ), text[-300:]
    assert not codexwake.TEXT.endswith("go on.")
    again = woken_prompt(world)["hookSpecificOutput"]["additionalContext"]  # nothing left to tell
    assert again == hooks.WAKE_QUIET
    up.stop()


def test_a_prompt_that_is_not_the_wake_text_gets_no_ending(world, ups, monkeypatch):
    wake_on(monkeypatch)
    up = begun(world, ups)
    sign(world, up, second())
    text = chook(world, "UserPromptSubmit", extra={"prompt": "go on"})[0]["hookSpecificOutput"]["additionalContext"]
    assert hooks.WAKE_READ not in text and hooks.WAKE_QUIET not in text
    up.stop()


def test_record_mode_tells_nothing_even_to_the_wake_text(world, ups, monkeypatch):
    wake_on(monkeypatch)
    up = begun(world, ups, mode="record", claim=None)
    sign(world, up, second())
    assert chook(world, "UserPromptSubmit", mode="record", extra={"prompt": codexwake.TEXT})[0] is None
    up.stop()


def test_a_record_mode_session_is_not_woken(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)
    up = begun(world, ups, mode="record", claim=None)
    assert json.loads(state_file(world).read_text())["mode"] == "record"
    sign(world, up, second())
    quiet(up)
    quiet(up)
    assert fake.all() == []
    up.stop()


def test_a_state_file_with_no_mode_is_woken_as_before(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)
    up = begun(world, ups)
    edit_state(world, lambda d: (d.pop("mode"), d.pop("moment"), d.pop("wake_hooks")))  # the state of an older hook: no moment, no version mark
    wake_on(monkeypatch)
    sign(world, up, second())
    calls_after(fake, 1, "a call after the unknown-moment wait")
    up.stop()


def test_a_busy_session_is_not_woken_and_a_record_it_hears_at_its_next_step_is_never_queued(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)
    up = begun(world, ups)
    out = chook(world, "UserPromptSubmit", extra={"prompt": "work on it"})  # a turn begins: mid-turn from now on
    assert json.loads(state_file(world).read_text())["moment"]["event"] == "UserPromptSubmit"
    sign(world, up, second())
    quiet(up)
    quiet(up)
    assert fake.all() == []  # it hears at its next step
    text = chook(world, "PostToolUse", extra={"tool_name": "Bash", "tool_use_id": "c1", "tool_input": {"command": "ls"},
                                              "tool_response": "x"})[0]["hookSpecificOutput"]["additionalContext"]
    assert "version-laptop-v2" in text
    chook(world, "Stop", extra={"stop_hook_active": False, "last_assistant_message": "done"})
    quiet(up)
    assert fake.all() == []  # nothing is unheard any more: no empty extra turn
    up.stop()


def test_a_session_whose_turn_ends_is_woken_for_a_record_that_came_in_its_turn(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)
    up = begun(world, ups)
    chook(world, "UserPromptSubmit", extra={"prompt": "work on it"})
    sign(world, up, second())
    quiet(up)
    assert fake.all() == []
    edit_state(world, lambda d: d.update(moment={"event": "Stop", "at": time.time()}))  # its turn ended, hearing nothing
    calls_after(fake, 1, "a call once the session is idle")
    up.stop()


def test_a_session_that_crashed_mid_turn_is_woken_once_its_moment_is_stale(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)
    up = begun(world, ups)
    chook(world, "UserPromptSubmit", extra={"prompt": "work on it"})  # then Codex crashed: no Stop ever comes
    sign(world, up, second())
    quiet(up)
    assert fake.all() == []  # a fresh mid-turn moment: it hears at its next step
    edit_state(world, lambda d: d.update(moment={"event": "PostToolUse", "at": time.time() - hooks.BUSY_STALE - 5}))
    got = calls_after(fake, 1, "a call for the session that stopped renewing its moment")
    assert got == [QUEUE]
    up.stop()


def test_one_helpers_state_file_of_nested_brackets_stops_no_other_helpers_wake(world, ups, fake, monkeypatch):
    wake_on(monkeypatch, UNKNOWN_WAIT=0.5)
    up = begun(world, ups)
    state_file(world).write_text("[" * 400_000)  # (raised RecursionError and ended every round)
    sign(world, up, second())
    got = calls_after(fake, 1, "a call although the state file is not readable")
    assert got == [QUEUE]
    assert up.proc.poll() is None and up.call({"op": "ping"})["pong"]
    up.stop()


def test_a_stop_that_goes_on_is_mid_turn(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)
    up = begun(world, ups)
    sign(world, up, second())
    wait_for(lambda: fake.all(), "a queue call")  # (the first wake, while idle)
    state = json.loads(state_file(world).read_text())
    chook(world, "Stop", extra={"stop_hook_active": False, "last_assistant_message": "done"})  # tells v2, goes on
    assert json.loads(state_file(world).read_text())["moment"]["event"] == "StopContinues"
    up.stop()


def test_a_session_with_no_recorded_moment_is_woken_only_ten_seconds_after_the_record(world, ups, fake, monkeypatch):
    wake_on(monkeypatch, UNKNOWN_WAIT=2.0)
    up = begun(world, ups)
    edit_state(world, lambda d: (d.pop("moment"), d.pop("wake_hooks")))  # the state of an older hook: no moment, no version mark
    t0 = time.monotonic()
    sign(world, up, second())
    time.sleep(1.0)
    up.call({"op": "sync"})
    assert fake.all() == []
    calls_after(fake, 1, "the call after the wait")
    assert time.monotonic() - t0 >= 2.0
    up.stop()


def test_a_record_heard_before_the_queue_call_is_not_queued(world, ups, fake, monkeypatch):
    wake_on(monkeypatch, UNKNOWN_WAIT=2.5)
    up = begun(world, ups)
    edit_state(world, lambda d: (d.pop("moment"), d.pop("wake_hooks")))  # the state of an older hook: no moment, no version mark
    sign(world, up, second())
    time.sleep(0.8)
    # the helper's own hook hears it (a Claude Code hook, as `hear` records the same Heard record)
    chook(world, "UserPromptSubmit", extra={"prompt": "go"})
    edit_state(world, lambda d: d.update(moment={"event": "Stop", "at": time.time()}))
    quiet(up, 3.5)
    assert fake.all() == []
    up.stop()


def test_a_helper_file_that_is_not_a_regular_file_or_is_too_big_is_not_read(tmp_path):
    import os
    fifo = tmp_path / "fifo.json"
    os.mkfifo(fifo)
    assert codexwake.read_json_file(fifo) is None  # returns at once; a blocking open would hang this test
    big = tmp_path / "big.json"
    big.write_text('{"a": "' + "x" * (codexwake.STATE_CAP + 10) + '"}')
    assert codexwake.read_json_file(big) is None
    link = tmp_path / "link.json"
    link.symlink_to(tmp_path / "ok.json")
    (tmp_path / "ok.json").write_text('{"a": 1}')
    assert codexwake.read_json_file(tmp_path / "ok.json") == {"a": 1} and codexwake.read_json_file(link) is None


# ---- retries -------------------------------------------------------------------------------

def test_a_failed_call_is_tried_again_after_the_retry_time_and_works_when_codex_does(world, ups, fake, monkeypatch):
    wake_on(monkeypatch, RETRY_AFTER=1.5)
    fake.fail()
    up = begun(world, ups)
    t0 = time.monotonic()
    sign(world, up, second())
    calls_after(fake, 1, "the first call")
    t1 = time.monotonic()
    calls_after(fake, 2, "the retry")
    assert time.monotonic() - t1 >= 1.4
    fake.fail(False)
    calls_after(fake, 3, "the third call")
    st = wait_for(lambda: up.call({"op": "status"})["status"]["wake"]["woken"] == 1 and up.call({"op": "status"})["status"], "woken")
    assert st["wake"]["last"]["records"] == 1
    quiet(up)
    assert len(fake.all()) == 3
    up.stop()


def test_a_record_is_given_up_after_three_failed_calls(world, ups, fake, monkeypatch):
    wake_on(monkeypatch, RETRY_AFTER=0.4)
    fake.fail()
    up = begun(world, ups)
    sign(world, up, second())
    calls_after(fake, 3, "three calls")
    quiet(up, 2.5)
    assert len(fake.all()) == 3
    assert "gave up after 3" in up.stderr()
    up.stop()
    assert "given up" in json.dumps(json.loads((world.laptop / codexwake.FILE).read_text()))


def test_a_new_record_is_not_given_up_with_an_older_one_that_failed_twice(world, ups, fake, monkeypatch):
    wake_on(monkeypatch, RETRY_AFTER=1.5)
    fake.fail()
    up = begun(world, ups)
    target = codex_decide(world)  # (the helper's own line; made before the older record comes)
    sign(world, up, second())
    calls_after(fake, 2, "two failed calls for the older record")
    overturn(world, up, target)  # a brand-new record, while the older one has failed twice
    calls_after(fake, 3, "the third call")
    woken = wait_for(lambda: woken_file(world), "the older record given up")
    assert [k for k in woken if "version-laptop-v2" in k] and all(v.startswith("given up") for v in woken.values()), woken
    assert not [k for k in woken if "overturn:" in k], woken  # the new one is still pending
    fake.fail(False)
    calls_after(fake, 4, "the new record's retry")
    woken = wait_for(lambda: [w for w in [woken_file(world)] if any("overturn:" in k for k in w)] and woken_file(world),
                     "the new record woken")
    assert [k for k in woken if "overturn:" in k and not woken[k].startswith("given up")], woken
    up.stop()


def test_a_call_that_times_out_counts_as_sent_and_is_not_repeated(world, ups, fake, monkeypatch):
    wake_on(monkeypatch, LIMIT=1.0, RETRY_AFTER=0.4)
    fake.hang()
    up = begun(world, ups)
    sign(world, up, second())
    calls_after(fake, 1, "the call")
    st = wait_for(lambda: "no answer" in (up.call({"op": "status"})["status"]["wake"]["last_error"] or "") and
                  up.call({"op": "status"})["status"], "the timeout in state.json")
    assert st["wake"]["woken"] == 1
    quiet(up, 2.5)
    assert len(fake.all()) == 1  # not queued a second or third time
    up.stop()


def test_stopping_up_does_not_wait_for_the_next_call_of_the_round(world, ups, fake, monkeypatch, no_double_take_off):
    wake_on(monkeypatch, LIMIT=10.0)
    up = begun(world, ups)
    out, code, err = chook(world, "SessionStart", session=CS2, extra={"source": "startup"})  # a second session, with a task
    assert code == 0, err
    assert claim_cmd(world, CHOICE_MATCH, "the task", CS2).returncode == 0
    fake.hang()
    sign(world, up, second())
    calls_after(fake, 1, "the first call, which hangs")
    up.stop()
    assert len(fake.all()) == 1, fake.all()  # the second session's call was never started


def test_no_late_state_write_puts_up_back_to_true(world, ups):
    from gatekeeper.always_on import AlwaysOn
    from gatekeeper.gatekeeper import Gatekeeper
    gk = Gatekeeper.open(world.laptop, lock_attempts=2)
    try:
        ao = AlwaysOn(gk, world.shared, "laptop-helper", 30.0)
        ao.write_state(up=False)
        ao.write_state(up=True)  # a late write from a thread that was still going
        assert json.loads((world.laptop / "state.json").read_text())["up"] is False
    finally:
        gk.close()


def test_with_the_switch_off_codex_is_never_looked_up(world, ups, monkeypatch, wake_off):
    from gatekeeper.always_on import AlwaysOn
    from gatekeeper.gatekeeper import Gatekeeper

    def boom(*a, **k):
        raise AssertionError("codex was looked up")
    monkeypatch.setattr(codexwake.shutil, "which", boom)
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    gk = Gatekeeper.open(world.laptop, lock_attempts=2)
    try:
        ao = AlwaysOn(gk, world.shared, "laptop-helper", 30.0)
        ao.write_state()
        assert "wake" not in json.loads((world.laptop / "state.json").read_text())
        assert ao._waker is None
    finally:
        gk.close()


def test_a_run_switched_on_for_up_alone_reaches_the_codex_hooks_and_a_record_mode_helper_is_never_queued(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)
    up = start(world, ups)  # `up` has RELATE_SWITCHES_ON=wake; the hooks Codex runs do not (their own environment)
    monkeypatch.delitem(ENV, "RELATE_SWITCHES_ON")
    assert json.loads((world.laptop / "switches-on.json").read_text()) == {"on": ["wake"]}
    sign(world, up, first())
    out, code, err = chook(world, "SessionStart", "record", CS, extra={"source": "startup"})
    assert code == 0, err
    state = json.loads(state_file(world).read_text())
    assert state["mode"] == "record" and state["moment"]["event"] == "SessionStart" and state["wake_hooks"] == hooks.WAKE_HOOKS
    sign(world, up, second())
    quiet(up)
    quiet(up)
    assert fake.all() == []  # a record-mode helper is never queued a message, and `up` did not take it for an older hook
    up.stop()


def test_a_state_with_the_version_mark_but_no_mode_or_moment_is_left_alone_but_an_older_hook_is_woken(world, ups, fake, monkeypatch):
    wake_on(monkeypatch, UNKNOWN_WAIT=1.0)
    up = begun(world, ups)
    edit_state(world, lambda d: (d.pop("mode"), d.pop("moment")))  # the version mark with no mode or moment: not a state these hooks leave
    sign(world, up, second())
    quiet(up)
    time.sleep(1.5)
    quiet(up)
    assert fake.all() == []
    edit_state(world, lambda d: d.pop("wake_hooks"))  # no version mark: an older hook that writes no marks at all
    quiet(up)
    calls_after(fake, 1, "a call for the older hook after the unknown-moment wait")
    up.stop()


def test_a_codex_session_that_closed_with_the_switch_off_is_not_queued_when_wake_is_turned_on_later(world, ups, fake, monkeypatch):
    up = begun(world, ups)  # the switch is off for `up` and for the hooks
    assert chook(world, "SessionEnd")[1] == 0
    up.stop()
    wake_on(monkeypatch, UNKNOWN_WAIT=0.2)
    up = start(world, ups)  # `wake` on now
    sign(world, up, second())
    quiet(up)
    quiet(up)
    assert fake.all() == []  # the record was made, but its thread is closed: nothing is queued to it
    up.stop()


def test_hooks_that_ran_in_record_mode_with_the_switch_off_leave_a_mode_that_a_later_wake_skips(world, ups, fake, monkeypatch, wake_off):
    up = start(world, ups)  # the switch is off for `up` and for the hooks
    sign(world, up, first())
    assert chook(world, "SessionStart", "record", CS, extra={"source": "startup"})[1] == 0
    state = json.loads(state_file(world).read_text())
    assert state["mode"] == "record" and "moment" not in state and "wake_hooks" not in state
    sign(world, up, second())
    wake_on(monkeypatch)  # now `wake` is on
    waker = codexwake.Waker(world.laptop)
    c = {"agent": hooks.agent_item_id("laptop", CS), "versions": ["version-laptop-v2"], "overturns": []}
    assert waker._look(c, codexwake.session_state(project(world)[0], CS)) == ("skip", [])
    state["mode"] = "tell"  # (the same state with a mode that tells is not skipped)
    assert waker._look(c, state)[0] != "skip"
    up.stop()


# ---- an overturn wakes an idle session -----------------------------------------------------

def test_an_overturn_of_an_idle_codex_sessions_line_wakes_it_once_and_the_hook_tells_it_once(world, ups, fake, monkeypatch):
    from test_codex_hooks import begin as codex_begin
    wake_on(monkeypatch, "wake,decided")  # the overturn's say-back line is told only with `decided` on too
    up, _ = codex_begin(world, ups)
    oid = overturn(world, up, codex_decide(world))
    got = calls_after(fake, 1, "a call for the overturn")
    assert got == [QUEUE]
    text = woken_prompt(world)["hookSpecificOutput"]["additionalContext"]
    assert "overturned a choice you logged" in text and text.endswith(hooks.WAKE_READ)  # the ending the Claude Code half has
    assert f"say-back --copy {world.laptop} --overturn {oid} --session {CS}" in text  # and the command that records the line
    quiet(up)
    assert len(fake.all()) == 1
    again = woken_prompt(world)["hookSpecificOutput"]["additionalContext"]
    assert "overturned" not in again and again == hooks.WAKE_QUIET
    up.stop()


def test_a_stop_during_a_call_waits_for_the_call_so_the_next_up_does_not_nudge_the_session_again(world, ups, fake, monkeypatch):
    """The call (25 s) outlasts the stop's 20 s limit; the stop waits for it to its own limit anyway, so the record is
    marked woken before `up` exits, and a restart finds nothing to nudge."""
    wake_on(monkeypatch, LIMIT=40.0)
    fake.slow()
    up = begun(world, ups)
    sign(world, up, second())
    calls_after(fake, 1, "the call, which takes 25 s")
    assert up.stop() == 0
    woken = woken_file(world)
    assert woken and not any(v.startswith("given up") for v in woken.values()), woken
    assert len(fake.all()) == 1
    again = start(world, ups)
    quiet(again)
    quiet(again)
    assert len(fake.all()) == 1, fake.all()  # not nudged a second time
    again.stop()
