"""`oscompat`: the locks, `replace` and the recorded path text. On POSIX they are the system's own functions and give
the hooks' own text; the Windows tests run only on Windows (the GitHub Windows machine)."""

import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from gatekeeper import oscompat

POSIX = pytest.mark.skipif(os.name == "nt", reason="POSIX only")
WINDOWS = pytest.mark.skipif(os.name != "nt", reason="Windows only")


@POSIX
def test_posix_locks_are_the_fcntl_ones():
    import fcntl
    assert oscompat.IS_WINDOWS is False
    assert oscompat.flock is fcntl.flock
    for name in ("LOCK_SH", "LOCK_EX", "LOCK_NB", "LOCK_UN"):
        assert getattr(oscompat, name) == getattr(fcntl, name)


@POSIX
def test_posix_lock_contention_raises_blocking_io_error(tmp_path):
    a = os.open(tmp_path / "x.lock", os.O_RDWR | os.O_CREAT, 0o600)
    b = os.open(tmp_path / "x.lock", os.O_RDWR)
    try:
        oscompat.flock(a, oscompat.LOCK_EX | oscompat.LOCK_NB)
        with pytest.raises(BlockingIOError):
            oscompat.flock(b, oscompat.LOCK_EX | oscompat.LOCK_NB)
        oscompat.flock(a, oscompat.LOCK_UN)
        oscompat.flock(b, oscompat.LOCK_EX | oscompat.LOCK_NB)
    finally:
        os.close(a)
        os.close(b)


@POSIX
def test_posix_replace_is_os_replace(tmp_path):
    (tmp_path / "a").write_text("new")
    (tmp_path / "b").write_text("old")
    oscompat.replace(tmp_path / "a", tmp_path / "b")
    assert (tmp_path / "b").read_text() == "new" and not (tmp_path / "a").exists()
    with pytest.raises(FileNotFoundError):
        oscompat.replace(tmp_path / "gone", tmp_path / "b")


def _fake_run(folder, cwd, raw):
    """What `hooks.Run.changed_paths` reads, for one file-edit call naming `raw`."""
    return SimpleNamespace(codex=False, opencode=False, data={"tool_name": "Write", "tool_input": {"file_path": raw}},
                           cwd=Path(cwd), folder=Path(folder), state_dir=Path(folder) / ".state-never")


@POSIX
def test_record_path_matches_the_hooks_text(tmp_path):
    from gatekeeper import alreadybuilt, hooks
    root = (tmp_path / "proj").resolve()
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "f.txt").write_text("x")
    outside = tmp_path / "other"
    outside.mkdir()
    (outside / "o.txt").write_text("x")
    (root / "link").symlink_to(outside)           # a link inside the project to a place outside it
    (root / "inlink").symlink_to(root / "sub")    # a link inside the project to a place inside it
    cases = [
        root / "sub" / "f.txt", root / "sub" / "new.txt", root / "top.txt", root, root / "sub" / ".." / "top.txt",
        outside / "o.txt", root / "link" / "o.txt", root / "inlink" / "f.txt", root / ".." / "x", tmp_path,
        root / "sub" / "deeper" / ".." / ".." / ".." / "up.txt",
    ]
    for path in cases:
        run = SimpleNamespace(cwd=root, folder=root)
        assert oscompat.record_path(path, root) == alreadybuilt._relative(run, str(path)), path
        # and the text the hooks record, for the paths they keep
        got = hooks.Run.changed_paths(_fake_run(root, root, str(path)))
        mine = oscompat.record_path(path, root)
        keep = not (mine.startswith("..") or mine == ".")
        assert got == ([mine] if keep else []), path
    # a path relative to the call's folder (the hooks join it to `cwd` first)
    assert oscompat.record_path(root / "sub" / "f.txt", root) == "sub/f.txt"
    assert oscompat.record_path(root, root) == "."


@POSIX
def test_local_path_is_the_inverse(tmp_path):
    root = tmp_path.resolve()
    assert oscompat.local_path("a/b.txt", root) == root / "a" / "b.txt"
    assert oscompat.local_path(".", root) == root
    assert oscompat.local_path("../x", root) == root / ".." / "x"
    for sub in ("a/b.txt", "top.txt", "sub/deeper/f.md"):
        assert oscompat.record_path(oscompat.local_path(sub, root), root) == sub


# -- Windows only

def _pair(tmp_path):
    path = tmp_path / "x.lock"
    a = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    b = os.open(path, os.O_RDWR)
    return a, b


@WINDOWS
def test_windows_second_nonblocking_lock_raises(tmp_path):
    a, b = _pair(tmp_path)
    try:
        oscompat.flock(a, oscompat.LOCK_EX | oscompat.LOCK_NB)
        with pytest.raises(BlockingIOError):
            oscompat.flock(b, oscompat.LOCK_EX | oscompat.LOCK_NB)
        with pytest.raises(BlockingIOError):   # a shared lock is taken as exclusive
            oscompat.flock(b, oscompat.LOCK_SH | oscompat.LOCK_NB)
    finally:
        os.close(a)
        os.close(b)


@WINDOWS
def test_windows_blocking_lock_waits_then_gets_it(tmp_path):
    a, b = _pair(tmp_path)
    got = []
    try:
        oscompat.flock(a, oscompat.LOCK_EX)
        t = threading.Thread(target=lambda: (oscompat.flock(b, oscompat.LOCK_EX), got.append(time.monotonic())))
        t.start()
        time.sleep(0.5)
        assert not got
        released = time.monotonic()
        oscompat.flock(a, oscompat.LOCK_UN)
        t.join(5)
        assert got and got[0] >= released
    finally:
        os.close(a)
        os.close(b)


@WINDOWS
def test_windows_blocking_lock_waits_past_ten_seconds(tmp_path):
    a, b = _pair(tmp_path)
    got = []
    try:
        oscompat.flock(a, oscompat.LOCK_EX)
        t = threading.Thread(target=lambda: (oscompat.flock(b, oscompat.LOCK_EX), got.append(1)))
        t.start()
        time.sleep(11)
        assert not got
        oscompat.flock(a, oscompat.LOCK_UN)
        t.join(5)
        assert got
    finally:
        os.close(a)
        os.close(b)


@WINDOWS
def test_windows_unlock_with_nothing_held_and_file_objects_and_position(tmp_path):
    path = tmp_path / "x.lock"
    with open(path, "a") as f, open(path, "a") as g:
        oscompat.flock(f, oscompat.LOCK_UN)        # nothing held: fine
        f.write("hello")
        f.flush()
        here = os.lseek(f.fileno(), 0, os.SEEK_CUR)
        oscompat.flock(f, oscompat.LOCK_EX)
        assert os.lseek(f.fileno(), 0, os.SEEK_CUR) == here   # the position is put back
        with pytest.raises(BlockingIOError):
            oscompat.flock(g, oscompat.LOCK_EX | oscompat.LOCK_NB)
        oscompat.flock(f, oscompat.LOCK_UN)
        oscompat.flock(g, oscompat.LOCK_EX | oscompat.LOCK_NB)


@WINDOWS
def test_windows_replace_waits_for_a_held_target_then_gives_up(tmp_path):
    src, dst = tmp_path / "src.txt", tmp_path / "dst.txt"
    dst.write_text("old")
    src.write_text("new")
    held = open(dst, "r")   # an open handle without delete sharing: replace is refused
    threading.Timer(0.5, held.close).start()
    oscompat.replace(src, dst)
    assert dst.read_text() == "new"
    src.write_text("newer")
    held = open(dst, "r")
    try:
        started = time.monotonic()
        with pytest.raises(PermissionError):
            oscompat.replace(src, dst)
        assert 1.5 <= time.monotonic() - started < 6
    finally:
        held.close()


@WINDOWS
def test_windows_record_path_has_forward_slashes(tmp_path):
    root = tmp_path.resolve()
    (root / "sub").mkdir()
    assert oscompat.record_path(root / "sub" / "f.txt", root) == "sub/f.txt"
    assert oscompat.record_path(str(root).lower() + "\\sub", str(root).upper()) == "sub"   # drive letter and folder case
    assert oscompat.record_path(root, root) == "."
    assert oscompat.record_path(root / ".." / "x", root) == "../x"
    assert oscompat.local_path("sub/f.txt", root) == root / "sub" / "f.txt"


# -- the pipe, the link helpers, process groups --

def test_ipc_address_posix_is_the_path_and_the_pipe_name_is_per_path(tmp_path):
    p = tmp_path / "gatekeeper.sock"
    if os.name != "nt":
        assert oscompat.ipc_address(p) == str(p)
    a, b = oscompat._pipe_name(p), oscompat._pipe_name(tmp_path / "other" / "gatekeeper.sock")
    assert a.startswith("\\\\.\\pipe\\relate-hackathon-") and len(a.rsplit("-", 1)[1]) == 16
    int(a.rsplit("-", 1)[1], 16)
    assert a != b and a == oscompat._pipe_name(str(p))
    assert oscompat._pipe_name(str(p).upper()) == a   # case-folded


@POSIX
def test_posix_has_no_pipe_and_the_flags_are_the_real_ones(tmp_path):
    with pytest.raises(RuntimeError):
        oscompat.IpcServer("x")
    with pytest.raises(RuntimeError):
        oscompat.ipc_call("x", b"{}\n", 1.0, 100)
    assert oscompat.O_NONBLOCK == os.O_NONBLOCK and oscompat.O_NOFOLLOW == os.O_NOFOLLOW
    (tmp_path / "t").write_text("x")
    os.symlink(tmp_path / "t", tmp_path / "l")
    oscompat.refuse_link(tmp_path / "l")   # no-op: O_NOFOLLOW does it


@POSIX
def test_posix_group_functions_are_the_system_calls(monkeypatch):
    import signal
    import subprocess
    seen = []

    class Fake:
        pid = 4242

    def popen(argv, **kw):
        seen.append(("popen", argv, kw))
        return Fake()

    monkeypatch.setattr(subprocess, "Popen", popen)
    assert oscompat.popen_group(["x", "y"], stdin=3).pid == 4242
    assert seen == [("popen", ["x", "y"], {"start_new_session": True, "stdin": 3})]
    monkeypatch.setattr(os, "killpg", lambda pgid, sig: seen.append(("killpg", pgid, sig)))
    oscompat.kill_group(7, signal.SIGTERM)
    assert seen[-1] == ("killpg", 7, signal.SIGTERM)
    assert oscompat.group_alive(7) is True and seen[-1] == ("killpg", 7, 0)

    def gone(pgid, sig):
        raise ProcessLookupError

    def denied(pgid, sig):
        raise PermissionError

    monkeypatch.setattr(os, "killpg", gone)
    assert oscompat.group_alive(7) is False
    monkeypatch.setattr(os, "killpg", denied)
    assert oscompat.group_alive(7) is True
    monkeypatch.setattr(os, "getpgid", lambda pid: 99)
    assert oscompat.group_id(5) == 99


@POSIX
def test_posix_real_group_is_stopped_whole():
    import signal
    proc = oscompat.popen_group(["sleep", "30"])
    assert oscompat.group_alive(proc.pid)
    oscompat.kill_group(proc.pid, signal.SIGKILL)
    proc.wait(timeout=10)
    assert oscompat.group_alive(proc.pid) is False


@WINDOWS
def test_windows_pipe_exchanges_a_line_and_a_missing_pipe_fails_fast(tmp_path):
    address = oscompat.ipc_address(tmp_path / "gatekeeper.sock")
    assert address.startswith("\\\\.\\pipe\\relate-hackathon-")
    started = time.monotonic()
    with pytest.raises(FileNotFoundError):
        oscompat.ipc_call(address, b'{"op":"x"}\n', 5.0, 1000)
    assert time.monotonic() - started < 2
    server = oscompat.IpcServer(address)

    def serve():
        while True:
            try:
                conn = server.accept()
            except OSError:
                return
            with conn:
                conn.settimeout(5)
                raw = conn.readline(1000)
                if raw.startswith(b"silent"):
                    time.sleep(2)
                    continue
                conn.sendall(b'{"echo":' + raw.strip() + b'}\n')

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    try:
        assert oscompat.ipc_call(address, b'"hi"\n', 5.0, 1000) == b'{"echo":"hi"}\n'
        assert oscompat.ipc_call(address, b'"again"\n', 5.0, 1000) == b'{"echo":"again"}\n'
        with pytest.raises(TimeoutError):
            oscompat.ipc_call(address, b"silent\n", 0.5, 1000)
    finally:
        server.close()
    t.join(10)
    assert not t.is_alive()
    with pytest.raises(OSError):
        oscompat.ipc_call(address, b'"x"\n', 1.0, 1000)


@WINDOWS
def test_windows_refuse_link(tmp_path):
    (tmp_path / "t").write_text("x")
    oscompat.refuse_link(tmp_path / "t")
    try:
        os.symlink(tmp_path / "t", tmp_path / "l")
    except OSError:
        pytest.skip("no symlink right on this machine")
    with pytest.raises(OSError):
        oscompat.refuse_link(tmp_path / "l")


@WINDOWS
def test_windows_job_stops_the_grandchild_too():
    import subprocess
    import sys
    code = ("import subprocess,sys;"
            "c=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']);"
            "print(c.pid,flush=True);import time;time.sleep(60)")
    proc = oscompat.popen_group([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    try:
        grandchild = int(proc.stdout.readline())
        assert oscompat.group_alive(proc.pid) is True
        oscompat.kill_group(proc.pid, 0)
        oscompat.kill_group(proc.pid, 15)
        proc.wait(timeout=10)
        deadline = time.monotonic() + 10
        while oscompat.group_alive(proc.pid) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert oscompat.group_alive(proc.pid) is False
        with pytest.raises(ProcessLookupError):
            oscompat.kill_group(proc.pid, 0)
        out = subprocess.run(["tasklist", "/FI", f"PID eq {grandchild}", "/NH"], capture_output=True, text=True).stdout
        assert str(grandchild) not in out
    finally:
        proc.stdout.close()
        if proc.poll() is None:
            proc.kill()


@WINDOWS
def test_windows_pipe_allows_only_the_current_user(tmp_path):
    import ctypes
    from ctypes import wintypes
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv.GetSecurityInfo.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p,
                                    ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p,
                                    ctypes.POINTER(ctypes.c_void_p)]
    adv.GetSecurityInfo.restype = wintypes.DWORD
    adv.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_int]
    adv.GetAclInformation.restype = wintypes.BOOL
    adv.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    adv.GetAce.restype = wintypes.BOOL
    adv.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    adv.ConvertSidToStringSidW.restype = wintypes.BOOL
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    k32.LocalFree.restype = ctypes.c_void_p

    server = oscompat.IpcServer(oscompat.ipc_address(tmp_path / "gatekeeper.sock"))
    try:
        dacl, sd = ctypes.c_void_p(), ctypes.c_void_p()
        # SE_KERNEL_OBJECT = 6, DACL_SECURITY_INFORMATION = 4: the listening instance's own handle
        assert adv.GetSecurityInfo(server._queue[0], 6, 4, None, None, ctypes.byref(dacl), None,
                                   ctypes.byref(sd)) == 0
        try:
            assert dacl.value
            size = (wintypes.DWORD * 3)()   # ACL_SIZE_INFORMATION: AceCount, AclBytesInUse, AclBytesFree
            assert adv.GetAclInformation(dacl, size, ctypes.sizeof(size), 2)
            assert size[0] == 1   # one entry only: no Everyone, Anonymous, administrators or system
            ace = ctypes.c_void_p()
            assert adv.GetAce(dacl, 0, ctypes.byref(ace))
            assert ctypes.c_ubyte.from_address(ace.value).value == 0   # ACCESS_ALLOWED_ACE_TYPE
            sid_text = ctypes.c_void_p()
            assert adv.ConvertSidToStringSidW(ace.value + 8, ctypes.byref(sid_text))   # the SID follows the mask
            try:
                assert ctypes.wstring_at(sid_text.value) == oscompat._current_user_sid()
            finally:
                k32.LocalFree(sid_text)
        finally:
            k32.LocalFree(sd)
    finally:
        server.close()


_LAUNCHER = """
import subprocess, sys
sys.path.insert(0, sys.argv[1])
from gatekeeper import oscompat
child = ("import subprocess, sys, os, time\\n"
         "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'],"
         " stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\\n"
         "open(sys.argv[1] + '.tmp', 'w').write(str(g.pid)); os.replace(sys.argv[1] + '.tmp', sys.argv[1])\\n"
         "time.sleep(60)\\n")
d = subprocess.DEVNULL
p = oscompat.popen_group([sys.executable, "-c", child, sys.argv[2]], outlive=True, stdin=d, stdout=d, stderr=d)
print(p.pid, flush=True)
"""


def _pid_running(pid: int) -> bool:
    import subprocess
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
    return str(pid) in out


def _start_outliving_child(tmp_path):
    """A second Python process starts an `outlive=True` child (which starts a grandchild) and exits. Returns the
    child's pid and the grandchild's pid."""
    import subprocess
    import sys
    src = str(Path(oscompat.__file__).resolve().parent.parent)
    marker = tmp_path / "grandchild.pid"
    out = subprocess.run([sys.executable, "-c", _LAUNCHER, src, str(marker)], capture_output=True, text=True,
                         timeout=60)
    assert out.returncode == 0, out.stderr
    child = int(out.stdout.split()[0])
    deadline = time.monotonic() + 20
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    return child, int(marker.read_text())


@WINDOWS
def test_windows_outlive_child_survives_its_launcher(tmp_path):
    import signal
    child, grandchild = _start_outliving_child(tmp_path)
    try:
        time.sleep(1)   # the launcher is gone by now
        assert _pid_running(child) and _pid_running(grandchild)
        assert oscompat.group_alive(child) is True
    finally:
        try:
            oscompat.kill_group(child, signal.SIGTERM)
        except ProcessLookupError:
            pass


@WINDOWS
def test_windows_group_started_elsewhere_is_found_and_stopped_by_pid(tmp_path):
    import signal
    child, grandchild = _start_outliving_child(tmp_path)
    try:
        assert child not in oscompat._jobs   # this process did not start it
        assert oscompat.group_alive(child) is True
        oscompat.kill_group(child, 0)
        oscompat.kill_group(child, signal.SIGTERM)
        deadline = time.monotonic() + 15
        while (_pid_running(child) or _pid_running(grandchild)) and time.monotonic() < deadline:
            time.sleep(0.2)
        assert not _pid_running(child) and not _pid_running(grandchild)
        assert oscompat.group_alive(child) is False
        with pytest.raises(ProcessLookupError):
            oscompat.kill_group(child, signal.SIGTERM)
    finally:
        try:
            oscompat.kill_group(child, signal.SIGTERM)
        except ProcessLookupError:
            pass
