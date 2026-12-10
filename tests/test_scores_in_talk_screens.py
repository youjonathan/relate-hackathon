"""Scoring answers in Talk and on Event (docs/judgment.md, docs/talk.md "Waiting things", docs/app-screens.md "Event"): a scoring line that
needs this person's view is one waiting item in Talk's chat with the line, the crew's check with its proof, Yes / No / Unsure and
their own words (src/gatekeeper/app/talk-chat.js, through App.judgeCards), and the Event screen shows the crew's check and every
person's answer beside each line, with "Answer it" opening Talk's item for that line. Run in node through tests/js/app_harness.cjs
on made-up answers; the card's own behaviour (confirm, refusal, escaping) is in test_screen_judgment_cards.py."""

import json

from test_pageserver import run_app
from test_screen_event import answer as event_answer
from test_screen_judgment_cards import SIGN_STUB, EVIDENCE, drafted, go, posts, research, statement
from test_screen_scorecard import BAD, CHECK, YES, line, text

import pytest


@pytest.fixture
def stub(tmp_path):
    f = tmp_path / "screen-sign-stub.js"
    f.write_text(SIGN_STUB, encoding="utf-8")
    return f


USE_LINE = line("l-use", "Usefulness", "judgment", waiting=True, evidence=EVIDENCE, question="Would people use this?",
                card={"id": "card-1", "question": "Would people use this?", "at": "2026-12-05T11:00:00Z"}, answers=[], judgment=None)


def test_a_waiting_thing_shows_the_line_the_choices_and_a_box_in_talks_chat():
    s = go(research([USE_LINE]))["screen"]
    t = text(s)
    assert "Your view on Usefulness" in t and "Usefulness (20 points): the contest's words." in t and "Would people use this?" in t
    for a in ("yes", "no", "unsure"):
        assert 'data-answer="' + a + '"' in s
    assert 'data-jf="l-use"' in s and 'data-jc="confirm"' in s and 'class="btn pri off"' in s
    assert "Evidence" in t   # the evidence is folded behind its own line


def test_a_checked_line_shows_the_crews_check_and_its_proof_behind_show_proof():
    checked = dict(USE_LINE, check=CHECK, points=20)
    t = text(go(research([checked]))["screen"])
    assert "The crew checked it. 15 of 20 points. Found: The demo runs end to end." in t
    assert "Show proof" in t and "x.example/run/1" not in t   # the proof is closed until pressed


def test_one_item_for_each_line_that_waits_and_none_for_a_line_this_person_answered():
    other = dict(USE_LINE, id="l-cre", name="Creativity")
    done = dict(USE_LINE, id="l-done", name="Polish", waiting=False, judgment=dict(YES, by="jonathan"))
    s = go(research([USE_LINE, other, done]))["screen"]
    assert s.count('data-judge-line="') == 2 and 'data-judge-line="l-use"' in s and 'data-judge-line="l-cre"' in s


def test_a_view_is_confirmed_through_the_same_draft_route_and_signed_by_the_persons_own_path(stub):
    steps = [{"click": {"attrs": {"data-jc": "pick", "data-line": "l-use", "data-answer": "yes"}}},
             {"input": {"attrs": {"data-jf": "l-use"}, "value": "Yes, they would."}},
             {"click": {"attrs": {"data-jc": "confirm", "data-line": "l-use"}}}, {"eval": "window.signCalls"}]
    out = go(research([USE_LINE]), steps, extra=drafted(), files=[stub])
    assert [p for p in posts(out) if p[0] == "/api/judgments/drafts"] == [("/api/judgments/drafts", {"line": "l-use", "answer": "yes", "words": "Yes, they would.",
                                                     "evidence": ["n1", "n2", "n3", "n4"], "card": "card-1"})]
    assert out["values"][-1] == [["judgment-laptop-abc", statement()]]


def test_words_from_the_server_are_text_in_the_waiting_item():
    mine = dict(YES, id="judgment-old", answer="no")
    own = dict(USE_LINE, judgment=mine, answers=[mine], name=BAD)
    s = go(research([own]))["screen"]
    assert BAD not in s and "&lt;img" in s


# ---- the Event screen ----

def event_run(lines, extra=None, on=True, hash_="#/event"):
    answers = {"/api/event": event_answer(), "/api/assistant": {"source": "none", "model": "m", "relay_host": None},
               "/api/research": research(lines), "/api/switches": {"research": on, "talk": True}}
    answers.update(extra or {})
    return run_app({"hash": hash_, "person": "jonathan", "answers": answers, "steps": []}, "people.js", "screen-event.js")


def row_of(s, line_id):
    return s[s.index('data-line="' + line_id + '"'):].split('<div class="ev-row"')[0]


def test_beside_each_line_the_crew_check_with_proof_and_every_persons_answer_in_their_colour():
    emma = {"id": "judgment-2", "answer": "no", "words": "Too slow to start.", "by": "emma", "at": "2026-12-05T13:00:00Z"}
    answered = dict(USE_LINE, id="line-1", waiting=False, judgment=YES, answers=[dict(YES, by="jonathan"), emma])
    s = event_run([answered, line("line-2", "Creativity", "checkable")])["screen"]
    t = text(s)
    assert "The crew has not checked this line yet." in t
    t2 = text(event_run([line("line-1", "Usefulness", "checkable", check=CHECK)])["screen"])
    assert "The crew checked it. 15 of 20 points. Found: The demo runs end to end." in t2 and "Show proof" in t2 and "x.example/run/1" not in t2
    assert "Jonathan" in t and "Emma" in t and "People would use it." in t and "Too slow to start." in t
    assert "Yes" in t and "No" in t
    assert 'style="background:var(--person-' in s and s.count('class="ev-pc"') == 2   # a colour with the name and the word beside it, never alone


def test_a_judgment_line_with_no_answer_says_so_and_the_checkable_line_has_no_answers():
    t = text(event_run([line("line-1", "Usefulness", "judgment", waiting=True, answers=[])])["screen"])
    assert "No one has answered yet." in t
    assert "No one has answered yet." not in text(event_run([line("line-1", "Usefulness", "checkable", check=CHECK)])["screen"])


def test_no_beside_part_without_the_research_switch():
    s = event_run([USE_LINE], on=False)["screen"]
    assert "ev-beside" not in s and "The crew" not in text(s)


def test_the_pointer_names_talks_waiting_things_and_links_to_that_line_in_talk_and_not_to_research():
    s = event_run([USE_LINE])["screen"]
    assert "1 question waits for you in Talk’s waiting things." in text(s)
    assert 'data-go="#/talk/ask/l-use"' in s and "Research" not in text(s) and "#/research" not in s and "#/event/ask" not in s


def test_the_pointer_counts_this_persons_own_waiting_things_from_the_queue_and_links_to_the_first():
    q = {"items": [{"id": "judgment:l-cre:", "kind": "judgment", "line": dict(USE_LINE, id="l-cre", name="Creativity")}]}
    s = event_run([USE_LINE, dict(USE_LINE, id="l-cre")], extra={"/api/queue": q})["screen"]
    assert "1 question waits for you in Talk’s waiting things." in text(s) and 'data-go="#/talk/ask/l-cre"' in s
