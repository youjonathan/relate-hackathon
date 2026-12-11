"""The talk box as a chat (src/gatekeeper/talkchat.py and talkchatwrites.py): the feed for the saved example's people,
each button's reply doing its action, the unread counts and the read route, the item "Who takes <part>?", and the
switch off.

Page servers run in this process on a port the system gives (never 8770); the model is the stand-in on 127.0.0.1."""

import json
import re
import shutil
from pathlib import Path

import pytest

from gatekeeper import handout, pageserver, questiondraft, talkacts, talkchat, talkrecords
from gatekeeper.sync import sync
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, JONATHAN, first
from test_hooks import sign
from test_talk_facts import played_until
from test_talk_records import turns_of, world  # noqa: F401  (the team copies whose helpers may record talk turns)
from test_talk_routes import (FAKE_KEY, HAND, MATCH, TELL, WORDS, AGENT, Live, example, page, standin,  # noqa: F401
                              with_agent)

TURN = "talkturn-jonathan-0123456789abcdef"


@pytest.fixture(scope="module")
def full(tmp_path_factory):
    """The saved example played whole: Keyboard row and Groundwork have no builder; emma-claude and matthew-codex-1 are free."""
    return played_until(tmp_path_factory.mktemp("full"), None)


SHELF_TURNS = {i for f in (Path(__file__).resolve().parents[1] / "demo" / "sessions" / "example" / "records").glob("*.jsonl")
               for i in re.findall(r'"(talkturn-[a-z]+-[0-9a-f]{16})"', f.read_text(encoding="utf-8"))}   # the shelf's Talk turns in the example


@pytest.fixture
def fullpage(full, standin, monkeypatch):  # noqa: F811
    """A page server on the whole example, as it was before the shelf: the shelf's own Talk turns and its research rows are
    left out of what Talk reads (they are tested in tests/test_screen_talk_research.py and tests/test_talk_research_server.py),
    so the messages these tests count are the item, the news and the taps."""
    real = talkrecords.read_turns
    monkeypatch.setattr(talkrecords, "read_turns", lambda *a, **k: (lambda r: ([t for t in r[0] if t["id"] not in SHELF_TURNS], r[1]))(real(*a, **k)))
    monkeypatch.setattr(talkrecords, "read_research", lambda data: {"reports": [], "runs": []})
    p = Live(full)
    yield p
    p.stop()
    for name in ("talk", "suggestions"):
        shutil.rmtree(full / name, ignore_errors=True)


def feed(p):
    status, got = p.get("/api/talk/chat")
    assert status == 200, got
    return got


def by_id(f, conv, suffix):
    return next((m for m in talkacts.flat(f[conv]["messages"]) if m["id"].endswith(suffix)), None)   # an action may sit inside a group


def reply(p, message, button, text=None):
    body = {"message": message, "button": button}
    if text is not None:
        body["text"] = text
    return p.post("/api/talk/reply", body)


def put_turn(root, **fields):
    """A turn of this laptop, saved as `POST /api/talk` saves one (the model was not asked)."""
    rec = {"id": TURN, "at": "2026-11-28T11:06:00Z", "by": "jonathan", "asked": "Hand Laptop link to laptop", "status": "ready",
           "reason": "", "answered": True, "sentences": [{"text": "It would go.", "rests": [0]}],
           "rests_on": [{"kind": "Choice", "item": "choice-jonathan-laptoplink", "line": "Part Laptop link is in the plan.", "read": "GET /api/changes"}],
           "drafted": "", "draft": None, "version": "version-jonathan-2", "shared": False, "shared_reason": "", **fields}
    (Path(root) / "talk").mkdir(exist_ok=True)
    (Path(root) / "talk" / f"{rec['id']}.json").write_text(json.dumps(rec), encoding="utf-8")
    return rec


# ---- the feed for the saved example's people ------------------------------------------------------------

def test_the_feed_for_the_example_has_the_item_in_team_and_the_news_in_you(fullpage):
    f = feed(fullpage)
    assert f["person"] == "jonathan" and f["can_ask"] is True and f["cannot_ask"] == ""
    assert f["team"]["who"] == "Jonathan sees this" and f["you"]["who"] == "Only you see this"
    happened, q = f["team"]["messages"]
    assert happened["text"] == "Keyboard row answers 3 of the 5 scoring lines (55 of the 100 points), and no one is building it."
    assert q["text"] == "emma-claude and matthew-codex-1 are free, since their parts were dropped. Who takes Keyboard row? Reply with emma-claude, matthew-codex-1, or not yet."
    assert [(b["id"], b["label"], b["kind"]) for b in q["buttons"]] == [
        ("helper:agent-emma-claude1", "emma-claude", "reply"), ("helper:agent-matthew-codex1", "matthew-codex-1", "reply"),
        ("notyet", "Not yet", "reply")]
    assert q["edit"] is None and q["note"] == "1 more thing waits after this one."   # no brief box before the tap
    assert all(m["from"] == "agent" and m["to"] == "" for m in f["team"]["messages"])
    assert "would pick" not in json.dumps(f) and "pick" not in q["text"].lower()   # the agent names no pick
    news = talkacts.flat(f["you"]["messages"])
    assert [m["from"] for m in news] == ["agent"] * len(news) and news[0]["id"].startswith("news:")
    assert not any(m["buttons"] for m in news if m["id"].startswith("news:"))   # a news line carries no button, "Open the demo" or "Later"
    linked = [m for m in news if m.get("link")]
    assert linked and all(m["link"]["label"] == "Open the demo" and m["link"]["href"] == "#/demo" for m in linked) and len(linked) == 2   # one demo link for each of the example's two demo versions, where it first shows
    assert f["decided"] == {"count": 4, "line": "Agents decided 4 things without a person.", "link": "#/product"}
    assert not any("T11:" in m["text"] + m["note"] for m in news)   # the times in the words read as this laptop's own


def test_an_answer_is_one_message_for_each_sentence_with_its_lines_and_the_notes_the_screen_shows(page, standin):  # noqa: F811
    turn = page.ask("Who has not heard the change?")
    f = feed(page)
    mine = [m for m in f["you"]["messages"] if m["id"].startswith(turn["id"])]
    assert [(m["from"], m["text"]) for m in mine] == [("me", "Who has not heard the change?"),
                                                      ("agent", "matthew-codex-1 has not heard the change yet.")]
    sentence = mine[1]
    assert sentence["id"] == f"{turn['id']}:s0" and sentence["status"] == "ready" and sentence["to"] == ""
    (line,) = sentence["rests_on"]
    assert line["href"] == "#/helpers/agent-matthew-codex1" and "has not heard version 2" in line["label"]
    assert sentence["note"].startswith("Kept on this laptop only")   # the example's copy has no running gatekeeper
    assert all(m["id"] not in {x["id"] for x in f["team"]["messages"]} for m in mine)
    # a question the plan cannot answer
    nothing = page.ask("What will the weather be on Sunday?")
    texts = [m["text"] for m in feed(page)["you"]["messages"] if m["id"].startswith(nothing["id"])]
    assert texts == ["What will the weather be on Sunday?", "The plan does not say."]


def test_a_question_asked_to_everyone_is_in_team_and_a_turn_for_another_person_alone_is_in_neither(page):
    status, body = page.post("/api/talk", {"asked": "Who has not heard the change?", "everyone": True})
    assert status == 202
    page.done(body["id"])
    f = feed(page)
    assert [m["text"] for m in f["team"]["messages"] if m["id"].startswith(body["id"])][0] == "Who has not heard the change?"
    # the stand-in turn is kept to this laptop (`shared` false while ready), so its answer is read in You and Team holds
    # the question and the one ":routed" line in its place
    assert [m["id"] for m in f["team"]["messages"] if m["id"].startswith(body["id"])] == [body["id"] + ":asked", body["id"] + ":routed"]
    assert any(m["id"].startswith(body["id"] + ":s") for m in f["you"]["messages"])
    put_turn(page.copy, id="talkturn-jonathan-aaaaaaaaaaaaaaaa", **{"for": ["emma"]})
    put_turn(page.copy, id="talkturn-jonathan-bbbbbbbbbbbbbbbb", **{"for": ["emma", "matthew"]})
    f = feed(page)
    assert not any("aaaaaaaa" in m["id"] for c in ("team", "you") for m in f[c]["messages"])
    both = [m for m in f["team"]["messages"] if "bbbbbbbb" in m["id"]]
    assert both and all(m["to"] == "To Emma and Matthew" for m in both)


def test_a_waiting_and_a_failed_answer_are_messages_with_their_status(page):
    put_turn(page.copy, id="talkturn-jonathan-cccccccccccccccc", status="failed", reason="All-Nighter could not answer. Try again in a minute.",
             answered=False, sentences=[], rests_on=[], **{"for": ["jonathan"]})
    m = by_id(feed(page), "you", "cccccccccccccccc:fail")
    assert m["status"] == "failed" and m["text"] == "All-Nighter could not answer. Try again in a minute."


# ---- the offers, the draft and the team's call ----------------------------------------------------------------

def test_an_offer_a_draft_and_the_teams_call_become_messages_with_the_buttons_the_screen_has(page):
    put_turn(page.copy, **{"for": ["jonathan"]},
             drafted="Drop Background saver.", draft={"id": "suggestion-1", "status": "ready", "first": False},
             offer={"part": "choice-jonathan-laptoplink", "laptop": "jonathan", "line": "Hand “Laptop link” to jonathan's laptop.", "brief": "Build it."},
             message_offer={"agent": "agent-matthew-codex1", "name": "matthew-codex-1", "words": "Check the text"},
             team_call={"class": "taste", "label": "look and feel",
                        "ask": {"title": "Which colour?", "options": ["Blue", "Green"], "under": "", "idea": "idea-jonathan-clipboardapp"}},
             decided={"chose": "Use blue", "why": "It is calmer", "line": "x"}, decided_problem="",
             changed=[], offers_held_back=False)
    f = feed(page)
    got = {m["id"].split(":", 1)[1]: m for m in talkacts.flat(f["you"]["messages"]) if m["id"].startswith(TURN)}
    draft = got["draft"]
    assert draft["text"] == "Drafted change: Drop Background saver." and draft["note"] == "Nothing changes until someone confirms it."
    assert draft["buttons"] == [] and draft["change"] == "suggested/suggestion-1"   # the change block, not an "open" button
    hand = got["handout"]
    assert hand["buttons"] == [{"id": "hand", "label": "Hand it over", "kind": "reply"}]
    assert hand["edit"] == {"label": "Brief for the helper", "text": "Build it.", "max": 2000}
    assert [b["label"] for b in got["message"]["buttons"]] == ["Send to matthew-codex-1"] and got["message"]["edit"]["text"] == "Check the text"
    ask = got["ask"]
    assert ask["text"] == "Which colour?" and ask["buttons"] == [{"id": "ask", "label": "Ask the team", "kind": "reply"}]
    assert ask["note"].startswith("The team’s call: look and feel.")
    assert got["decided"]["text"] == "Decided by All-Nighter: Use blue." and got["decided"]["note"] == "Why: It is calmer Anyone on the team can overturn it."


def test_the_notes_for_a_changed_line_and_a_held_back_answer_are_the_screens_own_words():
    t = {"id": TURN, "at": "t", "by": "jonathan", "asked": "q", "status": "ready", "answered": True, "for": ["jonathan"], "offers_held_back": True,
         "sentences": [{"text": "It would go.", "rests": []}], "rests_on": [], "shared": True, "mine": True,
         "changed": [{"was": "Part Laptop link is in the plan.", "now": "Part Laptop link is gone."}, {"was": "Old line.", "now": None}]}
    got = talkchat.turn_messages(t, "jonathan")
    assert [m["id"] for m in got] == [f"{TURN}:asked", f"{TURN}:s0"]      # a held-back answer offers nothing
    assert got[1]["note"] == ("Out of date: this rested on “Part Laptop link is in the plan.”, which now reads “Part Laptop link is gone.”. "
                              "Out of date: this rested on “Old line.”, which is no longer in the plan. This answer looked back through old chat, "
                              "so it offers nothing to an agent. Type what you want sent in your own words.")


def test_hand_it_over_sends_the_edited_brief_through_the_hand_off_and_keeps_every_guard(page, monkeypatch):
    put_turn(page.copy, **{"for": ["jonathan"]},
             offer={"part": "choice-jonathan-laptoplink", "laptop": "jonathan", "line": "Hand “Laptop link” to jonathan's laptop.", "brief": "Build it."})
    status, body = reply(page, f"{TURN}:handout", "hand", "My own brief.")
    assert status == 503 and "All-Nighter is not running" in body["reason"]   # today's guard: no `up`, nothing recorded
    assert by_id(feed(page), "you", f"{TURN}:handout")["buttons"]            # the offer stays open
    seen = []
    monkeypatch.setattr("gatekeeper.talkwrites.handout.record", lambda *a, **k: seen.append((a[1:3], k)) or "handout-jonathan-0123456789abcdef")
    status, body = reply(page, f"{TURN}:handout", "hand", "My own brief.")
    assert status == 200, body
    assert seen == [(("choice-jonathan-laptoplink", "jonathan"), {"by": "jonathan", "replaces": None, "brief": "My own brief."})]
    gone = by_id(body["you"] and body, "you", f"{TURN}:handout")
    assert gone["buttons"] == [] and gone["text"].startswith("Handed over.")
    mine = [m for m in body["you"]["messages"] if m["from"] == "me"]
    assert [m["text"] for m in mine][-1] == "Hand it over"   # the tap is the person's own message
    assert reply(page, f"{TURN}:handout", "hand")[0] == 404      # used once: no button any more


def test_send_to_the_agent_sends_the_words_as_the_person_left_them(page, monkeypatch):
    put_turn(page.copy, **{"for": ["jonathan"]}, message_offer={"agent": "agent-matthew-codex1", "name": "matthew-codex-1", "words": "Check"})
    sent = []
    monkeypatch.setattr("gatekeeper.talkwrites.talkrecords.record_message",
                        lambda root, agent, words, by, turn: sent.append((agent, words, by, turn)) or "message-jonathan-0123456789abcdef")
    status, body = reply(page, f"{TURN}:message", "send", "  Check it twice  ")
    assert status == 200, body
    assert sent == [("agent-matthew-codex1", "Check it twice", "jonathan", TURN)]
    assert by_id(body, "you", f"{TURN}:message")["text"] == "Sent to matthew-codex-1. Check it twice"
    assert reply(page, f"{TURN}:message", "send", "again")[0] == 404   # sent once: no button any more


def test_ask_the_team_drafts_the_open_question_and_opens_it_in_new_change(page, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,questions")
    put_turn(page.copy, **{"for": ["jonathan"]},
             team_call={"class": "taste", "label": "look and feel",
                        "ask": {"title": "Which colour?", "options": ["Blue", "Green"], "under": "", "idea": "idea-jonathan-clipboardapp"}})
    asked = []
    monkeypatch.setattr(questiondraft, "page_draft", lambda w, body: asked.append(body) or (201, {"ok": True, "id": "version-jonathan-q1", "statement": "s"}))
    status, body = reply(page, f"{TURN}:ask", "ask")
    assert status == 200, body
    assert asked[0]["ask"] == {"title": "Which colour?", "options": ["Blue", "Green"], "under": ""} and asked[0]["idea"] == "idea-jonathan-clipboardapp"
    drafted = by_id(body, "you", "said:version-jonathan-q1")
    assert drafted["text"] == "Drafted: “Which colour?”. It waits in Talk until a person confirms it."
    assert drafted["buttons"] == [] and drafted["change"] == "question/version-jonathan-q1"
    assert by_id(body, "you", f"{TURN}:ask")["buttons"] == []   # asked once


# ---- the one thing at a time -----------------------------------------------------------------------------------

def test_a_tap_on_who_takes_hands_the_part_to_that_helpers_laptop_and_the_agent_says_so(fullpage, monkeypatch):
    seen = []
    monkeypatch.setattr("gatekeeper.talkchatwrites.handout.record", lambda *a, **k: seen.append((a[1:4], k)) or "handout-jonathan-0123456789abcdef")
    f = feed(fullpage)
    q = by_id(f, "team", ":q")
    status, body = reply(fullpage, q["id"], "helper:agent-emma-claude1")
    assert status == 200, body
    ((part, laptop, why), kw) = seen[0]
    assert part == "choice-jonathan-keyboardrow" and laptop and why == "Chosen in Talk: emma-claude takes “Keyboard row”"
    assert kw == {"by": "jonathan", "replaces": None, "brief": "Build “Keyboard row”. You are the only one on it."}
    mine = [m for m in body["team"]["messages"] if m["from"] == "me"]
    assert [m["text"] for m in mine] == ["emma-claude"]
    # with the handout in the record the item is gone and the agent says what was done; the brief stays editable
    held = {"choice-jonathan-keyboardrow": {"handout": "handout-jonathan-0123456789abcdef", "laptop": laptop, "by": "jonathan", "why": why,
                                  "at": "2026-11-28T12:00:00Z", "brief": "Take Keyboard row, please."}}
    monkeypatch.setattr(handout, "current", lambda data: held)
    body = feed(fullpage)
    assert by_id(body, "team", "take:choice-jonathan-keyboardrow:q") is None
    said = by_id(body, "team", "handed:choice-jonathan-keyboardrow")
    assert said["text"] == f"Handed Keyboard row to emma-claude on {laptop}'s laptop."
    assert said["handed_to"] == "emma-claude"   # the helper's name is its own field, which the screens read
    assert said["edit"] == {"label": "Brief for the helper", "text": "Take Keyboard row, please.", "max": 2000, "opener": "Edit brief"}
    assert said["note"] == "Brief for the helper: Take Keyboard row, please."   # the brief shows once, as the note
    assert [b["label"] for b in said["buttons"]] == ["Save the brief"]
    seen.clear()
    status, body = reply(fullpage, said["id"], "brief", "A better brief.")
    assert status == 200 and seen[0][1]["replaces"] == "handout-jonathan-0123456789abcdef" and seen[0][1]["brief"] == "A better brief."


def test_a_tap_that_cannot_hand_over_is_one_plain_line_and_changes_nothing(fullpage):
    q = by_id(feed(fullpage), "team", ":q")
    status, body = reply(fullpage, q["id"], "helper:agent-emma-claude1", "x" * 2001)
    assert status == 422 and body["ok"] is False and "no words to edit" in body["reason"]   # no brief box before the tap
    status, body = reply(fullpage, q["id"], "helper:agent-emma-claude1")   # no `up` on this copy: today's guard
    assert status in (503, 409) and "\n" not in body["reason"]
    assert by_id(feed(fullpage), "team", ":q") is not None and feed(fullpage)["team"]["messages"][-1]["from"] == "agent"
    assert reply(fullpage, q["id"], "helper:agent-nobody")[0] == 404   # no such button
    assert reply(fullpage, "take:choice-jonathan-groundwork:q", "notyet")[0] == 409   # not the part that waits


def test_not_yet_hides_the_item_for_that_person_until_the_part_the_free_helpers_or_the_version_changes(fullpage):
    q = by_id(feed(fullpage), "team", ":q")
    status, body = reply(fullpage, q["id"], "notyet")
    assert status == 200, body
    assert by_id(body, "team", "take:choice-jonathan-keyboardrow:q") is None and not by_id(body, "team", "take:choice-jonathan-keyboardrow:happened")
    assert [m["text"] for m in body["team"]["messages"] if m["from"] == "me"] == ["Not yet"]
    state = talkchat.read_state(fullpage.copy, "jonathan")
    assert state["held"] == {"take:choice-jonathan-keyboardrow": state["held"]["take:choice-jonathan-keyboardrow"]} and state["held"]
    assert not (fullpage.copy / "talk" / "next").exists()   # nothing in the plan or the queue's state changed
    # the free helpers change: it comes back
    state["held"]["take:choice-jonathan-keyboardrow"] = "an older set of free helpers"
    talkchat.write_state(fullpage.copy, "jonathan", state)
    assert by_id(feed(fullpage), "team", "take:choice-jonathan-keyboardrow:q") is not None


# ---- the rules of "Who takes <part>?" (no page, no model) --------------------------------------------------------

def helper(id_, tool="claude-code", works=(), laptop="jonathan"):
    return {"id": id_, "name": id_, "tool": tool, "laptop": laptop,
            "works": [{"id": w, "at": at, "choices": [{"id": c, "title": c} for c in cs]} for w, at, cs in works]}


def event(parts, lines, points=None):
    """`lines` is `{line id: (points, [part ids it is answered by])}`, `parts` the live parts in the plan's order."""
    return {"event": {"id": "e"}, "parts": [{"id": p, "title": p.title()} for p in parts],
            "lines": [{"id": i, "points": pts, "answered_by": [{"id": p} for p in by]} for i, (pts, by) in lines.items()]}


LINES = {"l1": (30, ["a"]), "l2": (25, ["b", "c"]), "l3": (20, ["b"])}


def take(helpers, ev=None, held=None, versions=("v2",)):
    return talkchat.take_part(helpers, ev or event(["a", "b", "c"], LINES), held or {}, list(versions))


def walk_taps(helpers, ev, handouts=None):
    """The cards the program really offers when each one is tapped (the first helper listed): the part ids in order."""
    held, out = dict(handouts or {}), []
    while True:
        got = talkchat.take_part(helpers, ev, held, ["v2"])
        if got is None:
            return out
        out.append((got["part"]["id"], got["others"]))
        held[got["part"]["id"]] = {"laptop": got["free"][0]["laptop"], "at": "9999"}


def walk_not_yet(helpers, ev):
    """The cards offered when each one is answered "Not yet": the part ids in order, with each card's count."""
    state, out = {}, []
    while True:
        got = talkchat.take_part(helpers, ev, {}, ["v2"], state)
        if got is None:
            return out
        out.append((got["part"]["id"], got["others"]))
        state["take:" + got["part"]["id"]] = got["sig"]


def test_the_count_is_exactly_the_cards_that_follow_a_tap():
    ev3 = event(["a", "b", "c"], {"l1": (30, ["a"]), "l2": (25, ["b"]), "l3": (20, ["c"])})
    each = [helper("h1", laptop="l1"), helper("h2", laptop="l2"), helper("h3", laptop="l3")]
    walked = walk_taps(each, ev3)
    assert [p for p, _ in walked] == ["a", "b", "c"]
    assert all(n == len(walked) - 1 - i for i, (_, n) in enumerate(walked))   # each card counts the cards after it
    two = [helper("h1", laptop="l1"), helper("h2", laptop="l2")]               # two helpers: two cards, the second counts none
    assert [n for _, n in walk_taps(two, ev3)] == [1, 0]
    assert [n for _, n in walk_taps([helper("h1")], ev3)] == [0]                # one free helper
    assert take([helper("h1")], event(["a"], {"l1": (30, ["a"])}))["others"] == 0   # one part left
    held = {"a": {"laptop": "l1", "at": "9999"}, "b": {"laptop": "l2", "at": "9999"}}
    assert take([helper("h1", laptop="l3")], ev3, held)["others"] == 0
    busy = [helper("h1", works=[("w1", "t1", ["a", "b", "c"])])]
    assert take(busy, ev3) is None                                              # no free helper: no card at all


def test_two_free_helpers_on_one_laptop_count_as_one():
    """A hand-off holds back every helper on that laptop, so a third part is never offered to them."""
    ev3 = event(["a", "b", "c"], {"l1": (30, ["a"]), "l2": (25, ["b"]), "l3": (20, ["c"])})
    free = [helper("emma-claude", laptop="emma"), helper("emma-claude-2", laptop="emma"), helper("matthew-codex-1", tool="codex", laptop="matthew")]
    walked = walk_taps(free, ev3)
    assert walked == [("a", 1), ("b", 0)]       # a handed to emma holds both emma helpers back: b goes to matthew, c is not offered
    assert [n for _, n in walk_taps(free[:2], ev3)] == [0]


def test_not_yet_passes_the_part_over_and_the_count_adds_up():
    """"Not yet" hides that part and the next part comes in its place; with a laptop for each part the count on each card
    is the number of cards that follow it, on the "Not yet" path as on the tap path."""
    ev3 = event(["a", "b", "c"], {"l1": (30, ["a"]), "l2": (25, ["b"]), "l3": (20, ["c"])})
    each = [helper("h1", laptop="l1"), helper("h2", laptop="l2"), helper("h3", laptop="l3")]
    walked = walk_not_yet(each, ev3)
    assert [p for p, _ in walked] == ["a", "b", "c"]
    assert all(n == len(walked) - 1 - i for i, (_, n) in enumerate(walked))
    assert walked == [(p, n) for p, n in walk_taps(each, ev3)]
    # the part passed over is not offered again while the free helpers stay the same
    first = talkchat.take_part(each, ev3, {}, ["v2"])
    assert talkchat.take_part(each, ev3, {}, ["v2"], {"take:a": first["sig"]})["part"]["id"] == "b"
    assert talkchat.take_part(each, ev3, {}, ["v2"], {"take:a": "an older set"})["part"]["id"] == "a"
    # one free helper: one card, nothing after it, whichever way it is answered
    assert walk_not_yet([helper("h1")], ev3)[0] == ("a", 0)




def test_it_appears_only_with_an_unbuilt_part_and_a_free_helper():
    busy = helper("h1", works=[("w1", "t1", ["a"])])
    free = helper("h2")
    got = take([busy, free])
    assert got and got["part"]["id"] == "b" and (got["n"], got["m"], got["p"], got["total"]) == (2, 3, 45, 75)
    assert [f["id"] for f in got["free"]] == ["h2"] and got["free"][0]["cut"] is False
    assert take([busy]) is None                                                  # no free helper
    assert take([busy, helper("h3", works=[("w3", "t1", ["b", "c"])])]) is None  # no unbuilt part left, all are served... (a: h1, b and c: h3)
    assert take([helper("h4", works=[("w4", "t1", ["a", "b", "c"])]), free]) is None
    assert take([free], ev={"event": None, "parts": [], "lines": []}) is None    # no event: no line to answer
    assert take([free], ev=event(["a"], {"l1": (30, [])})) is None               # a part that answers no line is not chosen
    assert take([free, helper("tb", tool="talk box"), helper("cr", tool="crew")])["free"][0]["id"] == "h2"
    assert [f["id"] for f in take([free, helper("tb", tool="talk box"), helper("cr", tool="crew")])["free"]] == ["h2"]


def test_the_tie_goes_to_the_part_first_in_the_plans_order():
    lines = {"l1": (10, ["a", "b"]), "l2": (10, ["a", "b"])}
    free = helper("h")
    assert take([free], ev=event(["a", "b", "c"], lines))["part"]["id"] == "a"
    assert take([free], ev=event(["b", "a", "c"], lines))["part"]["id"] == "b"
    # a part with more points beats an earlier one
    assert take([free], ev=event(["a", "b"], {"l1": (10, ["a"]), "l2": (11, ["b"])}))["part"]["id"] == "b"


def test_free_means_the_latest_claim_is_under_a_part_that_is_not_in_the_current_version():
    ev = event(["a", "b", "c"], LINES)
    live = {"a", "b", "c"}
    cut = helper("cut", works=[("w1", "t1", ["a"]), ("w2", "t2", ["gone"])])             # latest claim: a cut part
    moved = helper("moved", works=[("w3", "t1", ["gone"]), ("w4", "t2", ["a"])])         # its earlier claim was cut, the latest is live
    nonclaim = helper("none")
    nopart = helper("nopart", works=[("w5", "t1", [])])                                  # a claim that serves no part is still a task
    assert [f["id"] for f in talkchat.free_helpers([cut, moved, nonclaim, nopart], live)] == ["cut", "none"]
    assert talkchat.free_helpers([cut, nonclaim], live) == [
        {"id": "cut", "name": "cut", "laptop": "jonathan", "cut": True}, {"id": "none", "name": "none", "laptop": "jonathan", "cut": False}]
    # the part `moved` builds is built; `cut`'s old claim does not build `a`
    got = take([cut, moved, nonclaim], ev=ev)
    assert got["part"]["id"] == "b" and [f["id"] for f in got["free"]] == ["cut", "none"]
    # a part is built only by a helper's current task
    assert take([helper("x", works=[("w1", "t1", ["b"]), ("w2", "t2", ["gone"])]), helper("y")], ev=ev)["part"]["id"] == "b"


def test_the_sentences_follow_what_the_record_says():
    f = lambda *names: [{"id": n, "name": n, "laptop": "", "cut": c} for n, c in names]
    assert talkchat.free_sentence(f(("emma", True), ("matthew", True))) == "emma and matthew are free, since their parts were dropped."
    assert talkchat.free_sentence(f(("emma", True))) == "emma is free, since its part was dropped."
    assert talkchat.free_sentence(f(("ana", False))) == "ana is free."
    assert talkchat.free_sentence(f(("a", True), ("b", True), ("c", True), ("d", False), ("e", False))) == \
        "a, b and c are free, since their parts were dropped. d and e are free."


def test_a_handed_part_is_not_unbuilt_and_the_sig_changes_with_the_set_of_free_helpers_and_the_version():
    free, other = helper("h1", laptop="emma"), helper("h2", laptop="emma")
    held = {"b": {"laptop": "jonathan", "by": "jonathan", "why": "w", "at": "t", "brief": "", "handout": "h"}}
    assert take([free], held=held)["part"]["id"] == "a"   # b is handed, so a (30 points) beats c (25)
    assert take([free], held={"b": {**held["b"], "laptop": ""}})["part"]["id"] == "b"      # taken back: unbuilt again
    base = take([free])["sig"]
    assert take([free, other])["sig"] != base and take([free], versions=("v3",))["sig"] != base and take([free])["sig"] == base


# ---- unread, the read route and the person's own messages ----------------------------------------------------------

def test_unread_counts_each_conversation_apart_never_count_the_persons_own_and_the_read_route_clears_them(page):
    f = feed(page)
    base_team, base_you = f["team"]["unread"], f["you"]["unread"]
    assert base_you >= 1   # Team holds no unread line here: Talk offers no scoring question, so the example's item is read at once
    page.ask("Who has not heard the change?")
    f = feed(page)
    assert f["you"]["unread"] == base_you + 1        # the agent's sentence counts, Jonathan's own question does not
    assert f["team"]["unread"] == base_team
    for _ in range(10):   # lines behind "and N more" come next and are new, so the pile drains read by read
        status, got = page.post("/api/talk/chat/read", {"conversation": "you"})
        assert status == 200 and got["team"]["unread"] == base_team
        if got["you"]["unread"] == 0:
            break
    assert got["you"]["unread"] == 0
    assert page.post("/api/talk/chat/read", {"conversation": "team"})[1]["team"]["unread"] == 0
    assert feed(page)["you"]["unread"] == 0
    page.ask("What will the weather be on Sunday?")
    assert feed(page)["you"]["unread"] == 1 and feed(page)["team"]["unread"] == 0
    state = talkchat.read_state(page.copy, "jonathan")
    assert state["read"]["you"] and "jonathan" in str(sorted((page.copy / "talk" / "chat").iterdir()))
    assert page.post("/api/talk/chat/read", {"conversation": "everyone"})[0] == 400
    assert page.post("/api/talk/chat/read", {"conversation": "you", "x": 1})[0] == 400


def test_a_waiting_answer_is_not_unread_and_another_persons_message_in_team_is():
    waiting = {"id": "talkturn-jonathan-dddddddddddddddd", "at": "t1", "by": "jonathan", "asked": "q", "status": "writing", "for": ["jonathan"]}
    theirs = {"id": "talkturn-emma-eeeeeeeeeeeeeeee", "at": "t2", "by": "emma", "asked": "Is it ready?", "status": "ready",
              "answered": False, "sentences": [], "rests_on": [], "for": [], "shared": True}
    inp = talkchat.Inputs(person="jonathan", turns=[waiting, theirs], state=talkchat.empty_state(), found=None, news=None, take=None,
                          handed=[], people=["jonathan", "emma"], decided={"count": 2})
    f = talkchat.build(inp)
    (w,) = [m for m in f["you"]["messages"] if m["status"] == "waiting"]
    assert w["text"] == "Reading the plan…" and f["you"]["unread"] == 0
    assert [(m["from"], m["by"], m["text"]) for m in f["team"]["messages"]][0] == ("person", "emma", "Is it ready?")
    assert f["team"]["unread"] == 2 and f["team"]["who"] == "Jonathan and Emma see this"   # emma's question and the plan's not-said line
    assert f["decided"] == {"count": 2, "line": "Agents decided 2 things without a person.", "link": "#/product"}


# ---- the switch off ---------------------------------------------------------------------------------------------------

def test_with_the_switch_off_the_chat_answers_like_every_talk_route_and_nothing_is_read_written_or_called(example, standin, monkeypatch, off):  # noqa: F811
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    p = Live(example)
    try:
        for method, path, body in (("GET", "/api/talk/chat", None), ("POST", "/api/talk/reply", {"message": "x", "button": "y"}),
                                   ("POST", "/api/talk/chat/read", {"conversation": "you"})):
            status, got = p.request(method, path, body)[:2]
            assert status == (404 if method == "GET" else 405), (path, status, got)   # as every other talk address
        assert not (example / "talk").exists() and standin.seen == []
    finally:
        p.stop()


def test_the_new_routes_are_listed_and_a_person_less_server_cannot_reply(example, standin, monkeypatch):  # noqa: F811
    assert "/api/talk/chat" in pageserver.ADDRESSES and "/api/talk/reply" in pageserver.WRITE_ADDRESSES
    p = Live(example, person=None)
    try:
        assert reply(p, "x", "y")[0] == 503
        got = feed(p)
        assert got["can_ask"] is False and got["person"] is None
    finally:
        p.stop()


# ---- a real `up`: the tap is a reply turn that the other copy reads after both sync --------------------------------

def test_a_tap_is_recorded_as_a_reply_turn_for_the_conversation_and_the_other_copy_reads_it(world, ups, standin):  # noqa: F811
    up = ups(world.laptop, world.shared, L, every="0.3").ready()
    sign(world, up, first())
    p = Live(world.laptop)
    try:
        turn = p.ask(HAND)
        assert turn["offer"] and turn["shared"] is True, turn["shared_reason"]
        message = f"{turn['id']}:handout"
        f = feed(p)
        assert by_id(f, "you", ":handout")["buttons"] and not by_id(f, "team", ":handout")
        status, body = reply(p, message, "hand")
        assert status == 200, body
        assert p.get(f"/api/talk/{turn['id']}")[1]["handout"]["part"] == MATCH
        rows = [t for t in turns_of(world.laptop)[0] if t["kind"] == "reply"]
        assert [(t["by"], t["asked"], t["for"], t["answered"]) for t in rows] == [(JONATHAN, "Hand it over", [JONATHAN], False)]
        assert [r["item"] for r in rows[0]["rests_on"]] == [turn["id"]]
        # Team: a tap in the team's conversation is for everyone
        q = p.ask("Who has not heard the change?")
        assert q["status"] == "ready"
    finally:
        p.stop()
        up.stop()
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    sync(laptop, world.shared)
    sync(cloud, world.shared)
    laptop.close()
    cloud.close()
    world._open = []
    (got,) = [t for t in turns_of(world.cloud)[0] if t["kind"] == "reply"]
    assert got["asked"] == "Hand it over" and got["for"] == [JONATHAN] and got["by"] == JONATHAN and got["answered"] is False


def test_a_message_tap_through_a_real_gatekeeper_records_the_message_and_a_reply_turn(world, ups, standin):  # noqa: F811
    up = with_agent(world, ups)
    p = Live(world.laptop)
    try:
        turn = p.ask(TELL)
        status, body = reply(p, f"{turn['id']}:message", "send", WORDS)
        assert status == 200, body
        sent = p.get(f"/api/talk/{turn['id']}")[1]["message"]
        assert sent["words"] == WORDS and sent["agent"] == AGENT
        shown = by_id(body, "you", ":message")
        assert shown["text"] == f"Sent to laptop helper. {WORDS}" and shown["note"] == "It has not heard it yet."
        assert any(t["kind"] == "reply" and t["asked"] == "Send to laptop helper" for t in turns_of(world.laptop)[0])
    finally:
        p.stop()
        up.stop()


def test_the_frame_serves_the_chat_and_dock_files_the_page_loads():
    """index.html loads these four; a file missing from FRAME_FILES is a 404 on the real page."""
    index = (Path(pageserver.__file__).parent / "app" / "index.html").read_text(encoding="utf-8")
    for name, mime in (("talk-dock.js", "text/javascript"), ("talk-dock.css", "text/css"),
                       ("talk-chat.js", "text/javascript"), ("talk-chat.css", "text/css")):
        assert pageserver.APP_FILES.get(name) == mime and f"/app/{name}" in index
        assert (Path(pageserver.__file__).parent / "app" / name).is_file()
    import re
    for name in re.findall(r'(?:src|href)="/app/([^"]+)"', index):
        assert name in pageserver.APP_FILES, name   # every file the page loads is one the server serves


# ---- a helper just handed a part is not offered again (the offering rule) ----------------------------------------

def test_a_laptop_holding_a_hand_off_no_helper_has_claimed_yet_is_left_out_of_the_offer_but_stays_free():
    """The offering rule: "free" is still "its latest claim is its current task". Only when the program offers helpers for
    "Who takes <part>?" it leaves out a helper whose laptop holds a hand-off that no helper on that laptop has claimed."""
    on_emma, on_matthew = helper("p", laptop="emma"), helper("t", laptop="matthew")
    held = {"b": {"laptop": "emma", "by": "jonathan", "why": "w", "at": "2026-11-28T12:00:00Z", "brief": "", "handout": "h"}}
    live = {"a", "b", "c"}
    assert [f["id"] for f in talkchat.free_helpers([on_emma, on_matthew], live)] == ["p", "t"]           # free: unchanged
    assert [f["id"] for f in talkchat.free_helpers([on_emma, on_matthew], live, held)] == ["t"]          # offered: not p
    assert [f["id"] for f in take([on_emma, on_matthew], held=held)["free"]] == ["t"]
    assert take([on_emma], held=held) is None                                                          # nobody left to offer
    # claimed on that laptop at or after the hand-off: the rule no longer holds it back
    claimed = helper("p", laptop="emma", works=[("w", "2026-11-28T12:01:00Z", ["b"])])
    assert talkchat.unclaimed_laptops([claimed, on_matthew], held) == set()
    early = helper("p", laptop="emma", works=[("w", "2026-11-28T11:00:00Z", ["b"])])                   # claimed before it
    assert talkchat.unclaimed_laptops([early], held) == {"emma"}
    other_part = helper("p", laptop="emma", works=[("w", "2026-11-28T12:01:00Z", ["a"])])
    assert talkchat.unclaimed_laptops([other_part], held) == {"emma"}
    assert talkchat.unclaimed_laptops([on_emma], {"b": {**held["b"], "laptop": ""}}) == set()          # taken back


def test_after_the_tap_emma_claude_is_not_offered_again_for_the_next_part(fullpage, monkeypatch):
    monkeypatch.setattr("gatekeeper.talkchatwrites.handout.record", lambda *a, **k: "handout-jonathan-0123456789abcdef")
    laptop = fullpage.get("/api/helpers")[1]["helpers"]
    laptop = next(h["laptop"] for h in laptop if h["id"] == "agent-emma-claude1")
    held = {"choice-jonathan-keyboardrow": {"handout": "handout-jonathan-0123456789abcdef", "laptop": laptop, "by": "jonathan",
                                  "why": "Chosen in Talk: emma-claude takes “Keyboard row”", "at": "2026-11-28T12:00:00Z", "brief": "b"}}
    monkeypatch.setattr(handout, "current", lambda data: held)
    q = by_id(feed(fullpage), "team", "take:choice-jonathan-groundwork:q")
    assert q is not None and "emma-claude" not in q["text"] and "emma-claude" not in [b["label"] for b in q["buttons"]]
    assert [b["label"] for b in q["buttons"]] == ["matthew-codex-1", "Not yet"]


# ---- the "Next" step -----------------------------------------------------------------------------------------------

def test_after_a_tap_on_the_opening_item_the_next_one_comes_as_a_next_step_with_go_on_and_later(fullpage, monkeypatch):
    held = {}
    def record(root, part, laptop, why, **k):
        held[part] = {"handout": "handout-jonathan-0123456789abcdef", "laptop": laptop, "by": "jonathan", "why": why,
                      "at": "2026-11-28T12:00:00Z", "brief": k.get("brief") or ""}
        return "handout-jonathan-0123456789abcdef"
    monkeypatch.setattr("gatekeeper.talkchatwrites.handout.record", record)
    monkeypatch.setattr(handout, "current", lambda data: held)
    q = by_id(feed(fullpage), "team", ":q")
    status, body = reply(fullpage, q["id"], "helper:agent-emma-claude1")
    assert status == 200, body
    step = by_id(body, "team", "take:choice-jonathan-groundwork:step")
    assert step is not None and by_id(body, "team", "take:choice-jonathan-groundwork:q") is None
    assert step["text"] == ("Next: Who takes Groundwork? matthew-codex-1 is still free. Reply with go on or later.")   # nothing waits after it: the example has no scoring cards in Talk
    assert [(b["label"], b["kind"]) for b in step["buttons"]] == [("Go on", "reply"), ("Later", "reply")]
    assert by_id(body, "team", "take:choice-jonathan-groundwork:happened") is None
    # "Go on": the item's full question
    status, body = reply(fullpage, step["id"], "go")
    assert status == 200, body
    full = by_id(body, "team", "take:choice-jonathan-groundwork:q")
    assert full and full["text"] == "matthew-codex-1 is free, since its part was dropped. Who takes Groundwork? Reply with matthew-codex-1 or not yet." and by_id(body, "team", ":step") is None
    assert [m["text"] for m in body["team"]["messages"] if m["from"] == "me"][-1] == "Go on"


def test_later_on_the_next_step_hides_the_item_for_that_person_as_not_yet_does(fullpage, monkeypatch):
    held = {}
    monkeypatch.setattr("gatekeeper.talkchatwrites.handout.record", lambda root, part, laptop, why, **k: held.update(
        {part: {"handout": "handout-jonathan-0123456789abcdef", "laptop": laptop, "by": "jonathan", "why": why, "at": "2026-11-28T12:00:00Z",
                "brief": k.get("brief") or ""}}) or "handout-jonathan-0123456789abcdef")
    monkeypatch.setattr(handout, "current", lambda data: held)
    q = by_id(feed(fullpage), "team", ":q")
    body = reply(fullpage, q["id"], "helper:agent-emma-claude1")[1]
    status, body = reply(fullpage, "take:choice-jonathan-groundwork:step", "later")
    assert status == 200, body
    assert not any(m["id"].startswith("take:choice-jonathan-groundwork") and not m.get("answered") for m in body["team"]["messages"])
    state = talkchat.read_state(fullpage.copy, "jonathan")
    assert "take:choice-jonathan-groundwork" in state["held"]
    assert reply(fullpage, "take:choice-jonathan-groundwork:step", "nope")[0] in (404, 409)


# ---- the order of the turns -----------------------------------------------------------------------------------------

def _hand_stub(monkeypatch):
    held = {}
    monkeypatch.setattr("gatekeeper.talkchatwrites.handout.record", lambda root, part, laptop, why, **k: held.update(
        {part: {"handout": "handout-jonathan-0123456789abcdef", "laptop": laptop, "by": "jonathan", "why": why, "at": "2026-11-28T12:00:00Z",
                "brief": k.get("brief") or ""}}) or "handout-jonathan-0123456789abcdef")
    monkeypatch.setattr(handout, "current", lambda data: held)


def _shape(body, conv="team"):
    """Each message as (who, first words, whether it has live buttons), in the order shown."""
    return [(m["from"], m["text"][:12], bool(m["buttons"])) for m in body[conv]["messages"]]


def test_a_pick_reads_question_tap_hand_off_next_in_the_order_it_happened(fullpage, monkeypatch):
    _hand_stub(monkeypatch)
    q = by_id(feed(fullpage), "team", ":q")
    status, body = reply(fullpage, q["id"], "helper:agent-emma-claude1")
    assert status == 200, body
    assert _shape(body) == [("agent", "Keyboard row", False), ("agent", "emma-claude ", False), ("me", "emma-claude", False),
                            ("agent", "Handed out 1", False), ("agent", "Next: Who ta", True)]
    msgs = body["team"]["messages"]
    assert " Who takes Keyboard row? Reply with " in msgs[1]["text"] and msgs[1]["answered"] is True
    assert msgs[3]["kind"] == "acts" and msgs[3]["acts"][0]["id"] == "handed:choice-jonathan-keyboardrow"      # the hand-off is an action inside the group
    assert msgs[3]["acts"][0]["edit"] and msgs[3]["acts"][0]["note"].startswith("Brief for the helper")      # the brief note and "Edit the brief"
    assert [b["label"] for b in msgs[4]["buttons"]] == ["Go on", "Later"]
    assert body["team"]["unread"] == 2                                                  # the hand-off and the next step; the kept question is not unread again


def test_a_pick_then_go_on_keeps_the_next_turn_and_the_new_question_comes_last(fullpage, monkeypatch):
    _hand_stub(monkeypatch)
    body = reply(fullpage, by_id(feed(fullpage), "team", ":q")["id"], "helper:agent-emma-claude1")[1]
    status, body = reply(fullpage, by_id(body, "team", ":step")["id"], "go")
    assert status == 200, body
    assert _shape(body) == [("agent", "Keyboard row", False), ("agent", "emma-claude ", False), ("me", "emma-claude", False),
                            ("agent", "Handed out 1", False), ("agent", "Next: Who ta", False), ("me", "Go on", False),
                            ("agent", "Groundwork a", False), ("agent", "matthew-code", True)]
    msgs = body["team"]["messages"]
    assert " is still free. Reply with go on or later." in msgs[4]["text"] and "After that" not in msgs[4]["text"]
    # the count steps down with each handled item: 1 waits behind the Keyboard row card, none behind the Groundwork step and its card
    assert not msgs[-1]["note"]
    assert [b["label"] for b in msgs[-1]["buttons"]] == ["matthew-codex-1", "Not yet"] and msgs[-1]["id"].endswith(":q")
    # asking again changes nothing: the same order, the same live buttons
    assert _shape(feed(fullpage)) == _shape(body)


def test_a_pick_then_later_keeps_the_next_turn_and_the_question_after_it_does_not_show(fullpage, monkeypatch):
    _hand_stub(monkeypatch)
    body = reply(fullpage, by_id(feed(fullpage), "team", ":q")["id"], "helper:agent-emma-claude1")[1]
    status, body = reply(fullpage, by_id(body, "team", ":step")["id"], "later")
    assert status == 200, body
    shape = _shape(body)
    assert shape[:6] == [("agent", "Keyboard row", False), ("agent", "emma-claude ", False), ("me", "emma-claude", False),
                         ("agent", "Handed out 1", False), ("agent", "Next: Who ta", False), ("me", "Later", False)]
    assert not any(m["id"].startswith("take:choice-jonathan-groundwork:q") for m in body["team"]["messages"])


def test_not_yet_keeps_the_question_above_the_tap_and_the_next_step_after_it(fullpage):
    body = reply(fullpage, by_id(feed(fullpage), "team", ":q")["id"], "notyet")[1]
    shape = _shape(body)
    assert shape[:3] == [("agent", "Keyboard row", False), ("agent", "emma-claude ", False), ("me", "Not yet", False)]
    assert shape[3][1].startswith("Next: ") and shape[3][2] is True


def test_the_next_step_words_follow_the_record_when_no_helper_is_free_or_nothing_more_waits():
    part = talkchat.Item(id="take:p", text="t", buttons=[], subject="Who takes Groundwork? matthew is still free.", after=1)
    assert talkchat.next_line(part) == "Next: Who takes Groundwork? matthew is still free. After that, 1 more thing waits."
    queue = talkchat.Item(id="next:k", text="t", buttons=[], subject="Which colour?", after=0)
    assert talkchat.next_line(queue) == "Next: Which colour?"          # nothing more waits: nothing said about it
    free = lambda *n: [{"id": x, "name": x, "laptop": "l", "cut": False} for x in n]
    take_ = {"part": {"id": "g", "title": "Groundwork"}, "n": 1, "m": 5, "p": 15, "total": 100, "free": free("a", "b", "c"), "sig": "s"}
    inp = talkchat.Inputs(person="jonathan", turns=[], state=talkchat.empty_state(), found=None, news=None, take=take_, handed=[],
                          people=["jonathan"], decided={"count": 0})
    item = talkchat.take_item(inp)
    assert item.subject == "Who takes Groundwork? a, b and c are still free." and item.after == 0
    assert "brief" not in str(item.edit)


def test_the_next_step_subject_gets_a_full_stop_only_when_it_has_no_end_mark():
    for title, subject in (("Is this actually relate and connected context?", "Is this actually relate and connected context?"),
                           ("Ship it!", "Ship it!"), ("Pick a colour.", "Pick a colour."), ("Pick a colour", "Pick a colour.")):
        found = {"item": {"key": "k", "title": title}, "more": 0}
        inp = talkchat.Inputs(person="jonathan", turns=[], state=talkchat.empty_state(), found=found, news=None, take=None,
                              handed=[], people=["jonathan"], decided={"count": 0})
        item = talkchat.queue_item(inp)
        assert item.subject == subject
        assert talkchat.next_line(item) == "Next: " + subject


def test_decided_block_link_is_empty_or_the_product_route():
    assert talkchat.decided_block({"count": 0}) == {"count": 0, "line": "", "link": ""}
    assert talkchat.decided_block({"count": 1})["line"] == "Agents decided 1 thing without a person."
    assert talkchat.decided_block({"count": 3})["link"] == "#/product"


def test_a_news_line_no_demo_step_shows_offers_no_open_the_demo_button():
    from gatekeeper import talknext
    lines = [{"id": "a", "line": "Keyboard row was added.", "at": "2026-11-28T11:00:00Z", "check": talknext.CHECK_NONE, "shown": False},
             {"id": "b", "line": "Laptop link was changed.", "at": "2026-11-28T11:01:00Z", "check": "All worked.", "shown": True},
             {"id": "c", "line": "Groundwork was kept.", "at": "2026-11-28T11:02:00Z"}]
    out = {m["id"]: m.get("link") for m in talkchat._live_news({"lines": lines}, [])}
    assert out == {"news:a": None, "news:b": {"label": "Open the demo", "href": "#/demo"}, "news:c": None}   # a link, never a button


def test_a_line_about_two_parts_neither_shown_offers_no_open_the_demo_button():
    from gatekeeper import talknext
    parts = [("t", "Keyboard row"), ("d", "Pins")]
    check = talknext.check_text(parts, {})
    assert check != talknext.CHECK_NONE and "No demo step shows it yet" in check   # the words alone cannot tell
    assert talknext.check_shown(parts, {}) is False and talknext.check_shown(parts, {"d": [{"state": "worked", "at": "t1"}]}) is True
    assert talknext.check_shown(parts, None) is False and talknext.check_shown([], {}) is False
    four = [("a", "A"), ("b", "B"), ("c", "C"), ("d", "D")]      # the note names the first three only
    assert talknext.check_shown(four, {"d": [{"state": "worked", "at": "t1"}]}) is False
    assert talknext.check_shown(four, {"c": [{"state": "worked", "at": "t1"}]}) is True
    line = {"id": "a", "line": "Keyboard row and Pins changed.", "at": "2026-11-28T11:00:00Z", "check": check, "shown": talknext.check_shown(parts, {})}
    assert [m["buttons"] for m in talkchat._live_news({"lines": [line]}, [])] == [[]]


@pytest.fixture(autouse=True)
def _the_who_takes_question_as_it_was(orchestrator_decides_off):
    """These tests check Talk's question "Who takes <part>?" and its buttons, which the switch `orchestrator_decides` (on in the
    shipped file) takes away: each starts with it off. `tests/test_handout_auto.py` and `tests/test_talk_run.py` hold the on case."""


def test_an_old_saved_message_with_an_open_in_new_change_button_is_drawn_with_the_change_field():
    old = {"id": "s1", "at": "2026-12-01T10:00:00Z", "text": "Drafted change: x", "conv": "team", "note": "",
           "buttons": [{"id": "open", "label": "Open in New change", "href": "#/new/suggested/suggestion-1"},
                       {"id": "other", "label": "Hand it over", "href": "#/helpers"}]}
    kept = talkchat._clean_said(old)
    assert kept["change"] == "suggested/suggestion-1" and [b["id"] for b in kept["buttons"]] == ["other"]
    assert "New change" not in json.dumps(kept)
    assert talkchat._clean_said({**old, "change": "plan/p1"})["change"] == "plan/p1"
