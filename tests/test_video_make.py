"""Making the demo video (docs/video.md, "Making the video"): the script and its approval, the moments, the voice, and the
render with the `plain` template, on tiny files made with `ffmpeg`. Every helper call goes to the stand-in
`tests/video_standin.py` through `--claude`/`claude=`; the `no_real_claude` guard (imported below, autouse) stops any test
that would start a real `claude`, and no function of the maker has a default `claude`. No browser, no model."""

import inspect
import json
import shlex
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from gatekeeper import cli
from gatekeeper.video import check, make, media, rules, templates
from test_demo_state import clock, world  # noqa: F401  (fixtures)
from test_event_state import with_event
from test_video_check import no_real_claude  # noqa: F401  (autouse: no test starts a real claude)

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                reason="ffmpeg and ffprobe are not installed here, so the video maker has nothing to run")

STANDIN = Path(__file__).resolve().parent / "video_standin.py"
CLAUDE = shlex.join([sys.executable, str(STANDIN)])
THREE = [{"words": "Clipboard keeps a team's night on one page.", "moment": {"kind": "words", "shows": ""}},
         {"words": "Jonathan opens the board and every task is there.", "moment": {"kind": "screen", "shows": ""}},
         {"words": "Try it tonight.", "moment": {"kind": "ending", "shows": ""}}]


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

    set_script({"script": {"lines": THREE}})
    return set_script, read_log


@pytest.fixture(autouse=True)
def plain_only(monkeypatch):
    """This file tests the maker with the `plain` template alone, which draws with ffmpeg: the real registry's pages need a
    browser (tests/test_video_templates.py covers them with a fake Python)."""
    plain = templates.TEMPLATES["plain"]
    monkeypatch.setattr(templates, "TEMPLATES", {"plain": templates.Template("plain", templates.KINDS, plain._draw)})


@pytest.fixture
def team(world, clock, tmp_path, monkeypatch):  # noqa: F811
    """`(project, copy)`: a project checkout with the starter rules, and a seeded copy (an idea, a demo's steps and a
    signed event whose required item says "Demo video, 1-2 minutes")."""
    monkeypatch.setenv("RELATE_SWITCHES_ON", "video")
    laptop = with_event(world, clock, items=[("item-laptop-i1", "devpost", "Demo video, 1-2 minutes")])
    laptop.close()
    project = tmp_path / "project"
    project.mkdir()
    rules.init(project)
    return project, world.laptop


def vid(team, *args, claude=True):
    """`gatekeeper video ARGS` on the team's copy; the stand-in is given as `--claude` unless `claude` is False."""
    project, copy = team
    argv = ["video", args[0], str(copy), "--project", str(project), *args[1:]]
    return cli.main(argv + (["--claude", CLAUDE] if claude and args[0] in ("make", "script", "render") else []))


def out_of(capsys):
    got = capsys.readouterr()
    return got.out, got.err


def approved(team, capsys, person="Jonathan"):
    assert vid(team, "make") == 0
    assert vid(team, "script", "--approve", "--person", person, claude=False) == 0
    capsys.readouterr()


def tones(tmp_path, count, name="take.wav", rest=0.8):
    """A recording of `count` tones with a pause between them, as one take."""
    args, parts = [], []
    for i in range(count):
        args += ["-f", "lavfi", "-t", "1", "-i", "sine=frequency=440"]
        parts.append(f"[{len(parts)}]")
        if i < count - 1:
            args += ["-f", "lavfi", "-t", str(rest), "-i", "anullsrc=r=44100:cl=mono"]
            parts.append(f"[{len(parts)}]")
    out = tmp_path / name
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args, "-filter_complex",
                        f"{''.join(parts)}concat=n={len(parts)}:v=0:a=1", str(out)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    return out


def clips_for(tmp_path, count, seconds=1.0):
    folder = tmp_path / "clips"
    folder.mkdir()
    for i in range(1, count + 1):
        r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-t", str(seconds), "-i",
                            f"sine=frequency={300 + 100 * i}", str(folder / f"L{i}.wav")], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
    return folder


# ---- the guard and the switch ---------------------------------------------------------------------------

def test_no_function_of_the_maker_has_a_default_claude():
    for fn in (make.draft_script, make.render):
        assert inspect.signature(fn).parameters["claude"].default is inspect.Parameter.empty


def test_the_commands_refuse_with_the_switch_off(team, monkeypatch, capsys):
    monkeypatch.delenv("RELATE_SWITCHES_ON")
    for sub in ("make", "script", "moments", "render"):
        assert vid(team, sub) == 1
        out, err = out_of(capsys)
        assert out == "" and err.count("\n") == 1 and "switched off" in err
    assert vid(team, "voice", "--take", "x.wav") == 1


# ---- the script ----------------------------------------------------------------------------------------

def test_make_drafts_the_script_from_the_plan(team, standin, capsys):
    project, copy = team
    _, read_log = standin
    assert vid(team, "make") == 0
    out, _ = out_of(capsys)
    assert "script   needs a person" in out and "film     not started" in out
    script = make.load_script(project)
    assert [x["id"] for x in script["lines"]] == ["L1", "L2", "L3"] and script["approved"] is False
    assert script["line_next"] == 4
    assert (project / "demo-video" / "script.md").read_text() == "\n\n".join(x["words"] for x in THREE) + "\n"
    [call] = read_log()
    assert call["job"] == "script" and call["files"] == ["plan.json", "rules.txt"]
    assert call["argv"][call["argv"].index("--tools") + 1] == "Read,Glob"
    assert "Length limit: 120 seconds" in call["prompt"]
    mk = make.newest(copy)
    plan = json.loads((mk / "script" / "plan.json").read_text())
    assert plan["limit_seconds"] == 120 and plan["steps"] and plan["idea"]["sentence"] and plan["parts"]
    wanted = {r["id"] for r in rules.load(rules.rules_path(project))["rules"] if r["on"] and r["check"] == "transcript"}
    listed = {x.split(":")[0] for x in (mk / "script" / "rules.txt").read_text().splitlines()}
    assert listed == wanted
    assert make.load_state(mk)["steps"]["script"]["state"] == "needs a person"


@pytest.mark.parametrize("bad, reason", [("few", "has 2 lines"), ("many", "has 21 lines"), ("long_line", "is 301 characters"),
                                         ("empty_line", "is 0 characters"), ("bad_shows", "is no step or part"),
                                         ("bad_kind", "no usable moment"), ("no_moment", "no usable moment"),
                                         ("over_limit", "over the limit of 120")])
def test_each_invalid_draft_is_refused_and_the_step_fails(team, standin, capsys, bad, reason):
    project, copy = team
    set_script, _ = standin
    set_script({"script": {"bad": bad}})
    assert vid(team, "make") == 1
    out, err = out_of(capsys)
    assert reason in err and "failed" in out
    assert make.load_script(project) is None
    state = make.load_state(make.newest(copy))["steps"]["script"]
    assert state["state"] == "failed" and reason in state["reason"]


def test_a_helper_that_fails_or_rambles_gives_no_draft(team, standin, capsys):
    project, copy = team
    set_script, _ = standin
    for entry, words in (({"fail": True}, "no usable answer"), ({"garbage": True}, "holds no script lines")):
        set_script({"script": entry})
        assert vid(team, "make") == 1
        assert words in out_of(capsys)[1]
        assert make.load_script(project) is None


def test_a_missing_claude_is_refused_before_anything_is_written(team, capsys):
    project, copy = team
    assert vid(team, "make", "--claude", "no-such-claude-here", claude=False) == 1
    assert out_of(capsys)[1].startswith("error:")
    assert make.load_script(project) is None


def test_a_script_that_is_there_is_not_drafted_over(team, standin, capsys):
    project, _ = team
    approved(team, capsys)
    assert vid(team, "script") == 1
    assert "--redraft" in out_of(capsys)[1]
    assert vid(team, "script", "--redraft") == 0
    assert make.load_script(project)["approved"] is False


def test_approval_records_who_when_and_the_hash_and_any_edit_clears_it(team, standin, capsys):
    project, copy = team
    assert vid(team, "make") == 0
    assert vid(team, "script", "--approve", "--person", "Emma", claude=False) == 0
    s = make.load_script(project)
    assert s["approved"] and s["approved_by"] == "Emma" and s["approved_at"].endswith("Z") and s["sha256"] == make.lines_hash(s["lines"])
    mk = make.newest(copy)
    assert make.load_state(mk)["steps"]["script"]["state"] == "done"
    for args, done in ((("--edit", "L2", "Jonathan opens the board."), "changed L2"),
                       (("--add-after", "L1", "A new line in the middle."), "added L4"), (("--drop", "L4"), "dropped L4")):
        assert vid(team, "script", "--approve", "--person", "Emma", claude=False) == 0
        assert vid(team, "script", *args, claude=False) == 0
        assert done in out_of(capsys)[0]
        s = make.load_script(project)
        assert s["approved"] is False and s["approved_by"] == "" and s["sha256"] == ""
        assert make.load_state(mk)["steps"]["script"]["state"] == "needs a person"
    assert [x["id"] for x in s["lines"]] == ["L1", "L2", "L3"] and s["lines"][1]["words"] == "Jonathan opens the board."
    assert s["line_next"] == 5          # a dropped number is not used again
    assert vid(team, "script", "--edit", "L9", "x", claude=False) == 1
    assert "there is no line L9" in out_of(capsys)[1]
    assert vid(team, "script", "--edit", "L1", "x" * 301, claude=False) == 1


def test_a_script_file_changed_by_hand_is_not_approved(team, standin, capsys):
    project, _ = team
    approved(team, capsys)
    path = make.script_path(project)
    path.write_text(path.read_text().replace("Try it tonight.", "Try it tomorrow."), encoding="utf-8")
    assert not make.is_approved(make.load_script(project))
    assert vid(team, "render", "--first-options", "--no-helpers") == 1
    assert "the script is not approved" in out_of(capsys)[1]


def test_show_prints_the_lines_and_the_approval(team, standin, capsys):
    assert vid(team, "make") == 0
    capsys.readouterr()
    assert vid(team, "script", "--show", claude=False) == 0
    out = out_of(capsys)[0]
    assert "L1  [words]  Clipboard keeps a team's night on one page." in out and "not approved" in out


# ---- render refuses -------------------------------------------------------------------------------------

def test_render_refuses_an_unapproved_script_with_that_reason(team, standin, capsys):
    project, copy = team
    assert vid(team, "make") == 0
    capsys.readouterr()
    assert vid(team, "render", "--first-options", "--no-helpers") == 1
    err = out_of(capsys)[1]
    assert err.startswith("error: the script is not approved") and "--approve" in err
    state = make.load_state(make.newest(copy))["steps"]["render"]
    assert state["state"] == "needs a person"
    assert not list(make.newest(copy).glob("cut-*.mp4"))
    assert vid(team, "moments") == 1


def test_an_open_choice_with_no_pick_is_refused_and_first_options_takes_the_first(team, standin, capsys, monkeypatch):
    project, copy = team
    alt = templates.Template("alt", templates.KINDS, templates.TEMPLATES["plain"]._draw)
    monkeypatch.setitem(templates.TEMPLATES, "alt", alt)
    approved(team, capsys)
    assert vid(team, "moments") == 0
    out = out_of(capsys)[0]
    assert "plain/alt" in out and "pick: none" in out
    data = make.load_moments(project)
    assert [m["options"] for m in data["moments"]] == [["plain", "alt"]] * 3 and all(m["template"] == "" for m in data["moments"])
    mk = make.newest(copy)
    assert make.load_state(mk)["steps"]["picks"]["state"] == "needs a person"
    assert vid(team, "render", "--no-helpers") == 1
    err = out_of(capsys)[1]
    assert "pick a template for M1, M2, M3" in err
    assert not list(mk.glob("cut-*.mp4"))
    assert vid(team, "render", "--first-options", "--no-helpers") == 0
    assert [t["template"] for t in json.loads((mk / "cut-1.json").read_text())["moments"]] == ["plain"] * 3
    # a pick is saved in moments.toml and stays when the moments are made again
    data["moments"][1]["pick"] = "alt"
    make.save_moments(project, data)
    assert vid(team, "moments") == 0
    assert [m["pick"] for m in make.load_moments(project)["moments"]] == ["", "alt", ""]
    assert vid(team, "render", "--no-helpers") == 1 and "pick a template for M1, M3" in out_of(capsys)[1]


# ---- the voice ------------------------------------------------------------------------------------------

def test_seconds_without_a_voice_follow_the_reading_speed(team, standin, capsys):
    project, _ = team
    approved(team, capsys)
    assert vid(team, "moments") == 0
    for m, line in zip(make.load_moments(project)["moments"], THREE):
        want = len(line["words"].split()) / 2.5 + 1.0
        assert abs(m["seconds"] - want) <= 1 / 30 and m["template"] == "plain" and m["options"] == ["plain"]
    text = make.moments_path(project).read_text()
    assert tomllib.loads(text)["moment"][0]["line"] == "L1"


def test_a_take_splits_at_its_silences_into_one_piece_for_each_line(team, standin, tmp_path, capsys):
    project, copy = team
    approved(team, capsys)
    assert vid(team, "voice", "--take", str(tones(tmp_path, 3)), claude=False) == 0
    assert "voice for 3 lines" in out_of(capsys)[0]
    mk = make.newest(copy)
    for m in make.load_moments(project)["moments"]:
        assert 1.4 <= m["seconds"] <= 1.7          # about 1 s of voice + 0.2 before + 0.3 after
    state = make.load_state(mk)
    assert state["voice"]["mode"] == "one take" and sorted(state["voice"]["files"]) == ["L1", "L2", "L3"]
    assert state["steps"]["voice"]["state"] == "done"
    assert all((mk / f).is_file() for f in state["voice"]["files"].values())


def test_a_take_with_the_wrong_count_is_refused_with_both_counts(team, standin, tmp_path, capsys):
    project, copy = team
    approved(team, capsys)
    assert vid(team, "voice", "--take", str(tones(tmp_path, 2)), claude=False) == 1
    err = out_of(capsys)[1]
    assert "splits into 2 pieces" in err and "script has 3 lines" in err and "--clips" in err
    assert make.load_state(make.newest(copy))["voice"] is None
    assert vid(team, "voice", "--take", str(tmp_path / "none.wav"), claude=False) == 1


def test_clips_one_for_each_line_re_time_the_moments(team, standin, tmp_path, capsys):
    project, copy = team
    approved(team, capsys)
    folder = clips_for(tmp_path, 3, seconds=2.0)
    assert vid(team, "voice", "--clips", str(folder), claude=False) == 0
    assert [round(m["seconds"], 2) for m in make.load_moments(project)["moments"]] == [2.5, 2.5, 2.5]
    (folder / "L2.wav").unlink()
    assert vid(team, "voice", "--clips", str(folder), claude=False) == 1
    assert "one file named L2.* (it has 0)" in out_of(capsys)[1]


# ---- the whole render -----------------------------------------------------------------------------------

def test_a_whole_render_without_a_voice(team, standin, capsys):
    project, copy = team
    approved(team, capsys)
    assert vid(team, "render", "--no-helpers") == 0
    out = out_of(capsys)[0]
    mk = make.newest(copy)
    cut = mk / "cut-1.mp4"
    info = media.probe(cut)
    moments = make.load_moments(project)["moments"]
    assert (info["width"], info["height"], round(info["fps"])) == (1920, 1080, 30)
    assert abs(info["seconds"] - sum(m["seconds"] for m in moments)) < 0.1
    assert info["has_audio"] is False
    cutjson = json.loads((mk / "cut-1.json").read_text())
    assert cutjson["seconds"] == pytest.approx(info["seconds"], abs=0.1) and cutjson["voice"] is False
    assert [m["moment"] for m in cutjson["moments"]] == ["M1", "M2", "M3"]
    assert cutjson["moments"][0]["start"] == 0 and cutjson["moments"][1]["start"] == cutjson["moments"][0]["end"]
    assert [x["words"] for x in cutjson["lines"]] == [x["words"] for x in THREE]
    assert "no voice was recorded, so this cut has no human voice (R8:" in out and "note: no voice" in out
    state = make.load_state(mk)
    assert state["steps"]["render"]["state"] == "done" and state["cuts"] == ["cut-1.mp4"]
    report = check.report_of(copy, state["check"])
    assert report["helpers"] == {"state": "not run"} and report["input"]["name"] == "cut-1.mp4"
    assert any(n["rule"] == "R8" and n["by"] == "code" for n in report["notes"])     # the check's own no-voice note
    assert (mk / "cut-1.srt").read_text().startswith("1\n00:00:00,200 --> ")
    assert not list(project.rglob("*.mp4")) and not list(copy.rglob("*.mp4"))        # big files stay in the team's home
    assert vid(team, "render", "--no-helpers") == 0 and (mk / "cut-2.mp4").is_file()   # re-runnable: the next cut


def test_a_whole_render_with_a_voice_and_the_check_with_helpers(team, standin, tmp_path, capsys):
    project, copy = team
    _, read_log = standin
    approved(team, capsys)
    assert vid(team, "voice", "--clips", str(clips_for(tmp_path, 3, seconds=1.5)), claude=False) == 0
    capsys.readouterr()
    assert vid(team, "render", "--minutes", "2") == 0
    out = out_of(capsys)[0]
    mk = make.newest(copy)
    info = media.probe(mk / "cut-1.mp4")
    assert info["has_audio"] and abs(info["seconds"] - 6.0) < 0.15      # three moments of 1.5 + 0.5 seconds
    assert "no voice was recorded" not in out
    cutjson = json.loads((mk / "cut-1.json").read_text())
    assert cutjson["voice"] is True and [x["start"] for x in cutjson["lines"]] == [0.2, 2.2, 4.2]
    report = check.report_of(copy, make.load_state(mk)["check"])
    assert report["helpers"]["state"] == "done" and report["helpers"]["calls"] >= 1
    assert not any(n["rule"] == "R8" for n in report["notes"])
    assert {c["job"] for c in read_log()} == {"script", "judge"}


def test_the_script_changing_after_the_voice_needs_the_voice_again(team, standin, tmp_path, capsys):
    approved(team, capsys)
    assert vid(team, "voice", "--clips", str(clips_for(tmp_path, 3)), claude=False) == 0
    assert vid(team, "script", "--edit", "L3", "Try it now.", claude=False) == 0
    assert vid(team, "script", "--approve", "--person", "Jonathan", claude=False) == 0
    capsys.readouterr()
    assert vid(team, "render", "--no-helpers") == 1
    assert "record the voice again" in out_of(capsys)[1]


def test_make_status_and_a_new_make(team, standin, capsys):
    project, copy = team
    assert vid(team, "make", "--status") == 1 and "there is no make yet" in out_of(capsys)[1]
    approved(team, capsys)
    assert vid(team, "make") == 0              # continues the newest make: the script is approved, so the moments are built
    out = out_of(capsys)[0].splitlines()
    first = make.newest(copy)
    assert out[0] == f"make {first.name}" and any(x.startswith("  moments  done") for x in out) and any("picks    done" in x for x in out)
    assert [x.split()[0] for x in out[1:]] == list(make.STEPS)
    assert vid(team, "make", "--new") == 0
    assert make.newest(copy) != first and len(list(make.makes_dir(copy).iterdir())) == 2
