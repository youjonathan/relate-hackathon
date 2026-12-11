"""Scoring lines on the Event screen (docs/judgment.md, docs/app-screens.md "Event"): the screen shows the crew's check and every
person's answer beside each line, and one line counting the lines this person has not answered, with no link to Talk (Talk offers no
scoring question). Run in node through tests/js/app_harness.cjs on made-up answers."""

from test_pageserver import run_app
from test_screen_event import answer as event_answer
from test_screen_judgment_cards import EVIDENCE, research
from test_screen_scorecard import CHECK, YES, line, text


USE_LINE = line("l-use", "Usefulness", "judgment", waiting=True, evidence=EVIDENCE, question="Would people use this?",
                card={"id": "card-1", "question": "Would people use this?", "at": "2026-12-05T11:00:00Z"}, answers=[], judgment=None)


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


def test_the_pointer_counts_the_lines_with_no_answer_and_links_nowhere_in_talk_or_research():
    s = event_run([USE_LINE])["screen"]
    assert "1 line has no answer from you yet." in text(s)
    assert "Talk" not in text(s) and "#/talk" not in s and "Research" not in text(s) and "#/research" not in s and "#/event/ask" not in s


def test_the_pointer_counts_this_persons_own_waiting_things_from_the_queue():
    q = {"items": [{"id": "judgment:l-cre:", "kind": "judgment", "line": dict(USE_LINE, id="l-cre", name="Creativity")}]}
    s = event_run([USE_LINE, dict(USE_LINE, id="l-cre")], extra={"/api/queue": q})["screen"]
    assert "1 line has no answer from you yet." in text(s) and "#/talk" not in s
