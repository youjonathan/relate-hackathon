"""The lines each sign-in carries (switch `signin_lines`, docs/work-list.md "Lines per sign-in"): `stop_new_at`,
`give_back_at` and `starts` in the laptop's own `signins.json`, their checks and command line, `line_state`,
`read_now`, and `up` writing `near` at the stop-new line. Stand-in status files and rollouts only: no real
`~/.claude` or `~/.codex` is read and nothing reaches a model."""

import json
import os
from datetime import datetime, timezone

import pytest

from gatekeeper import room, signins, switches
from test_room_read import NOW, codex_event, codex_file, hours, status
from test_work_list_room import SIGNIN_ROOMS, graph, readers, sign_ins, tick, world  # noqa: F401  (fixtures)


def write_file(home, entries):
    home.mkdir(parents=True, exist_ok=True)
    (home / signins.FILE_NAME).write_text(json.dumps(entries))


def entry(folder, **more):
    return {"tool": "claude", "label": "personal", "folder": str(folder), **more}


# ---- the numbers in the file ----------------------------------------------------------------------

def test_an_old_entry_gets_the_defaults(tmp_path):
    write_file(tmp_path / "home", [entry(tmp_path)])
    got = signins.load(tmp_path / "home")[0]
    assert (got["helpers"], got["stop_new_at"], got["give_back_at"], got["starts"]) == (1, 85, 95, 2)
    assert (signins.STOP_NEW_AT, signins.GIVE_BACK_AT, signins.STARTS, signins.STAGGER_MINUTES) == (85, 95, 2, 10)


def test_the_numbers_in_the_file_are_kept(tmp_path):
    write_file(tmp_path / "home", [entry(tmp_path, stop_new_at=70, give_back_at=90, starts=3)])
    got = signins.load(tmp_path / "home")[0]
    assert (got["stop_new_at"], got["give_back_at"], got["starts"]) == (70, 90, 3)


@pytest.mark.parametrize("more, line", [
    ({"stop_new_at": 0}, signins.BAD_STOP_NEW), ({"stop_new_at": 95}, signins.BAD_STOP_NEW),
    ({"stop_new_at": 96}, signins.BAD_STOP_NEW), ({"stop_new_at": True}, signins.BAD_STOP_NEW),
    ({"stop_new_at": 80.5}, signins.BAD_STOP_NEW), ({"stop_new_at": "80"}, signins.BAD_STOP_NEW),
    ({"give_back_at": 101}, signins.BAD_GIVE_BACK), ({"give_back_at": True}, signins.BAD_GIVE_BACK),
    ({"give_back_at": "95"}, signins.BAD_GIVE_BACK), ({"give_back_at": 85}, signins.BAD_STOP_NEW),
    ({"starts": 0}, signins.BAD_STARTS), ({"starts": 9}, signins.BAD_STARTS), ({"starts": True}, signins.BAD_STARTS),
    ({"starts": 1.5}, signins.BAD_STARTS)])
def test_a_bad_number_is_one_plain_line(tmp_path, more, line):
    write_file(tmp_path / "home", [entry(tmp_path, **more)])
    with pytest.raises(signins.SignInError) as e:
        signins.load(tmp_path / "home")
    assert str(e.value) == f"Entry 1 of signins.json: {line}" and "\n" not in str(e.value)


def test_a_line_of_100_and_a_stop_line_of_99_are_allowed(tmp_path):
    write_file(tmp_path / "home", [entry(tmp_path, stop_new_at=99, give_back_at=100, starts=8)])
    assert signins.load(tmp_path / "home")[0]["give_back_at"] == 100


def test_add_takes_the_numbers_and_refuses_bad_ones(tmp_path):
    home = tmp_path / "home"
    got = signins.add(home, "claude", "school", str(tmp_path), stop_new_at=60, give_back_at=80, starts=1)
    assert (got["stop_new_at"], got["give_back_at"], got["starts"]) == (60, 80, 1)
    assert signins.load(home)[0] == got
    with pytest.raises(signins.SignInError, match="give-back"):
        signins.add(home, "claude", "other", str(tmp_path), give_back_at=101)
    assert len(signins.load(home)) == 1


# ---- the command line -------------------------------------------------------------------------------

def test_the_command_line_adds_sets_and_lists(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "signin_lines,work_list")
    home = str(tmp_path / "home")
    assert signins.main(["add", "--home", home, "--tool", "claude", "--label", "school", "--folder", str(tmp_path),
                         "--stop-new-at", "70", "--give-back-at", "90", "--starts", "3"]) == 0
    assert "takes nothing new at 70%, gives back at 90%" in capsys.readouterr().out
    assert signins.main(["set", "--home", home, "--tool", "claude", "--label", "school", "--give-back-at", "80"]) == 0
    assert "takes nothing new at 70%, gives back at 80%" in capsys.readouterr().out
    got = signins.load(home)[0]
    assert (got["stop_new_at"], got["give_back_at"], got["starts"]) == (70, 80, 3)
    assert oct(os.stat(os.path.join(home, "signins.json")).st_mode & 0o777) == "0o600"
    assert signins.main(["list", "--home", home]) == 0
    assert "takes nothing new at 70%, gives back at 80%" in capsys.readouterr().out


def test_set_refuses_an_unknown_sign_in_and_a_bad_number_in_one_line(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "signin_lines,work_list")
    home = str(tmp_path / "home")
    signins.add(home, "claude", "school", str(tmp_path))
    assert signins.main(["set", "--home", home, "--tool", "codex", "--label", "work", "--starts", "1"]) == 1
    err = capsys.readouterr().err
    assert err == "error: This laptop has no codex sign-in called work.\n"
    assert signins.main(["set", "--home", home, "--tool", "claude", "--label", "school", "--stop-new-at", "99"]) == 1
    assert len(capsys.readouterr().err.strip().splitlines()) == 1
    assert signins.load(home)[0]["stop_new_at"] == 85   # nothing changed


# ---- line_state ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("used, state", [(0, "room"), (84, "room"), (85, "stop_new"), (94, "stop_new"), (95, "give_back"),
                                         (100, "give_back")])
def test_line_state_by_percent_used(used, state):
    assert signins.line_state({"reading": "room", "left": 100 - used}, {"stop_new_at": 85, "give_back_at": 95}) == state


def test_line_state_with_no_reading_is_unknown():
    e = {"stop_new_at": 85, "give_back_at": 95}
    assert signins.line_state({"reading": "unknown", "left": None}, e) == "unknown"
    assert signins.line_state({"reading": "unknown", "left": 10}, e) == "unknown"
    assert signins.line_state({"reading": "room", "left": None}, e) == "unknown"


def test_line_state_uses_the_entrys_own_lines():
    assert signins.line_state({"reading": "room", "left": 40}, {"stop_new_at": 60, "give_back_at": 70}) == "stop_new"
    assert signins.line_state({"reading": "room", "left": 40}, {}) == "room"   # the defaults


def test_the_words():
    assert signins.lines_text({"stop_new_at": 85, "give_back_at": 95}) == "takes nothing new at 85%, gives back at 95%"
    assert "no room reading" in signins.NO_READING_LINE.format(tool="claude", label="school")


# ---- the switches --------------------------------------------------------------------------------------

def test_the_switch_is_off_in_the_file_and_the_lines_need_work_list(monkeypatch, tmp_path):
    assert json.loads(switches.FILE.read_text(encoding="utf-8"))["signin_lines"] is False
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    assert signins.lines_on(tmp_path) is False and signins.readings_on(tmp_path) is False
    monkeypatch.setenv("RELATE_SWITCHES_ON", "signin_lines")
    assert signins.lines_on(tmp_path) is True and signins.readings_on(tmp_path) is False
    monkeypatch.setenv("RELATE_SWITCHES_ON", "signin_lines,room")
    assert signins.readings_on(tmp_path) is True


# ---- read_now ----------------------------------------------------------------------------------------------

def test_read_now_reads_codex_rollouts(tmp_path):
    codex_file(tmp_path, "a", [codex_event(hours(-1), (30, hours(2)))], age_hours=1)
    got = signins.read_now({"tool": "codex", "label": "work", "folder": str(tmp_path)}, tmp_path, None, NOW, False)
    assert (got["tool"], got["reading"], got["left"]) == ("codex", "room", 70)


def test_read_now_claude_uses_the_status_file_only_for_the_only_claude_sign_in(tmp_path):
    copy = tmp_path / "copy"
    copy.mkdir()
    status(copy, (25, hours(3))).replace(room.status_file(copy))
    e = {"tool": "claude", "label": "personal", "folder": str(tmp_path / "cfg")}
    one = signins.read_now(e, copy, tmp_path / "proj", NOW, True)
    assert (one["reading"], one["left"]) == ("room", 75)
    several = signins.read_now(e, copy, tmp_path / "proj", NOW, False)
    assert (several["reading"], several["left"]) == ("unknown", None)


def test_read_now_opencode_and_a_failing_reader_are_unknown_and_never_raise(tmp_path, monkeypatch):
    got = signins.read_now({"tool": "opencode", "label": "x", "folder": str(tmp_path)}, tmp_path, None, NOW, False)
    assert (got["reading"], got["left"]) == ("unknown", None)
    monkeypatch.setattr(room, "read_codex", lambda *a: 1 / 0)
    got = signins.read_now({"tool": "codex", "label": "x", "folder": str(tmp_path)}, tmp_path, None, NOW, False)
    assert got["reading"] == "unknown"


def test_transcripts_find_the_project_folders_and_none_without_a_project(tmp_path, monkeypatch):
    project = tmp_path / "proj"
    project.mkdir()
    name = "".join(c if c.isalnum() else "-" for c in str(project))
    (tmp_path / "cfg" / "projects" / name).mkdir(parents=True)
    (tmp_path / "cfg" / "projects" / (name + "-wt")).mkdir()
    assert signins.transcripts(project, str(tmp_path / "cfg")) == [str(tmp_path / "cfg" / "projects" / name),
                                                                    str(tmp_path / "cfg" / "projects" / (name + "-wt"))]
    monkeypatch.setattr("gatekeeper.hooks.find_folder", lambda *_: None)
    assert signins.transcripts(None, str(tmp_path / "cfg")) == []


# ---- up writes near at the stop-new line -----------------------------------------------------------------

def personal_reading(world, tmp_path, readers, left):  # noqa: F811
    folders = sign_ins(world, tmp_path, claude=("personal", "school"), codex=())
    readers.claude.update({str(folders[("claude", "personal")]): ("room", left), str(folders[("claude", "school")]): ("room", 90)})
    return folders


def test_with_the_lines_on_a_sign_in_at_its_stop_line_is_written_as_near(world, readers, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "room,work_list,signin_lines")
    personal_reading(world, tmp_path, readers, 20)   # 80 used: below the default 85, so room
    tick(world)
    assert {r["label"]: (r["reading"], r["left"]) for r in graph(world, SIGNIN_ROOMS)} == {"personal": ("room", "20"), "school": ("room", "90")}
    signins.change(world.laptop.parent, "claude", "personal", stop_new_at=75, give_back_at=95)
    tick(world)
    got = {r["label"]: (r["reading"], r["left"]) for r in graph(world, SIGNIN_ROOMS) if r["label"] == "personal"}
    assert got == {"personal": ("near", "20")}   # left stays the coarse value


def test_with_the_lines_off_the_reading_is_as_before(world, readers, tmp_path, monkeypatch):  # noqa: F811
    folders = personal_reading(world, tmp_path, readers, 20)
    signins.change(world.laptop.parent, "claude", "personal", stop_new_at=75)
    tick(world)
    assert {r["label"]: (r["reading"], r["left"]) for r in graph(world, SIGNIN_ROOMS)}["personal"] == ("room", "20")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list,signin_lines")   # room off: no reading is written at all
    assert signins.readings_on(world.laptop) is False
    assert folders


# ---- the command line with the switch off or on ---------------------------------------------------------

def test_with_the_switch_off_add_and_list_say_what_they_said_before_and_set_refuses(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    home = str(tmp_path / "home")
    assert signins.main(["add", "--home", home, "--tool", "claude", "--label", "school", "--folder", str(tmp_path)]) == 0
    assert capsys.readouterr().out == f"Added claude school: {tmp_path} (1 helpers).\n"
    assert signins.main(["list", "--home", home]) == 0
    assert capsys.readouterr().out == f"claude school: {tmp_path} (1 helpers)\n"
    assert signins.main(["set", "--home", home, "--tool", "claude", "--label", "school", "--starts", "3"]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == f"error: {signins.LINES_OFF}\n"
    assert "signin_lines" in signins.LINES_OFF and signins.load(home)[0]["starts"] == signins.STARTS   # nothing changed


def test_with_the_switch_on_the_lines_are_shown_and_set_works(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "signin_lines,work_list")
    home = str(tmp_path / "home")
    assert signins.main(["add", "--home", home, "--tool", "claude", "--label", "school", "--folder", str(tmp_path)]) == 0
    assert "takes nothing new at 85%, gives back at 95%" in capsys.readouterr().out
    assert signins.main(["set", "--home", home, "--tool", "claude", "--label", "school", "--starts", "3"]) == 0
    assert signins.main(["list", "--home", home]) == 0
    assert "gives back at 95%" in capsys.readouterr().out
