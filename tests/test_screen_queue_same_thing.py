"""The "Is this the same thing?" card on the queue's panel (src/gatekeeper/app/queue.js): its title, its reason and its two
buttons, where each goes, with the `queue` and `built` switches on. Run in node through tests/js/app_harness.cjs."""

import json

from test_screen_queue import ROW, go, posted, queue
from test_screen_scorecard import text

CARD = {"id": "same-thing:0123456789abcdef", "kind": "same-thing",
        "title": 'Is this the same thing? Priya\'s helper added "sqlalchemy" and created "src/db.py" for Reminders, and '
                 'Theo\'s helper added "peewee" for Shift tables. Both are about the database.',
        "why": "Whether two helpers' work is the same thing is the team's call", "at": "2026-12-06T10:00:00Z",
        "opens": "#/new", "parts": ["c1", "c2"], "helper_waiting": False}
SWITCHES = {"queue": True, "built": True}


def run(items=(CARD,), steps=(ROW,), **kw):
    q = queue(items=items)
    return go(q, steps=list(steps), extra={"/api/switches": SWITCHES, "/api/queue/seen": {"$status": 200, "$body": q}, **kw})


def test_the_panel_shows_the_card_with_its_reason_and_its_two_buttons():
    qp = run()["steps"][0]["els"]["qp"]
    assert qp.count('class="qi"') == 1
    t = text(qp)
    assert CARD["title"] in t and CARD["why"] in t
    assert 'data-go="#/new"' in qp and ">Same thing: make a change<" in qp and ">Not the same<" in qp
    assert "Open in New change" not in t and "Leave it" not in t and "sign" not in t.lower()


def test_same_thing_make_a_change_posts_opened_then_goes_to_new_change_and_closes_the_panel():
    out = run(steps=[ROW, {"click": {"attrs": {"data-q": "go", "data-go": "#/new", "data-id": CARD["id"]}}}])
    assert {"opened": CARD["id"]} in posted(out)
    assert out["steps"][-1]["hash"] == "#/new" and out["steps"][-1]["els"]["qp"] == ""
    assert 'data-id="%s"' % CARD["id"] in out["steps"][0]["els"]["qp"]


def test_not_the_same_posts_the_dismiss_and_the_card_goes():
    after = queue(items=[], counts={"asked": 1, "answered": 0, "dismissed": 1})
    out = run(steps=[ROW, {"click": {"attrs": {"data-q": "leave", "data-id": CARD["id"]}}}],
              **{"/api/queue/seen": {"$status": 200, "$body": after}})
    assert {"dismiss": CARD["id"]} in posted(out)
    qp = out["steps"][-1]["els"]["qp"]
    assert CARD["title"] not in text(qp) and "1 left alone" in text(qp)
