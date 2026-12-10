"""The demo video's check (docs/video.md): the measuring core on tiny videos made with ffmpeg's own test sources."""

import functools
import http.server
import json
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from gatekeeper import cli
from gatekeeper.video import check, cmd, codechecks, media, rules

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                reason="ffmpeg and ffprobe are not installed here, so the video check has nothing to run")


def _ffmpeg(*args):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], capture_output=True, text=True,
                       timeout=120)
    assert r.returncode == 0, r.stderr


def _sine(d):
    return ["-f", "lavfi", "-i", f"sine=frequency=440:duration={d}"]


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    d = tmp_path_factory.mktemp("clips")
    size = "s=320x180:r=30"
    concat = ["-filter_complex", "[0][1][2]concat=n=3:v=1:a=0", "-pix_fmt", "yuv420p"]
    _ffmpeg("-f", "lavfi", "-i", f"testsrc={size}:d=3", *_sine(3), "-shortest", "-pix_fmt", "yuv420p", str(d / "clean.mp4"))
    _ffmpeg("-f", "lavfi", "-i", f"testsrc={size}:d=3", "-pix_fmt", "yuv420p", str(d / "silent.mp4"))
    _ffmpeg("-f", "lavfi", "-i", f"testsrc={size}:d=3", "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono", "-shortest",
            "-pix_fmt", "yuv420p", str(d / "quiet.mp4"))
    _ffmpeg("-f", "lavfi", "-i", f"testsrc={size}:d=1.5", "-f", "lavfi", "-i", f"color=white:{size}:d=0.2",
            "-f", "lavfi", "-t", "1.5", "-i", f"mandelbrot={size}", *concat, str(d / "flash.mp4"))
    _ffmpeg("-f", "lavfi", "-i", f"smptebars={size}:d=1.5", "-f", "lavfi", "-i", f"testsrc={size}:d=1.5",
            "-f", "lavfi", "-i", f"smptebars={size}:d=1.5", *concat, str(d / "repeat.mp4"))
    return d


@pytest.fixture
def team(tmp_path, monkeypatch):
    """A project checkout with the starter rules, and a copy folder inside a team home."""
    monkeypatch.setenv("RELATE_SWITCHES_ON", "video")
    project = tmp_path / "project"
    project.mkdir()
    rules.init(project)
    copy = tmp_path / "home" / "copy"
    copy.mkdir(parents=True)
    return project, copy


def _check(team, clip, **kw):
    project, copy = team
    kw.setdefault("limit_seconds", 100)
    return check.run_check(copy, project, file=clip, **kw)


def _rules_of(report):
    return [n["rule"] for n in report["notes"]]


def test_parse_limit_cases():
    assert check.parse_limit("Demo video, 1-2 minutes. A screen share is fine.") == (60, 120)
    assert check.parse_limit("a video of 1 – 2 min") == (60, 120)
    assert check.parse_limit("Video under 3 minutes") == (None, 180)
    assert check.parse_limit("at most 90 seconds of video") == (None, 90)
    assert check.parse_limit("90 seconds") == (None, 90)
    assert check.parse_limit("a 2 min video") == (None, 120)
    assert check.parse_limit("at least 30 seconds") == (30, None)
    assert check.parse_limit("a public repo") is None


def test_the_limit_comes_from_the_first_item_that_mentions_a_video_with_a_length():
    items = [{"words": "Public repo, 5 minutes to read"}, {"words": "Demo video, with captions"},
             {"words": "Demo video, 1-2 minutes."}, {"words": "Pitch video under 9 minutes"}]
    assert check.limit_from_items(items) == (60, 120)
    assert check.limit_from_items([{"words": "A repo"}]) is None
    assert check.limit_from_items([]) is None


def test_the_transcript_files(tmp_path):
    srt = tmp_path / "a.srt"
    srt.write_text("1\n00:00:01,000 --> 00:00:03,500\nHello <i>there</i>.\n\n2\n00:00:04,000 --> 00:00:06,000\nSecond\nline.\n",
                   encoding="utf-8")
    assert check.read_transcript(srt) == [{"start": 1.0, "end": 3.5, "text": "Hello there."},
                                          {"start": 4.0, "end": 6.0, "text": "Second line."}]
    vtt = tmp_path / "a.vtt"
    vtt.write_text("WEBVTT\n\n00:01.000 --> 00:02.000\nOne.\n\n01:00:00.000 --> 01:00:01.000\nTwo.\n", encoding="utf-8")
    assert [s["start"] for s in check.read_transcript(vtt)] == [1.0, 3600.0]
    txt = tmp_path / "a.txt"
    txt.write_text("First line.\n\nSecond line.\n", encoding="utf-8")
    assert check.read_transcript(txt) == [{"start": None, "end": None, "text": "First line."},
                                          {"start": None, "end": None, "text": "Second line."}]
    with pytest.raises(check.CheckError, match="cannot read the transcript"):
        check.read_transcript(tmp_path / "none.srt")


def test_media_measures_a_clip(clips):
    info = media.probe(clips / "clean.mp4")
    assert (info["width"], info["height"], info["fps"], info["has_audio"]) == (320, 180, 30.0, True)
    assert 2.9 < info["seconds"] < 3.1
    assert media.probe(clips / "silent.mp4")["has_audio"] is False
    assert media.cut_times(clips / "clean.mp4") == []
    assert media.cut_times(clips / "repeat.mp4") == [1.5, 3.0]
    flat = media.gray(clips / "flash.mp4", 1.6)
    assert media.brightness(flat) == 255 and media.ahash(flat) == 0
    assert media.distance(0b1011, 0b0001) == 2
    assert media.frame_name(12.5) == "t=0012.50.jpg" and media.frame_time("t=0012.50.jpg") == 12.5
    assert media.sample_times(2.5, [1.2, 9.0]) == [0.0, 1.0, 1.2, 2.0]
    levels = media.loudness(clips / "clean.mp4")
    assert levels and levels[0][1] > -30
    assert media.silences(clips / "quiet.mp4") and media.silences(clips / "clean.mp4") == []
    with pytest.raises(media.MediaError, match="not a video file"):
        media.probe(clips.parent / "nothing.mp4")


def test_a_clean_clip_gets_no_note(team, clips):
    report = _check(team, clips / "clean.mp4")
    assert report["notes"] == []
    assert set(report["skipped"]) == {"R20", "R22"}     # no transcript
    assert report["helpers"] == {"state": "not run"} and report["dropped"] == 0


def test_the_report_shape_and_latest(team, clips):
    project, copy = team
    assert check.latest(copy) is None
    report = _check(team, clips / "flash.mp4")
    assert set(report) == {"id", "at", "input", "limit_seconds", "limit_low_seconds", "notes", "for_a_person", "skipped",
                           "helpers", "dropped"}
    assert report["input"]["name"] == "flash.mp4" and len(report["input"]["sha256"]) == 64
    assert 3.1 < report["input"]["seconds"] < 3.3 and report["limit_seconds"] == 100
    assert report["notes"] == sorted(report["notes"], key=lambda n: (n["at"], n["rule"]))
    for n in report["notes"]:
        assert set(n) == {"at", "rule", "says", "frame", "by"} and n["by"] == "code"
        assert n["frame"].startswith("t=") and (check.checks_dir(copy) / report["id"] / "frames" / n["frame"]).is_file()
    assert report["for_a_person"] == ["R2", "R5", "R17", "R26", "R27", "R31"]   # the eye rules that are on
    folder = check.checks_dir(copy) / report["id"]
    assert folder.parent == copy.parent / "video" / "checks"
    assert json.loads((folder / "report.json").read_text()) == report
    assert (folder / "input.mp4").is_file() and (folder / "frames" / "t=0000.00.jpg").is_file()
    second = _check(team, clips / "clean.mp4")
    assert check.latest(copy)["id"] == second["id"] and second["id"] > report["id"]
    assert check.report_of(copy, report["id"]) == report
    with pytest.raises(check.CheckError, match="no check nope"):
        check.report_of(copy, "nope")


def test_the_cuts_check_finds_a_white_flash(team, clips):
    notes = [n for n in _check(team, clips / "flash.mp4")["notes"] if n["rule"] == "R16"]
    assert [n["at"] for n in notes] == [1.5, 1.7] or notes and notes[0]["at"] == 1.5
    assert "flashes brighter" in notes[0]["says"]


def test_the_cuts_check_finds_a_picture_held_before_a_cut(team, clips):
    notes = [n["says"] for n in _check(team, clips / "repeat.mp4")["notes"] if n["rule"] == "R16"]
    assert any("stands still for more than 0.3 seconds" in s for s in notes)


def test_the_repeat_check_finds_the_same_screen_again(team, clips):
    report = _check(team, clips / "repeat.mp4")
    notes = [n for n in report["notes"] if n["rule"] == "R19"]
    assert [(n["at"], n["says"]) for n in notes] == [(3.0, "the same screen as at 0:00 is shown again")]
    assert "R19" not in _rules_of(_check(team, clips / "flash.mp4"))


def test_the_voice_check(team, clips):
    for name in ("silent", "quiet"):
        notes = [n for n in _check(team, clips / f"{name}.mp4")["notes"] if n["rule"] == "R8"]
        assert len(notes) == 1 and notes[0]["says"].startswith("no voice is heard")
    assert "R8" not in _rules_of(_check(team, clips / "clean.mp4"))


def test_the_length_check(team, clips):
    over = [n for n in _check(team, clips / "clean.mp4", limit_seconds=2)["notes"] if n["rule"] == "R12"]
    assert [(n["at"], n["says"]) for n in over] == [(2.0, "the video is 0:03 long and the limit is 0:02: 0:01 too long")]
    ctx = codechecks.Context(path=None, info={"seconds": 30.0}, limit=(60, 120))
    assert codechecks.length(ctx) == [(0.0, "the video is 0:30 long and the event wants at least 1:00")]
    assert codechecks.length(codechecks.Context(path=None, info={"seconds": 90.0}, limit=(60, 120))) == []
    with pytest.raises(codechecks.Skip, match="no length limit"):
        codechecks.length(codechecks.Context(path=None, info={"seconds": 9.0}))


def test_the_script_check(team, clips, tmp_path):
    words = tmp_path / "words.txt"
    words.write_text("Honestly it is a great tool for every team that builds things together.\n"
                     "It is fast. It is easy. It is good. We just made it for you and your whole team today.\n",
                     encoding="utf-8")
    report = _check(team, clips / "clean.mp4", transcript=words)
    says = [n["says"] for n in report["notes"] if n["rule"] == "R20"]
    assert any(s.startswith("a hedge in the line (honestly)") for s in says)
    assert any(s.startswith("a hedge in the line (just)") for s in says)
    assert "3 short sentences in a row (6 words or fewer each)" in says
    clean = tmp_path / "clean.txt"
    clean.write_text("We built this for teams who ship on a deadline and never get to sleep.\n", encoding="utf-8")
    assert "R20" not in _rules_of(_check(team, clips / "clean.mp4", transcript=clean))


def test_the_hook_check(team, clips, tmp_path):
    late = tmp_path / "late.srt"
    late.write_text("1\n00:00:01,000 --> 00:00:05,000\nHello and welcome.\n\n2\n00:00:41,000 --> 00:00:45,000\nThis is Clipboard.\n",
                    encoding="utf-8")
    notes = [n for n in _check(team, clips / "clean.mp4", transcript=late, product="Clipboard")["notes"] if n["rule"] == "R22"]
    assert [(n["at"], n["says"]) for n in notes] == [(41.0, "Clipboard is first named at 0:41, after the first 30 seconds")]
    never = [n for n in _check(team, clips / "clean.mp4", transcript=late, product="Zebra")["notes"] if n["rule"] == "R22"]
    assert never[0]["says"] == "Zebra is never named in the words"
    early = tmp_path / "early.srt"
    early.write_text("1\n00:00:02,000 --> 00:00:05,000\nClipboard keeps your team together.\n", encoding="utf-8")
    assert "R22" not in _rules_of(_check(team, clips / "clean.mp4", transcript=early, product="clipboard"))
    report = _check(team, clips / "clean.mp4", transcript=early)
    assert report["skipped"]["R22"].startswith("the product's name is not known")
    plain = tmp_path / "plain.txt"
    plain.write_text("Clipboard keeps your team together.\n", encoding="utf-8")
    assert _check(team, clips / "clean.mp4", transcript=plain, product="Clipboard")["skipped"]["R22"] == "the transcript has no times"


def test_a_rule_that_is_off_is_not_checked(team, clips):
    project, _ = team
    rules.set_on(project, "R8", False)
    assert "R8" not in _rules_of(_check(team, clips / "silent.mp4"))


def test_a_bad_input_leaves_no_folder(team, clips, tmp_path):
    project, copy = team
    junk = tmp_path / "junk.mp4"
    junk.write_text("not a video", encoding="utf-8")
    with pytest.raises(media.MediaError, match="not a video file"):
        _check(team, junk)
    with pytest.raises(check.CheckError, match="there is no video file"):
        _check(team, tmp_path / "none.mp4")
    assert check.latest(copy) is None
    assert not list(check.checks_dir(copy).glob("*")) if check.checks_dir(copy).exists() else True


def test_a_missing_ffmpeg_is_refused_in_one_line(team, clips, monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda name: None)
    with pytest.raises(media.MediaError, match="ffmpeg is not installed here"):
        _check(team, clips / "clean.mp4")


@pytest.fixture
def served(clips, monkeypatch):
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setenv("no_proxy", "*")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(clips))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_a_link_to_a_video_file_is_downloaded(team, served):
    project, copy = team
    report = check.run_check(copy, project, url=f"{served}/clean.mp4", limit_seconds=100)
    assert report["input"]["name"] == "clean.mp4" and report["notes"] == []
    assert (check.checks_dir(copy) / report["id"] / "input.mp4").is_file()


def test_links_that_are_refused(team, served, monkeypatch):
    project, copy = team
    with pytest.raises(check.CheckError, match="http or https"):
        check.run_check(copy, project, url="ftp://example.com/a.mp4")
    monkeypatch.setattr(check.shutil, "which", lambda name: "/usr/bin/" + name if name in ("ffmpeg", "ffprobe") else None)
    with pytest.raises(check.CheckError, match="a page link needs yt-dlp"):
        check.run_check(copy, project, url="https://www.youtube.com/watch?v=abc")
    monkeypatch.setattr(check, "MAX_DOWNLOAD", 1000)
    with pytest.raises(check.CheckError, match="larger than 500 MB"):
        check.run_check(copy, project, url=f"{served}/clean.mp4")
    with pytest.raises(check.CheckError, match="cannot download"):
        check.run_check(copy, project, url=f"{served}/nothing.mp4")
    assert check.latest(copy) is None


def test_the_command_checks_and_shows(team, clips, tmp_path, capsys):
    project, copy = team
    argv = ["video", "check", str(copy), "--project", str(project), "--file", str(clips / "repeat.mp4"),
            "--limit-seconds", "100", "--no-helpers"]
    assert cli.main(argv) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("0:03  R16  ") or out[0].startswith("0:01  R16  ")
    assert '  ("' in out[0]
    assert "for a person to look at:" in out
    assert any(line.startswith("not checked, R20: no transcript was given") for line in out)
    assert out[-1].startswith("3 notes; helpers: not run; dropped 0; check ") or "notes; helpers: not run; dropped 0; check " in out[-1]
    check_id = out[-1].rsplit(" ", 1)[1]
    assert cli.main(["video", "show", str(copy), "--project", str(project)]) == 0
    assert capsys.readouterr().out.splitlines() == out
    assert cli.main(["video", "show", str(copy), "--project", str(project), "--check", check_id]) == 0
    assert cli.main(["video", "show", str(copy), "--project", str(project), "--check", "nope"]) == 1
    assert "no check nope" in capsys.readouterr().err[-40:]
    assert cli.main(["video", "check", str(copy), "--project", str(project), "--file", str(tmp_path / "x.mp4")]) == 1
    assert "there is no video file" in capsys.readouterr().err


def test_show_with_no_check_says_so(team, capsys):
    project, copy = team
    assert cli.main(["video", "show", str(copy), "--project", str(project)]) == 1
    assert "no check has been run for this copy yet" in capsys.readouterr().err


def test_format_note():
    by_id = {"R14": {"quotes": [{"text": "leave it up long enough to read"}]}, "R2": {"quotes": []}}
    note = {"at": 41.0, "rule": "R14", "says": "the label leaves before it can be read"}
    assert cmd.format_note(note, by_id) == '0:41  R14  the label leaves before it can be read  ("leave it up long enough to read")'
    assert cmd.format_note({**note, "rule": "R2"}, by_id) == "0:41  R2  the label leaves before it can be read"
