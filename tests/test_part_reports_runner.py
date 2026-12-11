"""The part reports of the All-Nighter's runner (switch `part_reports`): every helper that ends with a part gets one
`PartReport`, saved in its record under `report`. One laptop, a real `up`, the stand-in `claude`; no model, no Keychain
read, no real Claude Code, Codex or OpenCode.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""
import json
import os
import subprocess
import sys

import pytest

from gatekeeper import giveback, holdernote, holders, partreport
from gatekeeper.overnight import runner as runner_mod
from gatekeeper.pagedata import PageData
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_handout_records import world  # noqa: F401  (the `world` fixture)
from test_changes import JONATHAN
from test_overnight_run import NO_SUCH_SERVICE, kitchen, never_the_real_keychain  # noqa: F401  (the `kitchen` fixture)
from test_overnight_takes_next import argv, leaves
from test_work_list_runner import PREFIX, branch_with

# what the stand-in does first: commits a report of its own at the path the program names (STANDIN_REPORT_PART)
REPORT_PREFIX = '''import os, subprocess
_part = os.environ.get("STANDIN_REPORT_PART", "")
if _part:
    _path = os.path.join(".all-nighter", "reports", _part + ".md")
    os.makedirs(os.path.dirname(_path), exist_ok=True)
    with open(_path, "w") as _handle:
        _handle.write("Did: the whole part. Left: nothing. Where: the branch. Tests: all green.\\n")
    for _args in (["add", "-f", "--", _path], ["-c", "user.name=Standin", "-c", "user.email=standin@example.com",
                                               "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "my report"]):
        subprocess.run(["git", *_args], check=True)
'''


def switches_on(monkeypatch, *names):
    for env in (ENV, os.environ):
        have = [n for n in env.get("RELATE_SWITCHES_ON", "").split(",") if n.strip()]
        monkeypatch.setitem(env, "RELATE_SWITCHES_ON", ",".join(have + ["overnight", "runner_next", *names]))


@pytest.fixture
def reports_on(monkeypatch):
    switches_on(monkeypatch, "work_list", "part_reports")


@pytest.fixture
def reports_only(work_list_off, monkeypatch):
    """`part_reports` on and `work_list` off: a helper that stops has nothing to give back."""
    switches_on(monkeypatch, "part_reports")


@pytest.fixture
def reports_off_next(part_reports_off, monkeypatch):
    switches_on(monkeypatch, "work_list")


def with_prefix(kitchen):
    wrap = kitchen.world.tmp / "standin_claude_wrap.py"
    wrap.write_text(REPORT_PREFIX + PREFIX + wrap.read_text())


def reports(root):
    data = PageData(root)
    try:
        return partreport.every(data)
    finally:
        data.close()


def backs(root):
    data = PageData(root)
    try:
        return giveback.every(data)
    finally:
        data.close()


def run_one(kitchen, **env):
    with_prefix(kitchen)
    done = kitchen.cli(*argv(kitchen, "--foreground", helpers=1), env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    return done


def first_record(kitchen, part):
    return [r for r in kitchen.records() if r["part"]["id"] == part][0]


def test_a_helper_that_finishes_and_merges_with_its_own_report_file_has_that_report(reports_on, kitchen):
    part = leaves(kitchen.world.laptop)[0]
    run_one(kitchen, STANDIN_REPORT_PART=part)
    mine = [r for r in reports(kitchen.world.laptop) if r["part"] == part]
    assert len(mine) == 1
    [report] = mine
    assert (report["end"], report["by"], report["note"]) == ("done", "helper", partreport.report_path(part))
    assert "Did: the whole part." in report["text"] and report["giveback"] is None
    record = first_record(kitchen, part)
    assert record["merge"] and record["report"] == partreport.as_saved({**report, "helper": None})
    assert record["report"]["id"] == report["id"] and report["id"].startswith("partreport-")
    assert report["branch"] == record["branch"]
    assert len([r for r in reports(kitchen.world.laptop)]) == len(kitchen.records())   # one for each part that ended


def test_a_helper_that_finishes_with_no_report_file_has_the_programs_report_listing_its_commits(reports_on, kitchen):
    part = leaves(kitchen.world.laptop)[0]
    run_one(kitchen)
    [report] = [r for r in reports(kitchen.world.laptop) if r["part"] == part]
    record = first_record(kitchen, part)
    assert (report["end"], report["by"], report["note"]) == ("done", "program", "")
    assert "finished and merged" in report["text"] and "## What was done" in report["text"]
    assert f"{record['part']['title']} (helper 1, finished)" in report["text"]   # the run's own commit of its work
    assert report["tests"] == record["report"]["tests"]


def test_a_helper_stopped_at_the_cap_with_no_note_has_a_given_back_report_with_the_programs_state_note(reports_on, kitchen):
    part = leaves(kitchen.world.laptop)[0]
    run_one(kitchen, STANDIN_REJECT="five_hour", STANDIN_HOLD="300")
    [report] = [r for r in reports(kitchen.world.laptop) if r["part"] == part]
    [back] = [g for g in backs(kitchen.world.laptop) if g["part"] == part]
    assert (report["end"], report["by"], report["part"], report["giveback"]) == ("given-back", "program", part, back["id"])
    assert report["note"] == giveback.note_path(part) and giveback.REASON_WHY["cap"] in report["text"]
    assert first_record(kitchen, part)["report"]["id"] == report["id"]


def test_a_helper_whose_process_died_without_a_work_list_has_a_failed_report(reports_only, kitchen):
    part = leaves(kitchen.world.laptop)[0]
    run_one(kitchen, STANDIN_DIE_ONCE=str(kitchen.world.tmp / "died-once"))
    mine = [r for r in reports(kitchen.world.laptop) if r["part"] == part]
    failed = [r for r in mine if r["end"] == "failed"]
    seen = {"reports": [(r["part"], r["end"], r["by"]) for r in reports(kitchen.world.laptop)],
            "records": [{"part": r["part"]["id"], "end_reason": r.get("end_reason"), "report": r.get("report"), "gave_back": r.get("gave_back")}
                        for r in kitchen.records()],
            "notes": kitchen.data().get("notes")}
    assert len(failed) == 1 and failed[0]["by"] == "program" and "its process ended without finishing" in failed[0]["text"], seen
    assert [r["end"] for r in sorted(mine, key=lambda r: r["at"])].count("failed") == 1


def test_a_refused_merge_is_a_failed_report_that_says_so(reports_on, kitchen):
    kitchen.test_cmd = f'{sys.executable} -c "import sys; sys.exit(1)"'
    part = leaves(kitchen.world.laptop)[0]
    run_one(kitchen)
    [report] = [r for r in reports(kitchen.world.laptop) if r["part"] == part]
    assert report["end"] == "failed" and "the run's own check of its work failed" in report["text"] and "was not merged" in report["text"]
    assert not first_record(kitchen, part).get("merge")


def test_without_a_test_command_the_report_is_done_and_says_the_work_waits(reports_on, kitchen):
    part = leaves(kitchen.world.laptop)[0]
    with_prefix(kitchen)
    args = [a for a in argv(kitchen, "--foreground", helpers=1)]
    i = args.index("--test")
    del args[i:i + 2]
    done = kitchen.cli(*args)
    assert done.returncode == 0, done.stdout + done.stderr
    [report] = [r for r in reports(kitchen.world.laptop) if r["part"] == part]
    assert report["end"] == "done" and "the work waits on its branch" in report["text"]


def test_an_end_done_twice_writes_one_report(reports_on, kitchen):
    part = leaves(kitchen.world.laptop)[0]
    run_one(kitchen, STANDIN_REJECT="five_hour", STANDIN_HOLD="300")
    night = runner_mod.Night(kitchen.run())
    record = first_record(kitchen, part)
    saved = record["report"]
    assert saved["id"] and record["gave_back"]["id"]
    night.report_end(record)   # the record already holds its report
    assert record["report"] == saved
    del record["report"]   # a record that lost it: the report that is REPORT_OF its own GiveBack is the one found and saved
    night.report_end(record)
    assert record["report"]["id"] == saved["id"]
    assert len([r for r in reports(kitchen.world.laptop) if r["part"] == part]) == 1


def test_the_runner_adopts_only_the_report_of_its_own_give_back_never_one_found_by_part_and_time(reports_on, kitchen):
    part = leaves(kitchen.world.laptop)[0]
    run_one(kitchen)
    night = runner_mod.Night(kitchen.run())
    record = first_record(kitchen, part)
    first = record.pop("report")
    night.report_end(record)   # no GiveBack of its own: a report of the part on that branch since it started is not this record's
    assert record["report"]["id"] and record["report"]["id"] != first["id"]
    assert len([r for r in reports(kitchen.world.laptop) if r["part"] == part]) == 2


def test_a_helper_with_no_agent_in_the_plan_gets_one_report_in_the_plan_by_the_talk_box_and_no_orphan(reports_on, kitchen):
    part = leaves(kitchen.world.laptop)[0]
    run_one(kitchen)
    night = runner_mod.Night(kitchen.run())
    base = first_record(kitchen, part)
    branch_with(kitchen, "other-branch", "x.txt")
    record = {**base, "branch": "other-branch", "n": 1, "session": "00000000-dead-0000-0000-000000000000"}   # a helper that died before its SessionStart
    record.pop("report"), record.pop("merge")
    night.report_end(record)
    assert record["report"]["id"] and not [n for n in night.data["notes"] if "was not recorded" in n]
    mine = [r for r in reports(kitchen.world.laptop) if r["branch"] == "other-branch"]
    assert len(mine) == 1 and mine[0]["agent"].endswith("-talkbox") and mine[0]["id"] == record["report"]["id"]
    assert all(r["agent"] and r["part"] for r in reports(kitchen.world.laptop))   # no report without its Agent and its part


# the stand-in registers its session and ends it at once, as a real Claude session's hooks do (STANDIN_HOOK_COPY names the copy)
HOOKS_PREFIX = '''import json, os, subprocess, sys
_hook_args = sys.argv[1:]
if os.environ.get("STANDIN_HOOK_COPY") and "--session-id" in _hook_args:
    _session = _hook_args[_hook_args.index("--session-id") + 1]
    for _event, _extra in (("SessionStart", {"source": "startup"}), ("SessionEnd", {"reason": "logout"})):
        subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "run", "--copy", os.environ["STANDIN_HOOK_COPY"], "--mode", "tell",
                        "--person", os.environ["STANDIN_HOOK_PERSON"]],
                       input=json.dumps({"session_id": _session, "cwd": os.getcwd(), "hook_event_name": _event, **_extra}),
                       text=True, capture_output=True)
'''


@pytest.fixture
def letgo_often(monkeypatch):
    """`up`'s look for holders that have gone every half second (a test asks for it before `kitchen`, which starts `up`)."""
    switches_on(monkeypatch, "work_list", "part_reports", holders.SWITCH)
    for env in (ENV, os.environ):
        monkeypatch.setitem(env, holders.EVERY_ENV, "0.5")


def test_a_part_finished_while_its_merge_tests_outlast_the_let_go_sweep_has_one_done_report_and_none_given_back(letgo_often, kitchen):
    part = leaves(kitchen.world.laptop)[0]
    # `holdernote` and `holders.overnight_gone` look for a run's records in <copy folder's parent>/overnight, where `start` puts them
    # by default (home = the copy's parent); the kitchen's own home is another folder, so the run is made in the real place here
    kitchen.home = kitchen.world.laptop.resolve().parent
    kitchen.test_cmd = f'{sys.executable} -c "import time; time.sleep(6)"'   # the merge tests take far longer than a sweep
    wrap = kitchen.world.tmp / "standin_claude_wrap.py"
    wrap.write_text(HOOKS_PREFIX + REPORT_PREFIX + PREFIX + wrap.read_text())
    done = kitchen.cli(*argv(kitchen, "--foreground", helpers=1),
                       env={"STANDIN_HOOK_COPY": str(kitchen.world.laptop), "STANDIN_HOOK_PERSON": JONATHAN})
    assert done.returncode == 0, done.stdout + done.stderr
    record = first_record(kitchen, part)
    assert record["merge"] and record["end_reason"] == "finished"
    mine = [r for r in reports(kitchen.world.laptop) if r["part"] == part]
    seen = {"record session": record.get("session"), "run folders": [str(p) for p in holdernote._overnight_dirs(kitchen.world.laptop)]}
    assert [(r["end"], r["by"]) for r in mine] == [("done", "program")], (mine, seen)
    assert record["report"]["id"] == mine[0]["id"]


def test_a_report_that_cannot_be_recorded_is_saved_with_no_id_and_one_note_line(reports_on, kitchen, monkeypatch):
    part = leaves(kitchen.world.laptop)[0]
    run_one(kitchen)
    night = runner_mod.Night(kitchen.run())
    base = first_record(kitchen, part)
    branch_with(kitchen, "other-branch", "x.txt")
    record = {**base, "branch": "other-branch", "n": 1}
    record.pop("report"), record.pop("merge")

    def down(*a, **k):
        raise partreport.PartReportError(partreport.NOT_UP)
    monkeypatch.setattr(partreport, "record", down)
    night.report_end(record)
    assert record["report"]["id"] is None and record["report"]["end"] == "done" and record["report"]["by"] == "program"
    assert record["report"]["line"] and set(record["report"]) == set(partreport.SAVED_KEYS) | {"line"}
    said = [n for n in night.data["notes"] if "was not recorded" in n]
    assert len(said) == 1 and partreport.NOT_UP in said[0]


def test_with_the_switch_off_there_is_no_report_and_no_key(reports_off_next, kitchen):
    run_one(kitchen)
    assert reports(kitchen.world.laptop) == []
    assert kitchen.records() and all("report" not in r for r in kitchen.records())
    assert not any("report" in n for n in kitchen.data()["notes"])
