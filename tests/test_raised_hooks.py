"""The raised clash, the helper's side (docs/hooks.md, "Raising a clash"): `say-back --clash [--option ...]`
against a real running `up` in temporary folders, what a helper is told about it, and that with the
switch off every text and every refusal is what it was.

Every `up` and every hook is a real subprocess, stopped by its process id. No model is called."""

import json
import subprocess
import sys

import pytest

from gatekeeper import hooks, keys, questionhooks, questions
from gatekeeper.copy import Copy, install_slip
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, World, b64, first, second
from test_codex_hooks import CS, bash, chook, printed
from test_codex_hooks import context as codex_context
from test_hooks import (CHOICE_DRAG, HOOK_ALLOW, SESSION, agent_id, folder_of, hook, rows, sign, start,  # noqa: F401
                        started, world, write_tool, context, claim)
from test_say_back import V2, heard_v2, said, say

SWITCH_ON = {"RELATE_SWITCHES_ON": "questions"}
RAISE_LINES = ("add Raised (options, at)", "link Raised RAISES SaidBack", "link Raised RAISED_ON Work")
TWO = ["--clash", "--option", "Keyboard row for everyone", "--option", "Menu bar for laptops, keyboard row for phones"]
LINE = "A menu bar list means a second paste flow; mine assumes one"


def raise_in(world, *args, line=LINE, session=SESSION, env=SWITCH_ON):
    return say(world, V2, line, session=session, env=env, args=list(args))


def raised(world):
    return rows(world, "MATCH (r:Raised) RETURN r.id AS id, r.options AS options, r.at AS at ORDER BY id")


def raises(world):
    return rows(world, "MATCH (r:Raised)-[:RAISES]->(s:SaidBack) RETURN r.id AS r, s.id AS s")


def raised_on(world):
    return rows(world, "MATCH (r:Raised)-[:RAISED_ON]->(w:Work) RETURN r.id AS r, w.id AS w")


def nothing_recorded(world):
    assert rows(world, "MATCH (s:SaidBack) RETURN count(s) AS n") == [{"n": 0}]
    assert raised(world) == []


def make_world(tmp_path, lines, old_kinds=False, monkeypatch=None):
    """A world whose laptop helper's newer slip holds `lines` (and, with `old_kinds`, a copy made on the
    team's kinds before the raise)."""
    if old_kinds:
        import test_changes
        monkeypatch.setattr(test_changes, "TEAM_FILE", test_changes.REPO / "tests" / "fixtures" / "team-before-raised.toml")
    if old_kinds:
        from test_raised_seam import lines_for_old_kinds
        lines = lines_for_old_kinds(lines)
    w = World(tmp_path)
    body = "".join(f'  "{a}",\n' for a in lines)
    data = (f'helper = "{L}"\nversion = 2\nkey = "{b64(w.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{body}]\n").encode()
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    return w


# ---- the command: what a raise records -----------------------------------------------------------

def test_a_clash_with_two_ways_records_the_say_back_and_the_raise_linked_to_both(world, ups):
    heard_v2(world, ups)
    done = raise_in(world, *TWO)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.strip().splitlines()
    assert lines[0] == f'Recorded for {V2}: "{LINE}" (3 of 3 steps accepted)'
    assert lines[1].startswith(f'Raised a clash for {V2} with 2 ways: "Keyboard row for everyone", '
                               '"Menu bar for laptops, keyboard row for phones" (3 of 3 steps accepted)')
    [row] = said(world)
    rid = questions.raised_item_id("laptop", agent_id(world), V2)
    [r] = raised(world)
    assert r["id"] == rid and r["at"].endswith("Z")  # the gatekeeper sets the time
    assert json.loads(r["options"]) == ["Keyboard row for everyone", "Menu bar for laptops, keyboard row for phones"]
    assert raises(world) == [{"r": rid, "s": row["id"]}]
    work = rows(world, "MATCH (:Agent {id: $a})-[:TOOK]->(w:Work) RETURN w.id AS w", a=agent_id(world))
    assert raised_on(world) == [{"r": rid, "w": work[0]["w"]}]


def test_a_clash_with_no_ways_records_an_empty_list_and_cleans_each_way(world, ups, monkeypatch):
    heard_v2(world, ups)
    done = raise_in(world, "--clash")
    assert done.returncode == 0, done.stderr
    assert "Raised a clash for version-laptop-v2 (3 of 3 steps accepted)" in done.stdout
    assert [json.loads(r["options"]) for r in raised(world)] == [[]]
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    assert questionhooks.clean_options(True, ["  one \n way\x00 ", "two"]) == ["one way", "two"]


def test_a_session_with_no_task_gets_no_raised_on_link(world, ups):
    up, _ = started(world, ups)
    sign(world, up, second())
    out, _, _ = hook(world, "PostToolUse", extra=write_tool(folder_of(world) / "more.py"))
    assert V2 in context(out)
    done = raise_in(world, *TWO)
    assert done.returncode == 0, done.stderr
    assert "(2 of 2 steps accepted)" in done.stdout.splitlines()[1]
    assert len(raised(world)) == 1 and len(raises(world)) == 1 and raised_on(world) == []


@pytest.mark.parametrize("args, why", [
    (["--option", "a way"], "--option goes with --clash"),
    (["--clash", *sum((["--option", f"way {n}"] for n in range(4)), [])], "at most 3 ways"),
    (["--clash", "--option", "   "], "a way is empty"),
    (["--clash", "--option", "x" * 81], "longer than the 80 allowed"),
    (["--clash", "--option", "Same way", "--option", "Same  way"], "two of the ways are the same"),
])
def test_a_flag_that_cannot_be_taken_is_refused_with_one_line_and_nothing_is_recorded(world, ups, args, why):
    heard_v2(world, ups)
    done = raise_in(world, *args)
    assert done.returncode == 1 and why in done.stderr, done.stderr
    assert done.stderr.strip().count("\n") == 0 and "no line was recorded" in done.stderr
    nothing_recorded(world)


def test_a_way_of_exactly_eighty_characters_is_taken(world, ups):
    heard_v2(world, ups)
    done = raise_in(world, "--clash", "--option", "y" * 80)
    assert done.returncode == 0, done.stderr
    assert json.loads(raised(world)[0]["options"]) == ["y" * 80]


def test_the_same_command_again_is_refused_and_records_nothing_more(world, ups):
    heard_v2(world, ups)
    assert raise_in(world, *TWO).returncode == 0
    again = raise_in(world, *TWO)
    assert again.returncode == 1 and "already recorded" in again.stderr
    assert len(raised(world)) == 1 and len(said(world)) == 1 and len(raises(world)) == 1


def test_a_different_raise_for_a_version_that_has_one_is_refused(world, ups):
    heard_v2(world, ups)
    assert raise_in(world, *TWO).returncode == 0
    other = raise_in(world, "--clash", "--option", "Something else")
    assert other.returncode == 1 and "a different clash is already recorded" in other.stderr
    assert [json.loads(r["options"]) for r in raised(world)] == [["Keyboard row for everyone",
                                                                  "Menu bar for laptops, keyboard row for phones"]]
    assert len(raises(world)) == 1


def test_running_the_command_again_finishes_a_partly_recorded_raise(world, ups):
    up = heard_v2(world, ups)
    plain = say(world, V2, LINE, env=SWITCH_ON)  # the line alone, as it always was
    assert plain.returncode == 0, plain.stderr
    rid = questions.raised_item_id("laptop", agent_id(world), V2)
    made = up.submit({"action": "add_item", "kind": "Raised", "item_id": rid,
                      "fields": {"options": json.dumps(["Keyboard row for everyone",
                                                        "Menu bar for laptops, keyboard row for phones"], ensure_ascii=False)}})
    assert made["outcome"]["outcome"] == "accepted", made  # the item only: no link yet
    assert raises(world) == [] and raised_on(world) == []
    done = raise_in(world, *TWO)
    assert done.returncode == 0, done.stderr
    assert f"Finished the clash for {V2} that was only partly recorded: the RAISES and RAISED_ON link was missing" in done.stdout
    assert len(raises(world)) == 1 and len(raised_on(world)) == 1 and len(raised(world)) == 1 and len(said(world)) == 1


def test_a_raise_can_follow_a_line_recorded_without_one(world, ups):
    heard_v2(world, ups)
    assert say(world, V2, LINE, env=SWITCH_ON).returncode == 0
    done = raise_in(world, *TWO)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().startswith(f"Raised a clash for {V2} with 2 ways")  # the line is already there
    assert len(said(world)) == 1 and len(raised(world)) == 1 and len(raises(world)) == 1


def test_a_version_not_heard_gets_neither_the_line_nor_the_raise(world, ups):
    up, _ = started(world, ups)
    sign(world, up, second())  # signed, not heard
    done = raise_in(world, *TWO)
    assert done.returncode == 1 and "has not heard" in done.stderr
    nothing_recorded(world)


# ---- the switch, the kinds and the slip ----------------------------------------------------------

@pytest.mark.parametrize("args", [["--clash"], TWO, ["--option", "a way"]])
def test_with_the_switch_off_the_flags_are_refused_with_one_line_and_nothing_is_recorded(world, ups, args):
    heard_v2(world, ups)
    done = raise_in(world, *args, env={})
    assert done.returncode == 1 and "--clash and --option are not available here, so no line was recorded" in done.stderr
    nothing_recorded(world)
    plain = say(world, V2, LINE)  # the plain command is what it was
    assert plain.returncode == 0 and plain.stdout.strip() == f'Recorded for {V2}: "{LINE}" (3 of 3 steps accepted)'
    assert raised(world) == []


def test_a_slip_without_the_raise_lines_is_refused_naming_each_and_nothing_is_recorded(tmp_path, ups):
    w = make_world(tmp_path, [a for a in HOOK_ALLOW if a not in RAISE_LINES])
    try:
        up, _ = started(w, ups)
        assert claim(w, CHOICE_DRAG, "alert handles").returncode == 0
        sign(w, up, second())
        hook(w, "PostToolUse", extra=write_tool(folder_of(w) / "more.py"))
        done = raise_in(w, *TWO)
        assert done.returncode == 1 and done.stderr.strip().count("\n") == 0, done.stderr
        for line in RAISE_LINES:
            assert f"the slip line {line}" in done.stderr
        nothing_recorded(w)
    finally:
        w.close_all()


def test_a_copy_made_before_the_raise_is_refused_naming_the_kinds(tmp_path, ups, monkeypatch):
    w = make_world(tmp_path, [a for a in HOOK_ALLOW if a not in RAISE_LINES], old_kinds=True, monkeypatch=monkeypatch)
    try:
        up, _ = started(w, ups)
        sign(w, up, second())
        hook(w, "PostToolUse", extra=write_tool(folder_of(w) / "more.py"))
        done = raise_in(w, *TWO)
        assert done.returncode == 1 and "this copy lacks the Raised kind and its RAISES and RAISED_ON links" in done.stderr
        nothing_recorded(w)
    finally:
        w.close_all()


def test_with_the_gatekeeper_down_a_raise_records_nothing_and_says_so(world, ups):
    up = heard_v2(world, ups)
    up.stop()
    done = raise_in(world, *TWO)
    assert done.returncode == 1 and "All-Nighter is not running" in done.stderr


# ---- Codex ---------------------------------------------------------------------------------------

def test_the_codex_hook_does_a_guarded_say_back_with_clash_and_options(world, ups):
    from test_codex_hooks import begin
    up, _ = begin(world, ups)
    sign(world, up, second())
    context_ = codex_context(chook(world, "UserPromptSubmit", env=SWITCH_ON, extra={"prompt": "go"})[0])
    assert V2 in context_
    line = (f"{sys.executable} -m gatekeeper.hooks say-back --copy {world.laptop} --version {V2} --session {CS} "
            f"--clash --option \"Sound for everyone\" --option \"Banner for pinned copies\" \"it needs a second flow\"")
    assert hooks.SAY_BACK_FORM.match(line)
    out = chook(world, "PreToolUse", env=SWITCH_ON, extra=bash(line))[0]
    text, rc = printed(out)
    assert rc == 0 and f'Recorded for {V2}: "it needs a second flow"' in text and "Raised a clash" in text, text
    [r] = raised(world)
    assert json.loads(r["options"]) == ["Sound for everyone", "Banner for pinned copies"]
    assert len(raises(world)) == 1 and len(raised_on(world)) == 1  # the Codex session had a task
    # a refused form is told the reason and records no more
    bad = chook(world, "PreToolUse", env=SWITCH_ON, extra=bash(line.replace("--clash ", "")))[0]
    text, rc = printed(bad)
    assert rc == 1 and "--option goes with --clash" in text


@pytest.mark.parametrize("flags", [["--clash"], ["--option", "a way"], ["--clash", "--option", "a way"]])
def test_clash_flags_with_overturn_are_refused_with_one_line_and_nothing_is_recorded(world, ups, flags):
    heard_v2(world, ups)
    done = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "say-back", "--copy", str(world.laptop), "--overturn", "overturn:x",
                           "--session", SESSION, *flags, LINE], capture_output=True, text=True, cwd=folder_of(world),
                          env={**ENV, **SWITCH_ON}, timeout=120)
    assert done.returncode == 1 and "--clash and --option go with --version only" in done.stderr, done.stderr
    assert done.stderr.strip().count("\n") == 0 and "no line was recorded" in done.stderr
    nothing_recorded(world)


def test_the_codex_hook_refuses_clash_flags_with_overturn_and_records_nothing(world, ups):
    from test_codex_hooks import begin
    up, _ = begin(world, ups)
    sign(world, up, second())
    chook(world, "UserPromptSubmit", env=SWITCH_ON, extra={"prompt": "go"})
    line = (f"{sys.executable} -m gatekeeper.hooks say-back --copy {world.laptop} --overturn overturn:x --session {CS} "
            f"--clash --option \"Sound for everyone\" \"it needs a second flow\"")
    text, rc = printed(chook(world, "PreToolUse", env=SWITCH_ON, extra=bash(line))[0])
    assert rc == 1 and "--clash and --option go with --version only" in text and "no line was recorded" in text, text
    assert text.strip().count("\n") == 0
    nothing_recorded(world)


# ---- what a helper is told -----------------------------------------------------------------------

def told(world, env=SWITCH_ON):
    out, code, err = hook(world, "PostToolUse", env=env, extra=write_tool(folder_of(world) / "again.py"))
    assert code == 0, err
    return context(out)


@pytest.fixture
def up_switch_on(monkeypatch):
    """`up` answers `raise` only with the `questions` switch on in its own environment."""
    import test_always_on
    monkeypatch.setitem(test_always_on.ENV, "RELATE_SWITCHES_ON", "questions")


def test_the_sentence_follows_the_say_back_command_with_the_switch_on_and_is_absent_off(world, ups, up_switch_on):
    heard_unheard(world, ups)
    text = told(world)
    lines = text.splitlines()
    assert lines[-1] == questionhooks.CLASH_SENTENCE and lines[-2].startswith("This helper's own reading of this change")
    assert "--clash" in lines[-1] and '--option "a way the team could go"' in lines[-1]
    assert "signed" not in lines[-1].lower() and " he " not in lines[-1] and " she " not in lines[-1]


def heard_unheard(world, ups):
    up, _ = started(world, ups)
    assert claim(world, CHOICE_DRAG, "alert handles").returncode == 0
    sign(world, up, second())
    return up


def test_the_sentence_is_not_told_with_the_switch_off(world, ups):
    heard_unheard(world, ups)
    text = told(world, env={})
    assert "--clash" not in text and text.splitlines()[-1].startswith("This helper's own reading of this change")


def test_the_sentence_is_not_told_where_the_slip_lacks_the_raise_lines(tmp_path, ups, up_switch_on):
    w = make_world(tmp_path, [a for a in HOOK_ALLOW if a not in RAISE_LINES])
    try:
        up, _ = started(w, ups)
        sign(w, up, second())
        text = told(w)
        assert "--clash" not in text and text.splitlines()[-1].startswith("This helper's own reading of this change")
    finally:
        w.close_all()


def test_a_session_start_that_tells_a_version_ends_with_the_say_back_fact_and_the_sentence(world, ups, up_switch_on):
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = hook(world, "SessionStart", "tell", extra={"source": "startup"}, env=SWITCH_ON)
    assert code == 0, err
    lines = context(out).splitlines()
    assert lines[-1] == questionhooks.CLASH_SENTENCE and lines[-2].startswith("This helper's own reading of this change")
    (world.laptop / "switches-on.json").unlink()  # `up` wrote the copy's run file with `questions` on; with it gone, the switch is off here
    off, _, _ = hook(world, "SessionStart", "tell", session="55555555-aaaa-bbbb-cccc-666666666666", extra={"source": "startup"}, env={"RELATE_SWITCHES_ON": ""})
    assert "--clash" not in context(off)


def entry():
    return {"id": "version-laptop-v2", "signer": "jonathan", "at": "2026-12-05T11:02:00Z", "sentence": "You paste earlier copies from the keyboard.",
            "heard": False, "answer": "warning", "dropped": [{"id": "c", "title": "Background saver"}],
            "why": [{"way": "shared file", "choice_title": None, "dropped_root_title": None, "file": f"src/file{i}.py",
                     "needed_title": None, "dropped_titles": ["Background saver"]} for i in range(40)]}


def test_codex_cuts_the_sentence_before_the_say_back_fact_and_both_caps_hold(world, monkeypatch):
    sentence = questionhooks.CLASH_SENTENCE
    plain = hooks.version_facts(entry(), "agent", world.laptop, CS, codex=True)
    withit = hooks.version_facts(entry(), "agent", world.laptop, CS, codex=True, clash=sentence)
    assert withit == plain + "\n" + sentence and len(withit) <= hooks.CODEX_CONTEXT_MAX
    # a cap that holds the facts and the say-back statement but not the sentence: the sentence goes first
    monkeypatch.setattr(hooks, "CODEX_CONTEXT_MAX", len(plain) + 10)
    cut = hooks.version_facts(entry(), "agent", world.laptop, CS, codex=True, clash=sentence)
    assert cut == plain and sentence not in cut and cut.splitlines()[-1].startswith("This helper's own reading of this change")
    # a cap tighter than that: middle facts go as before, the say-back statement stays, the sentence is already gone
    monkeypatch.setattr(hooks, "CODEX_CONTEXT_MAX", 900)
    tight = hooks.version_facts(entry(), "agent", world.laptop, CS, codex=True, clash=sentence)
    assert len(tight) <= 900 and sentence not in tight and tight.splitlines()[-1].startswith("This helper's own reading")
    # Claude Code's text carries it and is cut by the 9,000 cap in `hear`, never here
    claude = hooks.version_facts(entry(), "agent", world.laptop, CS, clash=sentence)
    assert claude == hooks.version_facts(entry(), "agent", world.laptop, CS) + "\n" + sentence
    # where no say-back command is told, no sentence is
    assert hooks.version_facts(entry(), "agent", None, CS, clash=sentence) == hooks.version_facts(entry(), "agent", None, CS)


def test_a_codex_text_with_the_sentence_stays_within_six_thousand_characters(world, ups, up_switch_on):
    from test_codex_hooks import begin
    up, _ = begin(world, ups)
    sign(world, up, second())
    text = codex_context(chook(world, "UserPromptSubmit", env=SWITCH_ON, extra={"prompt": "go"})[0])
    assert questionhooks.CLASH_SENTENCE in text and len(text) <= hooks.CODEX_CONTEXT_MAX == 6000


def test_with_the_switch_off_the_sentence_is_never_told(world, monkeypatch):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    assert questionhooks.clash_sentence({"raise": True}) is None   # even an `up` that says yes
    assert hooks.version_facts(entry(), "agent", world.laptop, CS, clash=None) == hooks.version_facts(entry(), "agent", world.laptop, CS)
