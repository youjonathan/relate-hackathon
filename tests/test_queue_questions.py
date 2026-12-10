"""The queue's question items (docs/page-data.md `GET /api/queue`): one for each open question, only with the `questions`
switch on, its id naming the newest evidence note, none for a picked question.

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): the tests show the checks work, not that a real
passkey protects anyone."""

import pytest

from gatekeeper.pagedata import PageData
from test_question_reads import A1, A2, NOTE2, T, asked, clock, note, picked, put, world  # noqa: F401  (fixtures)
from test_question_statements import O1, O2, Q1, SIGNIN
from test_research_notes import NOTE1


def queue(world):
    world.close_all()
    with PageData(world.laptop) as data:
        return data.queue("jonathan")


def questions_in(answer):
    return [i for i in answer["items"] if i["kind"] == "question"]


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")


def test_an_open_question_is_one_item_with_the_counts_and_no_note_in_its_id(world, clock, on):
    asked(world, clock)
    (item,) = questions_in(queue(world))
    assert item == {"id": f"question:{Q1}:", "kind": "question",
                    "title": "‘Which paste flow?’ waits for a pick: 2 options, no notes yet",
                    "why": "Which option the team takes is the team’s call", "at": T["ask"],
                    "opens": f"#/question/{Q1}", "parts": [SIGNIN], "helper_waiting": False}


def test_notes_are_counted_and_a_newer_note_on_any_option_changes_the_id(world, clock, on):
    gk = asked(world, clock)
    put(gk, action="add_link", link="SUPPORTS", from_id=NOTE1, to_id=O1)
    (one,) = questions_in(queue(world))
    assert one["title"].endswith("2 options, 1 note") and one["id"] == f"question:{Q1}:{NOTE1}"
    assert one["at"] == T["ask"]                   # the question is newer than its note
    gk = world.open(world.laptop)
    clock.t = T["late note"]
    note(gk, NOTE2, O2, "CONTRADICTS", agent=A2)
    (two,) = questions_in(queue(world))
    assert two["title"].endswith("2 options, 2 notes") and two["id"] == f"question:{Q1}:{NOTE2}"
    assert two["id"] != one["id"] and two["at"] == T["late note"]


def test_a_question_about_the_whole_product_has_no_part(world, clock, on):
    gk = world.open(world.laptop)
    from test_changes import first
    from test_question_statements import asking
    assert world.submit(gk, first()).outcome == "accepted"
    assert world.submit(gk, asking(asks=[(Q1, "", "Which paste flow?")])).outcome == "accepted"
    (item,) = questions_in(queue(world))
    assert item["parts"] == []


def test_a_picked_question_is_no_longer_in_the_queue(world, clock, on):
    picked(world, clock)
    assert questions_in(queue(world)) == []


def test_with_the_switch_off_there_is_no_question_item(world, clock, monkeypatch):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    asked(world, clock)
    answer = queue(world)
    assert questions_in(answer) == [] and answer["count"] == 0


# ---- the raised clash's card (needs `queue` and `questions` both on) ----
import json
from pathlib import Path

from gatekeeper import queuestate

RAISED = json.loads((Path(__file__).parent / "fixtures" / "raised-answers.json").read_text())
MATTHEW_RAISE = "raised-matthew-4cf18ea1a3e8f675"
EMMA_RAISE = "raised-emma-e60a4541378c8566"
EMPTY_STATE = {"settled": {}, "asked": [], "seen_at": None, "acted": {"event": None, "report": None, "cut": [], "writeup": []}}


def built(monkeypatch, switches, state=EMPTY_STATE, answer=RAISED):
    if switches:
        monkeypatch.setenv("RELATE_SWITCHES_ON", switches)
    else:
        monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    return queuestate.build({}, lambda idea: None, state, "jonathan", questions=answer)["items"]


def test_a_raise_with_no_question_is_one_item_and_one_asked_from_is_none(monkeypatch):
    items = [i for i in built(monkeypatch, "queue,questions") if i["kind"] == "raised"]
    assert items == [{"id": f"raised:{MATTHEW_RAISE}", "kind": "raised",
                      "title": "matthew-codex-1 says a change clashes with its work: ‘The laptop link needs a pairing code we do not build yet’",
                      "why": queuestate.WHY_RAISED, "at": "2026-12-06T11:20:00Z",
                      "opens": f"#/question/new?raised={MATTHEW_RAISE}", "parts": [], "helper_waiting": False}]


def test_the_raise_card_names_the_helper_and_falls_back_to_a_helper(monkeypatch):
    nameless = json.loads(json.dumps(RAISED))
    nameless["raised"][0]["agent"]["name"] = None
    nameless["raised"][1]["question"] = None
    titles = {i["id"]: i["title"] for i in built(monkeypatch, "queue,questions", EMPTY_STATE, nameless) if i["kind"] == "raised"}
    assert titles[f"raised:{MATTHEW_RAISE}"].startswith("A helper says a change clashes with its work: ")
    assert titles[f"raised:{EMMA_RAISE}"].startswith("emma-claude-1 says a change clashes with its work: ")


def test_the_raise_item_needs_both_switches(monkeypatch):
    for switches in ("questions", "queue", ""):
        assert [i for i in built(monkeypatch, switches) if i["kind"] == "raised"] == [], switches


def test_a_dismissed_raise_leaves_and_a_raise_with_a_part_names_it(monkeypatch):
    gone = dict(EMPTY_STATE, settled={f"raised:{MATTHEW_RAISE}": "dismissed"})
    assert [i for i in built(monkeypatch, "queue,questions", gone) if i["kind"] == "raised"] == []
    answer = json.loads(json.dumps(RAISED))
    answer["raised"][1]["question"] = None
    items = {i["id"]: i for i in built(monkeypatch, "queue,questions", EMPTY_STATE, answer) if i["kind"] == "raised"}
    assert items[f"raised:{EMMA_RAISE}"]["parts"] == ["choice-jonathan-laptoplink"]


def card_run(steps):
    from test_screen_queue import ROW, go, queue
    item = {"id": f"raised:{MATTHEW_RAISE}", "kind": "raised",
            "title": "matthew-codex-1 says a change clashes with its work: ‘The laptop link needs a pairing code we do not build yet’",
            "why": queuestate.WHY_RAISED, "at": "2026-12-06T11:20:00Z", "opens": f"#/question/new?raised={MATTHEW_RAISE}",
            "parts": [], "helper_waiting": False}
    q = queue(items=[item])
    return item, go(q, steps=[ROW, *steps], extra={"/api/switches": {"queue": True, "questions": True}, "/api/queue/seen": {"$status": 200, "$body": q}})


def test_the_card_has_ask_the_team_and_not_now():
    from test_screen_queue import text
    item, out = card_run([])
    qp = out["steps"][0]["els"]["qp"]
    assert item["title"] in text(qp) and item["why"] in text(qp)
    assert f'data-go="#/question/new?raised={MATTHEW_RAISE}"' in qp and ">Ask the team<" in qp and ">Not now<" in qp
    assert "sign" not in text(qp).lower() and "Pick<" not in qp


def test_not_now_dismisses_the_card_like_any_other():
    from test_screen_queue import posted
    item, out = card_run([{"click": {"attrs": {"data-q": "leave", "data-id": f"raised:{MATTHEW_RAISE}"}}}])
    assert {"dismiss": item["id"]} in posted(out)
