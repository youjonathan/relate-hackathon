"""All-Nighter decides (switch `orchestrator_decides`): a start with no `--until` or `--cap` takes the settings
`choose.decide` gives, says them once in Talk, keeps to a usage line for each account and applies changes people make in
Talk while it runs. `choose.decide`, `choose.line` and the Talk record are replaced here; the stand-in `claude` and
temporary kits are the ones the other overnight tests use. No model is called and the Keychain is never read."""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from gatekeeper import talkrecords
from gatekeeper.overnight import choose, layout, runner, summary, usage
from gatekeeper.overnight.__main__ import main as overnight_main
from test_always_on import ups, wait_for  # noqa: F401
from test_hooks import world  # noqa: F401
from test_overnight_limits import hand_helper, hand_run, quiet_finish, reap  # noqa: F401
from test_overnight_run import CHOICE_MATCH, SIGNIN, kitchen, say, start_in_process  # noqa: F401

LINE = "Building History until 5:00 PM, on 3 helpers, leaving each of you a tenth of your usage."


def stamp(delta):
    return (datetime.now(timezone.utc) + delta).strftime("%Y-%m-%dT%H:%M:%SZ")


def choice(**more):
    out = {"takes_next": True, "until": stamp(timedelta(hours=3)),
           "cap": {"kind": "room", "keep": 10, "hours": 6.0, "tools": {"claude": {"left": 80}}},
           "test": None, "helpers": 3, "codex": False,
           "why": {"until": "the deadline is far", "cap": "a tenth", "test": "none found", "helpers": "3 fit",
                   "codex": "not installed"}, "changed": {}}
    out.update(more)
    return out


@pytest.fixture
def decides(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "orchestrator_decides")
    seen = {"turns": []}

    def decide(kit, now, changes=None, environ=None, claude_cmd="claude", codex_cmd="codex"):
        seen["args"] = (changes, claude_cmd, codex_cmd)
        return seen.get("choice") or choice()

    monkeypatch.setattr(choose, "decide", decide)
    monkeypatch.setattr(choose, "line", lambda c, now, tz=None, parts=None: seen.setdefault("lines", []).append(
        (dict(c), parts)) or LINE)
    monkeypatch.setattr(runner, "run_changes_now", lambda kit, now: {})
    monkeypatch.setattr(talkrecords, "record_turn", lambda copy, tid, turn, person, kind="asked", **k: seen["turns"].append(
        (tid, turn, person, kind)) or [])
    return seen


def argv_no_until(kitchen, *more, parts=(CHOICE_MATCH,)):
    out = ["start", "--parts", *parts, "--claude", kitchen.claude_cmd, *kitchen.where()]
    return out + list(more)


def test_a_decided_start_fills_the_settings_prints_the_line_first_and_says_it_in_talk(kitchen, decides, capsys, monkeypatch):
    out = start_in_process(kitchen, monkeypatch, capsys, argv_no_until(kitchen))
    assert out.splitlines()[0] == LINE
    assert "when every account is down to its usage line (keeping a tenth of each account's usage free)" in out
    data = kitchen.data()
    settings = data["settings"]
    assert settings["decided"] is True and settings["choice"]["line"] == LINE
    assert settings["choice"]["why"]["helpers"] == "3 fit"
    assert settings["cap"]["kind"] == "room" and settings["helpers"] == 3 and settings["test"] is None
    assert settings["codex"] is False and "takes_next" not in settings
    lines = decides["lines"]
    assert lines[0][1] == ["History"] or lines[0][1]   # the parts it starts on, since --parts named them
    [(tid, turn, person, kind)] = decides["turns"]
    assert kind == "says" and person == "" and turn["sentences"][0]["text"] == LINE and tid.startswith("talkturn-")
    assert decides["args"][1] == kitchen.claude_cmd


def test_a_decided_start_with_no_parts_takes_the_plans_next_parts(kitchen, decides, capsys, monkeypatch):
    out = start_in_process(kitchen, monkeypatch, capsys, ["start", "--claude", kitchen.claude_cmd, *kitchen.where()])
    assert out.splitlines()[0] == LINE
    assert "takes the plan's next ready parts itself" in out
    assert kitchen.data()["settings"]["takes_next"] is True
    assert decides["lines"][0][1] is None


def test_flags_given_win_over_the_decided_values(kitchen, decides, capsys, monkeypatch):
    start_in_process(kitchen, monkeypatch, capsys, argv_no_until(kitchen, "--helpers", "1", "--test", kitchen.test_cmd))
    settings = kitchen.data()["settings"]
    assert settings["helpers"] == 1 and settings["test"] == kitchen.test_cmd
    shown = decides["lines"][0][0]
    assert shown["helpers"] == 1 and shown["test"] == kitchen.test_cmd   # the line says what runs, flags included


def test_a_start_that_cannot_say_it_in_talk_notes_it_and_goes_on(kitchen, decides, capsys, monkeypatch):
    def refuse(*a, **k):
        raise talkrecords.TalkRecordError(talkrecords.NO_SLIP)

    monkeypatch.setattr(talkrecords, "record_turn", refuse)
    out = start_in_process(kitchen, monkeypatch, capsys, argv_no_until(kitchen))
    assert "Note: what it chose was not said in Talk: " in out and talkrecords.NO_SLIP in out
    assert any("not said in Talk" in n for n in kitchen.data()["notes"])


def test_with_the_switch_off_a_start_without_until_and_cap_is_refused_as_before(kitchen, capsys, monkeypatch, orchestrator_decides_off):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    assert overnight_main(["start", "--parts", CHOICE_MATCH, "--claude", kitchen.claude_cmd, *kitchen.where()]) == 1
    text = say(capsys)
    assert text.startswith("error: --until and --cap are needed, for example: ")
    assert not kitchen.runs()


def test_a_chosen_stop_time_out_of_range_is_refused(kitchen, decides, capsys, monkeypatch):
    decides["choice"] = choice(until=stamp(timedelta(hours=30)))
    assert overnight_main(argv_no_until(kitchen)) == 1
    text = say(capsys)
    assert "chose a stop time that is not within the next 24 hours" in text and "give --until and --cap" in text   # the terminal keeps its flag advice
    assert not kitchen.runs()


# ---- the usage line of each account -------------------------------------------------------------------------

def room_night(tmp_path, monkeypatch, lefts, claude_hours=0.0, codex_hours=0.0, codex_on=True):
    tmp_path.mkdir(parents=True, exist_ok=True)
    run, proj, home = hand_run(tmp_path)
    data = layout.read_json(run.run_json)
    data["settings"].update(claude=True, codex=codex_on, cap={"kind": "room", "keep": 10, "hours": 6.0, "tools": {}})
    layout.write_json(run.run_json, data)
    monkeypatch.setattr(usage, "room_lefts", lambda *a, **k: dict(lefts))
    helpers = [hand_helper(run, 1), hand_helper(run, 2)]
    for n, program, hours in ((1, "claude", claude_hours), (2, "codex", codex_hours)):
        record = layout.read_json(run.helper(n).record)
        record["program"] = program
        record["started_at"] = stamp(-timedelta(hours=hours)) if hours else record["started_at"]
        layout.write_json(run.helper(n).record, record)
    return run, helpers


def test_claude_at_its_line_stops_claude_helpers_only(tmp_path, monkeypatch, quiet_finish):
    run, helpers = room_night(tmp_path, monkeypatch, {"claude": 10, "codex": 60})
    try:
        night = runner.Night(run)
        records = runner._records(run)
        check = night.usage_check(records, datetime.now(timezone.utc))
        assert check["tools"]["claude"]["at_line"] and not check["tools"]["codex"]["at_line"] and not check["over"]
        night.apply_lines(check, records)
        assert layout.read_json(run.helper(1).record)["end_reason"] == "usage-line"
        assert layout.read_json(run.helper(2).record).get("end_reason") is None
        assert night.programs() == ["codex"]
        assert any("Claude is at its usage line" in n for n in night.data["notes"])
        assert "no Claude helper can be added now" in runner._refuse_start(night, "claude")
        assert runner._refuse_start(night, "codex") is None
        night.apply_lines(night.usage_check(runner._records(run), datetime.now(timezone.utc)), runner._records(run))
        assert sum("Claude is at its usage line" in n for n in night.data["notes"]) == 1   # said once
    finally:
        for h in helpers:
            reap(h["pid"])


def test_a_tool_with_no_reading_is_at_its_line_at_its_helper_hours_and_the_run_ends_when_all_are(tmp_path, monkeypatch, quiet_finish):
    run, helpers = room_night(tmp_path, monkeypatch, {"claude": 0}, codex_hours=2)
    try:
        night = runner.Night(run)
        check = night.usage_check(runner._records(run), datetime.now(timezone.utc))
        assert check["tools"]["codex"]["left"] is None and not check["tools"]["codex"]["at_line"]
        assert check["tools"]["claude"]["at_line"] and not check["over"]
    finally:
        for h in helpers:
            reap(h["pid"])
    run2, helpers2 = room_night(tmp_path / "b", monkeypatch, {"claude": 0}, codex_hours=7)
    try:
        night = runner.Night(run2)
        check = night.usage_check(runner._records(run2), datetime.now(timezone.utc))
        assert check["tools"]["codex"]["at_line"] and check["over"]
        night.look_for_stop()
        assert night.stop_reason == "cap" and night.cause == "usage-line"
        assert "every account is at its usage line" in check["line"]
    finally:
        for h in helpers2:
            reap(h["pid"])


def test_the_streams_of_claude_helpers_count_when_they_say_less_is_left(tmp_path, monkeypatch, quiet_finish):
    run, helpers = room_night(tmp_path, monkeypatch, {"claude": 80, "codex": 80})
    try:
        event = {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "rateLimitType": "five_hour",
                                                                   "utilization": 0.95}}
        with open(run.helper(1).stream, "a") as handle:
            handle.write(f"{stamp(timedelta())}\t{json.dumps(event)}\n")
        night = runner.Night(run)
        check = night.usage_check(runner._records(run), datetime.now(timezone.utc))
        assert check["tools"]["claude"]["left"] == 5 and check["tools"]["claude"]["at_line"]
    finally:
        for h in helpers:
            reap(h["pid"])


def test_the_words_say_the_line_plainly():
    cap = {"kind": "room", "keep": 10, "hours": 6.0, "tools": {}}
    assert usage.cap_words(cap) == "keeping a tenth of each account's usage free"
    assert usage.cap_clause(cap).startswith("when every account is down to its usage line")
    assert usage.cap_clause({"kind": "hours", "value": 6}) == "at the cap of 6h of helper time"
    assert "usage line" in summary._stop_sentence({"settings": {"cap": cap}, "stop_reason": "cap", "stop_cause": "usage-line"})


# ---- changes made in Talk while it runs ---------------------------------------------------------------------

def row(n, setting, value, by="Jonathan", at=None):
    return {"id": f"runchange-x-{n:016d}", "setting": setting, "value": value, "laptop": "", "by": by, "why": "",
            "at": at or stamp(timedelta(seconds=2)), "agent": "a"}


@pytest.fixture
def talking(tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "orchestrator_decides")
    run, proj, home = hand_run(tmp_path)
    data = layout.read_json(run.run_json)
    data["settings"].update(cap={"kind": "room", "keep": 10, "hours": 6.0, "tools": {}}, helpers=2, test="old-test")
    data["started_at"] = stamp(-timedelta(minutes=5))
    layout.write_json(run.run_json, data)
    night = runner.Night(run)
    rows = {}
    monkeypatch.setattr(runner, "run_changes_now", lambda kit, now: dict(rows))

    def look(*changes):
        rows.clear()
        rows.update({r["setting"]: r for r in changes})
        night.changes_at = None
        night.refresh_changes()
        return night

    night.look = look
    return night


def test_each_kind_of_change_is_applied_once_with_its_note(talking):
    night = talking
    later = stamp(timedelta(hours=2))
    night.look(row(1, "until", later))
    assert night.settings["until"] == later
    assert any(n.startswith("Changed in Talk by Jonathan: it now stops at ") and n.endswith(".") for n in night.data["notes"])
    night.look(row(2, "keep", "30"))
    assert night.settings["cap"]["keep"] == 30
    night.look(row(3, "helpers", "4"))
    assert night.settings["helpers"] == 4
    night.look(row(4, "codex", "off"))
    assert night.settings["codex_paused"] is True and "codex" not in night.programs()
    night.look(row(5, "test", "make check"))
    assert night.settings["test"] == "make check"
    night.look(row(6, "test", ""))
    assert night.settings["test"] is None
    assert any("nothing merges from now on" in n for n in night.data["notes"])
    count = len(night.data["notes"])
    night.look(row(6, "test", ""))   # the same row again: nothing more happens
    assert len(night.data["notes"]) == count
    assert len(layout.read_json(night.run.run_json)["applied_changes"]) == 6
    assert layout.read_json(night.run.run_json)["settings"]["cap"]["keep"] == 30   # saved in run.json


def test_codex_on_needs_codex_found_and_helpers_never_pass_the_laptops_own(talking, monkeypatch):
    night = talking
    monkeypatch.setattr(runner, "_codex_ready", lambda cmd, env: False)
    night.look(row(1, "codex", "on"))
    assert night.settings["codex"] is False
    assert any("was not applied: Codex is not installed and signed in here" in n for n in night.data["notes"])
    monkeypatch.setattr(runner, "_codex_ready", lambda cmd, env: True)
    night.look(row(2, "codex", "on", at=stamp(timedelta(seconds=3))))
    assert night.settings["codex"] is True and "codex" in night.programs()
    night.settings["laptop_slots"] = True
    monkeypatch.setattr(runner.slots, "read_settings", lambda home: {"helpers": 2})
    night.look(row(3, "helpers", "4"))
    assert night.settings["helpers"] == 2
    assert any("(this laptop allows 2)" in n for n in night.data["notes"])


def test_a_bad_change_is_noted_and_skipped_and_an_old_one_is_not_applied(talking):
    night = talking
    night.look(row(1, "until", stamp(timedelta(hours=40))))
    assert any("was not applied: " in n and "more than 24 hours away" in n for n in night.data["notes"])
    until = night.settings["until"]
    night.look(row(2, "until", stamp(timedelta(hours=1)), at=stamp(-timedelta(hours=1))))   # made before the run started
    assert night.settings["until"] == until
    night.settings["cap"] = {"kind": "hours", "value": 6}
    night.look(row(3, "keep", "20"))
    assert any("this run has no usage line to change" in n for n in night.data["notes"])


def test_a_stop_time_already_past_stops_the_run(talking):
    night = talking
    night.look(row(1, "until", stamp(-timedelta(seconds=30))))
    assert any("has already passed, so it stops now" in n for n in night.data["notes"])
    night.look_for_stop()
    assert night.stop_reason == "stop-time"


def test_nothing_is_applied_with_the_switch_off(talking, monkeypatch, orchestrator_decides_off):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    night = talking
    night.look(row(1, "keep", "30"))
    assert night.settings["cap"]["keep"] == 10


def test_a_stop_time_up_to_a_day_from_now_is_applied_even_when_the_run_began_more_than_a_day_before(talking):
    night = talking
    night.data["started_at"] = stamp(-timedelta(hours=10))
    later = stamp(timedelta(hours=20))   # 30 hours after the run began, 20 from now
    night.look(row(1, "until", later, at=stamp(timedelta(seconds=2))))
    assert night.settings["until"] == later


def test_a_change_made_after_the_choice_read_the_changes_is_applied_and_one_before_it_is_not(talking):
    night = talking
    night.data["started_at"] = stamp(timedelta(minutes=-5))
    night.settings["changes_read_at"] = stamp(timedelta(minutes=-1))
    night.look(row(1, "keep", "20", at=stamp(timedelta(minutes=-2))))   # the choice had already read it
    assert night.settings["cap"]["keep"] == 10
    night.look(row(2, "keep", "30", at=stamp(timedelta(seconds=-30))))   # after the read, before the run was made
    assert night.settings["cap"]["keep"] == 30


def test_two_threads_saving_the_run_do_not_collide(talking):
    import threading
    night, failed = talking, []

    def hammer(n):
        try:
            for i in range(150):
                night.settings[f"k{n}"] = i
                night.note(f"line {n} {i}")
        except Exception as problem:
            failed.append(problem)

    threads = [threading.Thread(target=hammer, args=(n,)) for n in (1, 2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not failed, failed
    assert layout.read_json(night.run.run_json)["notes"]


def test_a_stream_reading_stops_counting_once_its_window_has_reset(tmp_path, monkeypatch, quiet_finish):
    run, helpers = room_night(tmp_path, monkeypatch, {"claude": 80, "codex": 80})
    try:
        gone = (datetime.now(timezone.utc) + timedelta(seconds=-30)).timestamp()
        event = {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "rateLimitType": "five_hour",
                                                                   "utilization": 0.95, "resetsAt": gone}}
        with open(run.helper(1).stream, "a") as handle:
            handle.write(f"{stamp(timedelta(seconds=-60))}\t{json.dumps(event)}\n")
        night = runner.Night(run)
        check = night.usage_check(runner._records(run), datetime.now(timezone.utc))
        assert check["tools"]["claude"]["left"] == 80 and not check["tools"]["claude"]["at_line"]
    finally:
        for h in helpers:
            reap(h["pid"])


def test_a_reading_with_no_reset_time_expires_after_an_hour():
    old = {"at": stamp(-timedelta(minutes=90)), "window": "unknown", "percent": 100.0, "status": "rejected", "resets_at": None}
    fresh = dict(old, at=stamp(-timedelta(minutes=5)))
    now = datetime.now(timezone.utc)
    assert usage.stream_left([old], now) is None
    assert usage.stream_left([fresh], now) == 0


# ---- the stamping wrapper follows the run's stop time ----------------------------------------------------------

def run_json_with(path, until):
    layout.write_json(path, {"settings": {"until": until}})


def test_the_wrapper_follows_a_stop_time_moved_later_and_earlier(tmp_path):
    from gatekeeper.overnight import stamp as wrapper
    path = tmp_path / "run.json"
    given = stamp(timedelta(seconds=-100))   # the stop time the wrapper was started with: already gone
    run_json_with(path, stamp(timedelta(hours=3)))
    held = wrapper.StopTime(given, str(path))
    assert held.up() is False and held.current() == layout.read_json(path)["settings"]["until"]   # moved later: it goes on
    run_json_with(path, stamp(timedelta(seconds=-100)))
    assert held.up() is True   # moved earlier again: it stops
    earlier = wrapper.StopTime(stamp(timedelta(hours=3)), str(path))
    assert earlier.up() is True   # the run says an earlier time than the one it was given
    run_json_with(path, stamp(timedelta(hours=5)))
    assert earlier.up() is False


def test_a_missing_or_half_written_run_file_keeps_the_last_good_stop_time(tmp_path):
    from gatekeeper.overnight import stamp as wrapper
    path = tmp_path / "run.json"
    held = wrapper.StopTime(stamp(timedelta(hours=1)), str(path))
    given = held.current()
    assert held.up() is False and given   # missing: the time it was given
    run_json_with(path, stamp(timedelta(seconds=-100)))
    assert held.up() is True
    path.write_text('{"settings": {"until": "20')
    assert held.up() is True   # half written: the last good value stays
    path.write_text('{"settings": {"until": "not a time"}}')
    assert held.up() is True
    path.unlink()
    assert held.up() is True   # gone with the runner: its known stop time still stops the helper


def test_a_stop_time_is_never_later_than_a_day_after_the_wrapper_began(tmp_path):
    from gatekeeper.overnight import stamp as wrapper
    import time
    path = tmp_path / "run.json"
    run_json_with(path, stamp(timedelta(hours=40)))
    assert wrapper.StopTime(None, str(path), began=time.time() - 25 * 3600).up() is True
    assert wrapper.StopTime(None, str(path), began=time.time() - 3600).up() is False


def test_a_running_wrapper_stops_its_helper_when_the_run_moves_the_stop_time_earlier_not_before(tmp_path):
    import subprocess
    import sys
    import time
    path = tmp_path / "run.json"
    run_json_with(path, stamp(timedelta(hours=3)))
    out, err, done = tmp_path / "out", tmp_path / "err", tmp_path / "exit.json"
    src = str(Path(runner.__file__).resolve().parents[2])
    proc = subprocess.Popen([sys.executable, "-P", "-m", "gatekeeper.overnight.stamp", "--out", str(out), "--err", str(err),
                             "--exit", str(done), "--grace", "1", "--until", stamp(timedelta(seconds=-100)), "--run-json", str(path),
                             "--", sys.executable, "-c", "import time; time.sleep(60)"],
                            env={**os.environ, "PYTHONPATH": src})
    try:
        time.sleep(4)
        assert proc.poll() is None and not done.exists()   # the run's later stop time reached it: the old one did not stop it
        run_json_with(path, stamp(timedelta(seconds=-100)))
        assert proc.wait(timeout=30) is not None
        assert json.loads(done.read_text())["by_wrapper"] == "stop-time"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_the_helpers_wrapper_is_given_the_run_file(tmp_path):
    from gatekeeper.overnight import procs
    run, proj, home = hand_run(tmp_path)
    args = procs.watch_args(run.helper(1))
    assert args[args.index("--run-json") + 1] == str(run.run_json) and "--until" in args


# ---- one start at a time -------------------------------------------------------------------------------------

def test_two_starts_at_once_make_one_run(kitchen, capsys, monkeypatch):
    import threading
    import time
    monkeypatch.setattr(runner, "_runner_alive", lambda data: data.get("runner_pid") is not None and not data.get("stopped_at"))

    def detach(root):   # the seconds before the runner's process id is written
        time.sleep(1.0)
        data = layout.read_json(root / "run.json")
        data["runner_pid"] = os.getpid()
        layout.write_json(root / "run.json", data)
        return 0
    monkeypatch.setattr(runner, "_detach", detach)
    codes = []
    threads = [threading.Thread(target=lambda: codes.append(overnight_main(kitchen.argv()))) for _ in (1, 2)]
    [t.start() for t in threads]
    [t.join(timeout=60) for t in threads]
    assert sorted(codes) == [0, 1], codes
    assert len(kitchen.runs()) == 1
    assert runner.RUN_GOING in say(capsys)


def test_a_start_that_cannot_take_the_lock_in_time_says_a_run_is_going(tmp_path):
    with runner._start_lock(tmp_path):
        with pytest.raises(layout.OvernightError, match="Another start is still going"):
            with runner._start_lock(tmp_path, wait=0.2):
                pass
    with runner._start_lock(tmp_path, wait=0.2):   # freed when the first is released, the one that gave up leaves nothing held
        pass
    with runner._start_lock(tmp_path, wait=0.2):
        pass


def test_a_second_start_looks_for_a_run_itself_when_the_wait_ends(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "_runner_alive", lambda data: True)
    layout.write_json(layout.run_root(tmp_path, "20261210-100000") / "run.json", {"id": "20261210-100000", "runner_pid": 1})
    with runner._start_lock(tmp_path):
        with pytest.raises(layout.OvernightError, match="A run is already going"):
            with runner._start_lock(tmp_path, wait=0.2):
                pass


def test_a_second_start_after_a_first_that_fails_gets_its_own_run(kitchen, capsys, monkeypatch):
    import threading
    import time
    from gatekeeper.overnight import claude
    real, calls = claude.preflight, []

    def preflight(cmd, env):
        calls.append(1)
        if len(calls) == 1:   # the first start holds the lock a moment, then fails
            time.sleep(1.5)
            return False, "the first start failed"
        return real(cmd, env)
    monkeypatch.setattr(claude, "preflight", preflight)
    monkeypatch.setattr(runner, "_detach", lambda root: 0)
    codes = []
    first = threading.Thread(target=lambda: codes.append(overnight_main(kitchen.argv())))
    first.start()
    time.sleep(0.5)
    second = threading.Thread(target=lambda: codes.append(overnight_main(kitchen.argv())))
    second.start()
    first.join(timeout=120)
    second.join(timeout=120)
    assert sorted(codes) == [0, 1], codes
    assert len(kitchen.runs()) == 1
    assert "the first start failed" in say(capsys)


def test_a_run_file_nested_too_deep_to_read_keeps_the_last_good_stop_time(tmp_path):
    from gatekeeper.overnight import stamp as wrapper
    path = tmp_path / "run.json"
    run_json_with(path, stamp(timedelta(seconds=-100)))
    held = wrapper.StopTime(stamp(timedelta(hours=1)), str(path))
    assert held.up() is True
    kept = held.current()
    path.write_text("[" * 200000)
    assert held.current() == kept and held.up() is True
