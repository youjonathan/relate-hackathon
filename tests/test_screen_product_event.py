"""The top of the Product screen: the event's hours left, each scoring line with what answers it, the link to the
Event screen (docs/app-screens.md), run in node through tests/js/app_harness.cjs with made-up answers shaped like
GET /api/event (docs/event-check.md, "The route")."""

import re

from test_screen_product import answers_after, run, text

EVENT_PATH = "/api/event?idea=idea-maya-shiftapp"   # Product asks for the idea of the version it shows
LINE = "Deadline Dec 11, 2026 @ 6:00pm PST (2026-12-12T02:00:00Z): 326.5 hours left."
EVENT = {"id": "event-1", "name": "Relate hackathon", "deadline": "2026-12-12T02:00:00Z", "deadline_words": "Dec 11", "at": "2026-12-01T10:00:00Z",
         "signed_by": "maya", "sources": []}


def line(lid, name, points, answered=(), cut=()):
    return {"id": lid, "name": name, "points": points, "words": name, "source": "s",
            "answered_by": [{"id": i, "title": t} for i, t in answered],
            "not_counting": [{"id": i, "title": t, "why": w} for i, t, w in cut]}


LINES = [line("l1", "Functionality and completeness", 25, answered=[("c1", "Texts"), ("c2", "Reminders")]),
         line("l2", "Creativity", 10),
         line("l3", "Documentation", 20, cut=[("c3", "Calendar view", "Theo dropped it in v2")])]


def event_answer(event=EVENT, lines=LINES, clock=None):
    return {"ok": True, "idea": "idea-maya-shiftapp", "event": event, "clock": clock or {"line": LINE, "source": "event", "passed": False},
            "lines": lines if event else [], "items": [], "answers": None, "parts": [], "steps": []}


def product(event_ans):
    a = answers_after()
    a[EVENT_PATH] = event_ans
    return run(a)


def top(html):
    m = re.search(r'<div class="pr-ev">.*?(?=<div class="ov-top">)', html, re.S)
    assert m, "no event block"
    return m.group(0)


def test_with_an_event_the_hours_left_line_and_each_scoring_line():
    out = product(event_answer())
    t = text(top(out["screen"]))
    assert t.startswith(LINE)
    assert "Relate hackathon" in t
    assert "Functionality and completeness 25 points Texts, Reminders" in t
    assert "Creativity 10 points nothing answers it" in t
    assert "Calendar view does not count: Theo dropped it in v2" in t
    assert "Documentation 20 points nothing answers it" in t   # only a cut part marked: nothing counts
    assert out["errors"] == []
    # Product's own content stays below, unchanged
    assert '<div class="ov-name">Shift Match</div>' in out["screen"] and "In it now" in out["screen"]


def test_the_link_to_the_event_screen_works():
    out = product(event_answer())
    assert '<span class="lk" data-go="#/event">See the event</span>' in top(out["screen"])


def test_a_passed_deadline_and_no_deadline_say_the_servers_words():
    passed = "The deadline passed 3 hours ago."
    assert passed in text(top(product(event_answer(clock={"line": passed, "passed": True}))["screen"]))
    none = event_answer(clock={"line": "No deadline is set.", "source": None})
    assert text(top(product(none)["screen"])).startswith("No deadline is set.")


def test_with_no_event_one_line_and_a_link_to_set_it():
    out = product(event_answer(event=None, clock={"line": "No deadline is set.", "source": None}))
    t = text(top(out["screen"]))
    assert "No deadline is set." in t and "No event is signed yet." in t
    assert '<span class="lk" data-go="#/event">Set the event</span>' in out["screen"]
    assert "See the event" not in out["screen"] and "points" not in t


def test_when_the_event_cannot_be_read_product_still_shows_everything():
    a = answers_after()
    a[EVENT_PATH] = {"$status": 500, "$body": {"ok": False}}
    out = run(a)
    assert "The event could not be read just now." in out["screen"]
    assert "See the event" not in out["screen"] and "points" not in text(top(out["screen"]))
    shown = out["screen"].replace(top(out["screen"]), "")
    assert "In it now" in shown and '<div class="ov-name">Shift Match</div>' in shown
    a[EVENT_PATH] = {"$fail": True}
    assert "The event could not be read just now." in run(a)["screen"]


def test_an_unanswered_event_path_counts_as_a_failed_read():
    assert "The event could not be read just now." in run(answers_after())["screen"]


# ---- no version yet: the event is still drawn, above "No changes yet" ----
def no_version(event_ans):
    return run({"/api/changes": {"changes": []}, "/api/event": event_ans, "/api/copies": answers_after()["/api/copies"]})


def test_with_an_event_and_no_version_the_event_shows_above_no_changes_yet():
    out = no_version(event_answer())
    html = out["screen"]
    t = text(html)
    assert t.startswith(LINE)
    assert "Functionality and completeness 25 points Texts, Reminders" in t and "Creativity 10 points nothing answers it" in t
    assert '<span class="lk" data-go="#/event">See the event</span>' in html
    assert t.index("See the event") < t.index("No changes yet") and "New change" in t
    assert out["errors"] == []


def test_with_no_event_and_no_version_it_says_so_above_no_changes_yet():
    out = no_version(event_answer(event=None, clock={"line": "No deadline is set.", "source": None}))
    t = text(out["screen"])
    assert t.startswith("No deadline is set.") and "No event is signed yet." in t and t.index("No event is signed yet.") < t.index("No changes yet")


def test_nothing_is_drawn_before_the_first_answer_with_no_version():
    out = run({"/api/changes": {"$fail": True}})
    assert "No changes yet" not in out["screen"] and "pr-ev" not in out["screen"]


# ---- the idea is named, so a copy with two ideas answers ----
def test_the_event_is_asked_for_the_idea_of_the_version_shown():
    a = answers_after()
    a["/api/event"] = {"$status": 422, "$body": {"ok": False, "reason": "name the idea"}}      # asked with no idea: refused
    a[EVENT_PATH] = event_answer()
    out = run(a)
    assert EVENT_PATH in out["fetched"] and "/api/event" not in out["fetched"]
    assert text(top(out["screen"])).startswith(LINE) and "The event could not be read just now." not in out["screen"]


def test_with_no_version_the_event_is_asked_with_no_idea():
    a = {"/api/changes": {"changes": []}, "/api/event": event_answer(), "/api/copies": answers_after()["/api/copies"]}
    assert "/api/event" in run(a)["fetched"]


# ---- a cut's time is shown as the page shows times ----
def test_a_cuts_time_is_local_not_raw_utc():
    cut = line("l3", "Documentation", 20, cut=[("c3", "Calendar view", "it was cut by maya at 2026-11-28T11:02:00Z (version version-maya-2 drops it)")])
    t = text(top(product(event_answer(lines=[cut]))["screen"]))
    assert "Calendar view does not count: it was cut by maya at 11:02 (version version-maya-2 drops it)" in t
    assert "2026-11-28T11:02:00Z" not in t
