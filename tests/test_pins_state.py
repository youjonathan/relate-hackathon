"""Pins, the state a pin is read in (src/gatekeeper/pinstate.py, docs/pins.md "GET /api/pins"): open, heard, done and won't
do, the order pins come in, who has heard each one, the count per part and the "done?" offer, which needs a hearing and then
work that changed files for the pin's part. Real copies with `up` running."""

import time

import pytest

from gatekeeper import hooks, pins
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN
from test_hooks import CHOICE_DRAG, CHOICE_MATCH
from test_pins_records import (PERSON, a_picture, make, pin_body, read, running, take)  # noqa: F401  (fixtures)
from test_talk_messages_records import CLOUD_AGENT, LAPTOP_AGENT, world  # noqa: F401  (fixtures)


def only(world, pin):
    return next(p for p in read(world)["pins"] if p["id"] == pin)


def test_a_pin_sent_to_one_helper_reads_heard_once_they_heard_it(world, running):
    pin = make(world, pin_body(a_picture(world), to=[CLOUD_AGENT]))["pin"]
    assert only(world, pin)["state"] == "open"
    pins.record_heard(world.laptop, agent=LAPTOP_AGENT, pin=pin)
    seen = only(world, pin)
    assert seen["state"] == "open"   # the cloud helper has not heard it yet
    by_agent = {t["agent"]: t for t in seen["to"]}
    assert [(a, by_agent[a]["heard"]) for a in (LAPTOP_AGENT, CLOUD_AGENT)] == [(LAPTOP_AGENT, True), (CLOUD_AGENT, False)]
    assert by_agent[LAPTOP_AGENT]["heard_at"].endswith("Z") and by_agent[CLOUD_AGENT]["heard_at"] is None
    pins.record_heard(world.laptop, agent=CLOUD_AGENT, pin=pin)
    assert only(world, pin)["state"] == "heard"


def test_a_pin_sent_to_no_one_stays_open(world, running):
    pin = make(world, pin_body(a_picture(world), parts=[]))["pin"]
    assert only(world, pin)["to"] == [] and only(world, pin)["state"] == "open"


def test_the_newest_state_is_in_force_and_open_again_reads_open_or_heard(world, running):
    pin = make(world, pin_body(a_picture(world)))["pin"]
    pins.record_heard(world.laptop, agent=LAPTOP_AGENT, pin=pin)
    assert only(world, pin)["state"] == "heard"
    pins.record_state(world.laptop, pin=pin, state="done", by=PERSON)
    assert only(world, pin)["state"] == "done"
    time.sleep(1.1)
    pins.record_state(world.laptop, pin=pin, state="wont", by=PERSON)
    assert only(world, pin)["state"] == "wont"
    time.sleep(1.1)
    pins.record_state(world.laptop, pin=pin, state="open", by=PERSON)
    assert only(world, pin)["state"] == "heard"   # reopened and everyone it went to had heard it


def test_two_states_in_the_same_second_go_by_the_order_they_were_written(world, running):
    pin = make(world, pin_body(a_picture(world)))["pin"]
    for state in ("done", "open", "wont", "done", "wont"):   # ids are random, so only the log order can settle these
        pins.record_state(world.laptop, pin=pin, state=state, by=PERSON)
    assert only(world, pin)["state"] == "wont"
    pins.record_state(world.laptop, pin=pin, state="done", by=PERSON)
    assert only(world, pin)["state"] == "done"


def test_pins_come_open_first_then_done_then_wont_each_newest_first(world, running):
    pic = a_picture(world)
    ids = []
    for words in ("first", "second", "third", "fourth", "fifth"):
        ids.append(make(world, pin_body(pic, words=words))["pin"])
        time.sleep(1.1)
    first, second, third, fourth, fifth = ids
    pins.record_state(world.laptop, pin=first, state="wont", by=PERSON)
    pins.record_state(world.laptop, pin=second, state="done", by=PERSON)
    pins.record_state(world.laptop, pin=fourth, state="done", by=PERSON)
    got = read(world)["pins"]
    assert [p["id"] for p in got] == [fifth, third, fourth, second, first]
    assert [p["state"] for p in got] == ["open", "open", "done", "done", "wont"]
    assert [p["n"] for p in got] == [5, 3, 4, 2, 1]


def test_counts_hold_open_and_heard_pins_per_part_and_leave_out_done_and_wont(world, running):
    pic = a_picture(world)
    a, b, c, d = (make(world, pin_body(pic))["pin"] for _ in range(4))
    e = make(world, pin_body(pic, parts=[CHOICE_DRAG, CHOICE_MATCH]))["pin"]
    pins.record_heard(world.laptop, agent=LAPTOP_AGENT, pin=a)
    pins.record_state(world.laptop, pin=c, state="done", by=PERSON)
    pins.record_state(world.laptop, pin=d, state="wont", by=PERSON)
    assert read(world)["counts"] == {CHOICE_MATCH: 3, CHOICE_DRAG: 1}   # a (heard), b, e; and e on the copy alerts too
    assert b and e


def test_offer_done_needs_a_hearing_and_later_work_that_changed_files_for_the_part(world, running):
    pin = make(world, pin_body(a_picture(world)))["pin"]
    # work that changed files, taken before the hearing: not an offer
    take(running, LAPTOP_AGENT, "work-laptop-before", CHOICE_MATCH, "src/before.py")
    assert only(world, pin)["offer_done"] is False
    time.sleep(1.1)
    pins.record_heard(world.laptop, agent=LAPTOP_AGENT, pin=pin)
    assert only(world, pin)["offer_done"] is False   # heard, no later work
    time.sleep(1.1)
    take(running, LAPTOP_AGENT, "work-laptop-nofiles", CHOICE_MATCH)
    assert only(world, pin)["offer_done"] is False   # later work, no file changed
    take(running, LAPTOP_AGENT, "work-laptop-elsewhere", CHOICE_DRAG, "src/elsewhere.py")
    assert only(world, pin)["offer_done"] is False   # files changed, for another part
    take(running, CLOUD_AGENT, "work-laptop-cloudone", CHOICE_MATCH, "src/cloud.py")
    assert only(world, pin)["offer_done"] is False   # the helper the pin went to is the one that counts
    take(running, LAPTOP_AGENT, "work-laptop-after", CHOICE_MATCH, "src/after.py")
    assert only(world, pin)["offer_done"] is True
    # one tap confirms it: done and wont offer nothing more
    pins.record_state(world.laptop, pin=pin, state="done", by=PERSON)
    assert only(world, pin)["offer_done"] is False and only(world, pin)["state"] == "done"


def changed(up, work, path):
    """A file changed under a Work already taken, as the hooks write it: the file, then the Work's CHANGED link to it."""
    fid = hooks.named_id(up.root, "File", path)
    for step in ({"action": "add_if_absent", "kind": "File", "fields": {"path": path}},
                 {"action": "add_link", "link": "CHANGED", "from_id": work, "to_id": fid}):
        assert up.submit(step)["outcome"]["outcome"] == "accepted", step


def test_offer_done_counts_a_file_changed_after_the_hearing_in_work_taken_before_the_pin(world, running):
    take(running, LAPTOP_AGENT, "work-laptop-early", CHOICE_MATCH)   # taken at the start, before the pin
    time.sleep(1.1)
    pin = make(world, pin_body(a_picture(world)))["pin"]
    changed(running, "work-laptop-early", "src/before.py")   # changed before the hearing
    time.sleep(1.1)
    pins.record_heard(world.laptop, agent=LAPTOP_AGENT, pin=pin)
    assert only(world, pin)["offer_done"] is False
    time.sleep(1.1)
    changed(running, "work-laptop-early", "src/keyboard.py")   # changed after the hearing, the same Work
    assert only(world, pin)["offer_done"] is True


def test_offer_done_is_false_for_a_pin_that_was_never_heard(world, running):
    pin = make(world, pin_body(a_picture(world)))["pin"]
    take(running, LAPTOP_AGENT, "work-laptop-after", CHOICE_MATCH, "src/after.py")
    assert only(world, pin)["offer_done"] is False
