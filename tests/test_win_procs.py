"""Windows slice 2, the process pieces: Talk's `claude` run (claudecode.py), the demo tests' run line and lock
(demotests.py) and the overnight runner's refusal on Windows. The Windows-only tests run on the Windows CI job; the
rest test the same logic on Linux and the Mac by switching `oscompat.IS_WINDOWS` on. Stand-ins only: no real `claude`."""

import ast
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from contextlib import redirect_stderr
from pathlib import Path

import pytest

from gatekeeper import agentroutes, assistant, claudecode, demotests, oscompat
from gatekeeper.demotests import DemoTestsError, Test
from gatekeeper.overnight import __main__ as overnight_main
from gatekeeper.overnight import procs

WINDOWS = pytest.mark.skipif(os.name != "nt", reason="Windows only")
SRC = Path(__file__).resolve().parent.parent / "src" / "gatekeeper"
MINE = [SRC / "claudecode.py", SRC / "demotests.py", SRC / "demotestscmd.py", SRC / "crew.py", SRC / "crewwrites.py",
        SRC / "agentroutes.py", SRC / "darkline.py", SRC / "video" / "routes.py", *sorted((SRC / "overnight").glob("*.py"))]

# a stand-in `claude`: starts a grandchild that sleeps, writes its pid to a file, then sleeps itself
TREE = """import subprocess, sys, time
c = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
open(sys.argv[1], "w").write(str(c.pid))
time.sleep(120)
"""


def pid_alive(pid: int) -> bool:
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def gone(pid: int, wait: float = 10) -> bool:
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if not pid_alive(pid):
            return True
        time.sleep(0.1)
    return False


def wait_for(path: Path, wait: float = 15) -> str:
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if path.exists() and path.read_text().strip():
            return path.read_text().strip()
        time.sleep(0.1)
    raise AssertionError(f"{path} never written")


# ---- the code: nothing POSIX-only left at the top level of the files these pieces own -----------------------

def test_no_fcntl_killpg_getpgid_or_getpgrp_in_the_owned_files():
    for path in MINE:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not any(a.name in ("fcntl", "pwd") for a in node.names if path.name != "demotests.py"), path
            if isinstance(node, ast.ImportFrom):
                assert node.module not in ("fcntl", "pwd"), path
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os":
                assert node.attr not in ("killpg", "getpgid", "getpgrp"), (path, node.lineno)
    top = ast.parse((SRC / "demotests.py").read_text(encoding="utf-8")).body   # `pwd` only inside a function
    assert not any(isinstance(n, ast.Import) and any(a.name in ("fcntl", "pwd") for a in n.names) for n in top)


# ---- claudecode: which command, and the run's whole tree --------------------------------------------------

def windows(monkeypatch):
    monkeypatch.setattr(oscompat, "IS_WINDOWS", True)


def test_the_override_keeps_a_windows_path_whole(monkeypatch):
    windows(monkeypatch)
    monkeypatch.delenv("RELATE_CREW_CLAUDE", raising=False)
    monkeypatch.setenv(claudecode.COMMAND_ENV, r'"C:\Program Files\Python\python.exe" C:\a\standin.py')
    assert claudecode.command() == [r"C:\Program Files\Python\python.exe", r"C:\a\standin.py"]


def test_the_override_on_windows_also_drops_single_quotes_around_a_part(monkeypatch):
    windows(monkeypatch)   # the tests build the stand-in line with `shlex.quote`, which single-quotes a Windows path
    monkeypatch.delenv("RELATE_CREW_CLAUDE", raising=False)
    monkeypatch.setenv(claudecode.COMMAND_ENV, r"'C:\py\python.exe' 'C:\a b\standin.py'")
    assert claudecode.command() == [r"C:\py\python.exe", r"C:\a b\standin.py"]


def test_on_posix_the_override_is_split_as_before(monkeypatch):
    monkeypatch.setattr(oscompat, "IS_WINDOWS", False)   # the POSIX branch, whatever system runs this
    monkeypatch.delenv("RELATE_CREW_CLAUDE", raising=False)
    monkeypatch.setenv(claudecode.COMMAND_ENV, "python3 '/a b/standin.py'")
    assert claudecode.command() == ["python3", "/a b/standin.py"]


@pytest.mark.parametrize("found", [r"C:\Users\a\.local\bin\claude.exe", r"C:\Users\a\AppData\Roaming\npm\claude.cmd"])
def test_the_exe_and_the_cmd_forms_are_both_taken_from_the_path(monkeypatch, found):
    windows(monkeypatch)
    for name in (claudecode.COMMAND_ENV, "RELATE_CREW_CLAUDE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: found if name == "claude" else None)
    assert claudecode.command() == [found]


def test_windows_install_places_are_used_when_the_path_lacks_claude(monkeypatch, tmp_path):
    windows(monkeypatch)
    for name in (claudecode.COMMAND_ENV, "RELATE_CREW_CLAUDE"):
        monkeypatch.delenv(name, raising=False)
    place = tmp_path / "npm" / "claude.cmd"
    place.parent.mkdir()
    place.write_text("@echo off\n")
    place.chmod(0o755)   # Windows takes any file; this check runs on POSIX too
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(claudecode, "WINDOWS_INSTALL_PLACES", (str(tmp_path / "none" / "claude.exe"), str(place)))
    assert claudecode.command() == [str(place)]


def test_the_run_starts_and_stops_through_oscompat(monkeypatch, tmp_path):
    seen = []
    real_kill, real_start = oscompat.kill_group, oscompat.popen_group
    monkeypatch.setattr(oscompat, "kill_group", lambda pid, sig: (seen.append(("kill", sig)), real_kill(pid, sig))[1])
    monkeypatch.setattr(oscompat, "popen_group", lambda argv, **kw: (seen.append(("start", argv[0])), real_start(argv, **kw))[1])
    out = claudecode._run([sys.executable, "-c", "import time; time.sleep(60)"], dict(os.environ), "hi", str(tmp_path), 1)
    assert out is None
    assert seen[0] == ("start", sys.executable) and ("kill", claudecode.KILL) in seen


def test_the_kill_signal_is_always_one_the_platform_has():
    assert claudecode.KILL == getattr(signal, "SIGKILL", signal.SIGTERM)


@WINDOWS
def test_windows_a_timed_out_claude_run_is_stopped_with_its_whole_tree(tmp_path):
    script, pidfile = tmp_path / "fakeclaude.py", tmp_path / "grandchild.txt"
    script.write_text(TREE)
    start = time.monotonic()
    out = claudecode._run([sys.executable, str(script), str(pidfile)], dict(os.environ), "hi", str(tmp_path), 3)
    assert out is None and time.monotonic() - start < 30
    assert gone(int(wait_for(pidfile)))


@WINDOWS
def test_windows_stop_all_stops_a_run_in_flight_with_its_tree(tmp_path):
    import threading
    script, pidfile = tmp_path / "fakeclaude.py", tmp_path / "grandchild.txt"
    script.write_text(TREE)
    claudecode._reset()
    box = []
    t = threading.Thread(target=lambda: box.append(claudecode._run(
        [sys.executable, str(script), str(pidfile)], dict(os.environ), "hi", str(tmp_path), 60)))
    t.start()
    grandchild = int(wait_for(pidfile))
    claudecode.stop_all()
    t.join(30)
    claudecode._reset()
    assert not t.is_alive() and gone(grandchild)


def real_program(dest):
    """A copy of this Python under the name `dest`. A venv's `python.exe` is a launcher that reads `pyvenv.cfg` beside
    itself (or its parent folder) and stops with exit code 106 when it finds none, so the venv's file goes along."""
    shutil.copy(sys.executable, dest)
    cfg = Path(sys.prefix) / "pyvenv.cfg"
    if cfg.is_file():
        shutil.copy(cfg, Path(dest).parent / "pyvenv.cfg")


@WINDOWS
@pytest.mark.parametrize("ext", ["cmd", "exe"])
def test_windows_claude_cmd_and_claude_exe_are_found_and_run(tmp_path, monkeypatch, ext):
    for name in (claudecode.COMMAND_ENV, "RELATE_CREW_CLAUDE"):
        monkeypatch.delenv(name, raising=False)
    folder = tmp_path / "bin"
    folder.mkdir()
    if ext == "cmd":
        (folder / "claude.cmd").write_text(f'@echo off\r\n"{sys.executable}" -c "print(7)"\r\n')
    else:
        real_program(folder / "claude.exe")   # a real program under the name `claude.exe`
    monkeypatch.setenv("PATH", str(folder))
    found = claudecode.command()
    assert found and Path(found[0]).name.lower() == f"claude.{ext}"   # `which` gives the PATHEXT spelling (`claude.CMD`)
    args = [*found, "-c", "print(7)"] if ext == "exe" else found
    out = claudecode._run(args, dict(os.environ), "", str(tmp_path), 30)
    assert out is not None and out[0] == 0 and out[1].strip() == "7"


# ---- claudecode: an npm `claude.cmd` shim never carries the prompt through cmd.exe ------------------------

NPM_SHIM = ('@ECHO off\r\nGOTO start\r\n:find_dp0\r\nSET dp0=%~dp0\r\nEXIT /b\r\n:start\r\nSETLOCAL\r\nCALL :find_dp0\r\n\r\n'
            'IF EXIST "%dp0%\\node.exe" (\r\n  SET "_prog=%dp0%\\node.exe"\r\n) ELSE (\r\n  SET "_prog=node"\r\n)\r\n\r\n'
            'endLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  '
            '"%dp0%\\node_modules\\@anthropic-ai\\claude-code\\cli.js" %*\r\n')
REQUEST = {"model": "m", "system": 'Line one "quoted" & more\nLine two: say "no" | stop\r\n%PATH% ^caret',
           "output_config": {"format": {"schema": {"type": "object", "properties": {"a": {"type": "string"}}}}}}
ARGV_DUMP = "import json, sys\nopen(sys.argv[1], 'w', encoding='utf-8').write(json.dumps(sys.argv[1:]))\n"


def test_the_shim_text_names_the_script_beside_node(monkeypatch):
    seen = {r"C:\npm\node.exe", r"C:\npm\node_modules\@anthropic-ai\claude-code\cli.js"}
    assert claudecode.shim_program(NPM_SHIM, r"C:\npm", isfile=seen.__contains__) == [
        r"C:\npm\node.exe", r"C:\npm\node_modules\@anthropic-ai\claude-code\cli.js"]


def test_the_shim_falls_back_to_node_on_the_path(monkeypatch):
    seen = {r"C:\npm\node_modules\@anthropic-ai\claude-code\cli.js"}
    got = claudecode.shim_program(NPM_SHIM, r"C:\npm", isfile=seen.__contains__, which=lambda name, path=None: r"D:\n\node.exe")
    assert got == [r"D:\n\node.exe", r"C:\npm\node_modules\@anthropic-ai\claude-code\cli.js"]
    assert claudecode.shim_program(NPM_SHIM, r"C:\npm", isfile=seen.__contains__, which=lambda name, path=None: None) is None


def test_a_shim_that_runs_a_native_binary_is_run_directly():
    text = '"%dp0%\\node_modules\\@anthropic-ai\\claude-code\\bin\\claude.exe"   %*\r\n'
    exe = r"C:\npm\node_modules\@anthropic-ai\claude-code\bin\claude.exe"
    assert claudecode.shim_program(text, r"C:\npm", isfile={exe}.__contains__) == [exe]


@pytest.mark.parametrize("text", ["", "@echo off\r\nclaude-real %*\r\n", '"%dp0%\\..\\evil.js" %*\r\n',
                                  '"%dp0%\\x\\%OTHER%.js" %*\r\n', '"%dp0%\\D:evil.exe" %*\r\n',
                                  '"%dp0%\\x\\D:evil.js" %*\r\n'])
def test_a_shim_that_is_not_the_npm_form_or_leaves_its_folder_is_not_resolved(text):
    assert claudecode.shim_program(text, r"C:\npm", isfile=lambda p: True, which=lambda *a, **k: "node") is None


def test_a_shim_whose_script_is_missing_is_not_resolved():
    assert claudecode.shim_program(NPM_SHIM, r"C:\npm", isfile=lambda p: False) is None


def test_on_windows_an_unreadable_cmd_refuses_with_one_line(monkeypatch, tmp_path):
    windows(monkeypatch)
    bad = tmp_path / "claude.cmd"
    bad.write_text("@echo off\r\nsomething-else %*\r\n")
    with pytest.raises(assistant.SuggestionError) as e:
        claudecode.launchable([str(bad)])
    assert str(e.value) == claudecode.SHIM_UNSAFE
    with pytest.raises(assistant.SuggestionError):
        claudecode.launchable([str(tmp_path / "missing.cmd")])


def test_on_windows_an_exe_and_a_stand_in_override_are_left_alone(monkeypatch):
    windows(monkeypatch)
    for cmd in ([r"C:\a\claude.exe"], [sys.executable, "stand-in.py"]):
        assert claudecode.launchable(cmd) is cmd


def test_on_windows_ask_refuses_before_any_run_when_the_shim_is_unsafe(monkeypatch, tmp_path):
    windows(monkeypatch)
    bad = tmp_path / "claude.cmd"
    bad.write_text("@echo off\r\nsomething-else %*\r\n")
    monkeypatch.setenv(claudecode.COMMAND_ENV, f'"{bad}"')
    monkeypatch.setattr(claudecode, "_run", lambda *a, **k: pytest.fail("a run was started"))
    request = {**REQUEST, "messages": [{"role": "user", "content": "hi"}]}
    with pytest.raises(assistant.SuggestionError) as e:
        claudecode.ask(request)
    assert str(e.value) == claudecode.SHIM_UNSAFE


def test_on_posix_the_argv_and_the_launch_are_what_they_were(monkeypatch):
    schema = REQUEST["output_config"]["format"]["schema"]
    expected = ["claude", "-p", "--output-format", "json", "--model", "m", "--system-prompt", REQUEST["system"],
                "--json-schema", json.dumps(schema, ensure_ascii=False), "--tools", "", "--disallowedTools",
                "mcp__*,Read,Grep,Glob,LS,NotebookRead,Edit,Write,WebFetch,WebSearch,Bash", "--settings",
                json.dumps({"permissions": {"deny": ["Read", "Edit", "Bash", "WebFetch", "WebSearch"]}}),
                "--max-turns", "3", "--no-session-persistence", "--restricted", "--strict-mcp-config",
                "--disable-slash-commands", "--safe-mode"]
    assert claudecode.argv_for(["claude"], REQUEST) == expected
    monkeypatch.setattr(oscompat, "IS_WINDOWS", False)
    shim = [r"C:\npm\claude.cmd", "x"]
    assert claudecode.launchable(shim) is shim   # POSIX never reads or rewrites the command


@WINDOWS
def test_windows_an_npm_shim_run_delivers_every_flag_and_the_whole_prompt(tmp_path):
    npm = tmp_path / "npm"
    script = npm / "node_modules" / "@anthropic-ai" / "claude-code" / "cli.js"
    script.parent.mkdir(parents=True)
    script.write_text(ARGV_DUMP)
    real_program(npm / "node.exe")   # a real program under the name `node.exe`
    (npm / "claude.cmd").write_text(NPM_SHIM)
    out = tmp_path / "argv.json"
    cmd = claudecode.launchable([str(npm / "claude.cmd"), str(out)])
    assert Path(cmd[0]).name == "node.exe"
    ran = claudecode._run(claudecode.argv_for(cmd, REQUEST), dict(os.environ), "", str(tmp_path), 30)
    assert ran is not None and ran[0] == 0
    got = json.loads(out.read_text(encoding="utf-8"))
    assert got == claudecode.argv_for([str(out)], REQUEST)   # every flag, the prompt byte for byte
    assert "--restricted" in got and "--safe-mode" in got and got[got.index("--tools") + 1] == ""


# ---- demotests: the run line, the lock, the environment ---------------------------------------------------

def test_the_run_line_is_bin_sh_on_posix(monkeypatch):
    monkeypatch.setattr(oscompat, "IS_WINDOWS", False)
    assert demotests._shell_argv("echo hi") == ["/bin/sh", "-c", "echo hi"]


def test_the_run_line_goes_to_the_sh_of_git_on_windows(monkeypatch):
    windows(monkeypatch)
    monkeypatch.setattr(shutil, "which", lambda name: r"C:\Program Files\Git\usr\bin\sh.exe")
    assert demotests._shell_argv("echo hi") == [r"C:\Program Files\Git\usr\bin\sh.exe", "-c", "echo hi"]


def test_no_sh_on_windows_is_one_plain_error(monkeypatch):
    windows(monkeypatch)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    for var in ("PROGRAMFILES", "PROGRAMW6432", "LOCALAPPDATA"):
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(DemoTestsError) as e:
        demotests._shell_argv("echo hi")
    assert str(e.value) == demotests.NO_SH and "\n" not in demotests.NO_SH


def test_the_windows_lock_excludes_a_second_taker_and_lets_go_on_close(monkeypatch, tmp_path):
    windows(monkeypatch)
    path = tmp_path / "locks" / "demo-test-x.lock"
    first = demotests._try_lock(path)
    assert isinstance(first, int)
    assert demotests._try_lock(path) is None
    os.close(first)
    again = demotests._try_lock(path)
    assert isinstance(again, int)
    os.close(again)


def test_the_windows_lock_folder_is_under_localappdata(monkeypatch, tmp_path):
    windows(monkeypatch)
    monkeypatch.delenv(demotests.LOCK_DIR_ENV, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert demotests._lock_folder() == tmp_path / demotests.PRODUCT_NAME / "demo-tests"


def test_a_test_gets_the_windows_variables_only_on_windows(monkeypatch):
    monkeypatch.setattr(oscompat, "IS_WINDOWS", False)
    monkeypatch.setenv("SYSTEMROOT", r"C:\Windows")
    assert "SYSTEMROOT" not in demotests._environment("s", "c")
    windows(monkeypatch)
    assert demotests._environment("s", "c")["SYSTEMROOT"] == r"C:\Windows"


@pytest.mark.skipif(os.name != "nt" or shutil.which("sh") is None, reason="Windows with Git's sh")
def test_windows_a_demo_test_run_line_runs(tmp_path, monkeypatch):
    monkeypatch.setenv(demotests.LOCK_DIR_ENV, str(tmp_path / "locks"))
    ok = demotests.run_test(Test("demostep-x-s1", "exit 0", 30), tmp_path)
    bad = demotests.run_test(Test("demostep-x-s1", "exit 3", 30), tmp_path)
    assert ok["result"] == "passed" and bad["result"] == "failed" and bad["exit_code"] == "3"


@WINDOWS
def test_windows_a_timed_out_demo_test_loses_its_whole_tree(tmp_path, monkeypatch):
    if shutil.which("sh") is None:
        pytest.skip("no sh")
    monkeypatch.setenv(demotests.LOCK_DIR_ENV, str(tmp_path / "locks"))
    script, pidfile = tmp_path / "t.py", tmp_path / "pid.txt"
    script.write_text(TREE)
    py = str(sys.executable).replace("\\", "/")
    result = demotests.run_test(Test("demostep-x-s1", f"'{py}' '{str(script).replace(chr(92), '/')}' '{str(pidfile).replace(chr(92), '/')}'", 3), tmp_path)
    assert result["result"] == "timed out"
    assert gone(int(wait_for(pidfile)))


# ---- the overnight runner: refused on Windows --------------------------------------------------------------

def refusal(argv):
    err = io.StringIO()
    with redirect_stderr(err):
        code = overnight_main.main(argv)
    return code, err.getvalue()


def test_on_windows_the_overnight_runner_stops_at_once_with_one_line(monkeypatch):
    windows(monkeypatch)
    for argv in (["start", "--parts", "1"], ["status"], ["--bogus"], None):
        code, text = refusal(argv if argv is not None else [])
        assert code == 1 and text == f"error: {overnight_main.WINDOWS_REFUSAL}\n"
    assert "Mac laptops" in overnight_main.WINDOWS_REFUSAL


def test_on_posix_the_overnight_parser_still_runs(monkeypatch):
    monkeypatch.setattr(oscompat, "IS_WINDOWS", False)
    with pytest.raises(SystemExit) as e:   # the parser's own error, as before
        refusal(["--bogus"])
    assert e.value.code == 1


@WINDOWS
def test_windows_the_overnight_entry_point_refuses_for_real():
    out = subprocess.run([sys.executable, "-P", "-m", "gatekeeper.overnight", "status"], capture_output=True,
                         text=True, env={**os.environ, "PYTHONPATH": str(SRC.parent)})
    assert out.returncode == 1 and overnight_main.WINDOWS_REFUSAL in out.stderr


def test_every_overnight_module_imports_without_fcntl_of_its_own():
    import importlib
    for name in ("procs", "safety", "merge", "runner", "slots", "stamp", "checks", "power"):
        module = importlib.import_module(f"gatekeeper.overnight.{name}")
        assert not hasattr(module, "fcntl"), name


# ---- the overnight buttons and the liveness check on Windows ----------------------------------------------------

@pytest.mark.parametrize("route,args", [("_start", ({},)), ("_overnight", ({},)), ("_merge", ("run-1", "1"))])
def test_on_windows_the_overnight_routes_refuse_up_front_with_the_command_lines_words(monkeypatch, route, args):
    windows(monkeypatch)
    monkeypatch.setattr(agentroutes.runner, "cmd_start", lambda *a, **k: pytest.fail("the runner was started"))
    code, body = getattr(agentroutes, route)(object(), *args)   # the server is never even looked at
    assert code == 409 and body == {"ok": False, "reason": overnight_main.WINDOWS_REFUSAL}


def test_on_posix_the_routes_do_not_refuse(monkeypatch):
    monkeypatch.setattr(oscompat, "IS_WINDOWS", False)   # a Windows run of this test is still the POSIX branch
    assert agentroutes._windows_refusal() is None


def test_on_windows_alive_never_calls_os_kill_and_reads_pid_alive(monkeypatch):
    windows(monkeypatch)
    monkeypatch.setattr(os, "kill", lambda *a: pytest.fail("os.kill was called"))
    for answer, want in ((True, True), (False, False), (None, True)):   # None: could not tell, counts as alive
        monkeypatch.setattr(oscompat, "pid_alive", lambda pid, answer=answer: answer)
        assert procs.alive(1234) is want
    assert procs.alive(0) is False and procs.alive(None) is False
