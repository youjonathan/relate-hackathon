"""The Research screen's links to options follow the questions switch (#/research, run in node through
tests/js/app_harness.cjs)."""

import copy
import re

from test_pageserver import run_app
from test_screen_research import ANS, NOTE, SCREEN

OPTION_LINK = {"id": "option-text", "kind": "Option", "name": "Text message sign-up", "stance": "supports", "dropped": False}


def screen(switches, note):
    answers = {"/api/research": dict(ANS, notes=[note]), "/api/switches": switches}
    out = run_app({"hash": "#/research", "answers": answers}, SCREEN)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", out["screen"])), out["screen"]


def note_with(*links):
    note = copy.deepcopy(NOTE)
    note["links"] = list(links) + [l for l in note["links"] if l["kind"] == "ScoringLine"]
    return note


def test_with_questions_on_an_option_link_shows_the_plain_word():
    t, html = screen({"research": True, "questions": True}, note_with(OPTION_LINK))
    assert "option Text message sign-up" in t
    assert ">Option<" not in html


def test_with_questions_off_an_option_link_is_left_out():
    t, _ = screen({"research": True, "questions": False}, note_with(OPTION_LINK))
    assert "Text message sign-up" not in t and "Option" not in t
    assert "scoring line Usefulness" in t


def test_with_questions_off_a_note_linked_only_to_an_option_is_linked_to_nothing():
    note = copy.deepcopy(NOTE)
    note["links"] = [OPTION_LINK]
    t, _ = screen({"research": True}, note)
    assert "Text message sign-up" not in t and "Linked to nothing yet." in t
