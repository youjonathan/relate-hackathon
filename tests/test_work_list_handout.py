"""The work list's handout half (switch `work_list`): `handout.current` leaving out a Handout a GiveBack RETURNS and naming
each Handout's sign-in, `handout.record` with `signin=` and `carries=`, the hand-off a helper hears (`handoutheard`: the
carry line, and only the sign-in's own helpers) and the runner's choice (`overnight/takenext`) with one taker for each
sign-in. Real copies and a real `up`, stand-in records only: no helper process, no model, no sign-in read.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import time

import pytest

from gatekeeper import giveback, handout, handoutheard, hooks, keys, signins, taking
from gatekeeper.copy import Copy, install_slip
from gatekeeper.overnight import takenext
from gatekeeper.pagedata import PageData, ReadOnlyConnection
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, World
from test_handout_records import items_of, sync_all  # noqa: F401
from test_overnight_takenext import (CAL, DRAG, FAR, MATCH, NOW, SIGNIN, TEXTS, both_taking, make_plan, order, reading,
                                     restart, tonight, two_with_five)
from test_research_notes import helper_slip_text

SCHOOL, PERSONAL = (signins.signin_id("laptop", "claude", n) for n in ("school", "personal"))
A_SCHOOL, A_PERSONAL, A_PLAIN = ("agent-laptop-00000000000000a1", "agent-laptop-00000000000000a2",
                                 "agent-laptop-00000000000000a3")


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list")


@pytest.fixture
def world(tmp_path):
    """A laptop and a cloud copy whose helpers may record everything the hooks list, the work list's lines included."""
    w = World(tmp_path)
    for root, name, copy in ((w.laptop, L, "laptop"), (w.cloud, "cloud-helper", "cloud")):
        data = helper_slip_text(name, copy, w.helper_keys[name][1], hooks.SLIP_LINES)
        install_slip(Copy.open(root), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def ok(answer):
    assert answer["outcome"]["outcome"] == "accepted", answer


def agent(up, agent_id, name):
    ok(up.submit({"action": "add_item", "kind": "Agent", "item_id": agent_id, "fields": {"name": name, "tool": "claude-code"}}))


def sign_ins(world, home, *labels):
    """The laptop's file and the plan's SignIn items for `labels`: [(label, helpers)]."""
    for label, helpers in labels:
        signins.add(home, "claude", label, str(home / f"folder-{label}"), helpers)
        signins.ensure(world.laptop, "claude", label)


@pytest.fixture
def kit(tmp_path):
    home = tmp_path / "kit"
    home.mkdir()
    for n in ("school", "personal"):
        (home / f"folder-{n}").mkdir()
    return home


def refused(*a, **kw):
    with pytest.raises(handout.HandoutError) as e:
        handout.record(*a, **kw)
    assert "\n" not in str(e.value) and "Traceback" not in str(e.value)
    return str(e.value)


def current(root):
    return reading(root, handout.current)


# ---- in_force: the returned rule ----------------------------------------------------------------

def row(hid, part, at="2026-12-09T10:00:00Z", laptop="laptop", by=""):
    return {"id": hid, "part": part, "at": at, "laptop": laptop, "by": by, "why": "w", "brief": ""}


def test_in_force_leaves_out_what_a_give_back_returns_and_its_old_callers_see_no_change():
    rows = [row("h1", "p1"), row("h2", "p2"), row("h3", "p2", at="2026-12-09T11:00:00Z")]
    assert set(handout.in_force(rows, set())) == {"p1", "p2"}
    assert handout.in_force(rows, set())["p2"]["handout"] == "h2"
    assert "p2" not in handout.in_force(rows, set(), {"h2"})   # returned and nothing says what came after: the part is open
    assert handout.in_force(rows, set(), {"h2": "2026-12-09T10:30:00Z"})["p2"]["handout"] == "h3"   # made after the give-back
    assert set(handout.in_force(rows, set(), {"h1", "h2", "h3"})) == set()
    assert handout.in_force(rows, {"h2"}, {"h3"}) == {"p1": handout.in_force(rows, set())["p1"]}
    assert handout.in_force(rows, set(), frozenset()) == handout.in_force(rows, set())
    assert all("signin" not in h for h in handout.in_force(rows, set()).values())   # the old shape, as it was
    named = handout.in_force(rows, set(), signins={"h1": "signin-laptop-0123456789abcdef"})
    assert named["p1"]["signin"] == "signin-laptop-0123456789abcdef" and "signin" not in named["p2"]


def test_returning_a_handout_only_reopens_the_part_and_never_hands_it_to_the_runner_up():
    early, late = row("h1", "p1", at="2026-12-09T10:00:00Z"), row("h2", "p1", at="2026-12-09T10:00:05Z", laptop="cloud")
    assert handout.in_force([early, late], set())["p1"]["handout"] == "h1"   # h2 is the runner-up, never replaced
    given_back = {"h1": "2026-12-09T10:10:00Z"}
    assert handout.in_force([early, late], set(), given_back) == {}   # the part is open, not h2's
    new = row("h3", "p1", at="2026-12-09T10:20:00Z", laptop="matthew")   # a new hand-off after the give-back
    assert handout.in_force([early, late, new], set(), given_back)["p1"]["handout"] == "h3"
    same_second = row("h4", "p1", at="2026-12-09T10:10:00Z")
    assert handout.in_force([early, late, same_second], set(), given_back)["p1"]["handout"] == "h4"   # a tie goes to the new one
    assert handout.in_force([early, late], set(), {"h1"}) == {}   # ids only: the same answer
    assert handout.in_force([early, late], {"h1"}) == {"p1": handout.in_force([late], set())["p1"]}   # REPLACES is not a give-back


def test_with_the_switch_on_only_a_sign_in_handout_names_one_and_a_returned_one_is_open(world, ups, kit):
    two_with_five(world, ups)
    ids = order(world.laptop)
    sign_ins(world, kit, ("school", 2))
    handout.record(world.laptop, ids[0], "laptop", "plain")
    handout.record(world.laptop, ids[1], "laptop", "to school", signin=SCHOOL)
    on_now = current(world.laptop)
    assert "signin" not in on_now[ids[0]] and on_now[ids[1]]["signin"] == SCHOOL
    giveback.record(world.laptop, part=ids[0], reason="near", note=giveback.note_path(ids[0]), branch="b", commit="c")
    assert ids[0] not in current(world.laptop) and ids[1] in current(world.laptop)


def test_switch_off_current_has_no_signin_key_and_a_returned_handout_still_holds(work_list_off, world, ups, kit):
    two_with_five(world, ups)
    ids = order(world.laptop)
    hid = handout.record(world.laptop, ids[0], "laptop", "plain")
    off_before = current(world.laptop)
    assert off_before[ids[0]] == {"handout": hid, "laptop": "laptop", "by": "", "why": "plain", "at": off_before[ids[0]]["at"], "brief": ""}
    assert "signin" not in off_before[ids[0]]   # nothing about a sign-in reaches Talk's facts with the switch off


# ---- current and record --------------------------------------------------------------------------

def test_current_names_no_sign_in_for_a_plain_handout(world, ups):
    two_with_five(world, ups)
    ids = order(world.laptop)
    hid = handout.record(world.laptop, ids[0], "laptop", "chosen")
    assert current(world.laptop) == {ids[0]: {"handout": hid, "laptop": "laptop", "by": "", "why": "chosen",
                                              "at": current(world.laptop)[ids[0]]["at"], "brief": ""}}


def test_a_handout_to_a_sign_in_and_one_that_carries_a_give_back_are_recorded_and_read_back(world, ups, on, kit):
    two_with_five(world, ups)
    ids = order(world.laptop)
    sign_ins(world, kit, ("school", 7), ("personal", 5))
    first = handout.record(world.laptop, ids[0], "laptop", "to school", signin=SCHOOL)
    assert current(world.laptop)[ids[0]]["signin"] == SCHOOL
    gid = giveback.record(world.laptop, part=ids[0], reason="near", note=giveback.note_path(ids[0]), branch="b", commit="c")
    assert ids[0] not in current(world.laptop)   # returned: the part is open again
    time.sleep(1.1)
    second = handout.record(world.laptop, ids[0], "laptop", "to personal", signin=PERSONAL, carries=gid)
    assert current(world.laptop)[ids[0]]["handout"] == second and current(world.laptop)[ids[0]]["signin"] == PERSONAL
    rows = reading(world.laptop, lambda d: d._read(lambda: d._rows(
        "MATCH (h:Handout)-[:TO_SIGNIN]->(s:SignIn) RETURN h.id AS h, s.id AS s ORDER BY h.id")))
    assert sorted((r["h"], r["s"]) for r in rows) == sorted([(first, SCHOOL), (second, PERSONAL)])
    assert reading(world.laptop, giveback.carried) == {second: gid}
    assert [r["laptop"] for r in items_of(world.laptop)] == ["laptop", "laptop"]


def test_the_new_arguments_are_refused_in_one_plain_line(work_list_off, world, ups, on, kit, monkeypatch):
    two_with_five(world, ups)
    ids = order(world.laptop)
    sign_ins(world, kit, ("school", 7))
    other = signins.signin_id("cloud", "claude", "school")
    assert "not a sign-in of cloud" in refused(world.laptop, ids[0], "cloud", "x", signin=SCHOOL)
    assert "not a sign-in of laptop" in refused(world.laptop, ids[0], "laptop", "x", signin=other)
    assert "not a sign-in of no laptop" in refused(world.laptop, ids[0], "", "x", signin=SCHOOL)
    assert "not a sign-in in the plan" in refused(world.laptop, ids[0], "laptop", "x", signin=signins.signin_id("laptop", "claude", "ghost"))
    assert "not a give-back of the part" in refused(world.laptop, ids[0], "laptop", "x", carries="giveback-laptop-0123456789abcdef")
    gid = giveback.record(world.laptop, part=ids[1], reason="near", note=giveback.note_path(ids[1]), branch="b", commit="c")
    assert "not a give-back of the part" in refused(world.laptop, ids[0], "laptop", "x", carries=gid)   # one of another part
    assert refused(world.laptop, ids[1], "laptop", "x", carries=7) == "The give-back must be an id, so nothing was recorded."
    assert items_of(world.laptop) == []
    monkeypatch.setenv("RELATE_SWITCHES_ON", "")
    assert refused(world.laptop, ids[1], "laptop", "x", signin=SCHOOL) == giveback.OFF
    assert refused(world.laptop, ids[1], "laptop", "x", carries=gid) == giveback.OFF
    handout.record(world.laptop, ids[1], "laptop", "plain still works")   # with both None the switch is not asked


def test_a_slip_without_the_two_links_is_refused(tmp_path, ups, on, kit):
    w = World(tmp_path)
    lines = [l for l in hooks.SLIP_LINES if "TO_SIGNIN" not in l and "CARRIES" not in l]
    for root, name, copy in ((w.laptop, L, "laptop"), (w.cloud, "cloud-helper", "cloud")):
        data = helper_slip_text(name, copy, w.helper_keys[name][1], lines)
        install_slip(Copy.open(root), data, keys.sign(w.owner, data))
    try:
        two_with_five(w, ups)
        ids = order(w.laptop)
        with pytest.raises(handout.HandoutError) as e:
            handout.record(w.laptop, ids[0], "laptop", "x", signin=SCHOOL)
        assert str(e.value) == handout.NO_SLIP
        with pytest.raises(handout.HandoutError) as e:
            handout.record(w.laptop, ids[0], "laptop", "x", carries="giveback-laptop-0123456789abcdef")
        assert str(e.value) == handout.NO_SLIP
        handout.record(w.laptop, ids[0], "laptop", "x")
    finally:
        w.close_all()


# ---- hearing ------------------------------------------------------------------------------------

def hear(world, agent_id):
    conn = ReadOnlyConnection(world.laptop / "graph")
    try:
        return handoutheard.handouts_to(conn, agent_id, world.laptop)
    finally:
        conn.close()


def lines(world, agent_id):
    return [handoutheard.line_text(h) for h in hear(world, agent_id)]


def given_back_world(world, ups, kit, note_by="helper"):
    """School's helper took the first part and gave it back; the part is handed on to personal, carrying the give-back."""
    up_a, up_b = two_with_five(world, ups)
    ids = order(world.laptop)
    sign_ins(world, kit, ("school", 7), ("personal", 5))
    for aid, name in ((A_SCHOOL, "emma-claude"), (A_PERSONAL, "emma-claude-2"), (A_PLAIN, "no-signin-helper")):
        agent(up_a, aid, name)
    signins.runs_under(world.laptop, A_SCHOOL, SCHOOL)
    signins.runs_under(world.laptop, A_PERSONAL, PERSONAL)
    handout.record(world.laptop, ids[0], "laptop", "to school", signin=SCHOOL)
    gid = giveback.record(world.laptop, part=ids[0], reason="near", note=giveback.note_path(ids[0]),
                          branch="overnight/r1/01-cal", commit="abc1234", agent=A_SCHOOL, by=note_by)
    time.sleep(1.1)
    hid = handout.record(world.laptop, ids[0], "laptop", "to personal", signin=PERSONAL, carries=gid)
    return ids, gid, hid


def test_only_the_sign_ins_helpers_hear_a_carried_part_and_they_hear_the_fixed_line(world, ups, on, kit):
    ids, gid, hid = given_back_world(world, ups, kit)
    title = reading(world.laptop, lambda d: next(p["title"] for p in make_plan(world.laptop)["parts"] if p["id"] == ids[0]))
    [h] = hear(world, A_PERSONAL)
    assert h["id"] == hid and h["carries"]["id"] == gid
    want = giveback.carry_line("The program", f"“{title}” (version {h['version']})", "emma-claude", giveback.note_path(ids[0]),
                               "overnight/r1/01-cal")
    assert lines(world, A_PERSONAL) == [want]
    assert "emma-claude started it" in want and giveback.note_path(ids[0]) in want
    assert hear(world, A_SCHOOL) == []                              # it goes to a helper under another sign-in
    assert [h["id"] for h in hear(world, A_PLAIN)] == [hid]         # a helper under none hears as before
    assert lines(world, A_PLAIN) == [want]


def test_a_program_give_back_is_told_as_the_program_and_the_note_text_is_never_in_the_line(world, ups, on, kit):
    ids, gid, hid = given_back_world(world, ups, kit, note_by="program")
    [line] = lines(world, A_PERSONAL)
    assert "emma-claude started it" in line   # the give-back was made by school's own Agent here
    up_gid = giveback.record(world.laptop, part=ids[1], reason="ended", note=giveback.note_path(ids[1]), branch="b", commit="c",
                             by="program")   # no Agent given: the talk box's
    time.sleep(1.1)
    handout.record(world.laptop, ids[1], "laptop", "again", signin=PERSONAL, carries=up_gid)
    texts = lines(world, A_PERSONAL)
    assert any("The program handed you" in t and "The program started it" in t for t in texts)


def test_with_the_switch_off_the_plain_line_is_heard_and_a_returned_part_still_counts_as_held(work_list_off, world, ups, on, kit, monkeypatch):
    ids, gid, hid = given_back_world(world, ups, kit)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "")
    for who in (A_PERSONAL, A_SCHOOL, A_PLAIN):
        got = lines(world, who)
        assert all(" started it" not in l and giveback.note_path(ids[0]) not in l for l in got)
    [still] = [h["id"] for h in hear(world, A_SCHOOL)]
    assert still != hid   # nothing is read as returned with the switch off: the first hand-off is the one in force, as before


def test_a_part_handed_without_a_give_back_is_heard_as_it_always_was(world, ups, on, kit):
    up_a, _ = two_with_five(world, ups)
    ids = order(world.laptop)
    sign_ins(world, kit, ("school", 7))
    agent(up_a, A_PLAIN, "plain")
    handout.record(world.laptop, ids[2], "laptop", "chosen", by="Jonathan")
    [line] = lines(world, A_PLAIN)
    assert line.startswith("Jonathan handed you “") and line.endswith(").") and " started it" not in line


# ---- takenext with sign-ins ---------------------------------------------------------------------

def test_with_the_switch_off_or_no_file_the_choice_is_as_it_was(work_list_off, world, ups, kit, monkeypatch):
    two_with_five(world, ups)
    signins.add(kit, "claude", "school", str(kit / "folder-school"), 7)
    one = takenext.next_for(world.laptop, make_plan(world.laptop), tonight(), [], NOW, kit)   # switch off, a file
    assert set(one) == {"part", "handout", "why", "by", "brief", "took"}
    assert current(world.laptop)[one["part"]["id"]].get("signin", "") == ""
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list")
    two = takenext.next_for(world.laptop, make_plan(world.laptop), tonight(running={one["part"]["id"]}), [], NOW, kit.parent / "no-file")
    assert set(two) == {"part", "handout", "why", "by", "brief", "took"}   # switch on, no file
    assert reading(world.laptop, signins.rows) == []                       # and no sign-in was made


def test_a_broken_file_is_one_plain_line(world, ups, on, kit):
    two_with_five(world, ups)
    (kit / signins.FILE_NAME).write_text("nope")
    with pytest.raises(handout.HandoutError) as e:
        takenext.next_for(world.laptop, make_plan(world.laptop), tonight(), [], NOW, kit)
    assert "not JSON" in str(e.value) and "\n" not in str(e.value)


def test_each_sign_in_is_a_taker_with_its_own_room_and_a_full_one_is_left_out(world, ups, on, kit):
    two_with_five(world, ups)
    signins.add(kit, "claude", "school", str(kit / "folder-school"), 1)
    signins.add(kit, "claude", "personal", str(kit / "folder-personal"), 2)
    ids = order(world.laptop)
    # school has room 80, personal is near: school gets the first part
    school, personal = signins.ensure(world.laptop, "claude", "school"), signins.ensure(world.laptop, "claude", "personal")
    signins.record_room(world.laptop, school, "room", 80)
    signins.record_room(world.laptop, personal, "near", 0)
    one = takenext.next_for(world.laptop, make_plan(world.laptop), tonight(), [], NOW, kit)
    assert one["part"]["id"] == ids[0] and one["carries"] is None
    assert one["signin"] == {"id": school, "tool": "claude", "label": "school", "folder": str(kit / "folder-school"), "helpers": 1,
                           "stop_new_at": 85, "give_back_at": 95, "starts": 2}
    assert current(world.laptop)[ids[0]]["signin"] == school and one["handout"].startswith("handout-laptop-")
    # the same call again hands back the Handout it made, with its sign-in (nothing new is recorded)
    again = takenext.next_for(world.laptop, make_plan(world.laptop), tonight(), [], NOW, kit)
    assert again["handout"] == one["handout"] and again["signin"]["id"] == school and again["carries"] is None
    # started: school holds 1 of its 1 helpers, so it is full; personal is near: nobody takes the next part
    assert takenext.next_for(world.laptop, make_plan(world.laptop), tonight(running={ids[0]}), [ids[0]], NOW, kit) is None
    assert len(items_of(world.laptop)) == 1
    time.sleep(1.1)
    signins.record_room(world.laptop, personal, "room", 40)
    two = takenext.next_for(world.laptop, make_plan(world.laptop), tonight(running={ids[0]}), [ids[0]], NOW, kit)
    assert two["part"]["id"] == ids[1] and two["signin"]["id"] == personal


def test_an_unread_sign_in_still_takes_work_and_the_better_room_goes_first(world, ups, on, kit):
    two_with_five(world, ups)
    signins.add(kit, "claude", "school", str(kit / "folder-school"), 3)
    signins.add(kit, "claude", "personal", str(kit / "folder-personal"), 3)
    school, personal = signins.ensure(world.laptop, "claude", "school"), signins.ensure(world.laptop, "claude", "personal")
    one = takenext.next_for(world.laptop, make_plan(world.laptop), tonight(), [], NOW, kit)
    assert one["signin"]["id"] == min(school, personal)   # both unknown: the id decides, as a copy name does
    signins.record_room(world.laptop, max(school, personal), "room", 90)
    ids = order(world.laptop)
    two = takenext.next_for(world.laptop, make_plan(world.laptop), tonight(running={one["part"]["id"]}), [one["part"]["id"]], NOW, kit)
    assert two["signin"]["id"] == max(school, personal) and two["part"]["id"] == ids[1]


def test_a_part_a_helper_of_a_sign_in_holds_counts_against_that_sign_in(world, ups, on, kit):
    up_a, _ = two_with_five(world, ups)
    signins.add(kit, "claude", "school", str(kit / "folder-school"), 1)
    signins.add(kit, "claude", "personal", str(kit / "folder-personal"), 1)
    school, personal = signins.ensure(world.laptop, "claude", "school"), signins.ensure(world.laptop, "claude", "personal")
    signins.record_room(world.laptop, school, "room", 90)
    signins.record_room(world.laptop, personal, "room", 10)
    ids = order(world.laptop)
    agent(up_a, A_SCHOOL, "emma-claude")
    signins.runs_under(world.laptop, A_SCHOOL, school)
    ok(up_a.submit({"action": "add_item", "kind": "Work", "item_id": "work-laptop-0000000000000001", "fields": {"title": "w"}}))
    ok(up_a.submit({"action": "add_link", "link": "SERVES", "from_id": "work-laptop-0000000000000001", "to_id": ids[0]}))
    ok(up_a.submit({"action": "add_link", "link": "TOOK", "from_id": A_SCHOOL, "to_id": "work-laptop-0000000000000001"}))
    data = PageData(world.laptop)
    try:
        the_plan = make_plan(world.laptop)
        the_plan["parts"][ids.index(ids[0])]["taken_by"] = {"session": "s", "agent": A_SCHOOL, "program": "claude"}
        got = takenext._taker_entries(data, the_plan, "laptop", [{"id": school, "tool": "claude", "label": "school", "folder": "/x", "helpers": 1},
                                                                    {"id": personal, "tool": "claude", "label": "personal", "folder": "/y", "helpers": 1}],
                                      [], NOW, world.laptop, {})
    finally:
        data.close()
    assert set(got) == {personal}   # school's one helper holds a part; personal has room 10 and is free
    assert got[personal] == {"room": "room", "left": 10, "holds": [], "lent": False}


def test_a_laptop_taking_work_with_no_sign_in_stays_one_taker_by_its_copy_name_and_other_laptops_sign_ins_count(world, ups, on, kit):
    up_a, up_b = two_with_five(world, ups)
    both_taking(world)
    up_a, up_b = restart(world, ups, up_a, up_b)
    signins.add(kit, "claude", "school", str(kit / "folder-school"), 2)
    school = signins.ensure(world.laptop, "claude", "school")
    data = PageData(world.laptop)
    try:
        entries = [{"id": school, "tool": "claude", "label": "school", "folder": "/x", "helpers": 2}]
        got = takenext._taker_entries(data, make_plan(world.laptop), "laptop", entries, [], NOW, world.laptop, {})
    finally:
        data.close()
    assert sorted(got) == sorted(["cloud", school])   # the cloud has no SignIn: one taker, by its copy name
    # the cloud now has two sign-ins of its own in the plan
    other = signins.ensure(world.cloud, "claude", "work")
    up_a, up_b = restart(world, ups, up_a, up_b)
    signins.record_room(world.cloud, other, "room", 60)
    up_a, up_b = restart(world, ups, up_a, up_b)
    data = PageData(world.laptop)
    try:
        got = takenext._taker_entries(data, make_plan(world.laptop), "laptop", entries, [], NOW, world.laptop, {})
    finally:
        data.close()
    assert sorted(got) == sorted([other, school])
    assert got[other]["room"] == "room" and got[other]["left"] == 60


def test_files_first_goes_to_the_sign_in_whose_helper_changed_the_files(world, ups, on, kit):
    up_a, _ = two_with_five(world, ups)
    signins.add(kit, "claude", "school", str(kit / "folder-school"), 5)
    signins.add(kit, "claude", "personal", str(kit / "folder-personal"), 5)
    school, personal = signins.ensure(world.laptop, "claude", "school"), signins.ensure(world.laptop, "claude", "personal")
    signins.record_room(world.laptop, school, "room", 90)
    signins.record_room(world.laptop, personal, "room", 30)   # school ranks first, and its helper changed the files of the fourth part
    ids = order(world.laptop)
    agent(up_a, A_SCHOOL, "emma-claude")
    signins.runs_under(world.laptop, A_SCHOOL, school)
    work = "work-laptop-0000000000000009"
    ok(up_a.submit({"action": "add_item", "kind": "Work", "item_id": work, "fields": {"title": "w"}}))
    ok(up_a.submit({"action": "add_link", "link": "SERVES", "from_id": work, "to_id": ids[3]}))
    ok(up_a.submit({"action": "add_link", "link": "TOOK", "from_id": A_SCHOOL, "to_id": work}))
    ok(up_a.submit({"action": "add_if_absent", "kind": "File", "fields": {"path": "grid.py"}}))
    fid = reading(world.laptop, lambda d: d._read(lambda: d._rows("MATCH (f:File {path: 'grid.py'}) RETURN f.id AS id")))[0]["id"]
    ok(up_a.submit({"action": "add_link", "link": "CHANGED", "from_id": work, "to_id": fid}))
    data = PageData(world.laptop)
    try:
        assert takenext.files_by_agents(data, make_plan(world.laptop)) == {ids[3]: [A_SCHOOL]}
        assert takenext.files_by(data, make_plan(world.laptop), tonight(), "laptop") == {ids[3]: ["laptop"]}   # the old read, as it was
    finally:
        data.close()
    plan = make_plan(world.laptop)
    for p in plan["parts"]:   # the part has no live session: the helper ended
        p["taken_by"] = None
    got = takenext.next_for(world.laptop, plan, tonight(), [], NOW, kit)
    assert got["part"]["id"] == ids[3] and got["signin"]["id"] == school and "already changed its files" in got["why"]


def test_a_given_back_part_is_open_again_and_carried_on_to_the_next_sign_in(world, ups, on, kit):
    up_a, _ = two_with_five(world, ups)
    signins.add(kit, "claude", "school", str(kit / "folder-school"), 5)
    signins.add(kit, "claude", "personal", str(kit / "folder-personal"), 5)
    school, personal = signins.ensure(world.laptop, "claude", "school"), signins.ensure(world.laptop, "claude", "personal")
    signins.record_room(world.laptop, school, "room", 80)
    signins.record_room(world.laptop, personal, "near", 0)
    ids = order(world.laptop)
    one = takenext.next_for(world.laptop, make_plan(world.laptop), tonight(), [], NOW, kit)
    assert one["signin"]["id"] == school and one["part"]["id"] == ids[0]
    gid = giveback.record(world.laptop, part=ids[0], reason="near", note=giveback.note_path(ids[0]), branch="b", commit="c")
    # the other four parts are done tonight; only the given-back part is left, and it counts as open
    tonight_now = tonight(merged=set(ids[1:]), finished=set(ids[1:]))
    assert takenext.anything_left(world.laptop, make_plan(world.laptop), tonight_now, [], NOW, kit) is True
    assert takenext.open_parts(make_plan(world.laptop), tonight_now, current(world.laptop)) == [ids[0]]
    time.sleep(1.1)
    signins.record_room(world.laptop, school, "near", 0)
    signins.record_room(world.laptop, personal, "room", 90)
    two = takenext.next_for(world.laptop, make_plan(world.laptop), tonight_now, [], NOW, kit)
    assert two["part"]["id"] == ids[0] and two["signin"]["id"] == personal and two["carries"] == gid
    assert reading(world.laptop, giveback.carried) == {two["handout"]: gid}
    # once it is carried, nothing is left to hand out, and the part is held by personal
    assert takenext.next_for(world.laptop, make_plan(world.laptop), tonight(merged=set(ids[1:]), finished=set(ids[1:]), running={ids[0]}),
                             [ids[0]], NOW, kit) is None
    assert reading(world.laptop, giveback.open_givebacks) == {}


def test_a_sign_in_that_left_the_file_is_not_guessed_at(world, ups, on, kit):
    two_with_five(world, ups)
    signins.add(kit, "claude", "school", str(kit / "folder-school"), 5)
    signins.add(kit, "claude", "personal", str(kit / "folder-personal"), 5)
    school = signins.ensure(world.laptop, "claude", "school")
    ids = order(world.laptop)
    handout.record(world.laptop, ids[2], "laptop", "to school", signin=school)
    signins.drop(kit, "claude", "school")
    got = takenext.next_for(world.laptop, make_plan(world.laptop), tonight(), [], NOW, kit)
    assert got["part"]["id"] == ids[2] and got["signin"] is None and got["handout"]   # the runner is told it has no local entry


# ---- two laptops with sign-ins: the same takers on both ------------------------------------------

B1, B2, A1 = (signins.signin_id(c, "claude", n) for c, n in (("cloud", "b1"), ("cloud", "b2"), ("laptop", "a1")))


def two_laptops(world, ups, tmp_path, cloud_free):
    """Laptop `a` has sign-in a1 (room 50); `cloud` has b1 (room 90, helpers 1, holds the first part) and b2 (room 10,
    helpers 1). Only the second part is open. Returns (the ups, the kit homes, the part ids)."""
    up_a, up_b = two_with_five(world, ups)
    kits = {}
    for copy, labels in (("laptop", [("a1", 1)]), ("cloud", [("b1", 1), ("b2", 1)])):
        kits[copy] = tmp_path / f"kit-{copy}"
        kits[copy].mkdir()
        for label, helpers in labels:
            (kits[copy] / f"folder-{label}").mkdir()
            signins.add(kits[copy], "claude", label, str(kits[copy] / f"folder-{label}"), helpers)
    ids = order(world.laptop)
    for root, label, room in ((world.laptop, "a1", 50), (world.cloud, "b1", 90), (world.cloud, "b2", 10)):
        signins.record_room(root, signins.ensure(root, "claude", label), "room", room)
    handout.record(world.cloud, ids[0], "cloud", "b1 has the first part", signin=B1)   # b1's one helper is full
    taking.record(world.laptop, FAR, 2, 1)
    taking.record(world.cloud, FAR, 2, cloud_free)
    up_a, up_b = restart(world, ups, up_a, up_b)   # the graphs are in step now, and both gatekeepers run again
    return (up_a, up_b), kits, ids


def takers_of(world, root, copy, kit):
    mine = [{**e, "id": signins.signin_id(copy, e["tool"], e["label"])} for e in signins.load(kit)]
    data = PageData(root)
    try:
        the_plan = make_plan(root)
        return takenext._taker_entries(data, the_plan, copy, mine, [], NOW, root, handout.current(data))
    finally:
        data.close()


def test_every_laptop_gives_assign_the_same_takers_and_a_part_is_never_taken_twice_whatever_a_full_sign_in_is(world, ups, on, tmp_path):
    (up_a, up_b), kits, ids = two_laptops(world, ups, tmp_path, cloud_free=1)
    a_view, b_view = takers_of(world, world.laptop, "laptop", kits["laptop"]), takers_of(world, world.cloud, "cloud", kits["cloud"])
    assert sorted(a_view) == sorted(b_view) == sorted([A1, B1, B2])   # cloud says a slot is free, so b1 is a taker for both
    assert {k: (v["room"], v["left"]) for k, v in a_view.items()} == {k: (v["room"], v["left"]) for k, v in b_view.items()}
    now = tonight(merged=set(ids[2:]), finished=set(ids[2:]))
    got_a = takenext.next_for(world.laptop, make_plan(world.laptop), now, [], NOW, kits["laptop"])
    got_b = takenext.next_for(world.cloud, make_plan(world.cloud), {**now, "running": {ids[0]}}, [ids[0]], NOW, kits["cloud"])
    # ranks b1 > a1 > b2 and the only open part goes to b1, which is full: nobody takes it, and above all not both
    assert got_a is None and got_b is None
    assert len(items_of(world.laptop)) == 1 and len(items_of(world.cloud)) == 1   # only the first hand-off exists


def test_a_cloud_with_no_free_slot_leaves_the_part_to_the_one_laptop_that_can_take_it(world, ups, on, tmp_path):
    (up_a, up_b), kits, ids = two_laptops(world, ups, tmp_path, cloud_free=0)
    now = tonight(merged=set(ids[2:]), finished=set(ids[2:]))
    assert sorted(takers_of(world, world.laptop, "laptop", kits["laptop"])) == [A1]   # the cloud says no slot is free
    got_b = takenext.next_for(world.cloud, make_plan(world.cloud), {**now, "running": {ids[0]}}, [ids[0]], NOW, kits["cloud"])
    got_a = takenext.next_for(world.laptop, make_plan(world.laptop), now, [], NOW, kits["laptop"])
    assert got_b is None   # on the cloud b1 is out (it holds a part and no slot is free) and a1 outranks b2
    assert got_a["part"]["id"] == ids[1] and got_a["signin"]["id"] == A1


def test_a_laptop_that_publishes_nothing_is_seen_by_no_one_and_its_own_helpers_count_decides(world, ups, on, kit):
    two_with_five(world, ups)
    signins.add(kit, "claude", "school", str(kit / "folder-school"), 2)
    school = signins.ensure(world.laptop, "claude", "school")
    ids = order(world.laptop)
    handout.record(world.laptop, ids[0], "laptop", "one held", signin=school)
    mine = [{"id": school, "tool": "claude", "label": "school", "folder": "/x", "helpers": 2}]
    data = PageData(world.laptop)
    try:
        assert list(takenext._taker_entries(data, make_plan(world.laptop), "laptop", mine, [], NOW, world.laptop, handout.current(data))) == [school]
        mine[0]["helpers"] = 1
        assert takenext._taker_entries(data, make_plan(world.laptop), "laptop", mine, [], NOW, world.laptop, handout.current(data)) == {}
    finally:
        data.close()


# ---- a part given back is no longer held ---------------------------------------------------------

def held_by_school(world, ups, kit):
    """A part (the first) a school helper holds by a session that keeps running: its Work, `RUNS_UNDER`, and `taken_by`."""
    up_a, _ = two_with_five(world, ups)
    signins.add(kit, "claude", "school", str(kit / "folder-school"), 1)
    school = signins.ensure(world.laptop, "claude", "school")
    ids = order(world.laptop)
    agent(up_a, A_SCHOOL, "emma-claude")
    signins.runs_under(world.laptop, A_SCHOOL, school)
    ok(up_a.submit({"action": "add_item", "kind": "Work", "item_id": "work-laptop-0000000000000001", "fields": {"title": "w"}}))
    ok(up_a.submit({"action": "add_link", "link": "SERVES", "from_id": "work-laptop-0000000000000001", "to_id": ids[0]}))
    ok(up_a.submit({"action": "add_link", "link": "TOOK", "from_id": A_SCHOOL, "to_id": "work-laptop-0000000000000001"}))
    return school, ids


def plan_taken(world, ids):
    the_plan = make_plan(world.laptop)
    for p in the_plan["parts"]:
        p["taken_by"] = {"session": "s1", "agent": A_SCHOOL, "program": "claude"} if p["id"] == ids[0] else None
    return the_plan


def test_a_helper_that_gave_its_part_back_while_its_session_runs_no_longer_holds_it(world, ups, on, kit):
    school, ids = held_by_school(world, ups, kit)
    only = tonight(merged=set(ids[1:]), finished=set(ids[1:]))
    assert takenext.next_for(world.laptop, plan_taken(world, ids), only, [], NOW, kit) is None   # held by a running session
    assert takenext.anything_left(world.laptop, plan_taken(world, ids), only, [], NOW, kit) is True   # it may end
    gid = giveback.record(world.laptop, part=ids[0], reason="near", note=giveback.note_path(ids[0]), branch="b", commit="c", agent=A_SCHOOL)
    got = takenext.next_for(world.laptop, plan_taken(world, ids), only, [], NOW, kit)   # the plan still names the helper
    assert got["part"]["id"] == ids[0] and got["signin"]["id"] == school and got["carries"] == gid
    data = PageData(world.laptop)
    try:
        assert takenext.released(data, "laptop") == {(A_SCHOOL, ids[0])}
    finally:
        data.close()


def test_a_dead_helpers_part_given_back_by_the_program_is_released_and_a_later_claim_holds_it_again(world, ups, on, kit):
    school, ids = held_by_school(world, ups, kit)
    time.sleep(1.1)
    giveback.record(world.laptop, part=ids[0], reason="ended", note=giveback.note_path(ids[0]), branch="b", commit="c")   # the talk box's
    data = PageData(world.laptop)
    try:
        assert takenext.released(data, "laptop") == {(A_SCHOOL, ids[0])}
        the_plan = takenext.release(plan_taken(world, ids), takenext.released(data, "laptop"))
        assert all(p["taken_by"] is None for p in the_plan["parts"])
        # a helper that claims the part after the give-back holds it
        other = "agent-laptop-00000000000000a9"
    finally:
        data.close()
    time.sleep(1.1)
    up = ups(world.laptop, world.shared, L, every="30").ready()
    agent(up, other, "matthew-claude")
    ok(up.submit({"action": "add_item", "kind": "Work", "item_id": "work-laptop-0000000000000002", "fields": {"title": "w2"}}))
    ok(up.submit({"action": "add_link", "link": "SERVES", "from_id": "work-laptop-0000000000000002", "to_id": ids[0]}))
    ok(up.submit({"action": "add_link", "link": "TOOK", "from_id": other, "to_id": "work-laptop-0000000000000002"}))
    data = PageData(world.laptop)
    try:
        assert (other, ids[0]) not in takenext.released(data, "laptop")
    finally:
        data.close()


def test_with_the_switch_off_a_give_back_releases_nobody(work_list_off, world, ups, kit):
    two_with_five(world, ups)
    data = PageData(world.laptop)
    try:
        assert takenext.released(data, "laptop") == set()
    finally:
        data.close()


# ---- carrying a given-back part on, with no sign-ins ----------------------------------------------

def test_a_part_given_back_goes_out_carrying_its_give_back_with_no_sign_ins_and_when_a_person_hands_it(world, ups, on, kit):
    two_with_five(world, ups)
    ids = order(world.laptop)
    first = takenext.next_for(world.laptop, make_plan(world.laptop), tonight(), [], NOW, kit)   # no signins.json: the old path
    assert first["part"]["id"] == ids[0] and "signin" not in first
    gid = giveback.record(world.laptop, part=ids[0], reason="near", note=giveback.note_path(ids[0]), branch="b", commit="c")
    assert list(reading(world.laptop, giveback.open_givebacks)) == [ids[0]]
    only = tonight(merged=set(ids[1:]), finished=set(ids[1:]))
    time.sleep(1.1)
    again = takenext.next_for(world.laptop, make_plan(world.laptop), only, [], NOW, kit)
    assert again["part"]["id"] == ids[0] and again["handout"] != first["handout"]
    assert reading(world.laptop, giveback.carried) == {again["handout"]: gid}
    assert reading(world.laptop, giveback.open_givebacks) == {}   # the give-back is no longer waiting
    # a person's hand-off (what Talk records) carries a give-back the same way
    gid2 = giveback.record(world.laptop, part=ids[0], reason="near", note=giveback.note_path(ids[0]), branch="b", commit="c2")
    time.sleep(1.1)
    mine = handout.record(world.laptop, ids[0], "cloud", "Jonathan asked", by="jonathan")
    assert reading(world.laptop, giveback.carried)[mine] == gid2
    # a take-back (no laptop) and a part with nothing given back carry nothing
    plain = handout.record(world.laptop, ids[2], "laptop", "plain")
    assert plain not in reading(world.laptop, giveback.carried)


def test_with_the_switch_off_a_hand_off_carries_nothing(work_list_off, world, ups):
    two_with_five(world, ups)
    ids = order(world.laptop)
    hid = handout.record(world.laptop, ids[0], "laptop", "plain")
    assert hid and reading(world.laptop, giveback.carried) == {}
