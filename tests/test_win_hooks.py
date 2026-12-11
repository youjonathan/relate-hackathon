"""The hooks on Windows (docs/hooks.md, "On Windows"): the shared install's Windows form, the committed command run
the way Claude Code runs it there (through Git Bash), the `.cmd` launcher, a local install's command, and a recorded
path's text.

The Windows-only tests run in the Windows job (they need Git for Windows); the others run everywhere, with
`oscompat.IS_WINDOWS` set by hand where the Windows branch is what is tested. The hook the launchers start is a
stand-in `gatekeeper.hooks` that prints what it was started with, so these show what the launcher did, not what the
hook decides (test_shared_hooks.py runs the real hook through the shell launcher)."""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from gatekeeper import hooks, launcher, launcher_win, oscompat

WINDOWS_ONLY = pytest.mark.skipif(os.name != "nt", reason="needs Windows and Git for Windows")
CLAUDE_CMD = '"$CLAUDE_PROJECT_DIR"/.relate-hook claude-code'
CLAUDE_PRE = CLAUDE_CMD + " pre-tool"
CLAUDE_WAIT = CLAUDE_CMD + " wait"
WIN_PY = r"C:\Users\pat\proj\.venv\Scripts\python.exe"
STAND_IN = '''import json, sys
if sys.argv[1:2] == ["wait"] and "--help" in sys.argv:
    sys.exit(0)
print(json.dumps({"argv": sys.argv[1:], "exe": sys.executable, "stdin": sys.stdin.read(),
                  "src": __file__, "program": __import__("os").environ.get("RELATE_PROGRAM"),
                  "kit": __import__("os").environ.get("RELATE_KIT_FILE")}))
'''


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def repo_in(tmp_path, name="repo"):
    repo = tmp_path / name
    repo.mkdir()
    git("init", "-q", "-b", "main", cwd=repo)
    copy = tmp_path / "copy"
    copy.mkdir(exist_ok=True)
    return repo.resolve(), copy.resolve()


def install(repo, copy, mode="tell"):
    return hooks.install_shared(repo, copy, "Pat", mode, False)


def stand_in_src(tmp_path):
    """A source folder with a `gatekeeper.hooks` that prints how it was started."""
    src = tmp_path / "standin-src"
    (src / "gatekeeper").mkdir(parents=True)
    (src / "gatekeeper" / "__init__.py").write_text("")
    (src / "gatekeeper" / "hooks.py").write_text(STAND_IN)
    return src


def point_kit_at(repo, src):
    """The clone's kit file with its source folder swapped for the stand-in (the one line that differs)."""
    kit = hooks.common_dir(repo) / launcher.KIT_NAME
    lines = [f"RELATE_SRC={hooks.kit_quote(str(src))}" if line.startswith("RELATE_SRC=") else line
             for line in kit.read_text(encoding="utf-8").splitlines()]
    kit.write_text("\n".join(lines) + "\n", encoding="utf-8")


def git_bash():
    """Git for Windows' own bash: `bash` on the path can be the Windows Subsystem for Linux launcher."""
    git_exe = shutil.which("git")
    found = Path(git_exe).parent.parent / "bin" / "bash.exe" if git_exe else None
    if found is None or not found.is_file():
        found = Path(r"C:\Program Files\Git\bin\bash.exe")
    assert found.is_file(), "Git for Windows is needed for these tests"
    return str(found)


def clean_env(**more):
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "DO_NOT_TRACK", "CLAUDE_PROJECT_DIR")}
    env.update(more)
    return env


# -- the committed files are the same on every laptop (any system) --

def test_the_cmd_text_reads_only_the_six_kit_names_and_starts_the_hook_the_shell_launcher_does():
    text = launcher_win.LAUNCHER_CMD
    assert launcher.KIT_NAME in text
    for name in launcher.KIT_NAMES:
        assert f'set "{name}="' in text  # each is cleared before the kit file is read
    names_set = set(re.findall(r'for %%n in \(([^)]*)\)', text)[0].split())
    assert names_set == set(launcher.KIT_NAMES)  # the only names a kit line may set
    assert "-m gatekeeper.hooks run --copy" in text and "-m gatekeeper.hooks wait --copy" in text
    assert "wait --help" in text  # the older-checkout question, as the shell launcher asks it
    assert "--via-shared" in text and "--program %program%" in text
    assert "RELATE_KIT_FILE=%kit%" in text
    assert "git rev-parse --git-common-dir" in text
    for private in (sys.executable, str(Path.home()), "C:\\Users"):
        assert private not in text
    assert launcher_win.cmd_bytes().count(b"\r\n") == text.count("\n") and b"\n" not in launcher_win.cmd_bytes().replace(b"\r\n", b"")


def test_the_shell_launcher_and_the_committed_commands_are_unchanged():
    assert launcher.LAUNCHER.startswith("#!/bin/sh\n")
    assert hooks.SHARED_CLAUDE_COMMAND == CLAUDE_CMD
    assert hooks.SHARED_CLAUDE_PRE_COMMAND == CLAUDE_PRE
    assert hooks.SHARED_CLAUDE_WAIT_COMMAND == CLAUDE_WAIT
    assert hooks.SHARED_CODEX_COMMAND == '"$(git rev-parse --show-toplevel)/.relate-hook" codex'


def test_hooks_py_takes_its_lock_and_its_replace_from_oscompat():
    source = (Path(hooks.__file__)).read_text(encoding="utf-8")
    assert not re.search(r"^\s*(import fcntl|from fcntl)", source, re.M) and "fcntl." not in source
    assert "os.replace(" not in source
    assert "oscompat.flock(" in source


def test_on_a_posix_system_the_shared_install_writes_no_windows_files(tmp_path):
    if oscompat.IS_WINDOWS:
        pytest.skip("POSIX only")
    repo, copy = repo_in(tmp_path)
    out = install(repo, copy)
    assert sorted(p.name for p in repo.iterdir() if p.name != ".git") == [".claude", ".gitattributes", ".relate-hook"]
    assert not (repo / ".relate-hook.cmd").exists()
    assert (repo / ".gitattributes").read_text() == ".relate-hook text eol=lf\n.relate-hook.cmd text eol=crlf\n"
    assert (repo / ".relate-hook").read_text() == launcher.LAUNCHER
    settings = str(hooks.SHARED_SETTINGS)
    assert any(f"commit these 3 files: .relate-hook, {settings}, .gitattributes" in line for line in out), out


def test_the_windows_shared_install_adds_the_cmd_and_the_line_end_rules(tmp_path, monkeypatch):
    monkeypatch.setattr(oscompat, "IS_WINDOWS", True)
    repo, copy = repo_in(tmp_path)
    (repo / ".gitattributes").write_text("*.png binary")  # a file of the project's own, no final newline
    out = install(repo, copy)
    assert (repo / ".relate-hook").read_bytes() == launcher.LAUNCHER.encode()
    assert (repo / ".relate-hook.cmd").read_bytes() == launcher_win.cmd_bytes()
    assert (repo / ".gitattributes").read_text() == "*.png binary\n.relate-hook text eol=lf\n.relate-hook.cmd text eol=crlf\n"
    assert any(f"commit these 4 files: .relate-hook, {hooks.SHARED_SETTINGS}, .relate-hook.cmd, .gitattributes" in line for line in out), out
    # the committed settings file is the same text as on a Mac
    assert json.loads((repo / ".claude/settings.json").read_text())["hooks"]["SessionStart"][0]["hooks"][0]["command"] == CLAUDE_CMD
    again = install(repo, copy)  # a second run changes nothing
    assert (repo / ".gitattributes").read_text().count("eol=lf") == 1
    assert not any("wrote .relate-hook" in line or "added" in line for line in again), again
    # a checkout that turned the launcher's line ends to CRLF is put right, and the uninstall still knows it
    (repo / ".relate-hook").write_bytes(launcher.LAUNCHER.replace("\n", "\r\n").encode())
    install(repo, copy)
    assert (repo / ".relate-hook").read_bytes() == launcher.LAUNCHER.encode()
    (repo / ".relate-hook").write_bytes(launcher.LAUNCHER.replace("\n", "\r\n").encode())
    gone = launcher_win.remove_extras(repo)
    assert gone == [f"{repo}: deleted .relate-hook.cmd"] and not (repo / ".relate-hook.cmd").exists()


def test_the_kit_file_holds_windows_paths_and_reads_back(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "executable", WIN_PY)
    repo, copy = repo_in(tmp_path)
    install(repo, copy)
    kit = hooks.common_dir(repo) / launcher.KIT_NAME
    assert f"RELATE_PY='{WIN_PY}'" in kit.read_text()
    assert hooks.read_kit(repo)["RELATE_PY"] == WIN_PY  # backslashes survive the quoting both ways


# -- a local install's command: Git Bash runs it, so single quotes round a path with backslashes --

def test_a_local_install_command_quotes_a_windows_python_for_the_shell_that_runs_it(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "executable", WIN_PY)
    command = hooks.hook_command(tmp_path / "copy", "tell", "Pat")
    assert f"'{WIN_PY}' -m gatekeeper.hooks run" in command
    words = shlex.split(command)  # what sh and Git Bash make of it
    assert words[words.index("-m") - 1] == WIN_PY
    wait = hooks.wait_command(tmp_path / "copy", "tell", "Pat")
    assert f"'{WIN_PY}' -m gatekeeper.hooks wait" in wait
    exec_words = shlex.split(wait.split("; exec env ")[1])
    assert exec_words[exec_words.index("-m") - 1] == WIN_PY


# -- a recorded path's text --

def changed(tmp_path, tool_input, tool="Write", cwd=None):
    folder = tmp_path / "work"
    folder.mkdir(exist_ok=True)
    run = SimpleNamespace(data={"tool_name": tool, "tool_input": tool_input}, codex=False, opencode=False,
                          cwd=Path(cwd or folder), folder=folder, state_dir=hooks.STATE_DIR)
    return hooks.Run.changed_paths(run), folder


def test_a_changed_path_is_recorded_as_it_always_was_on_posix(tmp_path):
    if oscompat.IS_WINDOWS:
        pytest.skip("POSIX only")
    (tmp_path / "work" / "sub").mkdir(parents=True)
    paths, folder = changed(tmp_path, {"file_path": str(tmp_path / "work" / "sub" / "x.txt")})
    assert paths == ["sub/x.txt"]
    paths, _ = changed(tmp_path, {"file_path": "sub/../y.txt"})  # a relative one is read from the call's folder
    assert paths == ["y.txt"]
    for outside in (str(tmp_path / "elsewhere.txt"), str(tmp_path / "work"), str(tmp_path / "work" / ".claude" / "relate-hooks" / "a.json")):
        assert changed(tmp_path, {"file_path": outside})[0] == []
    # the same text the old expression gave
    p = tmp_path / "work" / "sub" / "x.txt"
    assert oscompat.record_path(p, tmp_path / "work") == os.path.relpath(os.path.realpath(p), os.path.realpath(tmp_path / "work"))


@WINDOWS_ONLY
def test_a_changed_path_is_recorded_with_forward_slashes_on_windows(tmp_path):
    (tmp_path / "work" / "sub" / "deep").mkdir(parents=True)
    paths, folder = changed(tmp_path, {"file_path": str(folder_file(tmp_path, "sub", "deep", "x.txt"))})
    assert paths == ["sub/deep/x.txt"]
    paths, _ = changed(tmp_path, {"file_path": r"sub\deep\y.txt"})  # a relative path with backslashes
    assert paths == ["sub/deep/y.txt"]
    assert changed(tmp_path, {"file_path": str(tmp_path / "work" / ".claude" / "relate-hooks" / "a.json")})[0] == []  # our own state is still left out
    assert changed(tmp_path, {"file_path": str(tmp_path / "other.txt")})[0] == []


def folder_file(tmp_path, *parts):
    return tmp_path.joinpath("work", *parts)


# -- Windows only: the committed command and the launchers, run the way Claude Code runs them --

def committed_command(repo, event):
    data = json.loads((repo / ".claude" / "settings.json").read_text())
    return data["hooks"][event][0]["hooks"][0]["command"]


def run_claude_hook(repo, command, payload):
    """Claude Code on Windows runs the hook's command through Git Bash, with the project folder in the environment."""
    return subprocess.run([git_bash(), "-c", command], input=json.dumps(payload), capture_output=True, text=True,
                          cwd=repo, env=clean_env(CLAUDE_PROJECT_DIR=str(repo)), timeout=120)


@WINDOWS_ONLY
def test_the_shared_install_on_windows_writes_the_launchers_and_a_kit_with_windows_paths(tmp_path):
    repo, copy = repo_in(tmp_path)
    install(repo, copy)
    assert (repo / ".relate-hook").read_bytes() == launcher.LAUNCHER.encode()
    assert (repo / ".relate-hook.cmd").read_bytes() == launcher_win.cmd_bytes()
    assert ".relate-hook text eol=lf" in (repo / ".gitattributes").read_text()
    kit = hooks.read_kit(repo)
    assert re.match(r"^[A-Za-z]:\\", kit["RELATE_PY"]) and Path(kit["RELATE_PY"]).is_file()
    assert Path(kit["RELATE_PY"]).name.lower() == "python.exe" or Path(kit["RELATE_PY"]).suffix.lower() == ".exe"
    assert re.match(r"^[A-Za-z]:\\", kit["RELATE_SRC"]) and (Path(kit["RELATE_SRC"]) / "gatekeeper").is_dir()
    assert committed_command(repo, "SessionStart") == CLAUDE_CMD


@WINDOWS_ONLY
def test_a_hook_moment_through_the_committed_command_reaches_the_hook_with_the_kits_python(tmp_path):
    repo, copy = repo_in(tmp_path)
    install(repo, copy, "stop")
    point_kit_at(repo, stand_in_src(tmp_path))
    kit_py = hooks.read_kit(repo)["RELATE_PY"]
    payload = {"session_id": "s-1", "hook_event_name": "SessionStart", "cwd": str(repo)}
    ran = run_claude_hook(repo, committed_command(repo, "SessionStart"), payload)
    assert ran.returncode == 0 and ran.stderr == "", ran.stderr
    seen = json.loads(ran.stdout)
    assert seen["argv"][:1] == ["run"] and seen["argv"][seen["argv"].index("--mode") + 1] == "stop"
    assert seen["argv"][seen["argv"].index("--person") + 1] == "Pat" and seen["argv"][-2:] == ["--program", "claude-code"]
    assert os.path.normcase(os.path.realpath(seen["exe"])) == os.path.normcase(os.path.realpath(kit_py))
    assert json.loads(seen["stdin"]) == payload  # the hook's JSON went in untouched
    assert os.path.normcase(seen["src"]).startswith(os.path.normcase(str(tmp_path / "standin-src")))
    # the before-a-tool-call moment (in stop mode every tool goes through), and the waiting hook
    pre = run_claude_hook(repo, committed_command(repo, "PreToolUse"), {"session_id": "s-1", "tool_name": "Read"})
    assert pre.returncode == 0 and json.loads(pre.stdout)["argv"][0] == "run"
    wait = run_claude_hook(repo, CLAUDE_WAIT, payload)
    assert wait.returncode == 0 and json.loads(wait.stdout)["argv"][0] == "wait"
    assert os.path.normcase(os.path.realpath(json.loads(wait.stdout)["kit"])) == os.path.normcase(os.path.realpath(hooks.common_dir(repo) / launcher.KIT_NAME))
    # a clone with no kit file does nothing and says nothing
    (hooks.common_dir(repo) / launcher.KIT_NAME).unlink()
    quiet = run_claude_hook(repo, committed_command(repo, "SessionStart"), payload)
    assert (quiet.returncode, quiet.stdout, quiet.stderr) == (0, "", "")


@WINDOWS_ONLY
def test_the_cmd_launcher_starts_the_same_hook_from_cmd(tmp_path):
    repo, copy = repo_in(tmp_path)
    install(repo, copy, "tell")
    point_kit_at(repo, stand_in_src(tmp_path))
    payload = {"session_id": "s-2", "hook_event_name": "UserPromptSubmit", "cwd": str(repo)}
    launcher_cmd = str(repo / ".relate-hook.cmd")

    def run(*words, folder=repo):
        return subprocess.run(["cmd", "/c", launcher_cmd, *words], input=json.dumps(payload), capture_output=True, text=True,
                              cwd=folder, env=clean_env(), timeout=120)
    ran = run("claude-code")
    assert ran.returncode == 0 and ran.stderr == "", ran.stderr
    seen = json.loads(ran.stdout)
    assert seen["argv"][0] == "run" and seen["argv"][seen["argv"].index("--mode") + 1] == "tell" and json.loads(seen["stdin"]) == payload
    assert seen["argv"][-2:] == ["--program", "claude-code"]
    assert json.loads(run("codex").stdout)["argv"][-2:] == ["--program", "codex"]
    assert run("elsewhere").stdout == ""  # another program's name does nothing
    assert json.loads(run("claude-code", "wait").stdout)["argv"][0] == "wait"
    # local entries that work step the launcher aside (it passes --via-shared for the hook to decide)
    (repo / ".claude" / "settings.local.json").write_text('{"command": "py -m gatekeeper.hooks run"}')
    assert "--via-shared" in json.loads(run("claude-code").stdout)["argv"]
    # a python that is gone is said so on stderr and the moment ends 0
    kit = hooks.common_dir(repo) / launcher.KIT_NAME
    kit.write_text(re.sub(r"^RELATE_PY=.*$", "RELATE_PY='C:\\\\no\\\\such\\\\python.exe'", kit.read_text(), flags=re.M))
    gone = run("claude-code")
    assert gone.returncode == 0 and gone.stdout == "" and "python in this clone's kit file is missing" in gone.stderr


@WINDOWS_ONLY
def test_a_local_install_on_windows_runs_the_kits_python_through_git_bash(tmp_path):
    repo, copy = repo_in(tmp_path)
    line = hooks.install_one(repo, copy, "Pat", "tell")
    assert "hooks installed" in line
    settings = json.loads((repo / ".claude" / "settings.local.json").read_text())
    command = settings["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    assert f"'{sys.executable}' -m gatekeeper.hooks run" in command
    python_word = command[:command.index(" -m gatekeeper.hooks run")].split(" ")[-1]
    ran = subprocess.run([git_bash(), "-c", python_word + " -c \"import sys; print(sys.executable)\""], capture_output=True, text=True,
                         env=clean_env(), timeout=60)
    assert ran.returncode == 0 and os.path.normcase(os.path.realpath(ran.stdout.strip())) == os.path.normcase(os.path.realpath(sys.executable)), (ran.stdout, ran.stderr)
