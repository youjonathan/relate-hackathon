"""Review fixes of the chat feed (docs/talk.md): a laptop holding a hand-off of a cut part is offered again, the answer
to a tap on "Who takes <part>?" reflects the hand-off through a real `up` even while the live reader lags, reading You
moves "Since you last looked" on, and unread reaches zero past the 600 ids the state keeps.

Page servers run in this process on a port the system gives (never 8770); the model is the stand-in on 127.0.0.1."""

import time

import pytest

from gatekeeper import handout, talkacts, talkchat, talknext
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_talk_chat import by_id, feed, full, fullpage, helper, put_turn, reply, take  # noqa: F401
from test_talk_records import world  # noqa: F401
from test_talk_routes import Live, example, page, standin, with_agent  # noqa: F401

CAL = "choice-laptop-backgroundsaver"


# ---- finding 2: a cut part holds nobody back ------------------------------------------------------------------

def test_a_hand_off_of_a_cut_part_holds_its_laptop_back_no_longer():
    """Keyboard row was handed to emma's laptop and then cut from the plan; emma's helper has no claim, so it is free and
    is offered "Who takes Groundwork?"."""
    emma, matthew = helper("p", laptop="emma"), helper("t", laptop="matthew")
    held = {"choice-jonathan-keyboardrow": {"laptop": "emma", "by": "jonathan", "why": "w", "at": "2026-11-28T12:00:00Z", "brief": "", "handout": "h"}}
    live = {"groundwork", "other"}                                   # keyboard row is no longer in the version
    assert talkchat.unclaimed_laptops([emma, matthew], held, live) == set()
    assert [f["id"] for f in talkchat.free_helpers([emma, matthew], live, held)] == ["p", "t"]
    ev = {"event": {"id": "e"}, "parts": [{"id": "groundwork", "title": "Groundwork"}],
          "lines": [{"id": "l1", "points": 10, "answered_by": [{"id": "groundwork"}]}]}
    got = talkchat.take_part([emma], ev, held, ["v2"])
    assert got and got["part"]["id"] == "groundwork" and [f["id"] for f in got["free"]] == ["p"]
    # a part still in the plan holds it back as before
    assert talkchat.unclaimed_laptops([emma, matthew], held, {"choice-jonathan-keyboardrow", "groundwork"}) == {"emma"}


# ---- finding 7: the tap's answer shows the hand-off, with the real record against a real `up` -------------------

def test_the_answer_to_a_tap_and_the_next_read_show_the_hand_off_and_no_live_question(world, ups, standin, monkeypatch):  # noqa: F811
    """`handout.record` is real here, and the page server's reader follows `up` a moment late: the answer the tap returns
    is built from the hand-off just made, so the same question does not come back with live buttons (the test holds the new hand-off back from the reader for two
    seconds, which is what a lagging reader does)."""
    up = with_agent(world, ups)
    p = Live(world.laptop)
    try:
        def fake_take(helpers, event, held, versions, skip=None):
            if (held.get(CAL) or {}).get("laptop"):
                return None
            return {"part": {"id": CAL, "title": "Background saver"}, "n": 1, "m": 1, "p": 30, "total": 30, "sig": "s",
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
            assert said and said["text"] == "Handed Background saver to laptop helper on laptop's laptop. Reply with brief: and your own words."
            assert said["buttons"] and said["edit"]
    finally:
        p.stop()
        up.stop()


# ---- finding 4: reading You moves the news on, and what it covered stays ------------------------------------------------

def test_reading_you_moves_since_you_last_looked_on_and_keeps_the_lines_as_read_messages(fullpage):
    before = [m for m in talkacts.flat(feed(fullpage)["you"]["messages"]) if m["id"].startswith("news:")]
    assert before
    assert talknext.read_state(fullpage.copy, "jonathan")["looked_at"] == ""
    status, got = fullpage.post("/api/talk/chat/read", {"conversation": "you"})
    assert status == 200
    # the example's lines all show (no "and N more"): the read keeps them as they were, with their buttons, and they are not unread again
    assert not any(m["id"] == "news:more" for m in before) and got["you"]["unread"] == 0
    after = [m for m in talkacts.flat(feed(fullpage)["you"]["messages"]) if m["id"].startswith("news:")]
    assert [(m["id"], m["text"], m["buttons"]) for m in after] == [(m["id"], m["text"], m["buttons"]) for m in before]
    assert talknext.read_state(fullpage.copy, "jonathan")["looked_at"] >= max(m["at"] for m in before if m["at"])
    # "Later" is no longer offered: a news line has no button
    assert all(m["buttons"] == [] for m in after)
    assert reply(fullpage, after[0]["id"], "later")[0] == 404
    # reading Team does not look at the news
    fresh = talknext.read_state(fullpage.copy, "jonathan")
    fullpage.post("/api/talk/chat/read", {"conversation": "team"})
    assert talknext.read_state(fullpage.copy, "jonathan")["looked_at"] == fresh["looked_at"]


def test_a_news_line_that_arrives_while_you_is_open_stays_after_the_read_and_is_not_lost_unseen(fullpage, monkeypatch):
    lines = [{"id": "event-a", "kind": "k", "item": "i", "line": "First thing happened.", "at": "2026-11-28T11:00:00Z", "check": ""}]
    real = talknext.news

    def news(data, person, looked_at, project=None, skip=None):
        found = real(data, person, looked_at, project, skip)
        mine = [l for l in lines if l["at"] >= (looked_at or "") and l["id"] not in (skip or ())]
        return {"lines": mine, "total": len(mine), "again": {}}
    monkeypatch.setattr(talknext, "news", news)
    assert [m["text"] for m in talkacts.flat(feed(fullpage)["you"]["messages"]) if m["id"].startswith("news:")] == ["First thing happened."]
    assert fullpage.post("/api/talk/chat/read", {"conversation": "you"})[0] == 200
    # a new line arrives while You is open; it shows once, new, and the earlier one has not gone
    lines.append({"id": "event-b", "kind": "k", "item": "i", "line": "Second thing happened.", "at": "2026-11-28T11:05:00Z", "check": ""})
    got = feed(fullpage)["you"]
    assert [m["text"] for m in talkacts.flat(got["messages"]) if m["id"].startswith("news:")] == ["First thing happened.", "Second thing happened."]
    assert got["unread"] == 1
    # a line that reached the server between the last poll and the read is neither kept nor counted read: it shows, new, on the next poll
    lines.append({"id": "event-c", "kind": "k", "item": "i", "line": "Third thing happened.", "at": "2026-11-28T11:09:00Z", "check": ""})
    assert fullpage.post("/api/talk/chat/read", {"conversation": "you", "news": ["news:event-a", "news:event-b"]})[0] == 200
    got = feed(fullpage)["you"]
    assert [m["text"] for m in talkacts.flat(got["messages"]) if m["id"].startswith("news:")] == [
        "First thing happened.", "Second thing happened.", "Third thing happened."]
    assert got["unread"] == 1 and [m["text"] for m in talkacts.flat(got["messages"]) if m["id"] == "news:event-c" and m["id"] not in {k["id"] for k in talkchat.read_state(fullpage.copy, "jonathan")["news"]}]


# ---- finding 9: unread reaches zero past the ids the state keeps -----------------------------------------------------

def test_unread_reaches_zero_after_reading_when_more_messages_than_the_state_keeps(page):  # noqa: F811
    for i in range(400):
        # shared turns: a turn kept to this laptop (`shared` false) shows its answer in You and Team holds only a ":routed" line, never unread
        put_turn(page.copy, id=f"talkturn-jonathan-{i:016x}", at=f"2026-11-28T11:{i // 60:02d}:{i % 60:02d}Z", by="jonathan", shared=True)
    f = feed(page)
    assert len(f["team"]["messages"]) > talkchat.READ_KEPT and f["team"]["unread"] >= 400
    status, got = page.post("/api/talk/chat/read", {"conversation": "team"})
    assert status == 200 and got["team"]["unread"] == 0
    assert feed(page)["team"]["unread"] == 0
    put_turn(page.copy, id="talkturn-jonathan-ffffffffffffffff", at="2026-11-28T23:00:00Z", by="jonathan", shared=True)
    assert feed(page)["team"]["unread"] == 1                          # what comes after is unread again


# ---- a part handed twice: the hand-off message goes after the last tap that named the part --------------------------

def test_a_part_handed_a_second_time_shows_its_hand_off_after_the_second_tap():
    state = talkchat.empty_state()
    q = lambda name: {"id": "take:choice-jonathan-keyboardrow:q", "text": name + " is free. Who takes Keyboard row?", "note": "", "to": ""}
    state["replies"] = [
        {"id": "talkturn-laptop-1", "conv": "team", "at": "2026-11-28T11:00:00Z", "text": "emma-claude", "before": [q("emma-claude")], "after": ["handed:choice-jonathan-keyboardrow"]},
        {"id": "talkturn-laptop-2", "conv": "team", "at": "2026-11-28T12:00:00Z", "text": "matthew-codex-1", "before": [q("matthew-codex-1")], "after": ["handed:choice-jonathan-keyboardrow"]},
    ]
    turns = [{"id": "talkturn-laptop-0", "at": "2026-11-28T11:30:00Z", "by": "jonathan", "asked": "take Keyboard row back from emma", "kind": "asked",
              "for": [], "status": "ready", "answered": True, "sentences": [{"text": "Keyboard row was taken back.", "rests": []}], "rests_on": []}]
    handed = [{"part": "choice-jonathan-keyboardrow", "title": "Keyboard row", "laptop": "matthew", "helper": "matthew-codex-1", "at": "2026-11-28T12:00:00Z",
               "by": "jonathan", "brief": "Please build Keyboard row.", "handout": "handout-laptop-2"}]
    inp = talkchat.Inputs(person="jonathan", turns=turns, state=state, found=None, news=None, take=None, handed=handed, people=["jonathan"],
                          decided={"count": 0})
    team = talkchat.build(inp)["team"]["messages"]
    assert team[-1]["kind"] == "acts" and team[-1]["summary"] == "Handed out 1 part"
    texts = [m["text"] for m in talkacts.flat(team)]            # the hand-off is an action inside the group
    assert texts[-2:] == ["matthew-codex-1", "Handed Keyboard row to matthew-codex-1 on matthew's laptop. Reply with brief: and your own words."], texts
    assert sum(t.startswith("Handed Keyboard row to matthew-codex-1 on matthew's laptop.") for t in texts) == 1   # said once (with the words that change its brief after it)
    assert texts[:2] == ["emma-claude is free. Who takes Keyboard row?", "emma-claude"]


@pytest.fixture(autouse=True)
def _the_who_takes_question_as_it_was(orchestrator_decides_off):
    """These tests check Talk's question "Who takes <part>?" and its buttons, which the switch `orchestrator_decides` (on in the
    shipped file) takes away: each starts with it off. `tests/test_handout_auto.py` and `tests/test_talk_run.py` hold the on case."""
