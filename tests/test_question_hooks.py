"""What a helper hears about open questions (docs/hooks.md, "Open questions"): hook JSON fed to `run`
against a real running `up` in temporary folders, the `claim --option` command, the stop rule for an
option that was set aside, Codex's words, and that a copy with no Question (or the switch off) hears
and is stopped exactly as before.

Every `up` and every hook is a real subprocess, stopped by its process id. The passkey is a software
passkey, so these tests show the checks work, not that a real passkey protects anyone. No model is
called: the stand-in helper's own stop rule is only checked as a regular expression."""

import json
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from gatekeeper import hooks, questionhooks, research
from gatekeeper.changes import build_statement
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_raised_hooks import up_switch_on  # noqa: F401  (a fixture)
from test_changes import MAYA, first, second
from test_codex_hooks import CS, chook
from test_codex_hooks import context as codex_context
from test_fast_hooks import assert_same
from test_hooks import (CHOICE_DRAG, SESSION, agent_id, context, folder_of, hook, rows, sign, start,  # noqa: F401
                        world, write_tool)
from test_question_statements import IDEA, O1, O2, O3, Q1, Q2, TEXTS, TOP, V3, asking, picking
from test_research_notes import NOTE1

V4 = "version-laptop-v4"
SESSION_B = "33333333-aaaa-bbbb-cccc-444444444444"
SESSION_C = "55555555-aaaa-bbbb-cccc-666666666666"
SWITCH_ON = {"RELATE_SWITCHES_ON": "questions"}
TEXT_OPTION, EMAIL_OPTION = '"Text message sign-up"', '"Email link sign-up"'
STAND_IN = re.compile(r"(?:^|\. )Stop\.\s*$", re.M)  # `STOP_OPEN` of tools/real-session/standin_claude.py
SIGNER_SENTENCE = "Text message sign-up: picked for Which sign-up flow?"


def scene(world, ups, mode="tell", sessions=(SESSION, SESSION_B), env=SWITCH_ON, asked=True):
    """`up` running, version 1 signed, each session started (so its Agent exists), and the question asked."""
    up = start(world, ups)
    sign(world, up, first())
    for s in sessions:
        out, code, err = hook(world, "SessionStart", mode, session=s, extra={"source": "startup"}, env=env)
        assert code == 0, err
    if asked:
        ask_in_after_start(world, up)
    return up


def ask_in_after_start(world, up):
    answer = up.submit({"action": "add_item", "kind": "ResearchNote", "item_id": NOTE1, "fields": {
        "title": "One thing working perfectly", "summary": "a thread: one feature done well beats many",
        "address": "https://example.org/thread", "sha256": "", "read": "2026-12-05"}})
    assert answer["outcome"]["outcome"] == "accepted", answer
    sign(world, up, asking())


def claim_option(world, option, title, session=SESSION, extra=(), env=SWITCH_ON):
    return subprocess.run(
        [sys.executable, "-m", "gatekeeper.hooks", "claim", "--copy", str(world.laptop), "--option", option,
         "--session", session, *extra, title],
        capture_output=True, text=True, cwd=folder_of(world), env={**ENV, **env}, timeout=120)


def works_on_options(world, session=SESSION):
    return rows(world, "MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work)-[:SERVES]->(o:Option) "
                       "RETURN w.id AS work, w.title AS title, o.id AS option", a=agent_id(world, session))


def count(world, label):
    return rows(world, f"MATCH (n:{label}) RETURN count(n) AS n")[0]["n"]


def prompt(world, mode="tell", session=SESSION, env=SWITCH_ON):
    out, code, err = hook(world, "UserPromptSubmit", mode, session=session, env=env)
    assert code == 0, err
    return out


def pick(world, up):
    sign(world, up, picking())


# ---- a version that asks, and the session start ------------------------------------------------

def test_a_helper_hears_a_version_that_asks_with_both_options_and_the_command(world, ups, up_switch_on):
    up = scene(world, ups)
    text = context(prompt(world))
    assert ('This change asks a question that is not settled: "Which sign-up flow?" (question-laptop-q1). '
            f'Its options: {TEXT_OPTION} ({O1}), {EMAIL_OPTION} ({O2}).') in text
    line = [x for x in text.splitlines() if "-m gatekeeper.hooks claim" in x][0]
    assert f"--copy {world.laptop}" in line and f"--session {SESSION}" in line and "--option OPTION_ID" in line
    # the version's own facts still come first and the say-back statement still ends the block
    assert text.splitlines()[0].startswith("Maya made a change at ")
    assert text.splitlines()[-2].startswith("This helper's own reading of this change")  # the raise's sentence follows it
    assert text.splitlines()[-1] == questionhooks.CLASH_SENTENCE
    # the stand-in helper reads a say-back command after "is recorded by running:": the claim line must not use those words
    assert "is recorded by running:" not in line
    # the command runs as written, with the placeholders filled in
    command = line.split("with this command: ", 1)[1].replace("OPTION_ID", O1).replace('"task title"', '"from the context"')
    done = subprocess.run(command, shell=True, capture_output=True, text=True, cwd=folder_of(world),
                          env={**ENV, **SWITCH_ON}, timeout=120)
    assert done.returncode == 0 and "3 of 3 steps accepted" in done.stdout, done.stderr
    assert [w["title"] for w in works_on_options(world)] == ["from the context"]


def test_a_session_that_starts_after_the_question_hears_the_open_questions(world, ups):
    up = scene(world, ups, sessions=())
    out, code, err = hook(world, "SessionStart", "tell", session=SESSION_C, extra={"source": "startup"}, env=SWITCH_ON)
    assert code == 0, err
    text = context(out)
    live = text.index("The parts that are live now")
    assert text.index("Open questions, not settled (1):") > live  # after the live parts
    assert (f'"Which sign-up flow?" (question-laptop-q1) with options {TEXT_OPTION} ({O1}), {EMAIL_OPTION} ({O2}).') in text
    assert "--session " + SESSION_C in text and "--option OPTION_ID" in text


def test_claim_option_records_a_work_that_serves_the_option_and_the_next_start_names_it(world, ups):
    up = scene(world, ups)
    done = claim_option(world, O1, "Build text sign-up")
    assert done.returncode == 0, done.stderr
    assert f'Recorded the task "Build text sign-up" under {O1} (3 of 3 steps accepted).' in done.stdout
    assert [(w["title"], w["option"]) for w in works_on_options(world)] == [("Build text sign-up", O1)]
    out, code, err = hook(world, "SessionStart", "tell", extra={"source": "resume"}, env=SWITCH_ON)
    assert code == 0, err
    assert ('This session\'s current task is "Build text sign-up", serving the option "Text message sign-up" of the '
            'question "Which sign-up flow?", which is not settled; its work stays on its own branch.') in context(out)
    # the same session, the switch off: the plain sentence a task has always had
    off, _, _ = hook(world, "SessionStart", "tell", extra={"source": "resume"})
    assert "current task" not in context(off) and O1 not in context(off)  # the switch off: the session has no task to name


def test_claim_option_refuses_what_it_cannot_record_and_records_nothing(world, ups):
    up = scene(world, ups)
    works = count(world, "Work")
    bad = claim_option(world, "option-laptop-nope", "x")
    assert bad.returncode == 1 and "no option has the id option-laptop-nope" in bad.stderr
    notopt = claim_option(world, CHOICE_DRAG, "x")  # a part is not an option
    assert notopt.returncode == 1 and "no option has the id" in notopt.stderr
    assert count(world, "Work") == works and not works_on_options(world)
    pick(world, up)
    set_aside = claim_option(world, O2, "email")
    assert set_aside.returncode == 1
    assert "this option was set aside by Maya; no task was recorded" in set_aside.stderr
    picked = claim_option(world, O1, "text")
    assert picked.returncode == 1
    assert ('this option was picked and joined the plan as the part "Text message sign-up" (choice-laptop-texts); '
            'record a task for that part with: ') in picked.stderr
    assert f"--choice {TEXTS}" in picked.stderr
    assert count(world, "Work") == works and not works_on_options(world)


def test_claim_option_falls_back_to_the_read_only_server_when_up_does_not_know_the_op(world, ups, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    up = scene(world, ups)
    real = questionhooks.hooks.Gate.call
    monkeypatch.setattr(hooks.Gate, "call", lambda self, r: {"ok": False, "error": "unknown op 'option'"}
                        if r.get("op") == "option" else real(self, r))
    # in this process: claim straight through the function
    lines = hooks.claim(world.laptop, O1, "fallback", folder_of(world), SESSION, option=O1)
    assert "3 of 3 steps accepted" in lines[0]
    with pytest.raises(hooks.HooksError, match="no option has the id option-laptop-nope"):
        hooks.claim(world.laptop, "option-laptop-nope", "x", folder_of(world), SESSION, option="option-laptop-nope")


# ---- a version that picks ----------------------------------------------------------------------

def test_every_helper_hears_the_pick_with_what_it_rests_on(world, ups):
    up = scene(world, ups, sessions=(SESSION, SESSION_B, SESSION_C))
    pick(world, up)
    text = context(prompt(world, session=SESSION_C))  # a helper with no work on an option
    assert ('This change settles the question "Which sign-up flow?": Maya picked "Text message sign-up", which joins '
            'the plan as the part "Text message sign-up" (choice-laptop-texts). Set aside and kept: "Email link sign-up". '
            'The pick rests on: "One thing working perfectly".') in text
    assert not any(l.startswith("Your option") for l in text.splitlines())


def test_a_pick_that_rested_on_evidence_with_no_note_held_here_does_not_say_best_call(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    pick_row = {"question": "question-x", "question_title": "Which?", "option": "option-a", "option_title": "A",
                "part": "choice-a", "part_title": "A", "rested": "evidence", "notes": [], "set_aside": []}
    held = " ".join(questionhooks.picks_lines([pick_row], "Maya"))
    assert "The pick rests on notes this laptop does not hold." in held and "best call" not in held
    best = " ".join(questionhooks.picks_lines([{**pick_row, "rested": "best call"}], "Maya"))
    assert "The pick was the team's best call: nothing clear came back." in best and "rests on" not in best


def test_a_best_call_pick_says_so(world, ups):
    up = scene(world, ups)
    sign(world, up, picking(picks=((Q1, O1, TEXTS, "best call"),), rested_on=()))
    text = context(prompt(world))
    assert "The pick was the team's best call: nothing clear came back." in text and "rests on" not in text


def test_the_helper_on_the_picked_option_hears_it_first_and_carries_on(world, ups):
    up = scene(world, ups)
    assert claim_option(world, O1, "Build text sign-up").returncode == 0
    pick(world, up)
    lines = context(prompt(world)).splitlines()
    assert re.fullmatch(r'Your option "Text message sign-up" was picked by Maya at \d\d:\d\d\. It joins the plan as the '
                        r'part "Text message sign-up" \(choice-laptop-texts\)\. Carry on\.', lines[0]), lines[0]
    assert not STAND_IN.search(lines[0])
    # the helper's task now reads as picked at the next session start
    out, _, _ = hook(world, "SessionStart", "tell", extra={"source": "resume"}, env=SWITCH_ON)
    assert ('serving the option "Text message sign-up" of the question "Which sign-up flow?", which was picked and '
            'joined the plan as the part "Text message sign-up" (choice-laptop-texts).') in context(out)


def test_the_helper_on_the_other_option_is_told_to_stop_in_the_first_line(world, ups):
    up = scene(world, ups)
    assert claim_option(world, O2, "Build email sign-up", SESSION_B).returncode == 0
    pick(world, up)
    first_line = context(prompt(world, session=SESSION_B)).splitlines()[0]
    assert re.fullmatch(r'Your option "Email link sign-up" was set aside by Maya at \d\d:\d\d, who picked "Text message '
                        r'sign-up"\. Leave your files and your branch as they are\. Stop\.', first_line), first_line
    assert STAND_IN.search(first_line)  # the stand-in helper's own stop rule
    out, _, _ = hook(world, "SessionStart", "tell", session=SESSION_B, extra={"source": "resume"}, env=SWITCH_ON)
    assert 'which was set aside by Maya; its files and its branch stay as they are.' in context(out)


def test_a_helper_with_work_on_a_part_hears_the_option_sentence_before_the_opening(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    hook(world, "SessionStart", "tell", session=SESSION_B, extra={"source": "startup"}, env=SWITCH_ON)
    ask_in_after_start(world, up)
    assert claim_option(world, O2, "Build email sign-up", SESSION_B).returncode == 0
    done = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "claim", "--copy", str(world.laptop), "--choice",
                           CHOICE_DRAG, "--session", SESSION_B, "drag"], capture_output=True, text=True,
                          cwd=folder_of(world), env=ENV, timeout=120)
    assert done.returncode == 0, done.stderr
    pick(world, up)
    lines = context(prompt(world, session=SESSION_B)).splitlines()
    assert lines[0].endswith("Stop.") and lines[0].startswith('Your option "Email link sign-up"')
    assert lines[1].startswith("Maya made a change at ")  # the sorting's own opening follows


# ---- stop mode ---------------------------------------------------------------------------------

def refusal(world, session, mode="stop", env=SWITCH_ON, tool="Write"):
    out, code, err = hook(world, "PreToolUse", mode, session=session, env=env,
                          extra=write_tool(folder_of(world) / "a.py", tool))
    assert code == 0, err
    return out


def test_stop_mode_refuses_the_helper_whose_option_was_set_aside_and_nobody_else(world, ups):
    up = scene(world, ups, "stop", sessions=(SESSION, SESSION_B, SESSION_C))
    assert claim_option(world, O1, "Build text sign-up", SESSION).returncode == 0
    assert claim_option(world, O2, "Build email sign-up", SESSION_B).returncode == 0
    assert refusal(world, SESSION_B) is None  # nothing is settled yet
    pick(world, up)
    out = refusal(world, SESSION_B)
    reason = out["hookSpecificOutput"]["permissionDecisionReason"]
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert reason.startswith('Your option "Email link sign-up" was set aside by Maya at ')
    assert ', who picked "Text message sign-up". Leave your files and your branch as they are. Stop.' in reason
    assert f'Sentence from Maya, word for word: "{SIGNER_SENTENCE}"' in reason
    assert refusal(world, SESSION) is None and refusal(world, SESSION_C) is None  # the picked helper and a bystander pass
    # a later task does not clear it: the set-aside helper claims a part and is still refused
    assert subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "claim", "--copy", str(world.laptop), "--choice",
                           CHOICE_DRAG, "--session", SESSION_B, "drag"], capture_output=True, text=True,
                          cwd=folder_of(world), env=ENV, timeout=120).returncode == 0
    assert refusal(world, SESSION_B, tool="Edit")["hookSpecificOutput"]["permissionDecision"] == "deny"
    # it was told the pick in the refusal, and so it is not told again at its next step
    assert context(prompt(world, "stop", SESSION)).splitlines()[0].startswith('Your option "Text message sign-up" was picked')


def later(world, up, goes=()):
    """A small change after the pick: it replaces the version that made the pick."""
    stays = tuple(p for p in tuple(TOP) + (TEXTS,) if p not in goes)
    sign(world, up, build_statement(MAYA, "laptop", V4, IDEA, "A small fix to the plan", "typo", V3, stays, goes, ()))


def test_tell_mode_a_set_aside_helper_still_hears_it_when_another_change_replaces_the_pick(world, ups):
    up = scene(world, ups, "tell")
    assert claim_option(world, O2, "Build email sign-up", SESSION_B).returncode == 0
    assert claim_option(world, O1, "Build text sign-up", SESSION).returncode == 0
    prompt(world, session=SESSION_B)  # hears the asking version
    pick(world, up)
    later(world, up)  # the pick's version is replaced before either helper's next step
    lines = context(prompt(world, session=SESSION_B)).splitlines()
    assert re.fullmatch(r'Your option "Email link sign-up" was set aside by Maya at \d\d:\d\d, who picked "Text message '
                        r'sign-up"\. Leave your files and your branch as they are\. Stop\.', lines[0]), lines
    assert lines[1].startswith("A change is current: version version-laptop-v4") and sum("set aside" in l for l in lines) == 1
    picked = context(prompt(world, session=SESSION)).splitlines()[0]
    assert picked.startswith('Your option "Text message sign-up" was picked by Maya at ') and picked.endswith("Carry on.")
    # said once: a later change does not say it again
    sign(world, up, build_statement(MAYA, "laptop", "version-laptop-v5", IDEA, "Another fix", "typo", V4,
                                    tuple(TOP) + (TEXTS,), (), ()))
    assert "set aside" not in context(prompt(world, session=SESSION_B))


def test_stop_mode_still_blocks_when_another_change_replaces_the_pick(world, ups):
    up = scene(world, ups, "stop")
    assert claim_option(world, O2, "Build email sign-up", SESSION_B).returncode == 0
    pick(world, up)
    later(world, up)
    out = refusal(world, SESSION_B)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert out["hookSpecificOutput"]["permissionDecisionReason"].startswith('Your option "Email link sign-up" was set aside')
    # the refusal carried the set-aside sentence, which sits on the newest current version: it is heard
    assert V4 in heard_of(world, SESSION_B)
    refusal(world, SESSION_B)
    assert V4 in heard_of(world, SESSION_B) and V3 not in heard_of(world, SESSION_B)


def heard_of(world, session):
    return {r["id"] for r in rows(world, "MATCH (:Agent {id: $a})-[:HEARD]->(:Heard)-[:OF]->(v:Version) RETURN v.id AS id",
                                  a=agent_id(world, session))}


def test_stop_mode_records_the_pick_heard_when_the_pick_is_still_current(world, ups):
    up = scene(world, ups, "stop")
    assert claim_option(world, O2, "Build email sign-up", SESSION_B).returncode == 0
    pick(world, up)
    refusal(world, SESSION_B)
    assert V3 in heard_of(world, SESSION_B)


def test_a_helper_stopped_for_a_dropped_part_and_a_set_aside_option_is_given_both_reasons(world, ups):
    up = scene(world, ups, "stop")
    assert claim_option(world, O2, "Build email sign-up", SESSION_B).returncode == 0
    assert subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "claim", "--copy", str(world.laptop), "--choice",
                           CHOICE_DRAG, "--session", SESSION_B, "drag"], capture_output=True, text=True,
                          cwd=folder_of(world), env=ENV, timeout=120).returncode == 0
    pick(world, up)
    later(world, up, goes=("choice-laptop-calendar",))  # the version that drops the part (drag is under it) replaces the pick's
    reason = refusal(world, SESSION_B)["hookSpecificOutput"]["permissionDecisionReason"]
    aside, dropped = reason.find("was set aside by Maya"), reason.find("was dropped by Maya")
    assert 0 <= aside < dropped, reason
    assert "The gatekeeper's sorting stops this helper." in reason and "A small fix to the plan" in reason
    heard = rows(world, "MATCH (:Agent {id: $a})-[:HEARD]->(:Heard)-[:OF]->(v:Version) RETURN v.id AS id",
                 a=agent_id(world, SESSION_B))
    assert V4 in {r["id"] for r in heard}  # the version whose sentence the refusal carried is heard


def test_the_ai_helpers_first_line_is_the_option_sentence_for_an_option_helper(world, ups, monkeypatch):
    from gatekeeper.pagedata import ReadOnlyConnection
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    up = scene(world, ups, "tell")
    assert claim_option(world, O2, "Build email sign-up", SESSION_B).returncode == 0
    pick(world, up)
    conn = ReadOnlyConnection(world.laptop / "graph")
    try:
        mine, other = agent_id(world, SESSION_B), agent_id(world, SESSION)
        line = questionhooks.first_sentence(conn, mine, [V3])
        assert line.startswith('Your option "Email link sign-up" was set aside by Maya at ') and line.endswith("Stop.")
        assert questionhooks.first_sentence(conn, other, [V3]) is None  # no work on an option: the usual opening
        monkeypatch.delenv("RELATE_SWITCHES_ON")
        assert questionhooks.first_sentence(conn, mine, [V3]) is None
    finally:
        conn.close()


def test_the_set_aside_check_asks_nothing_of_up_with_the_switch_off(monkeypatch):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    run = hooks.Run.__new__(hooks.Run)
    run.mode = "stop"
    run.copy = Path("/nonexistent-copy")  # a copy with no run file
    monkeypatch.setattr(hooks.Run, "view", lambda self, *a, **k: pytest.fail("the view was read with the switch off"))
    assert run.set_aside() is None


def test_tell_and_record_modes_stop_nobody(world, ups):
    up = scene(world, ups, "tell")
    assert claim_option(world, O2, "Build email sign-up", SESSION_B).returncode == 0
    pick(world, up)
    assert refusal(world, SESSION_B, "tell") is None
    assert refusal(world, SESSION_B, "record") is None
    assert hook(world, "UserPromptSubmit", "record", session=SESSION_B, env=SWITCH_ON)[0] is None  # nothing is said
    assert hook(world, "PostToolUse", "record", session=SESSION_B, env=SWITCH_ON, extra=write_tool(folder_of(world) / "a.py"))[0] is None


def test_the_stop_mode_session_start_of_a_set_aside_helper_names_no_command(world, ups):
    up = scene(world, ups, "stop")
    assert claim_option(world, O2, "Build email sign-up", SESSION_B).returncode == 0
    pick(world, up)
    out, _, _ = hook(world, "SessionStart", "stop", session=SESSION_B, extra={"source": "resume"}, env=SWITCH_ON)
    assert "Stop." in context(out) and "--option OPTION_ID" not in context(out)


def test_the_stop_mode_session_start_of_a_set_aside_helper_offers_no_decide_command(world, ups):
    """`decides()` takes the same stopped check as `tell`: a helper whose option was set aside is refused every call."""
    env = {"RELATE_SWITCHES_ON": "questions,decided"}
    up = scene(world, ups, "stop", env=env)
    assert claim_option(world, O2, "Build email sign-up", SESSION_B, env=env).returncode == 0
    out, _, _ = hook(world, "SessionStart", "stop", session=SESSION, extra={"source": "resume"}, env=env)
    assert "This helper's own choices" in context(out)  # the picked helper is not stopped: it is offered the command
    pick(world, up)
    out, _, _ = hook(world, "SessionStart", "stop", session=SESSION_B, extra={"source": "resume"}, env=env)
    assert "Stop." in context(out) and "This helper's own choices" not in context(out)


# ---- the switch off, and a copy with no question -----------------------------------------------

NEW_WORDS = ("question", "option", "Option")


def test_with_the_switch_off_a_helper_hears_and_is_stopped_exactly_as_before(world, ups):
    up = scene(world, ups, "stop", env={})
    assert claim_option(world, O2, "Build email sign-up", SESSION_B).returncode == 0
    text = context(prompt(world, "stop", SESSION, env={}))
    assert not [w for w in ("settled", "asks a question", "--option") if w in text]
    plain_entry = {k: v for k, v in hooks.read_view(world.laptop, agent_id(world), None, True)["versions"]["version-laptop-v2"].items()
                   if k not in ("asks", "picks", "mine")}
    assert text == hooks.version_facts(plain_entry, hooks.plain(f"{folder_of(world).name} {SESSION[:8]}", 100), world.laptop, SESSION)
    pick(world, up)
    assert refusal(world, SESSION_B, env={}) is None                   # nobody is stopped
    after = context(prompt(world, "stop", SESSION_B, env={}))
    assert "set aside" not in after and "settles the question" not in after and "Stop." not in after
    out, _, _ = hook(world, "SessionStart", "stop", session=SESSION_C, extra={"source": "startup"}, env={})
    assert "Open questions" not in context(out)


FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "main_hook_texts.json").read_text(encoding="utf-8"))
SRC = str(Path(hooks.__file__).resolve().parents[1])
LIVE = [["choice-a", "Drag to reorder"], ["choice-b", "List view"]]
ASKS_PICKS_MINE = {
    "asks": [{"id": "question-x", "title": "Which?", "options": [{"id": "option-a", "title": "A"}]}],
    "picks": [{"question": "question-x", "question_title": "Which?", "option": "option-a", "option_title": "A",
               "part": "choice-a", "part_title": "A", "rested": "evidence", "notes": ["n"], "set_aside": []}],
    "mine": [{"work": "w", "work_title": "t", "option": "option-b", "option_title": "B", "question": "question-x",
              "question_title": "Which?", "state": "set aside", "by": "maya", "at": "2026-12-06T11:02:00Z",
              "version": "version-x2", "sentence": "s", "part": "choice-a", "part_title": "A", "picked_title": "A"}]}


def main_text(text):
    """A text from the fixture, with this checkout's own program paths put back in."""
    return text.replace("<SRC>", SRC).replace("<PYTHON>", sys.executable)


def fixture_entry(name):
    sample = {"no answer": {}, "carry on": {"answer": "carry on"}, "warning": {"answer": "warning"},
              "stop": {"answer": "stop"}, "long": {"answer": "carry on"}}[name]
    why_drop = [{"way": "dropped choice", "choice_title": "Drag to reorder", "dropped_root_title": "Drag to reorder",
                 "file": None, "needed_title": None, "dropped_titles": []}]
    why_shared = [{"way": "shared file", "choice_title": None, "dropped_root_title": None, "file": "a.py",
                   "needed_title": None, "dropped_titles": ["Drag to reorder"]}]
    drag = [{"id": "c1", "title": "Drag to reorder"}]
    e = {"id": "version-x2", "signer": "maya", "at": "2026-12-06T11:02:00Z", "sentence": "Drop drag and drop; keep the list.",
         "heard": False, "answer": None, "why": [], "dropped": [], **sample}
    if name == "warning":
        e.update(why=why_shared, dropped=drag)
    if name == "stop":
        e.update(why=why_drop, dropped=drag)
    if name == "long":
        e.update(sentence="s" * 1400, dropped=[{"id": f"c{i}", "title": f"part {i} " + "x" * 30} for i in range(40)])
    return {**e, **ASKS_PICKS_MINE}  # question facts the switch off must leave out


def test_with_the_switch_off_every_text_is_the_text_main_gave(monkeypatch):
    """The reference texts in tests/fixtures/main_hook_texts.json were made by `main`'s own code, on a laptop in
    Pacific time (the words hold clock times): the zone is pinned so the test is the same on every machine."""
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    time.tzset()
    try:
        check_main_texts()
    finally:
        monkeypatch.undo()
        time.tzset()


def check_main_texts():
    copy = "/copies/laptop"
    for key, expected in FIXTURE["version_facts"].items():
        name, codex, with_copy = key.split("|")
        found = hooks.version_facts(fixture_entry(name), "agent", copy if with_copy == "copy=True" else None,
                                    "SESSION-1", codex == "codex=True", option_copy=copy)
        assert found == main_text(expected), key
    for key, expected in FIXTURE["deny_reason"].items():
        name, shown = key.split("|")
        assert hooks.deny_reason(fixture_entry(name), None if shown == "None" else int(shown)) == main_text(expected), key
    option_work = {"id": "w", "title": "t", "choice": "option-b", "option": "option-b"}
    options = [ASKS_PICKS_MINE["mine"][0]]
    assert hooks.intro_text(copy, LIVE, option_work, None, options) == main_text(FIXTURE["intro_text"]["no work"])
    assert hooks.intro_text(copy, LIVE, option_work, "SESSION-1", options) == main_text(FIXTURE["intro_text"]["no work, codex"])
    assert hooks.intro_text(copy, [], option_work, None, options) == main_text(FIXTURE["intro_text"]["no part live"])
    part_work = {"id": "w", "title": "drag", "choice": "choice-a"}
    assert hooks.intro_text(copy, LIVE, part_work, None, options) == main_text(FIXTURE["intro_text"]["work on a part"])
    assert questionhooks.first_sentence(lambda *a: pytest.fail("the graph was asked with the switch off"), "agent-x", ["v"]) is None


def test_with_the_switch_off_a_note_refuses_an_option_and_a_question_as_main_did(monkeypatch):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    found = {"q1": ("Question", "Which?"), "o1": ("Option", "Text"), "c1": ("Choice", "Part"), "n1": ("ResearchNote", "n")}
    said = {}
    for item in ("q1", "o1", "n1"):
        with pytest.raises(research.ResearchError) as e:
            research._check_targets([("SUPPORTS", item)], found, None)
        said[item] = str(e.value)
    assert said["q1"] == FIXTURE["research"]["q1"] and said["n1"] == FIXTURE["research"]["n1"]
    assert said["o1"] == FIXTURE["research"]["missing"].replace("missing", "o1")  # an unknown id's refusal
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    research._check_targets([("SUPPORTS", "o1")], found, None)
    with pytest.raises(research.ResearchError, match="change, an idea or an option, so nothing"):
        research._check_targets([("SUPPORTS", "q1")], found, None)


def test_with_the_switch_off_claim_option_and_a_note_on_an_option_record_nothing(world, ups):
    up = scene(world, ups, "tell", env={})
    works, notes = count(world, "Work"), count(world, "ResearchNote")
    done = claim_option(world, O1, "x", env={})
    assert done.returncode == 1 and done.stderr.strip().count("\n") == 0 and "switched off" in done.stderr
    noted = note_cmd(world, "--supports", O1, env={})
    assert noted.returncode == 1 and f"no item has the id {O1}, so nothing was recorded" in noted.stderr
    assert count(world, "Work") == works and count(world, "ResearchNote") == notes and not works_on_options(world)


def test_a_copy_with_no_question_is_what_it_was(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = hook(world, "SessionStart", "tell", extra={"source": "startup"}, env=SWITCH_ON)
    assert code == 0, err
    assert "Open questions" not in context(out)
    sign(world, up, second())
    view = hooks.read_view(world.laptop, agent_id(world), None, True)
    assert "options" not in view and "open_questions" not in view
    assert all(not {"asks", "picks", "mine"} & set(e) for e in view["versions"].values())
    # the same words with the switch on and off, and the text is the plain facts
    on, off = (context(hook(world, "UserPromptSubmit", "tell", session=s, env=e)[0]).replace(s, "S").replace(s[:8], "S")
               for s, e in ((SESSION, SWITCH_ON), (SESSION_B, {})))
    assert on.replace("\n" + questionhooks.CLASH_SENTENCE, "") == off  # only the raise's sentence differs
    assert questionhooks.facts(lambda stmt, params: [], "agent-x", ["version-x"]) == {}


# ---- the same view through the gatekeeper and through the read-only server ----------------------

def test_up_and_the_read_only_server_give_the_same_view_with_questions(world, ups):
    up = scene(world, ups)
    assert claim_option(world, O1, "Build text sign-up").returncode == 0
    assert claim_option(world, O2, "Build email sign-up", SESSION_B).returncode == 0
    person = hooks.named_id(world.laptop, "Person", MAYA)
    agents = (agent_id(world), agent_id(world, SESSION_B), agent_id(world, "nobody"))
    for who in agents:
        assert_same(world.laptop, who, person)
    view = hooks.read_view(world.laptop, agent_id(world), person, True)
    assert [o["state"] for o in view["options"]] == ["open"] and view["open_questions"][0]["id"] == Q1
    pick(world, up)
    for who in agents:
        assert_same(world.laptop, who, person)
    b = hooks.read_view(world.laptop, agent_id(world, SESSION_B), person, True)
    assert b["options"][0]["state"] == "set aside" and b["options"][0]["by"] == MAYA
    assert b["versions"]["version-laptop-v3"]["mine"][0]["state"] == "set aside"


def test_the_option_op_answers_for_each_state(world, ups):
    up = scene(world, ups)
    nope = up.call({"op": "option", "id": "option-laptop-nope"})
    assert nope["ok"] and nope["found"] is False
    assert up.call({"op": "option"})["ok"] is False and up.call({"op": "option", "id": 4})["ok"] is False
    first_answer = up.call({"op": "option", "id": O1})
    assert (first_answer["found"], first_answer["question"], first_answer["question_title"], first_answer["state"],
            first_answer["part"]) == (True, Q1, "Which sign-up flow?", "open", None)
    pick(world, up)
    assert up.call({"op": "option", "id": O1})["state"] == "picked" and up.call({"op": "option", "id": O1})["part"] == TEXTS
    other = up.call({"op": "option", "id": O2})
    assert other["state"] == "set aside" and other["part"] is None
    before = up.call({"op": "status"})["status"]["last_change"]
    for _ in range(5):
        up.call({"op": "option", "id": O1})
    assert up.call({"op": "status"})["status"]["last_change"] == before


# ---- Codex -------------------------------------------------------------------------------------

def test_codex_hears_the_same_words_within_its_cap_and_does_the_claim_option(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = chook(world, "SessionStart", "tell", CS, {"source": "startup"}, env=SWITCH_ON)
    assert code == 0, err
    ask_in_after_start(world, up)
    out, code, err = chook(world, "UserPromptSubmit", "tell", CS, env=SWITCH_ON)
    text = codex_context(out)
    assert 'This change asks a question that is not settled: "Which sign-up flow?"' in text
    assert f"--session {CS}" in text and "--option OPTION_ID" in text and len(text) <= hooks.CODEX_CONTEXT_MAX
    command = f'{[l for l in text.splitlines() if "--option OPTION_ID" in l][0].split("with this command: ", 1)[1]}'
    command = command.replace("OPTION_ID", O2).replace('"task title"', '"codex email"')
    done, code, err = chook(world, "PreToolUse", "tell", CS, {"tool_name": "Bash", "tool_use_id": "call_1",
                                                               "tool_input": {"command": command}}, env=SWITCH_ON)
    assert code == 0 and done["hookSpecificOutput"]["permissionDecision"] == "allow", (done, err)
    assert "3 of 3 steps accepted" in done["hookSpecificOutput"]["updatedInput"]["command"]
    assert rows(world, "MATCH (:Agent {id: $a})-[:TOOK]->(w:Work)-[:SERVES]->(o:Option) RETURN o.id AS o",
                a=hooks.agent_item_id("laptop", CS)) == [{"o": O2}]
    pick(world, up)
    out, code, err = chook(world, "UserPromptSubmit", "tell", CS, env=SWITCH_ON)
    text = codex_context(out)
    assert STAND_IN.search(text.splitlines()[0]) and text.splitlines()[0].startswith('Your option "Email link sign-up"')
    assert "The pick rests on:" in text and len(text) <= hooks.CODEX_CONTEXT_MAX
    refused, code, err = chook(world, "PreToolUse", "stop", CS, {"tool_name": "apply_patch", "tool_use_id": "call_2",
                                                                  "tool_input": {"command": "*** Begin Patch\n*** Add File: x.py\n+1\n*** End Patch"}},
                               env=SWITCH_ON)
    assert refused["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_the_codex_text_keeps_the_question_lines_when_it_is_cut_to_the_cap(world, ups, monkeypatch):
    entry = {"id": "version-x", "signer": "maya", "at": "2026-12-06T11:02:00Z", "sentence": "s" * 1400, "heard": False,
             "answer": "carry on", "why": [], "dropped": [{"id": f"c{i}", "title": f"part {i} " + "x" * 30} for i in range(40)],
             "asks": [{"id": "question-laptop-q1", "title": "Which sign-up flow?",
                       "options": [{"id": f"option-laptop-{i}", "title": f"option number {i} " + "y" * 20} for i in range(12)]}],
             "picks": [], "mine": []}
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    text = hooks.version_facts(entry, "agent", world.laptop, "S", codex=True, option_copy=world.laptop)
    assert len(text) <= hooks.CODEX_CONTEXT_MAX
    assert "This change asks a question" in text and text.splitlines()[0].startswith("Maya made a change")


# ---- research: an option as a note's target -----------------------------------------------------

def note_cmd(world, *args, session=SESSION, env=SWITCH_ON):
    return subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "note", "--copy", str(world.laptop), "--session",
                           session, "--title", "Volunteer interview", "--summary", "never reads email on her phone",
                           "--address", "https://example.org/interview", *args],
                          capture_output=True, text=True, cwd=folder_of(world), env={**ENV, **env}, timeout=120)


def test_a_note_may_support_contradict_or_concern_an_option(world, ups):
    up = scene(world, ups)
    done = note_cmd(world, "--supports", O1, "--contradicts", O2)
    assert done.returncode == 0, done.stderr
    assert f"supports Option" in done.stdout and f"contradicts Option" in done.stdout
    linked = rows(world, "MATCH (n:ResearchNote {title: 'Volunteer interview'})-[r]->(o:Option) "
                         "RETURN type(r) AS link, o.id AS option ORDER BY option")
    assert linked == [{"link": "SUPPORTS", "option": O1}, {"link": "CONTRADICTS", "option": O2}]
    more = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "note-link", "--copy", str(world.laptop), "--session",
                           SESSION, "--note", rows(world, "MATCH (n:ResearchNote {title: 'Volunteer interview'}) RETURN n.id AS id")[0]["id"],
                           "--concerns", O1], capture_output=True, text=True, cwd=folder_of(world),
                          env={**ENV, **SWITCH_ON}, timeout=120)
    assert more.returncode == 0, more.stderr


@pytest.mark.parametrize("target, why", [
    (Q1, "is a Question"), ("question-laptop-nope", "no item has the id"),
    ("agent-laptop-nobody", "no item has the id")])
def test_a_note_still_refuses_what_is_not_a_target(world, ups, target, why):
    up = scene(world, ups)
    done = note_cmd(world, "--supports", target)
    assert done.returncode == 1 and why in done.stderr
    assert rows(world, "MATCH (n:ResearchNote {title: 'Volunteer interview'}) RETURN count(n) AS n") == [{"n": 0}]


def test_the_slip_lines_name_the_new_links():
    assert "link Work SERVES Option" in hooks.SLIP_LINES
    for stance in research.STANCES:
        assert f"link ResearchNote {stance} Option" in research.SLIP_LINES and f"link ResearchNote {stance} Option" in hooks.SLIP_LINES
    assert hooks._HOOK_SLIP_LINES[-4] == "link Ask ABOUT Work"  # the raise's three lines follow the ask lines


# ---- the words ---------------------------------------------------------------------------------

def test_no_pronoun_for_a_person_and_no_signed_in_any_text(monkeypatch):
    entry = {"id": "version-x", "signer": "maya", "at": "2026-12-06T11:02:00Z", "sentence": "text first", "heard": False,
             "answer": None, "why": [], "dropped": [],
             "asks": [{"id": "question-a", "title": "Which?", "options": [{"id": "option-a", "title": "A"}, {"id": "option-b", "title": "B"}]}],
             "picks": [{"question": "question-a", "question_title": "Which?", "option": "option-a", "option_title": "A",
                        "part": "choice-a", "part_title": "A", "rested": "evidence", "notes": ["a note"],
                        "set_aside": [{"id": "option-b", "title": "B"}]}],
             "mine": [{"work": "w", "work_title": "t", "option": "option-b", "option_title": "B", "question": "question-a",
                       "question_title": "Which?", "state": "set aside", "by": "maya", "at": "2026-12-06T11:02:00Z",
                       "version": "version-x", "sentence": "text first", "part": "choice-a", "part_title": "A", "picked_title": "A"},
                      {"work": "w2", "work_title": "t", "option": "option-a", "option_title": "A", "question": "question-a",
                       "question_title": "Which?", "state": "picked", "by": "maya", "at": "2026-12-06T11:02:00Z",
                       "version": "version-x", "sentence": "text first", "part": "choice-a", "part_title": "A", "picked_title": "A"}]}
    view = {"options": [dict(entry["mine"][0])], "open_questions": [{"id": "question-b", "title": "T", "options": [{"id": "option-c", "title": "C"}]}]}
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    texts = [questionhooks.deny_reason(entry["mine"][0]),
             questionhooks.open_questions_line(view["open_questions"], "/copy", "S"),
             questionhooks.task_line({"id": "w", "title": "t"}, view["options"]),
             *sum(questionhooks.version_lines(entry, "/copy", "S"), [])]
    assert all(texts) and len(texts) >= 6
    for t in texts:
        assert not re.search(r"\b(he|she|him|her|his|hers|himself|herself)\b", t, re.I), t
        assert not re.search(r"\bsign(ed|s)?\b", t, re.I), t


# ---- the AI helpers screen says what the hooks say, and "heard the pick" is one rule ---------------

def other_idea(world, up):
    """Another idea's two versions (w1, then w2 which asks a question of its own)."""
    sign(world, up, build_statement(MAYA, "laptop", "version-laptop-w1", "idea-laptop-i2", "Another idea", "", "", (), (),
                                    [("choice-laptop-x2", "version-laptop-w1", "Thing")], "Other idea"))
    sign(world, up, build_statement(MAYA, "laptop", "version-laptop-w2", "idea-laptop-i2", "Open question: colour", "undecided",
                                    "version-laptop-w1", ("choice-laptop-x2",), (), (), asks=[(Q2, "", "Which colour?")],
                                    options=[(O3, Q2, "Blue"), ("option-laptop-o4", Q2, "Green")]))


def hears_first(world, agent, vid):
    """What the hooks' own view would say first for the version: its first `mine` line that is not open."""
    mine = hooks.read_view(world.laptop, agent, None, True)["versions"][vid]["mine"]
    return next((questionhooks.set_aside_sentence(m) if m["state"] == "set aside" else questionhooks.picked_sentence(m)
                 for m in mine if m["state"] != "open"), None)


def test_the_ai_helpers_first_line_for_a_version_is_what_the_hooks_say_first_for_it(world, ups, monkeypatch):
    from gatekeeper.pagedata import ReadOnlyConnection
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    up = scene(world, ups, "tell")
    assert claim_option(world, O2, "Build email sign-up", SESSION_B).returncode == 0
    other_idea(world, up)       # another idea's current versions, made before the pick
    pick(world, up)
    mine = agent_id(world, SESSION_B)
    conn = ReadOnlyConnection(world.laptop / "graph")
    try:
        # w2 is current and the pick's still-current version v3 is another current version of the copy: only v3 carries the line
        for vid in ("version-laptop-w2", V3):
            assert questionhooks.first_sentence(conn, mine, [vid]) == hears_first(world, mine, vid), vid
        assert questionhooks.first_sentence(conn, mine, ["version-laptop-w2"]) is None
        assert questionhooks.first_sentence(conn, mine, [V3]).endswith("Stop.")
        later(world, up)          # v4 replaces the pick's version: the line moves to the newest current version
        for vid in ("version-laptop-w2", V4):
            assert questionhooks.first_sentence(conn, mine, [vid]) == hears_first(world, mine, vid), vid
        assert questionhooks.first_sentence(conn, mine, ["version-laptop-w2"]) is None
        assert questionhooks.first_sentence(conn, mine, [V4]).startswith('Your option "Email link sign-up" was set aside')
    finally:
        conn.close()


def test_a_helper_that_heard_a_later_version_of_another_idea_is_still_told_its_option_was_set_aside(world, ups):
    up = scene(world, ups, "tell")
    assert claim_option(world, O2, "Build email sign-up", SESSION_B).returncode == 0
    prompt(world, session=SESSION_B)   # hears the asking version
    pick(world, up)                    # a pick the helper has not heard (it arrived late)
    other_idea(world, up)              # made after the pick, in another idea
    mine = agent_id(world, SESSION_B)
    hid = hooks.heard_item_id(world.laptop.name, mine, "version-laptop-w2")
    for step in ({"action": "add_item", "kind": "Heard", "item_id": hid, "fields": {}},
                 {"action": "add_link", "link": "OF", "from_id": hid, "to_id": "version-laptop-w2"},
                 {"action": "add_link", "link": "HEARD", "from_id": mine, "to_id": hid}):
        assert up.submit(step)["outcome"]["outcome"] == "accepted"
    time.sleep(1.1)                    # the signing times have whole seconds: v4 is the newest change
    later(world, up)                   # the pick's version is replaced
    lines = context(prompt(world, session=SESSION_B)).splitlines()
    assert 'Your option "Email link sign-up" was set aside by Maya' in "\n".join(lines), lines


def test_the_screen_shows_the_set_aside_line_the_helper_was_told_after_it_heard_a_later_change(world, ups, monkeypatch):
    from gatekeeper.pagedata import PageData
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    up = scene(world, ups, "tell")
    assert claim_option(world, O2, "Build email sign-up", SESSION_B).returncode == 0
    prompt(world, session=SESSION_B)   # hears the asking version
    pick(world, up)                    # the pick's version is v3
    later(world, up)                   # v4 replaces v3 before the helper's next step
    mine = agent_id(world, SESSION_B)
    with PageData(world.laptop) as pd:
        before = pd.change(V4)["opening"][mine]
    told = context(prompt(world, session=SESSION_B)).splitlines()[0]
    assert told.startswith('Your option "Email link sign-up" was set aside by Maya') and told.endswith("Stop.")
    with PageData(world.laptop) as pd:
        after = pd.change(V4)["opening"][mine]
    assert before == told                           # what it will hear
    assert after == told                            # what it heard: the carried sentence, not "Maya made a change"
    assert prompt(world, session=SESSION_B) is None            # never told again: the hook says nothing


def heard_version(world, up, session, vid):
    mine = agent_id(world, session)
    hid = hooks.heard_item_id(world.laptop.name, mine, vid)
    for step in ({"action": "add_item", "kind": "Heard", "item_id": hid, "fields": {}},
                 {"action": "add_link", "link": "OF", "from_id": hid, "to_id": vid},
                 {"action": "add_link", "link": "HEARD", "from_id": mine, "to_id": hid}):
        assert up.submit(step)["outcome"]["outcome"] == "accepted"


def test_the_set_aside_line_goes_on_the_newest_version_of_the_picks_own_chain_not_of_another_idea(world, ups):
    from gatekeeper import questionstate
    from gatekeeper.pagedata import ReadOnlyConnection
    up = scene(world, ups, "tell")
    assert claim_option(world, O2, "Build email sign-up", SESSION_B).returncode == 0
    prompt(world, session=SESSION_B)
    pick(world, up)                    # v3 sets the option aside
    later(world, up)                   # v4 replaces v3
    time.sleep(1.1)                    # the signing times have whole seconds: w1 and w2 are newer than v4
    other_idea(world, up)
    heard_version(world, up, SESSION_B, "version-laptop-w2")   # heard w2 before v3 and v4 reached it
    mine = agent_id(world, SESSION_B)
    view = hooks.read_view(world.laptop, mine, None, True)["versions"]
    assert [m["state"] for m in view[V4]["mine"]] == ["set aside"]
    assert view["version-laptop-w2"]["mine"] == []
    text = context(prompt(world, session=SESSION_B))
    assert 'Your option "Email link sign-up" was set aside by Maya' in text
    assert V4 in {r["id"] for r in rows(world, "MATCH (:Agent {id: $a})-[:HEARD]->(:Heard)-[:OF]->(v:Version) RETURN v.id AS id", a=mine)}
    conn = ReadOnlyConnection(world.laptop / "graph")
    try:
        works = [w for q in questionstate.read(conn)["questions"] for o in q["options"] if o["id"] == O2 for w in o["work"]]
    finally:
        conn.close()
    assert [w["heard_pick"] for w in works] == [True]          # and the question page's "heard the pick" is true


def test_a_helper_that_stepped_between_the_pick_and_the_later_change_is_told_the_pick_once_and_the_screen_agrees(world, ups, monkeypatch):
    """The AI helpers screen's line for the later change is bare for a helper that already heard the pick's own
    version, and carries the sentence for one that did not: the same as the hooks, whichever step came first."""
    from gatekeeper.pagedata import PageData
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    up = scene(world, ups, "tell")
    assert claim_option(world, O2, "Build email sign-up", SESSION_B).returncode == 0
    prompt(world, session=SESSION_B)
    pick(world, up)
    first = context(prompt(world, session=SESSION_B)).splitlines()[0]    # steps before the later change exists
    assert first.startswith('Your option "Email link sign-up" was set aside')
    later(world, up)
    mine = agent_id(world, SESSION_B)
    with PageData(world.laptop) as pd:
        line = pd.change(V4)["opening"]
    assert line[mine] is None or "was set aside" not in line[mine]       # told already: not told again
    again = prompt(world, session=SESSION_B)                             # the later change, said without the sentence
    assert again is None or "was set aside" not in context(again)
