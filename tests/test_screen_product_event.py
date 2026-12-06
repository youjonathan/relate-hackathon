"""The top of the Product screen: one quiet line with the time left, how many scoring lines are answered and the link to the
Event screen (docs/app-screens.md), run in node through tests/js/app_harness.cjs with made-up answers shaped like
GET /api/event (docs/event-check.md, "The route")."""

import re

from test_screen_product import answers_after, run, text

EVENT_PATH = "/api/event?idea=idea-maya-shiftapp"   # Product asks for the idea of the version it shows
SECONDS = 1175400   # 326.5 hours: 13 days and a bit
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
    return {"ok": True, "idea": "idea-maya-shiftapp", "event": event, "clock": clock or {"line": LINE, "source": "event", "passed": False, "seconds_left": SECONDS},
            "lines": lines if event else [], "items": [], "answers": None, "parts": [], "steps": []}


def product(event_ans):
    a = answers_after()
    a[EVENT_PATH] = event_ans
    return run(a)


def top(html):
    m = re.search(r'<div class="pr-ev[ "].*?(?=<div class="ov-top">)', html, re.S)
    assert m, "no event block"
    return m.group(0)


def test_with_an_event_one_quiet_line_with_days_left_and_lines_answered():
    out = product(event_answer())
    t = text(top(out["screen"]))
    assert t == "13 days left. 1 of 3 scoring lines answered. See the event."
    assert '<div class="pr-ev s12 t3">' in top(out["screen"])
    # the full detail stays on the Event screen: no deadline sentence, event name or scoring line here
    for gone in ("Deadline", "UTC", "Relate hackathon", "points", "nothing answers it", "does not count"):
        assert gone not in text(out["screen"].split('<div class="ov-top">')[0]), gone
    assert out["errors"] == []
    # Product's own content stays below, unchanged
    assert '<div class="ov-name">Shift Match</div>' in out["screen"] and "In it now" in out["screen"]
    assert "sign" not in t.lower()


def test_the_link_to_the_event_screen_works():
    out = product(event_answer())
    assert '<span class="lk" data-go="#/event">See the event.</span>' in top(out["screen"])


def test_the_time_left_is_said_in_days_hours_or_minutes_and_a_passed_deadline_says_so():
    def said(seconds):
        clock = {"line": "x", "source": "event", "passed": seconds < 0, "seconds_left": seconds}
        return text(top(product(event_answer(clock=clock))["screen"]))
    assert said(2 * 86400).startswith("2 days left.")
    assert said(47 * 3600).startswith("47 hours left.")
    assert said(3600).startswith("1 hour left.")
    assert said(600).startswith("10 minutes left.")
    assert said(-3600).startswith("The deadline has passed.")


def test_an_event_with_no_deadline_leaves_the_time_out_and_one_line_leaves_the_plural_off():
    none = event_answer(clock={"line": "No deadline is set.", "source": None})
    assert text(top(product(none)["screen"])) == "1 of 3 scoring lines answered. See the event."
    one = event_answer(lines=[line("l1", "Creativity", 10, answered=[("c1", "Texts")])])
    assert text(top(product(one)["screen"])) == "13 days left. 1 of 1 scoring line answered. See the event."
    assert text(top(product(event_answer(lines=[]))["screen"])) == "13 days left. See the event."


def test_with_no_event_one_small_grey_line_and_a_link_to_set_it():
    out = product(event_answer(event=None, clock={"line": "No deadline is set.", "source": None}))
    t = text(top(out["screen"]))
    assert t == "No event yet. Set the event"
    assert '<div class="pr-ev s12 t3">No event yet. ' in out["screen"]
    assert '<span class="lk" data-go="#/event">Set the event</span>' in out["screen"]
    assert "No deadline is set." not in out["screen"] and "See the event" not in out["screen"]


def test_when_the_event_cannot_be_read_product_still_shows_everything():
    a = answers_after()
    a[EVENT_PATH] = {"$status": 500, "$body": {"ok": False}}
    out = run(a)
    assert "The event could not be read just now." in out["screen"]
    assert "See the event" not in out["screen"]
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
    assert t.startswith("13 days left. 1 of 3 scoring lines answered. See the event.")
    assert '<span class="lk" data-go="#/event">See the event.</span>' in html
    assert t.index("See the event") < t.index("No changes yet") and "New change" in t
    assert out["errors"] == []


def test_with_no_event_and_no_version_it_says_so_above_no_changes_yet():
    out = no_version(event_answer(event=None, clock={"line": "No deadline is set.", "source": None}))
    t = text(out["screen"])
    assert t.startswith("No event yet. Set the event") and t.index("No event yet.") < t.index("No changes yet")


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
    assert text(top(out["screen"])).startswith("13 days left.") and "The event could not be read just now." not in out["screen"]


def test_with_no_version_the_event_is_asked_with_no_idea():
    a = {"/api/changes": {"changes": []}, "/api/event": event_answer(), "/api/copies": answers_after()["/api/copies"]}
    assert "/api/event" in run(a)["fetched"]
