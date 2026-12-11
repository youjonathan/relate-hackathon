"""The Event screen (docs/event-screen.md), run in node through tests/js/app_harness.cjs with stand-in answers in the
shape of GET /api/event and GET /api/assistant. The routes are tested with the server (tests/test_event_routes.py); here
the answers are made up."""

import copy
import json
import re

import pytest

from gatekeeper import event, eventtext
from test_pageserver import run_app

SCREEN = "screen-event.js"
RULES = "Rules\nUsefulness (20 points): How useful it is.\nCreativity (10 points): How fresh it is.\nSubmit\n☐ A short video.\n"
LINES = [
    {"id": "line-1", "name": "Usefulness", "points": 20, "words": "Usefulness (20 points): How useful it is.", "source": "a",
     "source_address": "https://x.example/rules", "source_read": "2026-11-27", "answered_by": [{"id": "c-bgs", "title": "Background saver"}], "not_counting": []},
    {"id": "line-2", "name": "Creativity", "points": 10, "words": "Creativity (10 points): How fresh it is.", "source": "a",
     "source_address": "https://x.example/rules", "source_read": "2026-11-27", "answered_by": [],
     "not_counting": [{"id": "c-old", "title": "Old part", "why": "it was cut by matthew at 2026-11-28T11:30:00Z"}]},
]
ITEMS = [
    {"id": "item-1", "words": "A short video.", "source": "a", "shown_by": [{"id": "s1", "title": "Paste from the keyboard row", "state": "worked"}], "not_counting": []},
    {"id": "item-2", "words": "A link to the repository.", "source": "a", "shown_by": [], "not_counting": []},
]
EVENT = {"id": "event-1", "name": "Relate Hackathon", "deadline": "2026-12-12T02:00:00Z", "deadline_words": "Dec 11, 2026 @ 6:00pm PST",
         "at": "2026-11-27T10:00:00Z", "signed_by": "jonathan",
         "sources": [{"key": "a", "address": "https://x.example/rules", "read": "2026-11-27", "sha256": "ab" * 32}]}
CLOCK = {"at": "2026-12-12T02:00:00Z", "line": "Deadline Dec 11, 2026 @ 6:00pm PST (2026-12-12T02:00:00Z): 326.5 hours left.", "source": "event"}
PARTS = [{"id": "c-bgs", "title": "Background saver"}, {"id": "c-hist", "title": "History"}]
STEPS = [{"id": "s1", "title": "Paste from the keyboard row"}, {"id": "s2", "title": "See the history"}]


def answer(event_=EVENT, lines=LINES, items=ITEMS, marks=None, person="jonathan", **kw):
    a = {"ok": True, "idea": "idea-1", "person": person, "event": copy.deepcopy(event_), "clock": CLOCK,
         "lines": copy.deepcopy(lines) if event_ else [], "items": copy.deepcopy(items) if event_ else [],
         "answers": {"id": "answers-1", "at": "2026-11-28T10:00:00Z", "signed_by": "jonathan", "event": "event-1",
                     "marks": marks if marks is not None else [["c-bgs", "line-1"], ["s1", "item-1"]]},
         "parts": PARTS, "steps": STEPS, "queries": [], "cannot_see": ["Whether a part really answers a line."]}
    a.update(kw)
    return a


def spec(ans=None, steps=(), key=False, person="jonathan", extra=None, talk=False):
    answers = {"/api/event": answer() if ans is None else ans,
               "/api/assistant": {"source": key if isinstance(key, str) else "key" if key else "none", "model": "m", "relay_host": None}}
    answers.update(extra or {})
    if talk:   # Talk on (a stand-in Talk screen): the links go to Talk's change block
        answers.setdefault("/api/switches", {"talk": True})
    return {"hash": "#/event", "person": person, "answers": answers, "steps": list(steps), "talkScreen": talk}


def run(*a, **kw):
    return run_app(spec(*a, **kw), SCREEN)


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"')


def click(action, **attrs):
    return {"click": {"attrs": dict({"data-ev": action}, **{"data-" + k: v for k, v in attrs.items()})}}


def type_into(field, value):
    return {"input": {"attrs": {"data-f": field}, "value": value}}


def payload():
    return {"eval": "App.screenDef('event').payload()"}


SIGN_STUB = """
window.signCalls = [];
App.signDraft = function (id, shown) {
  window.signCalls.push([id, shown]);
  return Promise.resolve(window.signAnswer || { ok: true, outcome: { ok: true } });
};
"""


@pytest.fixture
def stub(tmp_path):
    f = tmp_path / "screen-sign-stub.js"
    f.write_text(SIGN_STUB, encoding="utf-8")
    return f


# ---- the frame ----

def test_the_screen_is_the_event_route_and_the_event_row_is_above_product():
    out = run()
    assert out["hash"] == "#/event"
    rows = re.findall(r'class="ni(?: act)?" data-go="(#/\w+)"', out["sb"])
    assert rows[0] == "#/event" and rows[1] == "#/product"
    assert re.findall(r'class="ni act" data-go="(#/\w+)"', out["sb"]) == ["#/event"]
    assert text(out["tb"]).startswith("Event Mark what answers what Correct the event")
    assert out["fetched"].count("/api/event") == 1 and "/api/assistant" in out["fetched"]


def test_nothing_is_drawn_before_the_first_answer():
    out = run_app({"hash": "#/event", "answers": {}}, SCREEN)
    assert out["screen"] == "" and "Correct the event" not in out["tb"]


# ---- the read view ----

def test_the_read_view_shows_the_event_the_deadline_the_sources_the_lines_and_the_items():
    t = text(run()["screen"])
    assert "Relate Hackathon" in t and "326.5 hours left" in t
    assert "The page says: “Dec 11, 2026 @ 6:00pm PST”" in t
    assert "https://x.example/rules, read on 27 Nov" in t
    assert "Scoring lines out of 30 points" in t
    assert "20 Usefulness Background saver answers it. The contest’s words Usefulness (20 points): How useful it is." in t
    assert t.index("10 Creativity") > t.index("20 Usefulness")
    assert "A short video. A demo step, worked" in t and "Shown by “Paste from the keyboard row”, worked." in t


def test_what_nothing_answers_or_shows_is_said_plainly_and_marks_that_do_not_count_say_why():
    t = text(run()["screen"])
    assert t.count("Nothing in the plan answers it yet.") == 1
    assert t.count("Not shown yet") == 1
    assert "“Old part” no longer counts: it was cut by matthew at 28 Nov, 11:30." in t   # the harness runs in UTC
    assert "2026-11-28T11:30:00Z" not in t
    plain = text(run(answer(lines=[dict(LINES[0], answered_by=[])], items=[dict(ITEMS[0], shown_by=[])]))["screen"])
    assert plain.count("Nothing in the plan answers it yet.") == 1 and plain.count("Not shown yet") == 1


def test_with_no_event_one_paragraph_says_what_it_is_for_and_a_button_sets_it():
    out = run(answer(event_=None))
    t = text(out["screen"])
    assert "No event is set yet" in t and "deadline" in t and "scoring lines" in t
    assert out["screen"].count('data-ev="start-edit"') == 1 and "Set the event" in t
    assert "Mark what answers what" not in out["tb"] and "Correct the event" not in out["tb"]


# ---- the editor ----

def test_the_editor_checks_each_row_against_the_paste_as_the_person_types():
    out = run(answer(event_=None), [click("start-edit"), type_into("paste:a", RULES), click("ln-add"),
                                     type_into("lwords:1", "Usefulness (20 points): How useful it is."),
                                     type_into("lname:1", "Usefulness"), type_into("lpoints:1", "20"),
                                     click("ln-add"), type_into("lwords:2", "Creativity (10 points): How fresh it WAS."),
                                     click("it-add"), type_into("iwords:3", "☐ A short video."),
                                     click("it-add"), type_into("iwords:4", "A song.")])
    screen = out["steps"][-1]["screen"]
    rows = screen.split('class="ev-row ev-ed"')[1:]
    assert len(rows) == 4
    assert "Not in the page" not in rows[0] and "Not in the page" in rows[1]
    assert "Not in the page" not in rows[2] and "Not in the page" in rows[3]
    assert "Fill the rows from the page by hand." in text(screen) and "Suggest from this page" not in screen


def test_a_name_outside_the_words_and_points_not_in_the_words_are_shown_on_the_row():
    out = run(answer(event_=None), [click("start-edit"), type_into("paste:a", RULES), click("ln-add"),
                                     type_into("lwords:1", "Usefulness (20 points): How useful it is."),
                                     type_into("lname:1", "Great"), type_into("lpoints:1", "20"),
                                     type_into("lname:1", "Usefulness"), type_into("lpoints:1", "21")])
    assert "The points are not a number in the line’s words." in text(out["steps"][-1]["screen"])
    out = run(answer(event_=None), [click("start-edit"), type_into("paste:a", RULES), click("ln-add"),
                                     type_into("lwords:1", "Usefulness (20 points): How useful it is."),
                                     type_into("lname:1", "Great"), type_into("lpoints:1", "20")])
    assert "The name is not inside the line’s words." in text(out["steps"][-1]["screen"])


def test_the_deadline_is_shown_in_the_page_words_the_utc_time_and_the_persons_own_time():
    out = run(answer(event_=None), [click("start-edit"), type_into("words", "Dec 11, 2026 @ 6:00pm PST"),
                                     type_into("utc", "2026-12-12T02:00:00Z")])   # the harness runs in UTC
    t = text(out["steps"][-1]["screen"])
    assert "That is Dec 12, 2026 @ 2:00am UTC in your time zone." in t
    out = run(answer(event_=None), [click("start-edit"), type_into("words", "Dec 11, 2026 @ 6:00pm PST")])
    assert "the server reads the words" in text(out["steps"][-1]["screen"])
    out = run(answer(event_=None), [click("start-edit"), type_into("utc", "tomorrow")])
    assert "Not a UTC time" in text(out["steps"][-1]["screen"])


def test_the_suggest_button_is_there_only_when_the_server_says_a_key_is_set():
    steps = [click("start-edit"), type_into("paste:a", RULES)]
    assert 'data-ev="suggest"' not in run(answer(event_=None), steps)["steps"][-1]["screen"]
    with_key = run(answer(event_=None), steps, key=True)["steps"][-1]["screen"]
    assert with_key.count('data-ev="suggest"') == 1 and "Suggest from this page" in with_key


def test_the_suggest_button_is_there_when_the_server_says_source_claude():
    steps = [click("start-edit"), type_into("paste:a", RULES)]
    screen = run(answer(event_=None), steps, key="claude")["steps"][-1]["screen"]
    assert screen.count('data-ev="suggest"') == 1 and "Suggest from this page" in screen


SUG = {"ok": True, "id": "suggestion-1", "status": "ready", "sha256": "0" * 64, "name": "Rules",
       "deadline": {"words": "Dec 11, 2026 @ 6:00pm PST", "utc": "2026-12-12T02:00:00Z"},
       "lines": [{"name": "Usefulness", "points": "20", "words": "Usefulness (20 points): How useful it is."}],
       "items": [{"words": "A short video."}],
       "left_out": [{"what": "scoring line 2", "words": "Made up", "reason": "the sentence is not in the pasted page"}]}
STARTED = {"$status": 202, "$body": {"ok": True, "id": "suggestion-1", "source": "a", "status": "writing"}}
POLL = "/api/event/suggest/suggestion-1"
SUGGEST_STEPS = [click("start-edit"), type_into("paste:a", RULES), click("suggest", key="a")]


def test_suggest_posts_the_page_then_asks_until_it_is_written_and_fills_the_rows():
    out = run(answer(event_=None), SUGGEST_STEPS, key=True, extra={"/api/event/suggest": STARTED, POLL: SUG})
    assert out["posted"][-1]["path"] == "/api/event/suggest"
    assert json.loads(out["posted"][-1]["body"]) == {"source": "a", "paste": RULES}
    assert POLL in out["fetched"]
    screen = out["steps"][-1]["screen"]
    t = text(screen)
    assert screen.count('class="ev-row ev-ed"') == 2 and "Check each one against the page" in t
    assert "scoring line 2: the sentence is not in the pasted page" in t
    assert "Not in the page" not in screen
    p = run(answer(event_=None), SUGGEST_STEPS + [payload()], key=True,
            extra={"/api/event/suggest": STARTED, POLL: SUG})["steps"][-1]["value"]
    assert p["name"] == "Rules" and p["deadline"] == "2026-12-12T02:00:00Z"
    assert p["lines"] == [{"source": "a", "name": "Usefulness", "points": "20", "words": "Usefulness (20 points): How useful it is."}]
    assert p["items"] == [{"source": "a", "words": "A short video."}]


def test_a_suggestion_still_being_written_is_asked_again_and_the_button_waits():
    writing = {"ok": True, "id": "suggestion-1", "status": "writing"}
    out = run(answer(event_=None), SUGGEST_STEPS + [{"fire": 1500}], key=True,
              extra={"/api/event/suggest": STARTED, POLL: [writing, writing, SUG]})
    before, after = out["steps"][-2]["screen"], out["steps"][-1]["screen"]
    assert "ev-spin" in before and 'class="ev-row ev-ed"' not in before   # asked once, still writing
    assert "ev-spin" in after and 'class="ev-row ev-ed"' not in after     # asked twice, still writing
    out = run(answer(event_=None), SUGGEST_STEPS + [{"fire": 1500}, {"fire": 1500}], key=True,
              extra={"/api/event/suggest": STARTED, POLL: [writing, writing, SUG]})
    done = out["steps"][-1]["screen"]
    assert "ev-spin" not in done and done.count('class="ev-row ev-ed"') == 2
    assert out["fetched"].count(POLL) == 3


def test_a_suggestion_that_failed_says_why_and_changes_no_row():
    failed = {"ok": True, "id": "suggestion-1", "status": "failed", "reason": "The assistant's answer could not be used: x."}
    out = run(answer(event_=None), SUGGEST_STEPS, key=True, extra={"/api/event/suggest": STARTED, POLL: failed})
    screen = out["steps"][-1]["screen"]
    assert "The assistant's answer could not be used" in text(screen) and 'class="ev-row ev-ed"' not in screen
    assert "ev-spin" not in screen


def test_a_refused_suggestion_says_why_and_changes_no_row():
    out = run(answer(event_=None), [click("start-edit"), type_into("paste:a", RULES), click("suggest", key="a")], key=True,
              extra={"/api/event/suggest": {"$status": 503, "$body": {"ok": False, "reason": "The event suggestion needs your own ANTHROPIC_API_KEY: x"}}})
    screen = out["steps"][-1]["screen"]
    assert "needs your own ANTHROPIC_API_KEY" in text(screen) and 'class="ev-row ev-ed"' not in screen
    assert POLL not in out["fetched"]


def test_a_correction_opens_with_the_event_filled_and_sends_ids_only_for_unchanged_rows():
    out = run(None, [click("edit"), payload(), type_into("lwords:2", "Creativity (10 points): How fresh it is"), type_into("iwords:4", "A link to the repo."), payload()])
    first, second = out["steps"][1]["value"], out["steps"][-1]["value"]
    assert first["name"] == "Relate Hackathon" and first["deadline"] == "2026-12-12T02:00:00Z"
    assert first["sources"] == [{"key": "a", "address": "https://x.example/rules", "read": "2026-11-27", "sha256": "ab" * 32}]
    assert [l["id"] for l in first["lines"]] == ["line-1", "line-2"] and [i["id"] for i in first["items"]] == ["item-1", "item-2"]
    assert first["lines"][0]["points"] == "20"
    assert "id" in second["lines"][0] and "id" not in second["lines"][1] and "id" in second["items"][0] and "id" not in second["items"][1]
    t = text(out["steps"][-1]["screen"])
    assert "Changed: becomes a new line." in t and "Unchanged: keeps its marks." in t


def test_a_second_page_is_another_source_and_each_row_names_its_source():
    out = run(answer(event_=None), [click("start-edit"), type_into("paste:a", RULES), click("src-add"), type_into("paste:b", "Overview\nA second page line."),
                                     click("it-add"), type_into("iwords:1", "A second page line."), type_into("isource:1", "b"), payload()])
    screen = out["steps"][-2]["screen"]
    assert 'data-source="b"' in screen and "Page b" in screen and "ev-sel" in screen
    p = out["steps"][-1]["value"]
    assert [s["key"] for s in p["sources"]] == ["a", "b"] and p["items"] == [{"source": "b", "words": "A second page line."}]
    assert "Not in the page" not in text(out["steps"][-2]["screen"])


def test_review_is_refused_on_the_screen_for_an_incomplete_row_before_any_post():
    out = run(answer(event_=None), [click("start-edit"), click("ed-review")])
    assert "The event has no name yet" in text(out["steps"][-1]["screen"]) and out["posted"] == []
    out = run(answer(event_=None), [click("start-edit"), type_into("paste:a", RULES), type_into("name", "Rules"), click("ln-add"),
                                     type_into("lwords:1", "Usefulness (20 points): How useful it is."), click("ed-review")])
    assert "Scoring line 1 needs its words, its name and its points." in text(out["steps"][-1]["screen"]) and out["posted"] == []


def statement():
    sha = eventtext.sha256_text(RULES.strip())
    return event.build_event("jonathan", "laptop", "event-laptop-1", "Rules", [("a", "2026-12-03", sha, "https://x.example/rules")],
                             [("line-laptop-1", "a", "20", "Usefulness", "Usefulness (20 points): How useful it is.")],
                             [("item-laptop-1", "a", "A short video.")], deadline="2026-12-12T02:00:00Z",
                             deadline_words="Dec 11, 2026 @ 6:00pm PST")


def test_review_shows_the_exact_statement_and_signing_goes_through_sign_draft(stub):
    text_ = statement()
    steps = [click("start-edit"), type_into("paste:a", RULES), type_into("name", "Rules"), type_into("words", "Dec 11, 2026 @ 6:00pm PST"),
             type_into("utc", "2026-12-12T02:00:00Z"), click("ln-add"), type_into("lwords:1", "Usefulness (20 points): How useful it is."),
             type_into("lname:1", "Usefulness"), type_into("lpoints:1", "20"), click("it-add"), type_into("iwords:2", "☐ A short video."),
             click("ed-review"), click("ed-sign"), {"eval": "window.signCalls"},
             {"eval": "App.screenDef('event').state().mode"}]
    out = run_app(spec(answer(event_=None), steps, extra={"/api/event/drafts": {"$status": 201, "$body": {
        "ok": True, "id": "event-laptop-1", "statement": text_, "deadline": "2026-12-12T02:00:00Z", "deadline_words": "Dec 11, 2026 @ 6:00pm PST"}}}),
        stub, SCREEN)
    sent = json.loads(out["posted"][0]["body"])
    assert out["posted"][0]["path"] == "/api/event/drafts" and sent["lines"][0]["points"] == "20" and sent["items"][0]["words"] == "A short video."
    review = out["steps"][11]["screen"]
    assert "You are about to confirm" in review and "Your passkey will confirm exactly this text:" in review
    assert re.search(r'<div class="ev-code">(.*?)</div>', review, re.S).group(1).replace("&quot;", '"').replace("&#39;", "'").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">") == text_
    assert "which is Dec 12, 2026 @ 2:00am UTC in your time zone" in text(review) and "Confirm as Jonathan" in text(review)
    src_line = re.search(r'<div class="ev-src">.*?</span></div>', review, re.S).group(0)   # the page's line (the signed text below keeps the raw date and fingerprint)
    assert "read 3 Dec." in text(src_line) and "sha256" not in text(src_line) and "2026-12-03" not in text(src_line)
    assert re.search(r'<span class="ev-lt" title="sha256 [0-9a-f]{64}">', src_line)   # the fingerprint is the hover text
    assert out["values"][-2] == [["event-laptop-1", text_]]
    assert out["values"][-1] == "read"   # signed: back to the read view


def test_a_refusal_from_the_server_is_shown_on_the_editor_and_nothing_is_signed(stub):
    steps = [click("start-edit"), type_into("paste:a", RULES), type_into("name", "Rules"), click("ed-review"), {"eval": "window.signCalls"}]
    out = run_app(spec(answer(event_=None), steps, extra={"/api/event/drafts": {"$status": 422, "$body": {"ok": False, "reason": "scoring line 2: not in the page: x"}}}),
                  stub, SCREEN)
    assert "scoring line 2: not in the page: x" in text(out["steps"][-2]["screen"]) and out["values"][-1] == []


# ---- the marks editor ----

def test_the_marks_editor_is_prefilled_from_the_current_answers_and_lists_parts_and_steps():
    out = run(None, [click("marks")])
    screen = out["steps"][0]["screen"]
    ticks = re.findall(r'data-thing="([^"]+)" data-target="([^"]+)" role="checkbox" aria-checked="(\w+)"', screen)
    assert ticks == [("c-bgs", "line-1", "true"), ("c-hist", "line-1", "false"), ("c-bgs", "line-2", "false"), ("c-hist", "line-2", "false"),
                     ("s1", "item-1", "true"), ("s2", "item-1", "false"), ("s1", "item-2", "false"), ("s2", "item-2", "false")]
    assert "Background saver" in screen and "Paste from the keyboard row" in screen and "2 marks ticked" in text(screen)


def test_marks_that_no_longer_fit_are_left_out_of_the_ticks_and_counted():
    out = run(answer(marks=[["c-bgs", "line-1"], ["c-gone", "line-1"], ["s1", "line-1"]]), [click("marks")])
    screen = out["steps"][0]["screen"]
    assert "2 earlier marks left out of the ticks" in text(screen) and "1 mark ticked" in text(screen)


def test_ticking_changes_the_marks_and_review_posts_exactly_the_ticked_pairs(stub):
    body = {"ok": True, "id": "answers-laptop-1", "statement": event.build_answers("jonathan", "laptop", "answers-laptop-1", "idea-1", "event-1",
                                                                                    [("c-hist", "line-2")], "answers-1")}
    steps = [click("marks"), click("mk-toggle", thing="c-bgs", target="line-1"), click("mk-toggle", thing="c-hist", target="line-2"),
             {"eval": "App.screenDef('event').markList()"}, click("mk-review"), click("mk-sign"), {"eval": "window.signCalls"}]
    out = run_app(spec(None, steps, extra={"/api/answers/drafts": {"$status": 201, "$body": body}}), stub, SCREEN)
    assert out["values"][0] == [["c-hist", "line-2"], ["s1", "item-1"]]
    assert out["posted"][0]["path"] == "/api/answers/drafts" and json.loads(out["posted"][0]["body"]) == {"marks": [["c-hist", "line-2"], ["s1", "item-1"]], "idea": "idea-1"}
    review = text(out["steps"][4]["screen"])
    assert "confirms 1 mark, replacing the list now confirmed" in review and "“History” answers or shows “Creativity”" in review
    assert out["values"][1] == [["answers-laptop-1", body["statement"]]]


def test_with_no_parts_or_steps_the_marks_editor_says_so_and_links_to_where_they_are_made():
    out = run(answer(parts=[], steps=[], marks=[]), [click("marks")], talk=True)
    t = text(out["steps"][0]["screen"])
    assert "No part of the product is live yet" in t and "The demo has no steps yet" in t
    assert 'data-go="#/talk/change"' in out["steps"][0]["screen"] and 'data-go="#/demo"' in out["steps"][0]["screen"]


def test_cancel_and_escape_go_back_to_the_read_view():
    out = run(None, [click("marks"), click("mk-cancel"), click("edit"), {"keydown": {"key": "Escape"}}])
    assert "Relate Hackathon" in text(out["steps"][1]["screen"]) and "Tick the parts" not in out["steps"][1]["screen"]
    assert "Correct the event" in out["steps"][3]["tb"] and "Paste the hackathon" not in out["steps"][3]["screen"]


# ---- the fixes of the final review ----

def test_changing_the_deadline_words_clears_the_old_utc_time():
    out = run(None, [click("edit"), payload(), type_into("words", "Dec 12, 2026 @ 6:00pm PST"), payload()])
    assert out["steps"][1]["value"]["deadline"] == "2026-12-12T02:00:00Z"
    assert out["steps"][-1]["value"]["deadline"] == "" and out["steps"][-1]["value"]["deadline_words"] == "Dec 12, 2026 @ 6:00pm PST"
    # the same words (only the spacing differs) keep the UTC time; a typed UTC time after the words stays
    out = run(None, [click("edit"), type_into("words", "Dec 11, 2026  @ 6:00pm PST"), payload(),
                     type_into("words", "Dec 13, 2026 @ 6:00pm PST"), type_into("utc", "2026-12-14T02:00:00Z"), payload()])
    assert out["steps"][2]["value"]["deadline"] == "2026-12-12T02:00:00Z"
    assert out["steps"][-1]["value"]["deadline"] == "2026-12-14T02:00:00Z"


def test_a_source_saved_on_this_laptop_says_so_and_one_that_is_not_opens_as_an_empty_paste_box():
    kept = dict(EVENT, sources=[dict(EVENT["sources"][0], saved=True)])
    t = text(run(answer(event_=kept), [click("edit")])["steps"][-1]["screen"])
    assert "This page is saved on this laptop" in t and "not saved" not in t
    gone = dict(EVENT, sources=[dict(EVENT["sources"][0], saved=False)])
    out = run(answer(event_=gone), [click("edit"), payload()])
    screen = out["steps"][-1 - 1]["screen"]
    t = text(screen)
    assert "saved on this laptop (read" not in t and "This page is not saved on this laptop; paste it again to check new lines." in t
    assert 'data-f="paste:a"' in screen and "Paste this page again" not in screen
    assert out["steps"][-1]["value"]["sources"] == [{"key": "a", "address": "https://x.example/rules", "read": "2026-11-27", "paste": ""}]
    # a review before pasting it again is refused on the screen
    out = run(answer(event_=gone), [click("edit"), click("ed-review")])
    assert "Page a has nothing pasted." in text(out["steps"][-1]["screen"]) and out["posted"] == []
    # once pasted, the line is gone and rows are checked against the page
    out = run(answer(event_=gone), [click("edit"), type_into("paste:a", RULES)])
    assert "not saved on this laptop" not in text(out["steps"][-1]["screen"])
    # an answer that does not say (an older server) is read as saved
    assert "This page is saved on this laptop" in text(run(None, [click("edit")])["steps"][-1]["screen"])


def test_the_marks_are_sent_with_the_idea_the_screen_shows():
    body = {"ok": True, "id": "answers-laptop-1", "statement": event.build_answers("jonathan", "laptop", "answers-laptop-1", "idea-1", "event-1",
                                                                                    [("c-bgs", "line-1")], "answers-1")}
    out = run(answer(idea="idea-2"), [click("marks"), click("mk-review")],
              extra={"/api/answers/drafts": {"$status": 201, "$body": body}})
    assert json.loads(out["posted"][0]["body"])["idea"] == "idea-2"
    assert json.loads(out["posted"][0]["body"])["marks"] == [["c-bgs", "line-1"], ["s1", "item-1"]]


def test_the_row_check_folds_the_white_space_the_server_folds_and_nothing_else():
    page = "A line\x1cwith\x1dodd\x1espaces\x1fand\x85more\u00a0words"
    cases = [(page, "A line with odd spaces and more words"),
             ("one\ufefftwo", "one two"), ("one\ufefftwo", "one\ufefftwo"),
             ("A\u3000B\u2028C\u200aD", "A B C D"), ("x\u200by", "x y"), ("x\u180ey", "x y"),
             ("tab\there", "tab here")]
    exprs = [{"eval": "App.screenDef('event').found(%s, %s)" % (json.dumps(a), json.dumps(b))} for a, b in cases]
    out = run(None, exprs)
    assert out["values"] == [eventtext.found(a, b) for a, b in cases]
    assert out["values"][:1] == [True] and out["values"][1:3] == [False, True]   # a no-break FEFF is not white space
    cleaned = [{"eval": "App.screenDef('event').cleanItem(%s)" % json.dumps(w)} for w in
               ["\ufeff\u2610 x", "\x1c\u2610\x85 x\x1f", "\u2610\ufeffx"]]
    values = run(None, cleaned)["values"]
    assert values == [eventtext.clean_item(w) for w in ["\ufeff\u2610 x", "\x1c\u2610\x85 x\x1f", "\u2610\ufeffx"]]


def test_a_name_with_an_invisible_character_is_refused_on_the_screen():
    out = run(answer(event_=None), [click("start-edit"), type_into("paste:a", RULES), type_into("name", "Rules\u200b"),
                                     click("ed-review")])
    assert "cannot be seen" in text(out["steps"][-1]["screen"]) and out["posted"] == []
