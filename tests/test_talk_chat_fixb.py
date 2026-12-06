"""Review fixes of the chat feed (docs/talk.md): a laptop holding a hand-off of a cut part is offered again, the answer
to a tap on "Who takes <part>?" reflects the hand-off through a real `up` even while the live reader lags, reading You
moves "Since you last looked" on, and unread reaches zero past the 600 ids the state keeps.

Page servers run in this process on ports from 8790 up, never 8770; the model is the stand-in on 127.0.0.1."""

import time

import pytest

from gatekeeper import handout, talkchat, talknext
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_talk_chat import by_id, feed, full, fullpage, helper, put_turn, reply, take  # noqa: F401
from test_talk_records import world  # noqa: F401
from test_talk_routes import Live, example, page, standin, with_agent  # noqa: F401

CAL = "choice-laptop-calendar"


# ---- finding 2: a cut part holds nobody back ------------------------------------------------------------------

def test_a_hand_off_of_a_cut_part_holds_its_laptop_back_no_longer():
    """Texts was handed to priya's laptop and then cut from the plan; priya's helper has no claim, so it is free and
    is offered "Who takes Groundwork?"."""
    priya, theo = helper("p", laptop="priya"), helper("t", laptop="theo")
    held = {"texts": {"laptop": "priya", "by": "maya", "why": "w", "at": "2026-11-28T12:00:00Z", "brief": "", "handout": "h"}}
    live = {"groundwork", "other"}                                   # texts is no longer in the version
    assert talkchat.unclaimed_laptops([priya, theo], held, live) == set()
    assert [f["id"] for f in talkchat.free_helpers([priya, theo], live, held)] == ["p", "t"]
    ev = {"event": {"id": "e"}, "parts": [{"id": "groundwork", "title": "Groundwork"}],
          "lines": [{"id": "l1", "points": 10, "answered_by": [{"id": "groundwork"}]}]}
    got = talkchat.take_part([priya], ev, held, ["v2"])
    assert got and got["part"]["id"] == "groundwork" and [f["id"] for f in got["free"]] == ["p"]
    # a part still in the plan holds it back as before
    assert talkchat.unclaimed_laptops([priya, theo], held, {"texts", "groundwork"}) == {"priya"}


# ---- finding 7: the tap's answer shows the hand-off, with the real record against a real `up` -------------------

def test_the_answer_to_a_tap_and_the_next_read_show_the_hand_off_and_no_live_question(world, ups, standin, monkeypatch):  # noqa: F811
    """`handout.record` is real here, and the page server's reader follows `up` a moment late: the answer the tap returns
    is built from the hand-off just made, so the same question does not come back with live buttons (the test holds the new hand-off back from the reader for two
    seconds, which is what a lagging reader does)."""
    up = with_agent(world, ups)
    p = Live(world.laptop)
    try:
        def fake_take(helpers, event, held, versions):
            if (held.get(CAL) or {}).get("laptop"):
                return None
            return {"part": {"id": CAL, "title": "Calendar view"}, "n": 1, "m": 1, "p": 30, "total": 30, "sig": "s",
                    "free": [{"id": "agent-laptop-helper", "name": "laptop helper", "laptop": "laptop", "cut": False}]}
        monkeypatch.setattr(talkchat, "take_part", fake_take)
        real_record, real_current, lag = handout.record, handout.current, {}   # the real record; the reader lags a moment

        def record(*a, **k):
            hid = real_record(*a, **k)
            lag[hid] = time.monotonic()
            return hid

        def current(data):
            return {part: h for part, h in real_current(data).items() if time.monotonic() - lag.get(h["handout"], -9) > 2}
        monkeypatch.setattr(handout, "record", record)
        monkeypatch.setattr(handout, "current", current)
        q = by_id(feed(p), "team", f"take:{CAL}:q")
        assert q is not None and q["buttons"][0]["id"] == "helper:agent-laptop-helper"
        status, body = reply(p, q["id"], "helper:agent-laptop-helper")
        assert status == 200, body
        for answer in (body, feed(p)):
            ids = [m["id"] for m in answer["team"]["messages"]]
            assert f"take:{CAL}:q" not in ids, ids
            said = by_id(answer, "team", f"handed:{CAL}")
            assert said and said["text"] == "Handed Calendar view to laptop's laptop, where laptop helper is free."
            assert said["buttons"] and said["edit"]
    finally:
        p.stop()
        up.stop()


# ---- finding 4: reading You moves the news on ------------------------------------------------------------------------

def test_reading_you_moves_since_you_last_looked_on_so_the_same_news_is_not_new_again(fullpage):
    before = [m for m in feed(fullpage)["you"]["messages"] if m["id"].startswith("news:")]
    assert before
    assert talknext.read_state(fullpage.copy, "maya")["looked_at"] == ""
    status, got = fullpage.post("/api/talk/chat/read", {"conversation": "you"})
    assert status == 200 and got["you"]["unread"] == 0
    assert talknext.read_state(fullpage.copy, "maya")["looked_at"] >= max(m["at"] for m in before if m["at"])
    assert [m["id"] for m in feed(fullpage)["you"]["messages"] if m["id"].startswith("news:")] == []
    # reading Team does not look at the news
    fresh = talknext.read_state(fullpage.copy, "maya")
    fullpage.post("/api/talk/chat/read", {"conversation": "team"})
    assert talknext.read_state(fullpage.copy, "maya")["looked_at"] == fresh["looked_at"]


# ---- finding 9: unread reaches zero past the ids the state keeps -----------------------------------------------------

def test_unread_reaches_zero_after_reading_when_more_messages_than_the_state_keeps(page):  # noqa: F811
    for i in range(400):
        put_turn(page.copy, id=f"talkturn-maya-{i:016x}", at=f"2026-11-28T11:{i // 60:02d}:{i % 60:02d}Z", by="maya")
    f = feed(page)
    assert len(f["team"]["messages"]) > talkchat.READ_KEPT and f["team"]["unread"] >= 400
    status, got = page.post("/api/talk/chat/read", {"conversation": "team"})
    assert status == 200 and got["team"]["unread"] == 0
    assert feed(page)["team"]["unread"] == 0
    put_turn(page.copy, id="talkturn-maya-ffffffffffffffff", at="2026-11-28T23:00:00Z", by="maya")
    assert feed(page)["team"]["unread"] == 1                          # what comes after is unread again
