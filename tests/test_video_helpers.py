"""The demo video's helpers (docs/video.md, "The helpers" and "Team notes and new rules"): batches and folders, the
argument list, the checks and drops, the time box and the cap, and a team note becoming a rule. Every call goes to the
stand-in `tests/video_standin.py`; no real `claude` is started."""

import json
import os
import re
import shlex
import shutil
import sys
import time
import tomllib
from pathlib import Path

import pytest

from gatekeeper import cli
from gatekeeper.video import check, helpers, rules, sheets
from test_video_check import clips, no_real_claude, team  # noqa: F401  (fixtures; the last one is autouse)

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                reason="ffmpeg and ffprobe are not installed here, so the video check has nothing to run")

STANDIN = Path(__file__).resolve().parent / "video_standin.py"
CLAUDE = shlex.join([sys.executable, str(STANDIN)])


@pytest.fixture
def standin(tmp_path, monkeypatch):
    """Sets the stand-in's script and log; returns `(set_script, read_log)`."""
    log = tmp_path / "standin.log"
    monkeypatch.setenv("VIDEO_STANDIN_LOG", str(log))
    monkeypatch.delenv("VIDEO_STANDIN_SIGNED_IN", raising=False)

    def set_script(script):
        path = tmp_path / "standin-script.json"
        path.write_text(json.dumps(script), encoding="utf-8")
        monkeypatch.setenv("VIDEO_STANDIN_SCRIPT", str(path))

    def read_log():
        return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []

    return set_script, read_log


def _run(team, clip, **kw):
    project, copy = team
    kw.setdefault("limit_seconds", 100)
    kw.setdefault("claude", CLAUDE)
    return check.run_check(copy, project, file=clip, **kw)


def _asked(project, with_words):
    data = rules.load(rules.rules_path(project))
    return [r for r in data["rules"] if r["on"] and r["check"] in helpers.JUDGED and (with_words or r["check"] != "transcript")]


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


WORDS = "We built this for teams who ship on a deadline and never get to sleep through a build night.\n"


@pytest.fixture
def words(tmp_path):
    f = tmp_path / "words.txt"
    f.write_text(WORDS, encoding="utf-8")
    return f


# ---- the sheets ---------------------------------------------------------------------------------------

def test_sheets_are_made_every_ten_seconds(tmp_path):
    assert sheets.windows(3.067) == [(0, 4)]
    assert sheets.windows(10.0) == [(0, 10)]
    assert sheets.windows(25.5) == [(0, 10), (10, 20), (20, 26)]
    assert sheets.sheet_name(10, 20) == "sheet-0010-0020.jpg"
    label = sheets.label_picture(0)
    assert label.startswith(b"P5\n1920 488\n255\n") and b"\xff" in label
    assert sheets.label_picture(0, 0).count(b"\xff") == 0


def test_a_sheet_is_a_jpeg_five_across_with_the_times_written(tmp_path):
    clip = tmp_path / "long.mp4"
    import subprocess
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x180:r=10:d=12",
                    "-pix_fmt", "yuv420p", str(clip)], check=True, timeout=120)
    names = sheets.make_sheets(clip, tmp_path / "sheets", 12.0)
    assert names == ["sheet-0000-0010.jpg", "sheet-0010-0012.jpg"]
    for n in names:
        data = (tmp_path / "sheets" / n).read_bytes()
        assert data[:2] == b"\xff\xd8"
    assert not list((tmp_path / "sheets").glob(".label-*"))
    from gatekeeper.video import media
    big = media.probe(tmp_path / "sheets" / names[0])
    assert (big["width"], big["height"]) == (1920, 488)


@pytest.mark.parametrize("length, names", [
    (20.37, ["sheet-0000-0010.jpg", "sheet-0010-0020.jpg", "sheet-0020-0021.jpg"]),
    (10.0, ["sheet-0000-0010.jpg"]),
    (0.5, ["sheet-0000-0001.jpg"]),
])
def test_the_tail_of_a_video_never_fails_a_sheet(tmp_path, length, names):
    import subprocess
    from gatekeeper.video import media
    clip = tmp_path / "tail.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc=s=320x180:r=30:d={length}", "-pix_fmt", "yuv420p", str(clip)], check=True, timeout=120)
    seconds = media.probe(clip)["seconds"]
    assert all(a < seconds and b > a for a, b in sheets.windows(seconds))
    assert sheets.windows(seconds)[-1][1] >= seconds
    got = sheets.make_sheets(clip, tmp_path / "sheets", seconds)
    assert got == names
    # the every-second frames and a cut after the last picture: nothing raises, the rest stand
    frames = media.sample_frames(clip, tmp_path / "frames", seconds, [seconds - 0.001])
    assert min(frames) == 0.0 and all(t < seconds for t in frames)
    assert int(seconds) in frames or seconds == int(seconds)


def test_a_slice_that_gives_no_picture_is_skipped_not_an_error(tmp_path):
    clip = tmp_path / "short.mp4"
    import subprocess
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=2",
                    "-pix_fmt", "yuv420p", str(clip)], check=True, timeout=120)
    assert sheets.make_sheet(clip, tmp_path / "sheets", 30, 31) is None
    assert sheets.make_sheets(clip, tmp_path / "sheets", 12.0) == ["sheet-0000-0010.jpg"]
    assert sheets.windows(0) == [] and sheets.windows(10.0001)[-1] == (10, 11)


# ---- the calls ------------------------------------------------------------------------------------

def test_batches_folders_and_what_a_helper_may_see(team, clips, words, standin):
    project, copy = team
    set_script, read_log = standin
    set_script({})
    report = _run(team, clips / "clean.mp4", transcript=words)
    asked = _asked(project, True)
    calls = sorted(read_log(), key=lambda c: int(c["batch"]))     # the batches run side by side and reach the log in finishing order
    assert len(asked) == 16 and [len(re.findall(r"^- R\d+ \(", c["prompt"], flags=re.M)) for c in calls] == [6, 6, 4]
    folder = check.checks_dir(copy) / report["id"]
    seen = []
    for n, c in enumerate(calls, 1):
        assert Path(c["cwd"]).resolve() == (folder / "helpers" / c["batch"]).resolve() and c["batch"] == str(n)
        files = set(c["files"])
        assert all(f.startswith(("sheet-0000-", "t=")) or f == "transcript.txt" for f in files), files
        assert any(f.startswith("sheet-") for f in files) == any(x["check"] != "transcript" for x in asked[(n - 1) * 6:n * 6])
        assert ("transcript.txt" in files) == any(x["check"] != "frames" for x in asked[(n - 1) * 6:n * 6])
        for path in (str(copy), str(project), str(folder.parent)):
            assert path not in c["prompt"], path
    template = helpers.render("judge.md", batch=1, seconds=1, files="", rules="")
    for word in ("Relate", "All-Nighter", "Clipboard", "Jonathan", "Emma", "Matthew", "stand-in words"):
        assert word not in template
    ids = [r for c in calls for r in re.findall(r"^- (R\d+) \(", c["prompt"], flags=re.M)]
    assert ids == [r["id"] for r in asked]
    assert (folder / "helpers" / "1" / "transcript.txt").read_text() == WORDS
    assert list((folder / "sheets").glob("sheet-0000-*.jpg"))
    assert report["helpers"] == {"state": "done", "calls": 3, "cost": 0.0, "dropped": 0, "failed": 0}


def test_the_argument_list_has_read_and_glob_only(team, clips, words, standin):
    set_script, read_log = standin
    set_script({})
    _run(team, clips / "clean.mp4", transcript=words)
    for c in read_log():
        argv = c["argv"]
        assert argv[0] == "-p"
        assert argv[argv.index("--tools") + 1] == "Read,Glob"
        assert argv[argv.index("--allowedTools") + 1:] == ["Read", "Glob"]
        assert "--restricted" in argv and "--no-session-persistence" in argv
        assert argv[argv.index("--permission-mode") + 1] == "dontAsk" and argv[argv.index("--permission-prompts") + 1] == "none"
        assert not {"--bare", "--add-dir", "--dangerously-skip-permissions"} & set(argv)
        for tool in ("WebSearch", "WebFetch", "Bash", "Write", "Edit", "Grep"):
            assert tool not in " ".join(argv)
        assert not any("Job:" in a for a in argv)     # the prompt is on standard input, not in the arguments
        assert c["prompt"].startswith("Job: judge\nBatch: ")
        assert float(argv[argv.index("--max-budget-usd") + 1]) == 1.0     # the cap of 3 dollars shared by 3 calls
    unit = helpers.argv_for("claude --flag", 0.5, "sonnet")
    assert unit[:2] == ["claude", "--flag"] and unit[-3:] == ["--allowedTools", "Read", "Glob"]


def test_a_check_merges_helper_notes_with_code_notes_in_time_order(team, clips, standin):
    project, copy = team
    set_script, _ = standin
    set_script({})
    report = _run(team, clips / "silent.mp4")
    asked = _asked(project, False)
    helper = [n for n in report["notes"] if n["by"] == "helper"]
    assert sorted(n["rule"] for n in helper) == sorted(r["id"] for r in asked) and len(asked) == 10
    assert all(n["says"] == f"stand-in note for {n['rule']}" and n["at"] == 1.0 for n in helper)
    folder = check.checks_dir(copy) / report["id"]
    assert all((folder / "helpers" / "1" / n["frame"]).is_file() or (folder / "helpers" / "2" / n["frame"]).is_file()
               for n in helper)
    assert [n["rule"] for n in report["notes"] if n["by"] == "code"] == ["R8"]
    assert report["notes"] == sorted(report["notes"], key=lambda n: (n["at"], n["rule"]))
    assert report["notes"][0]["by"] == "code"        # the code note is at 0.0
    assert set(report["skipped"]) == {"R20", "R22", *[r["id"] for r in _all(project, "transcript")]}
    assert json.loads((folder / "report.json").read_text()) == report


def _all(project, kind):
    return [r for r in rules.load(rules.rules_path(project))["rules"] if r["on"] and r["check"] == kind]


def test_each_invalid_note_is_dropped_and_counted(team, clips, standin):
    set_script, _ = standin
    kinds = ["rule", "at_beyond", "at_text", "no_at", "frame_missing", "frame_path", "says_empty", "says_long"]
    set_script({"judge": {"1": {"bad": kinds}}})
    report = _run(team, clips / "clean.mp4")
    assert report["dropped"] == 8 and report["helpers"]["dropped"] == 8
    assert len([n for n in report["notes"] if n["by"] == "helper"]) == 10      # only the valid ones, nothing repaired
    assert all("invalid" not in n["says"] for n in report["notes"])


def test_at_most_twenty_notes_a_call_are_kept(team, clips, standin):
    set_script, _ = standin
    set_script({"judge": {"1": {"extra": 25}}})
    report = _run(team, clips / "clean.mp4")
    first = [n for n in report["notes"] if n["by"] == "helper" and n["rule"] in {r["id"] for r in _asked(team[0], False)[:6]}]
    assert len(first) == 20 and report["dropped"] == 11


def test_a_helper_that_fails_or_gives_no_json_counts_as_failed(team, clips, standin):
    set_script, _ = standin
    set_script({"judge": {"default": {"fail": True}}})
    report = _run(team, clips / "clean.mp4")
    assert report["helpers"]["state"] == "failed" and report["helpers"]["failed"] == 2 and report["notes"] == []
    set_script({"judge": {"1": {"garbage": True}}})
    report = _run(team, clips / "clean.mp4")
    assert report["helpers"]["state"] == "done" and report["helpers"]["failed"] == 1
    assert len(report["notes"]) == 4      # the second call's notes only (4 rules)


def test_the_time_box_stops_a_hanging_call_by_its_process_id(team, clips, standin):
    set_script, read_log = standin
    set_script({"judge": {"2": {"sleep": 60}}})
    t0 = time.monotonic()
    report = _run(team, clips / "clean.mp4", minutes=0.05)
    assert time.monotonic() - t0 < 40
    assert report["helpers"]["state"] == "stopped by time box" and report["helpers"]["failed"] == 1
    pids = {c["batch"]: c["pid"] for c in read_log()}
    assert len(pids) == 2 and not any(_alive(p) for p in pids.values())
    assert sorted(n["rule"] for n in report["notes"] if n["by"] == "helper") == sorted(r["id"] for r in _asked(team[0], False)[:6])


def test_the_cap_stops_the_calls_still_running_by_their_process_id(team, clips, standin):
    set_script, read_log = standin
    set_script({"judge": {"1": {"cost": 5.0}, "2": {"sleep": 60}}})
    report = _run(team, clips / "clean.mp4", cap_usd=3.0)
    assert report["helpers"]["state"] == "usage cap"
    assert report["helpers"]["cost"] >= 5.0 and report["helpers"]["calls"] == 2
    assert not any(_alive(c["pid"]) for c in read_log())


def test_a_result_with_no_cost_counts_a_twentieth_of_the_cap(team, clips, standin):
    set_script, _ = standin
    set_script({"judge": {"default": {"no_cost": True}}})
    report = _run(team, clips / "clean.mp4", cap_usd=2.0)
    assert report["helpers"]["cost"] == 0.2 and report["helpers"]["state"] == "done"


def test_a_missing_or_logged_out_claude_refuses_before_anything_is_fetched(team, clips, standin, monkeypatch, tmp_path):
    project, copy = team
    with pytest.raises(helpers.HelperError, match="`claude` is not installed or does not run"):
        _run(team, clips / "clean.mp4", claude=str(tmp_path / "no-such-claude"))
    monkeypatch.setenv("VIDEO_STANDIN_SIGNED_IN", "0")
    with pytest.raises(helpers.HelperError, match="`claude` is not logged in"):
        _run(team, clips / "clean.mp4")
    assert check.latest(copy) is None
    assert not check.checks_dir(copy).exists()
    # with no helpers asked for, claude is not needed at all
    assert _run(team, clips / "clean.mp4", helpers=False, claude=str(tmp_path / "no-such-claude"))["helpers"] == {"state": "not run"}


def test_the_command_refuses_a_missing_claude_in_one_line(team, clips, tmp_path, capsys):
    project, copy = team
    argv = ["video", "check", str(copy), "--project", str(project), "--file", str(clips / "clean.mp4"), "--limit-seconds", "100",
            "--claude", str(tmp_path / "no-such-claude")]
    assert cli.main(argv) == 1
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and err.startswith("error: `claude` is not installed or does not run")
    assert "the crew" not in err


def test_the_command_runs_the_helpers_and_prints_their_notes(team, clips, standin, capsys):
    project, copy = team
    set_script, _ = standin
    set_script({})
    assert cli.main(["video", "check", str(copy), "--project", str(project), "--file", str(clips / "silent.mp4"),
                     "--limit-seconds", "100", "--claude", CLAUDE, "--minutes", "5", "--cap-usd", "2"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert any("stand-in note for R2" not in x and "stand-in note for" in x for x in out)
    assert "notes; helpers: done (2 calls, cost $0.00); dropped 0; check " in out[-1]


# ---- team notes -----------------------------------------------------------------------------------

def _note(team, *args, claude=CLAUDE):
    project, copy = team
    return cli.main(["video", "note", str(copy), "--project", str(project), "--claude", claude, *args])


def _keep(team, *args):
    project, copy = team
    return cli.main(["video", "keep", str(copy), "--project", str(project), *args])


def _notes(project):
    return tomllib.loads(helpers.notes_path(project).read_text(encoding="utf-8"))


def test_a_note_gets_a_proposal_and_keep_yes_makes_a_team_rule(team, standin, capsys):
    project, copy = team
    set_script, read_log = standin
    set_script({"keep": {"words": "Leave each label up long enough to read it", "why": "A label nobody can read is noise",
                         "check": "timing"}})
    assert _note(team, "--at", "0:41", "the label leaves before it can be read", "--person", "Emma") == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "added note N1 at 0:41"
    assert out[1] == "proposed rule (timing): Leave each label up long enough to read it"
    assert out[2] == "why: A label nobody can read is noise"
    [call] = read_log()
    assert call["job"] == "keep" and sorted(call["files"]) == ["note.txt", "rules.txt"]
    assert call["argv"][call["argv"].index("--tools") + 1] == "Read,Glob" and "--restricted" in call["argv"]
    assert str(project) not in call["prompt"] and str(copy) not in call["prompt"]
    note = _notes(project)["note"][0]
    assert note["id"] == "N1" and note["at"] == 41.0 and note["by"] == "Emma" and note["words"].startswith("the label leaves")
    assert note["proposed"] == {"keep": True, "words": "Leave each label up long enough to read it",
                                "why": "A label nobody can read is noise", "check": "timing"}
    assert _keep(team, "--note", "N1", "--yes") == 0
    assert capsys.readouterr().out.splitlines()[-1] == "added T1 from note N1"
    rule = rules.find(rules.load(rules.rules_path(project)), "T1")
    assert rule["words"] == "Leave each label up long enough to read it" and rule["check"] == "timing" and rule["on"] is True
    assert rule["source"] == "team note N1" and rule["scope"] == "any team"
    assert rule["quotes"] == [{"text": "the label leaves before it can be read", "said_by": "Emma", "at": "0:41"}]
    after = _notes(project)["note"][0]
    assert after["kept"] is True and after["rule"] == "T1"


def test_keep_no_marks_the_note_and_ids_are_never_reused(team, standin, capsys):
    project, _ = team
    set_script, _ = standin
    set_script({"keep": {"keep": False, "words": "", "why": ""}})
    assert _note(team, "--at", "1:02", "this one cut is too long") == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "added note N1 at 1:02" and out[1].startswith("the helper says this is a one-off fix, not a rule")
    assert _keep(team, "--note", "N1", "--no") == 0
    assert capsys.readouterr().out.splitlines()[-1] == "note N1 is not kept as a rule"
    assert _notes(project)["note"][0]["kept"] is False
    assert rules.load(rules.rules_path(project))["team_next"] == 1
    assert _keep(team, "--note", "N1", "--yes", "--words", "x") == 1
    assert "already answered" in capsys.readouterr().err
    # a dropped note's number is not handed out again
    data = helpers.load_notes(project)
    data["notes"] = []
    helpers.save_notes(project, data)
    assert _note(team, "--at", "0:05", "another") == 0
    assert capsys.readouterr().out.splitlines()[0] == "added note N2 at 0:05"


def test_keep_yes_makes_the_rules_file_when_there_is_none(team, standin, capsys):
    project, _ = team
    rules.rules_path(project).unlink()
    assert _note(team, "--at", "0:10", "the moon looks wrong", "--no-helper") == 0
    capsys.readouterr()
    assert _keep(team, "--note", "N1", "--yes", "--words", "The moon always looks kind") == 0
    assert capsys.readouterr().out.splitlines()[-1] == "added T1 from note N1"
    data = rules.load(rules.rules_path(project))
    assert rules.find(data, "T1")["words"] == "The moon always looks kind" and len(data["rules"]) > 30


def test_a_cap_under_a_cent_is_refused_and_a_zero_share_is_never_no_cap(team, standin, capsys, monkeypatch):
    project, copy = team
    for bad in ("0", "0.001", "-1", "x"):
        with pytest.raises(SystemExit):
            cli.main(["video", "check", str(copy), "--project", str(project), "--file", "x.mp4", "--cap-usd", bad])
        assert "cap" in capsys.readouterr().err or bad == "x"
    seen = []

    def spy(claude, budget, model=None):
        seen.append(budget)
        raise RuntimeError("stop here")
    monkeypatch.setattr(helpers, "argv_for", spy)
    note = {"id": "N1", "at": 1.0, "words": "w"}
    with pytest.raises(RuntimeError):
        helpers.propose(copy, project, note, claude=CLAUDE, cap_usd=0.001)
    assert seen == [0.0]


def test_a_note_with_no_proposal_can_be_kept_with_words(team, standin, capsys):
    project, _ = team
    assert _note(team, "--at", "0:10", "the moon looks wrong", "--no-helper") == 0
    assert capsys.readouterr().out.splitlines() == ["added note N1 at 0:10"]
    assert "proposed" not in _notes(project)["note"][0]
    assert _keep(team, "--note", "N1", "--yes") == 1
    assert "no proposed rule words: give them with --words" in capsys.readouterr().err
    assert _keep(team, "--note", "N1", "--yes", "--words", "The moon always looks kind") == 0
    rule = rules.find(rules.load(rules.rules_path(project)), "T1")
    assert rule["words"] == "The moon always looks kind" and rule["check"] == "frames" and rule["source"] == "team note N1"
    assert rule["why"] == "the team asked for it in note N1"
    assert _keep(team, "--note", "N9", "--no") == 1
    assert "there is no note N9" in capsys.readouterr().err


def test_a_proposal_that_breaks_a_limit_is_dropped_and_said(team, standin, capsys):
    project, _ = team
    set_script, _ = standin
    set_script({"keep": {"bad": True}})      # the stand-in proposes a program's own check, which is not a choice
    assert _note(team, "--at", "0:30", "too many words on screen") == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "added note N1 at 0:30" and out[1].startswith("no proposal: the helper gave no usable answer")
    assert "proposed" not in _notes(project)["note"][0]
    assert helpers.valid_proposal({"keep": True, "words": "w", "why": "y", "check": "code:cuts"}) is None
    assert helpers.valid_proposal({"keep": True, "words": "", "why": "y", "check": "eye"}) is None
    assert helpers.valid_proposal({"keep": "yes", "words": "w", "why": "y", "check": "eye"}) is None
    assert helpers.valid_proposal({"keep": True, "words": "w" * 301, "why": "y", "check": "eye"}) is None
    assert helpers.valid_proposal({"keep": False}) == {"keep": False, "words": "", "why": "", "check": ""}


def test_a_note_on_a_check_and_the_time_forms(team, clips, standin, capsys):
    project, copy = team
    set_script, _ = standin
    set_script({})
    report = _run(team, clips / "clean.mp4", helpers=False)
    capsys.readouterr()
    assert _note(team, "--at", "1:02:03", "late", "--check", report["id"], "--no-helper") == 0
    assert _notes(project)["note"][0]["check"] == report["id"] and _notes(project)["note"][0]["at"] == 3723.0
    assert _note(team, "--at", "7.5", "decimal", "--no-helper") == 0
    assert _notes(project)["note"][1]["at"] == 7.5
    assert _note(team, "--at", "soon", "x", "--no-helper") == 1
    assert "cannot read the time 'soon'" in capsys.readouterr().err
    assert _note(team, "--at", "0:01", "x", "--check", "nope", "--no-helper") == 1
    assert "there is no check nope" in capsys.readouterr().err


def test_a_note_with_a_missing_claude_is_refused_and_not_saved(team, tmp_path, capsys):
    project, _ = team
    assert _note(team, "--at", "0:30", "words", claude=str(tmp_path / "no-such-claude")) == 1
    assert "`claude` is not installed or does not run" in capsys.readouterr().err
    assert not helpers.notes_path(project).exists()


def test_with_the_switch_off_note_and_keep_refuse(team, monkeypatch, capsys):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    project, copy = team
    for argv in (["note", str(copy), "words", "--at", "0:01"], ["keep", str(copy), "--note", "N1", "--yes"]):
        assert cli.main(["video", *argv, "--project", str(project)]) == 1
        assert capsys.readouterr().err == "error: the demo video is switched off here (the switch video in src/gatekeeper/app/switches.json)\n"
    assert not helpers.notes_path(project).exists()
