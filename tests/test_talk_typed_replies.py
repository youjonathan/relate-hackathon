"""Talk as a plain chat (docs/talk.md, "Typed replies"): one place to type, no buttons to press. Each question ends with the words
that answer it, a typed message that matches those words does what the tap does (`POST /api/talk` offers the message to the
conversation's waiting questions first, `TalkChatWrites.typed_reply`), and words that match nothing are an ordinary ask. The news
lines carry no buttons: one plain link to the demo for the whole run, and a link to a part's report.

Page servers run in this process on a port the system gives (never 8770); the model is the stand-in on 127.0.0.1."""

import pytest

from gatekeeper import handout, talkchat
from test_talk_chat import (TURN, feed, by_id, put_turn, reply, full, fullpage, example, page, standin,  # noqa: F401
                            _the_who_takes_question_as_it_was)


def say(p, words, everyone=True):
    return p.post("/api/talk", {"asked": words, "everyone": everyone})


def mine(body, conv="team"):
    return [m["text"] for m in body[conv]["messages"] if m["from"] == "me"]


# ---- a typed word answers the waiting question exactly as the tap does -------------------------------------------------------

def test_the_who_takes_question_says_what_to_type(fullpage):
    q = by_id(feed(fullpage), "team", ":q")
    assert q["text"].endswith("Who takes Keyboard row? Reply with emma-claude, matthew-codex-1, or not yet.")
    assert [b["label"] for b in q["buttons"]] == ["emma-claude", "matthew-codex-1", "Not yet"]   # the data keeps the buttons


def test_typing_a_helpers_name_answers_who_takes_as_the_tap_does(fullpage, monkeypatch):
    seen = []
    monkeypatch.setattr("gatekeeper.talkchatwrites.handout.record", lambda *a, **k: seen.append((a[1:4], k)) or "handout-jonathan-0123456789abcdef")
    status, body = say(fullpage, "Emma.")   # a unique start of the label, case and the full stop ignored
    assert status == 202 and body["replied"] is True, body
    ((part, laptop, why), kw) = seen[0]
    assert part == "choice-jonathan-keyboardrow" and laptop and why == "Chosen in Talk: emma-claude takes “Keyboard row”"
    assert kw == {"by": "jonathan", "replaces": None, "brief": "Build “Keyboard row”. You are the only one on it."}
    assert mine(feed(fullpage)) == ["Emma."]   # the typed words are the person's turn


def test_not_yet_answers_a_step_and_a_question_and_later_is_a_plain_form_of_it(fullpage, monkeypatch):
    held = {}
    monkeypatch.setattr("gatekeeper.talkchatwrites.handout.record", lambda root, part, laptop, why, **k: held.update(
        {part: {"handout": "handout-jonathan-0123456789abcdef", "laptop": laptop, "by": "jonathan", "why": why, "at": "2026-11-28T12:00:00Z",
                "brief": k.get("brief") or ""}}) or "handout-jonathan-0123456789abcdef")
    monkeypatch.setattr(handout, "current", lambda data: held)
    say(fullpage, "emma-claude")
    step = by_id(feed(fullpage), "team", "take:choice-jonathan-groundwork:step")
    assert step["text"] == "Next: Who takes Groundwork? matthew-codex-1 is still free. Reply with go on or later."
    status, body = say(fullpage, "not yet")
    assert status == 202 and body["replied"] is True, body
    after = feed(fullpage)
    assert not any(m["id"].startswith("take:choice-jonathan-groundwork") and not m.get("answered") for m in after["team"]["messages"])
    assert "take:choice-jonathan-groundwork" in talkchat.read_state(fullpage.copy, "jonathan")["held"]
    assert mine(after)[-1] == "not yet"


def test_words_that_match_nothing_are_an_ordinary_ask_and_change_nothing(fullpage, monkeypatch):
    called = []
    monkeypatch.setattr("gatekeeper.talkchatwrites.handout.record", lambda *a, **k: called.append(a) or "x")
    before = feed(fullpage)
    status, body = say(fullpage, "Why does the keyboard row come first?")
    assert "replied" not in body and called == []
    assert talkchat.read_state(fullpage.copy, "jonathan")["replies"] == []
    assert by_id(feed(fullpage), "team", ":q")["text"] == by_id(before, "team", ":q")["text"]   # the question still waits


def test_a_typed_answer_in_the_other_conversation_does_not_answer_the_question(fullpage, monkeypatch):
    called = []
    monkeypatch.setattr("gatekeeper.talkchatwrites.handout.record", lambda *a, **k: called.append(a) or "x")
    status, body = say(fullpage, "emma-claude", everyone=False)   # typed in You: the question is in Team
    assert "replied" not in body and called == []


# ---- an option's number, the plain forms, a start of a label (the matcher alone) --------------------------------------------------

def queue_question(options, kind="question"):
    found = {"item": {"key": "k1", "kind": kind, "title": "Which colour?", "why": "", "question": {"options": [{"id": i, "title": t} for i, t in options]}},
             "more": 0, "happened": ""}
    inp = talkchat.Inputs(person="jonathan", turns=[], state=talkchat.empty_state(), found=found, news=None, take=None, handed=[], people=[], decided={})
    item = talkchat.queue_item(inp)
    m = talkchat.msg(item.id + ":q", "agent", item.text, "", buttons=item.buttons, note=item.note)
    talkchat.say_answers([m], {m["id"]})
    return m


def test_a_queue_question_lists_its_options_by_number_and_the_number_answers_it():
    m = queue_question([("o1", "Blue"), ("o2", "Green")])
    assert m["text"] == "The team’s call: Which colour? Reply with 1 for Blue, 2 for Green, or not yet."
    for typed, button in (("2", "opt:o2"), ("option 1", "opt:o1"), ("#2", "opt:o2"), ("green", "opt:o2"), ("Not yet", "notyet"), ("bl", "opt:o1")):
        found = talkchat.match_typed([m], typed)
        assert found is not None and found[1] == button, typed
    for typed in ("3", "0", "maybe blue and green", "why", "", "no", "nope", "skip", "pass"):
        assert talkchat.match_typed([m], typed) is None, typed


def test_a_start_shared_by_two_labels_answers_nothing():
    m = queue_question([("o1", "Blue sky"), ("o2", "Blue sea")])
    assert talkchat.match_typed([m], "blue") is None
    assert talkchat.match_typed([m], "blue sea")[1] == "opt:o2"


def test_a_local_note_is_answered_by_its_two_labels():
    found = {"item": {"key": "n1", "kind": "local-note", "title": "A note", "note": "x", "why": ""}, "more": 0, "happened": ""}
    inp = talkchat.Inputs(person="jonathan", turns=[], state=talkchat.empty_state(), found=found, news=None, take=None, handed=[], people=[], decided={})
    item = talkchat.queue_item(inp)
    m = talkchat.msg("next:n1:q", "agent", item.text, "", buttons=item.buttons)
    talkchat.say_answers([m], {m["id"]})
    assert m["text"].endswith("Reply with share with the team or keep it here.")
    assert talkchat.match_typed([m], "Share with the team")[1] == "share"
    assert talkchat.match_typed([m], "keep")[1] == "keep"
    assert talkchat.match_typed([m], "not yet") is None   # this question has no "Not yet"


def test_the_notes_question_says_to_type_and_not_yet_answers_it():
    inp = talkchat.Inputs(person="jonathan", turns=[], state=talkchat.empty_state(), found=None, news=None, take=None, handed=[], people=[], decided={},
                          notes={"edits": [{"id": "e1", "at": "2026-11-28T11:00:00Z", "who": [], "undecided": ["Who pays?"]}], "seen": None})
    item = talkchat.the_item(inp)
    m = talkchat.msg(item.id + ":q", "agent", item.text, "", buttons=item.buttons)
    talkchat.say_answers([m], {m["id"]})
    assert m["text"] == "Not decided yet: Who pays? Type your own words to talk about it, or reply with not yet."
    assert [b["kind"] for b in m["buttons"]] == ["fill", "reply"]   # the data keeps the buttons
    assert talkchat.match_typed([m], "not yet")[1] == "notyet"
    assert talkchat.match_typed([m], "talk about it") is None   # typing is the talking: an ordinary ask


def test_an_invite_step_says_what_to_type():
    from gatekeeper import invitetalk
    inp = talkchat.Inputs(person="jonathan", turns=[], state=talkchat.empty_state(), found=None, news=None, take=None, handed=[], people=[], decided={},
                          invites=[{"name": "dana", "status": "asked", "key_id": "abcd efgh", "person": "Dana"}])
    item = invitetalk.item(inp)
    m = talkchat.msg(item.id + ":q", "agent", item.text, "", buttons=item.buttons, note=item.note)
    talkchat.say_answers([m], {m["id"]})
    assert m["text"].endswith("Reply with not yet.")
    assert talkchat.match_typed([m], "Not yet.")[1] == "notyet"


def test_the_newest_waiting_question_takes_the_words_first():
    a = talkchat.msg("take:a:q", "agent", "Who takes A?", "", buttons=[talkchat.button("helper:x", "Xena"), talkchat.button("notyet", "Not yet")])
    b = talkchat.msg("next:b:q", "agent", "B?", "", buttons=[talkchat.button("opt:o", "Oak"), talkchat.button("notyet", "Not yet")])
    assert talkchat.match_typed([a, b], "not yet")[0]["id"] == "next:b:q"
    assert talkchat.match_typed([a, b], "xe")[0]["id"] == "take:a:q"


# ---- a question with a draft: the person types the change ----------------------------------------------------------------------

def test_an_offer_with_a_brief_says_the_brief_and_how_to_change_it(page, monkeypatch):
    put_turn(page.copy, **{"for": ["jonathan"]},
             offer={"part": "choice-jonathan-laptoplink", "laptop": "jonathan", "line": "Hand “Laptop link” to jonathan's laptop.", "brief": "Build it."})
    m = by_id(feed(page), "you", f"{TURN}:handout")
    assert m["text"] == "Hand “Laptop link” to jonathan's laptop. Reply with hand it over, or brief: and your own words."
    assert m["note"] == "Brief for the helper: Build it."   # the draft is said in words, there is no box to show it


def test_brief_colon_and_words_replaces_the_draft_and_hands_it_over(page, monkeypatch):
    put_turn(page.copy, **{"for": ["jonathan"]},
             offer={"part": "choice-jonathan-laptoplink", "laptop": "jonathan", "line": "Hand “Laptop link” to jonathan's laptop.", "brief": "Build it."})
    seen = []
    monkeypatch.setattr("gatekeeper.talkwrites.handout.record", lambda *a, **k: seen.append((a[1:3], k)) or "handout-jonathan-0123456789abcdef")
    status, body = say(page, "Brief: My own brief.", everyone=False)
    assert status == 202 and body["replied"] is True, body
    assert seen == [(("choice-jonathan-laptoplink", "jonathan"), {"by": "jonathan", "replaces": None, "brief": "My own brief."})]
    assert by_id(feed(page), "you", f"{TURN}:handout")["buttons"] == []   # used once
    assert mine(feed(page), "you")[-1] == "Brief: My own brief."


def test_hand_it_over_typed_hands_the_draft_as_it_is(page, monkeypatch):
    put_turn(page.copy, **{"for": ["jonathan"]},
             offer={"part": "choice-jonathan-laptoplink", "laptop": "jonathan", "line": "Hand “Laptop link” to jonathan's laptop.", "brief": "Build it."})
    seen = []
    monkeypatch.setattr("gatekeeper.talkwrites.handout.record", lambda *a, **k: seen.append((a[1:3], k)) or "handout-jonathan-0123456789abcdef")
    status, body = say(page, "hand it over", everyone=False)
    assert status == 202 and body["replied"] is True, body
    assert seen and seen[0][1]["brief"] == "Build it."


def test_message_colon_and_words_sends_the_new_words_to_the_agent(page, monkeypatch):
    put_turn(page.copy, **{"for": ["jonathan"]}, message_offer={"agent": "agent-matthew-codex1", "name": "matthew-codex-1", "words": "Check"})
    m = by_id(feed(page), "you", f"{TURN}:message")
    assert m["text"] == "matthew-codex-1: Check. Reply with send to matthew-codex-1, or message: and your own words."
    sent = []
    monkeypatch.setattr("gatekeeper.talkwrites.talkrecords.record_message",
                        lambda root, agent, words, by, turn: sent.append((agent, words, by, turn)) or "message-jonathan-0123456789abcdef")
    status, body = say(page, "message:   Check it twice  ", everyone=False)
    assert status == 202 and body["replied"] is True, body
    assert sent == [("agent-matthew-codex1", "Check it twice", "jonathan", TURN)]


def test_a_typed_question_that_is_no_answer_word_does_not_replace_a_draft(page, monkeypatch):
    put_turn(page.copy, **{"for": ["jonathan"]},
             offer={"part": "choice-jonathan-laptoplink", "laptop": "jonathan", "line": "Hand “Laptop link” to jonathan's laptop.", "brief": "Build it."})
    seen = []
    monkeypatch.setattr("gatekeeper.talkwrites.handout.record", lambda *a, **k: seen.append(a) or "x")
    status, body = say(page, "What would this change?", everyone=False)
    assert "replied" not in body and seen == []


# ---- the news: no buttons, one link to the demo, a link to a report -------------------------------------------------------------

LINES = [{"id": "a", "line": "Keyboard row was added.", "at": "2026-11-28T11:00:00Z", "check": "", "shown": False},
         {"id": "b", "line": "Laptop link was changed.", "at": "2026-11-28T11:01:00Z", "check": "All worked.", "shown": True},
         {"id": "c", "line": "Pins was changed.", "at": "2026-11-28T11:02:00Z", "check": "All worked.", "shown": True},
         {"id": "d", "line": "Groundwork was kept.", "at": "2026-11-28T11:03:00Z"}]


def test_no_news_line_has_an_open_the_demo_or_a_later_button_and_the_demo_is_linked_once():
    out = talkchat._live_news({"lines": LINES}, [])
    assert all(m["buttons"] == [] for m in out)
    assert {m["id"]: m.get("link") for m in out} == {"news:a": None, "news:b": {"label": "Open the demo", "href": "#/demo"}, "news:c": None, "news:d": None}


def test_a_line_already_set_aside_stays_set_aside_and_the_link_goes_to_the_next_line():
    out = talkchat._live_news({"lines": LINES}, ["b"])
    assert [m["id"] for m in out] == ["news:a", "news:c", "news:d"]
    assert [m["id"] for m in out if m.get("link")] == ["news:c"]


def test_a_demo_already_linked_in_a_kept_line_is_not_linked_again():
    kept = [{"id": "news:b", "at": "2026-11-28T11:01:00Z", "text": "Laptop link was changed.", "note": "", "buttons": [],
             "link": {"label": "Open the demo", "href": "#/demo"}}]
    out = talkchat.news_messages({"lines": LINES}, [], kept)
    assert [m["id"] for m in out if m.get("link")] == ["news:b"]
    assert all(m["buttons"] == [] for m in out)


def test_a_line_kept_with_the_old_buttons_reads_as_a_link_and_a_set_aside_button_is_dropped():
    kept = [{"id": "news:b", "at": "2026-11-28T11:01:00Z", "text": "Laptop link was changed.", "note": "",
             "buttons": [{"id": "demo", "label": "Open the demo", "kind": "open", "href": "#/demo"}, {"id": "later", "label": "Later", "kind": "reply", "href": ""}]}]
    out = talkchat.news_messages({"lines": LINES[:1]}, [], kept)
    old = next(m for m in out if m["id"] == "news:b")
    assert old["buttons"] == [] and old["link"] == {"label": "Open the demo", "href": "#/demo"}
    again = talkchat.news_messages({"lines": LINES[2:3]}, [], kept)
    assert [m["id"] for m in again if m.get("link")] == ["news:b"]   # the demo was linked in the kept line already


def test_a_part_report_line_carries_a_link_the_chat_opens_itself():
    line = {"id": "report:partreport-jonathan-0123456789abcdef", "line": "Keyboard row is done.", "at": "2026-11-28T11:00:00Z", "check": "",
            "shown": False, "report": "partreport-jonathan-0123456789abcdef"}
    [m] = talkchat._live_news({"lines": [line]}, [])
    assert m["buttons"] == [] and m["link"] == {"label": "Open the report", "href": "", "report": "partreport-jonathan-0123456789abcdef"}
    state = talkchat.empty_state()
    talkchat.keep_news(state, [m], "", "")
    assert state["news"][0]["link"] == m["link"]   # kept with its link


def test_a_kept_line_s_link_survives_the_state_file(tmp_path):
    state = talkchat.empty_state()
    link = {"label": "Open the demo", "href": "#/demo"}
    state["news"] = [{"id": "news:b", "at": "t", "text": "x", "note": "", "buttons": [], "link": link}]
    talkchat.write_state(tmp_path, "jonathan", state)
    assert talkchat.read_state(tmp_path, "jonathan")["news"][0]["link"] == link
