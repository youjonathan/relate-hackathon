"""The demo video's check (docs/video.md): the measuring core on tiny videos made with ffmpeg's own test sources."""

import functools
import http.server
import json
import shlex
import socket
import shutil
import time
import subprocess
import threading
from pathlib import Path

import pytest

from gatekeeper import cli
from gatekeeper.video import check, cmd, codechecks, media, rules
from test_demo_state import clock, world  # noqa: F401  (fixtures)
from test_event_state import with_event

@pytest.fixture(autouse=True)
def no_real_claude(monkeypatch):
    """No test in the video files may start the person's own `claude`: a command that resolves to a real program and is
    not the stand-in stops the test (a command that does not exist is fine: that is how a missing `claude` is tested)."""
    from gatekeeper import crew
    from gatekeeper.video import helpers
    real_start, real_preflight = crew.Call.start, helpers.preflight

    def refuse(command):
        words = shlex.split(command) if isinstance(command, str) else list(command)
        if words and shutil.which(words[0]) and "video_standin" not in " ".join(words):
            raise AssertionError(f"a test is about to start a real {words[0]!r}; give it the stand-in (tests/video_standin.py)")

    monkeypatch.setattr(crew.Call, "start", lambda self: (refuse(self.argv), real_start(self))[1])
    monkeypatch.setattr(helpers, "preflight", lambda claude: (refuse(claude), real_preflight(claude))[1])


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
    one_frame = f"color=white:{size}:d=0.034"
    _ffmpeg("-f", "lavfi", "-i", f"testsrc={size}:d=1.5", "-f", "lavfi", "-i", one_frame,
            "-f", "lavfi", "-t", "1.5", "-i", f"mandelbrot={size}", *concat, str(d / "flash-one-frame.mp4"))
    two = ["-filter_complex", "[0][1]concat=n=2:v=1:a=0", "-pix_fmt", "yuv420p"]
    _ffmpeg("-f", "lavfi", "-i", f"color=black:{size}:d=1.5", "-f", "lavfi", "-i", f"color=white:{size}:d=1.5", *two,
            str(d / "dark-to-light.mp4"))
    _ffmpeg("-f", "lavfi", "-i", f"smptebars={size}:d=1.5", "-f", "lavfi", "-i", f"color=red:{size}:d=1.5", *two,
            str(d / "two-stills.mp4"))
    # a moving shot (the mandelbrot zoom) that freezes on its last picture for 0.8 s, then cuts to bars
    _ffmpeg("-f", "lavfi", "-t", "1.0", "-i", f"mandelbrot={size}", "-f", "lavfi", "-i", f"smptebars={size}:d=1.5",
            "-filter_complex", "[0]tpad=stop_mode=clone:stop_duration=0.8[a];[a][1]concat=n=2:v=1:a=0",
            "-pix_fmt", "yuv420p", str(d / "freeze.mp4"))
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
    kw.setdefault("helpers", False)    # these tests measure only; the helpers have their own file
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


def test_parse_limit_takes_a_hyphen_a_clock_form_and_videos():
    assert check.parse_limit("a 3-minute max") == (None, 180)
    assert check.parse_limit("a 90-second video") == (None, 90)
    assert check.parse_limit("a 2:30 video") == (None, 150)
    assert check.parse_limit("Demo video due 6:00pm") is None
    assert check.limit_from_items([{"words": "Two demo videos"}, {"words": "Teaser videos of 2:30"}]) == (None, 150)
    assert check.limit_from_items([{"words": "A 3-minute max video"}]) == (None, 180)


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


def _cut_notes(report):
    return [(n["at"], n["says"]) for n in report["notes"] if n["rule"] == "R16"]


def test_the_cuts_check_finds_a_white_flash(team, clips):
    assert _cut_notes(_check(team, clips / "flash.mp4")) == [(1.5, "the picture flashes brighter at the cut")]
    assert _cut_notes(_check(team, clips / "flash-one-frame.mp4")) == [(1.5, "the picture flashes brighter at the cut")]


def test_a_plain_cut_is_no_flash_and_no_hold(team, clips):
    assert _cut_notes(_check(team, clips / "two-stills.mp4")) == []     # a cut between two stills
    assert _cut_notes(_check(team, clips / "dark-to-light.mp4")) == []  # dark to light, and it stays light
    assert _cut_notes(_check(team, clips / "repeat.mp4")) == []         # a still shot is no freeze


def test_the_cuts_check_finds_a_moving_shot_that_freezes_before_the_cut(team, clips):
    assert _cut_notes(_check(team, clips / "freeze.mp4")) == [
        (1.8, "the picture stands still for more than 0.3 seconds before the cut")]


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


def test_a_sentence_over_several_cues_is_one_sentence(team, clips, tmp_path):
    srt = tmp_path / "cues.srt"
    srt.write_text("1\n00:00:01,000 --> 00:00:02,000\nWe built this for teams\n\n2\n00:00:02,000 --> 00:00:03,000\nwho ship on a deadline\n\n"
                   "3\n00:00:03,000 --> 00:00:04,000\nand never get to\n\n4\n00:00:04,000 --> 00:00:05,000\nsleep through a build night.\n",
                   encoding="utf-8")
    assert "R20" not in _rules_of(_check(team, clips / "clean.mp4", transcript=srt))
    segments = check.read_transcript(srt)
    assert codechecks.sentences(segments) == [(1.0, "We built this for teams who ship on a deadline and never get to sleep through a build night.")]
    two = [{"start": 1.0, "end": 2.0, "text": "First one ends here. Second"}, {"start": 5.0, "end": 6.0, "text": "begins in one cue. Third."}]
    assert codechecks.sentences(two) == [(1.0, "First one ends here."), (1.0, "Second begins in one cue."), (5.0, "Third.")]
    assert codechecks.sentences([{"start": None, "end": None, "text": "No times here"}]) == [(0.0, "No times here")]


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


def test_a_project_with_no_rules_file_uses_the_starter_list(team, clips, tmp_path):
    _, copy = team
    bare = tmp_path / "bare"
    bare.mkdir()
    report = check.run_check(copy, bare, file=clips / "silent.mp4", limit_seconds=100, helpers=False)
    assert [n["rule"] for n in report["notes"]] == ["R8"]
    assert check.run_check(copy, None, file=clips / "silent.mp4", limit_seconds=100, helpers=False)["notes"] == report["notes"]
    assert not (bare / "demo-video").exists()
    (bare / "demo-video").mkdir()
    (bare / "demo-video" / "rules.toml").write_text("not = [valid", encoding="utf-8")
    with pytest.raises(rules.RulesError, match="not valid TOML"):
        check.run_check(copy, bare, file=clips / "silent.mp4", limit_seconds=100, helpers=False)


def test_the_copy_folder_is_resolved_so_dot_inside_a_copy_writes_nothing_in_it(team, clips, monkeypatch, capsys):
    project, copy = team
    monkeypatch.chdir(copy)
    assert cli.main(["video", "check", ".", "--project", str(project), "--file", str(clips / "clean.mp4"),
                     "--limit-seconds", "100", "--no-helpers"]) == 0
    assert list(copy.iterdir()) == []
    assert len(list((copy.parent / "video" / "checks").glob("*/report.json"))) == 1
    assert cli.main(["video", "show", ".", "--project", str(project)]) == 0
    assert check.checks_dir(".") == copy.parent / "video" / "checks"


def test_a_folder_that_is_no_copy_has_no_limit_and_no_name(tmp_path):
    assert check.read_copy(tmp_path) == (None, None)


def test_the_limit_and_product_name_are_read_from_a_seeded_copy(world, clock):  # noqa: F811
    laptop = with_event(world, clock, items=[("item-laptop-i1", "devpost", "Demo video, 1-2 minutes"),
                                             ("item-laptop-i2", "devpost", "A link to the code")])
    laptop.close()
    limit, title = check.read_copy(world.laptop)
    assert limit == (60, 120)
    from gatekeeper import demostate
    from gatekeeper.copy import Copy
    conn = cli._open_read_only(Copy.open(world.laptop))
    try:
        [idea] = demostate.Reader(conn)(demostate.IDEAS)
    finally:
        conn.close()
    assert title == idea["title"] and title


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


@pytest.fixture
def local_ok(monkeypatch):
    monkeypatch.setattr(check, "ALLOW_LOCAL_ADDRESSES", True)


def test_a_link_to_a_video_file_is_downloaded(team, served, local_ok):
    project, copy = team
    report = check.run_check(copy, project, url=f"{served}/clean.mp4", limit_seconds=100, helpers=False)
    assert report["input"]["name"] == "clean.mp4" and report["notes"] == []
    assert (check.checks_dir(copy) / report["id"] / "input.mp4").is_file()


def test_links_that_are_refused(team, served, monkeypatch, local_ok):
    project, copy = team
    with pytest.raises(check.CheckError, match="http or https"):
        check.run_check(copy, project, url="ftp://example.com/a.mp4", helpers=False)
    monkeypatch.setattr(check.shutil, "which", lambda name: "/usr/bin/" + name if name in ("ffmpeg", "ffprobe") else None)
    with pytest.raises(check.CheckError, match="a page link needs yt-dlp"):
        check.run_check(copy, project, url="https://www.youtube.com/watch?v=abc", helpers=False)
    monkeypatch.setattr(check, "MAX_DOWNLOAD", 1000)
    with pytest.raises(check.CheckError, match="larger than 500 MB"):
        check.run_check(copy, project, url=f"{served}/clean.mp4", helpers=False)
    with pytest.raises(check.CheckError, match="cannot download"):
        check.run_check(copy, project, url=f"{served}/nothing.mp4", helpers=False)
    assert check.latest(copy) is None


class _Odd(http.server.BaseHTTPRequestHandler):
    """/endless: a body with no Content-Length (the counter, not the header, has to stop it); /slow: the same, slowly;
    /out: a redirect to a file: address; /in: a redirect to a plain address on this server."""

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/out":
            self.send_response(302)
            self.send_header("Location", "file:///etc/hosts")
            self.end_headers()
        elif self.path == "/in":
            self.send_response(302)
            self.send_header("Location", "/endless")
            self.end_headers()
        else:
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.end_headers()     # no Content-Length at all: the body runs until the server closes
            try:
                for _ in range(6):
                    self.wfile.write(b"x" * 600)
                    self.wfile.flush()
                    if self.path == "/slow":
                        time.sleep(0.4)
            except OSError:
                pass


@pytest.fixture
def odd(monkeypatch, local_ok):
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setenv("no_proxy", "*")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Odd)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_the_byte_counter_stops_a_body_longer_than_it_said(odd, tmp_path, monkeypatch):
    monkeypatch.setattr(check, "MAX_DOWNLOAD", 1000)
    # no Content-Length: 6 x 600 bytes arrive and the cap is 1000
    monkeypatch.setattr(check, "DOWNLOAD_DEADLINE", 60)
    with pytest.raises(check.CheckError, match="larger than 500 MB"):
        check.download(f"{odd}/endless", tmp_path / "input")
    assert not list(tmp_path.glob("input*"))


def test_a_redirect_to_anything_but_http_is_refused(odd, tmp_path):
    with pytest.raises(check.CheckError, match="not http or https"):
        check.download(f"{odd}/out", tmp_path / "input")
    assert not list(tmp_path.glob("input*"))


def test_a_download_that_takes_too_long_is_stopped(odd, tmp_path, monkeypatch):
    monkeypatch.setattr(check, "DOWNLOAD_DEADLINE", 0.5)
    monkeypatch.setattr(check, "MAX_DOWNLOAD", 10 ** 9)
    with pytest.raises(check.CheckError, match="took more than"):
        check.download(f"{odd}/slow", tmp_path / "input")
    assert not list(tmp_path.glob("input*"))


def test_an_address_on_this_machine_or_a_private_network_is_refused(served, tmp_path):
    assert check.ALLOW_LOCAL_ADDRESSES is False
    for url in (f"{served}/clean.mp4", "http://localhost/a.mp4", "http://10.1.2.3/a.mp4", "http://192.168.0.9/a.mp4",
                "http://169.254.169.254/latest", "http://[::1]/a.mp4", "http://0.0.0.0/a.mp4"):
        with pytest.raises(check.CheckError, match="this machine or a private network"):
            check.download(url, tmp_path / "input")
    assert not list(tmp_path.glob("input*"))


def test_a_redirect_to_a_local_address_is_refused(odd, tmp_path, monkeypatch):
    real = check.resolve_address
    seen = []

    def only_the_first(host, port):    # the first address (the test server) passes; every later one is judged for real
        if not seen:
            seen.append(host)
            return real(host, port)
        monkeypatch.setattr(check, "ALLOW_LOCAL_ADDRESSES", False)
        return real(host, port)

    monkeypatch.setattr(check, "resolve_address", only_the_first)
    with pytest.raises(check.CheckError, match="this machine or a private network"):
        check.download(f"{odd}/in", tmp_path / "input")


def _lookup(monkeypatch, table):
    """A lookup that answers from `table` (name -> address or None for a failure) and counts its questions."""
    asked = []

    def fake(host, port, *a, **k):
        if host.replace(".", "").isdigit():   # an address already given: the connection itself asks nothing
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (host, port or 0))]
        asked.append(host)
        ip = table.get(host)
        if ip is None:
            raise socket.gaierror("no such name")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 0))]

    monkeypatch.setattr(check.socket, "getaddrinfo", fake)
    return asked


def test_a_failed_lookup_and_shared_or_reserved_addresses_are_refused(tmp_path, monkeypatch):
    asked = _lookup(monkeypatch, {"gone.test": None, "shared.test": "100.64.1.2", "meta.test": "169.254.169.254",
                                  "fine.test": "93.184.216.34"})
    for host, words in (("gone.test", "cannot find the address"), ("shared.test", "private network"),
                        ("meta.test", "private network")):
        with pytest.raises(check.CheckError, match=words):
            check.download(f"http://{host}/a.mp4", tmp_path / "input")
    assert check.resolve_address("fine.test", 80) == "93.184.216.34"
    assert not list(tmp_path.glob("input*"))


def test_a_link_is_looked_up_once_and_connected_by_that_address(clips, tmp_path, monkeypatch, local_ok):
    """The name is asked once; the connection goes to the address that answer gave, and the Host header keeps the name."""
    seen = []

    class Host(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(clips), **k)

        def log_message(self, *a):
            pass

        def do_GET(self):
            seen.append(self.headers["Host"])
            super().do_GET()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Host)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    asked = _lookup(monkeypatch, {"clips.test": "127.0.0.1"})
    try:
        port = server.server_address[1]
        out = check.download(f"http://clips.test:{port}/clean.mp4", tmp_path / "input")
    finally:
        server.shutdown()
        server.server_close()
    assert out == tmp_path / "input.bin" and out.stat().st_size > 1000
    assert asked == ["clips.test"] and seen == [f"clips.test:{port}"]


class _Page(http.server.BaseHTTPRequestHandler):
    """/page.mp4: an HTML page whose address looks like a video; /clip.html: the clip's bytes under an `.html` address."""
    clip = b""

    def log_message(self, *a):
        pass

    def do_GET(self):
        body, kind = (b"<html>hi</html>", "text/html") if self.path == "/page.mp4" else (self.clip, "video/mp4")
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def test_a_clip_under_an_html_address_is_saved_by_what_it_is_and_a_web_page_is_not_handed_to_yt_dlp(
        team, clips, monkeypatch, local_ok):
    project, copy = team
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setenv("no_proxy", "*")
    monkeypatch.setattr(_Page, "clip", (clips / "clean.mp4").read_bytes())
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    called = []
    monkeypatch.setattr(check, "_yt_dlp", lambda *a: called.append(a))
    try:
        report = check.run_check(copy, project, url=f"{base}/clip.html", limit_seconds=100, helpers=False)
        folder = check.checks_dir(copy) / report["id"]
        assert (folder / "input.mp4").is_file() and not list(folder.glob("input.html")) and not list(folder.glob("input.bin"))
        with pytest.raises(check.CheckError, match="web page, not a video file"):
            check.run_check(copy, project, url=f"{base}/page.mp4", helpers=False)
    finally:
        server.shutdown()
        server.server_close()
    assert called == []


def test_the_command_checks_and_shows(team, clips, tmp_path, capsys):
    project, copy = team
    argv = ["video", "check", str(copy), "--project", str(project), "--file", str(clips / "freeze.mp4"),
            "--limit-seconds", "100", "--no-helpers"]
    assert cli.main(argv) == 0
    out = capsys.readouterr().out.splitlines()
    line = next(x for x in out if "  R16  " in x)
    assert line.startswith("0:02  R16  the picture stands still for more than 0.3 seconds before the cut")
    assert "  (rule: " in line and "pieces of feedback)" in line
    assert "for a person to look at:" in out
    assert any(line.startswith("not checked, R20: no transcript was given") for line in out)
    assert "notes; helpers: not run; dropped 0; check " in out[-1]
    check_id = out[-1].rsplit(" ", 1)[1]
    assert cli.main(["video", "show", str(copy), "--project", str(project)]) == 0
    assert capsys.readouterr().out.splitlines() == out
    assert cli.main(["video", "show", str(copy), "--project", str(project), "--check", check_id]) == 0
    assert cli.main(["video", "show", str(copy), "--project", str(project), "--check", "nope"]) == 1
    assert "no check nope" in capsys.readouterr().err[-40:]
    assert cli.main(["video", "check", str(copy), "--project", str(project), "--file", str(tmp_path / "x.mp4"),
                     "--no-helpers"]) == 1
    assert "there is no video file" in capsys.readouterr().err


def test_show_with_no_check_says_so(team, capsys):
    project, copy = team
    assert cli.main(["video", "show", str(copy), "--project", str(project)]) == 1
    assert "no check has been run for this copy yet" in capsys.readouterr().err


def test_format_note():
    by_id = {"R14": {"words": "Leave text up long enough to read", "pieces": 12, "quotes": []},
             "T1": {"words": "No blank screens", "pieces": 0, "quotes": [{"text": "the screen is blank"}]},
             "T2": {"words": "Plain", "quotes": []}}
    note = {"at": 41.0, "rule": "R14", "says": "the label leaves before it can be read"}
    assert cmd.format_note(note, by_id) == "0:41  R14  the label leaves before it can be read  (rule: Leave text up long enough to read; from 12 pieces of feedback)"
    assert cmd.format_note({**note, "rule": "T1"}, by_id).endswith('(rule: No blank screens; "the screen is blank")')
    assert cmd.format_note({**note, "rule": "T2"}, by_id).endswith("(rule: Plain)")
    assert cmd.format_note({**note, "rule": "R99"}, by_id) == "0:41  R99  the label leaves before it can be read"


def test_a_check_of_a_cut_in_a_make_records_the_make_and_the_cut_and_any_other_video_does_not(team, clips, tmp_path):
    from gatekeeper.video import make as make_mod
    project, copy = team
    folder = make_mod.makes_dir(copy) / "make-9"
    folder.mkdir(parents=True)
    shutil.copy(clips / "clean.mp4", folder / "cut-1.mp4")
    inside = _check(team, folder / "cut-1.mp4")
    assert inside["input"]["make"] == "make-9" and inside["input"]["cut"] == "cut-1.mp4" and inside["input"]["name"] == "cut-1.mp4"
    shutil.copy(clips / "clean.mp4", tmp_path / "cut-1.mp4")   # the same name outside a make is not a cut of one
    outside = _check(team, tmp_path / "cut-1.mp4")
    assert "make" not in outside["input"] and "cut" not in outside["input"]
