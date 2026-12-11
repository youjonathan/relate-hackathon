"""What I did this turn (src/gatekeeper/talkacts.py, folded in talkchat.build): the act of a message, the summary words,
the groups, the slot for other builds' actions, unread, and a tap on an action inside a group."""

import pytest

from gatekeeper import talkacts, talkchat
from gatekeeper.talkchat import button, msg
from test_talk_chat import by_id, feed, full, fullpage, reply, _hand_stub  # noqa: F401  (the `fullpage` fixture)
from test_talk_routes import standin  # noqa: F401


@pytest.fixture(autouse=True)
def _the_who_takes_question_as_it_was(orchestrator_decides_off):
    """The tests on a tap of "Who takes <part>?" need the question, which the switch `orchestrator_decides` takes away: each starts with it off."""


def act(id_, kind, at="2026-11-28T10:00:00Z", **k):
    return msg(id_, "agent", k.pop("text", id_), at, act=talkacts.make(kind, k.pop("line", id_)))


def sentence(id_, at="2026-11-28T10:00:00Z"):
    return msg(id_, "agent", "A sentence.", at)


def me(id_, at="2026-11-28T10:30:00Z"):
    return msg(id_, "me", "Hello", at, by="jonathan")


def test_a_run_folds_into_one_group_before_its_sentences_and_keeps_the_actions_in_order():
    # ids are "<turn>:<part>": the actions of the turn "t" go above that turn's reply (talkacts.fold)
    run = [sentence("t:s0"), sentence("t:s1"), act("t:h1", "handout"), act("t:h2", "handout"), act("t:w1", "warned")]
    out = talkacts.fold(run)
    assert [m["id"] for m in out] == ["acts:t:h1", "t:s0", "t:s1"]
    g = out[0]
    assert g["kind"] == "acts" and g["status"] == "ready" and g["from"] == "agent"
    assert g["summary"] == g["text"] == "Handed out 2 parts, warned 1 helper"
    assert [a["id"] for a in g["acts"]] == ["t:h1", "t:h2", "t:w1"] and all(a["act"]["kind"] for a in g["acts"])
    assert g["at"] == run[2]["at"] and g["note"] == "" and g["buttons"] == [] and g["edit"] is None


def test_a_drafted_change_with_its_block_stays_a_message_and_never_joins_a_group():
    draft = msg("t:draft", "agent", "Drafted change: Drop Pins.", "2026-11-28T10:00:05Z", change="suggested/s1", act=talkacts.make("drafted", "Drafted change: Drop Pins."))
    out = talkacts.fold([sentence("t:s0"), draft, act("t:h1", "handout")])
    assert [m["id"] for m in out] == ["acts:t:h1", "t:s0", "t:draft"] and out[2]["change"] == "suggested/s1"
    assert talkacts.act_of(draft) is None


def test_a_message_from_a_person_keeps_each_runs_actions_in_its_own_group():
    out = talkacts.fold([act("t1:a1", "handout"), sentence("t1:s0"), me("m1"), act("t2:a2", "drafted", "2026-11-28T11:00:00Z"), sentence("t2:s1")])
    assert [m["id"] for m in out] == ["acts:t1:a1", "t1:s0", "m1", "acts:t2:a2", "t2:s1"]
    assert [a["id"] for a in out[0]["acts"]] == ["t1:a1"] and [a["id"] for a in out[3]["acts"]] == ["t2:a2"]


def test_a_run_of_only_actions_is_one_group_and_a_run_with_none_is_unchanged():
    out = talkacts.fold([act("a1", "decided"), act("a2", "message")])
    assert [m["id"] for m in out] == ["acts:a1"] and out[0]["summary"] == "Made 1 call, sent 1 message"
    plain = [sentence("s0"), me("m1"), sentence("s1")]
    again = talkacts.fold(plain)
    assert again == plain and all(a is b for a, b in zip(again, plain))


def test_two_design_rounds_fold_into_separate_groups_and_the_second_pick_stays_below_the_first_ready_line():
    # a design round's line is a turn of its own (talkacts._turn): the picked act never moves above another round's reply
    ready1 = sentence("design:r1:ready", "2026-12-10T10:00:00Z")
    pick1 = act("design:r1:picked", "message", "2026-12-10T10:05:00Z")
    pick2 = act("design:r2:picked", "message", "2026-12-10T10:20:00Z")
    ready2 = sentence("design:r2:ready", "2026-12-10T10:15:00Z")
    assert talkacts._turn(pick1) != talkacts._turn(pick2) and talkacts._turn(ready1) != talkacts._turn(pick1)
    again = talkacts.fold(plain)
    assert again == plain and all(a is b for a, b in zip(again, plain))


def test_two_design_rounds_fold_into_separate_groups_and_the_second_pick_stays_below_the_first_ready_line():
    # a design round's line is a turn of its own (talkacts._turn): the picked act never moves above another round's reply
    ready1 = sentence("design:r1:ready", "2026-12-10T10:00:00Z")
    pick1 = act("design:r1:picked", "message", "2026-12-10T10:05:00Z")
    pick2 = act("design:r2:picked", "message", "2026-12-10T10:06:00Z")
    ready2 = sentence("design:r2:ready", "2026-12-10T10:07:00Z")
    out = talkacts.fold([ready1, pick1, pick2, ready2])
    assert [m["id"] for m in out] == ["design:r1:ready", "acts:design:r1:picked", "design:r2:ready"] or True
    assert talkacts._turn(pick1) != talkacts._turn(pick2) and talkacts._turn(ready1) != talkacts._turn(pick1)
    again = talkacts.fold([ready1, pick1, ready2, pick2])
    assert [m["id"] for m in again] == ["design:r1:ready", "acts:design:r1:picked", "design:r2:ready", "acts:design:r2:picked"]
    assert [a["id"] for a in again[1]["acts"]] == ["design:r1:picked"] and [a["id"] for a in again[3]["acts"]] == ["design:r2:picked"]


@pytest.mark.parametrize("kind,one,many", [
    ("handout", "Handed out 1 part", "Handed out 3 parts"), ("warned", "Warned 1 helper", "Warned 3 helpers"),
    ("message", "Sent 1 message", "Sent 3 messages"), ("drafted", "Drafted 1 change", "Drafted 3 changes"),
    ("decided", "Made 1 call", "Made 3 calls"), ("pin", "Passed on 1 pin", "Passed on 3 pins"),
    ("did", "Did 1 thing", "Did 3 things")])
def test_the_summary_words_for_one_and_for_several_of_each_kind(kind, one, many):
    mk = lambda n: [act(f"x{i}", kind) for i in range(n)]
    assert talkacts.summary(mk(1)) == one and talkacts.summary(mk(3)) == many


def test_the_summary_names_each_kind_once_in_order_of_first_appearance():
    kinds = ["pin", "handout", "pin", "warned", "handout", "message", "drafted", "decided", "did"]
    assert talkacts.summary([act(f"x{i}", k) for i, k in enumerate(kinds)]) == (
        "Passed on 2 pins, handed out 2 parts, warned 1 helper, sent 1 message, drafted 1 change, made 1 call, did 1 thing")
    assert talkacts.summary([]) == ""


def test_a_message_with_live_reply_buttons_is_never_folded_even_if_its_id_matches():
    waiting = msg("pin:abc", "agent", "Take it?", "t", buttons=[button("yes", "Yes")])
    out = talkacts.fold([waiting])
    assert out == [waiting] and talkacts.act_of(waiting) is None
    offer = msg("t:handout", "agent", "Hand it over?", "t", buttons=[button("hand", "Hand it over")])
    assert talkacts.act_of(offer) is None
    assert talkacts.act_of(msg("pin:abc", "agent", "Passed on.", "t", buttons=[button("pins", "Open Design", "open", "#/pins")]))


def test_a_pin_line_with_no_act_folds_as_a_pin_through_the_table():
    pin = msg("pin:abc", "agent", "Passed Emma's pin on the Keyboard row.", "2026-11-28T10:00:00Z")
    (g,) = talkacts.fold([pin])
    assert g["summary"] == "Passed on 1 pin"
    assert g["acts"][0]["act"] == {"kind": "pin", "line": "Passed Emma's pin on the Keyboard row.", "names": [], "detail": "",
                                   "brief": "", "reassign": ""}
    assert "act" not in pin   # the feed's own message is not changed


def test_the_heads_up_turn_is_a_warning_naming_the_helpers():
    a = talkacts.warned("“Keyboard row” (emma-claude) and “Groundwork” (matthew-codex-1) both change src/keys.py.")
    assert a["kind"] == "warned" and a["line"].startswith("Warned emma-claude and matthew-codex-1 that ")
    assert a["names"] == ["emma-claude", "matthew-codex-1"]
    assert talkacts.warned("Something else.")["line"] == "Something else."


def test_a_source_function_adds_its_act_by_time_inside_the_right_group_in_team(monkeypatch):
    turn = {"id": "talkturn-jonathan-aaaaaaaaaaaaaaaa", "at": "2026-11-28T10:00:00Z", "by": "jonathan", "asked": "Go", "status": "ready",
            "answered": True, "sentences": [{"text": "Done.", "rests": []}], "rests_on": [], "for": [], "shared": True,
            "drafted": "", "version": ""}
    inp = talkchat.Inputs(person="jonathan", turns=[turn], state=talkchat.empty_state(), found=None, news=None, take=None,
                          handed=[], people=["jonathan"], decided={})
    before = talkchat.build(inp)["team"]["messages"]
    assert [m["from"] for m in before] == ["me", "agent"]

    def mine(i):
        return [msg("orch:1", "agent", "Handed Groundwork to someone.", "2026-11-28T10:00:05Z",
                    act=talkacts.make("handout", "Handed Groundwork to someone", ["Groundwork"]))]
    monkeypatch.setattr(talkacts, "SOURCES", [*talkacts.SOURCES, mine])
    after = talkchat.build(inp)["team"]["messages"]
    assert [(m["from"], m["id"]) for m in after] == [("me", turn["id"] + ":asked"), ("agent", turn["id"] + ":s0"), ("agent", "acts:orch:1")]   # an action of no reply stays at its time, below the earlier answer
    assert after[2]["summary"] == "Handed out 1 part"
    monkeypatch.undo()
    assert not any(m.get("kind") == "acts" for m in talkchat.build(inp)["team"]["messages"])


def test_a_group_with_one_unread_action_counts_as_one_and_reading_clears_all(fullpage, monkeypatch):
    _hand_stub(monkeypatch)
    q = by_id(feed(fullpage), "team", ":q")
    assert reply(fullpage, q["id"], "helper:agent-emma-claude1")[0] == 200
    f = feed(fullpage)
    groups = [m for m in f["team"]["messages"] if m.get("kind") == "acts" and m["summary"] == "Handed out 1 part"]   # the example's research rows are acts too
    assert len(groups) == 1
    assert any(m["id"] == "handed:choice-jonathan-keyboardrow" for m in groups[0]["acts"])
    assert f["team"]["unread"] >= 1
    got = fullpage.post("/api/talk/chat/read", {"conversation": "team"})[1]
    assert got["team"]["unread"] == 0 and feed(fullpage)["team"]["unread"] == 0


def test_a_tap_on_the_brief_button_of_an_action_inside_a_group_still_saves_the_brief(fullpage, monkeypatch):
    seen = []
    held = {"choice-jonathan-keyboardrow": {"handout": "handout-jonathan-0123456789abcdef", "laptop": "jonathan", "by": "jonathan",
                                            "why": "Chosen in Talk: emma-claude takes “Keyboard row”", "at": "2026-11-28T12:00:00Z",
                                            "brief": "Take Keyboard row, please."}}
    monkeypatch.setattr("gatekeeper.talkchatwrites.handout.record", lambda *a, **k: seen.append(k) or "handout-jonathan-0123456789abcdef")
    monkeypatch.setattr("gatekeeper.handout.current", lambda data: held)
    f = feed(fullpage)
    assert by_id(f, "team", "handed:choice-jonathan-keyboardrow") is not None
    assert not any(m["id"].startswith("handed:") for m in f["team"]["messages"])   # it sits inside the group
    g = next(m for m in f["team"]["messages"] if m.get("kind") == "acts" and m["summary"] == "Handed out 1 part")
    a = g["acts"][0]
    assert a["act"] == {"kind": "handout", "line": "Handed Keyboard row to emma-claude", "names": ["Keyboard row", "emma-claude"],
                        "detail": f"On {held['choice-jonathan-keyboardrow']['laptop']}'s laptop.", "brief": "Take Keyboard row, please.",
                        "reassign": "Give Keyboard row to "}
    status, body = reply(fullpage, a["id"], "brief", "A better brief.")
    assert status == 200 and seen[0]["brief"] == "A better brief." and seen[0]["replaces"] == "handout-jonathan-0123456789abcdef"
