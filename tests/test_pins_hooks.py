"""Pins, piece D, the hearing (docs/pins.md, "The hook note"): a helper whose Agent a pin is sent to, or whose current task
serves the part of a pin sent to no one, hears it once at its next step as one numbered note for each picture, with the
path to a picture it can open and the spot in words, and a command to reply; the hearing is recorded (a `Heard` OF the pin);
an idle helper is woken (the Claude waiter, the Codex wake); `pin-reply` records a `PinReply` from the helper's Agent, for
Claude Code and through the Codex exact-command path. Every `up` and every hook is a real subprocess or the real hook code;
no real Claude Code, Codex or OpenCode runs here. Clipboard's people are Jonathan, Matthew and Emma."""

import json
import re
import subprocess
import sys
import threading
import time

import pytest

from gatekeeper import codexwake, hooks, pins
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN
from test_codex_hooks import CS, bash, chook, printed
from test_codex_hooks import begin as codex_begin
from test_codex_wake import begun, calls_after, fake, wake_on, woken_file  # noqa: F401  (the `fake` fixture)
from test_hooks import (CHOICE_DRAG, CHOICE_MATCH, SESSION, agent_id, claim, context, folder_of, hook, rows,  # noqa: F401
                        started, world)

HASH = "ab" * 32
DRAWN = "cd" * 32
DRAWN2 = "ef" * 32
OTHER_SESSION = "22222222-aaaa-bbbb-cccc-333333333333"
OTHER_HASH = "12" * 32
WORDS = "move this above the keyboard row"


@pytest.fixture(autouse=True)
def on(monkeypatch):
    """The `pins` switch on for the `up` and every hook and command a test starts, and for this process."""
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "pins")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins")
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)


def put_file(world, name, data=b"\x89PNG stand-in"):
    folder = world.laptop / "pictures"
    folder.mkdir(exist_ok=True)
    (folder / name).write_bytes(data)
    return folder / name


def a_picture(world, hash=HASH, here=True, **kw):
    if here:
        put_file(world, f"{hash}.png")
    args = dict(hash=hash, ext="png", width=800, height=600, source="pasted", by="Emma", part=CHOICE_MATCH)
    return pins.record_picture(world.laptop, **{**args, **kw})


def a_pin(world, picture, to=(), parts=(CHOICE_MATCH,), **kw):
    args = dict(picture=picture, x=0.62, y=0.31, w=0, h=0, words=WORDS, by="Emma", parts=list(parts), to=list(to), n=1)
    return pins.record_pin(world.laptop, **{**args, **kw})


def step(world, mode="tell", prompt="go", session=SESSION):
    """One UserPromptSubmit run in this process: the context or None."""
    data = {"session_id": session, "cwd": str(folder_of(world)), "hook_event_name": "UserPromptSubmit", "prompt": prompt}
    out = hooks.run_hook(world.laptop, mode, JONATHAN, json.dumps(data))
    return None if out is None else context(out)


def heard_pins(world, agent):
    return sorted(r["id"] for r in rows(world, "MATCH (a:Agent {id: $a})-[:HEARD]->(:Heard)-[:OF]->(p:Pin) RETURN p.id AS id", a=agent))


def replies(world):
    return rows(world, "MATCH (a:Agent)-[:REPLIED]->(r:PinReply)-[:OF]->(p:Pin) RETURN a.id AS agent, r.id AS id, "
                       "r.words AS words, r.by AS by, p.id AS pin ORDER BY r.id")


def open_state(world, pin, state):
    return pins.record_state(world.laptop, pin=pin, state=state, by="Emma")


def reply_cmd(world, pin, line="moved it above the keyboard row", session=SESSION):
    return [sys.executable, "-m", "gatekeeper.hooks", "pin-reply", "--copy", str(world.laptop), "--pin", pin,
            "--session", session, line]


def run_reply(world, pin, line="moved it above the keyboard row", session=SESSION):
    return subprocess.run(reply_cmd(world, pin, line, session), capture_output=True, text=True, cwd=folder_of(world), env=ENV,
                          timeout=120)


def with_task(world, ups, session=SESSION):
    """`up` running, a helper session started and its task on the Keyboard row part taken."""
    up, _ = started(world, ups)
    done = claim(world, CHOICE_MATCH, "the keyboard row", session)
    assert done.returncode == 0, done.stderr
    return up


def path_in(text):
    m = re.search(r"Open the picture(?: with the numbered marks)?: (\S+)\.", text)
    assert m, text
    return m.group(1)


# ---- hearing ----------------------------------------------------------------------------------

def test_a_pin_sent_to_the_helper_is_told_as_a_note_with_the_path_and_the_spot_and_recorded_heard(world, ups):
    with_task(world, ups)
    pic = a_picture(world)
    pid = a_pin(world, pic, to=[agent_id(world)], w=0.10, h=0.06)
    text = step(world)
    assert text is not None
    assert "Emma pinned a note on a picture (History):" in text, text
    assert f"1. “{WORDS}” at 62% across, 31% down (a box 10% wide, 6% tall)." in text
    assert path_in(text) == str((world.laptop / "pictures" / f"{HASH}.png").resolve())
    assert (world.laptop / "pictures" / f"{HASH}.png").is_file()
    assert f"-m gatekeeper.hooks pin-reply --copy {world.laptop} --pin {pid} --session {SESSION}" in text
    assert "Make the change in your work on" in text and "when you have, reply with:" in text
    assert heard_pins(world, agent_id(world)) == [pid]
    again = step(world, prompt="again")
    assert again is None or WORDS not in again  # told once


def test_several_pins_on_one_picture_are_one_numbered_note_and_a_pin_on_another_picture_is_a_second_note(world, ups):
    with_task(world, ups)
    pic = a_picture(world)
    other = a_picture(world, hash=OTHER_HASH, part=CHOICE_MATCH)
    ids = [a_pin(world, pic, to=[agent_id(world)], n=1), a_pin(world, pic, to=[agent_id(world)], n=2, x=0.1, y=0.9,
                                                                words="make the label bigger"),
           a_pin(world, other, to=[agent_id(world)], n=1, words="wrong colour")]
    text = step(world)
    assert text.count("Emma pinned 2 notes on a picture") == 1 and text.count("Emma pinned a note on a picture") == 1
    assert f"1. “{WORDS}” at 62% across, 31% down [pin {ids[0]}]." in text
    assert f"2. “make the label bigger” at 10% across, 90% down [pin {ids[1]}]." in text
    assert "“wrong colour” at 62% across, 31% down." in text
    assert "with the pin's id in place of PIN_ID" in text  # the one command for the grouped pins
    assert heard_pins(world, agent_id(world)) == sorted(ids)


def test_the_drawn_copy_is_the_file_when_the_pin_has_one_and_it_is_here(world, ups):
    with_task(world, ups)
    pic = a_picture(world)
    put_file(world, f"{DRAWN}.png")
    a_pin(world, pic, to=[agent_id(world)], drawn=DRAWN)
    text = step(world)
    assert path_in(text) == str((world.laptop / "pictures" / f"{DRAWN}.png").resolve())
    assert "Open the picture with the numbered marks:" in text


def test_a_drawn_copy_that_has_not_arrived_falls_back_to_the_picture_and_a_missing_picture_to_the_spot_in_words(world, ups):
    with_task(world, ups)
    pic = a_picture(world)
    a_pin(world, pic, to=[agent_id(world)], drawn=DRAWN)  # the drawn file is not here
    text = step(world)
    assert "Open the picture: " in text and path_in(text) == str((world.laptop / "pictures" / f"{HASH}.png").resolve())
    gone = a_picture(world, hash=OTHER_HASH, here=False)
    a_pin(world, gone, to=[agent_id(world)], words="the arrow points at the wrong thing")
    text = step(world, prompt="next")
    assert "the arrow points at the wrong thing" in text and "at 62% across, 31% down" in text
    assert hooks.PIN_NO_FILE in text and "Open the picture" not in text


def test_a_pin_to_another_helper_is_not_heard(world, ups):
    with_task(world, ups)
    out, code, err = hook(world, "SessionStart", session=OTHER_SESSION, extra={"source": "startup"})
    assert code == 0, err
    pic = a_picture(world)
    pid = a_pin(world, pic, to=[agent_id(world, OTHER_SESSION)])
    assert WORDS not in (step(world) or "")
    assert heard_pins(world, agent_id(world)) == []
    other = step(world, session=OTHER_SESSION)
    assert other is not None and WORDS in other
    assert heard_pins(world, agent_id(world, OTHER_SESSION)) == [pid]


def test_an_unowned_pin_reaches_the_helper_that_later_takes_the_part_and_not_one_on_another_part(world, ups):
    up, _ = started(world, ups)  # no task yet
    pic = a_picture(world)
    pid = a_pin(world, pic, to=[])
    assert step(world) is None  # nobody serves the part: nobody hears it
    done = claim(world, CHOICE_DRAG, "the alert sounds")
    assert done.returncode == 0, done.stderr
    assert WORDS not in (step(world, prompt="a") or "")  # a task on another part
    out, code, err = hook(world, "SessionStart", session=OTHER_SESSION, extra={"source": "startup"})
    done = claim(world, CHOICE_MATCH, "the keyboard row", OTHER_SESSION)
    assert done.returncode == 0, done.stderr
    text = step(world, session=OTHER_SESSION)
    assert text is not None and WORDS in text and "(History)" in text
    assert heard_pins(world, agent_id(world, OTHER_SESSION)) == [pid]
    assert heard_pins(world, agent_id(world)) == []


def test_done_and_wont_pins_are_not_told_and_a_pin_reopened_is(world, ups):
    with_task(world, ups)
    pic = a_picture(world)
    done_pin = a_pin(world, pic, to=[agent_id(world)], words="already done")
    wont_pin = a_pin(world, pic, to=[agent_id(world)], n=2, words="will not do")
    open_state(world, done_pin, "done")
    open_state(world, wont_pin, "wont")
    assert step(world) is None
    time.sleep(1.1)  # a state's time is to the second: the newer one is the one in force
    open_state(world, done_pin, "open")
    text = step(world, prompt="again")
    assert text is not None and "already done" in text and "will not do" not in text
    assert heard_pins(world, agent_id(world)) == [done_pin]


def test_done_then_open_in_one_second_reads_open_by_the_order_written(world, ups):
    with_task(world, ups)
    pin = a_pin(world, a_picture(world), to=[agent_id(world)], words="reopened at once")
    for state in ("done", "open", "done", "open"):   # ids are random, so only the change-log order can settle these
        open_state(world, pin, state)
    text = step(world)
    assert text is not None and "reopened at once" in text


def test_a_mistyped_pin_reply_is_refused_naming_pin_reply_and_ask_team_only_with_talk_on(world, monkeypatch, off):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins")   # `off` clears the names and takes `talk` out of the shipped file
    cmd = hooks.pin_reply_command(world.laptop, "pin-laptop-abc", SESSION) + " | cat"
    why = hooks.near_miss_why(cmd, world.laptop)   # the pins switch is on here, the talk switch is not
    assert "pin-reply" in why and "ask-team" not in why
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins,talk")
    both = hooks.near_miss_why(cmd, world.laptop)
    assert "pin-reply" in both and "ask-team" in both


def test_with_the_switch_off_nothing_is_told_or_recorded_and_the_command_says_so(world, ups, pins_off):
    with_task(world, ups)
    pic = a_picture(world)
    pid = a_pin(world, pic, to=[agent_id(world)])
    assert step(world) is None
    assert heard_pins(world, agent_id(world)) == []
    done = run_reply(world, pid)
    assert done.returncode == 1 and done.stdout == "" and done.stderr == f"error: {hooks.PIN_REPLY_OFF}\n"
    assert replies(world) == []


def test_record_mode_and_an_inner_helper_hear_nothing(world, ups):
    with_task(world, ups)
    pic = a_picture(world)
    a_pin(world, pic, to=[agent_id(world)])
    assert step(world, mode="record") is None
    assert heard_pins(world, agent_id(world)) == []


# ---- the reply --------------------------------------------------------------------------------

def test_pin_reply_records_a_reply_from_the_helper_after_it_heard_the_pin(world, ups):
    with_task(world, ups)
    pic = a_picture(world)
    pid = a_pin(world, pic, to=[agent_id(world)])
    early = run_reply(world, pid)  # not heard yet
    assert early.returncode == 1 and "has not heard" in early.stderr and replies(world) == []
    step(world)
    done = run_reply(world, pid)
    assert done.returncode == 0, done.stderr
    assert done.stdout == hooks.PIN_REPLY_DONE + "\n" and done.stderr == ""
    [r] = replies(world)
    assert r["agent"] == agent_id(world) and r["pin"] == pid and r["words"] == "moved it above the keyboard row"


def test_pin_reply_refuses_an_empty_reply_one_over_500_and_a_pin_the_helper_never_heard(world, ups):
    with_task(world, ups)
    pic = a_picture(world)
    pid = a_pin(world, pic, to=[agent_id(world)])
    step(world)
    empty = run_reply(world, pid, "   ")
    assert empty.returncode == 1 and "empty" in empty.stderr
    ok500 = run_reply(world, pid, "x" * 500)
    assert ok500.returncode == 0, ok500.stderr
    assert len(replies(world)[0]["words"]) == 500
    long = run_reply(world, pid, "y" * 501)
    assert long.returncode == 1 and "501 characters" in long.stderr and len(replies(world)) == 1
    strange = run_reply(world, "pin-laptop-0000000000000000")
    assert strange.returncode == 1 and "has not heard" in strange.stderr


def test_pin_reply_in_record_mode_says_it_is_recorded_and_nothing_is_shown_back(world, ups):
    with_task(world, ups)
    hooks.install_one(folder_of(world), world.laptop, JONATHAN, "record")
    pic = a_picture(world)
    pid = a_pin(world, pic, to=[agent_id(world)])
    # a record-mode session tells nothing, so the hearing is written the way the hook would: through the pins' own write
    pins.record_heard(world.laptop, agent=agent_id(world), pin=pid)
    done = run_reply(world, pid)
    assert done.returncode == 0, done.stderr
    assert done.stdout == hooks.PIN_REPLY_RECORD_ONLY + "\n"
    assert len(replies(world)) == 1


# ---- the exact command the guard lets through --------------------------------------------------

def test_the_pin_reply_command_the_note_prints_is_the_form_the_guard_passes(world):
    cmd = hooks.pin_reply_command(world.laptop, "pin-laptop-abc", SESSION)
    assert hooks.PIN_REPLY_FORM.match(cmd) and hooks.helper_form(cmd, world.laptop)
    assert not hooks.PIN_REPLY_FORM.match(cmd + "; echo hi")
    assert hooks.near_miss_why(cmd + " | cat", world.laptop)  # looks like one, is not the strict form


def test_a_codex_helper_hears_a_pin_and_its_hook_does_the_pin_reply_command(world, ups):
    codex_begin(world, ups, claim=CHOICE_MATCH)
    codex_agent = hooks.agent_item_id("laptop", CS)
    pic = a_picture(world)
    pid = a_pin(world, pic, to=[codex_agent])
    out, code, err = chook(world, "UserPromptSubmit", extra={"prompt": "go"})
    assert code == 0, err
    text = out["hookSpecificOutput"]["additionalContext"]
    assert WORDS in text and path_in(text).endswith(f"{HASH}.png")
    assert f"pin-reply --copy {world.laptop} --pin {pid} --session {CS}" in text
    assert heard_pins(world, codex_agent) == [pid]
    cmd = (f"PYTHONPATH={hooks.Path(hooks.__file__).resolve().parents[1]} {sys.executable} -m gatekeeper.hooks pin-reply "
           f"--copy {world.laptop} --pin {pid} --session {CS} \"moved it above the keyboard row\"")
    assert hooks.helper_form(cmd, world.laptop)
    out, code, err = chook(world, "PreToolUse", extra=bash(cmd))
    assert code == 0, err
    shown, rc = printed(out)
    assert rc == 0 and shown == hooks.PIN_REPLY_DONE + "\n"
    [r] = replies(world)
    assert r["agent"] == codex_agent and r["pin"] == pid
    other = chook(world, "PreToolUse", extra=bash(cmd.replace(CS, "other-session")))[0]
    assert other["hookSpecificOutput"]["permissionDecision"] == "deny"  # a command naming another session is not run


# ---- the wake ---------------------------------------------------------------------------------

def test_the_waiter_wakes_an_idle_claude_helper_on_a_pin_and_the_next_hook_records_it_heard(world, ups, monkeypatch, tmp_path):
    kit = tmp_path / "waiter-kit.env"  # the waiter re-reads its mode in the kit file the launcher names; with none it ends
    kit.write_text("RELATE_MODE='tell'\n", encoding="utf-8")
    monkeypatch.setenv(hooks.KIT_ENV, str(kit))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ATTENDED", raising=False)
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "pins,wake")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins,wake")
    monkeypatch.setattr(hooks, "WAKE_POLL", 0.2)
    monkeypatch.setattr(hooks, "WAKE_START_GRACE", 0.5)
    with_task(world, ups)
    pic = a_picture(world)
    got = []
    data = {"session_id": SESSION, "cwd": str(folder_of(world)), "hook_event_name": "Stop"}
    t = threading.Thread(target=lambda: got.append(hooks.wait_for(world.laptop, "tell", JONATHAN, data, timeout=20)))
    t.start()
    time.sleep(0.8)
    assert not got  # nothing to hear: it waits
    pid = a_pin(world, pic, to=[agent_id(world)])
    t.join(30)
    assert got and got[0] and WORDS in got[0] and path_in(got[0]).endswith(f"{HASH}.png")
    assert got[0].endswith(hooks.WAKE_PINS)
    assert heard_pins(world, agent_id(world)) == []  # printed, not yet confirmed
    assert WORDS not in (step(world, prompt="x") or "")  # the next hook confirms and tells nothing again
    assert heard_pins(world, agent_id(world)) == [pid]


def test_the_codex_wake_candidates_and_keys_include_a_pin_until_the_hook_has_told_it(world, ups, fake, monkeypatch):
    wake_on(monkeypatch, "wake,pins")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins,wake")
    up = begun(world, ups)
    codex_agent = hooks.agent_item_id("laptop", CS)
    pic = a_picture(world)
    pid = a_pin(world, pic, to=[codex_agent])
    queued = calls_after(fake, 1, "a queue call")
    assert queued[0][:4] == ["-c", "check_for_update_on_startup=false", "queue", "--thread"]
    woken = wait_for(lambda: json.dumps(woken_file(world)) != "{}" and woken_file(world), "the wake file written")  # saved just after the call
    assert f"pin:{pid}" in json.dumps(woken)
    c = {"agent": codex_agent, "versions": [], "overturns": [], "handouts": [], "pins": [pid]}
    assert codexwake.keys_of(c, None) == []  # the session's state is unknown: nothing is known to be unheard
    assert codexwake.keys_of(c, {"agents": {"main": {"told_pins": []}}}) == [f"pin:{pid}"]
    assert codexwake.keys_of(c, {"agents": {"main": {"told_pins": [pid]}}}) == []
    up.stop()

