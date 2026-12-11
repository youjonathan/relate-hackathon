"""Lines per sign-in, the overnight run's half (switch `signin_lines`, docs/work-list.md): a sign-in handed `starts` parts in
`STAGGER_MINUTES` minutes takes no new part until the window passes, and a part its own helpers gave back goes back to it
with one line saying so. Real copies and a real `up`, stand-in records only: no helper process, no model, no sign-in read."""

from datetime import datetime, timedelta, timezone

import pytest

from gatekeeper import giveback, signins
from gatekeeper.overnight import takenext
from test_overnight_takenext import make_plan, order, tonight, two_with_five
from test_work_list_handout import A_PERSONAL, A_SCHOOL, agent, kit, ok, world  # noqa: F401  (fixtures and stand-in helpers)
from test_always_on import ups  # noqa: F401  (the `ups` fixture)


@pytest.fixture
def lines(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "signin_lines,work_list")


@pytest.fixture
def only_work_list(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list")


def clock():
    """A moment just after the Handouts these tests make (the gatekeeper stamps them with the real time)."""
    return datetime.now(timezone.utc) + timedelta(seconds=2)


def hand_out(world, kit, held, now):
    """One more call of the runner's choice with `held` the parts already started: the answer."""
    return takenext.next_for(world.laptop, make_plan(world.laptop), tonight(running=set(held)), list(held), now, kit)


def setup_school(world, ups, kit, starts):
    two_with_five(world, ups)
    signins.add(kit, "claude", "school", str(kit / "folder-school"), 5, starts=starts)
    return signins.ensure(world.laptop, "claude", "school"), order(world.laptop)


def run_starts(world, kit, now, count):
    """Hand out and start `count` parts one after another; the parts handed (None where nothing was handed)."""
    held, got = [], []
    for _ in range(count):
        one = hand_out(world, kit, held, now)
        got.append(one["part"]["id"] if one else None)
        if one:
            held.append(one["part"]["id"])
    return got, held


def test_a_sign_in_with_two_starts_gets_two_parts_and_not_a_third_until_the_window_passes(world, ups, kit, lines):
    school, ids = setup_school(world, ups, kit, 2)
    now = clock()
    got, held = run_starts(world, kit, now, 3)
    assert got == [ids[0], ids[1], None]
    later = hand_out(world, kit, held, now + timedelta(minutes=signins.STAGGER_MINUTES + 1))
    assert later["part"]["id"] == ids[2] and later["signin"]["id"] == school


def test_a_sign_in_with_three_starts_takes_three(world, ups, kit, lines):
    _, ids = setup_school(world, ups, kit, 3)
    got, _ = run_starts(world, kit, clock(), 4)
    assert got == [ids[0], ids[1], ids[2], None]


def test_with_the_switch_off_there_is_no_stagger(world, ups, kit, only_work_list):
    _, ids = setup_school(world, ups, kit, 1)
    got, _ = run_starts(world, kit, clock(), 3)
    assert got == ids[:3]


def test_a_sign_in_in_its_window_is_left_out_while_another_sign_in_takes_the_part(world, ups, kit, lines):
    school, ids = setup_school(world, ups, kit, 1)
    signins.add(kit, "claude", "personal", str(kit / "folder-personal"), 5, starts=1)
    personal = signins.ensure(world.laptop, "claude", "personal")
    now = clock()
    one = hand_out(world, kit, [], now)
    two = hand_out(world, kit, [one["part"]["id"]], now)
    assert {one["signin"]["id"], two["signin"]["id"]} == {school, personal}   # each took one, neither a second
    assert hand_out(world, kit, [one["part"]["id"], two["part"]["id"]], now) is None


def gave_back(world, ups, kit, giver):
    """The first part held by `giver`'s helper (a school or personal Agent) and given back by it; school has the room."""
    up_a, _ = two_with_five(world, ups)
    for label in ("school", "personal"):
        signins.add(kit, "claude", label, str(kit / f"folder-{label}"), 5)
    school, personal = (signins.ensure(world.laptop, "claude", n) for n in ("school", "personal"))
    signins.record_room(world.laptop, school, "room", 80)
    signins.record_room(world.laptop, personal, "near", 0)
    ids = order(world.laptop)
    who, under = (A_SCHOOL, school) if giver == "school" else (A_PERSONAL, personal)
    agent(up_a, who, "helper-claude")
    signins.runs_under(world.laptop, who, under)
    ok(up_a.submit({"action": "add_item", "kind": "Work", "item_id": "work-laptop-0000000000000001", "fields": {"title": "w"}}))
    ok(up_a.submit({"action": "add_link", "link": "SERVES", "from_id": "work-laptop-0000000000000001", "to_id": ids[0]}))
    ok(up_a.submit({"action": "add_link", "link": "TOOK", "from_id": who, "to_id": "work-laptop-0000000000000001"}))
    the_plan = make_plan(world.laptop)
    for p in the_plan["parts"]:
        p["taken_by"] = {"session": "s1", "agent": who, "program": "claude"} if p["id"] == ids[0] else None
    gid = giveback.record(world.laptop, part=ids[0], reason="near", note=giveback.note_path(ids[0]), branch="b", commit="c", agent=who)
    only = tonight(merged=set(ids[1:]), finished=set(ids[1:]))
    return the_plan, only, ids, gid, school


def test_the_return_line_is_said_for_a_part_the_same_sign_in_gave_back(world, ups, kit, lines):
    the_plan, only, ids, gid, school = gave_back(world, ups, kit, "school")
    got = takenext.next_for(world.laptop, the_plan, only, [], clock(), kit)
    assert got["part"]["id"] == ids[0] and got["signin"]["id"] == school and got["carries"] == gid
    assert got["why"] == takenext.BACK_AFTER_RESET.format(label="school", part=got["part"]["title"])
    assert "has room again after its reset" in got["why"]


def test_the_return_line_is_not_said_for_a_part_another_sign_in_gave_back(world, ups, kit, lines):
    the_plan, only, ids, gid, school = gave_back(world, ups, kit, "personal")
    got = takenext.next_for(world.laptop, the_plan, only, [], clock(), kit)
    assert got["part"]["id"] == ids[0] and got["signin"]["id"] == school and got["carries"] == gid
    assert "has room again" not in got["why"]


def test_the_return_line_is_not_said_with_the_switch_off(world, ups, kit, only_work_list):
    the_plan, only, ids, gid, school = gave_back(world, ups, kit, "school")
    got = takenext.next_for(world.laptop, the_plan, only, [], clock(), kit)
    assert got["part"]["id"] == ids[0] and got["carries"] == gid
    assert "has room again" not in got["why"]


def program_gave_back(world, ups, kit, reason):
    """School is handed the only open part, and the runner gives it back itself (`by="program"`, no helper: the give-back
    RETURNS the Handout and no helper is recorded under any sign-in). School has the room again by the next call."""
    two_with_five(world, ups)
    for label in ("school", "personal"):
        signins.add(kit, "claude", label, str(kit / f"folder-{label}"), 5)
    school, personal = (signins.ensure(world.laptop, "claude", n) for n in ("school", "personal"))
    signins.record_room(world.laptop, school, "room", 80)
    signins.record_room(world.laptop, personal, "near", 0)
    ids = order(world.laptop)
    only = tonight(merged=set(ids[1:]), finished=set(ids[1:]))
    first = takenext.next_for(world.laptop, make_plan(world.laptop), only, [], clock(), kit)
    assert first["part"]["id"] == ids[0] and first["signin"]["id"] == school
    gid = giveback.record(world.laptop, part=ids[0], reason=reason, note=giveback.note_path(ids[0]), branch="b", commit="c",
                          by="program", agent=None)
    later = clock() + timedelta(minutes=signins.STAGGER_MINUTES + 1)
    return takenext.next_for(world.laptop, make_plan(world.laptop), only, [], later, kit), ids, gid, school


def test_the_return_line_is_said_for_a_program_give_back_with_no_helper_at_the_near_line(world, ups, kit, lines):
    got, ids, gid, school = program_gave_back(world, ups, kit, "near")
    assert got["part"]["id"] == ids[0] and got["signin"]["id"] == school and got["carries"] == gid
    assert got["why"] == takenext.BACK_AFTER_RESET.format(label="school", part=got["part"]["title"])


@pytest.mark.parametrize("reason", ["ended", "cap"])
def test_no_return_line_for_a_give_back_that_was_not_the_near_line(world, ups, kit, lines, reason):
    got, ids, gid, school = program_gave_back(world, ups, kit, reason)
    assert got["part"]["id"] == ids[0] and got["signin"]["id"] == school and got["carries"] == gid
    assert "has room again" not in got["why"]
