"""An agent's question to the team, answered from the chat (docs/talk.md, "An agent's question"): the question
shows in Team, a person's one click sends the answer to that helper, and the helper's hook shows it as an answer.

Real `up`, the real `ask-team` command and hook in subprocesses, page servers in this process on a port the system gives
(never 8770). No model is asked and no key is read: the feed needs none."""

import pytest

from gatekeeper import talkchat, talkrecords
from test_always_on import ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_ask_team import ANSWER, QUESTION, ask, on, turns  # noqa: F401  (the switch fixture, the command)
from test_changes import JONATHAN
from test_hooks import agent_id, context, hook, rows, started, world  # noqa: F401
from test_talk_chat import by_id, feed, reply
from test_talk_routes import Live

OTHER = "matthew"


def helper_message(f, conv="team"):
    return next((m for m in f[conv]["messages"] if m["id"].endswith(":helperq")), None)


def asked(world, ups):
    """`up` running, version 1 signed, the helper's session started, and its question asked through the real command."""
    started(world, ups)
    assert ask(world).returncode == 0
    [turn] = turns(world)
    return turn


def shown(page):
    return wait_for(lambda: helper_message(feed(page)), "the helper's question to show in Team", 60)


def name_of(world):
    return rows(world, "MATCH (a:Agent {id: $a}) RETURN a.name AS name", a=agent_id(world))[0]["name"]


def messages(world):
    return rows(world, "MATCH (m:Message)-[:SENT_TO]->(a:Agent) OPTIONAL MATCH (m)-[:ASKED_IN]->(t:TalkTurn) "
                       "RETURN m.id AS id, m.by AS by, m.words AS words, a.id AS agent, t.id AS turn ORDER BY m.id")


def test_a_helper_question_shows_in_team_with_a_box_and_a_button_and_counts_as_unread(world, ups, on):
    turn = asked(world, ups)
    page = Live(world.laptop)
    try:
        q = shown(page)
        f = feed(page)
        name = name_of(world)
        assert q["id"] == turn["id"] + ":helperq" and q["from"] == "agent" and q["at"].endswith("Z")
        assert q["text"] == f"{name} asks the team: “{QUESTION}”. Reply with answer: and your own words."
        assert [(b["id"], b["label"], b["kind"]) for b in q["buttons"]] == [("answer", f"Send to {name}", "reply")]
        assert q["edit"] == {"label": "", "text": "", "max": 500, "placeholder": f"Answer {name}"}
        assert f["team"]["unread"] == 1 and helper_message(f, "you") is None
        assert messages(world) == []   # nothing is sent until the click
        page.post("/api/talk/chat/read", {"conversation": "team"})
        assert feed(page)["team"]["unread"] == 0
    finally:
        page.stop()


def test_one_click_sends_the_answer_the_helper_hears_it_as_an_answer_and_a_second_send_is_refused(world, ups, on):
    turn = asked(world, ups)
    page = Live(world.laptop)
    try:
        q = shown(page)
        name = name_of(world)
        status, got = reply(page, q["id"], "answer", f"  {ANSWER}  ")
        assert status == 200, got
        (row,) = messages(world)
        assert (row["by"], row["words"], row["agent"], row["turn"]) == (JONATHAN, ANSWER, agent_id(world), turn["id"])
        f = got
        mine = by_id(f, "team", ":helpera")
        assert (mine["from"], mine["text"], mine["by"]) == ("me", ANSWER, JONATHAN)
        assert mine["note"] == f"Sent to {name}. It has not heard it yet."
        q = helper_message(f)
        assert q["buttons"] == [] and q["edit"] is None            # the box is gone once it is answered
        assert not any(m["text"].startswith("Send to") for m in f["team"]["messages"] if m["from"] == "me")   # the tap is not kept as a message
        assert page.post(f"/api/talk/{turn['id']}/answer", {"words": "again"})[0] == 409
        assert reply(page, q["id"], "answer", "again")[0] == 404
        assert len(messages(world)) == 1
        # the helper's own next step shows it, worded as an answer, and records that it heard it
        out, code, err = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
        assert code == 0, err
        assert context(out) == f'The team answered this helper\'s question "{QUESTION}": "{ANSWER}" (sent by {JONATHAN})'
        again = wait_for(lambda: (m if "It heard it at" in (m := by_id(feed(page), "team", ":helpera"))["note"] else None),
                         "the chat to show it was heard", 60)
        assert again["note"].startswith(f"Sent to {name}. It heard it at ")
    finally:
        page.stop()


def test_the_route_refuses_an_empty_answer_a_turn_that_is_not_a_helpers_and_bad_bodies(world, ups, on):
    turn = asked(world, ups)
    page = Live(world.laptop)
    nobody = Live(world.laptop, person=None)
    try:
        shown(page)
        for words in ("", "   "):
            assert page.post(f"/api/talk/{turn['id']}/answer", {"words": words})[0] == 422
        assert page.post(f"/api/talk/{turn['id']}/answer", {"words": "x" * 501})[0] == 422
        assert page.post(f"/api/talk/{turn['id']}/answer", {"words": 5})[0] == 400
        assert page.post(f"/api/talk/{turn['id']}/answer", {"words": "a", "agent": "b"})[0] == 400
        assert page.post("/api/talk/talkturn-laptop-0123456789abcdef/answer", {"words": "a"})[0] == 404
        assert nobody.post(f"/api/talk/{turn['id']}/answer", {"words": "a"})[0] == 503
        plain = talkrecords.turn_id("laptop")   # a person's own turn is not a helper's question
        talkrecords.record_turn(world.laptop, plain, {"at": "2026-11-28T11:05:12Z", "by": JONATHAN, "asked": "Why?", "answered": False,
                                                       "sentences": [], "rests_on": [], "drafted": "", "version": ""}, JONATHAN)
        wait_for(lambda: rows(world, "MATCH (t:TalkTurn {id: $t}) RETURN t.id AS id", t=plain) or None, "the turn", 30)
        assert page.post(f"/api/talk/{plain}/answer", {"words": "a"})[0] == 404
        assert messages(world) == []
    finally:
        nobody.stop()
        page.stop()


def test_another_persons_answer_shows_with_their_name_and_no_box(world, ups, on):
    turn = asked(world, ups)
    page = Live(world.laptop)
    try:
        shown(page)
        talkrecords.record_message(world.laptop, agent_id(world), ANSWER, OTHER, turn["id"])
        q = wait_for(lambda: (x if (x := helper_message(feed(page)))["buttons"] == [] else None), "their answer", 60)
        f = feed(page)
        theirs = by_id(f, "team", ":helpera")
        assert (theirs["from"], theirs["text"]) == ("agent", f"Matthew answered: “{ANSWER}”")
        assert theirs["note"] == "It has not heard it yet." and q["edit"] is None
        assert page.post(f"/api/talk/{turn['id']}/answer", {"words": "mine"})[0] == 409
    finally:
        page.stop()


def test_the_words_are_in_the_feed_by_time_and_the_unit_shapes_hold():
    ask = {"id": "talkturn-a-1", "at": "2026-11-28T11:00:00Z", "asked": "Passkeys?", "agent": "agent-p", "agent_name": "emma-claude", "answer": None}
    got = talkchat.helper_messages([ask], JONATHAN)
    assert [m["text"] for m in got] == ["emma-claude asks the team: “Passkeys?”"]
    ans = {"id": "message-1", "at": "2026-11-28T11:03:00Z", "by": JONATHAN, "words": "Yes.", "heard_at": None, "said_back": {"line": "Done.", "at": "x"}}
    got = talkchat.helper_messages([{**ask, "answer": ans}], JONATHAN)
    assert [(m["from"], m["text"]) for m in got] == [("agent", "emma-claude asks the team: “Passkeys?”"), ("me", "Yes.")]
    assert got[1]["note"] == "Sent to emma-claude. It has not heard it yet. It said back: “Done.”"
    later = {"id": "message-2", "at": "2026-11-28T11:04:00Z", "by": "matthew", "words": "No."}
    got = talkchat.helper_messages([{**ask, "answer": ans, "later": [later]}], JONATHAN)
    assert [(m["from"], m["text"]) for m in got][-1] == ("agent", "Matthew also answered, later: “No.”")


def test_a_second_answer_is_refused_while_the_first_is_recorded_here_but_the_reader_has_not_caught_up(tmp_path):
    from gatekeeper import talkwrites
    from gatekeeper.appwrites import WriteError
    tw = talkwrites.TalkWrites(tmp_path, JONATHAN, None, None)
    ask = {"id": "talkturn-a-1", "at": "", "asked": "Passkeys?", "agent": "agent-p", "agent_name": "emma-claude", "answer": None, "later": []}
    tw.helper_questions = lambda: [dict(ask)]   # the reader still shows no answer
    tw._given["talkturn-a-1"] = {"id": "message-1", "words": "Yes."}
    with pytest.raises(WriteError) as e:
        tw.answer_helper("talkturn-a-1", {"words": "Second."})
    assert e.value.status == 409


def test_with_the_switch_off_the_route_and_the_feed_say_nothing_new(world, ups, monkeypatch, off):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    started(world, ups)
    page = Live(world.laptop)
    try:
        for method, path, body in (("POST", "/api/talk/talkturn-laptop-0123456789abcdef/answer", {"words": "a"}),
                                   ("GET", "/api/talk/talkturn-laptop-0123456789abcdef/answer", None)):
            got, want = page.request(method, path, body), page.request(method, "/api/nothing-here/x/answer", body)
            assert got[0] == want[0] and got[2] == want[2], (method, got, want)
        assert page.post("/api/talk/x/answer", {"words": "a"})[0] == 405
        assert page.request("GET", "/api/talk/chat")[0] == 404
        assert messages(world) == []
    finally:
        page.stop()
