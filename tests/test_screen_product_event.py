"""The event on the Product screen (docs/app-screens.md): with a version shown, one block at the top of the right column (the event's
name, the server's deadline line, how many scoring lines are answered and the link to the Event screen); with no version, one quiet
line above "No changes yet". Run in node through tests/js/app_harness.cjs with made-up answers shaped like
GET /api/event (docs/event-check.md, "The route")."""

import re

from test_screen_product import answers_after, run, text

EVENT_PATH = "/api/event?idea=idea-jonathan-clipboardapp"   # Product asks for the idea of the version it shows
SECONDS = 1175400   # 326.5 hours: 13 days and a bit
LINE = "Deadline Dec 11, 2026 @ 6:00pm PST (2026-12-12T02:00:00Z): 326.5 hours left."
EVENT = {"id": "event-1", "name": "Relate hackathon", "deadline": "2026-12-12T02:00:00Z", "deadline_words": "Dec 11", "at": "2026-12-01T10:00:00Z",
         "signed_by": "jonathan", "sources": []}


def line(lid, name, points, answered=(), cut=()):
    return {"id": lid, "name": name, "points": points, "words": name, "source": "s",
            "answered_by": [{"id": i, "title": t} for i, t in answered],
            "not_counting": [{"id": i, "title": t, "why": w} for i, t, w in cut]}


LINES = [line("l1", "Functionality and completeness", 25, answered=[("c1", "Keyboard row"), ("c2", "Laptop link")]),
         line("l2", "Creativity", 10),
         line("l3", "Documentation", 20, cut=[("c3", "Background saver", "Matthew dropped it in v2")])]


def event_answer(event=EVENT, lines=LINES, clock=None):
    return {"ok": True, "idea": "idea-jonathan-clipboardapp", "event": event, "clock": clock or {"line": LINE, "source": "event", "passed": False, "seconds_left": SECONDS},
            "lines": lines if event else [], "items": [], "answers": None, "parts": [], "steps": []}


def product(event_ans):
    a = answers_after()
    a[EVENT_PATH] = event_ans
    return run(a)


def top(html):
    """The quiet line above "No changes yet" (no version shown)."""
    m = re.search(r'<div class="pr-ev[ "].*?(?=<div class="ov-top">)', html, re.S)
    assert m, "no event block"
    return m.group(0)


def block(html):
    """The event block at the top of the right column."""
    m = re.search(r'<aside class="ovp pr-side">(<div class="pr-ev pr-evb">.*?</div>)(?=<div class="hd")', html, re.S)
    assert m, "no event block in the right column"
    return m.group(1)


DEADLINE_LINE = "Deadline Dec 11, 2026 @ 6:00pm PST: 326.5 hours left."   # the server's line, its UTC text left off


def test_with_an_event_one_block_at_the_top_of_the_right_column():
    out = product(event_answer())
    t = text(block(out["screen"]))
    assert t == "Relate hackathon " + DEADLINE_LINE + " 1 of 3 scoring lines answered. See the event"
    assert '<div class="pr-evt">Relate hackathon</div><div class="pr-evd">' + DEADLINE_LINE + '</div>' in block(out["screen"])
    # the scoring lines themselves stay on the Event screen, and nothing of the event is above the statement
    left = out["screen"].split("<aside")[0]
    for gone in ("Deadline", "UTC", "Relate hackathon", "points", "nothing answers it", "does not count", "pr-ev"):
        assert gone not in left, gone
    assert "points" not in out["screen"] and "does not count" not in out["screen"]
    assert out["errors"] == []
    assert '<div class="ov-name">Clipboard</div>' in out["screen"] and "In it now" in out["screen"]
    assert "sign" not in t.lower()


def test_no_line_answered_says_nothing_answers_them_yet():
    nothing = event_answer(lines=[line("l1", "Creativity", 10), line("l2", "Usefulness", 20)])
    assert "2 scoring lines, nothing answers them yet. See the event" in text(block(product(nothing)["screen"]))
    one = event_answer(lines=[line("l1", "Creativity", 10)])
    assert "1 scoring line, nothing answers it yet." in text(block(product(one)["screen"]))


def test_the_link_to_the_event_screen_works():
    out = product(event_answer())
    assert '<span class="lk" data-go="#/event">See the event</span>' in block(out["screen"])


def test_with_no_deadline_line_the_time_left_is_said_in_days_hours_or_minutes_and_a_passed_deadline_says_so():
    def said(seconds):
        clock = {"line": "", "source": "event", "passed": seconds < 0, "seconds_left": seconds}
        return text(block(product(event_answer(clock=clock))["screen"]))
    assert said(2 * 86400).startswith("Relate hackathon 2 days left.")
    assert said(47 * 3600).startswith("Relate hackathon 47 hours left.")
    assert said(3600).startswith("Relate hackathon 1 hour left.")
    assert said(600).startswith("Relate hackathon 10 minutes left.")
    assert said(-3600).startswith("Relate hackathon The deadline has passed.")


def test_an_event_with_no_deadline_says_so_in_the_servers_words_and_one_line_leaves_the_plural_off():
    none = event_answer(clock={"line": "No deadline is set.", "source": None})
    assert text(block(product(none)["screen"])) == "Relate hackathon No deadline is set. 1 of 3 scoring lines answered. See the event"
    one = event_answer(lines=[line("l1", "Creativity", 10, answered=[("c1", "Keyboard row")])])
    assert text(block(product(one)["screen"])) == "Relate hackathon " + DEADLINE_LINE + " 1 of 1 scoring line answered. See the event"
    assert text(block(product(event_answer(lines=[]))["screen"])) == "Relate hackathon " + DEADLINE_LINE + " See the event"


def test_with_no_event_one_small_grey_block_and_a_link_to_set_it():
    out = product(event_answer(event=None, clock={"line": "No deadline is set.", "source": None}))
    t = text(block(out["screen"]))
    assert t == "No event yet. Set the event"
    assert '<div class="pr-ev pr-evb"><div class="s12 t3">No event yet. ' in out["screen"]
    assert '<span class="lk" data-go="#/event">Set the event</span>' in out["screen"]
    assert "No deadline is set." not in out["screen"] and "See the event" not in out["screen"]


def test_when_the_event_cannot_be_read_product_still_shows_everything():
    a = answers_after()
    a[EVENT_PATH] = {"$status": 500, "$body": {"ok": False}}
    out = run(a)
    assert "The event could not be read just now." in out["screen"]
    assert "See the event" not in out["screen"]
    shown = out["screen"].replace(block(out["screen"]), "")
    assert "In it now" in shown and '<div class="ov-name">Clipboard</div>' in shown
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
    assert t.index("See the event") < t.index("No changes yet") and "Write a change yourself" in t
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
    assert text(block(out["screen"])).startswith("Relate hackathon Deadline") and "The event could not be read just now." not in out["screen"]


def test_with_no_version_the_event_is_asked_with_no_idea():
    a = {"/api/changes": {"changes": []}, "/api/event": event_answer(), "/api/copies": answers_after()["/api/copies"]}
    assert "/api/event" in run(a)["fetched"]
