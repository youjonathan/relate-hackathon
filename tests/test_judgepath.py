"""The judge's path (switch `judge_path`, docs/judge-path.md): `python -m gatekeeper.judgepath` makes a Clipboard
project from `templates/clipboard/` and plays the saved example into a team copy of its own, and the page server
answers `GET /api/judge` and `POST /api/judge/tour-seen` for that copy. HOME is a temporary folder in every test, so
nothing is made in `~/.local/share/relate-hackathon/`; no test starts `claude`."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper import assistant, desktop, judgepath, pageserver, switches
from test_talk_routes import Live

REPO = judgepath.REPO
ENV_KEYS = ("RELATE_SWITCHES_ON",)


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """One judge project made end to end in a temporary HOME: (home folder, answer)."""
    home = tmp_path_factory.mktemp("judge-home")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("HOME", str(home))
        mp.delenv("RELATE_SWITCHES_ON", raising=False)
        mp.setattr(judgepath, "claude_found", lambda: False)
        answer = judgepath.make(home / "All-Nighter Clipboard")
        listed = desktop.homes()
    return home, answer, listed


def test_the_switch_is_shipped_on():
    assert json.loads(switches.FILE.read_text(encoding="utf-8"))["judge_path"] is True


def test_the_default_folder_is_all_nighter_clipboard_in_the_home_folder(tmp_path):
    assert judgepath.default_folder(tmp_path) == tmp_path / "All-Nighter Clipboard"


def test_make_copies_the_template_makes_one_commit_and_plays_the_example(made):
    home, answer, _ = made
    assert answer["ok"] is True, answer
    project = home / "All-Nighter Clipboard"
    assert answer["project"] == str(project)
    for name in ("App.tsx", "clipboard.py", "README.md", "dist/index.html", "demo-tests/tests.toml"):
        assert (project / name).is_file(), name
    assert not (project / "node_modules").exists()
    log = subprocess.run(["git", "log", "--oneline"], cwd=project, capture_output=True, text=True, check=True).stdout
    assert len(log.strip().splitlines()) == 1
    assert subprocess.run(["git", "status", "--porcelain"], cwd=project, capture_output=True, text=True).stdout == ""
    copy = home / ".local" / "share" / "relate-hackathon" / answer["home"].rsplit("/", 1)[1] / "copy"
    assert answer["copy_dir"] == str(copy) and (copy / "copy.toml").is_file()
    assert not (copy.parent / judgepath.PLAYED).exists()
    assert answer["home"].rsplit("/", 1)[1].startswith("judge-All-Nighter-Clipboard-")
    state = json.loads((copy.parent / "start.json").read_text())
    assert state["judge"] is True and state["person"] == judgepath.PERSON == "judge" and state["project"] == str(project)
    assert json.loads((copy.parent / "judge.json").read_text())["tour_seen"] is False
    assert not list(copy.glob("keys/*.key"))   # a played copy holds no private key


def test_the_app_finds_it_as_a_judge_home_apart_from_starts_own(made):
    home, answer, listed = made
    assert [h["kind"] for h in listed] == ["judge"]
    assert listed[0]["copy_dir"] == answer["copy_dir"] and listed[0]["person"] == "judge" and listed[0]["port"] is None
    with pytest.MonkeyPatch.context() as mp:   # a later ./start in the same folder makes its own home, never this one
        mp.setenv("HOME", str(home))
        from gatekeeper.start import default_home
        assert default_home(home / "All-Nighter Clipboard").parent == judgepath.home_for(home / "All-Nighter Clipboard").parent
        assert default_home(home / "All-Nighter Clipboard") != judgepath.home_for(home / "All-Nighter Clipboard")


def test_claude_code_missing_is_a_note_with_its_one_step_not_a_stop(made):
    _, answer, _ = made
    assert answer["notes"] == [judgepath.item("no_claude")]
    assert "curl -fsSL https://claude.ai/install.sh | bash" in answer["notes"][0]["fix"]


def test_a_folder_that_exists_is_refused_in_plain_words(made):
    home, _, _ = made
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("HOME", str(home))
        again = judgepath.make(home / "All-Nighter Clipboard")
    assert again["ok"] is False
    lines = [p["line"] for p in again["problems"]]
    assert f"There is already something at {home / 'All-Nighter Clipboard'}." in lines
    assert all(p["fix"] for p in again["problems"])


@pytest.fixture
def fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    monkeypatch.setattr(judgepath, "claude_found", lambda: True)
    return tmp_path


def test_no_git_stops_with_the_one_step_and_makes_nothing(fresh, monkeypatch):
    monkeypatch.setattr(judgepath, "git_works", lambda: False)
    answer = judgepath.make(fresh / "Clip")
    assert answer == {"ok": False, "problems": [judgepath.item("no_git")], "notes": []}
    assert "xcode-select --install" in answer["problems"][0]["fix"]
    assert not (fresh / "Clip").exists() and not (fresh / ".local").exists()


def test_a_folder_whose_parent_is_missing_or_not_a_full_path_is_refused(fresh):
    assert judgepath.check(fresh / "nowhere" / "Clip")["problems"] == [judgepath.item("no_parent", parent=fresh / "nowhere")]
    assert judgepath.check("relative/Clip")["problems"] == [judgepath.item("not_absolute")]


def test_a_failed_play_removes_what_was_made(fresh, monkeypatch):
    def broken(home):
        raise judgepath.JudgeError("play_failed")
    monkeypatch.setattr(judgepath, "play_example", broken)
    answer = judgepath.make(fresh / "Clip")
    assert answer["ok"] is False and answer["problems"] == [judgepath.item("play_failed", folder=fresh / "Clip")]
    assert not (fresh / "Clip").exists() and not judgepath.home_for(fresh / "Clip").exists()


def test_switched_off_it_makes_nothing(fresh, judge_path_off):
    answer = judgepath.make(fresh / "Clip")
    assert answer["problems"] == [judgepath.item("switched_off")]
    assert not (fresh / "Clip").exists()


def test_the_command_line_prints_one_json_answer_and_never_a_trace(fresh):
    env = {"HOME": str(fresh), "PYTHONPATH": str(REPO / "src"), "DO_NOT_TRACK": "1", "PATH": "/usr/bin:/bin"}
    out = subprocess.run([sys.executable, "-m", "gatekeeper.judgepath", "check", "relative"], capture_output=True, text=True, env=env, cwd=REPO)
    assert out.returncode == 0 and json.loads(out.stdout)["problems"] == [judgepath.item("not_absolute")]
    out = subprocess.run([sys.executable, "-m", "gatekeeper.judgepath", "default"], capture_output=True, text=True, env=env, cwd=REPO)
    assert json.loads(out.stdout) == {"folder": str(fresh / "All-Nighter Clipboard")}
    out = subprocess.run([sys.executable, "-m", "gatekeeper.judgepath"], capture_output=True, text=True, env=env, cwd=REPO)
    assert out.returncode == 2 and "Traceback" not in out.stderr


def test_every_line_and_fix_is_plain_and_marked_stand_in():
    text = " ".join(" ".join(pair) for pair in judgepath.WORDS.values())
    assert "Traceback" not in text
    source = (REPO / "src" / "gatekeeper" / "judgepath.py").read_text(encoding="utf-8")
    assert source.count("stand-in words (picks page)") >= len(judgepath.WORDS)


# ---- the page server ------------------------------------------------------------------------------------------------

def test_the_routes_are_listed():
    assert "/api/judge" in pageserver.ADDRESSES and "/api/judge/tour-seen" in pageserver.WRITE_ADDRESSES
    assert pageserver.APP_FILES["tour.js"] == "text/javascript"
    assert '<script src="/app/tour.js"></script>' in (pageserver.APP_DIR / "index.html").read_text(encoding="utf-8")


def test_on_a_judge_copy_the_page_reads_the_mark_and_marks_the_tour_seen_once(made, monkeypatch):
    _, answer, _ = made
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    page = Live(answer["copy_dir"], person=None)
    try:
        code, got = page.get("/api/judge")
        assert code == 200
        assert got == {"judge": True, "tour_seen": False, "mark": "From the example's story", "notes": [judgepath.item("no_claude")]}
        assert page.get("/app/tour.js")[0] == 200
        assert page.request("POST", "/api/judge/tour-seen", {})[:2] == (200, {"ok": True})
        assert page.get("/api/judge")[1]["tour_seen"] is True
    finally:
        page.stop()
        judgepath._judge_file(answer["copy_dir"]).write_text(json.dumps({"tour_seen": False, "notes": answer["notes"]}))


def test_the_judge_is_a_person_of_their_own_in_their_copy(made, monkeypatch):
    """Talk answers for `judge` as for anyone: the plain Claude Code line (never the developer line), the dock says who sees it,
    the laptop is the judge's own; and the copy holds no key and no slip for the judge."""
    from gatekeeper import talkchat
    _, answer, _ = made
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(assistant, "connected", lambda: False)   # no Claude Code, no key
    copy = Path(answer["copy_dir"])
    page = Live(copy, person=judgepath.PERSON)
    try:
        code, got = page.get("/api/talk/chat")
        assert code == 200 and got["person"] == "judge" and got["can_ask"] is False
        assert got["cannot_ask"] == talkchat.NO_KEY and got["cannot_ask"].startswith("Talk needs Claude Code on this laptop.")
        assert "--person" not in got["cannot_ask"] and got["team"]["who"] == "Judge sees this"
        assert page.get("/api/copies")[1]["laptop"] == "judge" and page.get("/api/copies")[1]["person"] == "judge"
    finally:
        page.stop()
    assert not list(copy.glob("keys/*")) and not list(copy.glob("slips/judge*"))   # nothing signs for the judge


def test_on_any_other_copy_there_is_no_judge_laptop_and_no_judge_in_who_sees_it(tmp_path):
    from test_talk_routes import played_until, AFTER_JONATHAN_BEFORE_MATTHEW
    copy = played_until(tmp_path / "x", AFTER_JONATHAN_BEFORE_MATTHEW)
    page = Live(copy, person="jonathan")
    try:
        assert "laptop" not in page.get("/api/copies")[1]
        assert "Judge" not in page.get("/api/talk/chat")[1]["team"]["who"]
    finally:
        page.stop()


def test_on_any_other_copy_it_says_not_a_judge_and_writes_nothing(tmp_path):
    from test_talk_routes import played_until, AFTER_JONATHAN_BEFORE_MATTHEW
    copy = played_until(tmp_path / "x", AFTER_JONATHAN_BEFORE_MATTHEW)
    page = Live(copy, person=None)
    try:
        assert page.get("/api/judge") == (200, {"judge": False})
        assert page.request("POST", "/api/judge/tour-seen", {})[0] == 404
        assert not (copy.parent / judgepath.JUDGE_FILE).exists()
    finally:
        page.stop()


def test_off_the_routes_answer_like_unknown_addresses(made, judge_path_off):
    _, answer, _ = made
    page = Live(answer["copy_dir"], person=None)
    try:
        got, want = page.request("GET", "/api/judge"), page.request("GET", "/api/nothing-here")
        assert got[0] == want[0] == 404 and got[2] == want[2]
        assert page.request("POST", "/api/judge/tour-seen", {})[0] == page.request("POST", "/api/nothing-here", {})[0]
        assert json.loads(judgepath._judge_file(answer["copy_dir"]).read_text())["tour_seen"] is False
    finally:
        page.stop()
