"""Handouts (docs/handout.md, docs/kinds.md "Handouts"): the record of one part of the plan going to one laptop.
`record` through a real running `up` as the laptop's helper, `current` read back on two copies after a sync,
`hand_out` for this laptop only, and a copy made with the kinds before handouts.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import time

import pytest

import test_changes
from gatekeeper import handout, hooks, keys, research, start
from gatekeeper import kinds as kinds_mod
from gatekeeper import kindsupgrade
from gatekeeper.copy import Copy, install_slip, load_slipbook
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.pagedata import PageData
from gatekeeper.sync import sync
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import C, L, JONATHAN, REPO, TEAM_FILE, World, first
from test_hooks import sign, start as start_up
from test_research_notes import helper_slip_text

QUESTION_LINKS = {"ASKS", "ASKED_UNDER", "OPTION_OF", "OFFERS_OPTION", "PICKS", "PICK_OF", "PICKED", "BECAME", "RESTED_ON", "RAISES", "RAISED_ON", "ASKED_FROM"}   # the open questions' own (their line)
OLD_FILE = REPO / "tests" / "fixtures" / "team-before-talk.toml"  # the team kinds before talk turns and handouts
CAL, SIGNIN, DRAG, MATCH = ("choice-laptop-backgroundsaver", "choice-laptop-accountsignin", "choice-laptop-copyalerts",
                            "choice-laptop-history")
PLAN = [CAL, SIGNIN, DRAG, MATCH]
NAMES = {CAL: "Background saver", SIGNIN: "Account sign-in", DRAG: "Copy alerts", MATCH: "History"}


def room(left=None, kind="room"):
    return {"room": kind, "left": left, "holds": [], "lent": False}


BOTH = {"laptop": room(80), "cloud": room(10)}


@pytest.fixture
def world(tmp_path):
    """A laptop and a cloud copy whose helpers may record everything the hooks list, handouts included."""
    w = World(tmp_path)
    for root, name, copy in ((w.laptop, L, "laptop"), (w.cloud, C, "cloud")):
        data = helper_slip_text(name, copy, w.helper_keys[name][1], hooks.SLIP_LINES)
        install_slip(Copy.open(root), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def sync_all(world, *ups_running):
    """Stop the running `up`s (a sync takes the copy lock), then carry the records both ways."""
    for up in ups_running:
        up.stop()
    for root in (world.laptop, world.cloud, world.laptop):
        gk = world.open(root)
        sync(gk, world.shared)
        gk.close()
    world._open = []


def two_copies(world, ups):
    """Version 1 signed on the laptop and carried to the cloud, the cloud's first record (a helper of its own)
    carried back so the laptop knows the cloud's name, then an `up` on each copy."""
    up = ups(world.laptop, world.shared, L, every="30").ready()
    sign(world, up, first())
    cloud = ups(world.cloud, world.shared, C, every="30").ready()
    assert cloud.submit({"action": "add_item", "kind": "Agent", "item_id": "agent-cloud-1",
                         "fields": {"name": "cloud helper", "tool": "claude-code"}})["outcome"]["outcome"] == "accepted"
    sync_all(world, up, cloud)
    return (ups(world.laptop, world.shared, L, every="30").ready(),
            ups(world.cloud, world.shared, C, every="30").ready())


def now_of(root):
    data = PageData(root)
    try:
        return handout.current(data)
    finally:
        data.close()


def items_of(root):
    data = PageData(root)
    try:
        return data._read(lambda: data._rows(
            "MATCH (h:Handout) OPTIONAL MATCH (h)-[:HANDS]->(c:Choice) "
            "RETURN h.id AS id, h.at AS at, h.laptop AS laptop, h.by AS by, h.why AS why, h.brief AS brief, c.id AS part "
            "ORDER BY h.id"))
    finally:
        data.close()


def refused(*args, **kw):
    with pytest.raises(handout.HandoutError) as e:
        handout.record(*args, **kw)
    text = str(e.value)
    assert "\n" not in text and "Traceback" not in text
    return text


# ---- the slip lines and the ids ----------------------------------------------------------------

def test_the_slip_lines_are_the_design_lines_and_a_slip_may_hold_each():
    from gatekeeper import slips, talkrecords
    assert handout.SLIP_LINES == ("add Handout (at, laptop, by, why, brief)", "link Handout HANDS Choice",
                                  "link Handout REPLACES Handout")
    kinds = kinds_mod.load(TEAM_FILE)
    for line in handout.SLIP_LINES:
        slips.parse_grant(line, kinds)
    assert "Handout" not in kinds.signed_kinds and not any("Handout" in l for l in kinds.signed_links)
    n = len(talkrecords.SLIP_LINES) - 10   # the message lines, FOR, MENTIONS and the three newer links follow the handout lines
    assert talkrecords.SLIP_LINES[n - 3:n] == handout.SLIP_LINES
    from gatekeeper import alreadybuilt, demotests, giveback, notesrecords, design, partreport, pins, productdrawing, room, runchange, signins, taking   # the demo test lines, the already-built lines, the room lines, the work list's, the Notes lines, then pins', the product drawing's and the part reports' come last
    assert hooks.SLIP_LINES[:-len(alreadybuilt.SLIP_LINES) - len(demotests.SLIP_LINES) - len(room.SLIP_LINES) - len(taking.SLIP_LINES) - len(runchange.SLIP_LINES) - len(signins.SLIP_LINES) - len(giveback.SLIP_LINES) - len(notesrecords.SLIP_LINES) - len(pins.SLIP_LINES) - len(productdrawing.SLIP_LINES) - len(partreport.SLIP_LINES) - len(design.SLIP_LINES)][-len(talkrecords.SLIP_LINES):][n - 3:n] == handout.SLIP_LINES


def test_ids_start_as_a_team_copy_wants_and_never_repeat():
    a, b = handout.handout_id("laptop"), handout.handout_id("laptop")
    assert a != b and a.startswith("handout-laptop-") and len(a) == len("handout-laptop-") + 16


def test_the_newer_team_file_only_adds_to_the_one_before_handouts():
    old, new = kinds_mod.loads(OLD_FILE.read_bytes()), kinds_mod.load(TEAM_FILE)
    assert kindsupgrade.problems(old, new) == [] and kindsupgrade.problems(new, old) != []
    assert set(new.fields) - set(old.fields) == {"TalkTurn", "Handout", "Message", "Question", "Option", "Pick",
                                                           "Session", "Ended", "Decided", "Rights", "RightsLine", "RightsClass", "Ask", "AskAnswer", "Dependency", "Raised", "TestRun", "Room", "Taking", "RunChange", "SignIn", "GiveBack", "NotesEdit", "Picture", "Pin", "PinReply", "PinState", "ProductDrawing", "PartReport", "DesignRound", "DesignVersion", "DesignAdvice", "DesignPick", "ReportWriting", "ReportSection", "Quote", "Reading"}   # and the sessions', decided, rights' and already-built ones, from their lines
    assert set(new.links) - set(old.links) == {"ASKED", "RESTS_ON", "HANDS", "SENT_TO", "ASKED_IN", "FOR", "MENTIONS", *QUESTION_LINKS, "REGISTERED", "ENDED", "DECIDED", "ABOUT", "ADDED", "CREATED", "DECIDED_IN", "ASKED_TEAM", "LED_TO", "LISTED_BY", "ENDED_BY", "READ_ROOM", "TAKES", "CHANGES_RUN", "RUNS_UNDER", "TO_SIGNIN", "GIVES_BACK", "RETURNS", "GAVE_BACK", "CARRIES", "WROTE_NOTES", "NOTES_FROM", "PINNED_ON", "REPLIED", "DRAWS", "DRAWN_ON", "REPORTED", "REPORT_OF", "ROUND_ON", "ROUND_FOR", "ROUND_AFTER", "VERSION_OF", "SHOWN_AS", "MADE_VERSION", "ADVICE_OF", "ADVISED", "PICK_IN", "WRITES_UP", "CITES", "FOLLOWS_UP", "COMPARES", "QUOTES", "QUOTED_IN", "READS"}
    assert new.links["REPLACES"] - old.links["REPLACES"] == {("Handout", "Handout")}
    assert new.signed_kinds - old.signed_kinds == {"Question", "Option", "Pick", "Rights", "RightsLine", "RightsClass", "AskAnswer"}
    assert {l for l in new.signed_links - old.signed_links if l[0] not in QUESTION_LINKS} == {("ANSWERS", "AskAnswer", "Ask"), ("ENDED_BY", "Agent", "Person"), ("LISTED_BY", "Agent", "Person"), ("LISTED_IN", "RightsClass", "Rights"), ("LISTED_IN", "RightsLine", "Rights"),
          ("OVERTURNS", "Overturn", "Decided"), ("RECORDED_BY", "AskAnswer", "Person"), ("RECORDED_BY", "Rights", "Person"),
          ("SUPERSEDES", "AskAnswer", "AskAnswer"), ("SUPERSEDES", "Rights", "Rights")}


# ---- record: each refusal in one plain line -----------------------------------------------------

def test_record_is_refused_in_one_plain_line_when_up_is_not_running(world):
    assert refused(world.laptop, CAL, "laptop", "why") == "All-Nighter is not running, so nothing was recorded."
    assert handout.may_record(world.laptop) == (False, "All-Nighter is not running, so nothing was recorded.")


def test_each_refusal_has_its_plain_line_and_records_nothing(world, ups):
    up, _ = two_copies(world, ups)
    assert handout.may_record(world.laptop) == (True, "")
    assert "The part choice-laptop-nothere is not a part in the plan now" in refused(
        world.laptop, "choice-laptop-nothere", "laptop", "why")
    assert "is not a part in the plan now" in refused(world.laptop, "version-laptop-v1", "laptop", "why")
    assert refused(world.laptop, CAL, "ghost", "why") == (
        "ghost is not a copy name the plan knows, so nothing was recorded.")
    assert "reason is empty" in refused(world.laptop, CAL, "laptop", "  ")
    assert "reason is 301 characters, longer than the 300 allowed" in refused(world.laptop, CAL, "laptop", "w" * 301)
    assert "name of who asked is 101 characters" in refused(world.laptop, CAL, "laptop", "why", by="b" * 101)
    assert "character that cannot be kept" in refused(world.laptop, CAL, "laptop", "a\x00b")
    assert "must be text" in refused(world.laptop, None, "laptop", "why")
    assert "is not a handout of the part" in refused(world.laptop, CAL, "laptop", "why", replaces="handout-laptop-nope")
    assert "is not a copy folder" in refused(world.laptop / "graph", CAL, "laptop", "why")
    assert items_of(world.laptop) == []


def test_a_handout_is_recorded_with_its_links_and_the_gatekeepers_own_time(world, ups):
    up, _ = two_copies(world, ups)
    hid = handout.record(world.laptop, CAL, "laptop", "Background saver is the next open part.")
    assert hid.startswith("handout-laptop-")
    [row] = items_of(world.laptop)
    assert row["id"] == hid and row["part"] == CAL and row["laptop"] == "laptop" and row["by"] == ""
    assert row["why"] == "Background saver is the next open part." and row["at"].endswith("Z")
    assert handout.record(world.laptop, DRAG, "cloud", "x" * 300, by=" jonathan ")   # the cloud is named by the plan
    assert {r["part"]: r["by"] for r in items_of(world.laptop)} == {CAL: "", DRAG: "jonathan"}
    got = now_of(world.laptop)
    assert got[CAL] == {"handout": hid, "laptop": "laptop", "by": "", "why": "Background saver is the next open part.",
                        "at": row["at"], "brief": ""}
    assert got[DRAG]["laptop"] == "cloud" and got[DRAG]["by"] == "jonathan"
    assert list(got) == sorted(got)


def test_a_brief_round_trips_through_current_is_cleaned_and_a_handout_without_one_reads_empty(world, ups):
    two_copies(world, ups)
    brief = "  Background saver keeps copies while you work.\r\nDone when a copy alert can be shown.\n  "
    hid = handout.record(world.laptop, CAL, "laptop", "why", by="jonathan", brief=brief)
    other = handout.record(world.laptop, DRAG, "laptop", "why")
    got = now_of(world.laptop)
    assert got[CAL]["brief"] == "Background saver keeps copies while you work.\nDone when a copy alert can be shown."
    assert got[CAL]["handout"] == hid and got[DRAG]["brief"] == "" and got[DRAG]["handout"] == other
    assert {r["part"]: r["brief"] for r in items_of(world.laptop)} == {CAL: got[CAL]["brief"], DRAG: ""}


def test_a_brief_of_2000_characters_is_kept_and_a_longer_one_or_a_bad_one_is_refused_never_cut(world, ups):
    two_copies(world, ups)
    handout.record(world.laptop, CAL, "laptop", "why", brief="b" * 2000)
    assert len(now_of(world.laptop)[CAL]["brief"]) == 2000
    assert "brief is 2001 characters, longer than the 2000 allowed" in refused(world.laptop, SIGNIN, "laptop", "why", brief="b" * 2001)
    assert "brief holds a character that cannot be kept" in refused(world.laptop, SIGNIN, "laptop", "why", brief="a\x00b")
    assert "brief is not text" in refused(world.laptop, SIGNIN, "laptop", "why", brief=5)
    assert set(now_of(world.laptop)) == {CAL}


def test_a_handout_made_before_the_brief_field_existed_reads_empty():
    from gatekeeper import research
    class Data:   # a graph row with no brief at all
        root = str(TEAM_FILE.parent)
        def _read(self, fn): return fn()
        def _rows(self, q): return [{"id": "handout-x-1", "at": "t", "laptop": "l", "by": "", "why": "w", "part": CAL}] if "HANDS" in q and "REPLACES" not in q else []
    import unittest.mock as m
    with m.patch.object(research, "_kinds_in_force", return_value=kinds_mod.load(TEAM_FILE)):
        assert handout.current(Data())[CAL]["brief"] == ""


def test_hand_out_writes_an_empty_brief(world, ups):
    two_copies(world, ups)
    handout.hand_out(world.laptop, PLAN, BOTH, NAMES)
    assert [r["brief"] for r in items_of(world.laptop)] == [""]
    assert handout.clean_brief(" x ") == "x" and handout.BRIEF_MAX == 2000


# ---- hand_out and current on two copies ---------------------------------------------------------

def test_hand_out_on_a_records_for_a_only_and_a_second_call_hands_out_another_part(world, ups):
    up_a, up_b = two_copies(world, ups)
    got = handout.hand_out(world.laptop, PLAN, BOTH, NAMES)
    assert got["part"] == CAL and got["handout"].startswith("handout-laptop-")
    assert got["why"] == "Background saver is the next open part in the plan, and this laptop has room."
    rows = items_of(world.laptop)
    assert [(r["id"], r["part"], r["laptop"], r["by"], r["why"]) for r in rows] == [
        (got["handout"], CAL, "laptop", "", got["why"])]
    assert items_of(world.cloud) == []   # nothing was written for the other laptop
    again = handout.hand_out(world.laptop, PLAN, BOTH, NAMES)
    assert again["part"] == SIGNIN and again["part"] != CAL   # the first part is not handed out twice
    assert {r["part"]: r["laptop"] for r in items_of(world.laptop)} == {CAL: "laptop", SIGNIN: "laptop"}
    assert all(r["laptop"] == "laptop" for r in items_of(world.laptop))
    # nothing left for this laptop: nothing recorded
    assert handout.hand_out(world.laptop, [CAL, SIGNIN], BOTH, NAMES) is None
    assert handout.hand_out(world.laptop, PLAN, {"cloud": room()}, NAMES) is None   # this laptop is not taking work
    assert len(items_of(world.laptop)) == 2
    sync_all(world, up_a, up_b)
    assert now_of(world.laptop) == now_of(world.cloud)
    assert set(now_of(world.cloud)) == {CAL, SIGNIN}


def test_hand_out_gives_a_part_whose_files_this_laptop_changed_first(world, ups):
    two_copies(world, ups)
    got = handout.hand_out(world.laptop, PLAN, BOTH, NAMES, files_by={MATCH: ["laptop"]})
    assert got["part"] == MATCH
    assert got["why"] == "History is open, and this laptop's helpers already changed its files."


def test_a_taken_back_part_shows_as_taken_back_and_stays_out_of_hand_out(world, ups):
    up_a, up_b = two_copies(world, ups)
    hid = handout.record(world.laptop, CAL, "laptop", "first")
    time.sleep(1.1)
    back = handout.record(world.laptop, CAL, "", "Jonathan asked for it back.", by=JONATHAN, replaces=hid)
    got = now_of(world.laptop)[CAL]
    assert got["handout"] == back and got["laptop"] == "" and got["by"] == JONATHAN
    before = items_of(world.laptop)
    # a part a person took back is never handed out by the program: nothing is recorded for it
    assert handout.hand_out(world.laptop, [CAL], BOTH, NAMES) is None
    assert items_of(world.laptop) == before and now_of(world.laptop)[CAL]["handout"] == back
    other = handout.hand_out(world.laptop, [CAL, SIGNIN], BOTH, NAMES)
    assert other["part"] == SIGNIN   # the others still go out
    # only a person handing it through the talk box moves it again
    again = handout.record(world.laptop, CAL, "laptop", "Jonathan handed it back.", by=JONATHAN, replaces=back)
    assert now_of(world.laptop)[CAL]["handout"] == again
    sync_all(world, up_a, up_b)
    assert now_of(world.cloud) == now_of(world.laptop)


def test_a_persons_handout_moves_the_part_and_wins(world, ups):
    up_a, up_b = two_copies(world, ups)
    mine = handout.hand_out(world.laptop, PLAN, BOTH, NAMES)
    sync_all(world, up_a, up_b)
    up_a, up_b = (ups(world.laptop, world.shared, L, every="30").ready(),
                  ups(world.cloud, world.shared, C, every="30").ready())
    assert now_of(world.cloud)[CAL]["laptop"] == "laptop"
    # Jonathan, on the cloud copy, moves the part to the cloud laptop, replacing the one in force
    moved = handout.record(world.cloud, CAL, "cloud", "Asked for in Talk: “give it to cloud”", by=JONATHAN,
                           replaces=mine["handout"])
    got = now_of(world.cloud)[CAL]
    assert got["handout"] == moved and got["laptop"] == "cloud" and got["by"] == JONATHAN
    sync_all(world, up_a, up_b)
    assert now_of(world.laptop) == now_of(world.cloud)
    assert now_of(world.laptop)[CAL]["handout"] == moved   # the earlier one is replaced on both copies


def test_a_persons_handout_that_replaces_nothing_still_beats_the_programs_even_when_older_or_later(world, ups):
    up_a, up_b = two_copies(world, ups)
    program = handout.record(world.laptop, CAL, "laptop", "program chose it")   # earlier
    time.sleep(1.1)
    person = handout.record(world.cloud, CAL, "cloud", "person asked", by=JONATHAN)  # later, written apart
    sync_all(world, up_a, up_b)
    for root in (world.laptop, world.cloud):
        assert now_of(root)[CAL]["handout"] == person
    assert {r["id"] for r in items_of(world.cloud)} == {program, person}


def test_two_handouts_for_one_part_written_apart_resolve_the_same_way_on_both_copies(world, ups):
    up_a, up_b = two_copies(world, ups)
    a = handout.hand_out(world.laptop, [CAL], {"laptop": room()}, NAMES)
    b = handout.hand_out(world.cloud, [CAL], {"cloud": room()}, NAMES)
    assert a["part"] == b["part"] == CAL and a["handout"] != b["handout"]   # a double take, written apart
    sync_all(world, up_a, up_b)
    on_a, on_b = now_of(world.laptop), now_of(world.cloud)
    assert on_a == on_b and set(on_a) == {CAL}
    rows = {r["id"]: r for r in items_of(world.laptop)}
    assert set(rows) == {a["handout"], b["handout"]}
    first_in_force = min(rows.values(), key=lambda r: (r["at"], r["laptop"], r["id"]))
    assert on_a[CAL]["handout"] == first_in_force["id"] and on_a[CAL]["laptop"] == first_in_force["laptop"]


def test_the_same_second_goes_to_the_smaller_laptop_name_then_the_id(world, ups):
    # `current` is a function of the rows only: build the rows by hand for the tie-break
    class Fake:
        root = world.laptop

        def __init__(self, rows, replaced=()):
            self.rows, self.replaced = rows, replaced

        def _read(self, ask):
            return ask()

        def _rows(self, statement, params=None):
            return self.rows if "HANDS" in statement else [{"id": i} for i in self.replaced]

    two_copies(world, ups)
    row = lambda id, at, laptop, by="": {"id": id, "at": at, "laptop": laptop, "by": by, "why": "", "part": CAL}
    same = Fake([row("h-b", "2026-12-06T10:00:00Z", "zed"), row("h-a", "2026-12-06T10:00:00Z", "amy"),
                 row("h-c", "2026-12-06T09:00:00Z", "zed", by="jonathan")])
    assert handout.current(same)[CAL]["handout"] == "h-c"   # a person's first
    same = Fake([row("h-b", "2026-12-06T10:00:00Z", "zed"), row("h-a", "2026-12-06T10:00:00Z", "amy"),
                 row("h-d", "2026-12-06T10:00:01Z", "aaa")])
    assert handout.current(same)[CAL]["handout"] == "h-a"   # the earliest, then the smaller name
    replaced = Fake(same.rows, replaced=["h-a"])
    assert handout.current(replaced)[CAL]["handout"] == "h-b"   # one another REPLACES is not in force
    assert handout.current(Fake([row("h-x", "", "x")], replaced=["h-x"])) == {}


# ---- a copy made before handouts ----------------------------------------------------------------

@pytest.fixture
def old_world(tmp_path, monkeypatch):
    """A laptop copy on the team's kinds before talk turns and handouts, with the helper slip of the lines it
    then listed."""
    assert b"Handout" not in OLD_FILE.read_bytes()
    monkeypatch.setattr(test_changes, "TEAM_FILE", OLD_FILE)
    w = World(tmp_path)
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], [x for x in (hooks._HOOK_SLIP_LINES[:hooks._HOOK_SLIP_LINES.index("link SaidBack OF Version") + 1] + tuple(research.SLIP_LINES[:-len(research.SHELF_SLIP_LINES)])) if "Option" not in x.split()], 2)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def test_an_old_copy_gives_nothing_and_refuses_then_takes_the_upgrade_and_the_newer_slip(old_world, ups):
    world = old_world
    up = start_up(world, ups)
    sign(world, up, first())
    no_kinds = "This copy's kinds have no handouts yet; ./start offers the upgrade."
    assert handout.may_record(world.laptop) == (False, no_kinds)
    assert refused(world.laptop, CAL, "laptop", "why") == no_kinds
    assert now_of(world.laptop) == {}
    with pytest.raises(handout.HandoutError, match="no handouts yet"):
        handout.hand_out(world.laptop, PLAN, {"laptop": room()})
    up.stop()
    gk = Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    try:
        assert gk.upgrade_kinds((REPO / "kinds" / "team.toml").read_bytes(), world.owner).outcome == "accepted"
    finally:
        gk.close()
    up = start_up(world, ups)
    no_slip = "This laptop's helper slip does not allow handouts yet; ./start offers a newer one."
    assert handout.may_record(world.laptop) == (False, no_slip)
    assert refused(world.laptop, CAL, "laptop", "why") == no_slip
    assert now_of(world.laptop) == {}
    up.stop()
    copy = Copy.open(world.laptop)
    book, _ = load_slipbook(copy)
    text = start.helper_slip_job(copy, L, book.current(L))
    assert text is not None
    install_slip(copy, text, keys.sign(world.owner, text))
    assert start.helper_slip_job(Copy.open(world.laptop), L, load_slipbook(Copy.open(world.laptop))[0].current(L)) is None
    up = start_up(world, ups)
    assert handout.may_record(world.laptop) == (True, "")
    hid = handout.record(world.laptop, CAL, "laptop", "Background saver is open.")
    assert now_of(world.laptop)[CAL]["handout"] == hid
    got = handout.hand_out(world.laptop, [CAL, SIGNIN], {"laptop": room()}, NAMES)
    assert got["part"] == SIGNIN
