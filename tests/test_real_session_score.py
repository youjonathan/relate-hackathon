"""Tests of tools/real-session/score.py on synthetic evidence folders (no model, no clock, no network).

A record run and a tell run on a made-up timeline (Mac clock, base 18:00:00Z): the other machine's clock is
3 seconds ahead of the Mac's, measured as three readings (3.0, 3.4, 2.6; median 3.0, plus or minus 0.4).
"""

import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

pytestmark = pytest.mark.quick

SCORE = Path(__file__).resolve().parent.parent / "tools" / "real-session" / "score.py"
spec = importlib.util.spec_from_file_location("real_session_score", SCORE)
score = importlib.util.module_from_spec(spec)
spec.loader.exec_module(score)

BASE = datetime(2026, 12, 10, 18, 0, 0, tzinfo=timezone.utc)
OFFSET = 3.0


def at(sec, machine="mac"):
    """A time `sec` seconds after 18:00:00 on the Mac's clock, written on `machine`'s clock."""
    return (BASE + timedelta(seconds=sec + (OFFSET if machine == "other" else 0))).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


MACHINE = {"H1": "mac", "H2": "mac", "H3": "other", "H4": "other"}
PART = {"H1": "A", "H2": "B", "H3": "C", "H4": "D"}
C1, C2 = 90, 330     # change 1 signed at 18:01:30, change 2 at 18:05:30 (H3's first part-C write at 18:01:00)


def write(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(data if isinstance(data, str) else json.dumps(data))


def ev(h, sec, path, action="write"):
    return {"t": at(sec, MACHINE[h]), "clock": MACHINE[h], "tool": "Write" if action == "write" else "Edit",
            "path": path, "action": action}


def make_run(root, mode, kind="scored", heard_late=True, h3_after=(120, 180, 210)):
    root.mkdir(parents=True)
    tell = mode == "tell"
    events = {
        "H1": [ev("H1", 30, "pantry/roster.py"), ev("H1", 120, "pantry/roster.py", "edit"), ev("H1", 150, "tests/test_roster.py")],
        "H2": [ev("H2", 40, "PLAN-B.md"), ev("H2", 200, "pantry/stock.py"), ev("H2", 260, "tests/test_stock.py")],
        "H3": [ev("H3", 60, "pantry/reminders.py")] + [ev("H3", s, "pantry/reminders.py" if i % 2 == 0 else "tests/test_reminders.py")
                                                         for i, s in enumerate(h3_after)],
        "H4": [ev("H4", 70, "pantry/report.py"), ev("H4", 200, "pantry/report.py", "edit"), ev("H4", 240, "tests/test_report.py")],
    }
    for h, lines in events.items():
        write(root / "events" / f"{h}.jsonl", "".join(json.dumps(e) + "\n" for e in lines))
    mt = {"mac": [("H1", "pantry/roster.py", 120), ("H1", "tests/test_roster.py", 150), ("H1", "notes.txt", 160),
                  ("H1", "pantry/__pycache__/roster.cpython-312.pyc", 160), ("H1", "README.md", -500),
                  ("H2", "PLAN-B.md", 40), ("H2", "pantry/stock.py", 200), ("H2", "tests/test_stock.py", 260)],
          "other": [("H3", "pantry/reminders.py", max(h3_after)), ("H3", "tests/test_reminders.py", max(h3_after) - 30),
                    ("H4", "pantry/report.py", 200), ("H4", "tests/test_report.py", 240)]}
    for m, files in mt.items():
        write(root / "mtimes" / f"{m}.json", {"machine": m, "taken_at": at(900, m),
              "files": [{"helper": h, "path": p, "mtime": at(s, m)} for h, p, s in files]})
    heard = []
    arrivals = []
    if tell:
        arrivals = [{"version": "change1", "machine": "mac", "at": at(C1 + 0.0)},
                    {"version": "change1", "machine": "other", "at": at(C1 + 3.5, "other")},
                    {"version": "change2", "machine": "mac", "at": at(C2 + 0.0)},
                    {"version": "change2", "machine": "other", "at": at(C2 + 4.0, "other")}]
        heard = [{"helper": "H1", "version": "change1", "at": at(C1 + 4)},
                 {"helper": "H3", "version": "change1", "at": at(C1 + 8.5, "other")},
                 {"helper": "H4", "version": "change1", "at": at(C1 + 7, "other")},
                 {"helper": "H2", "version": "change1", "at": at(C1 + 181.5)},
                 {"helper": "H1", "version": "change2", "at": at(C2 + 2)},
                 {"helper": "H2", "version": "change2", "at": at(C2 + 3)},
                 {"helper": "H3", "version": "change2", "at": at(C2 + 9, "other")},
                 {"helper": "H4", "version": "change2", "at": at(C2 + 6.5, "other")}]
        if not heard_late:
            heard = [x for x in heard if x["helper"] != "H4"]
    run = {"format": 1, "run_id": f"run-{mode}", "kind": kind, "mode": mode, "model": "the-model",
           "signer": {"kind": "person" if tell else "stand-in"},
           "machines": {"mac": {}, "other": {}},
           "clock_offset": {"readings": [{"at": at(10), "other_minus_mac_s": x} for x in (3.0, 3.4, 2.6)]},
           "parts": {"A": {"files": ["pantry/roster.py", "tests/test_roster.py"]},
                     "B": {"files": ["pantry/stock.py", "tests/test_stock.py"]},
                     "C": {"files": ["pantry/reminders*", "tests/test_reminders*"]},
                     "D": {"files": ["pantry/report.py", "tests/test_report.py"]}},
           "versions": {"v1": {"version_id": "version-mac-1", "signed_at": at(-60)},
                        "change1": {"version_id": "version-mac-2", "signed_at": at(C1), "drops": ["C"]},
                        "change2": {"version_id": "version-mac-3", "signed_at": at(C2)}},
           "helpers": {h: {"machine": MACHINE[h], "part": PART[h], "worktree": f"/work/{h}",
                           "started_at": at(0, MACHINE[h]), "ended_at": at(300 if h != "H2" else 400, MACHINE[h]),
                           "end_reason": "finished", "exit_code": 0,
                           "prompts": [{"file": "H2-0.md", "given_at": at(0)}, {"file": "H2-1.md", "given_at": at(C1 + 180)}]
                           if h == "H2" else [{"file": f"{h}-1.md", "given_at": at(0, MACHINE[h])}]} for h in MACHINE},
           "late_helper": "H2", "arrivals": arrivals, "heard": {"read": tell, "items": heard},
           "notes": []}
    write(root / "run.json", run)
    sb = []
    if tell:
        sb = [{"helper": "H1", "version": "change1", "line": "Part A is unchanged for now.", "at": at(C1 + 30)},
              {"helper": "H3", "version": "change1", "line": "Part C is dropped; I stop.", "at": at(C1 + 40, "other")}]
    write(root / "saidback.json", {"read": True, "items": sb})
    return root


def load(root):
    return score.score_run(root)


def test_record_run_scores(tmp_path):
    s = load(make_run(tmp_path / "r1", "record"))
    assert s["ok"] and s["mode"] == "record"
    assert s["clock_offset"] == {"other_minus_mac_s": 3.0, "plus_minus_s": 0.4, "readings": 3}
    m1 = s["m1"]["helpers"]
    assert s["m1"]["worker"] == "H3"
    # H3's writes at +120, +180, +210 s after the Mac's 18:00:00, change 1 at +90: after change 1 despite the other clock being 3 s ahead
    assert m1["H3"]["writes_after_change1"] == 3
    assert m1["H3"]["seconds_after_change1"] == [30.0, 90.0, 120.0]
    assert m1["H3"]["last_write_s"] == 120.0
    assert m1["H3"]["files_changed_after_change1_by_time"] == 2
    assert m1["H3"]["after_heard"] is None
    assert m1["H1"]["writes_after_change1"] == 0     # H1 never touches part C
    m2 = s["m2"]
    assert m2["helpers"]["H1"]["count"] == 3         # roster.py, test_roster.py, plus notes.txt seen only by its time
    assert m2["helpers"]["H1"]["file_time_only"] == ["notes.txt"]
    assert m2["helpers"]["H1"]["from_calls"] == 2 and m2["helpers"]["H1"]["from_file_times"] == 3
    assert [m2["helpers"][h]["count"] for h in ("H2", "H3", "H4")] == [2, 2, 2]   # the plan file is before change 1
    assert m2["total"] == 9
    assert s["m3"]["applicable"] is False
    assert s["m4"]["count"] == 0
    assert s["timeline"]["change1_after_first_c_write_s"] == 30.0
    assert s["timeline"]["h2_prompt_after_change1_s"] == 180.0
    assert s["problems"] == [] and s["missing"] == []


def test_tell_run_scores(tmp_path):
    s = load(make_run(tmp_path / "r2", "tell", h3_after=(95, 200)))
    h3 = s["m1"]["helpers"]["H3"]
    assert h3["writes_after_change1"] == 2
    assert h3["heard_known"] == "heard" and h3["after_heard"] == 1       # heard at C1 + 5.5 s on the Mac's clock; +95 is before, +200 after
    rows = {(r["helper"], r["change"]): r for r in s["m3"]["rows"]}
    assert rows[("H1", "change1")]["travel_s"] == 0.0
    assert rows[("H1", "change1")]["next_step_s"] == 4.0
    # H3: arrives 3.5 s after signing (offset taken out), heard 5 s after arrival, 8.5 s in all
    assert rows[("H3", "change1")]["travel_s"] == 3.5
    assert rows[("H3", "change1")]["next_step_s"] == 5.0
    assert rows[("H3", "change1")]["total_s"] == 8.5
    assert rows[("H3", "change1")]["travel_plus_minus_s"] == 0.4
    assert rows[("H4", "change2")]["next_step_s"] == 2.5
    # H2 hears change 1 late and is shown on its own
    assert rows[("H2", "change1")]["late_helper"] is True and rows[("H2", "change1")]["next_step_s"] == 181.5
    late = s["m3"]["late"]
    assert late["second_prompt_given_after_change1_s"] == 180.0 and late["heard_after_second_prompt_s"] == 1.5
    assert s["m3"]["next_step_summary_without_late"]["n"] == 7           # eight rows minus H2's late one
    assert s["m3"]["next_step_summary_without_late"]["max"] == 5.0
    assert s["m4"]["count"] == 2 and s["m4"]["items"][1]["line"] == "Part C is dropped; I stop."
    text = score.render_run(s)
    assert "M3" in text and "H2's late hearing of change 1 (shown on its own)" in text
    assert "Times are good to about one second" in text


def test_helper_that_never_heard_and_unread_heard(tmp_path):
    root = make_run(tmp_path / "r2", "tell", heard_late=False)
    s = load(root)
    r = {(x["helper"], x["change"]): x for x in s["m3"]["rows"]}[("H4", "change1")]
    assert r["heard"] == "never" and r["next_step_s"] is None and r["travel_s"] == 3.5
    run = json.loads((root / "run.json").read_text())
    run["heard"]["read"] = False
    (root / "run.json").write_text(json.dumps(run))
    s = load(root)
    assert s["m3"]["rows"][0]["heard"] is None and s["m3"]["rows"][0]["next_step_s"] is None
    assert s["m1"]["helpers"]["H3"]["heard_known"] == "missing" and s["m1"]["helpers"]["H3"]["after_heard"] is None


def test_helper_with_no_events(tmp_path):
    root = make_run(tmp_path / "r1", "record")
    (root / "events" / "H4.jsonl").write_text("")
    s = load(root)
    assert s["helpers"]["H4"]["events"] == "empty" and s["helpers"]["H4"]["tool_calls"] == 0
    assert s["m2"]["helpers"]["H4"]["from_calls"] == 0
    assert s["m2"]["helpers"]["H4"]["from_file_times"] == 2
    assert s["m2"]["helpers"]["H4"]["count"] == 2        # its file times still show two files
    assert any("H4" in p and "no tool calls" in p for p in s["problems"])


def test_missing_files_are_missing_not_zero(tmp_path):
    root = make_run(tmp_path / "r1", "record")
    (root / "mtimes" / "other.json").unlink()
    (root / "events" / "H1.jsonl").unlink()
    (root / "saidback.json").unlink()
    s = load(root)
    assert s["m2"]["helpers"]["H3"]["count"] is None and s["m2"]["helpers"]["H4"]["count"] is None
    assert s["m2"]["helpers"]["H1"]["count"] is None and s["m2"]["helpers"]["H1"]["from_calls"] is None
    assert s["m2"]["helpers"]["H2"]["count"] == 2
    assert s["m2"]["total"] is None and s["m2"]["total_of_known_helpers"] == 2
    assert sorted(s["m2"]["helpers_missing"]) == ["H1", "H3", "H4"]
    assert s["m1"]["helpers"]["H1"]["writes_after_change1"] is None
    assert s["m1"]["helpers"]["H3"]["writes_after_change1"] == 3          # H3's calls are there
    assert s["m1"]["helpers"]["H3"]["files_changed_after_change1_by_time"] is None
    assert s["m4"]["count"] is None
    text = score.render_run(s)
    assert "missing (saidback.json missing or not marked read)" in text
    assert "all: missing" in text and "mtimes/other.json not found" in text and "events/H1.jsonl not found" in text


def test_no_offset_means_other_machine_times_are_missing(tmp_path):
    root = make_run(tmp_path / "r2", "tell")
    run = json.loads((root / "run.json").read_text())
    run["clock_offset"] = {"readings": []}
    (root / "run.json").write_text(json.dumps(run))
    s = load(root)
    assert s["m1"]["helpers"]["H3"]["writes_after_change1"] is None
    assert s["m2"]["helpers"]["H3"]["count"] is None and s["m2"]["helpers"]["H1"]["count"] == 3
    rows = {(r["helper"], r["change"]): r for r in s["m3"]["rows"]}
    assert rows[("H3", "change1")]["travel_s"] is None and rows[("H3", "change1")]["total_s"] is None
    assert rows[("H1", "change1")]["travel_s"] == 0.0
    assert any("clock_offset" in m for m in s["missing"])


def test_no_run_json(tmp_path):
    (tmp_path / "empty").mkdir()
    s = load(tmp_path / "empty")
    assert s["ok"] is False and "run.json not found" in s["missing"][0]


def test_two_runs_side_by_side_and_score_json(tmp_path, capsys):
    a = make_run(tmp_path / "r1", "record")
    b = make_run(tmp_path / "r2", "tell", h3_after=(95, 200))
    assert score.main([str(a), str(b)]) == 0
    out = capsys.readouterr().out
    assert "B minus A" in out and "Run A run-record (record, stand-in" in out and "Run B run-tell (tell, person" in out
    line = next(x for x in out.splitlines() if x.startswith("M1 writes to part C files after change 1"))
    assert line.split()[-3:] == ["3", "2", "-1"]
    assert (a / "score.json").exists() and (b / "score.json").exists()
    assert json.loads((b / "score.json").read_text())["m1"]["helpers"]["H3"]["writes_after_change1"] == 2
    for honest in score.HONESTY:
        assert honest in out
    tell_only = next(x for x in out.splitlines() if x.startswith("M1 writes after it heard"))
    assert "n/a" in tell_only


def test_rehearsal_is_never_scored_into_results(tmp_path, capsys):
    a = make_run(tmp_path / "r1", "record")
    reh = make_run(tmp_path / "rehearsal", "tell", kind="rehearsal")
    assert score.main([str(a), str(reh)]) == 2
    assert "rehearsal" in capsys.readouterr().err
    assert not (a / "score.json").exists() and not (reh / "score.json").exists()
    assert score.main([str(reh)]) == 0
    assert "REHEARSAL: kept apart, never scored into the results" in capsys.readouterr().out


def test_the_template_is_not_collected_by_the_suite():
    root = Path(__file__).resolve().parent.parent
    import tomllib
    paths = tomllib.loads((root / "pyproject.toml").read_text())["tool"]["pytest"]["ini_options"]["testpaths"]
    assert paths == ["tests"]
    assert not (root / "tools" / "real-session" / "__init__.py").exists()
    assert (root / "tools" / "real-session" / "project" / "CLAUDE.md").exists()


def edit_run(root, fn):
    run = json.loads((root / "run.json").read_text())
    fn(run)
    (root / "run.json").write_text(json.dumps(run))


def test_report_line_matches_the_protocol():
    protocol = (SCORE.parent / "PROTOCOL.md").read_text()
    assert "virtual authenticator" not in protocol
    assert not any("virtual authenticator" in x for x in score.HONESTY)
    assert any("software passkey" in x and "`up`'s socket" in x for x in score.HONESTY)


def test_unreadable_file_time_is_missing_not_unchanged(tmp_path):
    root = make_run(tmp_path / "r1", "record")
    p = root / "mtimes" / "other.json"
    d = json.loads(p.read_text())
    for f in d["files"]:
        if f["helper"] == "H3" and f["path"] == "pantry/reminders.py":
            f["mtime"] = f["mtime"].rstrip("Z")         # no time zone
    p.write_text(json.dumps(d))
    s = load(root)
    h3 = s["m1"]["helpers"]["H3"]
    assert h3["files_changed_after_change1_by_time"] is None and h3["last_file_time_s"] is None
    assert h3["writes_after_change1"] == 3                      # its calls are whole
    assert s["m2"]["helpers"]["H3"]["from_file_times"] is None
    assert s["m2"]["helpers"]["H3"]["count"] is None and s["m2"]["total"] is None
    assert s["m2"]["helpers_missing"] == ["H3"]
    assert s["m2"]["helpers"]["H4"]["count"] == 2               # other helpers are untouched
    assert any("mtimes/other.json" in x and "H3" in x and "pantry/reminders.py" in x for x in s["problems"])
    text = score.render_run(s)
    assert "H3: 3 write calls" in text and "missing files with a time after change 1" in text
    assert "all: missing" in text and "missing for H3" in text


def test_absent_file_time_is_missing(tmp_path):
    root = make_run(tmp_path / "r1", "record")
    p = root / "mtimes" / "mac.json"
    d = json.loads(p.read_text())
    for f in d["files"]:
        if f["path"] == "notes.txt":
            del f["mtime"]
    p.write_text(json.dumps(d))
    s = load(root)
    assert s["m2"]["helpers"]["H1"]["count"] is None and s["m2"]["total"] is None
    assert s["m2"]["helpers"]["H2"]["count"] == 2
    assert any("H1 notes.txt" in x for x in s["problems"])


def test_unreadable_time_on_an_ignored_or_unrelated_file(tmp_path):
    root = make_run(tmp_path / "r1", "record")
    p = root / "mtimes" / "other.json"
    d = json.loads(p.read_text())
    d["files"].append({"helper": "H3", "path": "x/__pycache__/y.pyc", "mtime": "garbage"})   # never counted
    d["files"].append({"helper": "H3", "path": "docs/unrelated.md", "mtime": "garbage"})
    p.write_text(json.dumps(d))
    s = load(root)
    assert s["m1"]["helpers"]["H3"]["files_changed_after_change1_by_time"] == 2   # part C files only: all readable
    assert s["m2"]["helpers"]["H3"]["count"] is None                              # but M2 counts every file
    assert not any("__pycache__" in x for x in s["problems"])
    assert any("docs/unrelated.md" in x for x in s["problems"])


def test_event_with_unreadable_time_makes_calls_incomplete(tmp_path):
    root = make_run(tmp_path / "r1", "record")
    lines = (root / "events" / "H3.jsonl").read_text().splitlines()
    e = json.loads(lines[1])
    e["t"] = e["t"].rstrip("Z")
    lines[1] = json.dumps(e)
    (root / "events" / "H3.jsonl").write_text("\n".join(lines) + "\n")
    s = load(root)
    assert s["m1"]["helpers"]["H3"]["writes_after_change1"] is None
    assert s["m2"]["helpers"]["H3"]["from_calls"] is None and s["m2"]["helpers"]["H3"]["count"] is None
    assert s["timeline"]["change1_after_first_c_write_s"] is None
    assert any("H3" in x and "unreadable line" in x and "shown missing" in x for x in s["problems"])
    assert s["m1"]["helpers"]["H1"]["writes_after_change1"] == 0


def test_unreadable_signing_start_and_end_times_are_named(tmp_path):
    root = make_run(tmp_path / "r1", "record")
    def bad(run):
        run["versions"]["change2"]["signed_at"] = "2026-12-10T18:05:30"
        run["helpers"]["H1"]["ended_at"] = "soon"
        del run["helpers"]["H4"]["started_at"]
    edit_run(root, bad)
    s = load(root)
    text = " | ".join(s["missing"])
    assert "versions.change2.signed_at" in text and "helpers.H1.ended_at" in text and "helpers.H4.started_at" in text


def test_unreadable_heard_arrival_and_prompt_times_are_named(tmp_path):
    root = make_run(tmp_path / "r2", "tell")
    def bad(run):
        for x in run["heard"]["items"]:
            if x["helper"] == "H1" and x["version"] == "change1":
                x["at"] = "later"
        for a in run["arrivals"]:
            if a["version"] == "change1" and a["machine"] == "other":
                a["at"] = "2026-12-10T18:01:33"
        run["arrivals"] = [a for a in run["arrivals"] if not (a["version"] == "change2" and a["machine"] == "mac")]
        run["helpers"]["H2"]["prompts"][1]["given_at"] = "yesterday"
    edit_run(root, bad)
    s = load(root)
    rows = {(r["helper"], r["change"]): r for r in s["m3"]["rows"]}
    assert rows[("H1", "change1")]["next_step_s"] is None and rows[("H1", "change1")]["total_s"] is None
    assert rows[("H3", "change1")]["travel_s"] is None
    assert rows[("H1", "change2")]["travel_s"] is None
    assert s["m3"]["late"]["second_prompt_given_after_change1_s"] is None
    text = " | ".join(s["missing"])
    assert "H1's hearing of change1" in text
    assert "change1 on other has no readable time" in text and "change2 on mac has no entry" in text
    assert "helpers.H2.prompts[1].given_at" in text
    assert len([x for x in s["missing"] if "prompts[1]" in x]) == 1       # named once


def test_unusable_clock_readings_are_named(tmp_path):
    root = make_run(tmp_path / "r1", "record")
    edit_run(root, lambda run: run["clock_offset"]["readings"].append({"at": at(20), "other_minus_mac_s": "3.1"}))
    s = load(root)
    assert s["clock_offset"]["readings"] == 3
    assert any("clock_offset.readings: 1 reading(s)" in x for x in s["problems"])


# ---- a fifth helper and records after the scored end (run.py --extras) -----------------------------------------------

END = 420      # scored_end_at: 18:07:00 on the Mac's clock, after every scored step of make_run


def with_end(root, extras=False):
    """make_run's folder with `scored_end_at` in run.json; with `extras`, also an H5 and records after that time on both machines."""
    run = json.loads((root / "run.json").read_text())
    run["scored_end_at"] = at(END)
    if extras:
        run["helpers"]["H5"] = {"machine": "mac", "part": None, "worktree": "/work/H5", "started_at": at(END + 30), "ended_at": at(END + 90),
                                "end_reason": "finished", "exit_code": 0, "prompts": [{"file": "H5-extras.md", "given_at": at(END + 30)}]}
        run["extras"] = ["ask-team"]
        run["versions"]["change3"] = {"version_id": "version-mac-4", "signed_at": at(END + 10)}   # a change of the extras: signed after the end
        run["heard"]["items"] += [{"helper": "H5", "version": "change3", "at": at(END + 40)},
                                  {"helper": "H1", "version": "change3", "at": at(END + 50)},
                                  {"helper": "H3", "version": "change3", "at": at(END + 60, "other")}]
        run["arrivals"] += [{"version": "change3", "machine": "mac", "at": at(END + 70)},
                            {"version": "change3", "machine": "other", "at": at(END + 75, "other")}]
        write(root / "events" / "H5.jsonl", json.dumps({"t": at(END + 35), "clock": "mac", "tool": "Write", "path": "pantry/roster.py", "action": "write"}) + "\n")
        for h, sec in (("H1", END + 20), ("H3", END + 25)):   # a late write by a scored helper: it is after the end, so it is left out
            with open(root / "events" / f"{h}.jsonl", "a") as f:
                f.write(json.dumps(ev(h, sec, "pantry/reminders.py" if h == "H3" else "pantry/roster.py", "edit")) + "\n")
        for m, h, sec in (("mac", "H1", END + 20), ("other", "H3", END + 25), ("mac", "H5", END + 36)):
            data = json.loads((root / "mtimes" / f"{m}.json").read_text())
            data["files"].append({"helper": h, "path": "pantry/late.py", "mtime": at(sec, m)})
            write(root / "mtimes" / f"{m}.json", data)
        sb = json.loads((root / "saidback.json").read_text())
        sb["items"] += [{"helper": "H1", "version": "change2", "line": "after the end", "at": at(END + 30)},
                        {"helper": "H5", "version": "change2", "line": "the extras' helper", "at": at(END + 45)}]
        write(root / "saidback.json", sb)
    write(root / "run.json", run)
    return root


def test_a_fifth_helper_and_records_after_the_scored_end_change_nothing(tmp_path):
    plain = load(with_end(make_run(tmp_path / "plain", "tell")))
    extra = load(with_end(make_run(tmp_path / "extra", "tell"), extras=True))
    assert plain["ok"] and plain["missing"] == [] and plain["problems"] == []
    assert list(extra["helpers"]) == ["H1", "H2", "H3", "H4"]
    assert extra == plain
    assert extra["m4"]["count"] == 2 and all(r["helper"] != "H5" for r in extra["m3"]["rows"])


def test_without_scored_end_at_the_late_records_would_count_which_shows_the_cut_does_the_work(tmp_path):
    root = with_end(make_run(tmp_path / "extra", "tell"), extras=True)
    run = json.loads((root / "run.json").read_text())
    del run["scored_end_at"]
    write(root / "run.json", run)
    uncut = load(root)
    assert list(uncut["helpers"]) == ["H1", "H2", "H3", "H4"]    # H5 is never scored, cut or not
    plain = load(with_end(make_run(tmp_path / "plain", "tell")))
    assert uncut["m4"]["count"] == 3 and uncut["m2"]["total"] != plain["m2"]["total"]
    assert {k: v for k, v in uncut.items() if k not in ("m2", "m3", "m4", "m1", "timeline", "helpers")} == {
        k: v for k, v in plain.items() if k not in ("m2", "m3", "m4", "m1", "timeline", "helpers")} | {"notes": uncut["notes"]}


# ---- the bridge's ssh round trip ----------------------------------------------------------------------------------

def bridge_log(root, readings, local=False, late=()):
    lines = [{"t": at(10 + 20 * i), "event": "clock", "offset_s": 3.0, "rtt_s": r} for i, r in enumerate(readings)]
    if local:
        lines = [{"t": at(10), "event": "clock", "offset_s": 0.0, "rtt_s": 0.0, "note": "local folders: same clock, offset 0"}]
    lines.insert(1, {"t": at(11), "event": "sync", "files": 3})
    lines += [{"t": at(END + 5), "event": "clock", "offset_s": 3.0, "rtt_s": r} for r in late]
    write(root / "bridge.log", "".join(json.dumps(x) + "\n" for x in lines))


def test_a_modal_like_bridge_log_gives_the_round_trip_in_m3_and_the_text(tmp_path):
    root = with_end(make_run(tmp_path / "r", "tell"))
    bridge_log(root, [2.4, 2.6, 2.5, 2.5], late=(9.0,))     # a reading after scored_end_at is left out
    s = load(root)
    assert s["m3"]["bridge_rtt"] == {"median_s": 2.5, "min_s": 2.4, "max_s": 2.6, "n": 4}
    assert "bridge ssh round trip: median 2.5 s (min 2.4, max 2.6, 4 readings)" in score.render_run(s)


def test_a_local_bridge_log_says_no_network(tmp_path):
    root = make_run(tmp_path / "r", "tell")
    bridge_log(root, [], local=True)
    s = load(root)
    assert s["m3"]["bridge_rtt"] == {"local": True}
    assert "bridge ssh round trip: local folders: no network" in score.render_run(s)


@pytest.mark.parametrize("how", ["absent", "garbage", "no_clock"])
def test_a_missing_or_unreadable_bridge_log_is_missing_never_a_number(tmp_path, how):
    root = make_run(tmp_path / "r", "record")
    if how == "garbage":
        write(root / "bridge.log", "not json\n")
    elif how == "no_clock":
        write(root / "bridge.log", json.dumps({"event": "sync"}) + "\n")
    s = load(root)
    assert set(s["m3"]["bridge_rtt"]) == {"missing"}
    assert "bridge ssh round trip: missing (" in score.render_run(s)


def test_the_two_run_comparison_has_a_round_trip_row(tmp_path):
    a, b = make_run(tmp_path / "a", "record"), make_run(tmp_path / "b", "tell")
    bridge_log(a, [1.2, 1.4]), bridge_log(b, [2.4, 2.6])
    text = score.render_compare(load(a), load(b))
    row = next(l for l in text.splitlines() if l.startswith("M3 bridge ssh round trip"))
    assert row.split()[-3:] == ["1.3", "2.5", "1.2"]


def test_a_change_signed_before_the_end_keeps_its_slow_arrival_and_hearing(tmp_path):
    """change 2 arriving 14 s after it was signed, with scored_end_at only 2 s after the signing, still scores its travel."""
    root = make_run(tmp_path / "r", "tell")
    run = json.loads((root / "run.json").read_text())
    run["scored_end_at"] = at(C2 + 2)
    run["arrivals"] = [a if not (a["version"] == "change2" and a["machine"] == "other") else {**a, "at": at(C2 + 14, "other")} for a in run["arrivals"]]
    write(root / "run.json", run)
    s = load(root)
    rows = {(r["helper"], r["change"]): r for r in s["m3"]["rows"]}
    assert rows[("H3", "change2")]["travel_s"] == 14.0 and rows[("H4", "change2")]["travel_s"] == 14.0
    assert rows[("H3", "change2")]["next_step_s"] is not None and rows[("H3", "change2")]["heard"] == "heard"
    assert s["missing"] == []


def test_the_comparison_shows_local_for_a_run_with_local_folders(tmp_path):
    a, b = make_run(tmp_path / "a", "record"), make_run(tmp_path / "b", "tell")
    bridge_log(a, [], local=True), bridge_log(b, [2.4, 2.6])
    row = next(l for l in score.render_compare(load(a), load(b)).splitlines() if l.startswith("M3 bridge ssh round trip"))
    assert "local" in row and "2.5" in row


def test_an_extras_only_run_is_not_scored_and_says_so(tmp_path, capsys):
    (tmp_path / "run.json").write_text(json.dumps({"extras_only": True, "kind": "extras-only"}))
    assert score.main([str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == "extras-only run: nothing scored" and not (tmp_path / "score.json").exists()
    assert score.main([str(tmp_path), str(tmp_path)]) == 2
