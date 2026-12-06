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
        return data.queue("maya")


def questions_in(answer):
    return [i for i in answer["items"] if i["kind"] == "question"]


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")


def test_an_open_question_is_one_item_with_the_counts_and_no_note_in_its_id(world, clock, on):
    asked(world, clock)
    (item,) = questions_in(queue(world))
    assert item == {"id": f"question:{Q1}:", "kind": "question",
                    "title": "‘Which sign-up flow?’ waits for a pick: 2 options, no notes yet",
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
    assert world.submit(gk, asking(asks=[(Q1, "", "Which sign-up flow?")])).outcome == "accepted"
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
