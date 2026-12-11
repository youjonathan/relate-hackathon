"""The part reports of the All-Nighter's runner (switch `part_reports`): every helper that ends with a part gets one
`PartReport`, saved in its record under `report`. One laptop, a real `up`, the stand-in `claude`; no model, no Keychain
read, no real Claude Code, Codex or OpenCode.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""
import json
import os
import subprocess
import sys

import pytest

from gatekeeper import giveback, partreport
from gatekeeper.overnight import runner as runner_mod
from gatekeeper.pagedata import PageData
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_handout_records import world  # noqa: F401  (the `world` fixture)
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
    assert report["end"] == "failed" and "was not merged" in report["text"]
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
    run_one(kitchen)
    night = runner_mod.Night(kitchen.run())
    record = first_record(kitchen, part)
    saved = record["report"]
    night.report_end(record)   # the record already holds its report
    assert record["report"] == saved
    del record["report"]   # a record that lost it: the plan's own report is the one found and saved
    night.report_end(record)
    assert record["report"]["id"] == saved["id"]
    assert len([r for r in reports(kitchen.world.laptop) if r["part"] == part]) == 1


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
