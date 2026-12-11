"""A scoring line (a judgment or mixed line) is never Talk's item (docs/talk.md): `talknext.next_thing` leaves it out of the
item, the count of the rest and the list, and `talkchat.queue_item` makes no message from one."""

from gatekeeper import talkchat, talknext
from test_talknext import NOBODY, FakeData, item


def judgment(id_="judgment:l1:", at="2026-12-06T09:00:00Z"):
    return {**item(id_, "judgment", at), "line": {"id": "l1", "name": "Usefulness", "kind": "judgment"}}


def test_a_waiting_judgment_line_and_another_item_talks_item_is_the_other_one_and_more_does_not_count_the_line():
    items = [judgment(), item("local-note:n1", "local-note", "2026-12-06T10:00:00Z")]
    found = talknext.next_thing(FakeData(items), "jonathan", NOBODY)
    assert found["item"]["id"] == "local-note:n1" and found["more"] == 0
    assert [i["id"] for i in found["items"]] == ["local-note:n1"]


def test_with_only_a_judgment_line_talk_has_no_item_and_nothing_waits():
    found = talknext.next_thing(FakeData([judgment(), judgment("judgment:l2:")]), "jonathan", NOBODY)
    assert found["item"] is None and found["more"] == 0 and found["items"] == []


def test_queue_item_makes_nothing_from_a_judgment_item_and_the_chat_carries_no_judge():
    line = judgment()
    found = {"item": {**line, "key": line["id"]}, "more": 0, "happened": "", "for": [], "question": None, "items": []}
    inp = talkchat.Inputs(person="jonathan", turns=[], state=talkchat.empty_state(), found=found, news=None, take=None,
                          handed=[], people=["jonathan"], decided={"count": 0})
    assert talkchat.queue_item(inp) is None
    feed = talkchat.build(inp)
    for conv in ("team", "you"):
        for m in feed[conv]["messages"]:
            assert "judge" not in m and "Your view on" not in m["text"]
