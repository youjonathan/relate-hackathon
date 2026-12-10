"""The next part for this laptop (`gatekeeper.overnight.takenext`): the open list, the laptops taking work, files first and a
hand-off already made, on two real copies with stand-in records only. No helper process, no model, no browser.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import time
from datetime import datetime, timedelta, timezone

import pytest

from gatekeeper import handout, taking
from gatekeeper.overnight import layout, plan, takenext
from gatekeeper.pagedata import PageData
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, C, first
from test_handout_records import items_of, sync_all, two_copies, world  # noqa: F401  (the `world` fixture)
from test_hooks import sign

EMMA = "Emma"
FAR = "2099-01-01T00:00:00Z"
PAST = "2020-01-01T00:00:00Z"
NOW = datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc)
A_AGENT, B_AGENT = "agent-laptop-00000000000000a1", "agent-cloud-00000000000000b1"
ADDS = [("choice-laptop-calendar", "version-laptop-v1", "Calendar view"),
        ("choice-laptop-signin", "version-laptop-v1", "Google sign-in"),
        ("choice-laptop-drag", "version-laptop-v1", "Drag-to-swap"),
        ("choice-laptop-matching", "version-laptop-v1", "Shift tables"),
        ("choice-laptop-texts", "version-laptop-v1", "Texts")]
CAL, SIGNIN, DRAG, MATCH, TEXTS = (a[0] for a in ADDS)


def tonight(**kw):
    t = {"running": set(), "finished": set(), "merged": set(), "skipped": set()}
    t.update(kw)
    return t


def make_plan(root, needs=None):
    """The plan of five parts as the runner reads it; `needs` is {part: [needed parts]}."""
    the_plan = plan.read_plan(root)
    for p in the_plan["parts"]:
        p["needs"] = (needs or {}).get(p["id"], [])
    return the_plan


def two_with_five(world, ups):
    """Two running copies whose plan holds five top parts in a known order."""
    up = ups(world.laptop, world.shared, L, every="30").ready()
    sign(world, up, first(adds=ADDS))
    cloud = ups(world.cloud, world.shared, C, every="30").ready()
    assert cloud.submit({"action": "add_item", "kind": "Agent", "item_id": "agent-cloud-1",
                         "fields": {"name": "cloud helper", "tool": "claude-code"}})["outcome"]["outcome"] == "accepted"
    sync_all(world, up, cloud)
    return (ups(world.laptop, world.shared, L, every="30").ready(),
            ups(world.cloud, world.shared, C, every="30").ready())


def restart(world, ups, *running):
    sync_all(world, *running)
    return (ups(world.laptop, world.shared, L, every="30").ready(),
            ups(world.cloud, world.shared, C, every="30").ready())


def both_taking(world, until_b=FAR):
    taking.record(world.laptop, FAR, 3, 3)
    taking.record(world.cloud, until_b, 3, 3)


def reading(root, fn):
    data = PageData(root)
    try:
        return fn(data)
    finally:
        data.close()


def order(root):
    return [p["id"] for p in plan.read_plan(root)["parts"]]


# ---- the open list ------------------------------------------------------------------------------

def test_the_open_list_is_in_plan_order_and_leaves_out_held_handed_and_waiting_parts(world, ups):
    two_with_five(world, ups)
    ids = order(world.laptop)
    assert sorted(ids) == sorted([CAL, SIGNIN, DRAG, MATCH, TEXTS])
    waits, held_part, handed = ids[1], ids[2], ids[3]
    the_plan = make_plan(world.laptop, {waits: [ids[0]]})
    for p in the_plan["parts"]:
        if p["id"] == held_part:
            p["taken_by"] = {"session": "other", "agent": B_AGENT, "program": "claude"}
    handout.record(world.laptop, handed, "cloud", "chosen")
    held = reading(world.laptop, handout.current)
    assert takenext.open_parts(the_plan, tonight(), held) == [ids[0], ids[4]]   # the need is not merged yet
    assert takenext.open_parts(the_plan, tonight(merged={ids[0]}, finished={ids[0]}), held) == [waits, ids[4]]
    assert takenext.open_parts(the_plan, tonight(running={ids[4]}), held) == [ids[0]]


# ---- the laptops --------------------------------------------------------------------------------

def test_a_laptop_with_no_live_taking_is_not_in_laptops_and_one_whose_until_is_now_drops_out(world, ups):
    up_a, up_b = two_with_five(world, ups)
    the_plan = make_plan(world.laptop)

    def who():
        return reading(world.laptop, lambda d: sorted(takenext.laptops(d, the_plan, "laptop", [], NOW, world.laptop)))
    assert who() == ["laptop"]   # this laptop always, taking or not
    both_taking(world)
    up_a, up_b = restart(world, ups, up_a, up_b)
    assert who() == ["cloud", "laptop"]
    got = reading(world.laptop, lambda d: takenext.laptops(d, the_plan, "laptop", [CAL], NOW, world.laptop))
    assert got["laptop"] == {"room": "unknown", "left": None, "holds": [CAL], "lent": False}
    assert got["cloud"] == {"room": "unknown", "left": None, "holds": [], "lent": False}
    time.sleep(1.1)   # `at` has one-second steps
    taking.record(world.cloud, "2026-12-09T12:00:00Z", 3, 3)   # until exactly now: not later
    up_a, up_b = restart(world, ups, up_a, up_b)
    assert who() == ["laptop"]


def test_a_near_laptop_takes_nothing_with_the_switch_room_on(world, ups, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "room")
    up_a, up_b = two_with_five(world, ups)
    both_taking(world)
    up_a, up_b = restart(world, ups, up_a, up_b)
    rows = [{"copy": "laptop", "tool": "claude", "reading": "near", "left": 3, "at": "2026-12-09T11:00:00Z"},
            {"copy": "cloud", "tool": "claude", "reading": "room", "left": 70, "at": "2026-12-09T11:00:00Z"}]
    monkeypatch.setattr(PageData, "rooms", lambda self: rows)
    got = reading(world.laptop, lambda d: takenext.laptops(d, make_plan(world.laptop), "laptop", [], NOW, world.laptop))
    assert got["laptop"]["room"] == "near" and got["cloud"] == {"room": "room", "left": 70, "holds": [], "lent": False}
    assert takenext.next_for(world.laptop, make_plan(world.laptop), tonight(), [], NOW) is None
    assert items_of(world.laptop) == []
    one = takenext.next_for(world.cloud, make_plan(world.cloud), tonight(), [], NOW)
    assert one["part"]["id"] == order(world.cloud)[0]


# ---- next_for on two copies ---------------------------------------------------------------------

def test_each_copy_gets_a_different_part_in_plan_order_by_rank_and_records_only_its_own(world, ups):
    up_a, up_b = two_with_five(world, ups)
    both_taking(world)
    up_a, up_b = restart(world, ups, up_a, up_b)
    ids = order(world.laptop)
    # both rooms are unknown, so the rank is the copy name: cloud first, laptop second
    one = takenext.next_for(world.laptop, make_plan(world.laptop), tonight(), [], NOW)
    assert one["part"]["id"] == ids[1] and one["by"] == "" and one["brief"] == "" and one["took"] is True
    assert one["handout"].startswith("handout-laptop-")
    assert [(r["part"], r["laptop"], r["by"]) for r in items_of(world.laptop)] == [(ids[1], "laptop", "")]
    assert items_of(world.cloud) == []
    up_a, up_b = restart(world, ups, up_a, up_b)
    two = takenext.next_for(world.cloud, make_plan(world.cloud), tonight(), [], NOW)
    assert two["part"]["id"] == ids[0] and two["handout"].startswith("handout-cloud-")
    assert {(r["part"], r["laptop"], r["by"]) for r in items_of(world.cloud)} == {
        (ids[1], "laptop", ""), (ids[0], "cloud", "")}
    # a second call for the same laptop hands it the part it was already handed, never a new record
    again = takenext.next_for(world.cloud, make_plan(world.cloud), tonight(), [], NOW)
    assert again["part"]["id"] == ids[0] and again["handout"] == two["handout"]
    assert len(items_of(world.cloud)) == 2
    # its run started it: the next part comes
    nxt = takenext.next_for(world.cloud, make_plan(world.cloud), tonight(running={ids[0]}), [ids[0]], NOW)
    assert nxt["part"]["id"] == ids[2]
    assert all(r["laptop"] in ("laptop", "cloud") and (r["laptop"] == "cloud") == (r["id"].startswith("handout-cloud-"))
               for r in items_of(world.cloud))


# ---- files first --------------------------------------------------------------------------------

def seed_work(up, agent, work, part, path):
    ok = lambda r: r["outcome"]["outcome"] == "accepted"
    assert ok(up.submit({"action": "add_item", "kind": "Work", "item_id": work, "fields": {"title": work}}))
    assert ok(up.submit({"action": "add_link", "link": "SERVES", "from_id": work, "to_id": part}))
    if agent:
        assert ok(up.submit({"action": "add_link", "link": "TOOK", "from_id": agent, "to_id": work}))
    assert ok(up.submit({"action": "add_if_absent", "kind": "File", "fields": {"path": path}}))
    fid = f"file-{path}"
    return work


def test_files_first_goes_to_the_laptop_whose_helpers_changed_the_files_and_to_the_one_that_merged_the_need(world, ups):
    up_a, up_b = two_with_five(world, ups)
    ids = order(world.laptop)
    for agent, up in ((B_AGENT, up_b),):
        assert up.submit({"action": "add_item", "kind": "Agent", "item_id": agent,
                          "fields": {"name": "b", "tool": "claude-code"}})["outcome"]["outcome"] == "accepted"
    # b's Agent changed shared.py in work for ids[0]; later work serving ids[3] changed it too
    seed_work(up_b, B_AGENT, "work-cloud-0000000000000001", ids[0], "shared.py")
    seed_work(up_b, None, "work-cloud-0000000000000002", ids[3], "shared.py")
    # the sibling file query reads the link to the File by path
    links = lambda r: r["outcome"]["outcome"] == "accepted"
    fid = reading(world.cloud, lambda d: d._read(lambda: d._rows("MATCH (f:File {path: 'shared.py'}) RETURN f.id AS id")))[0]["id"]
    for work in ("work-cloud-0000000000000001", "work-cloud-0000000000000002"):
        assert links(up_b.submit({"action": "add_link", "link": "CHANGED", "from_id": work, "to_id": fid}))
    both_taking_up = lambda: None
    up_a, up_b = restart(world, ups, up_a, up_b)
    both_taking(world)
    up_a, up_b = restart(world, ups, up_a, up_b)
    the_plan = make_plan(world.laptop, {ids[4]: [ids[2]]})
    got = reading(world.laptop, lambda d: takenext.files_by(d, the_plan, tonight(merged={ids[2]}), "laptop"))
    assert got == {ids[3]: ["cloud"], ids[4]: ["laptop"], ids[0]: ["cloud"]}
    # b asks first and gets the part whose files its helpers changed; ids[0] is first in plan order, b takes it by files too
    one = takenext.next_for(world.cloud, make_plan(world.cloud), tonight(), [], NOW)
    assert one["part"]["id"] == ids[0] and "already changed its files" in one["why"]
    # a, with the need merged tonight, gets the part that needs it
    two = takenext.next_for(world.laptop, the_plan, tonight(merged={ids[2]}, finished={ids[2]}), [], NOW)
    assert two["part"]["id"] == ids[4] and "already changed its files" in two["why"]


# ---- a person's hand-off ------------------------------------------------------------------------

def test_a_persons_handout_to_b_wins_and_b_gets_it_with_its_brief(world, ups):
    up_a, up_b = two_with_five(world, ups)
    both_taking(world)
    up_a, up_b = restart(world, ups, up_a, up_b)
    ids = order(world.laptop)
    handout.record(world.cloud, ids[0], "cloud", "Asked for in Talk", by=EMMA, brief="Build it small.")
    up_a, up_b = restart(world, ups, up_a, up_b)
    one = takenext.next_for(world.laptop, make_plan(world.laptop), tonight(), [], NOW)
    assert one["part"]["id"] == ids[2]   # a never gets the part handed to b (cloud ranks first and takes ids[1])
    assert all(r["part"] != ids[0] for r in items_of(world.laptop) if r["laptop"] == "laptop")
    two = takenext.next_for(world.cloud, make_plan(world.cloud), tonight(), [], NOW)
    assert two["part"]["id"] == ids[0] and two["by"] == EMMA and two["took"] is False and two["brief"] == "Build it small."
    assert two["why"] == "Asked for in Talk"


def test_a_part_with_a_persons_handout_still_waits_for_its_needs(world, ups):
    two_with_five(world, ups)
    ids = order(world.laptop)
    handout.record(world.laptop, ids[1], "laptop", "Asked for in Talk", by=EMMA)
    the_plan = make_plan(world.laptop, {ids[1]: [ids[0]]})
    held = reading(world.laptop, handout.current)
    assert takenext.mine(the_plan, tonight(), held, "laptop") is None
    got = takenext.mine(the_plan, tonight(merged={ids[0]}), held, "laptop")
    assert got["part"]["id"] == ids[1] and got["by"] == EMMA and got["took"] is False


def test_a_persons_handout_comes_before_the_programs(world, ups):
    two_with_five(world, ups)
    ids = order(world.laptop)
    handout.record(world.laptop, ids[0], "laptop", "program chose it")
    handout.record(world.laptop, ids[2], "laptop", "Asked for in Talk", by=EMMA)
    held = reading(world.laptop, handout.current)
    got = takenext.mine(make_plan(world.laptop), tonight(), held, "laptop")
    assert got["part"]["id"] == ids[2]
    got = takenext.mine(make_plan(world.laptop), tonight(running={ids[2]}), held, "laptop")
    assert got["part"]["id"] == ids[0] and got["took"] is True


# ---- fix A: helpers, acted on, lapse, leaves and anything left ----------------------------------

def held_of(handed, **by):
    """A `handout.current`-shaped answer: {part: (laptop, by, at)}."""
    return {part: {"handout": f"handout-x-{n}", "laptop": laptop, "by": who, "why": "w", "at": at, "brief": ""}
            for n, (part, (laptop, who, at)) in enumerate(handed.items())}


def claim(up, root, agent, work, part):
    """What a helper's claim writes: the Agent (once), a Work that SERVES the part and the TOOK link."""
    ok = lambda r: r["outcome"]["outcome"] == "accepted"
    known = reading(root, lambda d: d._read(lambda: d._rows("MATCH (a:Agent {id: '%s'}) RETURN a.id AS id" % agent)))
    if not known:
        assert ok(up.submit({"action": "add_item", "kind": "Agent", "item_id": agent, "fields": {"name": "a", "tool": "claude-code"}}))
    assert ok(up.submit({"action": "add_item", "kind": "Work", "item_id": work, "fields": {"title": work}}))
    assert ok(up.submit({"action": "add_link", "link": "SERVES", "from_id": work, "to_id": part}))
    assert ok(up.submit({"action": "add_link", "link": "TOOK", "from_id": agent, "to_id": work}))


def test_a_laptop_that_says_it_has_no_free_slot_is_not_taking_work_whatever_it_holds(world, ups):
    up_a, up_b = two_with_five(world, ups)
    ids = order(world.laptop)
    the_plan = make_plan(world.laptop)

    def who():
        return reading(world.laptop, lambda d: sorted(takenext.laptops(d, the_plan, "laptop", [ids[1]], NOW, world.laptop)))
    taking.record(world.laptop, FAR, 1, 0)   # this laptop is always in, whatever it says
    taking.record(world.cloud, FAR, 2, 0)
    up_a, up_b = restart(world, ups, up_a, up_b)
    assert who() == ["laptop"]   # the cloud holds nothing, but its own newest record says no slot is free
    time.sleep(1.1)
    taking.record(world.cloud, FAR, 2, 1)   # a helper ended: its newest record says one is free
    up_a, up_b = restart(world, ups, up_a, up_b)
    assert who() == ["cloud", "laptop"]
    the_plan["parts"][0]["taken_by"] = {"session": "other", "agent": B_AGENT, "program": "claude"}
    assert who() == ["cloud", "laptop"]   # `free` is what the laptop publishes: the parts the plan shows it holding do not matter


def test_a_taking_record_with_no_free_falls_back_to_the_parts_held_against_its_helpers(world, ups, monkeypatch):
    two_with_five(world, ups)
    the_plan = make_plan(world.laptop)
    the_plan["parts"][0]["taken_by"] = {"session": "other", "agent": B_AGENT, "program": "claude"}
    rows = [{"copy": "cloud", "until": FAR, "at": "2026-12-09T11:00:00Z", "helpers": 1, "free": None}]
    monkeypatch.setattr(taking, "newest", lambda data: rows)
    assert reading(world.laptop, lambda d: sorted(takenext.laptops(d, the_plan, "laptop", [], NOW, world.laptop))) == ["laptop"]
    rows[0]["helpers"] = 2
    assert reading(world.laptop, lambda d: sorted(takenext.laptops(d, the_plan, "laptop", [], NOW, world.laptop))) == ["cloud", "laptop"]
    rows[0].update(helpers=1, free=1)   # saying so beats the count
    assert reading(world.laptop, lambda d: sorted(takenext.laptops(d, the_plan, "laptop", [], NOW, world.laptop))) == ["cloud", "laptop"]


def test_a_taking_record_with_no_helpers_means_one_slot(world, ups, monkeypatch):
    two_with_five(world, ups)
    the_plan = make_plan(world.laptop)
    the_plan["parts"][0]["taken_by"] = {"session": "other", "agent": B_AGENT, "program": "claude"}
    rows = [{"copy": "cloud", "until": FAR, "at": "2026-12-09T11:00:00Z", "helpers": None, "free": None}]
    monkeypatch.setattr(taking, "newest", lambda data: rows)
    assert reading(world.laptop, lambda d: sorted(takenext.laptops(d, the_plan, "laptop", [], NOW, world.laptop))) == ["laptop"]
    the_plan["parts"][0]["taken_by"] = None
    assert reading(world.laptop, lambda d: sorted(takenext.laptops(d, the_plan, "laptop", [], NOW, world.laptop))) == ["cloud", "laptop"]


def test_acted_on_is_a_helpers_work_at_or_after_the_handouts_time(world, ups):
    up_a, up_b = two_with_five(world, ups)
    ids = order(world.laptop)
    claim(up_a, world.laptop, A_AGENT, "work-laptop-0000000000000001", ids[3])
    time.sleep(1.1)
    old = handout.record(world.laptop, ids[3], "laptop", "program chose it")
    held = reading(world.laptop, handout.current)
    acted = reading(world.laptop, lambda d: takenext.acted_on(d, "laptop"))
    assert [c for c, _ in acted[ids[3]]] == ["laptop"] and acted[ids[3]][0][1] < held[ids[3]]["at"]
    assert not takenext.was_acted(held[ids[3]], ids[3], acted)   # the Work is older than the Handout
    assert takenext.mine(make_plan(world.laptop), tonight(), held, "laptop")["part"]["id"] == ids[3]
    time.sleep(1.1)
    claim(up_a, world.laptop, A_AGENT, "work-laptop-0000000000000002", ids[3])
    acted = reading(world.laptop, lambda d: takenext.acted_on(d, "laptop"))
    assert takenext.was_acted(held[ids[3]], ids[3], acted)
    assert not takenext.was_acted(dict(held[ids[3]], laptop="cloud"), ids[3], acted)   # the work is the laptop's, not the cloud's
    # acted on but never merged (its helper was stopped, failed its tests or ended needing a person): it comes back
    assert takenext.mine(make_plan(world.laptop), tonight(), held, "laptop")["part"]["id"] == ids[3]
    # not the same night: this run's own record of it (running, finished, skipped, merged) keeps it from starting again
    for key in ("running", "finished", "skipped", "merged"):
        assert takenext.mine(make_plan(world.laptop), tonight(**{key: {ids[3]}}), held, "laptop") is None
    # merged by one of this laptop's own runs after the Handout: done for good; merged before it: not
    at = layout.parse_utc(held[ids[3]]["at"])
    assert takenext.mine(make_plan(world.laptop), tonight(), held, "laptop", {ids[3]: at}) is None
    assert takenext.mine(make_plan(world.laptop), tonight(), held, "laptop", {ids[3]: at - timedelta(seconds=1)})["part"]["id"] == ids[3]
    # a person's newer Handout to this laptop is its own record: it is taken afresh
    time.sleep(1.1)
    handout.record(world.laptop, ids[3], "laptop", "Asked for in Talk", by=EMMA, replaces=old)
    held = reading(world.laptop, handout.current)
    got = takenext.mine(make_plan(world.laptop), tonight(), held, "laptop", {ids[3]: at})
    assert got["part"]["id"] == ids[3] and got["by"] == EMMA


def write_run(home, run_id, part, merge_at):
    """A run folder of this laptop's with one helper that worked on `part` (merged at `merge_at`, or not merged)."""
    import json
    helper = home / "overnight" / run_id / "helpers" / "01"
    helper.mkdir(parents=True)
    (home / "overnight" / run_id / "run.json").write_text("{}")
    (helper / "record.json").write_text(json.dumps({"n": 1, "part": {"id": part, "title": part},
                                                    "merge": {"commit": "c", "at": merge_at, "tests_passed": True} if merge_at else None}))


def test_merged_parts_reads_the_run_folders_and_next_for_takes_an_acted_on_part_again_but_not_a_merged_one(world, ups):
    two_with_five(world, ups)
    ids = order(world.laptop)
    taking.record(world.laptop, FAR, 1, 1)
    old = handout.record(world.laptop, ids[0], "laptop", "program chose it")   # night 1's hand-off
    time.sleep(1.1)
    claim_up = ups(world.laptop, world.shared, L, every="30").ready()
    claim(claim_up, world.laptop, A_AGENT, "work-laptop-0000000000000003", ids[0])   # its helper claimed it
    claim_up.stop()
    home = world.laptop.parent
    write_run(home, "20261209-010000", ids[0], None)   # night 1: stopped, never merged
    write_run(home, "20261209-010001", "other-part", "2026-12-09T03:00:00Z")
    got = takenext.merged_parts(home)
    assert set(got) == {"other-part"} and got["other-part"].isoformat().startswith("2026-12-09T03:00:00")
    again = takenext.next_for(world.laptop, make_plan(world.laptop), tonight(), [], NOW)
    assert again["part"]["id"] == ids[0] and again["handout"] == old   # the same Handout, taken again
    write_run(home, "20261209-010002", ids[0], "2099-01-01T00:00:00Z")   # a later night merged it
    nxt = takenext.next_for(world.laptop, make_plan(world.laptop), tonight(), [], NOW)
    assert nxt["part"]["id"] != ids[0]


def test_a_program_handoff_to_a_laptop_that_is_not_taking_work_and_never_acted_lapses():
    ids = ["p1", "p2", "p3", "p4", "p5"]
    the_plan = {"parts": [{"id": i, "title": i, "needs": [], "blocked_by": [], "taken_by": None, "leaf": True} for i in ids]}
    held = held_of({"p1": ("cloud", "", "2026-12-09T10:00:00Z"), "p2": ("cloud", EMMA, "2026-12-09T10:00:00Z"),
                    "p3": ("", EMMA, "2026-12-09T10:00:00Z"), "p4": ("cloud", "", "2026-12-09T10:00:00Z"),
                    "p5": ("laptop", "", "2026-12-09T10:00:00Z")})
    acted = {"p4": [("cloud", "2026-12-09T10:00:05Z")]}
    # cloud is not taking work: its program hand-off p1 lapses; its person's p2 and the take-back p3 hold; p4 was acted on
    assert takenext.open_parts(the_plan, tonight(), held, {"laptop"}, acted) == ["p1"]
    assert takenext.lapsed(held, {"laptop"}, acted) == {"p1": "handout-x-0"}
    assert takenext.open_parts(the_plan, tonight(), held, {"laptop", "cloud"}, acted) == []
    assert takenext.open_parts(the_plan, tonight(), held) == []   # no list of laptops: nothing lapses


def test_a_lapsed_program_handoff_is_handed_again_and_replaced(world, ups):
    two_with_five(world, ups)
    ids = order(world.laptop)
    taking.record(world.laptop, FAR, 1, 1)
    lost = handout.record(world.laptop, ids[0], "cloud", "program chose it")   # cloud never took work
    one = takenext.next_for(world.laptop, make_plan(world.laptop), tonight(), [], NOW)
    assert one["part"]["id"] == ids[0] and one["by"] == "" and one["handout"] != lost
    held = reading(world.laptop, handout.current)
    assert held[ids[0]]["handout"] == one["handout"] and held[ids[0]]["laptop"] == "laptop"
    again = takenext.next_for(world.laptop, make_plan(world.laptop), tonight(), [], NOW)
    assert again["handout"] == one["handout"]   # now its own, handed once


def test_only_leaf_parts_are_open_but_a_persons_handout_of_a_parent_is_returned():
    the_plan = {"parts": [{"id": i, "title": i, "needs": [], "blocked_by": [], "taken_by": None, "leaf": leaf}
                          for i, leaf in (("parent", False), ("child", True))]}
    assert takenext.open_parts(the_plan, tonight(), {}) == ["child"]
    held = held_of({"parent": ("laptop", EMMA, "2026-12-09T10:00:00Z")})
    assert takenext.mine(the_plan, tonight(), held, "laptop")["part"]["id"] == "parent"


def test_anything_left_waits_only_on_what_can_come_back(world, ups):
    up_a, up_b = two_with_five(world, ups)
    ids = order(world.laptop)
    done = tonight(merged=set(ids[1:]), finished=set(ids[1:]))

    def left(the_plan, t=None):
        return takenext.anything_left(world.laptop, the_plan, t or done, [], NOW)
    taking.record(world.laptop, FAR, 1, 1)
    assert left(make_plan(world.laptop))   # ids[0] is open
    assert not left(make_plan(world.laptop), tonight(merged=set(ids), finished=set(ids)))
    assert left(make_plan(world.laptop), tonight(merged=set(ids[1:]), running={ids[0]})) is False   # it runs here: the runner has it
    # claimed by a running session with no Handout: it reopens when that session ends, so the run waits, whichever laptop
    # the session is on and whether or not that laptop is taking work
    held_plan = make_plan(world.laptop)
    held_plan["parts"][0]["taken_by"] = {"session": "other", "agent": B_AGENT, "program": "claude"}
    assert left(held_plan)
    held_plan["parts"][0]["taken_by"] = {"session": "mine", "agent": A_AGENT, "program": "claude"}
    assert left(held_plan)
    held_plan["parts"][0]["taken_by"] = {"session": "old", "agent": B_AGENT, "program": "claude"}
    assert takenext.anything_left(world.laptop, held_plan, dict(done, stale_sessions={"old"}), [], NOW)   # its session is gone: the part is open again
    assert not takenext.anything_left(world.laptop, held_plan, tonight(merged=set(ids), finished=set(ids), stale_sessions={"old"}), [], NOW)
    assert not left(held_plan, tonight(merged=set(ids), finished=set(ids)))   # nothing left in it
    # a Handout in force that hands an unacted part to this laptop
    handout.record(world.laptop, ids[0], "laptop", "Asked for in Talk", by=EMMA)
    assert left(make_plan(world.laptop))
    # a part held under a Handout that another laptop acted on never comes back: not waited for
    taking.record(world.cloud, FAR, 2, 2)
    up_a, up_b = restart(world, ups, up_a, up_b)
    handout.record(world.laptop, ids[1], "cloud", "program chose it")
    all_but = tonight(merged=set(ids[2:]) | {ids[0]}, finished=set(ids[2:]) | {ids[0]})
    assert left(make_plan(world.laptop), all_but)   # a program hand-off to a laptop taking work that has not acted: it may lapse back
    time.sleep(1.1)   # `at` has one-second steps
    claim(up_b, world.cloud, B_AGENT, "work-cloud-0000000000000009", ids[1])   # the cloud's helper acts on it
    up_a, up_b = restart(world, ups, up_a, up_b)
    assert takenext.was_acted(reading(world.laptop, handout.current)[ids[1]], ids[1],
                              reading(world.laptop, lambda d: takenext.acted_on(d, "laptop")))
    assert not left(make_plan(world.laptop), all_but)
    # a person's Handout to another laptop never comes back either
    handout.record(world.laptop, ids[2], "cloud", "Asked for in Talk", by=EMMA)
    assert not left(make_plan(world.laptop), tonight(merged={ids[3], ids[4], ids[0]}, finished={ids[3], ids[4], ids[0]}, skipped={ids[1]}))


# ---- Taking stays off the Graph screen ---------------------------------------------------------

def test_the_graph_leaves_taking_out(world, ups):
    two_with_five(world, ups)
    taking.record(world.laptop, FAR, 3, 3)
    assert reading(world.laptop, taking.newest)
    g = PageData(world.laptop).graph(None)
    assert not [i for i in g["items"] if i["kind"] == "Taking"]
    assert not [e for e in g["links"] if e["link"] == "TAKES"]
    assert "Taking" not in g.get("kinds", []) and "TAKES" not in g.get("links_kinds", [])
