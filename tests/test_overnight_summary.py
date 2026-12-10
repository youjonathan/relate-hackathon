"""The All-Nighter morning summary: built from synthetic run folders; the power, merge and cards pieces and
the Decided read are stood in for, the demo snapshot is read from a real temporary copy."""
import json
import os
import shlex
import time
from datetime import datetime, timedelta, timezone
from argparse import Namespace
from pathlib import Path

import pytest

from gatekeeper import decided
from gatekeeper.overnight import cards, donewhen, layout, merge, power, procs, runner, summary
from gatekeeper.overnight.layout import Kit, RunPaths
from test_demo_state import scene, world, clock, S1, S2, S3, S4, REPORTS  # noqa: F401  (fixtures)
from test_demo_state import sign_v2, v2_text
from test_overnight_seam import COMMIT, make_repo
from test_hooks import git

REAL_UNSAFE_REASON = merge.unsafe_reason
RUN_ID = "20261205-060000"
START = "2026-12-05T06:00:00Z"
STOP = "2026-12-05T16:00:00Z"
UNTIL = "2026-12-05T16:00:00Z"


@pytest.fixture(autouse=True)
def pacific(monkeypatch):
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    time.tzset()
    yield
    monkeypatch.delenv("TZ")
    time.tzset()


def hhmm(utc_hour, minute=0):
    return f"{(utc_hour - 8) % 24:02d}:{minute:02d}"  # December: Pacific is UTC-8


def make_run(tmp_path, stopped=True, runner_pid=None, test="pytest -q", **over):
    home = tmp_path / "home"
    root = layout.run_root(home, RUN_ID)
    root.mkdir(parents=True)
    data = {"id": RUN_ID, "display_name": "All-Nighter", "project": str(tmp_path / "proj"), "home": str(home),
            "copy": str(home / "copy"), "mode": "tell", "person": "p1",
            "settings": {"parts": [], "until": UNTIL, "cap": {"kind": "hours", "value": 6}, "test": test,
                         "test_timeout_min": 20, "codex": False, "helpers": 2, "model": "m", "idea": None,
                         "claude_cmd": "claude", "codex_cmd": "codex", "modal": False},
            "started_at": START, "runner_pid": runner_pid, "caffeinate_pid": None, "base_branch": "main",
            "base_commit": "abc", "integration_branch": f"overnight/{RUN_ID}/merged",
            "integration_worktree": str(root / "worktrees" / "merged"),
            "stopped_at": STOP if stopped else None, "stop_reason": "stop-time" if stopped else None, "notes": []}
    data.update(over)
    layout.write_json(root / "run.json", data)
    return RunPaths(root)


def add_helper(run, n, part, program="claude", end="finished", stream=None, **rec):
    paths = run.helper(n)
    paths.root.mkdir(parents=True)
    record = {"n": n, "part": part, "program": program, "session": "s", "branch": f"overnight/{RUN_ID}/{part['id']}",
              "worktree": str(run.worktrees / part["id"]), "pid": 0, "started_at": START, "ended_at": STOP,
              "end_reason": end, "exit_code": 0, "argv": [], "wip_commit": None, "merge": None}
    record.update(rec)
    layout.write_json(paths.record, record)
    if stream is not None:
        paths.stream.write_text("".join(f"{t}\t{line}\n" for t, line in stream), encoding="utf-8")
    return record


def assistant(text=None, tool=None):
    content = [{"type": "text", "text": text}] if text else [{"type": "tool_use", "name": tool}]
    return json.dumps({"type": "assistant", "message": {"content": content}})


CAL = {"id": "p-cal", "title": "Calendar view"}
REM = {"id": "p-rem", "title": "Reminder texts"}


@pytest.fixture
def stand_ins(monkeypatch):
    """Quiet defaults for the pieces other builders fill in; a test changes `state` to say otherwise."""
    state = {"report": {"last_heartbeat": STOP, "gaps": [], "restarted": False, "pmset": []},
             "cards": [], "left_cards": [], "decided": {"copy": "c", "since": START, "count": 0, "left_out": 0,
                                                        "decided": [], "no_choices_logged": [], "note": ""}}
    monkeypatch.setattr(power, "sleep_report", lambda run, now=None, end=None: state["report"])
    monkeypatch.setattr(merge, "branch_state",
                        lambda wt: {"last_commit": "c0ffee1 tidy", "last_commit_at": "2026-12-05T15:30:00Z", "uncommitted": 2})
    monkeypatch.setattr(merge, "unsafe_reason", lambda *a, **k: None)  # most runs here are made up: no repository to read
    monkeypatch.setattr(merge, "undo_line", lambda branch, commit: f"git revert -m 1 {commit}  (on {branch})")
    monkeypatch.setattr(cards, "load", lambda run: list(state["cards"]))
    monkeypatch.setattr(cards, "from_left_out", lambda lines, by_work, rights=None: [dict(c) for c in state["left_cards"]])
    monkeypatch.setattr(decided, "show", lambda copy, since=None: state["decided"])
    monkeypatch.setattr(summary, "demo_snapshot", lambda kit, idea: {"steps": [], "note": "no demo here"})
    return state


# ---- how the run ended ------------------------------------------------------------------------------

def test_an_ended_run_says_start_stop_and_the_stop_time(tmp_path, stand_ins):
    run = make_run(tmp_path)
    s = summary.build(run)
    assert s["title"] == "All-Nighter: since you last looked"
    assert (s["run"]["id"], s["run"]["started_local"], s["run"]["stopped_local"]) == (RUN_ID, hhmm(6), hhmm(16))
    assert s["ended"]["text"] == f"It stopped at the stop time you set ({hhmm(16)})."
    text = summary.as_text(s)
    assert "since you last looked" in text and f"Started {hhmm(6)}, stopped {hhmm(16)}." in text


@pytest.mark.parametrize("reason,sentence", [
    ("cap", "It stopped at the usage cap you set (6h of helper time)."),
    ("no-parts", "It stopped because no parts were left."),
    ("stopped", "You stopped it."),
    ("error", "An error stopped it.")])
def test_the_other_ways_a_run_ends(tmp_path, stand_ins, reason, sentence):
    run = make_run(tmp_path, stop_reason=reason)
    assert summary.build(run)["ended"]["text"] == sentence


def test_a_percent_cap_names_the_week_and_a_claude_limit_is_not_the_persons_cap(tmp_path, stand_ins):
    percent = make_run(tmp_path, stop_reason="cap")
    data = layout.read_json(percent.run_json)
    data["settings"]["cap"] = {"kind": "percent", "value": 80}
    layout.write_json(percent.run_json, data)
    assert summary.build(percent)["ended"]["text"] == "It stopped at the usage cap you set (80% of Claude's week)."
    data.update(stop_cause="claude-limit", notes=["Claude's 5-hour limit was reached: no more Claude helpers start tonight"])
    layout.write_json(percent.run_json, data)
    assert summary.build(percent)["ended"]["text"] == "It stopped because Claude's 5-hour limit was reached."
    data.update(stop_cause="codex-limit")
    layout.write_json(percent.run_json, data)
    assert summary.build(percent)["ended"]["text"] == "It stopped because Codex's usage limit was reached."


def test_an_error_names_its_line_and_every_note_shows_once(tmp_path, stand_ins):
    notes = ["Codex helpers are off for the rest of the night: no hooks", "Codex helpers are off for the rest of the night: no hooks",
             "the run stopped with an error: OSError: disk full"]
    run = make_run(tmp_path, stop_reason="error", notes=notes)
    s = summary.build(run)
    assert s["ended"]["text"] == "An error stopped it: OSError: disk full."
    assert s["notes"] == ["Codex helpers are off for the rest of the night: no hooks"]
    text = summary.as_text(s)
    assert text.count("Codex helpers are off for the rest of the night: no hooks") == 1
    assert "Notes\n- Codex helpers are off" in text and text.count("disk full") == 1
    assert "because an error" not in text and "because the usage cap" not in text


def test_a_ref_a_helper_changed_is_a_line_in_the_summary(tmp_path, stand_ins):
    line = "A helper changed refs/heads/main (it was 1234567890, now gone). Check it."
    run = make_run(tmp_path, ref_changes=[{"ref": "refs/heads/main", "was": "1", "now": None, "text": line}])
    s = summary.build(run)
    assert s["ref_changes"] == [line] and f"- {line}" in summary.as_text(s)


@pytest.mark.parametrize("kind,restarted,words", [("slept", False, "the laptop slept"),
                                                  ("stopped", False, "the run was ended"),
                                                  ("restarted", True, "the laptop restarted or lost power")])
def test_a_run_whose_process_is_gone_with_no_stop_record_says_its_last_heartbeat(tmp_path, stand_ins, kind, restarted, words):
    run = make_run(tmp_path, stopped=False, runner_pid=999999)
    stand_ins["report"] = {"last_heartbeat": "2026-12-05T10:15:00Z", "restarted": restarted, "pmset": [],
                           "gaps": [{"from": "2026-12-05T10:15:00Z", "to": None, "seconds": 3600, "kind": kind}]}
    s = summary.build(run)
    assert s["ended"]["state"] == "died"
    assert s["ended"]["text"] == f"The run stopped early; its last heartbeat was at {hhmm(10, 15)}: {words}."


def test_a_live_runner_is_not_called_dead(tmp_path, stand_ins, monkeypatch):
    run = make_run(tmp_path, stopped=False, runner_pid=4242)
    monkeypatch.setattr(procs, "alive", lambda pid: True)
    monkeypatch.setattr(procs, "command_of", lambda pid: f"python -m gatekeeper.overnight _run {run.root}")
    assert summary.build(run)["ended"]["state"] == "running"
    # a `--foreground` run has the start command's line, with no run folder on it
    monkeypatch.setattr(procs, "command_of", lambda pid: "python -m gatekeeper.overnight start --parts a --until 08:00 --cap 6h --foreground")
    assert summary.build(run)["ended"]["state"] == "running"
    assert summary.runner_alive({"runner_pid": 4242, "id": RUN_ID, "home": "/h"}) is True
    # this package's command, but another run's folder or no foreground flag: not this run's process
    monkeypatch.setattr(procs, "command_of", lambda pid: "python -m gatekeeper.overnight _run /h/overnight/20200101-000000")
    assert summary.build(run)["ended"]["state"] == "died"
    monkeypatch.setattr(procs, "command_of", lambda pid: "python -m gatekeeper.overnight status --json")
    assert summary.build(run)["ended"]["state"] == "died"
    # a reused process id that is some other program is not the runner
    monkeypatch.setattr(procs, "command_of", lambda pid: "/usr/bin/vim notes.txt")
    assert summary.build(run)["ended"]["state"] == "died"


def test_a_sleep_gap_is_said_with_its_times(tmp_path, stand_ins):
    run = make_run(tmp_path)
    stand_ins["report"]["gaps"] = [{"from": "2026-12-05T10:00:00Z", "to": "2026-12-05T10:45:00Z",
                                    "seconds": 2700, "kind": "slept"}]
    text = summary.as_text(summary.build(run))
    assert f"The laptop slept from {hhmm(10)} to {hhmm(10, 45)} (45 minutes)." in text


# ---- what got done ----------------------------------------------------------------------------------

def test_merged_and_unmerged_parts_with_reasons_undo_lines_and_where_each_stopped(tmp_path, stand_ins):
    run = make_run(tmp_path)
    add_helper(run, 1, CAL, stream=[("2026-12-05T09:00:00.100Z", assistant("Starting the calendar")),
                                    ("2026-12-05T09:30:00.250Z", assistant("x" * 150)),
                                    ("2026-12-05T09:31:00.000Z", json.dumps({"type": "result"}))])
    add_helper(run, 2, REM, program="codex", end="error",
               stream=[("2026-12-05T11:00:00.000Z", assistant(tool="Bash"))])
    layout.append_jsonl(run.merges, {"n": 1, "branch": f"overnight/{RUN_ID}/p-cal", "merged": True, "commit": "deadbee",
                                     "tests_passed": True, "reason": "", "at": STOP})
    layout.append_jsonl(run.merges, {"n": 2, "branch": f"overnight/{RUN_ID}/p-rem", "merged": False, "commit": None,
                                     "tests_passed": False, "reason": "the tests failed", "at": STOP})
    s = summary.build(run)
    one, two = s["helpers"]
    assert one["merged"] and one["merge_commit"] == "deadbee"
    assert one["undo"] == f"git revert -m 1 deadbee  (on overnight/{RUN_ID}/merged)"
    assert one["stopped_at"]["at_local"] == hhmm(9, 31)
    assert one["stopped_at"]["text"] == "x" * 99 + "…" and len(one["stopped_at"]["text"]) == 100
    assert not two["merged"] and two["not_merged_reason"] == "the tests failed"
    assert two["stopped_at"]["text"] == "used the tool Bash" and two["program_name"] == "Codex"
    assert two["branch_state"]["uncommitted"] == 2
    assert [b["reason"] for b in s["not_merged"]] == ["the tests failed"]
    text = summary.as_text(s)
    assert "Helper 1 (Claude Code) worked on \"Calendar view\" and finished its part." in text
    assert "To undo it: git revert -m 1 deadbee" in text
    assert "Not merged: the tests failed." in text and "Branches not merged" in text
    assert "2 files left uncommitted" in text and "last commit c0ffee1 tidy" in text


def test_with_no_test_command_nothing_merged_and_the_reason_says_so(tmp_path, stand_ins):
    run = make_run(tmp_path, test=None)
    add_helper(run, 1, CAL)
    s = summary.build(run)
    assert s["helpers"][0]["not_merged_reason"] == "no test command was given, so nothing merges"
    assert s["bring_in"] is None


def test_the_merge_line_comes_only_when_something_merged(tmp_path, stand_ins):
    run = make_run(tmp_path)
    add_helper(run, 1, CAL)
    layout.append_jsonl(run.merges, {"n": 1, "branch": f"overnight/{RUN_ID}/p-cal", "merged": False, "commit": None,
                                     "tests_passed": False, "reason": "the tests failed", "at": STOP})
    assert "git merge" not in summary.as_text(summary.build(run))
    layout.append_jsonl(run.merges, {"n": 1, "branch": f"overnight/{RUN_ID}/p-cal", "merged": True, "commit": "abc1234",
                                     "tests_passed": True, "reason": "", "at": STOP})
    s = summary.build(run)
    assert s["bring_in"]["command"] == f"git merge overnight/{RUN_ID}/merged"
    assert f"run this in {tmp_path / 'proj'}: git merge overnight/{RUN_ID}/merged" in summary.as_text(s)


# ---- Decided lines ----------------------------------------------------------------------------------

def line(chose, task_title, work="work-1", kind="choice", over=""):
    return {"id": f"d-{chose}", "type": kind, "chose": chose, "why": "simpler", "over": over, "at": "2026-12-05T10:00:00Z",
            "helper": {}, "task": {"work": work, "title": task_title} if task_title else None}


def test_decided_lines_are_grouped_by_part_with_the_undo_line_and_the_note_once(tmp_path, stand_ins):
    run = make_run(tmp_path)
    add_helper(run, 1, CAL)
    add_helper(run, 2, REM)
    layout.append_jsonl(run.merges, {"n": 1, "branch": f"overnight/{RUN_ID}/p-cal", "merged": True, "commit": "deadbee",
                                     "tests_passed": True, "reason": "", "at": STOP})
    stand_ins["decided"] = {"copy": "c", "since": START, "count": 4, "left_out": 0, "note": "", "no_choices_logged": [
        {"work": "w9", "title": "dashboard", "at": STOP, "files": 3, "helper": None}], "decided": [
        line("Used SQLite", "calendar view"), line("Used a grid", "Calendar view - month grid", work="w2"),
        line("Texts only", "reminder texts"), line("Picked tabs", None)]}
    s = summary.build(run)
    groups = {g["part"]["id"]: g for g in s["decided"]["groups"]}
    assert [i["chose"] for i in groups["p-cal"]["lines"]] == ["Used SQLite", "Used a grid"]
    assert groups["p-cal"]["merged"] and groups["p-cal"]["undo"] == [f"git revert -m 1 deadbee  (on overnight/{RUN_ID}/merged)"]
    assert not groups["p-rem"]["merged"] and groups["p-rem"]["undo"] == []
    assert [i["chose"] for i in s["decided"]["other"]] == ["Picked tabs"]
    text = summary.as_text(s)
    assert text.count("Overturning one line is not built yet; undo the part instead.") == 1
    assert text.count("To undo it: git revert -m 1 deadbee") == 1 and "To undo the part" not in text
    assert "dashboard (3 files)" in text and "Used SQLite (why: simpler)" in text


def test_no_choices_logged_and_no_kinds_are_each_said_in_one_line(tmp_path, stand_ins):
    run = make_run(tmp_path)
    text = summary.as_text(summary.build(run))
    assert "No choices were logged." in text and "Overturning" not in text
    stand_ins["decided"] = {"copy": "c", "since": START, "count": 0, "left_out": 0, "decided": [],
                            "no_choices_logged": [], "no_kinds": True, "note": ""}
    text = summary.as_text(summary.build(run))
    assert ("This copy cannot record Decided lines until it takes the newer kinds (start offers it)." in text
            and "No choices were logged." not in text)


def test_the_decided_read_gets_the_run_start_as_its_since(tmp_path, stand_ins, monkeypatch):
    run = make_run(tmp_path)
    seen = {}
    monkeypatch.setattr(decided, "show", lambda copy, since=None: seen.update(copy=copy, since=since) or stand_ins["decided"])
    summary.build(run)
    assert seen == {"copy": tmp_path / "home" / "copy", "since": START}


# ---- cards ------------------------------------------------------------------------------------------

def test_cards_list_left_out_ones_first_with_question_part_and_why(tmp_path, stand_ins):
    run = make_run(tmp_path)
    add_helper(run, 1, CAL)
    saved = {"id": "c1", "part": CAL, "n": 1, "question": "Should it send the email?", "evidence": "", "call": "mail",
             "why_person": "sending", "source": "refused-call", "at": STOP}
    left = {"id": "c2", "part": CAL, "n": 1, "question": "Is leaving out the calendar link fine?", "evidence": "",
            "call": None, "why_person": "made smaller than asked", "source": "left-out", "at": STOP}
    stand_ins["cards"] = [saved]
    stand_ins["left_cards"] = [left, dict(saved, id="c1-again")]  # the same question on the same part is one card
    stand_ins["decided"] = {"copy": "c", "since": START, "count": 1, "left_out": 1, "note": "", "no_choices_logged": [],
                            "decided": [line("the calendar link", "calendar view", kind="left out")]}
    s = summary.build(run)
    assert [c["question"] for c in s["cards"]] == ["Is leaving out the calendar link fine?", "Should it send the email?"]
    text = summary.as_text(s)
    assert text.index("Is leaving out") < text.index("Should it send") and "Why it is yours: sending" in text
    assert "(part: Calendar view)" in text


def test_with_no_cards_the_section_says_nothing_is_waiting(tmp_path, stand_ins):
    assert "Nothing is waiting." in summary.as_text(summary.build(make_run(tmp_path)))


# ---- the demo check ---------------------------------------------------------------------------------

def snap(*steps):
    return {"steps": [{"id": i, "title": t, "state": st, "why": w} for i, t, st, w in steps], "note": ""}


def test_demo_steps_that_changed_and_the_run_it_again_list(tmp_path, stand_ins):
    run = make_run(tmp_path)
    layout.write_json(run.demo_start, snap(("s1", "Open the calendar", "worked", ""), ("s2", "See tables", "worked", ""),
                                           ("s3", "Reports", "never run", "")))
    layout.write_json(run.demo_end, snap(("s1", "Open the calendar", "run it again", "new work for Calendar"),
                                         ("s2", "See tables", "worked", ""), ("s3", "Reports", "broken by a cut", "cut")))
    s = summary.build(run)
    assert [(c["id"], c["before"], c["after"]) for c in s["demo"]["changed"]] == [
        ("s1", "worked", "run it again"), ("s3", "never run", "broken by a cut")]
    assert [r["id"] for r in s["demo"]["run_again"]] == ["s1"]
    text = summary.as_text(s)
    assert "\"Open the calendar\": was worked, now run it again." in text
    assert "1. Open the calendar (new work for Calendar)" in text


def test_a_missing_end_check_is_read_fresh_and_never_runs_a_step(tmp_path, stand_ins, monkeypatch):
    run = make_run(tmp_path)
    layout.write_json(run.demo_start, snap(("s1", "Open", "worked", "")))
    called = []
    monkeypatch.setattr(summary, "demo_snapshot",
                        lambda kit, idea: called.append((kit.project, idea)) or snap(("s1", "Open", "run it again", "x")))
    s = summary.build(run)
    assert called == [(tmp_path / "proj", None)] and s["demo"]["end_saved"] is False
    assert [r["id"] for r in s["demo"]["run_again"]] == ["s1"]
    assert "the run saved no check at its end" in summary.as_text(s)


# ---- demo_snapshot against a real copy -------------------------------------------------------------

def test_demo_snapshot_reads_a_real_copy_read_only(world, clock, tmp_path):  # noqa: F811
    laptop = scene(world, clock)
    sign_v2(world, laptop, clock, v2_text((REPORTS,)))
    world.close_all()
    kit = Kit(project=tmp_path, home=tmp_path, copy=world.laptop, mode="tell", person="p", python="", src="", relate=None)
    before = (world.laptop / "changes.jsonl").read_bytes()
    snap_ = summary.demo_snapshot(kit, None)
    assert {s["id"]: s["state"] for s in snap_["steps"]}[S3] == "broken by a cut"
    assert {"id", "title", "state", "why"} == set(snap_["steps"][0])
    assert [s for s in snap_["steps"] if s["id"] == S3][0]["why"]
    assert (world.laptop / "changes.jsonl").read_bytes() == before


def test_demo_snapshot_of_a_copy_with_no_demo_is_a_note_not_an_error(world, tmp_path):  # noqa: F811
    laptop = world.open(world.laptop)
    world.close_all()
    kit = Kit(project=tmp_path, home=tmp_path, copy=world.laptop, mode="tell", person="p", python="", src="", relate=None)
    got = summary.demo_snapshot(kit, None)
    assert got["steps"] == [] and got["note"]
    missing = Kit(project=tmp_path, home=tmp_path, copy=tmp_path / "nowhere", mode="", person="", python="", src="", relate=None)
    got = summary.demo_snapshot(missing, None)
    assert got["steps"] == [] and got["note"]


def test_decided_show_on_a_real_copy_reads_into_the_summary(world, clock, tmp_path, monkeypatch):  # noqa: F811
    scene(world, clock)
    world.close_all()
    run = make_run(tmp_path, copy=str(world.laptop))
    for name, fn in (("sleep_report", lambda r, now=None, end=None: {"last_heartbeat": STOP, "gaps": [], "restarted": False, "pmset": []}),):
        monkeypatch.setattr(power, name, fn)
    monkeypatch.setattr(cards, "load", lambda r: [])
    s = summary.build(run)
    assert s["decided"]["no_kinds"] is False and s["decided"]["count"] == 0
    assert "No choices were logged." in summary.as_text(s)


# ---- write and the command --------------------------------------------------------------------------

def test_write_makes_both_files_and_returns_the_summary(tmp_path, stand_ins):
    run = make_run(tmp_path)
    s = summary.write(run)
    assert json.loads(run.summary_json.read_text())["run"]["id"] == RUN_ID == s["run"]["id"]
    assert run.summary_txt.read_text() == summary.as_text(s)
    assert not [p for p in run.root.iterdir() if p.name.endswith(".tmp")]


def test_the_command_prints_the_text_and_writes_the_files(tmp_path, stand_ins, capsys):
    repo, home = make_repo(tmp_path)
    run = make_run(tmp_path, project=str(repo))
    code = summary.cmd_summary(Namespace(run=None, home=str(home), project=str(repo), json=False))
    out = capsys.readouterr().out
    assert code == 0 and out == run.summary_txt.read_text() and "since you last looked" in out


def test_the_command_with_json_prints_the_data(tmp_path, stand_ins, capsys):
    repo, home = make_repo(tmp_path)
    run = make_run(tmp_path, project=str(repo))
    code = summary.cmd_summary(Namespace(run=RUN_ID, home=str(home), project=str(repo), json=True))
    data = json.loads(capsys.readouterr().out)
    assert code == 0 and data["run"]["id"] == RUN_ID and data["title"].endswith("since you last looked")


def test_the_command_with_no_run_raises_the_plain_error(tmp_path, stand_ins):
    repo, home = make_repo(tmp_path)
    with pytest.raises(layout.OvernightError):
        summary.cmd_summary(Namespace(run=None, home=str(home), project=str(repo), json=False))


# ---- the "done when" checklist ---------------------------------------------------------------------------------

PART_A = {"id": "p-a", "title": "Sign-in"}


def verdict(*passed, proof="ran it"):
    items = [{"k": k, "item": f"item {k}", "passed": p, "proof": proof if p is not None else ""}
             for k, p in enumerate(passed, 1)]
    return {"all_passed": all(p is True for p in passed), "items": items}


def test_a_failed_checklist_is_shown_with_each_item_and_its_proof_cut(tmp_path, stand_ins):
    run = make_run(tmp_path)
    add_helper(run, 1, PART_A, end="checklist-failed", done_when=verdict(True, False, None, proof="x" * 300))
    s = summary.build(run)
    (h,) = s["helpers"]
    assert h["checklist"]["items"][0]["proof"] == "x" * 159 + "\u2026"
    assert [i["passed"] for i in h["checklist"]["items"]] == [True, False, None]
    assert h["not_merged_reason"] == "not every 'done when' item passed, so no merge was tried"
    text = summary.as_text(s)
    assert "finished, but not every 'done when' item passed" in text
    assert "'Done when' list: 1 of 3 items passed." in text
    assert "2. item 2: failed (" in text and "3. item 3: not reported" in text and "1. item 1: passed (" in text
    assert "Branches not merged" in text


def test_a_part_with_no_list_shows_no_checklist_lines(tmp_path, stand_ins):
    run = make_run(tmp_path)
    add_helper(run, 1, PART_A)
    s = summary.build(run)
    assert s["helpers"][0]["checklist"] is None and "'Done when' list" not in summary.as_text(s)


def test_a_drafted_list_gets_one_card_until_it_is_accepted(tmp_path, stand_ins):
    from gatekeeper.overnight import donewhen
    run = make_run(tmp_path)
    home = tmp_path / "home"
    add_helper(run, 1, PART_A, drafted_done_when=True)
    add_helper(run, 2, PART_A, drafted_done_when=True)  # the same part drafted twice: one card
    donewhen.save_draft(home, PART_A, ["it loads", "it saves"])
    s = summary.build(run)
    assert len(s["cards"]) == 1
    accept = (f"{shlex.quote(str(runner.SCRIPT))} done-when p-a --accept "
              f"--project {tmp_path / 'proj'} --home {home}")
    assert s["cards"][0]["question"] == f"Helper 1 drafted a 'done when' list for Sign-in; accept it with: {accept}"
    text = summary.as_text(s)
    assert f"accept it with: {accept}" in text and "accept it with: all-nighter" not in text
    assert "  1. it loads" in text and "  2. it saves" in text
    donewhen.accept(home, "p-a")
    assert summary.build(run)["cards"] == []


# ---- not started, refused starts, order, the end of the last gap -------------------------------------

def test_picked_parts_with_no_helper_are_named_with_the_runners_reason_or_a_default(tmp_path, stand_ins):
    run = make_run(tmp_path)
    data = layout.read_json(run.run_json)
    data["settings"]["parts"] = [CAL, REM, {"id": "p-x", "title": "Third"}]
    data["not_started"] = {"p-rem": {"title": "Reminder texts", "reason": "the cap came first", "at": STOP}}
    layout.write_json(run.run_json, data)
    add_helper(run, 1, CAL)
    s = summary.build(run)
    assert [p["id"] for p in s["not_started"]] == ["p-rem", "p-x"]
    text = summary.as_text(s)
    assert "Not started tonight" in text
    assert '- "Reminder texts": the cap came first.' in text
    assert '- "Third": it never came up.' in text
    assert '"Calendar view": it never' not in text


def test_with_every_part_started_there_is_no_not_started_section(tmp_path, stand_ins):
    run = make_run(tmp_path)
    data = layout.read_json(run.run_json)
    data["settings"]["parts"] = [CAL]
    layout.write_json(run.run_json, data)
    add_helper(run, 1, CAL)
    assert "Not started tonight" not in summary.as_text(summary.build(run))


def test_a_refused_start_is_said_as_did_not_start_never_worked_on(tmp_path, stand_ins):
    run = make_run(tmp_path)
    add_helper(run, 1, CAL, program="codex", end="claim-missing", pid=None,
               claim_line="did not start: the hooks check failed")
    add_helper(run, 2, REM, end="claim-missing", pid=None, claim_line="no login is stored")
    s = summary.build(run)
    text = summary.as_text(s)
    assert 'Helper 1 (Codex) did not start: "Calendar view": the hooks check failed.' in text
    assert 'Helper 2 (Claude Code) did not start: "Reminder texts": no login is stored.' in text
    assert "worked on" not in text and s["not_merged"] == []


def test_waiting_for_you_comes_before_what_got_done(tmp_path, stand_ins):
    run = make_run(tmp_path)
    add_helper(run, 1, CAL)
    stand_ins["cards"] = [{"id": "c1", "part": CAL, "n": 1, "question": "Send it?", "evidence": "", "call": "mail",
                           "why_person": "sending", "source": "refused-call", "at": STOP}]
    stand_ins["report"]["gaps"] = [{"from": "2026-12-05T10:00:00Z", "to": "2026-12-05T10:45:00Z",
                                    "seconds": 2700, "kind": "slept"}]
    text = summary.as_text(summary.build(run))
    assert text.index("It stopped at the stop time") < text.index("Waiting for you") < text.index("What got done")
    assert text.index("Send it?") < text.index("What got done")


def test_an_ended_run_is_measured_to_its_stop_and_a_live_one_to_now(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(power, "sleep_report", lambda run, now=None, end=None: seen.append((now, end)) or {})
    monkeypatch.setattr(decided, "show", lambda copy, since=None: {"no_kinds": True})
    monkeypatch.setattr(summary, "demo_snapshot", lambda kit, idea: {"steps": [], "note": ""})
    summary.build(make_run(tmp_path))
    assert seen[-1][0] is None and seen[-1][1] == layout.parse_utc(STOP)
    summary.build(make_run(tmp_path / "b", stopped=False))
    assert seen[-1][1] is None and seen[-1][0] is not None


def test_a_gap_shows_one_line_from_the_macs_own_log(tmp_path, stand_ins):
    run = make_run(tmp_path)
    stand_ins["report"]["gaps"] = [{"from": "2026-12-05T10:00:00Z", "to": "2026-12-05T10:45:00Z", "seconds": 2700,
                                    "kind": "slept", "pmset": [
        {"at": "2026-12-05T10:14:00Z", "line": "2026-12-05 02:14:00 -0800 Sleep   Entering Sleep state"},
        {"at": "2026-12-05T10:44:00Z", "line": "2026-12-05 02:44:00 -0800 Wake    Wake from Normal Sleep"}]}]
    text = summary.as_text(summary.build(run))
    assert f"  The Mac's own log says it went to sleep at {hhmm(10, 14)}." in text
    assert text.count("own log") == 1


# ---- the usage line, the not-merged words, the closing line, the wording ------------------------------

REAL_FIVE = ('{"type":"rate_limit_event","rate_limit_info":{"status":"allowed","resetsAt":1796538000,"rateLimitType":'
             '"five_hour","unifiedWindows":{"five_hour":{"utilization":0.88,"resetsAt":1796538000,"status":"allowed"}}}}')
WEEK_91 = ('{"type":"rate_limit_event","rate_limit_info":{"status":"allowed","rateLimitType":"five_hour","unifiedWindows":'
           '{"five_hour":{"utilization":0.88,"resetsAt":1796538000,"status":"allowed"},'
           '"seven_day":{"utilization":0.91,"resetsAt":1796900000,"status":"allowed_warning"}}}}')


def with_cap(run, cap):
    data = layout.read_json(run.run_json)
    data["settings"]["cap"] = cap
    layout.write_json(run.run_json, data)


def test_the_usage_line_says_helper_hours_for_an_hours_cap_and_the_five_hour_window(tmp_path, stand_ins):
    run = make_run(tmp_path)
    add_helper(run, 1, CAL, stream=[("2026-12-05T09:30:00.000Z", REAL_FIVE)], started_at=START, ended_at="2026-12-05T08:30:00Z")
    s = summary.build(run)
    assert s["usage"]["text"].startswith("Usage: the cap was 6h of helper time. The helpers used 2.5 helper-hours.")
    assert "Claude's 5-hour window read 88% at " + hhmm(9, 30) in s["usage"]["text"]
    text = summary.as_text(s)
    assert text.index("Usage: the cap") < text.index("Waiting for you")


def test_the_usage_line_for_a_percent_cap_gives_the_week_or_says_none_came(tmp_path, stand_ins):
    run = make_run(tmp_path)
    with_cap(run, {"kind": "percent", "value": 90})
    add_helper(run, 1, CAL, stream=[("2026-12-05T09:30:00.000Z", REAL_FIVE)])
    assert ("Claude did not report its week, so the percent cap had no reading."
            in summary.build(run)["usage"]["text"])
    run2 = make_run(tmp_path / "two")
    with_cap(run2, {"kind": "percent", "value": 90})
    add_helper(run2, 1, CAL, stream=[("2026-12-05T09:30:00.000Z", WEEK_91)])
    line = summary.build(run2)["usage"]["text"]
    assert line.startswith(f"Usage: the cap was 90% of Claude's week. Claude's week read 91% at {hhmm(9, 30)}.")
    assert "5-hour window read 88%" in line


def test_each_end_reason_gets_its_own_true_not_merged_words(tmp_path, stand_ins):
    run = make_run(tmp_path)
    ends = ["needs-person", "error", "max-turns", "stopped", "cap", "claim-missing", None]
    for n, end in enumerate(ends, 1):
        add_helper(run, n, {"id": f"p{n}", "title": f"Part {n}"}, end=end, wip_commit="abc" if end == "needs-person" else None)
    s = summary.build(run)
    why = [h["not_merged_reason"] for h in s["helpers"]]
    assert why[0] == 'the helper stopped to ask you something (see "Waiting for you" above), so no merge was tried'
    assert why[1] == "the helper ended with an error, so no merge was tried"
    assert why[2] == "the helper ran out of turns before it finished, so no merge was tried"
    assert why[3] == "the helper was stopped before it finished, so no merge was tried"
    assert why[4] == "the helper was stopped when a usage limit or cap was reached, before it finished, so no merge was tried"
    assert why[5] == "the helper did not take its part and was stopped, so no merge was tried"
    assert why[6] == "no record says how the helper ended, so no merge was tried"
    assert not any("did not finish" in w for w in why)
    text = summary.as_text(s)
    first = s["helpers"][0]
    assert first["take_it"] == (f"Its work is committed on its branch. If you want it, run `git merge {first['branch']}` in "
                                f"{tmp_path / 'proj'}, or press Merge on the Agents screen (that needs the run's test command).")
    assert f"`git merge overnight/{RUN_ID}/p1`" in text and text.count("press Merge on the Agents screen") == 1


def test_a_merged_helper_says_its_tests_passed_and_a_folder_left_on_disk_is_named(tmp_path, stand_ins):
    run = make_run(tmp_path)
    add_helper(run, 1, CAL)
    add_helper(run, 2, REM, end="needs-person")
    (run.worktrees / "p-rem").mkdir(parents=True)
    layout.append_jsonl(run.merges, {"n": 1, "branch": f"overnight/{RUN_ID}/p-cal", "merged": True, "commit": "deadbee",
                                     "tests_passed": True, "reason": "the tests passed", "at": STOP})
    s = summary.build(run)
    assert s["helpers"][0]["tests_passed"] is True and s["helpers"][0]["folder"] is None
    assert s["helpers"][1]["folder"] == str(run.worktrees / "p-rem")
    text = summary.as_text(s)
    assert "Merged (commit deadbee); its tests passed." in text
    assert f"Its folder: {run.worktrees / 'p-rem'}" in text and text.count("Its folder:") == 1


def test_the_closing_line_says_what_it_brings_in_and_lists_the_parts_left_out(tmp_path, stand_ins):
    run = make_run(tmp_path)
    add_helper(run, 1, CAL)
    add_helper(run, 2, REM, end="needs-person")
    layout.append_jsonl(run.merges, {"n": 1, "branch": f"overnight/{RUN_ID}/p-cal", "merged": True, "commit": "deadbee",
                                     "tests_passed": True, "reason": "", "at": STOP})
    s = summary.build(run)
    assert s["bring_in"]["brings"] == ["Calendar view"]
    assert s["bring_in"]["left_out"] == [{"part": REM, "branch": f"overnight/{RUN_ID}/p-rem"}]
    tail = summary.as_text(s).split("To bring the work in")[1]
    assert 'That brings in: "Calendar view".' in tail
    assert f'- "Reminder texts": overnight/{RUN_ID}/p-rem' in tail


def test_a_draft_card_marks_an_item_no_helper_can_meet_and_a_merged_part_says_it_only_affects_later_runs(tmp_path, stand_ins):
    run = make_run(tmp_path)
    add_helper(run, 1, PART_A, drafted_done_when=True)
    layout.append_jsonl(run.merges, {"n": 1, "branch": f"overnight/{RUN_ID}/{PART_A['id']}", "merged": True,
                                     "commit": "deadbee", "tests_passed": True, "reason": "", "at": STOP})
    donewhen.save_draft(tmp_path / "home", PART_A, ["it loads", "The branch is pushed to the remote."])
    s = summary.build(run)
    assert s["cards"][0]["refused"] == {2: "pushing is a person's act"}
    text = summary.as_text(s)
    assert "  2. The branch is pushed to the remote. (a helper can never do this: pushing is a person's act)" in text
    assert "  1. it loads\n" in text
    assert "This part is already merged tonight, so accepting the list only affects later runs." in text


def test_when_cards_wait_the_ending_sentence_says_so_and_a_quiet_night_does_not(tmp_path, stand_ins):
    run = make_run(tmp_path)
    assert "wait for you below" not in summary.as_text(summary.build(run))
    stand_ins["cards"] = [{"id": "c1", "part": CAL, "question": "Pick one?", "items": []}]
    text = summary.as_text(summary.build(run))
    assert f"It stopped at the stop time you set ({hhmm(16)}). Some things wait for you below." in text


def test_last_heard_from_is_cut_at_a_word_with_an_ellipsis(tmp_path, stand_ins):
    run = make_run(tmp_path)
    words = " ".join(f"word{i:02d}" for i in range(40))
    add_helper(run, 1, CAL, stream=[("2026-12-05T09:30:00.000Z", assistant(words))])
    cut = summary.build(run)["helpers"][0]["stopped_at"]["text"]
    assert cut.endswith("…") and len(cut) <= 100
    assert cut[:-1].split()[-1] in words.split() and words.startswith(cut[:-1])


def test_the_no_demo_note_names_the_idea_and_says_steps_are_not_set_yet():
    note = summary._demo_note("idea idea-x-91 has no demo: no demo steps have been signed for it", {"idea-x-91": "Greeter"})
    assert note == 'The idea "Greeter" has no demo steps set for it yet.'
    assert summary._demo_note("idea idea-x-91 has no demo: no demo steps have been signed for it", {}) == \
        'The idea "idea-x-91" has no demo steps set for it yet.'
    assert summary._demo_note("there is no idea q in this copy", {}) == "there is no idea q in this copy"


# ---- a run that died, the words for each ending, and odd folders ---------------------------------------------------

def iso(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_a_run_that_died_reports_helper_hours_up_to_its_last_heartbeat(tmp_path, stand_ins):
    now = datetime.now(timezone.utc)
    run = make_run(tmp_path, stopped=False, stop_reason=None, started_at=iso(now - timedelta(hours=10)))
    add_helper(run, 1, CAL, end=None, ended_at=None, pid=999999, started_at=iso(now - timedelta(hours=10)))
    run.heartbeat.write_text(json.dumps({"at": iso(now - timedelta(hours=9)), "mono": 1, "boot": None}) + "\n")
    s = summary.build(run)
    assert s["usage"]["hours"] == 1.0
    assert "The helpers used 1.0 helper-hours." in s["usage"]["text"]
    # a later stream line moves the end later
    run.helper(1).stream.write_text(f"{iso(now - timedelta(hours=7))}\t{assistant('still going')}\n")
    assert summary.build(run)["usage"]["hours"] == 3.0


def test_a_live_run_still_counts_a_running_helper_to_now(tmp_path, stand_ins, monkeypatch):
    now = datetime.now(timezone.utc)
    run = make_run(tmp_path, stopped=False, stop_reason=None, runner_pid=os.getpid())
    monkeypatch.setattr(summary, "_runner_alive", lambda data: True)
    add_helper(run, 1, CAL, end=None, ended_at=None, pid=999999, started_at=iso(now - timedelta(hours=2)))
    run.heartbeat.write_text(json.dumps({"at": iso(now - timedelta(hours=9)), "mono": 1, "boot": None}) + "\n")
    assert summary.build(run)["usage"]["hours"] == pytest.approx(2.0, abs=0.05)


def git_repo_run(tmp_path, commit_on_branch, **over):
    """A real project with the run's integration branch and one helper branch (with or without a commit)."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    repo, _home = make_repo(tmp_path)
    git("branch", f"overnight/{RUN_ID}/merged", cwd=repo)
    branch = f"overnight/{RUN_ID}/p-cal"
    run = make_run(tmp_path)
    work = run.worktrees / "p-cal"
    git("worktree", "add", "-b", branch, str(work), f"overnight/{RUN_ID}/merged", cwd=repo)
    if commit_on_branch:
        (work / "b.txt").write_text("y\n")
        git(*COMMIT, "add", ".", cwd=work)
        git(*COMMIT, "commit", "-qm", "two", cwd=work)
    add_helper(run, 1, CAL, end="needs-person", branch=branch, worktree=str(work), **over)
    data = layout.read_json(run.run_json)
    data["base_commit"] = git("rev-parse", "main", cwd=repo).strip()
    layout.write_json(run.run_json, data)
    return run, branch


def test_its_work_is_committed_is_said_only_when_the_branch_has_work(tmp_path, stand_ins, monkeypatch):
    monkeypatch.setattr(merge, "unsafe_reason", REAL_UNSAFE_REASON)
    run, branch = git_repo_run(tmp_path / "with", commit_on_branch=True)
    take = summary.build(run)["helpers"][0]["take_it"]
    assert take.startswith("Its work is committed on its branch. If you want it, run `git merge ")
    run, branch = git_repo_run(tmp_path / "without", commit_on_branch=False)
    take = summary.build(run)["helpers"][0]["take_it"]
    assert take == "It committed no work."
    assert "committed on its branch" not in summary.as_text(summary.build(run))


def test_a_set_wip_commit_counts_as_committed_work(tmp_path, stand_ins, monkeypatch):
    monkeypatch.setattr(merge, "unsafe_reason", REAL_UNSAFE_REASON)
    run, branch = git_repo_run(tmp_path, commit_on_branch=False, wip_commit="abc1234")
    assert summary.build(run)["helpers"][0]["take_it"].startswith("Its work is committed on its branch.")


def test_a_branch_that_could_not_be_checked_says_so_and_gets_no_merge_line(tmp_path, stand_ins):
    run = make_run(tmp_path)
    add_helper(run, 1, CAL, end="stopped", wip_commit="abc",
               unsafe={"reason": None, "checked": False, "why": "git could not list what the branch changes"})
    take = summary.build(run)["helpers"][0]["take_it"]
    assert take == ("Its work is committed on its branch. It could not be checked for the stored Claude token, a private key of the kit or for "
                    "changes to the hooks' own files, so look at it before you merge it "
                    "(git could not list what the branch changes).")
    assert "git merge" not in take


def test_with_no_saved_check_a_branch_that_is_not_there_is_not_called_clean(tmp_path, stand_ins, monkeypatch):
    monkeypatch.setattr(merge, "unsafe_reason", REAL_UNSAFE_REASON)
    run, branch = git_repo_run(tmp_path, commit_on_branch=True)
    record = layout.read_json(run.helper(1).record)
    record["branch"] = f"overnight/{RUN_ID}/no-such-branch"
    record["wip_commit"] = "abc1234"  # so the work counts as committed
    layout.write_json(run.helper(1).record, record)
    take = summary.build(run)["helpers"][0]["take_it"]
    assert "look at it before you merge it" in take and "git merge" not in take


def test_work_that_could_not_be_committed_says_that_instead(tmp_path, stand_ins):
    run, branch = git_repo_run(tmp_path, commit_on_branch=False)
    data = layout.read_json(run.run_json)
    data["notes"] = ["Helper 1's work could not be committed (a lock file); it stays uncommitted in its folder, /x."]
    layout.write_json(run.run_json, data)
    take = summary.build(run)["helpers"][0]["take_it"]
    assert take == "Its work could not be committed, so it stays uncommitted in its folder."


def test_the_merge_button_is_named_only_when_the_run_has_a_test_command(tmp_path, stand_ins):
    run = make_run(tmp_path)
    add_helper(run, 1, CAL, end="needs-person", wip_commit="abc")
    assert "press Merge on the Agents screen" in summary.build(run)["helpers"][0]["take_it"]
    run2 = make_run(tmp_path / "b", test=None)
    add_helper(run2, 1, CAL, end="needs-person", wip_commit="abc")
    take = summary.build(run2)["helpers"][0]["take_it"]
    assert "Agents screen" not in take and take.endswith(f"in {tmp_path / 'b' / 'proj'}.")


def test_every_helper_with_work_that_did_not_merge_gets_the_merge_line_whatever_the_reason(tmp_path, stand_ins):
    """After a night with no test command (or any other reason), each helper's branch with work says how to take it."""
    run = make_run(tmp_path, test=None)
    add_helper(run, 1, CAL, end="finished", wip_commit="abc")
    h = summary.build(run)["helpers"][0]
    assert h["not_merged_reason"] == "no test command was given, so nothing merges"
    assert h["take_it"] == (f"Its work is committed on its branch. If you want it, run `git merge {h['branch']}` in "
                            f"{tmp_path / 'proj'}.")
    assert f"If you want it, run `git merge {h['branch']}`" in summary.as_text(summary.build(run))
    with_tests = make_run(tmp_path / "t")
    add_helper(with_tests, 1, CAL, end="max-turns", wip_commit="abc")
    take = summary.build(with_tests)["helpers"][0]["take_it"]
    assert "If you want it, run `git merge " in take and "press Merge on the Agents screen" in take
    nothing = make_run(tmp_path / "n", test=None)
    add_helper(nothing, 1, CAL, end="finished")
    assert summary.build(nothing)["helpers"][0]["take_it"] is None


def test_a_cap_ending_names_whose_limit_it_was(tmp_path, stand_ins):
    persons = make_run(tmp_path / "a", stop_reason="cap", stop_cause="usage-cap")
    add_helper(persons, 1, CAL, end="cap")
    h = summary.build(persons)["helpers"][0]
    assert h["ended_text"] == "was stopped at the usage cap you set"
    assert h["not_merged_reason"] == "the helper was stopped at the usage cap you set, before it finished, so no merge was tried"
    claude_run = make_run(tmp_path / "b", stop_reason="stop-time",
                          notes=["Claude's 5-hour limit was reached: no more Claude helpers start tonight and the running ones stop"])
    add_helper(claude_run, 1, CAL, end="cap")
    h = summary.build(claude_run)["helpers"][0]
    assert h["ended_text"] == "was stopped when Claude's 5-hour limit was reached"
    assert "usage cap" not in h["not_merged_reason"] and "5-hour limit was reached, before it finished" in h["not_merged_reason"]
    assert "worked on \"Calendar view\" and was stopped when Claude's 5-hour limit was reached." in summary.as_text(
        summary.build(claude_run))
    codex_run = make_run(tmp_path / "c", stop_reason="cap", stop_cause="codex-limit")
    add_helper(codex_run, 1, CAL, program="codex", end="cap")
    assert summary.build(codex_run)["helpers"][0]["ended_text"] == "was stopped when Codex's usage limit was reached"
    unknown = make_run(tmp_path / "d")
    add_helper(unknown, 1, CAL, end="cap")
    assert summary.build(unknown)["helpers"][0]["ended_text"] == "was stopped when a usage limit or cap was reached"


def test_the_accept_command_carries_the_idea_quoted(tmp_path, stand_ins):
    run = make_run(tmp_path / "my kit")
    data = layout.read_json(run.run_json)
    data["settings"]["idea"] = "idea two's"
    layout.write_json(run.run_json, data)
    data0 = layout.read_json(run.run_json)
    command = layout.command("done-when p-a --accept", data0["project"], data0["home"], data0["settings"]["idea"])
    assert command.endswith(f" --idea {shlex.quote('idea two' + chr(39) + 's')}")
    assert f"--project {shlex.quote(str(tmp_path / 'my kit' / 'proj'))}" in command
    home = shlex.quote(str(tmp_path / "my kit" / "home"))
    assert f"--home {home} --idea " in command
    data["settings"]["idea"] = None
    assert "--idea" not in layout.command("done-when p-a --accept", data["project"], data["home"], data["settings"]["idea"])


def test_a_helper_stopped_for_changing_the_hook_files_is_told_so(tmp_path, stand_ins):
    run = make_run(tmp_path)
    add_helper(run, 1, CAL, program="codex", end="stopped")
    add_helper(run, 2, REM, end="stopped")
    stand_ins["cards"] = [{"id": "c", "part": CAL, "n": 1, "source": "refused-call",
                           "question": "Helper 1 changed the hook launcher in its folder, so it was stopped; its branch is not merged."}]
    one, two = summary.build(run)["helpers"]
    assert one["ended_text"] == "was stopped because it changed the hook files in its folder"
    assert one["not_merged_reason"] == "the helper changed the hook files in its folder and was stopped, so no merge was tried"
    assert two["ended_text"] == "was stopped" and "before it finished" in two["not_merged_reason"]


def _refused_run(tmp_path, stand_ins, reason=None, card=None, end="finished"):
    """A run with one helper that has committed work (a work-in-progress commit) and was refused for safety:
    by its newest merge record (`reason`), by a saved card (`card`), or by neither."""
    run = make_run(tmp_path)
    add_helper(run, 1, CAL, end=end, wip_commit="abc")
    branch = f"overnight/{RUN_ID}/p-cal"
    if reason:
        layout.append_jsonl(run.merges, {"n": 1, "branch": branch, "merged": False, "commit": None,
                                         "tests_passed": None, "reason": reason, "at": STOP})
    if card:
        stand_ins["cards"] = [{"id": "c", "part": CAL, "n": 1, "source": "refused-call", "question": card.format(branch=branch)}]
    return run


NO_MERGE_LINE = 'Its work is committed on its branch. Do not merge it as it is: see its card under "Waiting for you".'


def test_no_merge_line_for_a_branch_whose_history_holds_the_claude_token(tmp_path, stand_ins):
    run = _refused_run(tmp_path, stand_ins, reason="a commit of it holds the stored Claude token")
    take = summary.build(run)["helpers"][0]["take_it"]
    assert take == NO_MERGE_LINE
    assert f"git merge overnight/{RUN_ID}/p-cal" not in summary.as_text(summary.build(run))


def test_no_merge_line_for_a_branch_that_changes_the_hooks_own_files(tmp_path, stand_ins):
    run = _refused_run(tmp_path, stand_ins, reason="it changes the hooks' own files: .relate-hook")
    assert summary.build(run)["helpers"][0]["take_it"] == NO_MERGE_LINE
    # the saved card alone is enough too, even with no merge record (the record may be missing)
    other = _refused_run(tmp_path / "c", stand_ins, card="{branch} changes .relate-hook; may that stay out of the merge?")
    assert summary.build(other)["helpers"][0]["take_it"] == NO_MERGE_LINE
    token = _refused_run(tmp_path / "t", stand_ins, card="{branch} holds the stored Claude token in its history; it is not merged. Who removes it?")
    assert summary.build(token)["helpers"][0]["take_it"] == NO_MERGE_LINE


def test_no_merge_line_for_a_helper_stopped_for_changing_the_hook_files(tmp_path, stand_ins):
    run = _refused_run(tmp_path, stand_ins, end="stopped",
                       card="Helper 1 changed the hook launcher in its folder, so it was stopped; its branch is not merged.")
    assert summary.build(run)["helpers"][0]["take_it"] == NO_MERGE_LINE


def _not_checked(run):
    record = layout.read_json(run.helper(1).record)
    record["unsafe"] = {"reason": None, "checked": False, "why": "git could not list what the branch changes"}
    layout.write_json(run.helper(1).record, record)


def test_a_refused_or_stopped_branch_keeps_the_do_not_merge_line_when_its_own_check_could_not_be_made(tmp_path, stand_ins):
    refused = _refused_run(tmp_path, stand_ins, reason="a commit of it holds the stored Claude token")
    _not_checked(refused)
    assert summary.build(refused)["helpers"][0]["take_it"] == NO_MERGE_LINE
    carded = _refused_run(tmp_path / "c", stand_ins, card="{branch} changes .relate-hook; may that stay out of the merge?")
    _not_checked(carded)
    assert summary.build(carded)["helpers"][0]["take_it"] == NO_MERGE_LINE
    stopped = _refused_run(tmp_path / "s", stand_ins, end="stopped",
                           card="Helper 1 changed the hook launcher in its folder, so it was stopped; its branch is not merged.")
    _not_checked(stopped)
    assert summary.build(stopped)["helpers"][0]["take_it"] == NO_MERGE_LINE
    plain = _refused_run(tmp_path / "p", stand_ins, reason="the tests failed")  # nothing unsafe: the unchecked line stays
    _not_checked(plain)
    take = summary.build(plain)["helpers"][0]["take_it"]
    assert "look at it before you merge it" in take and "git merge" not in take


def test_other_refusals_still_get_the_merge_line(tmp_path, stand_ins):
    run = _refused_run(tmp_path, stand_ins, reason="the tests failed")
    take = summary.build(run)["helpers"][0]["take_it"]
    assert "If you want it, run `git merge overnight/" in take and "Do not merge" not in take


def test_a_time_that_cannot_be_read_never_crashes_the_summary(tmp_path, stand_ins):
    run = make_run(tmp_path, stopped=False, stop_reason=None, started_at="yesterday")
    add_helper(run, 1, CAL, started_at="yesterday", ended_at="soon", end=None)
    add_helper(run, 2, REM, started_at=7, ended_at=[], end="finished")
    s = summary.build(run)
    assert s["usage"]["hours"] == 0.0
    summary.as_text(s)
    data = layout.read_json(run.run_json)
    data["stopped_at"] = "later"
    layout.write_json(run.run_json, data)
    summary.as_text(summary.build(run))


def test_a_record_with_odd_fields_is_read_as_far_as_it_goes(tmp_path, stand_ins):
    run = make_run(tmp_path)
    add_helper(run, 1, CAL, worktree=5, branch=["x"], program=3)
    odd = layout.read_json(run.helper(1).record)
    odd["part"] = "Calendar"
    layout.write_json(run.helper(1).record, odd)
    add_helper(run, 2, REM, worktree={"a": 1}, end="needs-person")
    s = summary.build(run)
    assert s["helpers"][0]["folder"] is None
    assert "Helper 1" in summary.as_text(s)


# ---- the merge line is offered only for the commit that was checked -------------------------------------------------

def test_a_saved_clean_check_offers_the_merge_line_only_while_the_branch_is_at_the_checked_commit(tmp_path, stand_ins):
    run, branch = git_repo_run(tmp_path, commit_on_branch=True)
    project = Path(layout.read_json(run.run_json)["project"])
    tip = git("rev-parse", branch, cwd=project).strip()
    record = layout.read_json(run.helper(1).record)
    record["unsafe"] = {"reason": None, "tip": tip}
    layout.write_json(run.helper(1).record, record)
    assert f"If you want it, run `git merge {branch}`" in summary.build(run)["helpers"][0]["take_it"]
    tree = git("rev-parse", f"{branch}^{{tree}}", cwd=project).strip()
    newer = git(*COMMIT, "commit-tree", tree, "-p", tip, "-m", "three", cwd=project).strip()
    git("update-ref", f"refs/heads/{branch}", newer, cwd=project)  # it moves, to a new commit past the start
    take = summary.build(run)["helpers"][0]["take_it"]
    assert "git merge" not in take
    assert take.endswith("The branch moved after it was checked, so look at it before you merge it.")
    record["unsafe"] = {"reason": None}  # a saved clean check that names no commit: the check is made again
    layout.write_json(run.helper(1).record, record)
    assert f"If you want it, run `git merge {branch}`" in summary.build(run)["helpers"][0]["take_it"]
    assert "moved" not in summary.build(run)["helpers"][0]["take_it"]


def test_a_saved_clean_check_whose_branch_cannot_be_read_says_so_and_not_that_it_moved(tmp_path, stand_ins):
    run, branch = git_repo_run(tmp_path, commit_on_branch=True)
    project = Path(layout.read_json(run.run_json)["project"])
    tip = git("rev-parse", branch, cwd=project).strip()
    record = layout.read_json(run.helper(1).record)
    record["unsafe"] = {"reason": None, "tip": tip}
    record["wip_commit"] = "abc1234"  # it did commit; but the branch is gone from the project now
    layout.write_json(run.helper(1).record, record)
    git("worktree", "remove", "--force", str(run.worktrees / "p-cal"), cwd=project)
    git("branch", "-D", branch, cwd=project)
    take = summary.build(run)["helpers"][0]["take_it"]
    assert "its branch could not be read" in take and "moved" not in take and "git merge" not in take


def test_a_branch_the_check_found_unsafe_keeps_its_reason_even_if_it_moved(tmp_path, stand_ins):
    run, branch = git_repo_run(tmp_path, commit_on_branch=True)
    record = layout.read_json(run.helper(1).record)
    record["unsafe"] = {"reason": "a commit of it holds the stored Claude token", "tip": "0" * 40}
    layout.write_json(run.helper(1).record, record)
    assert summary.build(run)["helpers"][0]["take_it"].endswith(
        "Do not merge it as it is: a commit of it holds the stored Claude token.")


def test_commits_past_start_are_counted_in_the_projects_folder_not_the_helpers(tmp_path, stand_ins):
    run, branch = git_repo_run(tmp_path, commit_on_branch=False)
    project = Path(layout.read_json(run.run_json)["project"])
    decoy = tmp_path / "decoy"
    git("clone", "-q", str(project), str(decoy), cwd=tmp_path)
    git("checkout", "-q", "-b", branch, cwd=decoy)
    (decoy / "z.txt").write_text("z\n")
    git(*COMMIT, "add", ".", cwd=decoy)
    git(*COMMIT, "commit", "-qm", "decoy", cwd=decoy)
    record = layout.read_json(run.helper(1).record)
    record["worktree"] = str(decoy)  # a helper that points its folder elsewhere
    layout.write_json(run.helper(1).record, record)
    assert summary._commits_past_start(layout.read_json(run.run_json), record, "") == 0
    assert summary.build(run)["helpers"][0]["take_it"] == "It committed no work."
