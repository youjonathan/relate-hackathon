"""A helper's question to the team and the delivery of the answer (docs/hooks.md, "Asking the team"): the
`ask-team` command records a helper turn through the talk box's `record_helper_question`; the hooks show each
new Message sent to the helper once, at its next step, and record it heard (a `Heard` item OF the message).
Everything is behind the `talk` switch. Every `up` and every hook is a real subprocess; no real Claude Code or
Codex runs here."""

import json
import subprocess
import sys

import pytest

import test_changes
from gatekeeper import hooks, keys, research, talkrecords
from gatekeeper.copy import Copy, install_slip
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, JONATHAN, World, first
from test_codex_hooks import CS, bash, chook, printed
from test_codex_hooks import begin as codex_begin
from test_handout_records import OLD_FILE
from test_hooks import SESSION, agent_id, context, folder_of, hook, rows, sign, start, started, write_tool  # noqa: F401
from test_hooks import world  # noqa: F401  (the `world` fixture)
from test_research_notes import helper_slip_text

QUESTION = "Should the login page use passkeys or passwords?"
ANSWER = "Passkeys. Jonathan checked it with the team."
DONE = "Your question is recorded. The team's answer is shown to this helper at a later step, once someone answers."
RECORD_ONLY = "Your question is recorded. This session only records, so the team's answer will not be shown here."
OPENING = "the team's answer is shown to the helper at a later step, once someone answers: "


@pytest.fixture
def on(monkeypatch):
    """The `talk` switch on for the `up` and every hook and command a test starts."""
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk")  # and this process, for the hooks a test runs in it


def ask(world, words=QUESTION, session=SESSION, extra=()):
    return subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "ask-team", "--copy", str(world.laptop),
                           "--session", session, *extra, words], capture_output=True, text=True,
                          cwd=folder_of(world), env=ENV, timeout=120)


def turns(world):
    return rows(world, "MATCH (a:Agent)-[:ASKED_TEAM]->(t:TalkTurn) RETURN a.id AS agent, t.id AS id, t.asked AS asked, "
                       "t.kind AS kind ORDER BY t.id")


def all_turns(world):
    return rows(world, "MATCH (t:TalkTurn) RETURN t.id AS id")


def heard_messages(world, agent):
    return rows(world, "MATCH (a:Agent {id: $a})-[:HEARD]->(h:Heard)-[:OF]->(m:Message) RETURN m.id AS id", a=agent)


def send(world, agent, words=ANSWER, turn=None):
    return talkrecords.record_message(world.laptop, agent, words, JONATHAN, turn)


def install(world, mode):
    """The hooks installed in the working folder in `mode` (the command reads the mode from there, as `status` does)."""
    hooks.install_one(folder_of(world), world.laptop, JONATHAN, mode)


def person_turn(world, asked="Why did we drop Account sign-in?"):
    """A turn a person asked in the talk box (kind `asked`), not a helper's."""
    tid = talkrecords.turn_id("laptop")
    talkrecords.record_turn(world.laptop, tid, {"at": "2026-11-28T11:05:12Z", "by": JONATHAN, "asked": asked, "answered": False,
                                                 "sentences": [], "rests_on": [], "drafted": "", "version": "version-laptop-v1",
                                                 "kind": "asked", "for": [], "mentions": []}, JONATHAN)
    return tid


def step(world, mode="tell", prompt="go"):
    """One UserPromptSubmit run in this process (so a test can change what the gatekeeper answers), the context or None."""
    data = {"session_id": SESSION, "cwd": str(folder_of(world)), "hook_event_name": "UserPromptSubmit", "prompt": prompt}
    out = hooks.run_hook(world.laptop, mode, JONATHAN, json.dumps(data))
    return None if out is None else context(out)


def refuse_heard(monkeypatch):
    """The gatekeeper does not answer a Heard record in time (the hook is abandoned at that record)."""
    real = hooks.client.call

    def slow(copy, request, timeout=2.0):
        if request.get("op") == "submit" and request["request"].get("kind") == "Heard":
            raise hooks.NoAnswer("too slow")
        return real(copy, request, timeout)

    monkeypatch.setattr(hooks.client, "call", slow)
    return real


# ---- the command -------------------------------------------------------------------------------

@pytest.mark.parametrize("mode,line", [("tell", DONE), ("stop", DONE), ("record", RECORD_ONLY)])
def test_the_command_with_the_switch_on_records_a_helper_turn_and_prints_the_line_of_its_mode(world, ups, on, mode, line):
    started(world, ups)
    install(world, mode)
    done = ask(world)
    assert done.returncode == 0, done.stderr
    assert done.stdout == line + "\n" and done.stderr == ""
    [turn] = turns(world)
    assert turn["agent"] == agent_id(world) and turn["asked"] == QUESTION and turn["kind"] == "helper"


def test_the_command_with_the_switch_off_records_nothing_and_prints_one_line(world, ups, off):
    started(world, ups)
    done = ask(world)
    assert done.returncode == 1 and done.stdout == ""
    assert done.stderr == f"error: {hooks.ASK_TEAM_OFF}\n"
    assert all_turns(world) == []


def test_a_slip_without_the_link_records_nothing_and_prints_one_line(tmp_path, ups, on):
    w = World(tmp_path)
    try:
        lines = tuple(x for x in hooks.SLIP_LINES if x != talkrecords.ASKED_TEAM_LINE)
        data = helper_slip_text(L, "laptop", w.helper_keys[L][1], lines)
        install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
        started(w, ups)
        done = ask(w)
        assert done.returncode == 1 and done.stdout == ""
        assert done.stderr == f"error: {talkrecords.NO_ASK_SLIP}\n"
        assert all_turns(w) == []
        # the opening does not name a command that would fail
        out, code, err = hook(w, "SessionStart", session="second-session", extra={"source": "startup"})
        assert code == 0, err
        assert "hooks ask-team" not in context(out) and "question for the team" not in context(out)
    finally:
        w.close_all()


def test_an_empty_question_and_an_unknown_session_are_one_line_each_and_write_nothing(world, ups, on):
    started(world, ups)
    empty = ask(world, "   ")
    assert empty.returncode == 1 and empty.stderr == "error: the question is empty, so the question was not recorded\n"
    stranger = ask(world, session="no-such-session")
    assert stranger.returncode == 1 and stranger.stderr == f"error: {hooks.agent_item_id('laptop', 'no-such-session')} is not an AI helper in the plan, so the question was not recorded\n"
    assert all_turns(world) == []


@pytest.fixture
def old_world(tmp_path, monkeypatch):
    """A laptop copy on the team's kinds before talk turns and messages."""
    monkeypatch.setattr(test_changes, "TEAM_FILE", OLD_FILE)
    w = World(tmp_path)
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1],
                            [x for x in hooks._HOOK_SLIP_LINES[:hooks._HOOK_SLIP_LINES.index("link SaidBack OF Version") + 1]
                             if "Option" not in x.split()] + [x for x in research.SLIP_LINES if "Option" not in x.split() and x not in research.SHELF_SLIP_LINES], 2)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def test_an_older_copy_never_crashes_the_command_or_the_hooks(old_world, ups, on):
    world = old_world
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = hook(world, "SessionStart", extra={"source": "startup"})
    assert code == 0 and err == ""
    assert "hooks ask-team" not in context(out) and "question for the team" not in context(out)   # no sentence on a command it cannot take
    done = ask(world)
    assert done.returncode == 1 and done.stderr == f"error: {talkrecords.NO_ASK_KINDS}\n"
    out, code, err = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    assert code == 0 and err == ""
    assert out is None or "answered" not in json.dumps(out)
    up.stop()


# ---- the session opening ----------------------------------------------------------------------

def ask_team_line(text):
    return [l for l in text.splitlines() if "-m gatekeeper.hooks ask-team" in l]


def test_the_opening_names_ask_team_only_with_the_switch_on(world, ups, monkeypatch, off):
    up = start(world, ups)
    sign(world, up, first())
    out_off, code, err = hook(world, "SessionStart", session="first-session", extra={"source": "startup"})
    assert code == 0, err
    assert "hooks ask-team" not in context(out_off) and "question for the team" not in context(out_off)
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk")
    out, code, err = hook(world, "SessionStart", session="second-session", extra={"source": "startup"})
    assert code == 0, err
    [line] = ask_team_line(context(out))
    assert hooks.ASK_TEAM_FORM.match(line.split(OPENING, 1)[1]) and "--session second-session" in line
    assert "one this helper cannot settle itself" in line and OPENING in line
    # with the switch on the opening is the same words plus that one line
    def same(t):
        for name in ("first-session", "second-session", SESSION, "first-se", "second-s", SESSION[:8]):
            t = t.replace(name, "S")
        return t.replace(str(world.laptop), "COPY")
    assert same(context(out).replace("\n" + line, "")) == same(context(out_off))


def test_the_opening_is_the_same_in_every_mode_but_record_and_names_it_in_tell_and_stop(world, ups, on):
    up = start(world, ups)
    sign(world, up, first())
    for mode in ("tell", "stop"):
        out, _, err = hook(world, "SessionStart", mode, extra={"source": "startup"})
        assert len(ask_team_line(context(out))) == 1, (mode, err)
    out, _, _ = hook(world, "SessionStart", "record", extra={"source": "startup"})
    assert out is None


# ---- the delivery -----------------------------------------------------------------------------

def test_a_message_to_the_agent_is_shown_once_at_the_next_step_and_recorded_heard(world, ups, on):
    started(world, ups)
    assert ask(world).returncode == 0
    [turn] = turns(world)
    mid = send(world, agent_id(world), turn=turn["id"])
    out, code, err = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    assert code == 0, err
    text = context(out)
    assert text == f'The team answered this helper\'s question "{QUESTION}": "{ANSWER}" (sent by {JONATHAN})'
    assert [m["id"] for m in heard_messages(world, agent_id(world))] == [mid]
    assert talkrecords.messages_for(lambda s, p: rows(world, s, **p), agent_id(world)) == []
    for event, extra in (("UserPromptSubmit", {"prompt": "again"}), ("PostToolUse", write_tool(folder_of(world) / "a.py"))):
        again, _, _ = hook(world, event, extra=extra)
        assert again is None or ANSWER not in json.dumps(again), event


def test_a_message_without_its_question_is_still_shown_and_a_second_one_after_the_first(world, ups, on):
    started(world, ups)
    first_id = send(world, agent_id(world), "First words")
    out, _, _ = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    assert context(out) == f'A message from the team for this helper: "First words" (sent by {JONATHAN})'
    second_id = send(world, agent_id(world), "Second words")
    out, _, _ = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    assert "Second words" in context(out) and "First words" not in context(out)
    assert sorted(m["id"] for m in heard_messages(world, agent_id(world))) == sorted([first_id, second_id])


def test_a_message_sent_from_a_persons_own_turn_is_plain_not_an_answer(world, ups, on):
    started(world, ups)
    mid = send(world, agent_id(world), "Use passkeys", turn=person_turn(world))
    out, _, _ = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    assert context(out) == f'A message from the team for this helper: "Use passkeys" (sent by {JONATHAN})'
    assert [m["id"] for m in heard_messages(world, agent_id(world))] == [mid]


def test_only_a_turn_this_agent_asked_makes_a_message_an_answer(world, ups, on):
    started(world, ups)
    hook(world, "SessionStart", session="other-helper", extra={"source": "startup"})
    other = agent_id(world, "other-helper")
    assert ask(world, "A question of mine").returncode == 0
    assert ask(world, "A question of the other helper", session="other-helper").returncode == 0
    mine = next(t for t in turns(world) if t["agent"] == agent_id(world))
    theirs = next(t for t in turns(world) if t["agent"] == other)
    send(world, agent_id(world), "About theirs", turn=theirs["id"])  # a message to me on a turn another agent asked
    out, _, _ = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    assert context(out) == f'A message from the team for this helper: "About theirs" (sent by {JONATHAN})'
    send(world, agent_id(world), "About mine", turn=mine["id"])
    out, _, _ = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    assert context(out) == f'The team answered this helper\'s question "A question of mine": "About mine" (sent by {JONATHAN})'


def test_message_six_and_later_are_shown_when_the_first_five_could_not_be_recorded_heard(world, ups, on, monkeypatch):
    started(world, ups)
    agent = agent_id(world)
    words = [f"msg-{c}" for c in "abcdefg"]
    for w in words:
        send(world, agent, w)
    real = refuse_heard(monkeypatch)
    first_text = step(world)
    shown_first = [w for w in words if w in first_text]
    assert len(shown_first) == 5
    again = step(world)  # still refused: the five are not shown again, the other two are
    shown_second = [w for w in words if w in (again or "")]
    assert sorted(shown_first + shown_second) == sorted(words) and not set(shown_first) & set(shown_second)
    monkeypatch.setattr(hooks.client, "call", real)
    assert step(world) is None  # nothing is shown twice; at most five are recorded heard again at one step
    assert len(heard_messages(world, agent)) == 5
    assert step(world) is None
    assert len(heard_messages(world, agent)) == 7


def test_a_gatekeeper_that_refuses_the_heard_record_never_makes_the_hook_show_a_message_twice(world, ups, on, monkeypatch):
    started(world, ups)
    agent = agent_id(world)
    mid = send(world, agent, "only once")
    real = refuse_heard(monkeypatch)
    assert "only once" in step(world)
    assert step(world) is None and heard_messages(world, agent) == []
    state = json.loads(next((folder_of(world) / ".claude" / "relate-hooks").glob("*.json")).read_text())
    assert [mid] == list(state["agents"].values())[0]["told_messages"]
    monkeypatch.setattr(hooks.client, "call", real)
    assert step(world) is None
    assert [m["id"] for m in heard_messages(world, agent)] == [mid]  # recorded heard at a later step, quietly
    assert step(world) is None


def test_a_slip_without_heard_of_message_shows_no_message_and_writes_no_heard_item(world, ups, on):
    up, _ = started(world, ups)
    send(world, agent_id(world), "never shown here")
    heard_before = rows(world, "MATCH (h:Heard) RETURN count(h) AS n")
    up.stop()
    lines = tuple(x for x in hooks.SLIP_LINES if x != "link Heard OF Message")  # a newer slip, which the next `up` reads
    data = helper_slip_text(L, "laptop", world.helper_keys[L][1], lines, 3)
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    start(world, ups)
    for _ in range(2):
        out, code, err = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
        assert code == 0, err
        assert out is None or "never shown here" not in json.dumps(out)
    assert rows(world, "MATCH (h:Heard) RETURN count(h) AS n") == heard_before


def test_a_message_to_another_agent_is_not_shown(world, ups, on):
    started(world, ups)
    out, _, _ = hook(world, "SessionStart", session="other-helper", extra={"source": "startup"})
    other = agent_id(world, "other-helper")
    send(world, other, "For the other helper only")
    for session in (SESSION, "third-helper"):
        out, _, _ = hook(world, "UserPromptSubmit", session=session, extra={"prompt": "go"})
        assert out is None or "other helper only" not in json.dumps(out)
    out, _, _ = hook(world, "UserPromptSubmit", session="other-helper", extra={"prompt": "go"})
    assert "For the other helper only" in context(out)


def test_with_the_switch_off_a_message_is_not_shown_and_nothing_is_recorded(world, ups, off):
    started(world, ups)
    mid = send(world, agent_id(world))
    out, _, _ = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    assert out is None
    assert heard_messages(world, agent_id(world)) == []
    assert "told_messages" not in json.dumps(json.loads(next((folder_of(world) / ".claude" / "relate-hooks").glob("*.json")).read_text()))
    assert [m["id"] for m in talkrecords.messages_for(lambda s, p: rows(world, s, **p), agent_id(world))] == [mid]


def test_a_codex_helper_is_shown_a_message_once_and_its_hook_does_the_ask_team_command(world, ups, on):
    codex_begin(world, ups, claim=None)
    cmd = (f"PYTHONPATH={hooks.Path(hooks.__file__).resolve().parents[1]} {sys.executable} -m gatekeeper.hooks ask-team "
           f"--copy {world.laptop} --session {CS} \"{QUESTION}\"")
    assert hooks.ASK_TEAM_FORM.match(cmd) and hooks.helper_form(cmd)
    out, code, err = chook(world, "PreToolUse", extra=bash(cmd))
    assert code == 0, err
    text, rc = printed(out)
    assert rc == 0 and text == DONE + "\n"
    codex_agent = hooks.agent_item_id("laptop", CS)
    [turn] = turns(world)
    assert turn["agent"] == codex_agent and turn["asked"] == QUESTION
    mid = send(world, codex_agent, turn=turn["id"])
    out, code, err = chook(world, "UserPromptSubmit", extra={"prompt": "go"})
    assert code == 0, err
    assert f'The team answered this helper\'s question "{QUESTION}": "{ANSWER}"' in context(out)
    assert [m["id"] for m in heard_messages(world, codex_agent)] == [mid]
    again, _, _ = chook(world, "UserPromptSubmit", extra={"prompt": "again"})
    assert again is None or ANSWER not in json.dumps(again)
    stop, _, _ = chook(world, "Stop", extra={"stop_hook_active": False, "last_assistant_message": "done"})
    assert stop is None or ANSWER not in json.dumps(stop)


@pytest.mark.parametrize("mode", ["record", "tell", "stop"])
def test_a_codex_helper_in_every_mode_is_told_the_words_of_its_mode(world, ups, on, mode):
    codex_begin(world, ups, mode=mode, claim=None)
    cmd = (f"{sys.executable} -m gatekeeper.hooks ask-team --copy {world.laptop} --session {CS} \"{QUESTION}\"")
    text, rc = printed(chook(world, "PreToolUse", mode, extra=bash(cmd))[0])
    assert rc == 0 and text == (RECORD_ONLY if mode == "record" else DONE) + "\n"


@pytest.mark.parametrize("mode", ["record", "tell", "stop"])
def test_with_the_switch_off_a_codex_hook_does_not_do_the_ask_team_command_in_any_mode(world, ups, mode, off):
    codex_begin(world, ups, mode=mode, claim=None)
    cmd = (f"{sys.executable} -m gatekeeper.hooks ask-team --copy {world.laptop} --session {CS} \"{QUESTION}\"")
    assert not hooks.helper_form(cmd) and hooks.ASK_TEAM_FORM.match(cmd)
    out, code, err = chook(world, "PreToolUse", mode, extra=bash(cmd))
    assert code == 0, err
    assert out is None or "updatedInput" not in json.dumps(out)  # the hook ran nothing; the command is any other command
    assert all_turns(world) == []


def test_with_the_switch_off_the_stop_mode_guard_treats_an_ask_team_line_like_any_other_command(world, ups, off):
    started(world, ups, "stop")
    cmd = hooks.ask_team_command(world.laptop, SESSION)
    extra = {"tool_name": "Bash", "tool_input": {"command": cmd}}
    off, _, _ = hook(world, "PreToolUse", "stop", extra=extra)
    assert off["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "ask-team" not in off["hookSpecificOutput"]["permissionDecisionReason"]
    assert "not one the hooks pass" not in off["hookSpecificOutput"]["permissionDecisionReason"]
    on_, _, _ = hook(world, "PreToolUse", "stop", extra=extra, env={"RELATE_SWITCHES_ON": "talk"})
    assert on_ is None  # with the switch on it is one of the helper's own commands, passed


# ---- the messages query and the mode line --------------------------------------------------------

# the query as it was before it matched from the message: every message ever sent to the Agent, cut in Python
OLD_MESSAGES_TO = ("MATCH (m:Message)-[:SENT_TO]->(a:Agent {id: $a}) "
                   "OPTIONAL MATCH (a)-[:HEARD]->(h:Heard)-[:OF]->(m) "
                   "OPTIONAL MATCH (m)-[:ASKED_IN]->(t:TalkTurn) "
                   "OPTIONAL MATCH (a)-[:ASKED_TEAM]->(mine:TalkTurn) WHERE mine.id = t.id "
                   "RETURN m.id AS id, m.at AS at, m.by AS by, m.words AS words, h.id AS heard, "
                   "t.id AS turn, t.asked AS asked, t.kind AS kind, mine.id AS mine "
                   "ORDER BY m.at, m.id")


def old_messages_to(conn, agent_id):
    from gatekeeper import sorting
    rows_ = sorting.run(conn, OLD_MESSAGES_TO, {"a": agent_id})
    heard = {r["id"] for r in rows_ if r.get("heard") is not None}
    out, seen = [], set()
    for r in rows_:
        if r["id"] in heard or r["id"] in seen:
            continue
        seen.add(r["id"])
        mine = r.get("mine") is not None and r.get("kind") == "helper"
        out.append({"id": str(r["id"]), "at": str(r.get("at") or ""), "by": str(r.get("by") or ""),
                    "words": str(r.get("words") or ""), "turn": str(r.get("turn") or ""),
                    "asked": str(r.get("asked") or "") if mine else ""})
        if len(out) == hooks.MESSAGES_VIEW:
            break
    return out


def test_messages_to_gives_the_same_rows_as_the_older_query_on_a_graph_of_every_case(tmp_path, monkeypatch):
    from pathlib import Path
    from gatekeeper import kinds as K
    from gatekeeper.store import Store
    st = Store.open(tmp_path / "g", K.load(Path(__file__).resolve().parent.parent / "kinds" / "team.toml"))
    try:
        c = st.connection
        me, other = "agent-me", "agent-other"
        for a in (me, other):
            c.execute("CREATE (:Agent {id: $a, name: $a})", {"a": a})
        c.execute("CREATE (:Version {id: 'v1'})")
        # turns: one I asked the team (helper), one another agent asked (helper), one a person asked (kind asked)
        c.execute("MATCH (a:Agent {id: $a}) CREATE (a)-[:ASKED_TEAM]->(:TalkTurn {id: 't-mine', kind: 'helper', asked: 'my question'})", {"a": me})
        c.execute("MATCH (a:Agent {id: $a}) CREATE (a)-[:ASKED_TEAM]->(:TalkTurn {id: 't-theirs', kind: 'helper', asked: 'their question'})", {"a": other})
        c.execute("CREATE (:TalkTurn {id: 't-person', kind: 'asked', asked: 'a person asked'})")
        cases = [  # id, to, turn, heard by me, heard by the other
            ("m01", me, "t-mine", False, False),     # an answer, unheard
            ("m02", me, "t-mine", True, False),      # an answer, heard
            ("m03", me, None, False, False),         # plain, unheard
            ("m04", me, None, True, False),          # plain, heard
            ("m05", me, "t-theirs", False, False),   # answers another agent's turn: worded plain
            ("m06", me, "t-person", False, False),   # sent from a person's own turn
            ("m07", me, "t-mine", False, True),      # heard only by the other agent: still unheard for me
            ("m08", other, "t-theirs", False, False),  # to the other agent
            ("m09", other, None, False, True),
        ]
        for i, (mid, to, turn, mine_heard, other_heard) in enumerate(cases):
            c.execute("MATCH (a:Agent {id: $a}) CREATE (:Message {id: $m, at: $at, by: 'Jonathan', words: 'words ' + $m})-[:SENT_TO]->(a)",
                      {"a": to, "m": mid, "at": f"2026-12-06T10:00:{i:02d}Z"})
            if turn:
                c.execute("MATCH (m:Message {id: $m}), (t:TalkTurn {id: $t}) CREATE (m)-[:ASKED_IN]->(t)", {"m": mid, "t": turn})
            for who, heard in ((me, mine_heard), (other, other_heard)):
                if heard:
                    c.execute("MATCH (a:Agent {id: $a}), (m:Message {id: $m}) CREATE (a)-[:HEARD]->(:Heard {id: $h})-[:OF]->(m)",
                              {"a": who, "m": mid, "h": f"h-{who}-{mid}"})
        # a heard version must not matter
        c.execute("MATCH (a:Agent {id: $a}), (v:Version {id: 'v1'}) CREATE (a)-[:HEARD]->(:Heard {id: 'hv'})-[:OF]->(v)", {"a": me})
        for who in (me, other, "agent-nobody"):
            # the differences from the older query: of two answers to one question (m01, m02, m07 answer t-mine)
            # only the counted one, the earliest (m01), is given, so m07 is left out; and a counted answer carries
            # `heard_other`, the other answer this Agent already heard on that question (m02), which the older query lacks
            rows = [{k: v for k, v in m.items() if k != "heard_other"} for m in hooks.messages_to(st.connection, who)]
            assert rows == [m for m in old_messages_to(st.connection, who) if m["id"] != "m07"], who
        got = hooks.messages_to(st.connection, me)
        assert [m.get("heard_other") for m in got] == [{"by": "Jonathan", "words": "words m02"}, None, None, None]
        assert [m["id"] for m in got] == ["m01", "m03", "m05", "m06"]
        assert [bool(m["asked"]) for m in got] == [True, False, False, False]
        # the cut to MESSAGES_VIEW is in the query, oldest first
        monkeypatch.setattr(hooks, "MESSAGES_VIEW", 3)
        monkeypatch.setattr(hooks, "_MESSAGES_TO", hooks._MESSAGES_TO.replace("LIMIT 200", "LIMIT 3"))
        assert [m["id"] for m in hooks.messages_to(st.connection, me)] == ["m01", "m03", "m05"]
    finally:
        st.close()


def local_entries_broken(world):
    """The working folder's local entries point at a checkout that is gone, so the launcher does not step aside."""
    path = folder_of(world) / hooks.SETTINGS
    path.write_text(path.read_text(encoding="utf-8").replace("PYTHONPATH=", "PYTHONPATH=/gone/"), encoding="utf-8")


def git_folder(world):
    folder = folder_of(world)
    subprocess.run(["git", "init", "-q", "-b", "main", str(folder)], check=True, capture_output=True)
    return folder


def test_broken_local_entries_in_record_mode_with_a_kit_file_in_tell_print_the_tell_sentence(world, ups, on):
    started(world, ups)
    folder = git_folder(world)
    hooks.install_shared(folder, world.laptop, JONATHAN, "tell", False)   # the kit file says tell
    hooks.install_one(folder, world.laptop, JONATHAN, "record")           # a local install in record mode, then broken
    assert hooks.installed_mode(folder, hooks.TOOL) == "record"
    local_entries_broken(world)
    assert hooks.local_entries_work(folder, hooks.TOOL, "UserPromptSubmit") is False
    done = ask(world)
    assert done.returncode == 0, done.stderr
    assert done.stdout == DONE + "\n"   # the launcher runs the kit file's tell mode, so the answer will be shown


def test_working_local_entries_win_over_the_kit_file(world, ups, on):
    started(world, ups)
    folder = git_folder(world)
    hooks.install_shared(folder, world.laptop, JONATHAN, "tell", False)
    hooks.install_one(folder, world.laptop, JONATHAN, "record")
    assert hooks.local_entries_work(folder, hooks.TOOL, "UserPromptSubmit") is True
    assert ask(world).stdout == RECORD_ONLY + "\n"


@pytest.mark.parametrize("mode,line", [("tell", DONE), ("record", RECORD_ONLY)])
def test_with_only_the_shared_files_and_the_kit_file_the_line_is_the_kit_files_mode(world, ups, on, mode, line):
    started(world, ups)
    folder = git_folder(world)
    hooks.install_shared(folder, world.laptop, JONATHAN, mode, False)
    assert hooks.local_entries_work(folder, hooks.TOOL, "UserPromptSubmit") is False
    assert ask(world).stdout == line + "\n"


def test_the_line_is_only_the_plain_one_when_no_entries_and_no_shared_files_are_there(world, ups, on):
    started(world, ups)
    done = ask(world)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "Your question is recorded.\n"
