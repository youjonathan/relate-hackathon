"""Where a group of actions sits (src/gatekeeper/talkacts.py, `fold`): above the reply of its own turn, or, for an
action of no reply, with its neighbours in time; and an act of a kind the build does not know."""

from gatekeeper import talkacts
from gatekeeper.talkchat import msg


def act(id_, kind, at, line=None):
    return msg(id_, "agent", line or id_, at, act=talkacts.make(kind, line or id_))


def say(id_, at, text="An answer."):
    return msg(id_, "agent", text, at)


def person(id_, at):
    return msg(id_, "me", "Hello", at, by="jonathan")


def test_a_later_heads_up_is_its_own_group_at_the_end_and_the_earlier_answer_stays_above_it():
    out = talkacts.fold([person("t1:q", "2026-11-28T10:00:00Z"), say("t1:s0", "2026-11-28T10:00:00Z"),
                         act("t2:says", "warned", "2026-11-28T12:00:00Z", "Warned 1 helper")])
    assert [m["id"] for m in out] == ["t1:q", "t1:s0", "acts:t2:says"]
    assert out[2]["summary"] == "Warned 1 helper"


def test_a_reply_with_its_own_hand_off_shows_its_summary_line_above_it():
    out = talkacts.fold([person("t1:q", "2026-11-28T10:00:00Z"), act("t1:handout", "handout", "2026-11-28T10:00:01Z"),
                         say("t1:s0", "2026-11-28T10:00:02Z"), say("t1:s1", "2026-11-28T10:00:02Z"),
                         say("t2:s0", "2026-11-28T11:00:00Z")])
    assert [m["id"] for m in out] == ["t1:q", "acts:t1:handout", "t1:s0", "t1:s1", "t2:s0"]
    assert out[1]["summary"] == "Handed out 1 part"


def test_an_action_after_its_reply_in_time_still_folds_above_that_reply():
    out = talkacts.fold([say("t1:s0", "2026-11-28T10:00:00Z"), act("t1:draft", "drafted", "2026-11-28T10:00:05Z")])
    assert [m["id"] for m in out] == ["acts:t1:draft", "t1:s0"]


def test_two_actions_from_no_turn_next_to_each_other_in_time_make_one_group_and_a_message_between_splits_them():
    out = talkacts.fold([act("handed:a", "handout", "2026-11-28T10:00:00Z"), act("handed:b", "handout", "2026-11-28T10:01:00Z")])
    assert [m["id"] for m in out] == ["acts:handed:a"] and out[0]["summary"] == "Handed out 2 parts"
    out = talkacts.fold([act("handed:a", "handout", "2026-11-28T10:00:00Z"), person("m1", "2026-11-28T10:02:00Z"),
                         act("handed:b", "handout", "2026-11-28T10:03:00Z")])
    assert [m["id"] for m in out] == ["acts:handed:a", "m1", "acts:handed:b"]


def test_an_act_of_a_kind_nobody_knows_is_one_thing_done_and_does_not_break_the_chat():
    m = msg("x:1", "agent", "Checked.", "2026-11-28T10:00:00Z", act={"kind": "checked", "line": "Checked the plan"})
    assert talkacts.act_of(m)["kind"] == "did"
    out = talkacts.fold([m])
    assert out[0]["summary"] == "Did 1 thing"
