"""The note command and its statement in the hooks (docs/hooks.md, docs/research.md): `hooks.py note` and
`note-link` record what `python -m gatekeeper.research` records, the session-start text states the
command where it can work, and the stop-mode guard passes exactly one such command. Against a real
running `up` in temporary folders, with the fixtures of `test_hooks.py` and `test_say_back.py`."""

import json
import re
import subprocess
import sys
import time

import pytest

from gatekeeper import alreadybuilt, demotests, giveback, handoutheard, hooks, keys, notesrecords, design, partreport, pins, productdrawing, questionhooks, research, room, runchange, signins, taking, talkrecords
from gatekeeper.copy import Copy, install_slip
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, JONATHAN, b64, first, second
from test_hooks import (CHOICE_DRAG, CHOICE_MATCH, SESSION, agent_id, claim, context, folder_of, hook,  # noqa: F401
                        rows, sign, start, started, stopped_helper, world, write_tool)

SESSION_B = "33333333-aaaa-bbbb-cccc-444444444444"
STATEMENT = ("Something read for this project (a page, a thread, a talk, another team's entry) is saved for "
             "the whole team as a research note, with what it supports, contradicts or concerns, by running the "
             "command below. Pasted or copied text is saved to a file first and the file passed with --text-file FILE; "
             "for a web page, its web address goes in --address URL instead of --text-file. An --address is a web "
             "address or a short label, never an id: ")


def notes(world):
    return rows(world, "MATCH (n:ResearchNote) RETURN n.id AS id, n.title AS title, n.address AS address ORDER BY n.id")


def note_cmd(world, sub, *args, session=SESSION, env=None):
    return subprocess.run(
        [sys.executable, "-m", "gatekeeper.hooks", sub, "--copy", str(world.laptop),
         *(["--session", session] if session else []), *args],
        capture_output=True, text=True, cwd=folder_of(world), env={**ENV, **(env or {})}, timeout=120)


def statement_lines(text):
    return [line for line in text.splitlines() if line.startswith(STATEMENT)]


def guard(world, cmd, mode="stop"):
    out, _, _ = hook(world, "PreToolUse", mode, extra={"tool_name": "Bash", "tool_input": {"command": cmd}})
    return out


def denied(out):
    return out and out["hookSpecificOutput"]["permissionDecision"] == "deny"


# ---- the slip lines ----------------------------------------------------------------------------

def test_the_helper_slip_lines_are_the_hooks_own_then_the_research_lines_then_the_demo_tests_lines_then_the_built_lines():
    lines = hooks.SLIP_LINES
    assert lines[:len(hooks._HOOK_SLIP_LINES)] == hooks._HOOK_SLIP_LINES
    assert lines[len(hooks._HOOK_SLIP_LINES):] == handoutheard.SLIP_LINES + research.SLIP_LINES + talkrecords.SLIP_LINES + demotests.SLIP_LINES + alreadybuilt.SLIP_LINES + room.SLIP_LINES + taking.SLIP_LINES + runchange.SLIP_LINES + signins.SLIP_LINES + giveback.SLIP_LINES + notesrecords.SLIP_LINES + pins.SLIP_LINES + productdrawing.SLIP_LINES + partreport.SLIP_LINES + design.SLIP_LINES   # the work list's lines, then the Notes lines, pins', the product drawing's and the part reports', come last
    assert lines.index("link SaidBack OF Version") < lines.index("add Session (session, reach, folder)")   # the existing lines come first, then the session and decided ones
    raise_lines = [line for line, _ in questionhooks.RAISE_LINES]
    assert list(hooks._HOOK_SLIP_LINES[-len(raise_lines):]) == raise_lines   # the raise lines end the hook's own
    ask_end = len(hooks._HOOK_SLIP_LINES) - len(raise_lines)
    assert lines[ask_end - 4] == "link Decided ABOUT Work"   # then the three Ask lines
    assert lines[ask_end - 1] == "link Ask ABOUT Work"
    assert len(set(lines)) == len(lines)


def test_the_hooks_program_runs_as_main_with_the_note_commands_known():
    done = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "note", "--help"], capture_output=True, text=True,
                          env=ENV, timeout=60)
    assert done.returncode == 0 and "--summary" in done.stdout, done.stderr
    done = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "note-link", "--help"], capture_output=True,
                          text=True, env=ENV, timeout=60)
    assert done.returncode == 0 and "--note" in done.stdout, done.stderr


# ---- the sub-commands ---------------------------------------------------------------------------

def test_the_hooks_note_command_records_a_note_end_to_end_and_note_link_adds_to_it(world, ups):
    started(world, ups)
    done = note_cmd(world, "note", "--title", "One thing working", "--summary", "A thread: one feature done well.",
                    "--address", "https://example.org/thread", "--supports", CHOICE_MATCH, "--concerns", CHOICE_DRAG)
    assert done.returncode == 0, done.stderr
    [row] = notes(world)
    assert row["id"] == research.note_item_id("laptop", agent_id(world), "https://example.org/thread", "One thing working")
    assert done.stdout.splitlines()[0] == f'Recorded note {row["id"]}: "One thing working" (4 of 4 steps accepted)'
    noted = rows(world, "MATCH (a:Agent {id: $a})-[:NOTED]->(n:ResearchNote) RETURN n.id AS id", a=agent_id(world))
    assert noted == [{"id": row["id"]}]
    linked = note_cmd(world, "note-link", "--note", row["id"], "--contradicts", "idea-laptop-i1")
    assert linked.returncode == 0, linked.stderr
    assert linked.stdout.splitlines()[0].startswith(f'Linked note {row["id"]}: "One thing working" (1 of 1 steps accepted)')
    assert rows(world, "MATCH (:ResearchNote)-[:CONTRADICTS]->(i:Idea) RETURN i.id AS id") == [{"id": "idea-laptop-i1"}]


def test_the_two_front_doors_print_the_same_words_and_exit_codes(world, ups):
    started(world, ups)
    args = ["--title", "T", "--summary", "S", "--address", "a", "--supports", CHOICE_MATCH]
    via_hooks = note_cmd(world, "note", *args)
    again_hooks = note_cmd(world, "note", *args)
    direct = subprocess.run([sys.executable, "-m", "gatekeeper.research", "note", "--copy", str(world.laptop),
                             "--session", SESSION, *args], capture_output=True, text=True, cwd=folder_of(world),
                            env=ENV, timeout=120)
    assert via_hooks.returncode == 0 and again_hooks.returncode == direct.returncode == 1
    assert again_hooks.stderr == direct.stderr and "already recorded" in direct.stderr
    bad_hooks = note_cmd(world, "note", "--title", "", "--summary", "S", "--address", "a")
    bad_direct = subprocess.run([sys.executable, "-m", "gatekeeper.research", "note", "--copy", str(world.laptop),
                                 "--session", SESSION, "--title", "", "--summary", "S", "--address", "a"],
                                capture_output=True, text=True, cwd=folder_of(world), env=ENV, timeout=120)
    assert bad_hooks.returncode == bad_direct.returncode == 1 and bad_hooks.stderr == bad_direct.stderr
    assert len(notes(world)) == 1


def test_a_note_command_without_a_running_gatekeeper_records_nothing_and_says_so(world, ups):
    done = note_cmd(world, "note", "--title", "T", "--summary", "S", "--address", "a")
    assert done.returncode == 1 and done.stderr.startswith("error: ") and "Traceback" not in done.stderr


# ---- the statement ------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", ("tell", "stop"))
def test_session_start_states_the_note_command_after_the_line_about_a_task(world, ups, mode):
    up, out = started(world, ups, mode)
    text = context(out)
    lines = text.splitlines()
    assert "A task is recorded by running:" in lines[0] and "-m gatekeeper.hooks claim" in lines[0]
    assert lines[1].startswith(STATEMENT) and len(statement_lines(text)) == 1
    command = lines[1][len(STATEMENT):]
    assert command == research.note_command(world.laptop, SESSION)
    assert f"--session {SESSION} " in command and "-m gatekeeper.hooks note " in command
    assert hooks.NOTE_FORM.match(command.replace("--title", "--title"))
    sentence = lines[1][:len(STATEMENT)]
    assert not re.search(r"\b(please|must|should|you|your|shall)\b", sentence, re.I)


def test_the_statement_is_given_at_session_start_only_and_the_command_runs_as_written(world, ups):
    started(world, ups)
    out, _, _ = hook(world, "UserPromptSubmit", "tell", extra={"prompt": "x"})
    assert out is None or STATEMENT not in context(out)
    out, _, _ = hook(world, "SessionStart", "tell", session=SESSION_B, extra={"source": "startup"})
    line = statement_lines(context(out))[0]
    command = line[len(STATEMENT):].replace('"title"', '"From the context"').replace('"one-line summary"', '"read"') \
        .replace("--text-file FILE", "--address https://example.org/x").replace("--supports ID", f"--supports {CHOICE_MATCH}")
    done = subprocess.run(command, shell=True, capture_output=True, text=True, cwd=folder_of(world), env=ENV, timeout=120)
    assert done.returncode == 0, done.stderr
    [row] = notes(world)
    assert row["title"] == "From the context"
    assert rows(world, "MATCH (a:Agent {id: $a})-[:NOTED]->(n:ResearchNote) RETURN n.id AS id",
                a=agent_id(world, SESSION_B)) == [{"id": row["id"]}]


def test_record_mode_says_nothing_about_notes(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    out, _, _ = hook(world, "SessionStart", "record", extra={"source": "startup"})
    assert out is None or STATEMENT not in json.dumps(out)


def test_an_inner_helper_is_given_the_statement_and_its_note_records_under_the_session_agent(world, ups):
    started(world, ups)
    out, _, _ = hook(world, "SessionStart", "tell", session=SESSION,
                     extra={"source": "startup", "agent_id": "inner-1", "agent_type": "reviewer"})
    [line] = statement_lines(context(out))
    assert f"--session {SESSION} " in line
    done = subprocess.run(
        line[len(STATEMENT):].replace('"title"', '"By an inner helper"').replace('"one-line summary"', '"s"')
        .replace("--text-file FILE", "--address x").replace("--supports ID", f"--supports {CHOICE_MATCH}"),
        shell=True, capture_output=True, text=True, cwd=folder_of(world), env=ENV, timeout=120)
    assert done.returncode == 0, done.stderr
    assert rows(world, "MATCH (a:Agent {id: $a})-[:NOTED]->(:ResearchNote) RETURN a.id AS id",
                a=agent_id(world)) == [{"id": agent_id(world)}]


def test_a_stopped_helper_in_stop_mode_is_told_no_command_it_cannot_run(world, ups):
    stopped_helper(world, ups, "stop")
    out, _, _ = hook(world, "SessionStart", "stop", session=SESSION, extra={"source": "resume"})
    assert STATEMENT not in context(out)
    out, _, _ = hook(world, "SessionStart", "tell", session=SESSION, extra={"source": "resume"})
    assert len(statement_lines(context(out))) == 1   # nothing refuses a call in tell mode


def test_the_context_limit_still_holds_with_the_statement(world, ups):
    up, _ = started(world, ups)
    assert claim(world, CHOICE_MATCH, "m").returncode == 0
    for n in range(7):
        sign(world, up, first(version=f"version-laptop-w{n}", idea=f"idea-laptop-j{n}",
                              sentence=f"{n} " + "long words " * 130,
                              adds=[(f"choice-laptop-c{n}", f"version-laptop-w{n}", f"c{n}")]))
    seen = 0
    for n in range(9):
        out, _, _ = hook(world, "SessionStart", "tell", session=f"sess-{n}", extra={"source": "startup"})
        text = context(out)
        assert len(text) < hooks.CONTEXT_MAX, len(text)
        assert len(statement_lines(text)) == 1
        seen += 1
    assert seen == 9


def in_process(world, monkeypatch, strip=False, old_reads=False, mode="tell"):
    """One session start in this process, so the answers of `up` can be changed on the way."""
    real = hooks.client.call

    def call(copy_dir, request, timeout=2.0):
        if old_reads and request.get("op") in ("unheard", "start"):
            return {"ok": False, "error": f"unknown op {request['op']!r}"}
        answer = real(copy_dir, request, timeout=timeout)
        if strip and isinstance(answer, dict):
            answer.pop("notes", None)
        return answer
    monkeypatch.setattr(hooks.client, "call", call)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    data = {"session_id": SESSION_B, "cwd": str(folder_of(world)), "hook_event_name": "SessionStart", "source": "startup"}
    out = hooks.run_hook(world.laptop, mode, JONATHAN, json.dumps(data))
    return context(out) if out else ""


def test_the_answers_of_up_say_whether_the_helper_may_note(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    for op in ("start", "unheard"):
        answer = up.call({"op": op, "agent": agent_id(world), "person": None, "all": False})
        assert answer["ok"] and answer["notes"] is True and answer["say_back"] is True


def test_a_helper_slip_without_the_note_lines_gets_no_statement(world, ups):
    lines = "".join(f'  "{a}",\n' for a in hooks._HOOK_SLIP_LINES)
    data = (f'helper = "{L}"\nversion = 3\nkey = "{b64(world.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{lines}]\n").encode()
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    up = start(world, ups)
    sign(world, up, first())
    answer = up.call({"op": "start", "agent": agent_id(world), "person": None, "all": False})
    assert answer["notes"] is False and answer["say_back"] is True
    out, _, _ = hook(world, "SessionStart", "tell", extra={"source": "startup"})
    assert STATEMENT not in context(out) and "-m gatekeeper.hooks claim" in context(out)


@pytest.mark.parametrize("missing", ("add ResearchNote (title, summary, address, sha256, read, at)",
                                     "link Agent NOTED ResearchNote"))
def test_each_slip_line_the_command_needs_is_needed_for_the_statement(world, ups, missing):
    lines = "".join(f'  "{a}",\n' for a in hooks.SLIP_LINES if a != missing)
    data = (f'helper = "{L}"\nversion = 3\nkey = "{b64(world.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{lines}]\n").encode()
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    up = start(world, ups)
    sign(world, up, first())
    out, _, _ = hook(world, "SessionStart", "tell", extra={"source": "startup"})
    assert STATEMENT not in context(out)


def test_an_older_up_or_the_read_only_fallback_decides_from_the_kinds_file(world, ups, monkeypatch):
    up = start(world, ups)
    sign(world, up, first())
    assert STATEMENT in in_process(world, monkeypatch, strip=True)           # `up` sends no flag: the kinds file says yes
    assert STATEMENT in in_process(world, monkeypatch, old_reads=True)       # the read-only server: the kinds file says yes
    monkeypatch.setattr(research, "kinds_allow_notes", lambda kinds: False)
    assert STATEMENT not in in_process(world, monkeypatch, strip=True)       # the kinds file says no: nothing said
    monkeypatch.setattr(hooks, "_kinds", lambda copy: (_ for _ in ()).throw(OSError("unreadable")))
    assert STATEMENT not in in_process(world, monkeypatch, strip=True)       # unreadable: nothing said, safer than untrue


# ---- the stop-mode guard ------------------------------------------------------------------------

HEAD = "PYTHONPATH='/a b/src' '/a b/venv/bin/python' -m gatekeeper.hooks "


def test_the_guard_passes_exactly_one_note_or_note_link_command(world, ups):
    start(world, ups)
    head = f"python -m gatekeeper.hooks note --copy {world.laptop} --session {SESSION} "
    for tail in ('--title "A thread" --summary "one feature; done well (a talk)" --address https://example.org/a',
                 "--title 'it'\"'\"'s' --summary 'a; b | c $x `y` (z) > w \\ q' --address x --supports id-1 id-2",
                 '--title "two\nlines" --summary s --address x'):
        assert guard(world, head + tail) is None, tail
        assert hooks.NOTE_FORM.match(head + tail), tail
    link = f"python -m gatekeeper.hooks note-link --copy {world.laptop} --session {SESSION} --note n-1 --supports a b"
    assert guard(world, link) is None and hooks.NOTE_FORM.match(link)
    for bad in (head + '--title "ok" ; rm x', head + '--title "a $(id)"', head + '--title "a `id`"',
                head + '--title "a \\" b"', head + "--title (Account)", head + "--title a;b",
                head + '--title "ok" > f', head + "--title 'a' | cat", head + '--title "ok"\nrm x',
                link + " ; echo hi", link + " && true"):
        assert denied(guard(world, bad)), bad
        assert not hooks.NOTE_FORM.match(bad), bad


def test_a_note_near_miss_is_refused_with_its_own_reason_naming_note(world, ups):
    start(world, ups)
    for sub in ("note", "note-link"):
        out = guard(world, f"python -m gatekeeper.hooks {sub} --copy {world.laptop} --title \"it costs $5\"")
        assert denied(out)
        reason = out["hookSpecificOutput"]["permissionDecisionReason"]
        assert "note" in reason and "not one the hooks pass" in reason and "double-quoted string" in reason
        assert "hook settings or the copy folder" not in reason


@pytest.mark.parametrize("sub", ("note", "note-link"))
def test_a_second_command_never_rides_in_the_prefix_of_a_note(sub):
    form = hooks.NOTE_FORM
    assert form.match('X="a;b" python -m gatekeeper.hooks %s --copy C --title "x"' % sub)   # quoted: one value
    for case in ("PYTHONPATH=x;echo${IFS}{}>.claude/settings.local.json; /x/python -m gatekeeper.hooks %s --copy C",
                 'X=$(echo hi) python -m gatekeeper.hooks %s --copy C --title "x"',
                 'true;echo hi;python -m gatekeeper.hooks %s --copy C --title "x"',
                 "X=`id` python -m gatekeeper.hooks %s --copy C --title \"x\"",
                 'X=1\nid\npython -m gatekeeper.hooks %s --copy C --title "x"'):
        assert not form.match(case % sub), case % sub
    assert not form.match("python -m gatekeeper.hooks notes --copy C")
    assert not form.match("python -m gatekeeper.hooks note-linked --copy C")


@pytest.mark.parametrize("copy_dir", ("/tmp/copy", "/a b/copy", "/it's/a copy"))
def test_the_commands_the_hooks_state_pass_their_own_guard(copy_dir):
    assert hooks.NOTE_FORM.match(research.note_command(copy_dir, SESSION))
    assert hooks.NOTE_FORM.match(research.note_link_command(copy_dir, SESSION))
    assert hooks.NOTE_FORM.match(HEAD + "note --copy '/a b/c' --session s --title 'x; y' --summary \"(z)\" --address a")


def test_a_command_over_the_cap_never_matches_the_note_form_and_is_checked_quickly(world, ups):
    start(world, ups)
    head = f"python -m gatekeeper.hooks note --copy {world.laptop} --title "
    for cmd in (head + '"' + "a" * 100_000 + '"', "X=" + "python" * 20_000 + " " + head + '"x"'):
        began = time.monotonic()
        assert denied(guard(world, cmd)) or guard(world, cmd) is None   # the hook answers; it never hangs
        assert time.monotonic() - began < 20
        assert not (len(cmd) <= hooks.FORM_MAX and hooks.NOTE_FORM.match(cmd))


def test_a_stopped_helper_is_refused_every_call_a_note_included(world, ups):
    stopped_helper(world, ups, "stop")
    cmd = research.note_command(world.laptop, SESSION).replace("ID", CHOICE_MATCH)
    out = guard(world, cmd)
    assert denied(out)
    reason = out["hookSpecificOutput"]["permissionDecisionReason"]
    assert "Stop." in reason and "not one the hooks pass" not in reason


def test_in_stop_mode_a_helper_that_carries_on_may_run_the_stated_command(world, ups):
    started(world, ups, "stop")
    cmd = research.note_command(world.laptop, SESSION)
    assert guard(world, cmd) is None
    # the sentence, run for real from the guard's own answer, records the note
    done = note_cmd(world, "note", "--title", "T", "--summary", "S", "--address", "a")
    assert done.returncode == 0, done.stderr


def test_the_statement_shows_the_pasted_text_form_first_and_the_web_address_form(world, ups):
    _, out = started(world, ups, "tell")[:2]
    [line] = statement_lines(context(out))
    assert line.index("--text-file FILE") < line.index("--address URL")
    assert "never an id" in line and line.endswith("--text-file FILE --supports ID")
