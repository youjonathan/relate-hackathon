"""The raised clash on the screens (docs/app-screens.md, docs/question-screen.md), run in node through
tests/js/app_harness.cjs on tests/fixtures/raised-answers.json, the answer of GET /api/questions with the switch on: the
AI helpers row's mark and "Ask the team", the new-question form from a raise, and the question page's "Asked from" line."""

import copy
import json
import re
from pathlib import Path

from test_pageserver import run_app
from test_screen_helpers import HELPERS, VER, go, rows, spec, text
from test_screen_question import GET_SIGNED, STUB_SIGN, drafts_ok, run as run_question, typed, click

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "raised-answers.json").read_text())
EMMA = "raised-emma-e60a4541378c8566"     # asked already: question-jonathan-1a2b3c4d
MATTHEW = "raised-matthew-4cf18ea1a3e8f675"       # no ways, no question yet
QID = "question-jonathan-1a2b3c4d"


def answers_for_helpers(drop_question=False):
    a = copy.deepcopy(FIXTURE)
    for r in a["raised"]:
        r["version"] = VER                   # the harness's drawn version
        if drop_question:
            r["question"] = None
    return a


def helpers_on(a=None, helpers=None):
    s = spec(helpers=helpers)
    s["answers"]["/api/switches"] = {"questions": True}
    s["answers"]["/api/questions"] = a if a is not None else answers_for_helpers()
    return go(s)


def row_of(out, name):
    return next(r for r in rows(out["screen"]) if name in r["text"])


# ---- the AI helpers row ----
def test_a_raise_marks_the_helpers_row_with_the_ways_and_the_asked_link():
    out = helpers_on()
    assert "/api/questions" in out["fetched"]
    emma = row_of(out, "emma-claude")
    t = re.sub(r"\s+", " ", emma["text"])
    assert "Raised a clash" in t and "Keyboard row for everyone" in t and "Share sheet for one-off pastes, keyboard row for the rest" in t
    assert "It said back" not in t or t.index("Raised a clash") > t.index("It said back")   # the mark is beside the said-back line
    assert "The team was asked:" in t and "Which paste flow?" in t and "Ask the team" not in t
    assert f'data-go="#/question/{QID}"' in out["screen"]


def test_a_raise_nobody_asked_from_has_ask_the_team_that_opens_the_form_from_the_raise():
    out = helpers_on()
    matthew = row_of(out, "matthew-codex-1")
    t = re.sub(r"\s+", " ", matthew["text"])
    assert "Raised a clash" in t and "Ask the team" in t and "The team was asked" not in t
    assert "Laptop link copies need a device name we do not collect yet" in t     # the line, with no ways under it
    assert f'data-go="#/question/new?raised={MATTHEW}"' in out["screen"]


def test_the_button_shows_for_a_raise_with_no_question_in_the_fixture_shape():
    out = helpers_on(answers_for_helpers(drop_question=True))
    assert f'data-go="#/question/new?raised={EMMA}"' in out["screen"] and "The team was asked" not in text(out["screen"])


def test_a_raise_for_another_version_or_helper_marks_nothing():
    a = answers_for_helpers()
    for r in a["raised"]:
        r["version"] = "version-jonathan-1"
    out = helpers_on(a)
    assert "Raised a clash" not in out["screen"]
    a = answers_for_helpers()
    a["raised"][0]["agent"]["id"] = "agent-nobody"
    a["raised"][1]["agent"]["id"] = "agent-nobody"
    assert "Raised a clash" not in helpers_on(a)["screen"]


def test_a_helper_with_no_raise_has_no_mark_and_the_text_is_set_as_text():
    a = answers_for_helpers()
    a["raised"][1]["options"] = ["<b>x</b>", "y"]
    out = helpers_on(a)
    assert "<b>x</b>" not in out["screen"] and "&lt;b&gt;x&lt;/b&gt;" in out["screen"]
    assert "Raised a clash" not in row_of(out, "jonathan-opencode")["text"]


def test_with_the_switch_off_nothing_is_asked_and_no_row_changes():
    base = go(spec())
    for switches in ({"questions": False}, {}):
        s = spec()
        s["answers"]["/api/switches"] = switches
        s["answers"]["/api/questions"] = answers_for_helpers()
        out = go(s)
        assert "/api/questions" not in out["fetched"]
        assert out["screen"] == base["screen"] and "Raised a clash" not in out["screen"]


# ---- the new-question form from a raise ----
RAISED_HASH = "#/question/new?raised=" + EMMA


def raised_answers(question=None):
    a = copy.deepcopy(FIXTURE)
    if question is False:
        for r in a["raised"]:
            r["question"] = None
    return a


def ask_from(*steps, hash_=RAISED_HASH, a=None, **kw):
    return run_question(a if a is not None else raised_answers(False), hash_=hash_, steps=list(steps), **kw)


def test_the_form_shows_the_helpers_line_and_fills_the_ways_as_options_with_the_title_empty():
    out = ask_from()
    s, t = out["screen"], text_of(out["screen"])
    assert "emma-claude-1, on emma, said: “A share sheet means a second paste flow; mine assumes one”" in t
    assert 'data-jf="qu:ask-opt-0"' in s and 'value="Keyboard row for everyone"' in s
    assert 'value="Share sheet for one-off pastes, keyboard row for the rest"' in s and 'data-jf="qu:ask-opt-2"' not in s
    assert 'data-jf="qu:ask-title"' in s and 'placeholder="Which paste flow?" value=""' in s
    assert "Ask the team a question" in t and "Ask a question" in text_of(out["tb"])


def test_a_raise_with_no_ways_gives_two_empty_fields():
    out = ask_from(hash_="#/question/new?raised=" + MATTHEW)
    s = out["screen"]
    assert "Laptop link copies need a device name" in text_of(s)
    assert 'data-jf="qu:ask-opt-1"' in s and 'data-jf="qu:ask-opt-2"' not in s and 'value="Text' not in s


def test_confirm_sends_from_raised_with_the_options_the_person_left():
    new_id = "question-jonathan-ffff0000"
    st = json.dumps({"what": "change", "asks": [new_id + "|" + "|Who signs up by email?"]})
    out = ask_from(STUB_SIGN, typed("qu:ask-title", "Who signs up by email?"), typed("qu:ask-reason", "A helper found a clash"),
                   click("ask-go"), GET_SIGNED, answers={"/api/questions/drafts": drafts_ok(st)})
    body = json.loads(out["posted"][0]["body"])
    assert body["ask"] == {"title": "Who signs up by email?", "under": "", "options": [
        "Keyboard row for everyone", "Share sheet for one-off pastes, keyboard row for the rest"], "from_raised": EMMA}
    assert out["steps"][-1]["value"] == [["version-laptop-draft", st]]


def test_the_person_can_edit_the_filled_options_before_confirming():
    out = ask_from(typed("qu:ask-title", "Who?"), typed("qu:ask-opt-0", "Text for all"), typed("qu:ask-reason", "r"), click("ask-go"),
                   answers={"/api/questions/drafts": {"$status": 422, "$body": {"ok": False, "reason": "no"}}})
    assert json.loads(out["posted"][0]["body"])["ask"]["options"][0] == "Text for all"


def test_a_form_with_no_raise_sends_no_from_raised_and_an_asked_raise_is_not_sent():
    out = ask_from(typed("qu:ask-title", "T"), typed("qu:ask-opt-0", "a"), typed("qu:ask-opt-1", "b"), typed("qu:ask-reason", "r"),
                   click("ask-go"), hash_="#/question/new", answers={"/api/questions/drafts": {"$status": 422, "$body": {"ok": False, "reason": "x"}}})
    assert "from_raised" not in json.loads(out["posted"][0]["body"])["ask"]
    asked = ask_from(typed("qu:ask-title", "T"), typed("qu:ask-opt-0", "a"), typed("qu:ask-opt-1", "b"), typed("qu:ask-reason", "r"),
                     click("ask-go"), a=raised_answers(), answers={"/api/questions/drafts": {"$status": 422, "$body": {"ok": False, "reason": "x"}}})
    assert "The team was asked already" in text_of(asked["screen"])
    assert "from_raised" not in json.loads(asked["posted"][0]["body"])["ask"]


def test_an_unknown_raise_says_so_and_the_form_still_asks_on_its_own():
    out = ask_from(hash_="#/question/new?raised=raised-nobody-1")
    assert "not on the page any more" in text_of(out["screen"]) and 'data-jf="qu:ask-opt-0"' in out["screen"]


# ---- the question page ----
def text_of(html):
    return text(html).replace("&#39;", "'").replace("&quot;", '"')


def test_the_question_page_says_where_it_was_asked_from():
    fixture_q = FIXTURE["questions"][0]
    out = run_question(FIXTURE, hash_="#/question/" + fixture_q["id"])
    assert "Asked from emma-claude-1’s line: “A share sheet means a second paste flow; mine assumes one”" in text_of(out["screen"])


def test_a_question_not_asked_from_a_raise_has_no_such_line():
    out = run_question(FIXTURE, hash_="#/question/" + FIXTURE["questions"][1]["id"])
    assert "Asked from" not in out["screen"]
