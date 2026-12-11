"""Windows slice 2, asking the system about processes: `oscompat.pid_alive`, `process_command`, `parent_pid`,
`process_name` and `process_start`, and each caller's Windows branch (start, invitecodes, darkline, holders, hooks,
crew). `os.kill(pid, 0)` ENDS a process on Windows, so the Windows-only tests also check that a live child survives
every question. The rest test the same logic on Linux and the Mac by switching `oscompat.IS_WINDOWS` on and putting
fake `oscompat` answers in. Stand-ins only."""

import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from gatekeeper import crew, darkline, holders, hooks, invitecodes, launcher_win, oscompat, start

WINDOWS = pytest.mark.skipif(os.name != "nt", reason="Windows only")
POSIX = pytest.mark.skipif(os.name == "nt", reason="POSIX only")
SRC = Path(__file__).resolve().parent.parent / "src" / "gatekeeper"
SLEEP = "import time; time.sleep(120)"


def sleeper(*extra) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", SLEEP, *extra], stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stop(*procs):
    for p in procs:
        if p.poll() is None:
            p.kill()
        p.wait(timeout=30)


def finished_child() -> subprocess.Popen:
    p = subprocess.Popen([sys.executable, "-c", "pass"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    p.wait(timeout=60)
    return p


def windows(monkeypatch):
    """The Windows branches on, and `os.kill` made to fail the test: nothing there may call it."""
    monkeypatch.setattr(oscompat, "IS_WINDOWS", True)

    def no_kill(pid, sig):
        raise AssertionError(f"os.kill({pid}, {sig}) on the Windows branch")
    monkeypatch.setattr(os, "kill", no_kill)


def no_subprocess(monkeypatch, what):
    def boom(*a, **k):
        raise AssertionError(f"{what} was started")
    monkeypatch.setattr(subprocess, "run", boom)


# ---- the POSIX functions (Linux and the Mac) ----------------------------------------------------------

@POSIX
def test_posix_pid_alive_is_the_os_kill_check():
    child = sleeper()
    try:
        assert oscompat.pid_alive(child.pid) is True and oscompat.pid_alive(os.getpid()) is True
        assert child.poll() is None   # it only looked
    finally:
        stop(child)
    assert oscompat.pid_alive(child.pid) is False   # collected: no such process
    assert oscompat.pid_alive(2 ** 22 + 12345) is False


@POSIX
def test_posix_pid_alive_says_true_for_a_process_it_may_not_signal(monkeypatch):
    def denied(pid, sig):
        raise PermissionError
    monkeypatch.setattr(os, "kill", denied)
    assert oscompat.pid_alive(1) is True


@POSIX
def test_posix_process_command_parent_and_name_are_the_ps_ones():
    child = sleeper("marker-xyz")
    try:
        cmd = oscompat.process_command(child.pid)
        assert cmd and "marker-xyz" in cmd and SLEEP in cmd
        assert oscompat.parent_pid(child.pid) == os.getpid()
        assert oscompat.process_name(child.pid) != ""
        assert oscompat.process_start(child.pid) is None
    finally:
        stop(child)
    assert oscompat.process_command(child.pid) is None
    assert oscompat.process_command(0) is None and oscompat.process_command(True) is None
    assert oscompat.process_command("x") is None
    assert oscompat.parent_pid(-1) is None and oscompat.process_name(0) == ""


@POSIX
def test_posix_a_ps_that_cannot_start_gives_none_not_an_exception(monkeypatch):
    def boom(*a, **k):
        raise OSError("no ps")
    monkeypatch.setattr(subprocess, "run", boom)
    assert oscompat.process_command(os.getpid()) is None and oscompat.parent_pid(os.getpid()) is None
    assert oscompat.process_name(os.getpid()) == ""


# ---- the Windows functions (the Windows CI machine) ---------------------------------------------------

@WINDOWS
def test_windows_pid_alive_on_a_live_child_a_finished_child_and_a_made_up_pid():
    child = sleeper()
    try:
        for _ in range(3):   # asking again and again never ends it
            assert oscompat.pid_alive(child.pid) is True
        time.sleep(0.3)
        assert child.poll() is None
        assert oscompat.pid_alive(os.getpid()) is True
    finally:
        stop(child)
    assert oscompat.pid_alive(child.pid) is False
    done = finished_child()
    assert oscompat.pid_alive(done.pid) is False
    assert oscompat.pid_alive(4_000_000_123) is False
    assert oscompat.pid_alive(0) is False and oscompat.pid_alive(-5) is False


@WINDOWS
def test_windows_process_command_names_the_childs_script_and_arguments():
    child = sleeper("marker-xyz")
    try:
        cmd = oscompat.process_command(child.pid)
        assert cmd and "marker-xyz" in cmd and "time.sleep(120)" in cmd, cmd
        assert child.poll() is None
    finally:
        stop(child)
    assert oscompat.process_command(child.pid) is None


@WINDOWS
def test_windows_parent_name_and_start_of_a_child():
    child = sleeper()
    try:
        assert oscompat.parent_pid(child.pid) == os.getpid()
        assert oscompat.process_name(child.pid).lower().startswith("python")
        assert not oscompat.process_name(child.pid).lower().endswith(".exe")
        first = oscompat.process_start(child.pid)
        assert first and first.isdigit() and oscompat.process_start(child.pid) == first
    finally:
        stop(child)
    assert oscompat.parent_pid(child.pid) is None and oscompat.process_name(child.pid) == ""


@WINDOWS
def test_windows_darkline_kill_path_ends_only_the_checked_process():
    child, other = sleeper("checked"), sleeper("other")
    try:
        assert darkline.alive(child.pid) is True
        with pytest.raises(darkline.DarkLineError):
            darkline._kill_checked(child.pid, lambda cmd: False)   # not the process that was checked: nothing ends
        assert child.poll() is None
        darkline._kill_checked(child.pid, lambda cmd: "checked" in (cmd or ""))
        assert child.wait(timeout=30) is not None
        assert darkline.alive(child.pid) is False and other.poll() is None
        darkline.stop_own(other)
        assert other.poll() is not None
    finally:
        stop(child, other)


@WINDOWS
def test_windows_callers_agree_with_the_platform_layer():
    child = sleeper("marker-xyz")
    try:
        assert start.pid_gone(child.pid) is False
        assert "marker-xyz" in (invitecodes.command_of(child.pid) or "")
        assert "marker-xyz" in (crew.command_of(child.pid) or "")
        assert "marker-xyz" in (hooks.command_of(child.pid) or "") and hooks.pid_alive(child.pid) is True
        st = holders._proc_stat(child.pid)
        assert isinstance(st, tuple) and st[1] == os.getpid()
        assert start.processes_in([Path.cwd()]) is None
    finally:
        stop(child)
    assert start.pid_gone(child.pid) is True and holders._proc_stat(child.pid) == holders.GONE
    assert hooks.pid_alive(child.pid) is False


# ---- each caller's Windows branch, switched on by monkeypatching (runs everywhere) ------------------------

def fake_layer(monkeypatch, alive=True, command="C:\\py\\python.exe -m thing", name="python", parent=7, started="123"):
    monkeypatch.setattr(oscompat, "pid_alive", lambda pid: alive)
    monkeypatch.setattr(oscompat, "process_command", lambda pid, timeout=10: command)
    monkeypatch.setattr(oscompat, "process_name", lambda pid: name)
    monkeypatch.setattr(oscompat, "parent_pid", lambda pid: parent)
    monkeypatch.setattr(oscompat, "process_start", lambda pid: started)


def test_start_pid_gone_on_windows_never_calls_os_kill(monkeypatch):
    windows(monkeypatch)
    fake_layer(monkeypatch, alive=False)
    assert start.pid_gone(41) is True
    fake_layer(monkeypatch, alive=True)
    assert start.pid_gone(41) is False
    fake_layer(monkeypatch, alive=True, command=None)   # exited but not collected: gone for our purposes
    assert start.pid_gone(41) is True
    fake_layer(monkeypatch, alive=None)                 # could not be told: the command line decides
    assert start.pid_gone(41) is False


def test_start_processes_in_is_none_on_windows_and_its_callers_carry_on(monkeypatch, tmp_path, capsys):
    windows(monkeypatch)
    no_subprocess(monkeypatch, "lsof")
    assert start.processes_in([tmp_path]) is None
    # check_helpers: None means "cannot tell": it says so and carries on, asking nothing
    asked = []
    monkeypatch.setattr(start, "ask", lambda *a, **k: asked.append(a) or "yes")
    start.check_helpers(tmp_path, set())
    out = capsys.readouterr().out
    assert "could not run (Windows cannot list which programs work in a folder); carrying on" in out and not asked
    # codex_found / opencode_found read it as `or []`
    monkeypatch.setattr(start.shutil, "which", lambda name: "x")
    assert start.codex_found(tmp_path) is None and start.opencode_found(tmp_path) is None


def test_start_parent_and_program_name_go_through_the_platform_layer(monkeypatch):
    windows(monkeypatch)
    fake_layer(monkeypatch, name="claude", parent=99)
    assert start.parent_of(5) == 99 and start.program_name_of(5) == "claude"
    # a helper that is the parent of another process is found without `ps`
    monkeypatch.setattr(oscompat, "parent_pid", lambda pid: {5: 6, 6: 9}.get(pid))
    monkeypatch.setattr(oscompat, "process_name", lambda pid: "claude" if pid == 6 else "cmd")
    monkeypatch.setattr(oscompat, "process_command", lambda pid, timeout=10: "claude --x" if pid == 6 else "cmd.exe")
    assert start.helper_parents(5, {1}) == [(6, "claude --x")]


def test_invitecodes_and_crew_command_of_use_the_platform_layer_and_refuse_odd_ids(monkeypatch):
    windows(monkeypatch)
    fake_layer(monkeypatch, command="C:\\py\\python.exe bridge.py")
    for fn in (invitecodes.command_of, crew.command_of):
        assert fn(12) == "C:\\py\\python.exe bridge.py"
        assert fn(0) is None and fn(True) is None and fn("12") is None


def test_darkline_windows_branches(monkeypatch):
    windows(monkeypatch)
    fake_layer(monkeypatch, command="C:\\py\\python.exe -m gatekeeper up C:\\c")
    assert darkline.command_of(33) == "C:\\py\\python.exe -m gatekeeper up C:\\c"
    fake_layer(monkeypatch, alive=True)
    assert darkline.alive(33) is True
    fake_layer(monkeypatch, alive=None)
    assert darkline.alive(33) is True      # cannot tell: counts as running, as `PermissionError` does
    fake_layer(monkeypatch, alive=False)
    assert darkline.alive(33) is False


def test_darkline_kill_is_sigterm_where_there_is_no_sigkill(monkeypatch):
    windows(monkeypatch)
    sent = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: sent.append((pid, sig)))   # a stand-in in place of the guard
    fake_layer(monkeypatch, command="C:\\py\\python.exe -m gatekeeper up C:\\c")
    darkline._kill_checked(77, lambda cmd: cmd is not None)
    assert sent == [(77, signal.SIGTERM)]
    with pytest.raises(darkline.DarkLineError):
        darkline._kill_checked(77, lambda cmd: False)
    assert sent == [(77, signal.SIGTERM)]


def test_darkline_stop_own_uses_kill_on_windows_after_the_wait_times_out(monkeypatch):
    windows(monkeypatch)
    calls = []

    class Proc:
        def poll(self):
            return None

        def send_signal(self, sig):
            calls.append(("signal", sig))

        def wait(self, timeout):
            calls.append(("wait", timeout))
            if len([c for c in calls if c[0] == "wait"]) == 1:
                raise subprocess.TimeoutExpired("x", timeout)

        def kill(self):
            calls.append(("kill",))

    darkline.stop_own(Proc())
    assert calls == [("signal", signal.SIGTERM), ("wait", 60), ("kill",), ("wait", 30)]


def test_holders_proc_stat_on_windows(monkeypatch):
    windows(monkeypatch)
    fake_layer(monkeypatch, alive=False)
    assert holders._proc_stat(9) == holders.GONE
    fake_layer(monkeypatch, alive=True, name="claude", parent=4, started="999")
    assert holders._proc_stat(9) == ("claude", 4, "999")
    fake_layer(monkeypatch, alive=True, parent=None)
    assert holders._proc_stat(9) == holders.UNKNOWN
    fake_layer(monkeypatch, alive=None)
    assert holders._proc_stat(9) == holders.UNKNOWN
    fake_layer(monkeypatch, alive=True, name="")
    assert holders._proc_stat(9) == holders.UNKNOWN


def test_holders_overnight_gone_is_empty_on_windows_and_starts_no_ps(monkeypatch, tmp_path):
    windows(monkeypatch)
    no_subprocess(monkeypatch, "ps")
    assert holders.overnight_gone(tmp_path) == set()


def test_hooks_windows_branches(monkeypatch):
    windows(monkeypatch)
    fake_layer(monkeypatch, alive=True)
    assert hooks.pid_alive(5) is True and hooks.pid_alive("5") is True and hooks.pid_alive("x") is True
    fake_layer(monkeypatch, alive=False)
    assert hooks.pid_alive(5) is False
    fake_layer(monkeypatch, alive=None)
    assert hooks.pid_alive(5) is True      # cannot tell: alive, so no second waiter starts
    fake_layer(monkeypatch, command="python.exe -m gatekeeper hooks wake")
    assert hooks.command_of(5) == "python.exe -m gatekeeper hooks wake"
    assert hooks.command_of("x") is None and hooks.command_of(None) is None


def test_hooks_codex_headless_reads_the_parent_through_the_platform_layer(monkeypatch):
    windows(monkeypatch)
    no_subprocess(monkeypatch, "ps")
    seen = []
    monkeypatch.setattr(oscompat, "process_command", lambda pid, timeout=10: seen.append(pid) or "codex exec do-it")
    monkeypatch.setattr(hooks, "_HEADLESS", None)
    assert hooks.codex_headless() is True and seen == [os.getppid()]
    monkeypatch.setattr(oscompat, "process_command", lambda pid, timeout=10: None)
    monkeypatch.setattr(hooks, "_HEADLESS", None)
    assert hooks.codex_headless() is False   # a parent that cannot be read counts as interactive


# ---- the code: every POSIX-only process call in the files this piece owns sits behind a Windows test --------

OWNED = ["start.py", "join.py", "invitecodes.py", "darkline.py", "holders.py", "hooks.py", "crew.py"]
GUARD = re.compile(r"os\.kill\(.*, 0\)|\[\"ps\"|\[\"lsof\"|signal\.SIGKILL")


def test_each_posix_only_process_call_sits_behind_an_is_windows_test():
    for name in OWNED:
        lines = (SRC / name).read_text(encoding="utf-8").splitlines()
        for n, line in enumerate(lines):
            if GUARD.search(line) and not line.lstrip().startswith("#"):
                head = next(i for i in range(n, -1, -1) if re.match(r"\s*def ", lines[i]))
                assert "IS_WINDOWS" in "\n".join(lines[head:n + 1]), (name, n + 1, line)


# ---- the .gitattributes lines on every system ---------------------------------------------------------------

def test_shared_files_has_gitattributes_everywhere_and_the_cmd_where_it_is(tmp_path, monkeypatch):
    monkeypatch.setattr(oscompat, "IS_WINDOWS", False)
    assert launcher_win.ATTRIBUTES in start.shared_files()
    assert launcher_win.LAUNCHER_CMD_PATH not in start.shared_files(main=tmp_path)
    (tmp_path / ".relate-hook.cmd").write_bytes(b"x")
    assert launcher_win.LAUNCHER_CMD_PATH in start.shared_files(main=tmp_path)
    assert start.shared_files(codex=True, opencode=True)[:5] == [
        hooks.LAUNCHER_PATH, hooks.SHARED_SETTINGS, hooks.CODEX_SETTINGS, hooks.OPENCODE_PLUGIN_PATH, launcher_win.ATTRIBUTES]
    monkeypatch.setattr(oscompat, "IS_WINDOWS", True)
    assert launcher_win.LAUNCHER_CMD_PATH in start.shared_files()


def test_write_attribute_lines_adds_both_lines_once_and_keeps_the_projects_own(tmp_path):
    (tmp_path / ".gitattributes").write_text("*.png binary")
    out, files = hooks.write_attribute_lines(tmp_path)
    assert files == [".gitattributes"] and len(out) == 1 and "added 2 line(s)" in out[0]
    text = (tmp_path / ".gitattributes").read_text()
    assert text == "*.png binary\n.relate-hook text eol=lf\n.relate-hook.cmd text eol=crlf\n"
    assert hooks.write_attribute_lines(tmp_path) == ([], [".gitattributes"])
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    hooks.write_attribute_lines(fresh)
    assert (fresh / ".gitattributes").read_text() == ".relate-hook text eol=lf\n.relate-hook.cmd text eol=crlf\n"
