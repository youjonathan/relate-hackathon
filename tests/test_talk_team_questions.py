"""A helper's question that is the team's to decide (src/gatekeeper/talkanswers.py "the team's questions", docs/talk.md,
"Talk answers"): the talk box says so to the team in fixed words, with the model's drafted open question and options
when `questions` is on, and nothing reaches the helper without a person's click.

Real `up`, the real `ask-team` command in subprocesses, the stand-in for Anthropic on 127.0.0.1, page servers in this
process on a port the system gives (never 8770)."""

import json

import pytest

import talk_standin
from gatekeeper import questiondraft, talk, talkanswers
from test_ask_team import QUESTION
from test_changes import JONATHAN
from test_hooks import agent_id
from test_talk_answers import asked, helper_message, messages, name_of, shown
from test_talk_chat import by_id, feed, reply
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


def test_with_questions_on_the_team_sees_a_fixed_turn_and_a_drafted_question_and_nothing_reaches_the_helper(world, ups, standin, on, monkeypatch):
    turn = asked(world, ups)
    standin.reply = team_reply()
    page = Live(world.laptop)
    try:
        shown(page)
        done, logged = look(world, person=JONATHAN)
        assert done == [f"Looked at {turn['id']}: team"] and logged == []
        assert messages(world) == [] and decided_rows(world) == []   # nothing to the helper, no choice line
        [says] = says_turns(world)
        rights = next(l['words'] for l in talkanswers.team_lines(world.laptop, agent_id(world)) if l['key'] == 'money')
        want = talkanswers.team_words(name_of(world), rights, QUESTION)   # the Rights words cut at a word to 80
        assert want.startswith(f"{name_of(world)} asks something that is the team's to decide (") and want.endswith(f"“{QUESTION}”")
        assert says["by"] == "" and want in says["answer"]
        got = talkanswers.result(world.laptop, turn["id"])
        assert got["path"] == "team" and got["turn"] == says["id"] and got["offered"] is True
        # the team's conversation: the fixed words, the drafted question with its options and the existing button
        f = feed(page)
        assert by_id(f, "team", f"{says['id']}:s0")["text"] == want
        ask = by_id(f, "team", f"{says['id']}:ask")
        assert ask["text"] == ASK["title"] + " Reply with ask the team." and "Passkeys, Passwords" in ask["note"]
        assert [b["id"] for b in ask["buttons"]] == ["ask"]
        # the helper's own question keeps its answer box
        assert [b["id"] for b in helper_message(f)["buttons"]] == ["answer"]
        # the click is the Team chat's own: its "Ask the team" button drafts the question, with the helper's question as the reason
        sent = []
        real = questiondraft.page_draft
        monkeypatch.setattr(questiondraft, "page_draft", lambda w, body: sent.append(body) or real(w, body))
        status, got = reply(page, f"{says['id']}:ask", "ask")
        assert status == 200, got
        [body] = sent
        assert body["ask"] == {"title": ASK["title"], "options": ASK["options"], "under": ""}
        assert body["reason"] == f"Asked in Talk: “{QUESTION}”"
        [drafted] = [m for m in got["team"]["messages"] if m["id"].startswith("said:")]   # kept in the tap's conversation
        assert drafted["text"].startswith(f"Drafted: “{ASK['title']}”")
        assert by_id(got, "team", f"{says['id']}:ask")["buttons"] == []   # asked once
        assert look(world, person=JONATHAN) == ([], []) and len(says_turns(world)) == 1   # looked at once
    finally:
        page.stop()


def test_the_talk_screens_button_ties_the_question_draft_to_the_turn(world, ups, standin, on):
    """A question draft that names the turn (`talk_turn`), as a page's "Ask the team" posts it: the draft's version is kept
    under the turn's `became`."""
    turn = asked(world, ups)
    standin.reply = team_reply()
    page = Live(world.laptop)
    try:
        shown(page)
        look(world, person=JONATHAN)
        [says] = says_turns(world)
        path = world.laptop / "talk" / f"{says['id']}.json"
        rec = json.loads(path.read_text())
        assert rec["asked"] == QUESTION
        status, draft = page.post("/api/questions/drafts", {
            "talk_turn": says["id"], "ask": {"title": ASK["title"], "options": ASK["options"], "under": ""},
            "idea": "", "sentence": "Open question: " + ASK["title"], "reason": f"Asked in Talk: “{rec['asked']}”"})
        assert status == 201, (status, draft)
        assert json.loads(path.read_text())["became"] == [draft["id"]]
    finally:
        page.stop()


def test_the_team_chats_button_ties_the_question_draft_to_the_turn(world, ups, standin, on):
    """The Team chat's "Ask the team" (`POST /api/talk/reply`, as the page's tap sends it) keeps the draft's version under
    the turn's `became`, as a draft posted with `talk_turn` does."""
    asked(world, ups)
    standin.reply = team_reply()
    page = Live(world.laptop)
    try:
        shown(page)
        look(world, person=JONATHAN)
        [says] = says_turns(world)
        path = world.laptop / "talk" / f"{says['id']}.json"
        assert json.loads(path.read_text()).get("became") in (None, [])
        status, got = reply(page, f"{says['id']}:ask", "ask")
        assert status == 200, got
        [drafted] = [m for m in got["team"]["messages"] if m["id"].startswith("said:")]
        assert json.loads(path.read_text())["became"] == [drafted["id"].removeprefix("said:")]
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
        done, _ = look(world, person=JONATHAN)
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
        done, logged = look(world, person=JONATHAN)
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
    done, logged = look(world, person=JONATHAN)
    assert done == [f"Looked at {turn['id']}: team"] and len(says_turns(world)) == 1
    assert talkanswers.result(world.laptop, turn["id"])["offered"] is False


def test_the_words_are_cut_to_fit_the_sentence_and_the_question_last():
    text = talkanswers.team_words("a" * 90, "r" * 200, "q " * 400)
    assert len(text) <= 300 and text.endswith("…”") and text.startswith("a" * 39 + "…")
