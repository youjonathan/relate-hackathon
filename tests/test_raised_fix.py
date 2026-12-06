"""The review's six findings about the raised clash (switch `questions`): each test failed before its fix."""

from pathlib import Path

import pytest

from gatekeeper import questionstate
from gatekeeper.pagedata import PageData
from test_question_reads import clock, world as reads_world  # noqa: F401  (fixtures)
from test_question_statements import TOP, V3, asking
from test_raised_reads import LINE1, Q2, R1, R2, example, raised_of  # noqa: F401


def test_the_real_queue_read_carries_the_raise_nobody_asked_from(example, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions,queue")
    world, gk = example
    world.close_all()
    with PageData(world.laptop) as data:
        items = data.queue("maya")["items"]
        direct = data._questions_for_queue()
    cards = [i for i in items if i["kind"] == "raised"]
    assert [c["id"] for c in cards] == [f"raised:{R2}"], items
    assert [r["id"] for r in direct["raised"]] == [R2, R1]


def test_the_queue_has_no_raise_card_with_the_queue_switch_off(example, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    world, gk = example
    world.close_all()
    with PageData(world.laptop) as data:
        assert not [i for i in data.queue("maya")["items"] if i["kind"] == "raised"]


def test_every_question_asked_from_one_raise_shows_asked_from(example, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    world, gk = example
    q3 = "question-laptop-q3"
    out = world.submit(gk, asking(version="version-laptop-v4", replaces=V3, asks=[(q3, "", "Again?")],
                                  options=[("option-laptop-o5", q3, "A"), ("option-laptop-o6", q3, "B")],
                                  asked_from=[(q3, R1)], stays=TOP))
    assert out.outcome == "accepted", out
    assert next(r for r in raised_of(gk) if r["id"] == R1)["question"] == Q2   # the raise's own question stays the earliest
    world.close_all()
    with PageData(world.laptop) as data:
        status, answer = questionstate.page_read(data, None)
    assert status == 200
    from_of = {q["id"]: q["raised_from"] for q in answer["questions"]}
    want = {"id": R1, "line": LINE1, "agent": "Priya"}
    assert from_of[Q2] == want and from_of[q3] == want


def test_the_raise_line_has_a_class_of_its_own_so_the_confirmed_line_stays_green():
    app = Path(__file__).resolve().parent.parent / "src" / "gatekeeper" / "app"
    css = (app / "screen-question.css").read_text(encoding="utf-8")
    js = (app / "screen-question.js").read_text(encoding="utf-8")
    rules = [ln for ln in css.splitlines() if ln.startswith(".qu-said")]
    assert rules == [".qu-said{color:var(--go)}"]          # the pick's "Confirmed." line keeps its green
    assert any(ln.startswith(".qu-raised-line{") for ln in css.splitlines())
    assert 'class="qu-raised-line"' in js and js.count("qu-said") == 1
