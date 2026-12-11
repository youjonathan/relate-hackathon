"""Scoring answers in the queue (docs/judgment.md, "Where a person answers"; Talk does not offer them): a judgment or mixed line is one
waiting item for each person who has no answer of their own newer than its evidence, carrying the line, the crew's
check and the person's own answer; answering writes the same signed Judgment through the same route as before
(`POST /api/judgments/drafts`), and the research read lists each person's answer on the line. Software passkeys here
(`passkeys.SoftwarePasskey`): the tests show the checks work, not that a real passkey protects anyone."""

import json

import pytest

from gatekeeper import queuestate
from gatekeeper.pagedata import PageData
from test_always_on import items_of, wait_for, ups  # noqa: F401  (ups is a fixture)
from test_app_writes import world as app_world  # noqa: F401  (a fixture)
from test_changes import L
from test_event_routes import EventApp, page_for
from test_queue_reads import ask, world  # noqa: F401  (world is a fixture)
from test_scorecard_reads import FN, N, USE, judge, scorecard, start, tick


def wait_items(world, person):
    return [i for i in ask(world, person)["items"] if i["kind"] == "judgment"]


def test_a_waiting_item_carries_its_line_the_crews_check_and_the_persons_own_answer(world):
    gk = start(world)
    [use] = [i for i in wait_items(world, "jonathan") if i["line"]["id"] == USE]
    assert use["opens"] == "#/event"   # Talk never offers it
    line = use["line"]
    assert (line["name"], line["kind"], line["waiting"], line["judgment"], line["answers"]) == ("Usefulness", "judgment", True, None, [])
    assert set(line) == {"id", "name", "points", "words", "kind", "question", "card", "evidence", "check", "facts", "judgment", "answers", "waiting"}


def test_a_line_one_person_answered_still_waits_for_another_and_shows_the_first_answer(world):
    gk = start(world)
    judge(world, gk, "judgment-laptop-j1", USE, evidence=[])   # jonathan's own answer
    assert not [i for i in wait_items(world, "jonathan") if i["line"]["id"] == USE]
    [emma] = [i for i in wait_items(world, "emma") if i["line"]["id"] == USE]
    [theirs] = emma["line"]["answers"]
    assert theirs["by"] == "jonathan" and theirs["answer"] == "yes" and emma["line"]["judgment"] is None   # nothing of emma's own to replace
    tick()
    from test_scorecard_reads import note
    note(gk, "late", "agent-laptop-matthew", "A new finding", concerns=[USE])
    [again] = [i for i in wait_items(world, "jonathan") if i["line"]["id"] == USE]   # new evidence asks the person again
    assert again["line"]["judgment"]["id"] == "judgment-laptop-j1"   # and their old answer is the one a new answer replaces


def test_the_research_read_lists_each_persons_answer_on_a_judgment_line_and_none_on_a_checkable_one(world):
    gk = start(world)
    judge(world, gk, "judgment-laptop-j1", USE, evidence=[])
    sc, _ = scorecard(world)
    lines = {l["id"]: l for l in sc["lines"]}
    assert [(a["id"], a["by"], a["answer"]) for a in lines[USE]["answers"]] == [("judgment-laptop-j1", "jonathan", "yes")]
    assert lines[FN]["answers"] == []


def test_with_no_person_the_lines_own_waiting_decides():
    sc = {"lines": [{"id": "l1", "name": "A", "kind": "judgment", "waiting": True, "answers": [{"by": "jonathan", "at": "9", "id": "j"}]},
                    {"id": "l2", "name": "B", "kind": "judgment", "waiting": False}]}
    ids = [i["line"]["id"] for i in queuestate._judgment_items({"scorecard": sc, "notes": []})]
    assert ids == ["l1"]
    assert queuestate._judgment_items({"scorecard": sc, "notes": []}, "jonathan") == []   # jonathan's answer is newer than no evidence


@pytest.fixture
def app(app_world, ups):  # noqa: F811
    up = ups(app_world.laptop, app_world.shared, L, every="30").ready()
    page = page_for(app_world)
    try:
        yield EventApp(app_world, up, page)
    finally:
        page.stop()


def test_answering_a_waiting_item_writes_the_same_signed_judgment_by_the_same_route(app):
    app.signed_event()
    status, q = app.page.get("/api/queue")
    assert status == 200
    waiting = [i for i in q["items"] if i["kind"] == "judgment"]
    assert waiting and all(i["line"]["answers"] == [] for i in waiting)
    line = waiting[0]["line"]["id"]
    got, draft = app.page.post("/api/judgments/drafts", {"line": line, "answer": "unsure", "words": "Not sure yet.", "evidence": []})
    assert got == 201 and json.loads(draft["statement"])["line"] == line
    app.confirm(draft["id"])
    status, out = app.sign(draft["id"])
    assert status == 200 and out["outcome"] == "accepted", out
    wait_for(lambda: line not in [i["line"]["id"] for i in app.page.get("/api/queue")[1]["items"] if i["kind"] == "judgment"],
             "the answered line to leave this person's list")   # the page's reader follows the write a moment behind; the screen reads the queue again every 3 s
    status, r = app.page.get("/api/research")
    [mine] = [l for l in r["scorecard"]["lines"] if l["id"] == line]
    assert [(a["answer"], a["words"]) for a in mine["answers"]] == [("unsure", "Not sure yet.")]


# ---- Talk's chat: the waiting item of a scoring line (src/gatekeeper/talkchat.py `judge_item`) ----

def chat_inputs(items, more=0):
    from gatekeeper import talkchat
    found = {"item": {**items[0], "key": items[0]["id"]}, "more": more, "happened": "", "for": [], "question": None, "items": []}
    return talkchat, talkchat.Inputs(person="jonathan", turns=[], state=talkchat.empty_state(), found=found, news=None, take=None,
                                     handed=[], people=["jonathan"], decided={"count": 0})


def test_a_scoring_line_is_a_talk_waiting_item_that_carries_the_line_and_only_not_yet_as_a_button():
    sc = {"lines": [{"id": USE, "name": "Usefulness", "kind": "judgment", "waiting": True, "points": 20, "words": "w", "question": "Would people use this?",
                     "check": {"given": "5", "found": "f", "proof": "p"}, "answers": []}]}
    [item] = queuestate._judgment_items({"scorecard": sc, "notes": []}, "jonathan")
    talkchat, inp = chat_inputs([item], more=1)
    made = talkchat.queue_item(inp)
    assert made.judge["id"] == USE and made.judge["check"]["proof"] == "p" and [b["id"] for b in made.buttons] == ["notyet"]
    assert made.text.startswith("Your view on Usefulness") and made.after == 1
    feed = talkchat.build(inp)
    [m] = [m for m in feed["team"]["messages"] if m["id"].endswith(":q")]
    assert m["judge"]["id"] == USE and m["judge"]["check"]["proof"] == "p"


def test_other_queue_items_carry_no_line():
    talkchat, inp = chat_inputs([{"id": "question:q1", "kind": "question", "title": "Which colour?", "why": "", "at": "", "opens": "#/question/q1"}])
    assert talkchat.queue_item(inp).judge is None
