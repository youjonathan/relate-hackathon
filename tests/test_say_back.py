"""Say it back (docs/hooks.md, "Saying it back"): a helper that has heard a version records one
line of its own about it. Against a real running `up`, with the fixtures of `test_hooks.py`.

A helper's line goes to people only: no hook ever passes it to another helper."""

import json
import re
import subprocess
import sys

import pytest

from gatekeeper import hooks, keys
from gatekeeper.copy import Copy, install_slip
from gatekeeper.gatekeeper import Gatekeeper  # noqa: F401
from gatekeeper.store import same_snapshot  # noqa: F401
from gatekeeper.sync import sync
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import World, first, second, b64, L, C, JONATHAN
from test_hooks import (CHOICE_DRAG, CHOICE_MATCH, SESSION, agent_id, claim, context, folder_of, hook,  # noqa: F401
                        heard_versions, rows, sign, start, started, stopped_helper, world, write_tool)

V2 = "version-laptop-v2"
SESSION_B = "33333333-aaaa-bbbb-cccc-444444444444"
SESSION_C = "55555555-aaaa-bbbb-cccc-666666666666"


def say(world, version, line, session=SESSION, folder=None, env=None, args=None):
    folder = folder or folder_of(world)
    return subprocess.run(
        [sys.executable, "-m", "gatekeeper.hooks", "say-back", "--copy", str(world.laptop), "--version", version,
         "--session", session, *(args or []), line], capture_output=True, text=True, cwd=folder,
        env={**ENV, **(env or {})}, timeout=120)


def said(world, session=SESSION):
    return rows(world, "MATCH (a:Agent {id: $a})-[:SAID]->(s:SaidBack)-[:OF]->(v:Version) "
                       "RETURN s.id AS id, s.line AS line, s.at AS at, v.id AS version", a=agent_id(world, session))


def every_saidback(world):
    return rows(world, "MATCH (s:SaidBack) RETURN s.id AS id, s.line AS line")


def heard_v2(world, ups, mode="tell"):
    """A helper that took a task, with version 2 signed and heard at its next step."""
    up = stopped_helper(world, ups, mode)
    out, _, _ = hook(world, "PostToolUse", mode, extra=write_tool(folder_of(world) / "more.py"))
    assert V2 in context(out)
    assert V2 in heard_versions(world)
    return up


# ---- the command -----------------------------------------------------------------------------

def test_a_helper_that_heard_a_version_records_its_line(world, ups):
    heard_v2(world, ups)
    done = say(world, V2, "Laptop link copies go by keyboard only; I am taking the saver link out.")
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == ('Recorded for version-laptop-v2: "Laptop link copies go by keyboard only; I am taking '
                                   'the saver link out." (3 of 3 steps accepted)')
    [row] = said(world)
    assert row["line"] == "Laptop link copies go by keyboard only; I am taking the saver link out."
    assert row["version"] == V2 and row["at"].endswith("Z")  # the gatekeeper sets the time
    assert row["id"] == hooks.said_item_id("laptop", agent_id(world), V2)


def test_the_command_finds_its_session_from_the_environment_and_from_the_newest_in_the_folder(world, ups):
    heard_v2(world, ups)
    done = subprocess.run(
        [sys.executable, "-m", "gatekeeper.hooks", "say-back", "--copy", str(world.laptop), "--version", V2, "by newest"],
        capture_output=True, text=True, cwd=folder_of(world), env=ENV, timeout=120)
    assert done.returncode == 0, done.stderr
    assert [r["line"] for r in said(world)] == ["by newest"]


def test_a_version_not_heard_gets_no_line(world, ups):
    up, _ = started(world, ups)
    assert claim(world, CHOICE_DRAG, "alerts").returncode == 0
    sign(world, up, second())  # signed, but this helper has not had a step since
    done = say(world, V2, "I think this changes little.")
    assert done.returncode == 1
    assert "This helper has not heard version-laptop-v2, so no line was recorded for it." in done.stderr
    assert every_saidback(world) == []


def test_a_down_gatekeeper_records_nothing_and_notes_nothing(world, ups):
    up = heard_v2(world, ups)
    assert up.stop() == 0
    done = say(world, V2, "A line while the gatekeeper is away.")
    assert done.returncode == 1
    assert "All-Nighter is not running, so the line was not recorded." in done.stderr
    assert not (world.laptop / "pending.jsonl").exists()


def test_an_empty_line_and_a_line_over_the_limit_are_refused(world, ups):
    heard_v2(world, ups)
    for bad, word in (("", "empty"), (" \n\t\x01 \u2028 ", "empty"), ("x" * (hooks.SAID_MAX + 1), "longer than")):
        done = say(world, V2, bad)
        assert done.returncode == 1 and word in done.stderr, (bad, done.stderr)
        assert len(done.stderr.strip().splitlines()) == 1
    assert every_saidback(world) == []
    ok = say(world, V2, "y" * hooks.SAID_MAX)  # exactly the limit is fine
    assert ok.returncode == 0, ok.stderr


def test_line_breaks_and_control_characters_are_folded_into_one_line(world, ups):
    heard_v2(world, ups)
    done = say(world, V2, "one\ntwo\r\n\x01three\x85four\u2028five\u2029  six\t\tseven ")
    assert done.returncode == 0, done.stderr
    assert [r["line"] for r in said(world)] == ["one two three four five six seven"]
    assert hooks.said_line("a\x85b\u2028c\u2029d\x07e\n\n f ") == "a b c d e f"
    assert hooks.said_line(None) == ""


def test_a_second_line_for_the_same_version_is_refused_and_the_first_stays(world, ups):
    heard_v2(world, ups)
    assert say(world, V2, "my first reading").returncode == 0
    done = say(world, V2, "my second reading")
    assert done.returncode == 1
    assert "A line for version-laptop-v2 is already recorded for this helper; it stays as it was." in done.stderr
    assert [r["line"] for r in said(world)] == ["my first reading"]
    assert len(every_saidback(world)) == 1


def test_a_helper_slip_without_the_say_back_lines_is_refused_with_a_plain_reason(world, ups):
    lines = "".join(f'  "{a}",\n' for a in hooks.SLIP_LINES if "SaidBack" not in a)
    data = (f'helper = "{L}"\nversion = 3\nkey = "{b64(world.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{lines}]\n").encode()
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    heard_v2(world, ups)
    done = say(world, V2, "A line the slip does not allow.")
    assert done.returncode == 1
    err = done.stderr.strip()
    assert err.startswith("error: All-Nighter did not take the line") and "SaidBack" in err, err
    assert "Traceback" not in err and every_saidback(world) == []


def test_an_older_running_gatekeeper_is_read_through_the_read_only_server(world, ups, monkeypatch):
    """A running `up` that answers "unknown op" for `heard`: one plain line asks for a restart and
    the line is still recorded after reading the graph another way."""
    heard_v2(world, ups)
    real = hooks.client.call

    def old_up(copy_dir, request, timeout=2.0):
        if request.get("op") == "heard":
            return {"ok": False, "error": "unknown op 'heard'"}
        return real(copy_dir, request, timeout=timeout)
    monkeypatch.setattr(hooks.client, "call", old_up)
    lines = hooks.say_back(world.laptop, V2, "through the old gatekeeper", folder_of(world), SESSION)
    assert lines[0].endswith("(3 of 3 steps accepted)")
    assert [r["line"] for r in said(world)] == ["through the old gatekeeper"]


# ---- the hooks say the command exists, as a fact ----------------------------------------------

STATEMENT = "This helper's own reading of this change, one line in its own words for the people on the team, is recorded by running: "


def statements(text):
    return [l for l in text.splitlines() if l.startswith(STATEMENT)]


def test_the_statement_follows_each_unheard_version_once_and_is_a_fact(world, ups):
    up, _ = started(world, ups)
    assert claim(world, CHOICE_MATCH, "matching").returncode == 0
    for n in range(3):
        sign(world, up, first(version=f"version-laptop-w{n}", idea=f"idea-laptop-j{n}", sentence=f"plan {n}",
                              adds=[(f"choice-laptop-c{n}", f"version-laptop-w{n}", f"c{n}")]))
    texts, texts_session = [], {}
    for event in ("SessionStart", "UserPromptSubmit", "PostToolUse"):
        # a fresh session each time, so each one hears all of them
        session = f"{event[:3].lower()}-{SESSION}"
        out, _, _ = hook(world, event, "tell", session=session, extra={"source": "startup", "prompt": "x"})
        texts.append(context(out))
        texts_session[id(texts[-1])] = session
    for text in texts:
        found = statements(text)
        assert len(found) == text.count("-m gatekeeper.hooks say-back") == 4, text
        for v in ("v1", "w0", "w1", "w2"):
            assert sum(f"--version version-laptop-{v} " in l for l in found) == 1
        for line in found:
            assert "--copy" in line and str(world.laptop) in line and line.endswith('"one line"')
            assert f"--session {texts_session[id(text)]} " in line
            sentence = line[: line.index("running:")]
            assert not re.search(r"\b(please|must|should|you|your|shall)\b", sentence, re.I)
            assert sentence.startswith("This helper's")
        # each statement is the last line of its version's block
        for block in text.split("\n\n"):
            if "A change is current: version" in block:
                assert block.splitlines()[-1].startswith(STATEMENT)
    print(statements(texts[0])[0])


def test_the_statement_command_runs_as_written(world, ups):
    heard_v2_session = stopped_helper(world, ups)
    # a second session of the same folder hears version 2 and reads the command from its context
    out, _, _ = hook(world, "SessionStart", "tell", session=SESSION_B, extra={"source": "startup"})
    line = statements(context(out))[0]
    assert f"--session {SESSION_B} " in line
    command = line.split("running: ", 1)[1].replace('"one line"', '"read from the context"')
    done = subprocess.run(command, shell=True, capture_output=True, text=True, cwd=folder_of(world),
                          env=ENV, timeout=120)  # no variable: the statement names the session
    assert done.returncode == 0, done.stderr
    assert [r["line"] for r in said(world, SESSION_B)] == ["read from the context"]
    assert heard_v2_session is not None


def test_record_mode_says_nothing_and_a_stopped_helpers_refusal_has_no_statement(world, ups):
    stopped_helper(world, ups, "stop")
    out, _, _ = hook(world, "PreToolUse", "stop", extra=write_tool(folder_of(world) / "y.py"))
    reason = out["hookSpecificOutput"]["permissionDecisionReason"]
    assert "say-back" not in reason and "recorded by running" not in reason
    out, _, _ = hook(world, "SessionStart", "record", session=SESSION_B, extra={"source": "startup"})
    assert out is None or "say-back" not in json.dumps(out)


def test_stop_mode_gives_the_statement_to_a_helper_that_carries_on(world, ups):
    up, _ = started(world, ups, "stop")
    assert claim(world, CHOICE_MATCH, "matching").returncode == 0
    sign(world, up, second())
    out, _, _ = hook(world, "PostToolUse", "stop", extra=write_tool(folder_of(world) / "ok.py"))
    assert len(statements(context(out))) == 1


def test_many_unheard_versions_with_the_statement_stay_under_the_limit(world, ups):
    up, _ = started(world, ups)
    assert claim(world, CHOICE_MATCH, "m").returncode == 0
    for n in range(7):
        sign(world, up, first(version=f"version-laptop-w{n}", idea=f"idea-laptop-j{n}", sentence=f"{n} " + "long words " * 130,
                              adds=[(f"choice-laptop-c{n}", f"version-laptop-w{n}", f"c{n}")]))
    seen = 0
    for _ in range(9):
        out, _, _ = hook(world, "UserPromptSubmit", extra={"prompt": "x"})
        if out is None:
            break
        text = context(out)
        assert len(text) < 9000, len(text)
        assert len(statements(text)) == text.count("A change is current: version")
        seen += len(statements(text))
    assert seen == 7


# ---- the stop-mode guard ----------------------------------------------------------------------

def test_the_guard_passes_exactly_one_say_back_command_and_nothing_else(world, ups):
    start(world, ups)
    one = f'python -m gatekeeper.hooks say-back --copy {world.laptop} --version {V2} "a line"'
    assert hook(world, "PreToolUse", "stop", extra={"tool_name": "Bash", "tool_input": {"command": one}})[0] is None
    refused = [one + "; rm x", f"rm x && {one}", one + " | cat", f"{one} `id`", one + "\nrm x", one + " > f"]
    for cmd in refused:
        out, _, _ = hook(world, "PreToolUse", "stop", extra={"tool_name": "Bash", "tool_input": {"command": cmd}})
        assert out["hookSpecificOutput"]["permissionDecision"] == "deny", cmd
        reason = out["hookSpecificOutput"]["permissionDecisionReason"]
        assert "not one the hooks pass" in reason or "hook settings or the copy folder" in reason


def test_a_stopped_helper_is_refused_every_call_a_say_back_included(world, ups):
    stopped_helper(world, ups, "stop")
    one = f'python -m gatekeeper.hooks say-back --copy {world.laptop} --version {V2} "a line"'
    out, _, _ = hook(world, "PreToolUse", "stop", extra={"tool_name": "Bash", "tool_input": {"command": one}})
    reason = out["hookSpecificOutput"]["permissionDecisionReason"]
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny" and "stops this helper" in reason
    assert "say-back" not in reason


# ---- nothing waits, and a line never reaches another helper -----------------------------------

def test_a_helper_that_never_writes_a_line_is_told_and_stopped_as_before(world, ups):
    stopped_helper(world, ups, "stop")
    out, _, _ = hook(world, "PreToolUse", "stop", extra=write_tool(folder_of(world) / "y.py"))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert heard_versions(world)[-1] == V2 and every_saidback(world) == []


def test_a_helpers_line_never_reaches_another_helper(world, ups, no_double_take_off):
    marker = "zq7-marker-5d1e"
    up, _ = started(world, ups)  # helper A (SESSION), version 1 signed
    assert claim(world, CHOICE_DRAG, "alert handles").returncode == 0
    for session, mode, choice in ((SESSION_B, "tell", CHOICE_MATCH), (SESSION_C, "stop", CHOICE_DRAG)):
        out, code, err = hook(world, "SessionStart", mode, session=session, extra={"source": "startup"})
        assert code == 0, err
        assert claim(world, choice, "other", session=session).returncode == 0
    sign(world, up, second())
    out, _, _ = hook(world, "PostToolUse", "tell", extra=write_tool(folder_of(world) / "a.py"))
    assert V2 in context(out)
    done = say(world, V2, f"My reading {marker}: saver goes.")
    assert done.returncode == 0, done.stderr
    assert [r["line"] for r in said(world)] == [f"My reading {marker}: saver goes."]

    outputs = []

    def run(event, mode, session, extra=None):
        out, code, err = hook(world, event, mode, session=session, extra=extra)
        assert code == 0 and marker not in err
        outputs.append(json.dumps(out))
        return out
    hear = run("PostToolUse", "tell", SESSION_B, write_tool(folder_of(world) / "b.py"))
    assert V2 in context(hear)  # B hears the signed change itself
    run("UserPromptSubmit", "tell", SESSION_B, {"prompt": "x"})
    run("SessionStart", "tell", SESSION_B, {"source": "resume"})
    denied = run("PreToolUse", "stop", SESSION_C, write_tool(folder_of(world) / "c.py"))
    assert denied["hookSpecificOutput"]["permissionDecision"] == "deny"
    run("PostToolUse", "stop", SESSION_C, write_tool(folder_of(world) / "c.py"))
    run("UserPromptSubmit", "stop", SESSION_C, {"prompt": "x"})
    for n in range(2):  # brand-new sessions: the start reads the whole graph
        for mode in ("tell", "stop"):
            run("SessionStart", mode, f"new{n}-{mode}-{SESSION}", {"source": "startup"})
            run("PostToolUse", mode, f"new{n}-{mode}-{SESSION}", write_tool(folder_of(world) / "n.py"))
    assert any(V2 in o for o in outputs)
    assert not any(marker in o for o in outputs)
    # A's own later steps do not carry it either
    out = run("PostToolUse", "tell", SESSION, write_tool(folder_of(world) / "a2.py"))
    assert out is None or marker not in json.dumps(out)


def test_the_read_operations_and_the_read_only_server_never_read_a_said_line(world, ups):
    up = heard_v2(world, ups)
    assert say(world, V2, "a private reading").returncode == 0
    agent = agent_id(world, SESSION_B)
    for op in ("unheard", "start"):
        answer = up.call({"op": op, "agent": agent, "person": None, "all": True})
        assert "private reading" not in json.dumps(answer)
    assert "private reading" not in json.dumps(hooks.read_view(world.laptop, agent, None, True))


# ---- sync ------------------------------------------------------------------------------------

def test_a_said_line_is_synced_to_the_other_copy_and_replayed_there(world, ups):
    # the cloud copy re-checks every helper record by slip and signature, so it holds the same slip
    lines = "".join(f'  "{a}",\n' for a in hooks.SLIP_LINES)
    data = (f'helper = "{L}"\nversion = 2\nkey = "{b64(world.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{lines}]\n").encode()
    install_slip(Copy.open(world.cloud), data, keys.sign(world.owner, data))
    up = heard_v2(world, ups)
    assert say(world, V2, "Laptop link by keyboard only.").returncode == 0
    assert up.call({"op": "sync"}, timeout=120)["ok"]
    cloud = world.open(world.cloud)
    outcomes = sync(cloud, world.shared)
    assert not [o for o in outcomes if o.outcome not in ("received",)], outcomes
    snap = cloud.snapshot()
    sid = hooks.said_item_id("laptop", agent_id(world), V2)
    [item] = [i for i in snap["items"] if i["id"] == sid]
    assert "SaidBack" in item["labels"] and item["fields"]["line"] == "Laptop link by keyboard only."
    links = {(a, t, b) for a, t, b, *_ in snap["links"]}
    assert (agent_id(world), "SAID", sid) in links and (sid, "OF", V2) in links


# ---- the guard forms (findings 1 and 2) -------------------------------------------------------

def guard(world, cmd, mode="stop"):
    out, _, _ = hook(world, "PreToolUse", mode, extra={"tool_name": "Bash", "tool_input": {"command": cmd}})
    return out


def test_punctuation_inside_a_quoted_line_passes_the_guard_and_outside_it_does_not(world, ups):
    start(world, ups)
    head = f"python -m gatekeeper.hooks say-back --copy {world.laptop} --version {V2} "
    for line in ('"Account sign-in is gone; I am taking the (Account) button out & it is $5"'.replace("$5", "5"),
                 '"(Account)"', "'a; b | c $x `y` (z) > w \\ q'", '"two\nlines"'):
        assert guard(world, head + line) is None, line
        assert hooks.SAY_BACK_FORM.match(head + line), line
    for bad in (head + '"ok" ; rm x', head + '"a $(id)"', head + '"a `id`"', head + '"a \\" b"',
                head + "(Account)", head + "a;b", head + '"ok" > f', head + "'a' | cat", head + '"ok"\nrm x'):
        out = guard(world, bad)
        assert out and out["hookSpecificOutput"]["permissionDecision"] == "deny", bad
        assert "not one the hooks pass" in out["hookSpecificOutput"]["permissionDecisionReason"]


CHAINED = ("PYTHONPATH=x;echo${IFS}{}>.claude/settings.local.json; /x/python -m gatekeeper.hooks %s --copy C --version v \"x\"",
           'X=$(echo hi) python -m gatekeeper.hooks %s --copy C --version v "x"',
           'true;echo hi;python -m gatekeeper.hooks %s --copy C --version v "x"',
           "X=`id` python -m gatekeeper.hooks %s --copy C --version v \"x\"",
           'X="a;$(id)" python -m gatekeeper.hooks %s --copy C --version v "x"',
           "/x/python;id -m gatekeeper.hooks %s --copy C --version v \"x\"",
           'X=1 /x/py$(id)thon -m gatekeeper.hooks %s --copy C --version v "x"',
           'X=1\nid\npython -m gatekeeper.hooks %s --copy C --version v "x"')


@pytest.mark.parametrize("sub", ("claim", "say-back"))
def test_a_second_command_never_rides_in_the_prefix(sub):
    form = hooks.CLAIM_FORM if sub == "claim" else hooks.SAY_BACK_FORM
    assert form.match('X="a;b" python -m gatekeeper.hooks %s --copy C --version v "x"' % sub)  # quoted: one value
    for case in CHAINED:
        assert not form.match(case % sub), case % sub


@pytest.mark.parametrize("copy_dir", ("/tmp/copy", "/a b/copy", "/it's/a copy"))
def test_the_commands_the_hooks_state_pass_their_own_guard(copy_dir):
    assert hooks.CLAIM_FORM.match(hooks.claim_command(copy_dir).replace("PART_ID", "choice-x"))
    assert hooks.SAY_BACK_FORM.match(hooks.say_back_command(copy_dir, "version-laptop-v2").replace("one line", "a; (b)"))
    assert hooks.SAY_BACK_FORM.match(f"PYTHONPATH='/a b/src' DO_NOT_TRACK=1 '/a b/venv/bin/python' -m gatekeeper.hooks "
                                     f"say-back --copy '/a b/c' --version v 'x; y'")
    assert hooks.CLAIM_FORM.match("PYTHONPATH='/a b/src' '/a b/venv/bin/python3.12' -m gatekeeper.hooks claim "
                                  "--copy '/a b/c' --choice p \"title\"")


# ---- a line half recorded can be finished (finding 3) -----------------------------------------

def test_a_half_recorded_line_is_finished_by_running_the_command_again(world, ups, monkeypatch):
    heard_v2(world, ups)
    real = hooks.client.call
    submits = []

    def stops_after_the_item(copy_dir, request, timeout=2.0):
        if request.get("op") == "submit":
            submits.append(request)
            if len(submits) == 2:
                raise hooks.GatekeeperDown("gone")
        return real(copy_dir, request, timeout=timeout)
    monkeypatch.setattr(hooks.client, "call", stops_after_the_item)
    with pytest.raises(hooks.HooksError, match="only partly recorded"):
        hooks.say_back(world.laptop, V2, "the half line", folder_of(world), SESSION)
    monkeypatch.setattr(hooks.client, "call", real)
    assert len(every_saidback(world)) == 1 and said(world) == []  # an item no link reaches
    done = say(world, V2, "the half line")
    assert done.returncode == 0, done.stderr
    assert "already recorded" not in done.stderr and "SAID and OF" in done.stdout
    [row] = said(world)
    assert row["line"] == "the half line" and row["version"] == V2
    again = say(world, V2, "the half line")  # now the item and both links were there
    assert again.returncode == 1 and "already recorded for this helper" in again.stderr
    assert len(every_saidback(world)) == 1 and len(said(world)) == 1


def test_a_line_missing_only_its_of_link_is_finished_too(world, ups, monkeypatch):
    heard_v2(world, ups)
    real = hooks.client.call
    submits = []

    def stops_after_the_said_link(copy_dir, request, timeout=2.0):
        if request.get("op") == "submit":
            submits.append(request)
            if len(submits) == 3:
                raise hooks.GatekeeperDown("gone")
        return real(copy_dir, request, timeout=timeout)
    monkeypatch.setattr(hooks.client, "call", stops_after_the_said_link)
    with pytest.raises(hooks.HooksError):
        hooks.say_back(world.laptop, V2, "nearly there", folder_of(world), SESSION)
    monkeypatch.setattr(hooks.client, "call", real)
    assert said(world) == []  # the app finds a line by its OF link
    done = say(world, V2, "nearly there")
    assert done.returncode == 0 and "OF link" in done.stdout, done.stderr
    assert [r["line"] for r in said(world)] == ["nearly there"]


# ---- the statement only where the command can work (findings 4, 5 and 6) ----------------------

def in_process(world, monkeypatch, event="UserPromptSubmit", mode="tell", session=SESSION, extra=None, strip_flag=False,
               old_reads=False):
    """One hook run in this process, so the answers of `up` can be changed on the way."""
    real = hooks.client.call

    def call(copy_dir, request, timeout=2.0):
        if old_reads and request.get("op") in ("unheard", "start"):
            return {"ok": False, "error": f"unknown op {request['op']!r}"}
        answer = real(copy_dir, request, timeout=timeout)
        if strip_flag and isinstance(answer, dict):
            answer.pop("say_back", None)
        return answer
    monkeypatch.setattr(hooks.client, "call", call)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    data = {"session_id": session, "cwd": str(folder_of(world)), "hook_event_name": event, "prompt": "x", **(extra or {})}
    out = hooks.run_hook(world.laptop, mode, JONATHAN, json.dumps(data))
    return context(out) if out else ""


def test_the_answers_of_up_say_whether_the_helper_may_record_a_line(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    for op in ("start", "unheard"):
        answer = up.call({"op": op, "agent": agent_id(world), "person": None, "all": False})
        assert answer["ok"] and answer["say_back"] is True
    unchanged = up.call({"op": "unheard", "agent": agent_id(world), "person": None, "all": False,
                         "since": answer["last_change"]})
    assert unchanged == {"ok": True, "last_change": answer["last_change"], "unchanged": True, "sessions": True,
                         "decided": True, "asks": True, "overturns": True}
    # a hook that reads again keeps the flag of the view it cached
    in_a_row = [hook(world, "UserPromptSubmit", "tell", extra={"prompt": "x"}) for _ in range(2)]
    assert all(code == 0 for _, code, _ in in_a_row)


def test_a_helper_slip_without_the_say_back_lines_gets_no_statement(world, ups):
    lines = "".join(f'  "{a}",\n' for a in hooks.SLIP_LINES if "SaidBack" not in a)
    data = (f'helper = "{L}"\nversion = 3\nkey = "{b64(world.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{lines}]\n").encode()
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    up = start(world, ups)
    sign(world, up, first())
    answer = up.call({"op": "start", "agent": agent_id(world), "person": None, "all": False})
    assert answer["say_back"] is False
    out, _, _ = hook(world, "SessionStart", "tell", extra={"source": "startup"})
    text = context(out)
    assert "A change is current: version" in text and "hooks say-back" not in text and statements(text) == []


@pytest.mark.parametrize("missing", ("add SaidBack (line, at)", "link Agent SAID SaidBack", "link SaidBack OF Version"))
def test_each_of_the_three_slip_lines_is_needed(world, ups, missing):
    lines = "".join(f'  "{a}",\n' for a in hooks.SLIP_LINES if a != missing)
    data = (f'helper = "{L}"\nversion = 3\nkey = "{b64(world.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{lines}]\n").encode()
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    up = start(world, ups)
    assert up.call({"op": "start", "agent": agent_id(world), "person": None, "all": False})["say_back"] is False


def test_an_older_up_or_the_read_only_fallback_decides_from_the_kinds_and_is_silent_when_unsure(world, ups, monkeypatch):
    from gatekeeper import kinds as kinds_mod
    up = start(world, ups)
    sign(world, up, first())
    # no flag in the answer: the copy's kinds file (it has SaidBack) says yes
    assert statements(in_process(world, monkeypatch, strip_flag=True, session="old-a"))
    # the read operations unknown to `up`: read through the read-only server, again by the kinds
    assert statements(in_process(world, monkeypatch, old_reads=True, session="old-b"))
    # kinds without SaidBack: no statement, though the facts are told
    monkeypatch.setattr(hooks, "_kinds", lambda copy_dir: kinds_mod.shop())
    for session, kw in (("old-c", {"strip_flag": True}), ("old-d", {"old_reads": True})):
        text = in_process(world, monkeypatch, session=session, **kw)
        assert "A change is current: version" in text and statements(text) == [] and "hooks say-back" not in text
    # a kinds file that cannot be read: unsure, so nothing
    def broken(copy_dir):
        raise OSError("unreadable")
    monkeypatch.setattr(hooks, "_kinds", broken)
    text = in_process(world, monkeypatch, session="old-e", strip_flag=True)
    assert "A change is current: version" in text and statements(text) == []


def test_in_stop_mode_a_stopped_helper_is_not_told_a_command_it_cannot_run(world, ups):
    stopped_helper(world, ups, "stop")
    out, _, _ = hook(world, "UserPromptSubmit", "stop", extra={"prompt": "x"})
    text = context(out)
    assert V2 in text and "A change is current: version" in text  # its facts are told as before
    assert statements(text) == [] and "hooks say-back" not in text


def test_in_tell_mode_a_stopped_helper_keeps_the_statement(world, ups):
    stopped_helper(world, ups, "tell")
    out, _, _ = hook(world, "UserPromptSubmit", "tell", extra={"prompt": "x"})
    text = context(out)
    assert V2 in text and len(statements(text)) == 1 and f"--version {V2} " in statements(text)[0]


def test_an_inner_helper_is_told_the_facts_but_not_the_statement(world, ups):
    up, _ = started(world, ups)
    assert claim(world, CHOICE_MATCH, "matching").returncode == 0
    sign(world, up, second())
    out, _, _ = hook(world, "UserPromptSubmit", "tell", extra={"prompt": "x", "agent_id": "inner-1", "agent_type": "reviewer"})
    text = context(out)
    assert V2 in text and "A change is current: version" in text
    assert statements(text) == [] and "hooks say-back" not in text
    # the session's main Agent is still told it, and can still record its own line
    out, _, _ = hook(world, "UserPromptSubmit", "tell", extra={"prompt": "x"})
    assert len(statements(context(out))) == 1
    assert say(world, V2, "my own reading").returncode == 0
    assert [r["line"] for r in said(world)] == ["my own reading"]


# ---- one cleaner (finding 7) ------------------------------------------------------------------

def test_one_cleaner_serves_the_command_the_page_and_try():
    import ast
    import inspect
    from gatekeeper import pagedata, saidback, trycmd
    odd = "a\x00b\x1fc\x7fd\x80e\x9ff g h‪i‮j⁦k⁩l‎m‏n؜o"
    assert saidback.clean(odd) == "a b c d e f g h i j k l m n o"
    assert saidback.clean("  x \n\t y  ") == "x y" and saidback.clean(None) == "" and saidback.clean(" ‎ ") == ""
    assert saidback.SAID_MAX == 200 == hooks.SAID_MAX
    assert hooks.said_line(odd) == pagedata.clean_said(odd) == saidback.shown(odd) == saidback.clean(odd)
    assert saidback.shown("") is None and saidback.shown("‮\n") is None
    assert saidback.shown("x" * 200) == "x" * 200
    assert saidback.shown("x" * 201) == "x" * 199 + "…" and len(saidback.shown("x" * 5000)) == 200
    assert pagedata.clean_said("x" * 300) == saidback.shown("x" * 300) and pagedata.clean_said(7) is None
    # the cleaner imports nothing of the three, and none of them keeps a cleaner of its own
    imports = [n for n in ast.walk(ast.parse(inspect.getsource(saidback))) if isinstance(n, (ast.Import, ast.ImportFrom))]
    names = {a.name for n in imports for a in n.names} | {n.module for n in imports if isinstance(n, ast.ImportFrom)}
    assert not names & {"hooks", "pagedata", "trycmd", "gatekeeper.hooks"}
    assert not hasattr(trycmd, "_line") and not hasattr(pagedata, "_SAID_ODD")


def test_a_line_with_no_visible_character_is_empty_for_every_reader(world, ups):
    from gatekeeper import saidback
    for invisible in ("\u200b", "\ufeff", "\u00ad", "\U000e0041\U000e0042", "\u0301\u0302", " \u200b \ufeff ", "\u200d"):
        assert saidback.clean(invisible) == "" and saidback.shown(invisible) is None, repr(invisible)
    assert saidback.clean("a\u200bb") == "a\u200bb" and saidback.clean("e\u0301") == "e\u0301"
    heard_v2(world, ups)
    done = say(world, V2, "\u200b\ufeff")
    assert done.returncode == 1 and "the line is empty" in done.stderr and every_saidback(world) == []


def test_the_command_cleans_the_direction_marks_and_still_refuses_over_the_limit(world, ups):
    heard_v2(world, ups)
    done = say(world, V2, "a‎b‮c؜d")
    assert done.returncode == 0, done.stderr
    assert [r["line"] for r in said(world)] == ["a b c d"]
    assert hooks.SAID_MAX == 200


# ---- the second review's findings -------------------------------------------------------------

def test_in_stop_mode_no_statement_while_any_version_stops_this_helper(tmp_path):
    """Version A stops the helper, version B does not: B's facts carry no statement, since the
    helper is refused every call and could not run it."""
    run = hooks.Run(tmp_path / "copy", "stop", "jonathan", {"session_id": "s1", "hook_event_name": "UserPromptSubmit",
                                                       "cwd": str(tmp_path)})

    class St:
        data: dict = {}

        def agent(self, key):
            return self.data.setdefault("agents", {}).setdefault(key, {})

    run.st = St()
    run.st.agent("main")["works_for"] = True

    def entry(vid, answer, heard):
        return {"id": vid, "signer": "Jonathan", "at": "2026-12-03T11:00:00Z", "sentence": "s " + vid, "heard": heard,
                "answer": answer, "why": [], "dropped": []}

    def view(a_answer):
        return {"agent_exists": True, "person": True, "say_back": True,
                "versions": {"version-a": entry("version-a", a_answer, True),
                             "version-b": entry("version-b", "carry_on", False)}}

    run.record_heard = lambda entries: None
    run.link_person = lambda v: None
    run.view = lambda: view("stop")
    assert run.stopped()["id"] == "version-a"
    text = run.hear()
    assert "version-b" in text and "say-back" not in text
    run.mode = "tell"  # nothing refuses a call in tell mode: the statement stays
    run.st.agent(run.key)["told"] = []
    assert "--version version-b" in run.hear()
    run.mode = "stop"
    run.st.agent(run.key)["told"] = []
    run.view = lambda: view("carry_on")  # nothing stops it: told as before
    assert "--version version-b" in run.hear()


NEAR_MISSES = ('"The \\"Account sign-in\\" part is dropped, so I stop."', '"it costs $5"', "'it'\\''s dropped'")


@pytest.mark.parametrize("sub", ("say-back", "claim"))
def test_a_near_miss_is_refused_with_a_reason_that_says_how_a_line_is_passed(world, ups, sub):
    start(world, ups)
    head = f"python -m gatekeeper.hooks {sub} --copy {world.laptop} --version {V2} "
    for line in NEAR_MISSES:
        out = guard(world, head + line)
        assert out["hookSpecificOutput"]["permissionDecision"] == "deny", line
        reason = out["hookSpecificOutput"]["permissionDecisionReason"]
        assert "double-quoted string" in reason and "single-quoted string" in reason, line
        assert "hook settings or the copy folder" not in reason, line
    # the strict form is as strict as before: the same words one step from valid still do not pass
    assert not hooks.SAY_BACK_FORM.match(head + NEAR_MISSES[0])


def test_a_command_over_the_cap_never_matches_the_forms_and_is_checked_quickly(world, ups):
    import time
    start(world, ups)
    head = f"python -m gatekeeper.hooks say-back --copy {world.laptop} --version {V2} "
    for cmd in (head + '"' + "a" * 100_000 + '"', "X=" + "python" * 20_000 + " " + head + '"x"',
                head + "python" * 20_000):
        assert len(cmd) > 100_000 or "python" in cmd
        t = time.perf_counter()
        out = guard(world, cmd)
        assert time.perf_counter() - t < 1.5  # the whole hook, not only the form
        assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    t = time.perf_counter()  # a long command that names nothing guarded is not the guard's business
    assert guard(world, "python" * 20_000 + ";x") is None
    assert time.perf_counter() - t < 1.5
    t = time.perf_counter()
    assert not hooks.SAY_BACK_FORM.match("python" * 700) and not hooks.CLAIM_FORM.match("X=" + "python" * 700)
    assert time.perf_counter() - t < 0.5


@pytest.mark.parametrize("copy_dir", ("/Users/x/Relate (team)/laptop", "/tmp/a&b;c/copy", "/tmp/it's (a)"))
def test_claim_and_say_back_pass_the_guard_for_a_copy_path_with_punctuation(copy_dir):
    import shlex
    claim_cmd = hooks.claim_command(copy_dir).replace("task title", "Build the (login) page; now")
    say_cmd = hooks.say_back_command(copy_dir, "version-x").replace("one line", "a; (b)")
    for cmd in (claim_cmd, say_cmd):
        assert len(cmd) < hooks.FORM_MAX
    assert hooks.CLAIM_FORM.match(claim_cmd) and hooks.SAY_BACK_FORM.match(say_cmd)
    assert shlex.split(claim_cmd)[-1] == "Build the (login) page; now"


# ---- the command never files a line under a session it was not told is speaking ----------------

def say_unnamed(world, line, env=None):
    return subprocess.run(
        [sys.executable, "-m", "gatekeeper.hooks", "say-back", "--copy", str(world.laptop), "--version", V2, line],
        capture_output=True, text=True, cwd=folder_of(world), env={**ENV, **(env or {})}, timeout=120)


def test_the_statement_command_passes_the_stop_guard_with_its_session(world, ups):
    cmd = hooks.say_back_command(world.laptop, V2, SESSION).replace("one line", "a; (b)")
    assert f"--session {SESSION} " in cmd and hooks.SAY_BACK_FORM.match(cmd)
    assert len(cmd) < hooks.FORM_MAX
    out = guard(world, cmd)
    assert "deny" not in json.dumps(out)


def test_two_sessions_and_no_name_records_nothing(world, ups):
    heard_v2(world, ups)
    out, _, _ = hook(world, "SessionStart", "tell", session=SESSION_B, extra={"source": "startup"})
    done = say_unnamed(world, "who am I")
    assert done.returncode == 1 and done.stdout == ""
    assert done.stderr.strip() == ("error: this working folder has 2 sessions and the command was not told which one "
                                   "is speaking (no --session and no RELATE_HOOKS_SESSION), so no line was recorded.")
    assert every_saidback(world) == []


def test_one_session_and_no_name_records_under_it(world, ups):
    heard_v2(world, ups)
    done = say_unnamed(world, "only one")
    assert done.returncode == 0, done.stderr
    assert [r["line"] for r in said(world)] == ["only one"]


def test_a_named_session_wins_over_a_newer_one(world, ups):
    heard_v2(world, ups)
    hook(world, "SessionStart", "tell", session=SESSION_B, extra={"source": "startup"})  # newer state
    done = say(world, V2, "mine", session=SESSION)
    assert done.returncode == 0, done.stderr
    assert [r["line"] for r in said(world)] == ["mine"] and said(world, SESSION_B) == []


def test_claim_still_takes_the_newest_session_with_no_name(world, ups):
    stopped_helper(world, ups)
    hook(world, "SessionStart", "tell", session=SESSION_B, extra={"source": "startup"})
    base, session = hooks.find_session(folder_of(world), None, "the task")
    assert session == SESSION_B
