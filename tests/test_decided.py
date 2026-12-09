"""Decided (docs/decided.md): a helper's own one-line account of a choice, written with the `decide` command
and read with `python -m gatekeeper.decided`. Against a real running `up`, with the fixtures of `test_hooks.py`.

A helper's choice goes to people only: no hook ever passes it to another helper, and nothing waits for one."""

import json
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

import test_changes
from gatekeeper import decided, hooks, kinds as kinds_mod, kindsupgrade, keys, slips
from gatekeeper.copy import Copy, init_copy, install_slip, store_helper_key
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import C, L, MAYA, TEAM_FILE, b64, first, helper_slip, second
from test_codex_hooks import CS, bash, begin as codex_begin, chook, printed, project  # noqa: F401
from gatekeeper.sync import sync
from test_hooks import (CHOICE_DRAG, CHOICE_MATCH, SESSION, agent_id, claim, context, files_of, folder_of,  # noqa: F401
                        hook, rows, sign, start, started, world, write_tool)

DECIDED_LINES = ("add Decided (chose, why, over, type, at)", "link Agent DECIDED Decided", "link Decided ABOUT Work")
STATEMENT = "-m gatekeeper.hooks decide"


def decide(world, chose="Used SQLite", why="One file, no server to run", over="Postgres", session=SESSION,
           folder=None, left_out=False, extra=()):
    argv = [sys.executable, "-m", "gatekeeper.hooks", "decide", "--copy", str(world.laptop), "--session", session,
            "--chose", chose, "--why", why, *(["--over", over] if over is not None else []),
            *(["--left-out"] if left_out else []), *extra]
    return subprocess.run(argv, capture_output=True, text=True, cwd=folder or folder_of(world), env=ENV, timeout=120)


def items(world):
    return rows(world, "MATCH (d:Decided) RETURN d.id AS id, d.chose AS chose, d.why AS why, d.over AS over, "
                       "d.type AS type, d.at AS at ORDER BY id")


def links(world, session=SESSION):
    return rows(world, "MATCH (a:Agent {id: $a})-[:DECIDED]->(d:Decided) OPTIONAL MATCH (d)-[:ABOUT]->(w:Work) "
                       "RETURN d.id AS id, w.id AS work ORDER BY id", a=agent_id(world, session))


def read(world, *args):
    done = subprocess.run([sys.executable, "-m", "gatekeeper.decided", str(world.laptop), *args],
                          capture_output=True, text=True, env=ENV, timeout=120)
    return done


def read_json(world, *args):
    done = read(world, "--json", *args)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def with_task(world, ups, mode="tell"):
    """`up` running, version 1 signed, the session started and a task taken."""
    up, _ = started(world, ups, mode)
    assert claim(world, CHOICE_MATCH, "matching").returncode == 0
    return up


def install_slip_without(world, dropped, version=3):
    kinds = Copy.open(world.laptop).kinds   # a copy from before a kind cannot hold the lines that name it: they are left out too

    def holds(line):
        try:
            slips.parse_grant(line, kinds)
            return True
        except slips.SlipError:
            return False
    lines = "".join(f'  "{a}",\n' for a in hooks.SLIP_LINES if a not in dropped and holds(a))
    data = (f'helper = "{L}"\nversion = {version}\nkey = "{b64(world.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{lines}]\n").encode()
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))


def old_team_text() -> str:
    """kinds/team.toml as it was before Decided: that table and the two links (and the Overturn pair for it) cut out."""
    text = re.sub(r"# a helper's own one-line account of one choice.*?\[kinds\.Decided\]\nfields = \[[^\n]*\n\n", "",
                  TEAM_FILE.read_text(), flags=re.S)
    text = re.sub(r"\nDECIDED +=[^\n]*\nABOUT +=[^\n]*", "", text)
    text = text.replace('OVERTURNS     = [["Overturn", "Decided"], ["Overturn", "SaidBack"]]', 'OVERTURNS     = [["Overturn", "SaidBack"]]')
    text = text.replace('DECIDED_IN    = [["Decided", "TalkTurn"]]\n', "")   # the record's link names Decided
    return text.replace('  ["OVERTURNS", "Overturn", "Decided"],\n', "")


# ---- the kinds file only adds ----------------------------------------------------------------

def test_the_kinds_file_only_adds_the_decided_kind_and_its_two_links():
    new = kinds_mod.load(TEAM_FILE)
    old_text = old_team_text()
    assert old_text != TEAM_FILE.read_text()
    old = kinds_mod.loads(old_text.encode(), "old team.toml")
    assert "Decided" not in old.fields and "DECIDED" not in old.links and "ABOUT" not in old.links
    assert kindsupgrade.problems(old, new) == []
    added = kindsupgrade.additions(old, new)
    assert any("Decided" in a for a in added) and any("DECIDED" in a for a in added) and any("ABOUT" in a for a in added), added
    assert kindsupgrade.problems(new, old) != []  # the other way round it removes things
    assert set(new.fields["Decided"]) == {"chose", "why", "over", "type", "at"}
    assert new.links["DECIDED"] == {("Agent", "Decided")} and new.links["ABOUT"] >= {("Decided", "Work")}
    assert "Decided" not in new.signed_kinds
    for kind in old.fields:  # no field was added to a kind that was already there
        assert new.fields[kind] == old.fields[kind], kind


def test_the_slip_lines_are_in_the_hooks_list_and_read_against_the_kinds():
    assert set(DECIDED_LINES) <= set(hooks.SLIP_LINES)
    new = kinds_mod.load(TEAM_FILE)
    assert hooks.kinds_allow_decided(new) and not hooks.kinds_allow_decided(kinds_mod.shop())
    assert not hooks.kinds_allow_decided(kinds_mod.loads(old_team_text().encode(), "old"))
    for line in DECIDED_LINES:
        assert slips.parse_grant(line, new).line()


# ---- the command -----------------------------------------------------------------------------

def test_a_helper_records_a_choice_with_its_task(world, ups):
    with_task(world, ups)
    done = decide(world)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'Recorded the choice: "Used SQLite" because "One file, no server to run", over "Postgres" (3 of 3 steps accepted)'
    [row] = items(world)
    did = hooks.decided_item_id("laptop", agent_id(world), "choice", "Used SQLite", "One file, no server to run", "Postgres")
    assert row["id"] == did and row["type"] == "choice" and row["over"] == "Postgres"
    assert row["chose"] == "Used SQLite" and row["why"] == "One file, no server to run" and row["at"].endswith("Z")  # the gatekeeper sets the time
    work = rows(world, "MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work) RETURN w.id AS id", a=agent_id(world))[0]["id"]
    assert links(world) == [{"id": did, "work": work}]


def test_a_choice_before_any_task_has_no_about_link_and_over_may_be_left_out(world, ups):
    started(world, ups)
    done = decide(world, over=None)
    assert done.returncode == 0, done.stderr
    assert "(2 of 2 steps accepted)" in done.stdout and ", over " not in done.stdout
    [row] = items(world)
    assert (row["over"] or "") == "" and links(world) == [{"id": row["id"], "work": None}]


def test_left_out_is_its_own_type(world, ups):
    with_task(world, ups)
    done = decide(world, "The calendar link", "Reminders go out by text only", "Text and calendar link", left_out=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith('Recorded what was left out: "The calendar link"')
    [row] = items(world)
    assert row["type"] == "left out"
    assert row["id"] == hooks.decided_item_id("laptop", agent_id(world), "left out", "The calendar link",
                                              "Reminders go out by text only", "Text and calendar link")


def test_the_one_cleaner_is_used_and_the_limit_is_on_the_cleaned_text(world, ups):
    with_task(world, ups)
    messy = "a" * 100 + "\n\n   \t" + "b" * 19 + "‮"   # cleans to exactly 120 characters
    assert decide(world, chose=messy).returncode == 0
    [row] = items(world)
    assert row["chose"] == "a" * 100 + " " + "b" * 19 and len(row["chose"]) == 120
    assert decided.DECIDED_MAX == 120


@pytest.mark.parametrize("kw, reason", [
    ({"chose": ""}, "what it chose (--chose) is empty"),
    ({"chose": " \n\t "}, "what it chose (--chose) is empty"),
    ({"why": ""}, "why (--why) is empty"),
    ({"chose": "x" * 121}, "what it chose (--chose) is 121 characters, longer than the 120 allowed"),
    ({"why": "y" * 121}, "why (--why) is 121 characters, longer than the 120 allowed"),
    ({"over": "z" * 121}, "what it chose over (--over) is 121 characters, longer than the 120 allowed"),
])
def test_an_empty_or_too_long_text_is_refused_with_one_line_and_nothing_is_recorded(world, ups, kw, reason):
    with_task(world, ups)
    done = decide(world, **kw)
    assert done.returncode == 1 and done.stdout == ""
    assert done.stderr.strip() == f"error: {reason}, so no choice was recorded"
    assert "Traceback" not in done.stderr and items(world) == []


def test_with_the_gatekeeper_down_the_command_refuses_and_notes_nothing(world, ups):
    up = with_task(world, ups)
    assert up.stop() == 0
    done = decide(world)
    assert done.returncode == 1
    assert done.stderr.strip() == "error: The gatekeeper is not running, so the choice was not recorded."
    assert not (world.laptop / "pending.jsonl").exists() or (world.laptop / "pending.jsonl").read_text() == ""


def test_a_helper_slip_without_the_decided_lines_refuses_with_one_plain_line(world, ups):
    install_slip_without(world, DECIDED_LINES)
    with_task(world, ups)
    done = decide(world)
    assert done.returncode == 1
    assert done.stderr.strip() == ("error: This copy cannot record a choice yet (its kinds or this laptop's helper slip "
                                   "lack the Decided lines), so no choice was recorded.")
    refused = world.laptop / "refusals.jsonl"
    assert items(world) == [] and (not refused.exists() or "Decided" not in refused.read_text())


@pytest.mark.parametrize("missing", DECIDED_LINES)
def test_each_of_the_three_slip_lines_is_needed(world, ups, missing):
    install_slip_without(world, (missing,))
    up = start(world, ups)
    assert up.call({"op": "may_decide"}) == {"ok": True, "decided": False}
    assert up.call({"op": "start", "agent": agent_id(world), "person": None, "all": False})["decided"] is False


def test_older_kinds_refuse_the_command_and_say_nothing_to_the_helper(tmp_path, monkeypatch, ups):
    """A copy made with the team's kinds before Decided: its helper slip cannot hold the new lines."""
    old = tmp_path / "old-team.toml"
    old.write_text(old_team_text())
    assert "Decided" not in kinds_mod.load(old).fields
    monkeypatch.setattr(test_changes, "TEAM_FILE", old)
    w = test_changes.World(tmp_path)
    try:
        install_slip_without(w, DECIDED_LINES + ("add Ask (action, match, what, at)", "link Agent ASKED Ask", "link Ask ABOUT Work", "link Decided DECIDED_IN TalkTurn"), version=2)
        up = start(w, ups)
        sign(w, up, first())
        out, code, err = hook(w, "SessionStart", extra={"source": "startup"})
        assert code == 0, err
        assert STATEMENT not in json.dumps(out)
        done = decide(w)
        assert done.returncode == 1 and "cannot record a choice yet" in done.stderr
        done = read(w, "--json")
        assert done.returncode == 0 and json.loads(done.stdout)["no_kinds"] is True
        assert "no Decided" in read(w).stdout
        up.stop()
    finally:
        w.close_all()


def test_an_older_running_gatekeeper_is_asked_the_slip_and_kinds_on_disk(world, ups, monkeypatch):
    with_task(world, ups)
    real = hooks.client.call

    def old_up(copy_dir, request, timeout=2.0):
        if request.get("op") == "may_decide":
            return {"ok": False, "error": "unknown op 'may_decide'"}
        return real(copy_dir, request, timeout=timeout)
    monkeypatch.setattr(hooks.client, "call", old_up)
    lines = hooks.decide(world.laptop, "Used SQLite", "One file", "Postgres", False, folder_of(world), SESSION)
    assert lines[0].startswith("Recorded the choice")
    assert len(items(world)) == 1


def test_the_same_line_twice_is_one_line(world, ups):
    with_task(world, ups)
    assert decide(world).returncode == 0
    done = decide(world, chose="  Used   SQLite ")   # the same once cleaned
    assert done.returncode == 0 and "already recorded" in done.stdout and "nothing new was recorded" in done.stdout
    assert len(items(world)) == 1 and len(links(world)) == 1
    assert decide(world, left_out=True).returncode == 0   # another type is another line
    assert len(items(world)) == 2


def test_a_partly_recorded_choice_is_finished_by_running_it_again(world, ups):
    with_task(world, ups)
    did = hooks.decided_item_id("laptop", agent_id(world), "choice", "Used SQLite", "One file", "Postgres")
    sub = {"op": "submit", "request": {"action": "add_item", "kind": "Decided", "item_id": did,
                                       "fields": {"chose": "Used SQLite", "why": "One file", "over": "Postgres", "type": "choice"}}}
    assert hooks.client.call(world.laptop, sub)["ok"]
    done = decide(world, why="One file")
    assert done.returncode == 0 and "Finished the choice that was only partly recorded" in done.stdout
    assert len(items(world)) == 1 and links(world)[0]["work"]


def test_the_command_finds_its_session_like_say_back(world, ups):
    started(world, ups)
    hook(world, "SessionStart", extra={"source": "startup"}, session="22222222-aaaa-bbbb-cccc-333333333333")
    argv = [sys.executable, "-m", "gatekeeper.hooks", "decide", "--copy", str(world.laptop), "--chose", "a", "--why", "b"]
    done = subprocess.run(argv, capture_output=True, text=True, cwd=folder_of(world), env=ENV, timeout=120)
    assert done.returncode == 1 and "has 2 sessions" in done.stderr and items(world) == []
    done = subprocess.run(argv, capture_output=True, text=True, cwd=folder_of(world),
                          env={**ENV, "RELATE_HOOKS_SESSION": SESSION}, timeout=120)
    assert done.returncode == 0, done.stderr
    assert [r["id"] for r in links(world)] and links(world, "22222222-aaaa-bbbb-cccc-333333333333") == []


# ---- the statement in the hook text ----------------------------------------------------------

def statements(text):
    return [line for line in text.splitlines() if STATEMENT in line]


def test_the_statement_is_given_once_at_session_start_where_it_is_true(world, ups):
    start_up = start(world, ups)
    sign(world, start_up, first())
    out, code, err = hook(world, "SessionStart", extra={"source": "startup"})
    [line] = statements(context(out))
    assert line.startswith("This helper's own choices, one line each (what it chose, why, what over; and anything it "
                           "made smaller than asked, as left out, by adding --left-out), are recorded for the team by running: ")
    assert f"--session {SESSION}" in line and f"--copy {world.laptop}" in line
    assert hooks.DECIDE_FORM.match(line.split("running: ", 1)[1])
    for event, extra in (("UserPromptSubmit", {"prompt": "go"}), ("PostToolUse", write_tool(folder_of(world) / "a.py"))):
        out, _, _ = hook(world, event, extra=extra)
        assert out is None or statements(context(out)) == []
    # not in record mode, not for an inner helper
    out, _, _ = hook(world, "SessionStart", "record", session="rec-1", extra={"source": "startup"})
    assert out is None
    out, _, _ = hook(world, "SessionStart", session="inner-1", extra={"source": "startup", "agent_id": "sub1", "agent_type": "x"})
    assert out is None or statements(context(out)) == []


def test_the_statement_is_not_given_where_the_slip_lacks_the_lines(world, ups):
    install_slip_without(world, DECIDED_LINES)
    up = start(world, ups)
    sign(world, up, first())
    answer = up.call({"op": "start", "agent": agent_id(world), "person": None, "all": False})
    assert answer["decided"] is False
    out, _, _ = hook(world, "SessionStart", extra={"source": "startup"})
    text = context(out)
    assert "A task is recorded by running" in text and "-m gatekeeper.hooks claim" in text and STATEMENT not in text


def test_up_says_decided_in_its_answers_the_unchanged_one_too(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    answer = up.call({"op": "start", "agent": agent_id(world), "person": None, "all": False})
    assert answer["decided"] is True and answer["say_back"] is True and answer["sessions"] is True
    unchanged = up.call({"op": "unheard", "agent": agent_id(world), "person": None, "all": False, "since": answer["last_change"]})
    assert unchanged["unchanged"] is True and unchanged["decided"] is True
    assert up.call({"op": "may_decide"}) == {"ok": True, "decided": True}


def test_a_choice_never_reaches_another_helper(world, ups):
    with_task(world, ups)
    assert decide(world, chose="A secret choice words").returncode == 0
    for event, extra in (("UserPromptSubmit", {"prompt": "go"}), ("PostToolUse", write_tool(folder_of(world) / "a.py"))):
        out, _, _ = hook(world, event, session="other-helper", extra=extra)
        assert out is None or "secret choice words" not in json.dumps(out)


# ---- the stop-mode guard and Codex -----------------------------------------------------------

def strict_command(world, session=SESSION, text='--chose "Used SQLite" --why "One file" --over "Postgres"'):
    src = Path(hooks.__file__).resolve().parents[1]
    return (f"PYTHONPATH={src} {sys.executable} -m gatekeeper.hooks decide --copy {world.laptop} --session {session} {text}")


def test_the_stop_mode_guard_passes_the_strict_form_and_refuses_a_near_miss(world, ups):
    started(world, ups, "stop")
    for text in ('--chose "Used SQLite" --why "One file" --over "Postgres"', "--chose x --why y",
                 '--chose "a; b (c)" --why "it costs 5" --left-out'):
        cmd = strict_command(world, text=text)
        assert hooks.DECIDE_FORM.match(cmd), cmd
        assert hook(world, "PreToolUse", "stop", extra={"tool_name": "Bash", "tool_input": {"command": cmd}})[0] is None, cmd
    for text in ('--chose "it costs $5" --why "x"', "--chose 'it'\\''s' --why x", '--chose "a" --why "b"; rm -rf x',
                 '--chose "a" --why "b" > settings.local.json', '--chose "$(id)" --why b'):
        cmd = strict_command(world, text=text)
        out, code, _ = hook(world, "PreToolUse", "stop", extra={"tool_name": "Bash", "tool_input": {"command": cmd}})
        assert code == 0 and out["hookSpecificOutput"]["permissionDecision"] == "deny", cmd
        assert ("not one the hooks pass" in out["hookSpecificOutput"]["permissionDecisionReason"]
                or "hook settings or the copy folder" in out["hookSpecificOutput"]["permissionDecisionReason"])
    near = strict_command(world, text='--chose "it costs $5" --why "x"')
    out, _, _ = hook(world, "PreToolUse", "stop", extra={"tool_name": "Bash", "tool_input": {"command": near}})
    assert "claim, say-back, decide, note, note-link or ask-team command" in out["hookSpecificOutput"]["permissionDecisionReason"]
    out, _, _ = hook(world, "PreToolUse", "stop", extra={"tool_name": "Bash", "tool_input": {"command": near}},
                     env={"RELATE_SWITCHES_ON": "talk"})  # with the talk switch on the reason names ask-team too
    assert "claim, say-back, decide, note, note-link or ask-team command" in out["hookSpecificOutput"]["permissionDecisionReason"]
    assert not hooks.DECIDE_FORM.match(near) and not hooks.DECIDE_FORM.match("python " * 700)


def test_codex_stop_mode_guard_passes_the_strict_form(world, ups):
    codex_begin(world, ups, mode="stop")
    cmd = strict_command(world, CS)
    out, _, _ = chook(world, "PreToolUse", "stop", extra=bash(cmd))
    assert out["hookSpecificOutput"]["permissionDecision"] == "allow"   # passes the guard, and the hook does it
    near = strict_command(world, CS, '--chose "it costs $5" --why "x"')
    out, _, _ = chook(world, "PreToolUse", "stop", extra=bash(near))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_codexs_hook_performs_the_decide_command_itself(world, ups):
    codex_begin(world, ups)
    cmd = strict_command(world, CS)
    out, code, err = chook(world, "PreToolUse", extra=bash(cmd))
    assert code == 0, err
    text, rc = printed(out)
    assert rc == 0 and 'Recorded the choice: "Used SQLite" because "One file", over "Postgres" (3 of 3 steps accepted)' in text
    [row] = items(world)
    assert row["chose"] == "Used SQLite" and links(world, CS)[0]["work"]
    # again: one line
    assert "already recorded" in printed(chook(world, "PreToolUse", extra=bash(cmd))[0])[0]
    assert len(items(world)) == 1
    # left out, and a refusal printed with the exit code
    left = strict_command(world, CS, '--chose "The calendar link" --why "Text only" --left-out')
    assert "Recorded what was left out" in printed(chook(world, "PreToolUse", extra=bash(left))[0])[0]
    text, rc = printed(chook(world, "PreToolUse", extra=bash(strict_command(world, CS, '--chose "" --why "x"')))[0])
    assert rc == 1 and "is empty" in text
    # another session or copy is refused
    out, _, _ = chook(world, "PreToolUse", extra=bash(strict_command(world, "somebody-else")))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert len(items(world)) == 2
    # a command that only looks like one is not done by the hook
    assert chook(world, "PreToolUse", extra=bash(cmd + "; rm x"))[0] is None


def test_codex_gets_the_statement_with_its_session(world, ups):
    start_up = start(world, ups)
    sign(world, start_up, first())
    out, _, err = chook(world, "SessionStart", extra={"source": "startup"})
    [line] = statements(out["hookSpecificOutput"]["additionalContext"])
    assert f"--session {CS}" in line and hooks.DECIDE_FORM.match(line.split("running: ", 1)[1])


# ---- the read --------------------------------------------------------------------------------

def test_the_read_lists_left_out_first_then_newest_and_has_the_json_shape(world, ups):
    with_task(world, ups)
    assert decide(world, "older choice", "first", "x").returncode == 0
    time.sleep(1.2)
    assert decide(world, "left out one", "smaller", "bigger", left_out=True).returncode == 0
    time.sleep(1.2)
    assert decide(world, "newer choice", "second", None).returncode == 0
    data = read_json(world)
    assert [i["chose"] for i in data["decided"]] == ["left out one", "newer choice", "older choice"]
    assert data["count"] == 3 and data["left_out"] == 1 and data["since"] is None and "no_kinds" not in data
    first_item = data["decided"][0]
    assert set(first_item) == {"id", "type", "chose", "why", "over", "at", "helper", "task"}
    assert first_item["type"] == "left out" and first_item["over"] == "bigger" and first_item["at"].endswith("Z")
    assert first_item["helper"] == {"agent": agent_id(world), "name": first_item["helper"]["name"],
                                    "program": "claude-code", "laptop": "laptop"}
    assert first_item["task"]["title"] == "matching" and first_item["task"]["work"].startswith("work-laptop-")
    assert data["decided"][1]["over"] == "" and isinstance(data["note"], str)
    assert data["no_choices_logged"] == []
    # the plain lines
    plain = read(world)
    assert plain.returncode == 0
    lines = [l for l in plain.stdout.splitlines() if l.startswith("  ")]
    assert lines[0].startswith("  LEFT OUT: left out one | why: smaller | over: bigger | ") and "task 'matching'" in lines[0]
    assert "3 choices logged in laptop (1 left out):" in plain.stdout
    # --since keeps what is at or after it; a bad time is one plain line
    cut = data["decided"][1]["at"]
    assert [i["chose"] for i in read_json(world, "--since", cut)["decided"]] == ["newer choice"]
    assert read_json(world, "--since", cut)["since"] == cut
    bad = read(world, "--since", "yesterday-ish")
    assert bad.returncode == 1 and bad.stderr.startswith("error: --since 'yesterday-ish' is not a time")
    # --show-query
    q = read_json(world, "--show-query")
    assert set(q["queries"]) == set(decided.QUERIES) and "MATCH" in "".join(q["queries"].values())
    assert "-- each choice, its helper and the task it is about" in read(world, "--show-query").stdout


def test_the_order_is_left_out_first_then_newest_then_id():
    def item(i, at, kind="choice"):
        return {"id": i, "type": kind, "at": at}
    got = decided.in_order([item("b", "2026-12-05T10:00:00Z"), item("a", "2026-12-05T10:00:00Z"),
                            item("c", "2026-12-05T11:00:00Z"), item("d", "2026-12-05T09:00:00Z", "left out"),
                            item("e", "2026-12-05T12:00:00Z", "left out")])
    assert [i["id"] for i in got] == ["e", "d", "c", "a", "b"]


def test_a_piece_of_work_that_changed_files_and_logged_nothing_shows_as_no_choices_logged(world, ups):
    with_task(world, ups)
    hook(world, "PostToolUse", extra=write_tool(folder_of(world) / "calendar.py"))
    data = read_json(world)
    [quiet] = data["no_choices_logged"]
    assert quiet["title"] == "matching" and quiet["files"] == 1 and quiet["helper"]["laptop"] == "laptop"
    assert set(quiet) == {"work", "title", "at", "files", "helper"} and data["decided"] == []
    assert "no choices logged: 'matching' changed 1 file" in read(world).stdout
    assert read_json(world, "--since", "2999-01-01T00:00:00Z")["no_choices_logged"] == []
    assert decide(world).returncode == 0
    data = read_json(world)
    assert data["no_choices_logged"] == [] and data["count"] == 1
    # a piece of work that changed no file is not listed either
    assert claim(world, CHOICE_DRAG, "no files").returncode == 0
    assert read_json(world)["no_choices_logged"] == []


def test_a_line_written_again_under_a_later_task_shows_the_latest_task(world, ups):
    with_task(world, ups)
    assert decide(world).returncode == 0
    time.sleep(1.2)
    assert claim(world, CHOICE_DRAG, "later task").returncode == 0
    done = decide(world)   # the same line: one item, a second ABOUT
    assert done.returncode == 0 and done.stdout.strip() == (
        "This choice is already recorded for this helper; it is now also linked to its current task.")
    [item] = read_json(world)["decided"]
    assert item["task"]["title"] == "later task"


def test_a_session_with_no_agent_in_the_record_writes_nothing(world, ups):
    started(world, ups)
    done = decide(world, session="no-such-session-here")
    assert done.returncode == 1
    assert done.stderr.strip() == ("error: This helper is not in the team's record yet (no hook has run for session "
                                   "no-such-session-here here), so no choice was recorded.")
    assert items(world) == []


@pytest.mark.parametrize("invisible", ["\u200b", "\ufeff", "\u00ad", "\U000e0041\U000e0042", "\u0301\u0302", " \u200b \ufeff ", "\u200d"])
def test_text_with_no_visible_character_is_empty_and_refused(world, ups, invisible):
    with_task(world, ups)
    for kw in ({"chose": invisible}, {"why": invisible}):
        done = decide(world, **kw)
        assert done.returncode == 1 and "is empty" in done.stderr, kw
    assert items(world) == []
    assert decide(world, over=invisible).returncode == 0   # over may be empty
    assert [(r["over"] or "") for r in items(world)] == [""]


def test_a_bad_argument_to_the_read_is_one_plain_line_and_exit_1(world, ups):
    start(world, ups)
    done = read(world, "--bogus")
    assert done.returncode == 1 and done.stdout == ""
    assert done.stderr.startswith("error: unrecognized arguments: --bogus") and "usage:" not in done.stderr


def test_work_that_changed_files_and_nobody_took_is_listed_with_no_helper(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    for req in ({"action": "add_item", "kind": "Work", "item_id": "work-laptop-orphan01", "fields": {"title": "orphan"}},
                {"action": "add_if_absent", "kind": "File", "fields": {"path": "o.py"}},
                {"action": "add_link", "link": "CHANGED", "from_id": "work-laptop-orphan01",
                 "to_id": hooks.named_id(world.laptop, "File", "o.py")}):
        assert up.call({"op": "submit", "request": req})["outcome"]["outcome"] == "accepted"
    [quiet] = read_json(world)["no_choices_logged"]
    assert quiet["work"] == "work-laptop-orphan01" and quiet["helper"] is None and quiet["files"] == 1
    assert "no helper took it" in read(world).stdout


def test_a_choice_synced_to_a_second_copy_reads_there_with_its_laptop_and_latest_task(world, ups):
    lines = "".join(f'  "{a}",\n' for a in hooks.SLIP_LINES)   # the cloud copy re-checks every helper record by slip
    data = (f'helper = "{L}"\nversion = 2\nkey = "{b64(world.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{lines}]\n").encode()
    install_slip(Copy.open(world.cloud), data, keys.sign(world.owner, data))
    up = with_task(world, ups)
    assert decide(world).returncode == 0
    time.sleep(1.2)
    assert claim(world, CHOICE_DRAG, "later task").returncode == 0
    assert decide(world).returncode == 0
    assert decide(world, "left out one", "smaller", None, left_out=True).returncode == 0
    assert up.call({"op": "sync"}, timeout=120)["ok"]
    cloud = world.open(world.cloud)
    outcomes = sync(cloud, world.shared)
    assert not [o for o in outcomes if o.outcome not in ("received",)], outcomes
    cloud.close() if hasattr(cloud, "close") else None
    done = subprocess.run([sys.executable, "-m", "gatekeeper.decided", str(world.cloud), "--json"],
                          capture_output=True, text=True, env=ENV, timeout=120)
    assert done.returncode == 0, done.stderr
    data = json.loads(done.stdout)
    assert data["copy"] == "cloud" and [i["chose"] for i in data["decided"]] == ["left out one", "Used SQLite"]
    for i in data["decided"]:
        assert i["helper"]["laptop"] == "laptop" and i["helper"]["agent"] == agent_id(world)
    assert data["decided"][1]["task"]["title"] == "later task" and data["decided"][0]["type"] == "left out"


# ---- the standing sentence -------------------------------------------------------------------

def test_a_project_that_has_the_say_back_sentence_is_offered_only_the_decided_one(tmp_path, monkeypatch):
    from gatekeeper import start as start_mod
    asked = []

    class Tty:
        def isatty(self): return True
        def write(self, x): return len(x)
        def flush(self): pass
    monkeypatch.setattr(start_mod, "ask", lambda prompt: asked.append(prompt) or "yes")
    monkeypatch.setattr(start_mod.sys, "stdin", Tty())
    monkeypatch.setattr(start_mod.sys, "stdout", Tty())
    path = tmp_path / "CLAUDE.md"
    path.write_bytes(b"# Notes\n\n" + start_mod.SAY_BACK_SENTENCE.encode() + b"\n")
    state = {}
    assert start_mod.offer_say_back_sentence(tmp_path, state)
    assert asked == [f"Add this sentence to {path}? (yes/no) "]   # one question, the new sentence only
    assert state == {"say_back_sentence": "present", "decided_sentence": "added"}
    assert path.read_bytes() == b"# Notes\n\n" + start_mod.SAY_BACK_SENTENCE.encode() + b"\n\n" + start_mod.DECIDED_SENTENCE.encode() + b"\n"
    assert not start_mod.offer_say_back_sentence(tmp_path, state) and len(asked) == 1
    # a fresh project: one question for both, as one paragraph
    other = tmp_path / "fresh"
    other.mkdir()
    asked.clear()
    state = {}
    assert start_mod.offer_say_back_sentence(other, state)
    assert len(asked) == 1 and "these sentences" in asked[0]
    assert (other / "CLAUDE.md").read_text() == start_mod.SAY_BACK_SENTENCE + "\n\n" + start_mod.DECIDED_SENTENCE + "\n"
    assert state == {"say_back_sentence": "added", "decided_sentence": "added"}
    assert "decide command" in start_mod.DECIDED_SENTENCE


# ---- writing from code ---------------------------------------------------------------------

def rec(world, *args, **kw):
    return decided.record(world.laptop, *args, **kw)


def talkbox(world):
    """An Agent that is no session (no Session record), the way the talk box adds its own."""
    agent = "agent-laptop-talkbox"
    out = hooks.client.call(world.laptop, {"op": "submit", "request": {
        "action": "add_item", "kind": "Agent", "item_id": agent, "fields": {"name": "talk box", "tool": "talk box"}}})
    assert out["ok"] and out["outcome"]["outcome"] == "accepted", out
    return agent


def test_record_writes_the_same_line_and_id_as_the_command(world, ups):
    with_task(world, ups)
    work = rows(world, "MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work) RETURN w.id AS id", a=agent_id(world))[0]["id"]
    said = rec(world, agent_id(world), "Used SQLite", "One file, no server to run", "Postgres", work_id=work)
    assert said == 'Recorded the choice: "Used SQLite" because "One file, no server to run", over "Postgres" (3 of 3 steps accepted)'
    [row] = items(world)
    assert row["id"] == hooks.decided_item_id("laptop", agent_id(world), "choice", "Used SQLite", "One file, no server to run", "Postgres")
    assert links(world) == [{"id": row["id"], "work": work}]
    done = decide(world)   # the command, same line: the same item
    assert done.returncode == 0 and "already recorded" in done.stdout and len(items(world)) == 1


def test_the_command_and_record_agree_on_a_fresh_line(world, ups):
    with_task(world, ups)
    by_command = decide(world, "Kept it short", "Fewer words", "A long one")
    assert by_command.stdout.strip() == 'Recorded the choice: "Kept it short" because "Fewer words", over "A long one" (3 of 3 steps accepted)'
    said = rec(world, agent_id(world), " Kept   it short", "Fewer words", "A long one")
    assert said == ("This choice is already recorded for this helper; it stays as it was (nothing new was recorded).")
    assert len(items(world)) == 1


def test_record_twice_is_one_line_and_left_out_is_another(world, ups):
    started(world, ups)
    assert rec(world, agent_id(world), "A", "B").startswith("Recorded the choice")
    assert rec(world, agent_id(world), " A ", "B") == ("This choice is already recorded for this helper; it stays as it was "
                                                       "(nothing new was recorded).")
    assert rec(world, agent_id(world), "A", "B", left_out=True).startswith("Recorded what was left out")
    assert len(items(world)) == 2


def test_record_for_an_agent_that_is_no_session_and_with_no_task(world, ups):
    started(world, ups)
    agent = talkbox(world)
    said = rec(world, agent, "Answered in the box", "One line was asked")
    assert said.endswith("(2 of 2 steps accepted)")
    [row] = items(world)
    assert row["id"] == hooks.decided_item_id("laptop", agent, "choice", "Answered in the box", "One line was asked", "")
    assert rows(world, "MATCH (a:Agent {id: $a})-[:DECIDED]->(d:Decided) RETURN d.id AS id", a=agent) == [{"id": row["id"]}]


def test_the_same_line_under_a_later_task_is_linked_now(world, ups):
    started(world, ups)
    agent = talkbox(world)
    work = f"work-laptop-{'0' * 8}"
    hooks.client.call(world.laptop, {"op": "submit", "request": {
        "action": "add_item", "kind": "Work", "item_id": work, "fields": {"title": "a task"}}})
    rec(world, agent, "A", "B")
    said = rec(world, agent, "A", "B", work_id=work)
    assert said == "This choice is already recorded for this helper; it is now also linked to its current task."


@pytest.mark.parametrize("kw, reason", [({"chose": " "}, "empty"), ({"why": ""}, "empty"), ({"chose": "x" * 121}, "120")])
def test_record_refuses_empty_and_too_long_texts(world, ups, kw, reason):
    started(world, ups)
    args = {"chose": "A", "why": "B", **kw}
    with pytest.raises(decided.DecidedError) as e:
        rec(world, agent_id(world), args["chose"], args["why"])
    assert reason in str(e.value) and "\n" not in str(e.value) and items(world) == []


def test_record_refuses_when_up_is_down(world, ups):
    up = started(world, ups)[0]
    assert up.stop() == 0
    with pytest.raises(decided.DecidedError, match="The gatekeeper is not running"):
        rec(world, agent_id(world), "A", "B")


def test_record_refuses_an_agent_not_in_the_graph(world, ups):
    started(world, ups)
    with pytest.raises(decided.DecidedError, match="not in the team's record"):
        rec(world, "agent-laptop-nobody", "A", "B")
    assert items(world) == []


def test_record_refuses_when_the_slip_lacks_the_decided_lines(world, ups):
    install_slip_without(world, DECIDED_LINES)
    started(world, ups)
    with pytest.raises(decided.DecidedError, match="lack the Decided lines"):
        rec(world, agent_id(world), "A", "B")
    assert items(world) == []


def test_record_refuses_a_work_that_is_not_in_the_graph_and_writes_nothing(world, ups):
    started(world, ups)
    with pytest.raises(decided.DecidedError, match="task work-laptop-nope is not in the team's record"):
        rec(world, agent_id(world), "A", "B", work_id="work-laptop-nope")
    assert items(world) == []


# ---- writing from code: whose Agent, an older `up`, the same words, the laptop shown -------------

@pytest.mark.parametrize("bad", ["", None, 5, b"agent-laptop-x", "agent-other-talkbox", "agent-other-0123456789abcdef",
                                 "agent-laptopx-talkbox", "work-laptop-12345678"])
def test_record_refuses_an_agent_id_that_is_not_this_copys_before_writing(world, ups, bad):
    started(world, ups)
    with pytest.raises(decided.DecidedError) as e:
        rec(world, bad, "A", "B")
    assert "\n" not in str(e.value) and "no choice was recorded" in str(e.value)
    assert items(world) == []


def make_other_copy(world, name):
    """A copy of another laptop that holds one helper's slip, and that slip on this laptop's copy too (before `up`
    starts); returns the other copy's folder and its helper."""
    if name == "cloud":
        return world.cloud, C
    helper = f"{name}-helper"
    pair = keys.generate_keypair()
    root = init_copy(world.tmp / name, name, world.tmp / "owner.pub", TEAM_FILE)
    data = helper_slip(helper, name, pair[1])
    for r in (root, world.laptop):
        install_slip(Copy.open(r), data, keys.sign(world.owner, data))
    store_helper_key(Copy.open(root), helper, pair[0])
    return root, helper


def arrive_by_sync(world, up, root, helper, agent):
    """The other copy adds its Agent (as its own helper, on its own copy), shares it, and the running `up` takes it in."""
    gk = world.open(root)
    out = gk.submit(helper, {"action": "add_item", "kind": "Agent", "item_id": agent,
                             "fields": {"name": "talk box", "tool": "talk box"}})
    assert out.outcome == "accepted", out
    assert not [o for o in sync(gk, world.shared) if o.outcome not in ("received",)]
    gk.close()
    assert up.call({"op": "sync"}, timeout=120)["ok"]
    assert rows(world, "MATCH (a:Agent {id: $a}) RETURN a.id AS id", a=agent) == [{"id": agent}]


@pytest.mark.parametrize("copy_name", ["cloud", "laptop-b"])
def test_record_refuses_another_copys_agent_that_arrived_by_sync(world, ups, copy_name):
    root, helper = make_other_copy(world, copy_name)
    up, _ = started(world, ups)
    other = f"agent-{copy_name}-talkbox"   # really in this copy's graph, made on another copy and synced in
    arrive_by_sync(world, up, root, helper, other)
    before = items(world)
    with pytest.raises(decided.DecidedError, match="not one of this copy's Agents"):
        rec(world, other, "A", "B")
    assert items(world) == before == []
    assert rows(world, "MATCH (:Agent)-[l:DECIDED]->(:Decided) RETURN l") == []


def test_the_copy_rule_for_an_agent_id(world):
    """The rule itself: another copy whose name starts with this copy's name (`laptop-b` against `laptop`) is not this copy's."""
    assert decided.is_copys_agent("agent-laptop-talkbox", "laptop") and decided.is_copys_agent("agent-laptop-0123456789abcdef", "laptop")
    assert not decided.is_copys_agent("agent-laptop-b-talkbox", "laptop") and not decided.is_copys_agent("agent-laptop-b-0123456789abcdef", "laptop")
    assert not decided.is_copys_agent("agent-laptop-", "laptop") and not decided.is_copys_agent("agent-other-talkbox", "laptop")
    assert decided.laptop_of("agent-laptop-b-x1", "laptop") is None and decided.laptop_of("agent-laptop-x1", "laptop") == "laptop"
    assert decided.laptop_of("agent-laptop-b-talkbox", "laptop") == "laptop-b"


# ---- the talk box makes its Agent ------------------------------------------------------------

def talkbox_rows(world):
    return rows(world, "MATCH (a:Agent) WHERE a.tool = 'talk box' RETURN a.id AS id, a.name AS name, a.tool AS tool ORDER BY id")


def test_talkbox_agent_adds_the_agent_once_and_returns_its_id(world, ups):
    start(world, ups)
    assert decided.talkbox_agent(world.laptop) == "agent-laptop-talkbox"
    assert talkbox_rows(world) == [{"id": "agent-laptop-talkbox", "name": "talk box", "tool": "talk box"}]
    assert decided.talkbox_agent(world.laptop) == "agent-laptop-talkbox"   # already there is success
    assert len(talkbox_rows(world)) == 1


def test_talkbox_agent_then_record_writes_a_line(world, ups):
    started(world, ups)
    agent = decided.talkbox_agent(world.laptop)
    assert rec(world, agent, "Answered in the box", "One line").startswith("Recorded the choice")
    assert [r["chose"] for r in items(world)] == ["Answered in the box"]


def test_two_talkbox_agent_calls_at_once_both_succeed_with_one_agent(world, ups):
    from concurrent.futures import ThreadPoolExecutor
    start(world, ups)
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(lambda _: decided.talkbox_agent(world.laptop), range(4)))
    assert got == ["agent-laptop-talkbox"] * 4
    assert len(talkbox_rows(world)) == 1


def test_talkbox_agent_says_so_when_up_is_not_running_or_the_folder_is_no_copy(world, tmp_path):
    with pytest.raises(decided.DecidedError, match="The gatekeeper is not running, so the talk box's Agent was not added"):
        decided.talkbox_agent(world.laptop)
    with pytest.raises(decided.DecidedError, match="is not a copy folder"):
        decided.talkbox_agent(tmp_path / "nowhere")


def test_talkbox_agent_gives_the_gatekeepers_reason_when_the_slip_lacks_add_agent(world, ups):
    install_slip_without(world, ["add Agent (name, tool)"])
    start(world, ups)
    with pytest.raises(decided.DecidedError, match="the gatekeeper did not take the talk box's Agent"):
        decided.talkbox_agent(world.laptop)
    assert talkbox_rows(world) == []


def _old_up(monkeypatch):
    real = hooks.client.call

    def old_up(copy_dir, request, timeout=2.0):
        if request.get("op") == "may_decide":
            return {"ok": False, "error": "unknown op 'may_decide'"}
        return real(copy_dir, request, timeout=timeout)
    monkeypatch.setattr(hooks.client, "call", old_up)


def test_with_an_older_up_a_missing_agent_is_still_refused_and_nothing_is_written(world, ups, monkeypatch):
    started(world, ups)
    _old_up(monkeypatch)
    with pytest.raises(decided.DecidedError, match="not in the team's record"):
        rec(world, "agent-laptop-nobody", "A", "B")
    assert items(world) == []
    assert rec(world, agent_id(world), "A", "B").startswith("Recorded the choice")   # an Agent that exists still works
    assert len(items(world)) == 1


def test_record_says_the_commands_words_when_up_stops_part_way_or_does_not_answer(world, ups, monkeypatch):
    started(world, ups)
    real = hooks.Gate.submit
    calls = []

    def stops(self, request, note=True):
        calls.append(request["action"])
        return real(self, request, note) if len(calls) == 1 else None
    monkeypatch.setattr(hooks.Gate, "submit", stops)
    with pytest.raises(decided.DecidedError, match="nothing was noted. Run the command again to finish it"):
        rec(world, agent_id(world), "A", "B")

    def silent(self, request, note=True):
        raise hooks.Abandon
    monkeypatch.setattr(hooks.Gate, "submit", silent)
    with pytest.raises(decided.DecidedError, match="recorded, and nothing was noted. Check again before asking twice"):
        rec(world, agent_id(world), "C", "D")


def test_the_read_shows_this_laptop_for_the_talk_boxs_lines(world, ups):
    started(world, ups)
    agent = talkbox(world)
    rec(world, agent, "Answered in the box", "One line was asked")
    [line] = read_json(world)["decided"]
    assert line["helper"]["agent"] == agent and line["helper"]["laptop"] == "laptop"
    assert "laptop laptop" in read(world).stdout


def test_laptop_of_reads_the_talk_boxs_id_and_any_id_with_this_copys_prefix():
    assert decided.laptop_of("agent-laptop-0123456789abcdef") == "laptop"
    assert decided.laptop_of("agent-laptop-talkbox") == "laptop"
    assert decided.laptop_of("agent-mac-b-talkbox") == "mac-b"
    assert decided.laptop_of("agent-laptop-odd", "laptop") == "laptop"
    assert decided.laptop_of("agent-laptop-odd") is None and decided.laptop_of(None) is None
