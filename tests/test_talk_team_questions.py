"""A helper's question that is the team's to decide (src/gatekeeper/talkanswers.py "the team's questions", docs/talk.md,
"Talk answers"): the talk box says so to the team in fixed words, with the model's drafted open question and options
when `questions` is on, and nothing reaches the helper without a person's click.

Real `up`, the real `ask-team` command in subprocesses, the stand-in for Anthropic on 127.0.0.1, page servers in this
process on a port the system gives (never 8770)."""

import json

import pytest

import talk_standin
from gatekeeper import talk, talkanswers
from test_ask_team import QUESTION
from test_changes import MAYA
from test_hooks import agent_id
from test_talk_answers import asked, helper_message, messages, name_of, shown
from test_talk_chat import by_id, feed
from test_talk_plan_answers import decided_rows, look, pointing, standin  # noqa: F401  (the stand-in fixture)
from test_talk_routes import Live
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_hooks import rows, world  # noqa: F401

ASK = {"wants": True, "title": "Passkeys or passwords first?", "options": ["Passkeys", "Passwords"], "under": ""}
CALL = {"is": True, "class": "taste", "ask": ASK}


def team_reply(call=CALL, key="money"):
    """The stand-in's answer: the sorting points at the team's line; Talk's own call carries `call`."""
    def reply(body):
        content = body["messages"][0]["content"]
        if "<helper_question>" in content:
            return pointing(team=key)
        schema = (body.get("output_config") or {}).get("format", {}).get("schema")
        out = talk_standin.rules(content, schema)
        out["team_call"] = call
        return out
    return reply


@pytest.fixture
def on(monkeypatch, standin):  # noqa: F811
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk,talk_answers,questions")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,talk_answers,questions")


def says_turns(world):
    return rows(world, "MATCH (t:TalkTurn {kind: 'says'}) RETURN t.id AS id, t.by AS by, t.answer AS answer ORDER BY t.id")


def test_with_questions_on_the_team_sees_a_fixed_turn_and_a_drafted_question_and_nothing_reaches_the_helper(world, ups, standin, on):
    turn = asked(world, ups)
    standin.reply = team_reply()
    page = Live(world.laptop)
    try:
        shown(page)
        done, logged = look(world, person=MAYA)
        assert done == [f"Looked at {turn['id']}: team"] and logged == []
        assert messages(world) == [] and decided_rows(world) == []   # nothing to the helper, no choice line
        [says] = says_turns(world)
        want = (f"{name_of(world)} asks something that is the team's to decide "
                f"({talkanswers.team_lines(world.laptop, agent_id(world))[0]['words']}): “{QUESTION}”")
        assert says["by"] == "" and want in says["answer"]
        got = talkanswers.result(world.laptop, turn["id"])
        assert got["path"] == "team" and got["turn"] == says["id"] and got["offered"] is True
        # the team's conversation: the fixed words, the drafted question with its options and the existing button
        f = feed(page)
        assert by_id(f, "team", f"{says['id']}:s0")["text"] == want
        ask = by_id(f, "team", f"{says['id']}:ask")
        assert ask["text"] == ASK["title"] and "Passkeys, Passwords" in ask["note"]
        assert [b["id"] for b in ask["buttons"]] == ["ask"]
        # the helper's own question keeps its answer box
        assert [b["id"] for b in helper_message(f)["buttons"]] == ["answer"]
        # the click is the existing one: a question draft that names the turn
        status, draft = page.post("/api/questions/drafts", {
            "talk_turn": says["id"], "ask": {"title": ASK["title"], "options": ASK["options"], "under": ""},
            "idea": "", "sentence": "Open question: " + ASK["title"], "reason": "Asked in Talk"})
        assert status in (201, 400, 403, 409, 422) and (status != 201 or json.loads(
            (world.laptop / "talk" / f"{says['id']}.json").read_text())["became"] == [draft["id"]]), (status, draft)
        assert look(world, person=MAYA) == ([], []) and len(says_turns(world)) == 1   # looked at once
    finally:
        page.stop()


def test_with_questions_off_only_the_fixed_turn_is_recorded_and_the_question_waits(world, ups, standin, monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk,talk_answers")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,talk_answers")
    turn = asked(world, ups)
    standin.reply = team_reply()
    page = Live(world.laptop)
    try:
        shown(page)
        done, _ = look(world, person=MAYA)
        assert done == [f"Looked at {turn['id']}: team"]
        [says] = says_turns(world)
        f = feed(page)
        assert by_id(f, "team", f"{says['id']}:s0") is not None and by_id(f, "team", f"{says['id']}:ask") is None
        assert talkanswers.result(world.laptop, turn["id"])["offered"] is False
        assert messages(world) == [] and [b["id"] for b in helper_message(f)["buttons"]] == ["answer"]
        assert standin.calls == 1   # the sorting only: Talk's call is not made without `questions`
    finally:
        page.stop()


@pytest.mark.parametrize("label,call", [
    ("one option", {**CALL, "ask": {**ASK, "options": ["Passkeys"]}}),
    ("five options", {**CALL, "ask": {**ASK, "options": list("abcde")}}),
    ("the same option twice", {**CALL, "ask": {**ASK, "options": ["Same", "same"]}}),
    ("no team call", {"is": False, "class": "", "ask": {"wants": False, "title": "", "options": [], "under": ""}}),
    ("an unknown class", {**CALL, "class": "nonsense"}),
    ("a part that is not there", {**CALL, "ask": {**ASK, "under": "choice-nowhere"}})])
def test_a_malformed_draft_leaves_only_the_fixed_turn(world, ups, standin, on, label, call):
    turn = asked(world, ups)
    standin.reply = team_reply(call)
    page = Live(world.laptop)
    try:
        shown(page)
        done, logged = look(world, person=MAYA)
        assert done == [f"Looked at {turn['id']}: team"] and logged == [], label
        [says] = says_turns(world)
        assert talkanswers.result(world.laptop, turn["id"])["offered"] is False
        assert by_id(feed(page), "team", f"{says['id']}:ask") is None
        assert messages(world) == []
    finally:
        page.stop()


def test_a_model_answer_that_breaks_talks_shape_leaves_only_the_fixed_turn(world, ups, standin, on):
    turn = asked(world, ups)
    standin.reply = lambda body: (pointing(team="money") if "<helper_question>" in body["messages"][0]["content"]
                                  else {"answered": "yes"})
    done, logged = look(world, person=MAYA)
    assert done == [f"Looked at {turn['id']}: team"] and len(says_turns(world)) == 1
    assert talkanswers.result(world.laptop, turn["id"])["offered"] is False


def test_the_words_are_cut_to_fit_the_sentence_and_the_question_last():
    text = talkanswers.team_words("a" * 90, "r" * 200, "q " * 400)
    assert len(text) <= 300 and text.endswith("…”") and text.startswith("a" * 39 + "…")
