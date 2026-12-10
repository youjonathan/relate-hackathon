"""tools/video-check/modal_real.py, with a stand-in `modal` (no network, no Modal call, no token, no helper): the arguments, the
refusal with no token, that no argument list the tool builds holds the token, the evidence listing, the scrub and the notes file."""

import importlib.util
import sys
from pathlib import Path
from unittest import mock

import pytest

from test_video_check import no_real_claude  # noqa: F401  (autouse: no test here may start a real claude)

REPO = Path(__file__).resolve().parent.parent

_fake = mock.MagicMock()
_fake.is_local.return_value = False   # no staging folder, no git call at import
_real = sys.modules.get("modal")
sys.modules["modal"] = _fake
try:
    spec = importlib.util.spec_from_file_location("video_modal_real", REPO / "tools" / "video-check" / "modal_real.py")
    mr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mr)
finally:
    if _real is None:
        del sys.modules["modal"]
    else:
        sys.modules["modal"] = _real

TOKEN = "sk-ant-oat01-" + "A1b2C3d4" * 6


def test_a_check_needs_its_video_and_an_out_folder(tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    mr.check_args("check", str(video), "", str(tmp_path / "ev"))   # fine
    with pytest.raises(mr.ProofError, match="--out"):
        mr.check_args("check", str(video), "", "")
    with pytest.raises(mr.ProofError, match="--video"):
        mr.check_args("check", "", "", "ev")
    with pytest.raises(mr.ProofError, match="not a file"):
        mr.check_args("check", str(tmp_path / "none.mp4"), "", "ev")
    with pytest.raises(mr.ProofError, match="transcript"):
        mr.check_args("check", str(video), str(tmp_path / "none.srt"), "ev")


def test_a_make_takes_no_video_and_a_case_is_check_or_make(tmp_path):
    mr.check_args("make", "", "", "ev", True)
    with pytest.raises(mr.ProofError, match="belong to --case check"):
        mr.check_args("make", "v.mp4", "", "ev")
    with pytest.raises(mr.ProofError, match="check or make"):
        mr.check_args("film", "", "", "ev")
    with pytest.raises(mr.ProofError, match="more than 0"):
        mr.check_args("make", "", "", "ev", False, -1)


def test_no_token_stored_is_refused_in_one_plain_line_and_stand_in_reads_none():
    reads = []
    with pytest.raises(mr.ProofError) as e:
        mr.token_for(False, lambda: reads.append(1) or None)
    assert "\n" not in str(e.value) and "Keychain" in str(e.value) and "--stand-in" in str(e.value)
    assert mr.token_for(True, lambda: pytest.fail("stand-in must not read the Keychain")) == ""
    assert mr.token_for(False, lambda: TOKEN) == TOKEN and reads == [1]


def test_no_argument_list_the_tool_builds_holds_the_token(tmp_path):
    lists = []
    for stand_in in (False, True):
        claude = mr.claude_command(stand_in)
        lists.append(mr.video_argv("check", tmp_path / "copy", tmp_path / "p", "--file", "v.mp4", *mr.helper_flags(claude, mr.CAP_USD)))
        lists.append(mr.video_argv("render", tmp_path / "copy", tmp_path / "p", "--first-options", *mr.helper_flags(claude, mr.MAKE_CAP_USD)))
    assert mr.claude_command(True) == mr.claude_command(False) == mr.RECORDER
    assert mr.target_of(True).endswith("tests/video_standin.py") and mr.target_of(False) == "/usr/local/bin/claude"
    assert TOKEN not in mr.recorder_text(mr.target_of(False)) and "/out/prompts" in mr.recorder_text("x") and "exec x" in mr.recorder_text("x")
    for argv in lists:
        assert not any(TOKEN in a or "oat01" in a for a in argv)
    assert TOKEN not in mr.WRAPPER and "cat " + mr.TOKEN_FILE in mr.WRAPPER   # the wrapper reads the file; the token is not in it
    assert "-p" not in lists[0] and "--bare" not in mr.WRAPPER


def test_the_make_caps_add_up_to_five_dollars():
    assert mr.MAKE_CAP_USD * 2 <= 5 and mr.CAP_USD == 3.0 and mr.MINUTES == 10


def test_the_evidence_listing_is_sorted_relative_and_has_sizes(tmp_path):
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "z.txt").write_text("abc")
    (tmp_path / "a.txt").write_text("")
    assert mr.list_out(tmp_path) == [("a.txt", 0), ("b/z.txt", 3)]


def test_the_scrub_removes_the_token_from_text_and_binary_files(tmp_path):
    (tmp_path / "log.txt").write_text(f"x {TOKEN} y")
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "bin").write_bytes(b"\x00" + TOKEN.encode() + b"\xff")
    (tmp_path / "clean.txt").write_text("fine")
    assert sorted(mr.scrub(tmp_path, TOKEN)) == ["d/bin", "log.txt"]
    assert TOKEN not in (tmp_path / "log.txt").read_text() and TOKEN.encode() not in (tmp_path / "d" / "bin").read_bytes()
    assert mr.scrub(tmp_path, "") == []


def test_notes_file_has_one_line_each_and_result_lines_say_pass_or_fail():
    report = {"notes": [{"at": 41.2, "rule": "R14", "says": "the words", "frame": "t=0041.00.jpg", "by": "code"},
                        {"at": 5, "rule": "R1", "says": "x", "frame": "sheet-0001-0004.jpg", "by": "helper"}]}
    assert mr.notes_md(report) == "0:41  R14  the words  (t=0041.00.jpg)\n0:05  R1  x  (sheet-0001-0004.jpg)\n"
    assert mr.notes_md({"notes": []}) == ""
    assert mr.result_line("check", True, {"notes": 2, "cost": 0.0}) == 'check PASS {"cost": 0.0, "notes": 2}'
    assert mr.result_line("make", False, "no cut") == "make FAIL no cut"


def test_the_parts_proof_is_valid_python_and_names_every_template():
    compile(mr.PARTS, "parts", "exec")
    for name in ("screen", "screen-tilt", "split", "words", "ending", "plain"):
        assert f'"{name}"' in mr.PARTS
