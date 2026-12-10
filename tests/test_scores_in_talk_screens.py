"""Scoring answers off Research (docs/judgment.md, docs/app-screens.md "Event"): a scoring line that needs this person's view is
one waiting thing in the queue panel with the line, the crew's check with its proof, Yes / No / Unsure and their own
words (src/gatekeeper/app/queue.js, through App.judgeCards), and the Event screen shows the crew's check and every
person's answer beside each line. Run in node through tests/js/app_harness.cjs on made-up answers."""

import json

from test_pageserver import run_app
from test_screen_event import answer as event_answer
from test_screen_judgment_cards import SIGN_STUB, EVIDENCE, drafted, posts, research, statement
from test_screen_queue import ROW, queue
from test_screen_scorecard import BAD, CHECK, YES, line, text

import pytest


@pytest.fixture
def stub(tmp_path):
    f = tmp_path / "screen-sign-stub.js"
    f.write_text(SIGN_STUB, encoding="utf-8")
    return f


USE_LINE = line("l-use", "Usefulness", "judgment", waiting=True, evidence=EVIDENCE, question="Would people use this?",
                card={"id": "card-1", "question": "Would people use this?", "at": "2026-12-05T11:00:00Z"}, answers=[], judgment=None)
ITEM = {"id": "judgment:l-use:n4", "kind": "judgment", "title": "Would people use this?", "why": "Taste: whether it is usefulness is the team's call",
        "at": "2026-12-05T11:00:00Z", "opens": "#/event/ask/l-use", "parts": [], "helper_waiting": False, "line": USE_LINE}
IN_PANEL = {"class": "qp"}   # the harness's targets have no parents: this says the press was inside the panel


def go(items=(ITEM,), steps=(), extra=None, files=()):
    q = queue(items=items)
    answers = {"/api/queue": q, "/api/switches": {"queue": True}, "/api/queue/seen": {"$status": 200, "$body": q}}
    answers.update(extra or {})
    return run_app({"hash": "", "answers": answers, "steps": [ROW, *steps], "person": "jonathan"}, "queue.js", *files)


def click(attrs):
    return {"click": {"attrs": dict(attrs, **IN_PANEL)}}


def panel(out, n=0):
    return out["steps"][n]["els"]["qp"]


def test_a_waiting_thing_shows_the_line_the_choices_and_a_box_in_the_queue_panel():
    qp = panel(go())
    t = text(qp)
    assert "Usefulness (20 points): the contest's words." in t and "Would people use this?" in t
    for a in ("yes", "no", "unsure"):
        assert 'data-answer="' + a + '"' in qp
    assert 'data-jf="l-use"' in qp and 'data-jc="confirm"' in qp and 'class="btn pri off"' in qp
    assert "Evidence" in t   # the evidence is folded behind its own line


def test_a_checked_line_shows_the_crews_check_and_its_proof_behind_show_proof():
    mixed = dict(USE_LINE, kind="mixed", facts={"note": "n9", "title": "Features", "summary": "Three of five features are used."})
    assert "The crew listed the facts. Three of five features are used." in text(panel(go(items=[dict(ITEM, line=mixed)])))
    checked = dict(USE_LINE, check=CHECK, points=20)
    qp = panel(go(items=[dict(ITEM, line=checked)]))
    t = text(qp)
    assert "The crew checked it. 15 of 20 points. Found: The demo runs end to end." in t
    assert "Show proof" in t and "x.example/run/1" not in t   # the proof is closed until pressed


def test_a_view_is_confirmed_through_the_same_draft_route_and_signed_by_the_persons_own_path(stub):
    steps = [click({"data-jc": "pick", "data-line": "l-use", "data-answer": "yes"}),
             {"input": {"attrs": dict({"data-jf": "l-use"}, **IN_PANEL), "value": "Yes, they would."}},
             click({"data-jc": "confirm", "data-line": "l-use"}), {"eval": "window.signCalls"}]
    out = go(steps=steps, extra=drafted(), files=[stub])
    assert [p for p in posts(out) if p[0] == "/api/judgments/drafts"] == [("/api/judgments/drafts", {"line": "l-use", "answer": "yes", "words": "Yes, they would.",
                                                     "evidence": ["n1", "n2", "n3", "n4"], "card": "card-1"})]
    assert out["values"][-1] == [["judgment-laptop-abc", statement()]]


def test_a_new_answer_replaces_the_persons_own_last_one_and_words_from_the_server_are_text():
    mine = dict(YES, id="judgment-old", answer="no")
    own = dict(USE_LINE, judgment=mine, answers=[mine], name=BAD)
    qp = panel(go(items=[dict(ITEM, line=own)]))
    assert BAD not in qp and "&lt;img" in qp


def test_a_press_outside_the_panel_is_not_the_panels_business(stub):
    out = go(steps=[{"click": {"attrs": {"data-jc": "pick", "data-line": "l-use", "data-answer": "yes"}}}], files=[stub])
    assert 'aria-checked="true"' not in panel(out, 1)


# ---- the Event screen ----

def event_run(lines, extra=None, on=True, hash_="#/event"):
    answers = {"/api/event": event_answer(), "/api/assistant": {"source": "none", "model": "m", "relay_host": None},
               "/api/research": research(lines), "/api/switches": {"research": on, "queue": True}}
    answers.update(extra or {})
    return run_app({"hash": hash_, "person": "jonathan", "answers": answers, "steps": []}, "people.js", "queue.js", "screen-event.js")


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


def test_the_pointer_names_talks_waiting_things_and_links_to_the_answer_card_and_not_to_research():
    s = event_run([USE_LINE])["screen"]
    assert "1 question waits for you in Talk’s waiting things." in text(s)
    assert 'data-go="#/event/ask/l-use"' in s and "Research" not in text(s) and "#/research" not in s


def test_the_waiting_things_link_opens_the_queue_panel_on_that_one_line():
    q = queue(items=[ITEM, dict(ITEM, id="judgment:l-cre:", line=dict(USE_LINE, id="l-cre", name="Creativity"))])
    out = event_run([USE_LINE], extra={"/api/queue": q, "/api/queue/seen": {"$status": 200, "$body": q}}, hash_="#/event/ask/l-use")
    qp = out["els"]["qp"]
    assert qp.count('class="qi qi-j"') == 1 and "Usefulness" in text(qp) and "Creativity" not in text(qp)
