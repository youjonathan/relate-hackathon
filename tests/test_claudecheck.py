"""The Claude Code check (src/gatekeeper/claudecheck.py, docs/app-setup.md) and Talk's sign-in answer that follows it.

No real `claude` ever runs: the HOME is a temporary folder, the PATH holds no Claude Code, and each "Claude Code" here is a
small shell script written into the temporary folder that answers `auth status` like the real command (JSON with `loggedIn`,
exit 0 when signed in and 1 when not) and nothing else.
"""

import json
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from gatekeeper import claudecheck, claudecode

ROOT = Path(__file__).resolve().parent.parent
SIGNED_IN = '#!/bin/sh\nif [ "$1 $2" = "auth status" ]; then echo \'{"loggedIn": true, "authMethod": "claude.ai"}\'; exit 0; fi\nexit 2\n'
NOT_SIGNED_IN = '#!/bin/sh\nif [ "$1 $2" = "auth status" ]; then echo \'{"loggedIn": false, "authMethod": "none"}\'; exit 1; fi\nexit 2\n'
OLD_CLAUDE_CODE = "#!/bin/sh\necho 'error: unknown command auth' >&2\nexit 1\n"   # no `auth status` at all
GARBAGE = "#!/bin/sh\necho 'a line of words, not json'\nexit 0\n"
HANGS = "#!/bin/sh\nexec sleep 60\n"
INSTALL_WORDS = "Claude Code isn't installed. Open Terminal and paste this line"
SIGNIN_WORDS = "Claude Code is installed but not signed in. Open Terminal, type `claude` and sign in once"


def program(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.fixture
def lone(monkeypatch, tmp_path):
    """No Claude Code anywhere: a temporary HOME, a PATH with nothing of ours, no override, no absolute install place."""
    home = tmp_path / "home"
    home.mkdir()
    empty = tmp_path / "emptybin"
    empty.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", str(empty))
    for name in (claudecode.COMMAND_ENV, "RELATE_CREW_CLAUDE", "NPM_CONFIG_PREFIX", "USERPROFILE", "APPDATA"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(claudecode, "INSTALL_PLACES", ("~/.local/bin/claude", "~/.claude/local/claude",
                                                       str(tmp_path / "opt-homebrew-bin" / "claude"), str(tmp_path / "usr-local-bin" / "claude")))
    claudecode._reset()
    yield home
    claudecode._reset()


# ---- installed or not --------------------------------------------------------------------------------------------

def test_nothing_installed_says_so_with_the_install_words(lone):
    r = claudecheck.check()
    assert r == {"installed": False, "path": None, "signed_in": False, "step": "install", "line": INSTALL_WORDS}
    assert claudecheck.INSTALL_LINE == "curl -fsSL https://claude.ai/install.sh | bash"


def places(home: Path, tmp: Path) -> dict:
    """Every install place the check knows, as a path under the temporary HOME or folder, by name."""
    return {
        "native installer": home / ".local" / "bin" / "claude",
        "claude local": home / ".claude" / "local" / "claude",
        "homebrew (arm)": tmp / "opt-homebrew-bin" / "claude",
        "homebrew (intel)": tmp / "usr-local-bin" / "claude",
        "nvm": home / ".nvm" / "versions" / "node" / "v22.1.0" / "bin" / "claude",
        "fnm": home / ".local" / "share" / "fnm" / "node-versions" / "v22.1.0" / "installation" / "bin" / "claude",
        "fnm (macOS folder)": home / "Library" / "Application Support" / "fnm" / "node-versions" / "v22.1.0" / "installation" / "bin" / "claude",
        "volta": home / ".volta" / "bin" / "claude",
        "npm global folder": home / ".npm-global" / "bin" / "claude",
    }


@pytest.mark.parametrize("name", list(places(Path("h"), Path("t"))))
def test_every_install_place_is_found_and_asked_whether_it_is_signed_in(lone, tmp_path, name):
    where = program(places(lone, tmp_path)[name], SIGNED_IN)
    r = claudecheck.check()
    assert r["installed"] is True and r["path"] == str(where), name
    assert (r["signed_in"], r["step"]) == (True, "ready")


def test_npm_prefix_from_the_environment_and_from_npmrc(lone, tmp_path, monkeypatch):
    prefix = tmp_path / "myprefix"
    where = program(prefix / "bin" / "claude", SIGNED_IN)
    monkeypatch.setenv("NPM_CONFIG_PREFIX", str(prefix))
    assert claudecheck.check()["path"] == str(where)
    monkeypatch.delenv("NPM_CONFIG_PREFIX")
    assert claudecheck.check()["installed"] is False
    (lone / ".npmrc").write_text(f"# a comment\nprefix = {prefix}\n")
    assert claudecheck.check()["path"] == str(where)
    (lone / ".npmrc").write_text("prefix=${HOME}/viahome\n")
    via_home = program(lone / "viahome" / "bin" / "claude", NOT_SIGNED_IN)
    assert claudecheck.check()["path"] == str(via_home)


def test_the_windows_install_paths(lone, tmp_path, monkeypatch):
    profile, appdata = tmp_path / "winprofile", tmp_path / "winappdata"
    monkeypatch.setenv("USERPROFILE", str(profile))
    monkeypatch.setenv("APPDATA", str(appdata))
    exe = program(profile / ".local" / "bin" / "claude.exe", SIGNED_IN)
    assert claudecheck.check()["path"] == str(exe)
    exe.unlink()
    cmd = program(appdata / "npm" / "claude.cmd", SIGNED_IN)
    assert claudecheck.check()["path"] == str(cmd)


def test_the_path_is_searched_first(lone, tmp_path, monkeypatch):
    on_path = program(tmp_path / "pathbin" / "claude", SIGNED_IN)
    program(lone / ".local" / "bin" / "claude", NOT_SIGNED_IN)
    monkeypatch.setenv("PATH", str(on_path.parent))
    r = claudecheck.check()
    assert r["path"] == str(on_path) and r["signed_in"] is True


def test_a_file_that_is_not_a_program_is_not_claude_code(lone):
    place = program(lone / ".local" / "bin" / "claude", SIGNED_IN)
    place.chmod(0o644)
    assert claudecheck.check()["installed"] is False


def test_the_tests_override_names_the_program_and_a_missing_one_is_not_installed(lone, tmp_path, monkeypatch):
    where = program(tmp_path / "standin" / "claude", SIGNED_IN)
    monkeypatch.setenv(claudecode.COMMAND_ENV, str(where))
    assert claudecheck.check()["path"] == str(where)
    monkeypatch.setenv(claudecode.COMMAND_ENV, str(tmp_path / "standin" / "nothing-here"))
    r = claudecheck.check()
    assert (r["installed"], r["step"], r["line"]) == (False, "install", INSTALL_WORDS)


# ---- signed in or not --------------------------------------------------------------------------------------------

def test_installed_and_signed_in(lone):
    program(lone / ".local" / "bin" / "claude", SIGNED_IN)
    r = claudecheck.check()
    assert (r["signed_in"], r["step"]) == (True, "ready")


def test_installed_but_not_signed_in_gets_the_sign_in_words(lone):
    program(lone / ".local" / "bin" / "claude", NOT_SIGNED_IN)
    r = claudecheck.check()
    assert (r["installed"], r["signed_in"], r["step"], r["line"]) == (True, False, "signin", SIGNIN_WORDS)


@pytest.mark.parametrize("text", [OLD_CLAUDE_CODE, GARBAGE, "#!/bin/sh\nexit 0\n"])
def test_a_missing_or_unclear_status_command_falls_back_to_not_signed_in(lone, text):
    program(lone / ".local" / "bin" / "claude", text)
    r = claudecheck.check()
    assert (r["installed"], r["signed_in"], r["step"]) == (True, False, "signin")


def test_a_status_command_that_hangs_ends_at_the_time_limit(lone, monkeypatch):
    program(lone / ".local" / "bin" / "claude", HANGS)
    monkeypatch.setattr(claudecheck, "STATUS_LIMIT", 1)
    start = time.monotonic()
    r = claudecheck.check()
    assert time.monotonic() - start < 10
    assert (r["installed"], r["signed_in"]) == (True, False)


def test_the_real_limit_is_short():
    assert 0 < claudecheck.STATUS_LIMIT <= 15


def test_the_check_asks_only_the_status_command_and_never_runs_a_model(lone, tmp_path):
    log = tmp_path / "calls.txt"
    program(lone / ".local" / "bin" / "claude", f'#!/bin/sh\necho "$*" >> {log}\necho \'{{"loggedIn": true}}\'\n')
    claudecheck.check()
    assert log.read_text().splitlines() == ["auth status"]


def test_the_command_prints_one_json_line_with_the_five_fields(lone, tmp_path):
    program(lone / ".local" / "bin" / "claude", NOT_SIGNED_IN)
    env = {"HOME": str(lone), "PATH": str(tmp_path / "emptybin"), "PYTHONPATH": str(ROOT / "src")}
    out = subprocess.run([sys.executable, "-m", "gatekeeper.claudecheck"], capture_output=True, text=True, env=env, cwd=tmp_path)
    assert out.returncode == 0, out.stderr
    assert len(out.stdout.splitlines()) == 1
    got = json.loads(out.stdout)
    assert sorted(got) == ["installed", "line", "path", "signed_in", "step"]
    assert got["step"] == "signin" and got["path"] == str(lone / ".local" / "bin" / "claude")


# ---- Talk follows the same check -----------------------------------------------------------------------------------

def test_a_person_who_has_just_signed_in_is_not_told_to_sign_in(lone, tmp_path, monkeypatch):
    flag = tmp_path / "signed-in-now"
    program(lone / ".local" / "bin" / "claude",
            f'#!/bin/sh\nif [ -e {flag} ]; then echo \'{{"loggedIn": true}}\'; exit 0; fi\necho \'{{"loggedIn": false}}\'; exit 1\n')
    claudecode.enable()
    assert claudecode.signed_in() is False               # the first check says not signed in
    flag.write_text("")                                  # the person signs in
    assert claudecode.signed_in() is False               # a moment later the "no" is still trusted: no new check yet
    monkeypatch.setattr(claudecode, "_checked_at", time.monotonic() - claudecode.RECHECK_AFTER - 1)
    assert claudecode.signed_in() is True                # an older "no" is asked again before it is said
    assert claudecode.signed_in() is True


def test_talk_and_the_screen_share_one_status_check(lone):
    program(lone / ".local" / "bin" / "claude", SIGNED_IN)
    cmd = claudecode.command()
    assert claudecode.auth_signed_in(cmd) is True and claudecheck.check()["signed_in"] is True
    program(lone / ".local" / "bin" / "claude", NOT_SIGNED_IN)
    assert claudecode.auth_signed_in(cmd) is False and claudecheck.check()["signed_in"] is False
