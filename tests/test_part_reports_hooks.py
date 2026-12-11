"""The part reports on the hooks' side and the gone holder's side (switch `part_reports`): `hooks give-back` records the
helper's own report beside the GiveBack, the session opening names the report file, and a gone holder's part given back by
`up` gets one report by the program. Real `up`, the real hook programs, stand-in sessions only; no model, no real Claude
Code, Codex or OpenCode.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import types

import pytest

from gatekeeper import giveback, holdernote, holders, hooks, partreport
from gatekeeper.overnight import runner as runner_mod
from gatekeeper.pagedata import PageData
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_hooks import (CHOICE_DRAG, CHOICE_MATCH, SESSION, agent_id, claim, context, hook, rows, started,  # noqa: F401
                        world)
from test_no_double_take import agent, began, git, ready, repo_on_branch
from test_work_list_hooks import GIVEBACKS, give_back, note, working_repo

REPORT_ROWS = ("MATCH (r:PartReport)-[:REPORTS_ON]->(c:Choice) OPTIONAL MATCH (a:Agent)-[:REPORTED]->(r) "
               "OPTIONAL MATCH (r)-[:REPORT_OF]->(g:GiveBack) RETURN r.end AS end, r.by AS by, r.text AS text, r.note AS note, "
               "c.id AS part, a.id AS agent, g.id AS giveback")


@pytest.fixture
def both_on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list,part_reports")
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "work_list,part_reports")


@pytest.fixture
def holders_and_reports(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", f"{holders.SWITCH},part_reports")
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", f"{holders.SWITCH},part_reports")


def test_the_opening_names_the_report_file_only_with_the_switch_on(world, ups, both_on):
    working_repo(world)
    up, out = started(world, ups)
    line = [ln for ln in context(out).splitlines() if partreport.REPORT_DIR in ln][0]
    assert partreport.report_path("PART_ID") in line and "commits it on this branch" in line


def test_with_the_switch_off_the_opening_and_the_give_back_lines_are_as_before(part_reports_off, world, ups, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list")
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "work_list")
    folder = working_repo(world)
    up, out = started(world, ups)
    assert partreport.REPORT_DIR not in context(out)
    assert claim(world, CHOICE_DRAG, "the sounds").returncode == 0
    note(folder, CHOICE_DRAG)
    done = give_back(world, "--reason", "near")
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == f"The part {CHOICE_DRAG} is given back to the open list with its note at {giveback.note_path(CHOICE_DRAG)} on overnight/run1/01-drag."
    assert rows(world, REPORT_ROWS) == []


def test_a_helpers_give_back_records_one_report_linked_to_it_and_the_runners_end_writes_no_second(world, ups, both_on):
    folder = working_repo(world)
    started(world, ups)
    assert claim(world, CHOICE_DRAG, "the sounds").returncode == 0
    note(folder, CHOICE_DRAG)
    done = give_back(world, "--reason", "near")
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().count("\n") == 0 and "not recorded" not in done.stdout
    [gb] = rows(world, GIVEBACKS)
    [report] = rows(world, REPORT_ROWS)
    assert (report["end"], report["by"], report["part"], report["note"], report["agent"]) == (
        "given-back", "helper", CHOICE_DRAG, giveback.note_path(CHOICE_DRAG), agent_id(world))
    assert "Done: the sounds." in report["text"]
    data = PageData(world.laptop)
    try:
        [back] = giveback.every(data)
        assert report["giveback"] == back["id"]
        # the runner's end of that helper: the give-back has its report, so none is written and that one is saved
        night = types.SimpleNamespace(kit=types.SimpleNamespace(copy=world.laptop, project=folder), note=lambda line: None)
        record = {"n": 1, "part": {"id": CHOICE_DRAG, "title": "the sounds"}, "branch": "overnight/run1/01-drag",
                  "started_at": "2000-01-01T00:00:00Z", "end_reason": "given-back",
                  "gave_back": {"id": back["id"], "reason": "near", "by": "helper", "note": giveback.note_path(CHOICE_DRAG)}}
        saved = runner_mod.Night.part_report(night, record, None, 1, record["part"], record["branch"])
        assert saved["id"] == partreport.for_giveback(data, back["id"])["id"]
    finally:
        data.close()
    assert len(rows(world, REPORT_ROWS)) == 1


def test_a_gone_holders_give_back_writes_one_program_report_and_off_none(world, ups, holders_and_reports):
    folder = repo_on_branch(world.tmp / "work")
    ready(world, ups)
    began(world, ups, SESSION, folder)
    assert claim(world, CHOICE_MATCH, "history list", folder=folder).returncode == 0
    hook(world, "SessionEnd", extra={"reason": "logout"}, folder=folder)
    done = holdernote.sweep(world.laptop, "laptop", hooks.Gate(world.laptop), ended_since="2000-01-01T00:00:00Z")
    assert [(d["part"], d["note"]) for d in done] == [(CHOICE_MATCH, "branch")] and done[0]["report"].startswith("partreport-")
    [report] = rows(world, REPORT_ROWS)
    assert (report["end"], report["by"], report["part"], report["note"]) == ("given-back", "program", CHOICE_MATCH, "")
    assert report["agent"] == agent_id(world)   # the holder's own Agent reports it, not the talk box
    assert report["text"] == git(folder, "show", f"feature-history:.given-back/{CHOICE_MATCH}.md").rstrip("\n")   # the record keeps the text without its last newline
    assert holdernote.sweep(world.laptop, "laptop", hooks.Gate(world.laptop), ended_since="2000-01-01T00:00:00Z") == []
    assert len(rows(world, REPORT_ROWS)) == 1


def test_a_gone_holder_an_overnight_run_started_gets_a_note_but_no_report_from_the_sweep(world, ups, holders_and_reports):
    import json
    folder = repo_on_branch(world.tmp / "work")
    ready(world, ups)
    began(world, ups, SESSION, folder)
    assert claim(world, CHOICE_MATCH, "history list", folder=folder).returncode == 0
    hook(world, "SessionEnd", extra={"reason": "logout"}, folder=folder)
    record = world.laptop.resolve().parent / "overnight" / "run1" / "helpers" / "01" / "record.json"   # the run's record of the helper that ran this session
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"n": 1, "session": SESSION, "part": {"id": CHOICE_MATCH}}), encoding="utf-8")
    assert holdernote._is_overnight_helper(world.laptop, SESSION) and not holdernote._is_overnight_helper(world.laptop, "another-session")
    done = holdernote.sweep(world.laptop, "laptop", hooks.Gate(world.laptop), ended_since="2000-01-01T00:00:00Z")
    assert [(d["part"], d["note"]) for d in done] == [(CHOICE_MATCH, "branch")] and "report" not in done[0]
    assert rows(world, REPORT_ROWS) == []   # the run writes that part's report when the helper ends


def test_a_gone_holders_give_back_with_the_switch_off_writes_no_report(part_reports_off, world, ups, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", holders.SWITCH)
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", holders.SWITCH)
    folder = repo_on_branch(world.tmp / "work")
    ready(world, ups)
    began(world, ups, SESSION, folder)
    assert claim(world, CHOICE_MATCH, "history list", folder=folder).returncode == 0
    hook(world, "SessionEnd", extra={"reason": "logout"}, folder=folder)
    done = holdernote.sweep(world.laptop, "laptop", hooks.Gate(world.laptop), ended_since="2000-01-01T00:00:00Z")
    assert [d["part"] for d in done] == [CHOICE_MATCH] and "report" not in done[0]
    assert rows(world, REPORT_ROWS) == []
