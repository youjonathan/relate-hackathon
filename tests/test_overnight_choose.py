"""What All-Nighter chooses for a night (switch `orchestrator_decides`, docs/orchestrator.md): the stop time, the spending cap, the
helpers at once, Codex, the test command and the one line that says so. No model and no real `codex`: a stand-in script answers."""
import json
import os
import stat
import time
from datetime import datetime, timedelta, timezone

import pytest

from gatekeeper import switches
from gatekeeper.overnight import choose, layout, slots, testcmd
from test_demo_state import clock  # noqa: F401  (fixture)
from test_demo_state import world as event_world  # noqa: F401  (fixture, named event_world here: this file has its own `world`)
from test_event_state import with_event
from test_event_statements import DEADLINE

LA, TOKYO = "America/Los_Angeles", "Asia/Tokyo"
NOW = datetime(2026, 12, 10, 20, 0, tzinfo=timezone.utc)   # 12:00 noon in Los Angeles


@pytest.fixture(autouse=True)
def switch_on(monkeypatch):
    names = [n for n in os.environ.get("RELATE_SWITCHES_ON", "").split(",") if n.strip()]
    monkeypatch.setenv("RELATE_SWITCHES_ON", ",".join(names + ["orchestrator_decides"]))


def stamp(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


# ---- the switch ------------------------------------------------------------------------------

def test_switch_on_and_off(monkeypatch, orchestrator_decides_off):
    assert choose.is_on() is False
    monkeypatch.setenv("RELATE_SWITCHES_ON", "orchestrator_decides")
    assert choose.is_on() is True


# ---- stop_time -------------------------------------------------------------------------------

def test_deadline_hours_ahead_stops_an_hour_before():
    when, why = choose.stop_time(stamp(NOW + timedelta(hours=6)), NOW, LA)
    assert when == NOW + timedelta(hours=5)
    assert when.tzinfo is not None and when.utcoffset() == timedelta(0)
    assert why == "the deadline is 6:00 PM, so it stops an hour before to land and check the work"


def test_deadline_edges_of_the_hour_band():
    when, _ = choose.stop_time(stamp(NOW + timedelta(minutes=76)), NOW, LA)
    assert when == NOW + timedelta(minutes=16)
    when, why = choose.stop_time(stamp(NOW + timedelta(minutes=75)), NOW, LA)
    assert when == NOW + timedelta(minutes=60)
    assert "under an hour away" in why


def test_deadline_thirty_minutes_away_stops_fifteen_before():
    when, why = choose.stop_time(stamp(NOW + timedelta(minutes=30)), NOW, LA)
    assert when == NOW + timedelta(minutes=15)
    assert why == "the deadline is 12:30 PM, under an hour away, so it stops 15 minutes before it"


def test_deadline_under_fifteen_minutes_or_past_uses_the_morning_stop():
    for ahead in (timedelta(minutes=10), timedelta(minutes=15), timedelta(minutes=-5)):
        when, why = choose.stop_time(stamp(NOW + ahead), NOW, LA)
        assert when == utc(2026, 12, 11, 16, 0)   # 08:00 in Los Angeles
        assert why.endswith("so it stops at tomorrow 8:00 AM")
    assert "less than 15 minutes away" in choose.stop_time(stamp(NOW + timedelta(minutes=10)), NOW, LA)[1]
    assert "has passed" in choose.stop_time(stamp(NOW - timedelta(minutes=5)), NOW, LA)[1]


def test_no_event_stops_at_eight_local():
    when, why = choose.stop_time(None, NOW, LA)
    assert when == utc(2026, 12, 11, 16, 0)
    assert why == "there is no event deadline tonight, so it stops at tomorrow 8:00 AM"
    assert choose.stop_time("", NOW, LA)[0] == when
    assert choose.stop_time("not a time", NOW, LA)[0] == when


def test_eight_today_when_it_is_still_ahead_by_fifteen_minutes():
    early = utc(2026, 12, 10, 15, 44)   # 07:44 in Los Angeles
    when, why = choose.stop_time(None, early, LA)
    assert when == utc(2026, 12, 10, 16, 0)
    assert why.endswith("so it stops at 8:00 AM")
    near = utc(2026, 12, 10, 15, 50)    # 07:50: eight is under 15 minutes away
    assert choose.stop_time(None, near, LA)[0] == near + timedelta(hours=24)   # tomorrow's eight is 24h10m away: held to a day
    exact = utc(2026, 12, 10, 15, 45)   # 07:45: exactly 15 minutes
    assert choose.stop_time(None, exact, LA)[0] == utc(2026, 12, 10, 16, 0)


def test_deadline_more_than_a_day_away():
    far = NOW + timedelta(hours=24, minutes=1)
    when, why = choose.stop_time(stamp(far), NOW, LA)
    assert when == utc(2026, 12, 11, 16, 0)
    assert why == "the deadline is tomorrow 12:01 PM, more than a day away, so it stops at tomorrow 8:00 AM"
    edge, _ = choose.stop_time(stamp(NOW + timedelta(hours=24)), NOW, LA)
    assert edge == NOW + timedelta(hours=23)
    later, why = choose.stop_time(stamp(NOW + timedelta(days=3)), NOW, LA)
    assert later == utc(2026, 12, 11, 16, 0) and "the deadline is Sunday 12:00 PM, more than a day away" in why


def test_time_zones_change_the_local_eight():
    when, why = choose.stop_time(None, NOW, TOKYO)    # 05:00 in Tokyo on the 11th
    assert when == utc(2026, 12, 10, 23, 0)
    assert why.endswith("so it stops at 8:00 AM")
    when, why = choose.stop_time(stamp(NOW + timedelta(hours=6)), NOW, TOKYO)   # 11:00 PM in Tokyo
    assert when == NOW + timedelta(hours=5)
    assert why.startswith("the deadline is 11:00 AM")   # 02:00 UTC the 11th is 11:00 in Tokyo, the same day
    zone = datetime.now().astimezone().tzinfo
    assert choose.stop_time(None, NOW, zone)[0] > NOW


def test_never_more_than_a_day_after_now_when_the_clocks_change():
    now = utc(2026, 10, 31, 15, 10)   # 08:10 in Los Angeles, the night before the clocks go back
    when, _ = choose.stop_time(None, now, LA)
    assert when == now + timedelta(hours=24)


# ---- spending --------------------------------------------------------------------------------

def test_spending_default_and_why_words():
    readings = {"claude": {"room": "room", "left": 70}}
    cap, why = choose.spending(readings)
    assert cap == {"kind": "room", "keep": 10, "hours": 6.0, "tools": {"claude": {"left": 70}}}
    assert why == "leaving each account a tenth of its usage free"
    assert choose.spending(readings, 50)[1] == "leaving each account half of its usage free"
    assert choose.spending(readings, 30)[1] == "leaving each account 30% of its usage free"
    assert choose.spending(readings, 50)[0]["keep"] == 50


def test_spending_a_tool_with_no_reading():
    readings = {"claude": {"room": "room", "left": 80}, "codex": {"room": "unknown", "left": None}}
    cap, why = choose.spending(readings)
    assert cap["tools"] == {"claude": {"left": 80}, "codex": {"left": None}}
    assert why.endswith("Codex gives no usage reading here, so its helpers stop after 6 helper-hours")
    cap, why = choose.spending({"claude": None, "codex": {"room": "room", "left": 40}})
    assert cap["tools"] == {"claude": {"left": None}, "codex": {"left": 40}}
    assert "Claude gives no usage reading here" in why and "Codex" not in why


# ---- helpers_at_once -------------------------------------------------------------------------

def test_helpers_use_the_laptop_number():
    assert choose.helpers_at_once(2, {"claude": {"room": "room", "left": 70}}) == (2, "this laptop allows 2 at once")
    assert choose.helpers_at_once(4, {"claude": {"room": "room", "left": 30}}) == (4, "this laptop allows 4 at once")


def test_helpers_drop_to_one_when_the_best_usage_left_is_low():
    count, why = choose.helpers_at_once(3, {"claude": {"room": "near", "left": 20}})
    assert (count, why) == (1, "Claude has 20% of its usage left, so one helper at a time")
    # the best among the tools that have a reading decides; a tool with none is not counted
    assert choose.helpers_at_once(3, {"claude": {"room": "near", "left": 20}, "codex": {"room": "room", "left": 60}})[0] == 3
    assert choose.helpers_at_once(3, {"claude": {"room": "near", "left": 20}, "codex": {"room": "unknown", "left": None}})[0] == 1
    assert choose.helpers_at_once(3, {"claude": None, "codex": None})[0] == 3
    assert choose.helpers_at_once(1, {"claude": {"room": "near", "left": 0}})[0] == 1


# ---- codex_choice ----------------------------------------------------------------------------

def test_codex_choice():
    assert choose.codex_choice(True, True) == (True, "Codex is installed and signed in here")
    assert choose.codex_choice(False, False) == (False, "Codex is not installed here")
    assert choose.codex_choice(False, True) == (False, "Codex is not installed here")
    assert choose.codex_choice(True, False) == (False, "Codex is installed here but not signed in")


# ---- line ------------------------------------------------------------------------------------

def make_choice(**over):
    base = {"takes_next": True, "until": stamp(NOW + timedelta(hours=5)),
            "cap": {"kind": "room", "keep": 10, "hours": 6.0, "tools": {"claude": {"left": 80}}},
            "test": "pytest -q", "helpers": 3, "codex": False,
            "why": {"until": "the deadline is 6:00 PM, so it stops an hour before to land and check the work"},
            "changed": {}}
    base.update(over)
    return base


def test_line_with_parts():
    assert choose.line(make_choice(), NOW, LA, ["Groundwork", "Texts"]) == (
        "Building Groundwork and Texts until 5:00 PM (the deadline is 6:00 PM), on 3 helpers, "
        "leaving each of you a tenth of your usage; tests: `pytest -q`.")


def test_line_without_parts_with_codex_and_other_keeps():
    text = choose.line(make_choice(codex=True), NOW, LA)
    assert text.startswith("Building the plan's next ready parts until 5:00 PM (the deadline is 6:00 PM), on 3 helpers with Codex too, ")
    assert "half of your usage" in choose.line(make_choice(cap={"keep": 50}), NOW, LA)
    assert "20% of your usage" in choose.line(make_choice(cap={"keep": 20}), NOW, LA)
    assert "on 1 helper," in choose.line(make_choice(helpers=1), NOW, LA)
    assert choose.line(make_choice(), NOW, LA, ["Groundwork"]).startswith("Building Groundwork until")
    assert choose.line(make_choice(), NOW, LA, ["A", "B", "C"]).startswith("Building A, B and C until")


def test_line_with_no_test_command():
    text = choose.line(make_choice(test=None), NOW, LA)
    assert text.endswith("; no test command was found, so nothing merges and each branch waits for a person by name.")


def test_line_is_at_most_300_characters_and_cuts_why_first():
    long_parts = [f"Part number {n} with a long title" for n in range(12)]
    text = choose.line(make_choice(test="pytest -q " + "x" * 400), NOW, LA, long_parts)
    assert len(text) <= 300
    assert text.startswith("Building 12 parts until 5:00 PM")
    medium = [f"Part {n:02d} title" for n in range(9)]
    text = choose.line(make_choice(), NOW, LA, medium)
    assert len(text) <= 300
    assert "tests: `pytest -q`." in text
    assert choose.line(make_choice(), NOW, LA, ["Groundwork"]).count("(the deadline is 6:00 PM)") == 1


def test_line_names_a_day_when_it_is_not_today():
    text = choose.line(make_choice(until=stamp(utc(2026, 12, 11, 16, 0))), NOW, LA)
    assert "until tomorrow 8:00 AM" in text


# ---- decide ----------------------------------------------------------------------------------

@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("TZ", LA)    # `decide` writes times in the system's zone
    time.tzset()
    for sub in ("project", "home", "copy", "claude"):
        (tmp_path / sub).mkdir()
    kit = layout.Kit(project=tmp_path / "project", home=tmp_path / "home", copy=tmp_path / "copy", mode="m", person="jonathan",
                     python="python3", src="src", relate=None)
    monkeypatch.setattr(choose, "_event_deadline", lambda copy: stamp(NOW + timedelta(hours=6)))
    monkeypatch.setattr(testcmd, "find", lambda project: ("pytest -q", "from the Python tests"))
    stand_in = tmp_path / "codex"
    signed = tmp_path / "signed-in"
    stand_in.write_text(f'#!/bin/sh\ncase "$1" in --version) exit 0;; login) [ -e "{signed}" ] && exit 0; exit 1;; esac\nexit 2\n')
    stand_in.chmod(stand_in.stat().st_mode | stat.S_IXUSR)
    environ = {"PATH": os.environ.get("PATH", ""), "CLAUDE_CONFIG_DIR": str(tmp_path / "claude"), "CODEX_HOME": str(tmp_path / "codex-home")}

    class World:
        pass
    w = World()
    w.kit, w.environ, w.codex, w.signed, w.tmp = kit, environ, str(stand_in), signed, tmp_path

    def status(left):
        data = {"at": stamp(NOW - timedelta(minutes=5)),
                "rate_limits": {"five_hour": {"used_percentage": 100 - left, "resets_at": (NOW + timedelta(hours=3)).timestamp()}}}
        (kit.copy / "claude-room.json").write_text(json.dumps(data))
    w.status = status

    def decide(changes=None, codex=None):
        return choose.decide(kit, NOW, changes, environ, codex_cmd=codex or str(tmp_path / "missing-codex"))
    w.decide = decide
    yield w
    monkeypatch.undo()
    time.tzset()


def row(setting, value, by="Jonathan"):
    return {"id": "runchange-x-1", "setting": setting, "value": value, "laptop": "", "by": by, "why": "", "at": stamp(NOW)}


def test_decide_defaults(world):
    world.status(80)
    got = world.decide()
    assert got["takes_next"] is True
    assert got["until"] == stamp(NOW + timedelta(hours=5))
    assert got["cap"] == {"kind": "room", "keep": 10, "hours": 6.0, "tools": {"claude": {"left": 80}}}
    assert got["test"] == "pytest -q" and got["helpers"] == 2 and got["codex"] is False
    assert got["changed"] == {}
    assert got["why"]["codex"] == "Codex is not installed here"
    assert got["why"]["helpers"] == "this laptop allows 2 at once"
    assert got["why"]["until"].startswith("the deadline is ")
    assert got["why"]["cap"] == "leaving each account a tenth of its usage free"
    assert "pytest -q" in got["why"]["test"] and "from the Python tests" in got["why"]["test"]
    assert got["line"] == choose.line(got, NOW)
    assert len(got["line"]) <= 300


def test_decide_with_no_event_and_no_reading(world, monkeypatch):
    monkeypatch.setattr(choose, "_event_deadline", lambda copy: None)
    got = world.decide()
    assert got["until"] == stamp(choose.stop_time(None, NOW)[0])
    assert got["why"]["until"].startswith("there is no event deadline tonight")
    assert got["cap"]["tools"] == {"claude": {"left": None}}
    assert "Claude gives no usage reading here" in got["why"]["cap"]


def test_decide_no_test_command(world, monkeypatch):
    monkeypatch.setattr(testcmd, "find", lambda project: (None, "no test command was found in a Makefile"))
    got = world.decide()
    assert got["test"] is None and got["why"]["test"] == "no test command was found in a Makefile"
    assert "nothing merges" in got["line"]


def test_decide_codex_installed_and_signed_in(world):
    world.status(80)
    assert world.decide(codex=world.codex)["codex"] is False and \
        world.decide(codex=world.codex)["why"]["codex"] == "Codex is installed here but not signed in"
    world.signed.write_text("")
    got = world.decide(codex=world.codex)
    assert got["codex"] is True and got["why"]["codex"] == "Codex is installed and signed in here"
    assert set(got["cap"]["tools"]) == {"claude", "codex"}
    assert got["cap"]["tools"]["codex"] == {"left": None}    # no Codex session files in the stand-in home
    assert "Codex gives no usage reading here" in got["why"]["cap"]
    assert "with Codex too" in got["line"]


def test_decide_reads_the_codex_room(world):
    world.status(80)
    world.signed.write_text("")
    day = world.tmp / "codex-home" / "sessions" / NOW.strftime("%Y") / NOW.strftime("%m") / NOW.strftime("%d")
    day.mkdir(parents=True)
    event = {"timestamp": stamp(NOW - timedelta(minutes=2)), "type": "event_msg",
             "payload": {"type": "token_count", "rate_limits": {"primary": {"used_percent": 25, "window_minutes": 300,
                                                                           "resets_at": int((NOW + timedelta(hours=2)).timestamp())}}}}
    (day / "rollout-1.jsonl").write_text(json.dumps(event) + "\n")
    got = world.decide(codex=world.codex)
    assert got["cap"]["tools"]["codex"] == {"left": 70}   # 75 left, rounded down to a multiple of 10


def test_decide_low_usage_gives_one_helper(world):
    world.status(20)
    got = world.decide()
    assert got["helpers"] == 1 and got["why"]["helpers"] == "Claude has 20% of its usage left, so one helper at a time"


def test_decide_uses_the_laptop_slot_number(world):
    world.status(80)
    slots.settings_path(world.kit.home).parent.mkdir(parents=True)
    slots.settings_path(world.kit.home).write_text(json.dumps({"helpers": 3}))
    assert world.decide()["helpers"] == 3


def test_a_change_overrides_until(world):
    world.status(80)
    want = NOW + timedelta(hours=3)
    got = world.decide({"until": row("until", stamp(want))})
    assert got["until"] == stamp(want)
    assert got["why"]["until"] == "as Jonathan asked in Talk, so it stops at 3:00 PM"
    assert got["changed"] == {"until": row("until", stamp(want))}
    assert "(as Jonathan asked in Talk)" in got["line"]


def test_an_until_change_is_held_inside_one_day_after_now(world):
    far = world.decide({"until": row("until", stamp(NOW + timedelta(hours=40)))})
    assert far["until"] == stamp(NOW + timedelta(hours=24)) and "held to within a day" in far["why"]["until"]
    past = world.decide({"until": row("until", stamp(NOW - timedelta(hours=1)))})
    assert past["until"] == stamp(NOW + timedelta(minutes=1)) and "is past" in past["why"]["until"]


def test_a_change_overrides_keep(world):
    world.status(80)
    got = world.decide({"keep": row("keep", "50", "Emma")})
    assert got["cap"]["keep"] == 50
    assert got["why"]["cap"] == "as Emma asked in Talk, leaving each account half of its usage free"
    assert "half of your usage" in got["line"]


def test_a_change_overrides_helpers_but_never_above_the_laptop(world):
    world.status(80)
    got = world.decide({"helpers": row("helpers", "1")})
    assert got["helpers"] == 1 and got["why"]["helpers"] == "as Jonathan asked in Talk, 1 at once"
    got = world.decide({"helpers": row("helpers", "4")})
    assert got["helpers"] == 2
    assert got["why"]["helpers"] == "as Jonathan asked in Talk for 4, but this laptop allows only 2 at once"
    assert got["changed"]["helpers"]["value"] == "4"


def test_a_change_to_codex(world):
    world.status(80)
    got = world.decide({"codex": row("codex", "on")}, codex=world.codex)       # installed, not signed in
    assert got["codex"] is False and "cannot be used" in got["why"]["codex"] and "not signed in" in got["why"]["codex"]
    got = world.decide({"codex": row("codex", "on")})                          # not installed
    assert got["codex"] is False and "Codex is not installed here" in got["why"]["codex"]
    world.signed.write_text("")
    got = world.decide({"codex": row("codex", "on")}, codex=world.codex)
    assert got["codex"] is True and got["why"]["codex"] == "as Jonathan asked in Talk, Codex is on"
    got = world.decide({"codex": row("codex", "off")}, codex=world.codex)
    assert got["codex"] is False and got["why"]["codex"] == "as Jonathan asked in Talk, no Codex tonight"
    assert set(got["cap"]["tools"]) == {"claude"}


def test_a_change_to_the_test_command(world):
    got = world.decide({"test": row("test", "make check")})
    assert got["test"] == "make check" and got["why"]["test"] == "as Jonathan asked in Talk, tests run with `make check`"
    got = world.decide({"test": row("test", "")})
    assert got["test"] is None and got["why"]["test"] == "as Jonathan asked in Talk, there is no test command"
    assert "nothing merges" in got["line"]


def test_decide_runs_codex_without_a_shell_and_with_the_environ_given(world, tmp_path):
    script = tmp_path / "codex-env"
    script.write_text('#!/bin/sh\n[ "$ONLY_HERE" = "yes" ] || exit 1\nexit 0\n')
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    world.environ["ONLY_HERE"] = "yes"
    assert world.decide(codex=str(script))["codex"] is True
    del world.environ["ONLY_HERE"]
    assert world.decide(codex=str(script))["codex"] is False


def test_event_deadline_of_a_folder_that_is_not_a_copy_is_none(tmp_path):
    assert choose._event_deadline(tmp_path) is None


def test_event_deadline_is_read_from_a_real_copy_with_an_event(event_world, clock):
    with_event(event_world, clock)
    assert choose._event_deadline(event_world.laptop) == DEADLINE[0] == "2026-12-12T02:00:00Z"
