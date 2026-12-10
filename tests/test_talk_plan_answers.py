"""The talk box answers an AI helper's question from the plan (src/gatekeeper/talkanswers.py, docs/talk.md): the model
only points at plan lines or a team line, the program checks it whole and writes the words itself, and a person's
click is never needed for what the program puts together from the record.

Real `up`, the real `ask-team` command and hook in subprocesses, the stand-in for Anthropic on 127.0.0.1 (no model, no
key but a fake one), page servers in this process on a port the system gives (never 8770)."""

import pytest

from gatekeeper import pageserver, talkanswers, talkrecords
from gatekeeper.pagedata import PageData
from talk_standin import StandIn
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_ask_team import QUESTION, ANSWER
from test_changes import JONATHAN
from test_hooks import agent_id, context, hook, rows, world  # noqa: F401
from test_talk_answers import asked, helper_message, messages, name_of, shown
from test_talk_chat import by_id, feed
from test_talk_routes import FAKE_KEY, Live

SWITCHES = "talk,talk_answers"


@pytest.fixture
def answers_off(monkeypatch, tmp_path_factory):
    """The `talk_answers` switch off, every other switch as the shipped file has it (as `off` does for `talk`)."""
    from conftest import _switches_off
    _switches_off(monkeypatch, tmp_path_factory, "talk_answers")


@pytest.fixture
def standin(monkeypatch):
    """The stand-in for Anthropic, a fake key, and `talk` and `talk_answers` on for this process, `up` and every hook."""
    s = StandIn()
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setenv("RELATE_ANTHROPIC_URL", s.url)
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", SWITCHES)
    monkeypatch.setenv("RELATE_SWITCHES_ON", SWITCHES)
    yield s
    s.close()


def look(world, **kw):
    """One check now, as the page server's background check does it, with the lines it logged."""
    logged = []
    data = PageData(world.laptop)
    try:
        return talkanswers.run_once(world.laptop, data, log=logged.append, **kw), logged
    finally:
        data.close()


def plan(world):
    data = PageData(world.laptop)
    try:
        return talkanswers.plan_lines(data)
    finally:
        data.close()


def decided_rows(world):
    return rows(world, "MATCH (a:Agent)-[:DECIDED]->(d:Decided)-[:DECIDED_IN]->(t:TalkTurn) "
                       "RETURN a.id AS agent, a.name AS name, d.chose AS chose, d.why AS why, t.id AS turn ORDER BY d.id")


def pointing(*ids, team=None, **more):
    return {"plan_lines": list(ids), "team_line": team, **more}


# ---- a question the plan answers --------------------------------------------------------------

def test_a_question_the_plan_answers_gets_the_quoted_lines_with_no_click(world, ups, standin):
    turn = asked(world, ups)
    lines = plan(world)
    sentence, part = lines[0], next(l for l in lines if l["where"].startswith("part “"))
    assert sentence["where"] == "the plan now, version 1" and part["where"].endswith(" of version 1")
    standin.reply = pointing(sentence["id"], part["id"])
    page = Live(world.laptop)
    try:
        shown(page)
        done, logged = look(world)
        assert done == [f"Looked at {turn['id']}: plan"] and logged == []
        want = (f"From the plan: “{sentence['text']}” ({sentence['where']}) "
                f"“{part['text']}” ({part['where']})")
        [row] = messages(world)
        assert (row["by"], row["words"], row["agent"], row["turn"]) == ("", want, agent_id(world), turn["id"])
        assert len(want) <= talkrecords.WORDS_MAX
        # the chat shows it answered, by All-Nighter, with no box
        f = feed(page)
        q = helper_message(f)
        assert q["buttons"] == [] and q["edit"] is None
        got = by_id(f, "team", ":helpera")
        assert (got["from"], got["text"]) == ("agent", f"All-Nighter answered: “{want}”")
        assert got["note"] == "It has not heard it yet."
        # a person's click is refused: the question has its counted answer
        assert page.post(f"/api/talk/{turn['id']}/answer", {"words": ANSWER})[0] == 409
        # one choice line by the talk box's own Agent, tied to the question, holding the quote
        [d] = decided_rows(world)
        assert d["agent"].endswith("-talkbox") and d["turn"] == turn["id"]
        assert d["chose"] == f"Answered {name_of(world)}'s question from the plan"
        assert d["why"].startswith("“" + sentence["text"][:40])
        assert len(d["chose"]) <= 120 and len(d["why"]) <= 120
        # the helper's next step hears it as the team's answer, from no person
        out, code, err = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
        assert code == 0, err
        assert context(out) == f'The team answered this helper\'s question "{QUESTION}": "{want}"'
        # looked at once: a second check asks nothing and adds nothing
        calls = standin.calls
        assert look(world) == ([], []) and standin.calls == calls == 1
        assert len(messages(world)) == 1 and len(decided_rows(world)) == 1
        assert talkanswers.result(world.laptop, turn["id"])["path"] == "plan"
    finally:
        page.stop()


def test_what_the_model_is_asked_and_what_it_may_answer(world, ups, standin):
    asked(world, ups)
    standin.reply = pointing()
    look(world)
    [(path, headers, body)] = standin.seen
    schema = body["output_config"]["format"]["schema"]
    assert set(schema["properties"]) == {"plan_lines", "team_line"} and schema["additionalProperties"] is False
    ids = [l["id"] for l in plan(world)]
    assert schema["properties"]["plan_lines"]["items"]["enum"] == ids
    assert "money" in schema["properties"]["team_line"]["enum"] and None in schema["properties"]["team_line"]["enum"]
    text = body["messages"][0]["content"]
    assert f"<helper_question>\n{QUESTION}\n</helper_question>" in text and ids[0] + ": " in text
    assert body["model"] == talkanswers.assistant.CONTRACT["model"] and body["system"] == talkanswers.SECTION["system"]
    assert FAKE_KEY not in text and "sk-ant" not in str(body)


# ---- the model writes its own sentence, or points at what it was not given ---------------------

BAD = [
    ("an extra field", lambda i: pointing(i, say="Use passkeys.")),
    ("text instead of ids", lambda i: {"say": "Use passkeys."}),
    ("a sentence among the ids", lambda i: pointing("Use passkeys.")),
    ("an id it was not given", lambda i: pointing("choice-laptop-nope")),
    ("an id that is not text", lambda i: pointing(5)),
    ("a list that is not a list", lambda i: {"plan_lines": i, "team_line": None}),
    ("four ids", lambda i: {"plan_lines": ["a", "b", "c", "d"], "team_line": None}),
    ("a team line it was not given", lambda i: pointing(i, team="bogus")),
    ("a team line that is not text", lambda i: pointing(i, team=["money"])),
    ("a missing field", lambda i: {"plan_lines": [i]}),
    ("not an object", lambda i: [i]),
]


@pytest.mark.parametrize("label, make", BAD, ids=[b[0] for b in BAD])
def test_an_answer_that_is_not_just_ids_is_refused_whole_and_the_question_waits(world, ups, standin, label, make):
    turn = asked(world, ups)
    lines = plan(world)
    ids = [l["id"] for l in lines]
    assert len(ids) >= 4
    standin.reply = make(ids[0]) if label != "four ids" else {"plan_lines": ids[:4], "team_line": None}
    page = Live(world.laptop)
    try:
        shown(page)
        done, logged = look(world)
        assert done == [f"Looked at {turn['id']}: refused"], label
        assert len(logged) == 1 and "refused" in logged[0] and FAKE_KEY not in logged[0] and "passkeys" not in logged[0].lower()
        assert messages(world) == [] and decided_rows(world) == []
        q = helper_message(feed(page))
        assert [b["id"] for b in q["buttons"]] == ["answer"]   # the box still waits for a person
        assert look(world) == ([], []) and standin.calls == 1   # looked at once
    finally:
        page.stop()


def test_no_plan_line_fits_or_an_empty_answer_leaves_the_question_to_a_person(world, ups, standin):
    turn = asked(world, ups)
    page = Live(world.laptop)
    try:
        shown(page)
        done, logged = look(world)   # the stand-in points at nothing by default
        assert done == [f"Looked at {turn['id']}: wait"] and logged == []
        assert messages(world) == [] and decided_rows(world) == []
        assert [b["id"] for b in helper_message(feed(page))["buttons"]] == ["answer"]
        assert talkanswers.result(world.laptop, turn["id"])["path"] == "wait"
        # a person answers as always
        status, got = page.post(f"/api/talk/{turn['id']}/answer", {"words": ANSWER})
        assert status == 200, got
        assert [m["by"] for m in messages(world)] == [JONATHAN]
    finally:
        page.stop()


# ---- a question that is the team's ------------------------------------------------------------

def test_a_team_line_sends_nothing_to_the_helper_and_the_decision_is_kept(world, ups, standin):
    turn = asked(world, ups)
    sentence = plan(world)[0]
    standin.reply = pointing(sentence["id"], team="money")   # the team line wins over a plan line
    page = Live(world.laptop)
    try:
        shown(page)
        done, logged = look(world)
        assert done == [f"Looked at {turn['id']}: team"] and logged == []
        assert messages(world) == [] and decided_rows(world) == []
        got = talkanswers.result(world.laptop, turn["id"])
        assert got["path"] == "team" and got["team_line"] == "money"
        assert [b["id"] for b in helper_message(feed(page))["buttons"]] == ["answer"]
        assert look(world) == ([], []) and standin.calls == 1
    finally:
        page.stop()


# ---- the rules around it ----------------------------------------------------------------------

def test_a_question_a_person_answered_or_another_laptops_or_with_no_assistant_is_not_looked_at(world, ups, standin, monkeypatch):
    turn = asked(world, ups)
    standin.reply = pointing(plan(world)[0]["id"])
    talkrecords.record_message(world.laptop, agent_id(world), ANSWER, JONATHAN, turn["id"])   # a person got there first
    assert look(world) == ([], []) and standin.calls == 0 and len(messages(world)) == 1
    # another laptop's question (its turn's id starts with that copy's name) is that laptop's to look at
    real = talkrecords.helper_questions
    other = {"id": "talkturn-cloud-0123456789abcdef", "at": "x", "asked": "Q?", "agent": agent_id(world),
             "agent_name": "n", "answer": None, "later": []}
    monkeypatch.setattr(talkrecords, "helper_questions", lambda data, limit=200: [other])
    assert look(world) == ([], []) and standin.calls == 0
    monkeypatch.setattr(talkrecords, "helper_questions", real)
    # no assistant connected: nothing is asked, nothing is kept, the question waits as today
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.setattr(talkanswers.assistant, "_HELD_KEY", "")
    other_open = {**other, "id": talkrecords.turn_id("laptop")}
    monkeypatch.setattr(talkrecords, "helper_questions", lambda data, limit=200: [other_open])
    assert not talkanswers.assistant.connected()
    assert look(world) == ([], []) and standin.calls == 0 and talkanswers.looked(world.laptop) == {}


def test_a_failed_call_is_tried_again_and_then_the_question_waits(world, ups, standin):
    turn = asked(world, ups)
    standin.mode = "500"
    tries = {}
    for n in range(talkanswers.TRIES - 1):
        assert look(world, tries=tries) == ([], []) and talkanswers.result(world.laptop, turn["id"]) is None
    done, logged = look(world, tries=tries)
    assert done == [] and len(logged) == 1 and FAKE_KEY not in logged[0]
    assert talkanswers.result(world.laptop, turn["id"])["path"] == "wait" and messages(world) == []
    assert standin.calls == talkanswers.TRIES


def test_the_switches_decide_whether_anything_runs(world, ups, standin, monkeypatch, answers_off):
    turn = asked(world, ups)
    standin.reply = pointing(plan(world)[0]["id"])
    on = {"v": False}
    bg = talkanswers.Background(world.laptop, JONATHAN, lambda: on["v"], lambda line: None)
    try:
        assert bg.check() == [] and standin.calls == 0 and messages(world) == []   # off: nothing at all
        no_person = talkanswers.Background(world.laptop, None, lambda: True, lambda line: None)
        assert no_person.check() == [] and standin.calls == 0
        on["v"] = True
        assert bg.check() == [f"Looked at {turn['id']}: plan"] and standin.calls == 1
        assert bg.check() == [] and len(messages(world)) == 1
    finally:
        bg.stop()
    # the page server's switch: both `talk` and `talk_answers`
    for names, want in (("talk", False), ("talk_answers", True), ("talk,talk_answers", True)):
        monkeypatch.setenv("RELATE_SWITCHES_ON", names)
        assert pageserver.answers_on() is want, names   # no copy folder: `up`'s own run file is not read


def test_the_shipped_switch_is_on_and_talk_off_turns_it_off_too(off):
    from gatekeeper import switches
    assert switches.from_file()["talk_answers"] is True
    assert pageserver.talk_on() is False and pageserver.answers_on() is False


def test_the_shipped_files_switches_have_the_answers_check_on():
    assert pageserver.talk_on() is True and pageserver.answers_on() is True


def test_the_page_server_starts_the_check_and_stops_it(world, ups, standin):
    asked(world, ups)
    page = Live(world.laptop)
    try:
        assert page.server.answers.person == JONATHAN and page.server.answers._thread is not None
        thread = page.server.answers._thread
    finally:
        page.stop()
    assert not thread.is_alive()


# ---- the words ---------------------------------------------------------------------------------

def line(i, text, where="part “Texts” of version 4"):
    return {"id": i, "text": text, "where": where}


def test_the_words_quote_whole_lines_within_the_limit_and_never_cut_one():
    one = talkanswers.words([line("a", "Texts go out at 9.")])
    assert one[0] == "From the plan: “Texts go out at 9.” (part “Texts” of version 4)"
    big = line("b", "word " * 99)   # about 500 characters: does not fit with the words around it
    assert talkanswers.words([big]) is None
    got = talkanswers.words([line("a", "Texts go out at 9."), big, line("c", "Signup is by text.")])
    assert [u["id"] for u in got[1]] == ["a", "c"] and len(got[0]) <= talkrecords.WORDS_MAX
    assert "word word" not in got[0] and got[0].count("“") == 4
    assert talkanswers.words([]) is None


def test_validate_and_decide_follow_the_order_team_then_plan_then_wait():
    p, t = [line("a", "x"), line("b", "y")], [{"key": "money", "words": "w"}]
    assert talkanswers.decide(talkanswers.validate({"plan_lines": ["a"], "team_line": "money"}, p, t)) == ("team", "money")
    assert talkanswers.decide(talkanswers.validate({"plan_lines": ["b", "a", "b"], "team_line": None}, p, t)) == ("plan", ["b", "a"])
    assert talkanswers.decide(talkanswers.validate({"plan_lines": [], "team_line": None}, p, t)) == ("wait", None)
    for bad in ({"plan_lines": ["z"], "team_line": None}, {"plan_lines": [], "team_line": "voice"},
                {"plan_lines": [], "team_line": None, "x": 1}, {"plan_lines": ["a"] * 4, "team_line": None}):
        with pytest.raises(talkanswers.Refused):
            talkanswers.validate(bad, p, t)


def test_the_team_lines_are_the_persons_rights_lines(world, ups, standin):
    asked(world, ups)
    got = talkanswers.team_lines(world.laptop, agent_id(world))
    keys = [t["key"] for t in got]
    assert {"money", "plan", "voice", "people"} <= set(keys) and all(t["words"] for t in got)


def test_a_copy_picks_up_only_its_own_questions_not_those_of_a_copy_whose_name_starts_with_its_own():
    mine, longer = "talkturn-mac-0123456789abcdef", "talkturn-mac-b-0123456789abcdef"
    assert talkanswers._is_ours(mine, "mac") and not talkanswers._is_ours(longer, "mac")
    assert talkanswers._is_ours(longer, "mac-b") and not talkanswers._is_ours(mine, "mac-b")
    assert not talkanswers._is_ours("talkturn-mac-", "mac") and not talkanswers._is_ours("message-mac-0123", "mac")


def test_with_no_plan_lines_the_request_is_valid_and_has_no_count_limits():
    schema = talkanswers.schema_for([], [])
    assert schema["properties"]["plan_lines"] == {"type": "array", "items": {"type": "string"}}
    assert "maxItems" not in str(schema) and "minItems" not in str(schema)
    with pytest.raises(talkanswers.Refused):
        talkanswers.validate({"plan_lines": ["choice-x"], "team_line": None}, [], [])


def test_a_write_that_fails_after_the_model_answered_is_tried_again_without_asking_the_model_again(world, ups, standin, monkeypatch):
    turn = asked(world, ups)
    first = plan(world)[0]["id"]
    calls = []
    real = talkanswers._record_plan

    def flaky(*a, **k):
        if not calls:
            calls.append("failed")
            raise talkrecords.TalkRecordError("the write failed")
        return real(*a, **k)
    monkeypatch.setattr(talkanswers, "_record_plan", flaky)
    asks = []
    raws, tries = {}, {}

    def model(question, lines, team):
        asks.append(question)
        return pointing(first)
    done, logged = look(world, ask=model, raws=raws, tries=tries)
    assert done == [] and len(asks) == 1 and messages(world) == []
    done, logged = look(world, ask=model, raws=raws, tries=tries)
    assert done == [f"Looked at {turn['id']}: plan"] and len(asks) == 1 and len(messages(world)) == 1 and raws == {}


def test_a_question_older_than_the_recent_window_is_left_to_a_person_and_no_model_call_is_made(world, ups, standin, monkeypatch):
    from datetime import datetime, timedelta, timezone
    turn = asked(world, ups)
    standin.reply = pointing(plan(world)[0]["id"])
    later = datetime.now(timezone.utc) + timedelta(seconds=talkanswers.RECENT + 120)
    monkeypatch.setattr(talkanswers, "_utc", lambda: later)
    assert look(world) == ([], []) and standin.calls == 0 and messages(world) == []
    assert talkanswers.result(world.laptop, turn["id"]) is None   # not looked at, so a person answers as always
    monkeypatch.setattr(talkanswers, "_utc", lambda: datetime.now(timezone.utc))
    assert look(world)[0] == [f"Looked at {turn['id']}: plan"] and standin.calls == 1


def test_a_rights_line_set_to_draft_is_the_teams_call_so_its_question_goes_to_the_team_and_is_not_answered(monkeypatch, tmp_path):
    """The same rule as Talk's list of the team's calls (`talk.calls_from`): a line set to draft is the team's, since a
    person still approves the draft; only a line set to ai is left to the talk box."""
    starter = talkanswers.hooks.starter_rights()
    lines = {k: {**v, "who": "ai"} for k, v in starter["lines"].items()}
    lines["money"] = {**lines["money"], "who": "draft"}
    monkeypatch.setattr(talkanswers.client, "call", lambda copy, request: {"ok": True, "rights": {"lines": lines}})
    team = talkanswers.team_lines(tmp_path, "agent-laptop-x")
    assert [t["key"] for t in team] == ["money"] and team[0]["words"] == lines["money"]["words"]
    plan_lines = [{"id": "p1", "text": "Passkeys first", "where": "the plan"}]
    checked = talkanswers.validate({"plan_lines": ["p1"], "team_line": "money"}, plan_lines, team)
    assert talkanswers.decide(checked) == ("team", "money")   # not answered from the plan
    with pytest.raises(talkanswers.Refused):
        talkanswers.validate({"plan_lines": [], "team_line": "voice"}, plan_lines, team)   # an ai line is not the team's
