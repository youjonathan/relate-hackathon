"""The runner keeps to each sign-in's lines (switch `signin_lines`, docs/work-list.md "Lines per sign-in"): a helper under a
sign-in past its give-back line has the grace to finish its step, then is stopped and its part given back with reason `near`;
a sign-in with no reading is said once; with the switch off nothing new happens. Stand-in Codex rollout files and stand-in
helper records only: no real model and no real sign-in is read."""
import os
import subprocess
import types
from datetime import timedelta

import pytest

from gatekeeper import client, giveback, partreport, signins
from gatekeeper.overnight import layout, summary
from gatekeeper.overnight import workspace
from gatekeeper.overnight import runner as runner_mod
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_handout_records import world  # noqa: F401  (the `world` fixture)
from test_room_read import NOW, codex_event, codex_file, hours
from test_work_list_runner import (finished_night, givebacks, kitchen, leaves, argv, one_helper_env, with_prefix,  # noqa: F401
                                   work_on)


@pytest.fixture
def lines_on(monkeypatch):
    """`signin_lines` and `room` on here (a test asks for it after `work_on` and before `kitchen`)."""
    for env in (ENV, os.environ):   # the kitchen copies ENV into the environment, so both
        names = [n for n in env.get("RELATE_SWITCHES_ON", "").split(",") if n.strip()]
        monkeypatch.setitem(env, "RELATE_SWITCHES_ON", ",".join(names + ["signin_lines", "room"]))


def night_with(kitchen, tmp_path, *labels, **more):
    """A Night of a takes-next run and one stand-in Codex sign-in for each label (folders under tmp_path)."""
    night = finished_night(kitchen)
    night.settings["takes_next"] = True
    ids = {}
    for label in labels:
        folder = tmp_path / f"codex-{label}"
        folder.mkdir()
        signins.add(kitchen.home, "codex", label, str(folder), **more)
        ids[label] = signins.signin_id(client.copy_name(night.kit.copy), "codex", label)
    return night, ids


def used(tmp_path, label, percent):
    codex_file(tmp_path / f"codex-{label}", "a", [codex_event(hours(-1), (percent, hours(2)))], age_hours=1)


def running(n, ids, label):
    return {"n": n, "pid": 4000 + n, "program": "codex", "signin": {"id": ids[label], "label": label}}


@pytest.fixture
def spy(monkeypatch):
    """Replaces `stop_and_end` with one that records the call and marks the record ended."""
    calls = []

    def stop(self, record, reason):
        calls.append((record["n"], reason))
        record["ended_at"] = "2026-12-08T18:00:00Z"
    monkeypatch.setattr(runner_mod.Night, "stop_and_end", stop)
    monkeypatch.setattr(runner_mod, "SIGNIN_READ_EVERY", 0)
    return calls


def test_a_helper_past_the_give_back_line_is_noted_then_stopped_after_the_grace(work_on, lines_on, kitchen, tmp_path, spy):  # noqa: F811
    night, ids = night_with(kitchen, tmp_path, "work")
    used(tmp_path, "work", 96)
    helper = running(1, ids, "work")
    assert night.keep_signin_lines([helper], NOW) is False
    notes = [n for n in night.data["notes"] if "give-back line" in n]
    assert notes == [f"work is past its give-back line: its helpers have {runner_mod.GIVE_BACK_GRACE_MINUTES} minutes to finish their step and give their parts back."]
    assert spy == [] and "1" in night.data["give_back_since"]
    assert night.keep_signin_lines([helper], NOW + timedelta(minutes=runner_mod.GIVE_BACK_GRACE_MINUTES - 1)) is False and spy == []
    assert night.keep_signin_lines([helper], NOW + timedelta(minutes=runner_mod.GIVE_BACK_GRACE_MINUTES)) is True
    assert spy == [(1, "near")]
    assert [n for n in night.data["notes"] if "give-back line" in n] == notes   # said once


def test_the_wait_is_kept_in_the_runs_data_so_a_restart_keeps_it(work_on, lines_on, kitchen, tmp_path, spy):  # noqa: F811
    night, ids = night_with(kitchen, tmp_path, "work")
    used(tmp_path, "work", 96)
    night.keep_signin_lines([running(1, ids, "work")], NOW)
    again = runner_mod.Night(kitchen.run())   # a restart reads run.json
    again.settings["takes_next"] = True
    assert again.data["give_back_since"] == {"1": "2026-12-08T18:00:00Z"}
    assert again.keep_signin_lines([running(1, ids, "work")], NOW + timedelta(minutes=11)) is True and spy == [(1, "near")]


def test_a_reading_back_below_the_line_before_the_grace_cancels_the_wait(work_on, lines_on, kitchen, tmp_path, spy):  # noqa: F811
    night, ids = night_with(kitchen, tmp_path, "work")
    used(tmp_path, "work", 96)
    helper = running(1, ids, "work")
    night.keep_signin_lines([helper], NOW)
    used(tmp_path, "work", 50)
    night.keep_signin_lines([helper], NOW + timedelta(minutes=5))
    assert night.data["give_back_since"] == {}
    assert night.keep_signin_lines([helper], NOW + timedelta(minutes=30)) is False and spy == []


def test_at_the_stop_new_line_nothing_is_stopped(work_on, lines_on, kitchen, tmp_path, spy):  # noqa: F811
    night, ids = night_with(kitchen, tmp_path, "work")
    used(tmp_path, "work", 90)
    helper = running(1, ids, "work")
    for minutes in (0, 20, 60):
        assert night.keep_signin_lines([helper], NOW + timedelta(minutes=minutes)) is False
    assert spy == [] and night.data.get("give_back_since") == {}
    assert not [n for n in night.data["notes"] if "give-back line" in n]


def test_another_sign_ins_helper_goes_on(work_on, lines_on, kitchen, tmp_path, spy):  # noqa: F811
    night, ids = night_with(kitchen, tmp_path, "work", "play")
    used(tmp_path, "work", 96)
    used(tmp_path, "play", 10)
    helpers = [running(1, ids, "work"), running(2, ids, "play")]
    night.keep_signin_lines(helpers, NOW)
    night.keep_signin_lines(helpers, NOW + timedelta(minutes=11))
    assert spy == [(1, "near")]


def test_the_reading_is_taken_at_most_once_in_a_minute(work_on, lines_on, kitchen, tmp_path, spy, monkeypatch):  # noqa: F811
    monkeypatch.setattr(runner_mod, "SIGNIN_READ_EVERY", 60)
    night, ids = night_with(kitchen, tmp_path, "work")
    used(tmp_path, "work", 96)
    helper = running(1, ids, "work")
    night.keep_signin_lines([helper], NOW)
    used(tmp_path, "work", 50)
    night.keep_signin_lines([helper], NOW + timedelta(seconds=30))
    assert night.data["give_back_since"] == {"1": "2026-12-08T18:00:00Z"}   # the old reading still stands
    night.keep_signin_lines([helper], NOW + timedelta(seconds=61))
    assert night.data["give_back_since"] == {}


def test_a_helper_stopped_for_near_gives_its_part_back_with_the_programs_note(work_on, kitchen):  # noqa: F811
    assert runner_mod.GIVE_BACK_REASONS["near"] == "near"
    with_prefix(kitchen)
    part = leaves(kitchen.world.laptop)[0]
    done = kitchen.cli(*argv(kitchen, "--foreground", helpers=1), env=one_helper_env(
        kitchen, STANDIN_REJECT="five_hour", STANDIN_HOLD="300"))
    assert done.returncode == 0, done.stdout + done.stderr
    [record] = kitchen.records()
    record.pop("gave_back")   # the cap's give-back is the one made before; this end is another
    record.pop("session", None)   # with the session kept, the helper's own Agent is found with its cap give-back and that one stands (no second one is made)
    night = runner_mod.Night(kitchen.run())
    assert night.give_back_part(record, "near") == "near"
    # the cap's program note is already on the branch and is not the carried one, so it counts as the branch's own note, as for the cap
    assert record["gave_back"]["reason"] == "near" and record["gave_back"]["by"] == "helper" and record["gave_back"]["note"] == giveback.note_path(part)
    # both give-backs can carry the same second in `at` (the plan orders by `at`, then a random id), so the order is not asserted
    assert sorted(g["reason"] for g in givebacks(kitchen.world.laptop) if g["part"] == part) == ["cap", "near"]


def test_with_room_off_the_no_reading_line_is_said_once_for_each_sign_in(work_on, kitchen, tmp_path, monkeypatch, spy):  # noqa: F811
    monkeypatch.setitem(os.environ, "RELATE_SWITCHES_ON", os.environ["RELATE_SWITCHES_ON"] + ",signin_lines")
    night, ids = night_with(kitchen, tmp_path, "work", "play")
    used(tmp_path, "work", 99)   # a file nobody reads: room is off
    helper = running(1, ids, "work")
    for minutes in (0, 5, 60):
        assert night.keep_signin_lines([helper], NOW + timedelta(minutes=minutes)) is False
    lines = [n for n in night.data["notes"] if "has no room reading" in n]
    assert sorted(lines) == sorted(signins.NO_READING_LINE.format(tool="codex", label=x) for x in ("work", "play"))
    assert spy == [] and not [n for n in night.data["notes"] if "give-back line" in n]


def test_a_reading_that_is_lost_is_said_again_and_an_unknown_one_is_said_once(work_on, lines_on, kitchen, tmp_path, spy):  # noqa: F811
    night, ids = night_with(kitchen, tmp_path, "work")
    night.keep_signin_lines([], NOW)   # no rollout files: unknown
    night.keep_signin_lines([], NOW + timedelta(minutes=2))
    line = signins.NO_READING_LINE.format(tool="codex", label="work")
    assert night.data["notes"].count(line) == 1
    used(tmp_path, "work", 10)
    night.keep_signin_lines([], NOW + timedelta(minutes=4))
    assert night.data["notes"].count(line) == 1
    (tmp_path / "codex-work" / "sessions" / "2026" / "12" / "08" / "rollout-a.jsonl").unlink()
    night.keep_signin_lines([], NOW + timedelta(minutes=6))
    assert night.data["notes"].count(line) == 2


def test_with_the_switch_off_nothing_new_happens_and_no_file_is_read(work_on, kitchen, tmp_path, spy, monkeypatch):  # noqa: F811
    night, ids = night_with(kitchen, tmp_path, "work")
    used(tmp_path, "work", 99)

    def boom(*a, **k):
        raise AssertionError("read")
    monkeypatch.setattr(signins, "load", boom)
    monkeypatch.setattr(signins, "read_now", boom)
    assert night.keep_signin_lines([running(1, ids, "work")], NOW + timedelta(hours=1)) is False
    assert spy == [] and "give_back_since" not in night.data
    assert not [n for n in night.data["notes"] if "no room reading" in n or "give-back line" in n]


def test_a_helper_that_ended_near_has_words_in_the_summary_and_the_part_report(world, tmp_path, monkeypatch):  # noqa: F811
    for table in (summary.HELPER_ENDS, summary.NO_MERGE_WHY):
        assert "give-back line" in table["near"] and "(near)" not in table["near"]
    assert "near" in layout.__doc__ and "near" not in summary.HELPER_ENDS["near"].split()
    seen = {}

    class Stop(Exception):
        pass

    def program_report(title, pid, end, why, *rest):
        seen.update(end=end, why=why)
        raise Stop

    monkeypatch.setattr(workspace, "git", lambda *a, **k: "abc")
    monkeypatch.setattr(partreport, "program_report", program_report)
    night = types.SimpleNamespace(kit=types.SimpleNamespace(copy=world.laptop, project=tmp_path), blob_at=lambda *a: None,
                                  run=types.SimpleNamespace(helper=lambda n: types.SimpleNamespace(root=tmp_path)))
    record = {"n": 1, "part": {"id": "choice-x", "title": "x"}, "branch": "b", "end_reason": "near", "started_at": "2000-01-01T00:00:00Z"}
    with pytest.raises(Stop):
        runner_mod.Night.part_report(night, record, None, 1, record["part"], "b")
    assert seen["end"] == "failed" and "give-back line" in seen["why"] and "ended as" not in seen["why"]


def test_the_lines_could_not_be_kept_note_is_said_once_for_each_message(work_on, lines_on, kitchen, tmp_path, monkeypatch):  # noqa: F811
    night, ids = night_with(kitchen, tmp_path, "work")
    said = []
    monkeypatch.setattr(night, "say", said.append)

    def boom(*a, **k):
        raise OSError("the file is unreadable")
    monkeypatch.setattr(signins, "load", boom)
    for minutes in (0, 5, 10):
        assert night.keep_signin_lines([running(1, ids, "work")], NOW + timedelta(seconds=minutes)) is False
    assert said == ["the sign-in lines could not be kept: the file is unreadable"]
    monkeypatch.setattr(signins, "load", lambda *a, **k: (_ for _ in ()).throw(OSError("another problem")))
    night.keep_signin_lines([running(1, ids, "work")], NOW + timedelta(seconds=20))
    assert said[-1] == "the sign-in lines could not be kept: another problem" and len(said) == 2
