"""Taking work (docs/kinds.md, "Taking work"): the record of a laptop saying it is taking work until a time. `record` through a
real running `up` as the laptop's helper, `newest` read back on two copies after a sync, `live` over the rows, and a copy made
with the kinds before it.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

from datetime import datetime, timedelta, timezone

import pytest

import test_changes
from gatekeeper import hooks, keys, pins, start, taking
from gatekeeper import kinds as kinds_mod
from gatekeeper import kindsupgrade
from gatekeeper.copy import Copy, install_slip, load_slipbook
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.pagedata import PageData
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import C, L, REPO, TEAM_FILE, World, first
from test_handout_records import sync_all, two_copies, world  # noqa: F401  (the `world` fixture)
from test_hooks import sign, start as start_up
from test_research_notes import helper_slip_text

OLD_FILE = REPO / "tests" / "fixtures" / "team-before-taking.toml"  # the team kinds before taking work
NOW = datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc)
FAR = "2099-01-01T00:00:00Z"
PAST = "2020-01-01T00:00:00Z"


def newest_of(root):
    data = PageData(root)
    try:
        return taking.newest(data)
    finally:
        data.close()


def refused(*args):
    with pytest.raises(taking.TakingError) as e:
        taking.record(*args)
    text = str(e.value)
    assert "\n" not in text and "Traceback" not in text
    return text


# ---- the slip lines and the kinds ----------------------------------------------------------------

def test_the_slip_lines_are_the_contract_lines_and_a_slip_may_hold_each():
    from gatekeeper import slips
    assert taking.SLIP_LINES == ("add Taking (at, until, helpers, free)", "link Agent TAKES Taking")
    assert (taking.KIND, taking.FIELDS, taking.LINK) == ("Taking", ("at", "until", "helpers", "free"), "TAKES")
    assert (taking.EVERY_SECONDS, taking.FOR_SECONDS) == (300, 900)
    kinds = kinds_mod.load(TEAM_FILE)
    for line in taking.SLIP_LINES:
        slips.parse_grant(line, kinds)
    assert "Taking" not in kinds.signed_kinds and not any("Taking" in l for l in kinds.signed_links)
    from gatekeeper import giveback, notesrecords, design, partreport, productdrawing, research, runchange, signins   # the work list's lines come after taking's, then pins', the product drawing's and the part reports'
    tail = len(runchange.SLIP_LINES) + len(signins.SLIP_LINES) + len(giveback.SLIP_LINES) + len(notesrecords.SLIP_LINES) + len(pins.SLIP_LINES) + len(productdrawing.SLIP_LINES) + len(partreport.SLIP_LINES) + len(design.SLIP_LINES)
    assert hooks.SLIP_LINES[-len(taking.SLIP_LINES) - tail:-tail] == taking.SLIP_LINES


def test_the_newer_team_file_only_adds_to_the_one_before_taking():
    old, new = kinds_mod.loads(OLD_FILE.read_bytes()), kinds_mod.load(TEAM_FILE)
    assert kindsupgrade.problems(old, new) == [] and kindsupgrade.problems(new, old) != []
    assert set(new.fields) - set(old.fields) == {"Taking", "RunChange", "SignIn", "GiveBack", "NotesEdit", "Picture", "Pin", "PinReply", "PinState", "ProductDrawing", "PartReport", "DesignRound", "DesignVersion", "DesignAdvice", "DesignPick", "ReportWriting", "ReportSection", "Quote", "Reading"}
    assert set(new.links) - set(old.links) == {"TAKES", "CHANGES_RUN", "RUNS_UNDER", "TO_SIGNIN", "GIVES_BACK", "RETURNS", "GAVE_BACK", "CARRIES", "WROTE_NOTES", "NOTES_FROM", "PINNED_ON", "REPLIED", "DRAWS", "DRAWN_ON", "REPORTED", "REPORT_OF", "ROUND_ON", "ROUND_FOR", "ROUND_AFTER", "VERSION_OF", "SHOWN_AS", "MADE_VERSION", "ADVICE_OF", "ADVISED", "PICK_IN", "WRITES_UP", "CITES", "FOLLOWS_UP", "COMPARES", "QUOTES", "QUOTED_IN", "READS"}
    assert new.links["TAKES"] == {("Agent", "Taking")}


def test_the_switch_is_shipped_on():
    from gatekeeper import switches
    import json
    assert json.loads(switches.FILE.read_text(encoding="utf-8"))["runner_next"] is True


# ---- live: pure ----------------------------------------------------------------------------------

def test_live_counts_only_rows_whose_until_is_later_than_now():
    rows = [{"copy": "b", "until": "2026-12-09T12:00:01Z", "at": ""},
            {"copy": "a", "until": "2026-12-09T12:00:00Z", "at": ""},      # exactly now: not later
            {"copy": "c", "until": "2026-12-09T11:00:00Z", "at": ""},
            {"copy": "d", "until": "soon", "at": ""}, {"copy": "e", "until": None, "at": ""},
            {"copy": "f", "until": "2026-12-09T13:00:00Z", "at": ""}]
    assert taking.live(rows, NOW) == ["b", "f"]
    assert taking.live([], NOW) == []
    assert taking.live(rows, NOW + timedelta(hours=2)) == []


# ---- record --------------------------------------------------------------------------------------

def test_record_is_refused_in_one_plain_line_when_up_is_not_running(world):  # noqa: F811
    assert refused(world.laptop, FAR, 1, 1) == "All-Nighter is not running, so nothing was recorded."
    assert taking.may_record(world.laptop) == (False, "All-Nighter is not running, so nothing was recorded.")


def test_record_is_refused_for_a_bad_until_and_records_nothing(world, ups):  # noqa: F811
    up = start_up(world, ups)
    for bad in ("tomorrow", "2026-12-08 17:00:00", "2026-12-08T17:00:00+00:00", "2026-13-40T99:00:00Z", "", None, 5):
        assert refused(world.laptop, bad, 1, 1) == taking.BAD_UNTIL
    assert newest_of(world.laptop) == []
    assert taking.may_record(world.laptop) == (True, "")
    up.stop()


def test_a_record_round_trips_through_newest_with_the_gatekeepers_own_at(world, ups):  # noqa: F811
    up = start_up(world, ups)
    tid = taking.record(world.laptop, FAR, 1, 1)
    assert tid.startswith("taking-laptop-")
    rows = newest_of(world.laptop)
    assert len(rows) == 1 and rows[0]["copy"] == "laptop" and rows[0]["until"] == FAR
    assert rows[0]["at"] and rows[0]["at"] != FAR   # set by the gatekeeper, a time of writing
    assert taking.live(rows, datetime.now(timezone.utc)) == ["laptop"]
    up.stop()


def test_a_later_until_now_record_ends_a_laptop(world, ups):  # noqa: F811
    import time
    up = start_up(world, ups)
    taking.record(world.laptop, FAR, 1, 1)
    time.sleep(1.1)   # `at` has one-second steps; the item id breaks a tie either way, but keep the order plain
    taking.record(world.laptop, PAST, 1, 1)
    rows = newest_of(world.laptop)
    assert len(rows) == 1 and rows[0]["until"] == PAST
    assert taking.live(rows, datetime.now(timezone.utc)) == []
    up.stop()


def test_two_copies_each_record_and_after_a_sync_both_agree(world, ups):  # noqa: F811
    laptop_up, cloud_up = two_copies(world, ups)
    taking.record(world.laptop, FAR, 1, 1)
    taking.record(world.cloud, "2098-01-01T00:00:00Z", 1, 1)
    sync_all(world, laptop_up, cloud_up)
    a, b = newest_of(world.laptop), newest_of(world.cloud)
    assert a == b and [r["copy"] for r in a] == ["cloud", "laptop"]
    assert {r["copy"]: r["until"] for r in a} == {"laptop": FAR, "cloud": "2098-01-01T00:00:00Z"}
    assert taking.live(a, NOW) == ["cloud", "laptop"]


# ---- a copy made before taking work --------------------------------------------------------------

@pytest.fixture
def old_world(tmp_path, monkeypatch):
    """A laptop copy on the team's kinds before taking work, with the helper slip of every line it then listed."""
    assert b"Taking" not in OLD_FILE.read_bytes()
    monkeypatch.setattr(test_changes, "TEAM_FILE", OLD_FILE)
    w = World(tmp_path)
    from gatekeeper import giveback, notesrecords, design, partreport, productdrawing, research, runchange, signins   # the work list's, pins', the product drawing's and the part reports' lines came after taking's
    lines = [x for x in hooks.SLIP_LINES if x not in taking.SLIP_LINES + runchange.SLIP_LINES + signins.SLIP_LINES + giveback.SLIP_LINES + notesrecords.SLIP_LINES + pins.SLIP_LINES + productdrawing.SLIP_LINES + partreport.SLIP_LINES + design.SLIP_LINES + research.SHELF_SLIP_LINES]
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], lines, 2)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def test_an_old_copy_gives_nothing_and_refuses_then_takes_the_upgrade_and_the_newer_slip(old_world, ups):
    world = old_world
    up = start_up(world, ups)
    sign(world, up, first())
    no_kinds = taking.NO_KINDS
    assert newest_of(world.laptop) == []
    assert taking.may_record(world.laptop) == (False, no_kinds)
    assert refused(world.laptop, FAR, 1, 1) == no_kinds
    up.stop()
    gk = Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    try:
        assert gk.upgrade_kinds((REPO / "kinds" / "team.toml").read_bytes(), world.owner).outcome == "accepted"
    finally:
        gk.close()
    up = start_up(world, ups)
    assert taking.may_record(world.laptop) == (False, taking.NO_SLIP)
    assert refused(world.laptop, FAR, 1, 1) == taking.NO_SLIP
    assert newest_of(world.laptop) == []
    up.stop()
    copy = Copy.open(world.laptop)
    book, _ = load_slipbook(copy)
    text = start.helper_slip_job(copy, L, book.current(L))
    assert text is not None
    install_slip(copy, text, keys.sign(world.owner, text))
    up = start_up(world, ups)
    assert taking.may_record(world.laptop) == (True, "")
    tid = taking.record(world.laptop, FAR, 1, 1)
    rows = newest_of(world.laptop)
    assert tid.startswith("taking-laptop-") and [(r["copy"], r["until"]) for r in rows] == [("laptop", FAR)]
    up.stop()


# ---- helpers, and the newest of a tie ------------------------------------------------------------

def test_record_writes_helpers_and_newest_reads_it_as_a_number(world, ups):  # noqa: F811
    up = start_up(world, ups)
    taking.record(world.laptop, FAR, 3, 3)
    assert newest_of(world.laptop)[0]["helpers"] == 3
    import time
    time.sleep(1.1)
    taking.record(world.laptop, FAR, "12", "12")
    assert newest_of(world.laptop)[0]["helpers"] == 12
    up.stop()


def test_record_refuses_helpers_that_are_not_digits_and_records_nothing(world, ups):  # noqa: F811
    up = start_up(world, ups)
    for bad in ("two", "", "-1", "1.5", None, True, -1, 1.5, "1234"):
        assert refused(world.laptop, FAR, bad, 1) == taking.BAD_HELPERS
    assert newest_of(world.laptop) == []
    up.stop()


def test_record_writes_free_and_newest_reads_it_and_refuses_free_that_is_not_digits(world, ups):  # noqa: F811
    up = start_up(world, ups)
    taking.record(world.laptop, FAR, 3, 0)
    assert [(r["helpers"], r["free"]) for r in newest_of(world.laptop)] == [(3, 0)]
    import time
    time.sleep(1.1)
    taking.record(world.laptop, FAR, 3, "2")
    assert [(r["helpers"], r["free"]) for r in newest_of(world.laptop)] == [(3, 2)]
    for bad in ("two", "", "-1", None, True, -1, 1.5, "1234"):
        assert refused(world.laptop, FAR, 3, bad) == taking.BAD_FREE
    assert [r["free"] for r in newest_of(world.laptop)] == [2]
    up.stop()


def test_a_record_with_no_helpers_reads_as_none():
    rows = [{"agent": "agent-laptop-00000000000000a1", "id": "taking-laptop-1", "at": "2026-12-09T11:00:00Z",
             "until": FAR, "helpers": None, "free": None}]

    class Data:
        kinds = kinds_mod.load(TEAM_FILE)
        _rows = lambda self, q: rows
        _read = lambda self, fn: fn()
    assert taking.newest(Data()) == [{"copy": "laptop", "until": FAR, "at": "2026-12-09T11:00:00Z", "helpers": None, "free": None}]


def test_of_two_records_in_one_second_the_ending_one_wins_whatever_the_item_ids():
    at = "2026-12-09T11:00:00Z"
    ending = {"agent": "agent-laptop-00000000000000a1", "id": "taking-laptop-0001", "at": at,
              "until": at, "helpers": "2", "free": "0"}
    running = {"agent": "agent-laptop-00000000000000a1", "id": "taking-laptop-ffff", "at": at,
               "until": "2026-12-09T11:15:00Z", "helpers": "2", "free": "0"}

    class Data:
        kinds = kinds_mod.load(TEAM_FILE)
        _read = lambda self, fn: fn()

        def __init__(self, rows):
            self.rows = rows

        def _rows(self, q):
            return self.rows
    for rows in ([ending, running], [running, ending]):
        got = taking.newest(Data(rows))
        assert [(r["until"], r["helpers"]) for r in got] == [(at, 2)]
        assert taking.live(got, NOW) == []
    # a later `at` still beats an earlier one, and the larger id breaks a full tie
    later = dict(running, id="taking-laptop-0002", at="2026-12-09T11:00:01Z")
    assert taking.newest(Data([ending, later]))[0]["until"] == later["until"]
    twin = dict(ending, id="taking-laptop-0009")
    assert taking.newest(Data([ending, twin]))[0]["until"] == at
