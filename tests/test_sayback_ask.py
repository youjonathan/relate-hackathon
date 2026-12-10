"""The ask at a turn's end, `sayback_ask` (docs/hooks.md, "The ask at a turn's end"): a helper that heard a
version and wrote no one-line reading of it is asked once, at its Stop, to write it. Claude Code and Codex, against
a real running `up`, with the fixtures of `test_hooks.py`.

Behind its own switch, off by default (`RELATE_SWITCHES_ON=sayback_ask` turns it on for a run); worded as an ask
from the team's setup, not as a fact; once per heard version and never again, even when the helper declined; not
when the helper wrote its line; nothing in `record` mode, for an inner helper, or when the helper cannot say it back."""

import json
import subprocess

import pytest

from gatekeeper import hooks, switches
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import first, second
from test_codex_hooks import CS, begin as codex_begin, chook, project  # noqa: F401
from test_hooks import SESSION, folder_of, hook, rows, sign, started, world  # noqa: F401

ON = {"RELATE_SWITCHES_ON": "sayback_ask"}
V1 = "version-laptop-v1"


def stop(world, env=ON, mode="tell", session=SESSION, extra=None):
    out, code, err = hook(world, "Stop", mode, session=session, extra={"stop_hook_active": False, **(extra or {})}, env=env)
    assert code == 0, err
    return out


def command_of(reason):
    return reason.split("by running: ", 1)[1]


def run_command(world, command, line="it keeps my task as it was"):
    return subprocess.run(command.replace('"one line"', json.dumps(line)), shell=True, capture_output=True, text=True,
                          cwd=folder_of(world), env=ENV, timeout=120)


def said(world, version=V1):
    return rows(world, "MATCH (:SaidBack)-[:OF]->(v:Version {id: $v}) RETURN count(*) AS n", v=version)[0]["n"]


def test_the_switch_is_off_by_default_and_the_reader_follows_the_environment(monkeypatch):
    monkeypatch.delenv(switches.ENV, raising=False)
    assert switches.is_on("sayback_ask") is False and switches.is_on("wake") is False
    monkeypatch.setenv(switches.ENV, "research, sayback_ask")
    assert switches.is_on("sayback_ask") is True and switches.is_on("wake") is False


def test_a_helper_that_heard_a_version_and_wrote_no_line_is_asked_once(world, ups):
    started(world, ups)
    out = stop(world)
    assert out["decision"] == "block"
    reason = out["reason"]
    # an ask from the team's setup, with the command filled in; not a fact about the helper
    assert reason.startswith("Before you stop, the team's setup asks one thing: record in one line what version "
                             f"{V1} means for your task, by running: ")
    assert f"say-back" in reason and f"--version {V1}" in reason and f"--session {SESSION}" in reason
    assert "heard" not in reason.split("by running")[0] and "you must" not in reason.lower()
    # never again, whether or not the helper did it
    for active in (False, True, False):
        assert stop(world, extra={"stop_hook_active": active}) is None


def test_the_command_in_the_ask_runs_as_written_and_records_the_line(world, ups):
    started(world, ups)
    reason = stop(world)["reason"]
    done = run_command(world, command_of(reason))
    assert done.returncode == 0, done.stderr
    assert said(world) == 1


def test_a_helper_that_already_wrote_its_line_is_not_asked(world, ups):
    started(world, ups)
    hooks.say_back(world.laptop, V1, "my own reading", folder_of(world), SESSION)
    assert said(world) == 1
    assert stop(world) is None


def test_with_the_switch_off_nothing_is_asked(world, ups):
    started(world, ups)
    assert stop(world, env={}) is None
    assert stop(world, env={"RELATE_SWITCHES_ON": "wake"}) is None
    assert stop(world)["decision"] == "block"  # and it was not used up by the looks above


def test_nothing_is_heard_nothing_is_asked(world, ups):
    # a session that heard nothing (its SessionStart never ran): no ask
    from test_hooks import start as start_up
    start_up(world, ups)
    assert stop(world) is None


def test_each_new_version_is_asked_about_once(world, ups):
    up, _ = started(world, ups)
    assert stop(world)["decision"] == "block"
    sign(world, up, second())
    hook(world, "UserPromptSubmit", extra={"prompt": "go on"})  # hears version 2
    reason = stop(world)["reason"]
    assert "version-laptop-v2" in reason and f"version {V1} " not in reason
    assert stop(world) is None


def test_record_mode_hears_nothing_so_asks_nothing(world, ups):
    started(world, ups, "record")
    assert stop(world, mode="record") is None


def test_the_ask_is_not_made_to_an_inner_helper(world, ups):
    started(world, ups)
    assert stop(world, extra={"agent_id": "inner-1", "agent_type": "x"}) is None


def test_codex_is_asked_once_at_stop_after_what_it_has_not_heard(world, ups):
    up, _ = codex_begin(world, ups)
    out, code, err = chook(world, "Stop", extra={"stop_hook_active": False}, env=ON)
    assert code == 0, err
    assert out["decision"] == "block" and out["reason"].startswith("Before you stop, the team's setup asks one thing")
    assert f"--session {CS}" in out["reason"] and f"--version {V1}" in out["reason"]
    assert chook(world, "Stop", extra={"stop_hook_active": True}, env=ON)[0] is None
    # off: nothing; and a version it has not heard still goes back as the reason to go on, as before
    sign(world, up, second())
    again = chook(world, "Stop", extra={"stop_hook_active": False}, env={})[0]
    assert again["decision"] == "block" and "team's setup asks" not in again["reason"]


def test_codex_not_asked_when_it_has_written_its_line(world, ups):
    codex_begin(world, ups)
    top, _ = project(world)
    hooks.say_back(world.laptop, V1, "my own reading", top, CS)
    assert chook(world, "Stop", extra={"stop_hook_active": False}, env=ON)[0] is None


def test_only_the_json_true_counts_as_on(monkeypatch, tmp_path):
    monkeypatch.delenv(switches.ENV, raising=False)
    file = tmp_path / "switches.json"
    monkeypatch.setattr(switches, "FILE", file)
    for text, wanted in (('{"wake": "false", "sayback_ask": 1}', False), ('{"wake": "true", "sayback_ask": "yes"}', False),
                         ('{"wake": true, "sayback_ask": false}', True), ('{"wake": [true], "sayback_ask": null}', False),
                         ("[true]", False), ("not json", False)):
        file.write_text(text)
        assert switches.is_on("wake") is wanted and switches.is_on("sayback_ask") is False, text


def test_thirty_heard_versions_are_asked_in_one_block_and_each_only_once(world, ups):
    started(world, ups)
    names = [f"version-laptop-h{n:02d}" for n in range(30)]
    with hooks.State(folder_of(world), SESSION) as st:
        st.agent("main")["told"] = ["version-laptop-v1", *names]
    out = stop(world)
    assert out["decision"] == "block"
    reason = out["reason"]
    assert reason.count("say-back") == 1 and "VERSION_ID" in reason
    assert all(f"- {n}\n" in reason + "\n" for n in [*names, "version-laptop-v1"])  # every one is named
    with hooks.State(folder_of(world), SESSION) as st:
        assert sorted(st.agent("main")["asked"]) == sorted([*names, "version-laptop-v1"])  # exactly those asked
    assert stop(world) is None  # one block, never again


def test_a_long_list_marks_asked_only_the_versions_it_named(world, ups, monkeypatch):
    started(world, ups)
    monkeypatch.setattr(hooks, "CONTEXT_MAX", 700)
    names = [f"version-laptop-h{n:02d}" for n in range(30)]
    with hooks.State(folder_of(world), SESSION) as st:
        st.agent("main")["told"] = names
    run = hooks.Run(world.laptop, "tell", "Jonathan", {"session_id": SESSION, "cwd": str(folder_of(world)), "hook_event_name": "Stop"})
    with hooks.State(folder_of(world), SESSION) as st:
        run.st = st
        monkeypatch.setenv(switches.ENV, "sayback_ask")
        reason = run.ask_text()
        named = [n for n in names if f"- {n}\n" in reason + "\n"]
        assert 0 < len(named) < 30 and sorted(st.agent("main")["asked"]) == sorted(named)


def test_in_stop_mode_a_stopped_helper_is_not_asked(world, ups):
    from test_hooks import stopped_helper
    stopped_helper(world, ups, "stop")
    assert stop(world, mode="stop") is None
    with hooks.State(folder_of(world), SESSION) as st:
        assert not st.agent("main").get("asked")  # nothing was marked asked
