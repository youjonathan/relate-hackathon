"""The file locks, file opens, command channel and shared-folder writes of the modules that went through `oscompat`:
imports, the lock helpers, `always_on` and `client` over the channel, recorded path text, and the Windows branches
(monkeypatched where Linux can run them). The Windows-only tests run on the GitHub Windows machine."""

import contextlib
import errno
import importlib
import importlib.util
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from gatekeeper import alreadybuilt, always_on, client, oscompat, setupkit

POSIX = pytest.mark.skipif(os.name == "nt", reason="POSIX only")
WINDOWS = pytest.mark.skipif(os.name != "nt", reason="Windows only")

MODULES = ["always_on", "client", "session", "holdernote", "invitecodes", "gatekeeper", "sync", "research", "codexwake",
           "alreadybuilt", "pictures", "teamrelease", "productlive"]
LIVE_MODULES = ["productlive", "liveterm", "liveroutes", "livemeasure", "liveshot", "talkchat"]
SRC = Path(__file__).resolve().parent.parent / "src" / "gatekeeper"


@pytest.mark.parametrize("name", MODULES)
def test_module_imports(name):
    importlib.import_module(f"gatekeeper.{name}")


@pytest.mark.parametrize("name", MODULES)
def test_no_posix_only_names_left(name):
    text = (SRC / f"{name}.py").read_text(encoding="utf-8")
    for bad in ("import fcntl", "fcntl.", "os.O_NONBLOCK", "os.O_NOFOLLOW"):
        assert bad not in text, (name, bad)


_BLOCK_POSIX_ONLY = """
import builtins, importlib, sys
real_import = builtins.__import__
def guarded(name, globals=None, locals=None, fromlist=(), level=0):
    importer = (globals or {}).get("__name__", "")
    if name.split(".")[0] in ("fcntl", "termios", "pty") and importer.startswith("gatekeeper") \
            and importer != "gatekeeper.oscompat":
        raise ImportError("No module named %r (hidden: Windows has none)" % (name,))
    return real_import(name, globals, locals, fromlist, level)
builtins.__import__ = guarded
for name in @@NAMES@@:
    importlib.import_module("gatekeeper." + name)
"""


def test_live_modules_import_without_posix_only_modules():
    """Windows has no `fcntl`, `termios` or `pty`: the live frame's modules, and the modules they import, must still
    import (the live terminal is then simply unavailable). A fresh process refuses those three to every gatekeeper
    module but `oscompat` (which imports `fcntl` inside its POSIX branch), so this process's modules stay as they are."""
    env = dict(os.environ, PYTHONPATH=str(SRC.parent))
    done = subprocess.run([sys.executable, "-c", _BLOCK_POSIX_ONLY.replace("@@NAMES@@", repr(LIVE_MODULES))], env=env,
                          cwd=str(SRC.parent.parent), capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr


# -- the server loop, over the real channel of this system

class _Stub(always_on.AlwaysOn):
    """The socket part of `AlwaysOn` alone: `bind`, the accept loop and the connection loop, with a one-line answer."""

    def __init__(self, sock_path):
        self.copy = SimpleNamespace(socket_path=Path(sock_path))
        self._listener = None
        self._threads = []

    def _answer(self, raw):
        request = json.loads(raw.decode("utf-8"))
        return {"ok": True, "echo": request}


def _serve(tmp_path):
    stub = _Stub(tmp_path / client.SOCKET_NAME)
    stub.bind()
    t = threading.Thread(target=stub._accept_loop, daemon=True)
    t.start()
    return stub, t


class _Closed:
    """What `_accept_loop` finds in `_listener` once the server is told to stop: `accept` fails the way a closed one does."""

    def accept(self):
        raise OSError(errno.EBADF, "closed")


def _stop(stub, t):
    # On Linux neither `close` nor `shutdown` wakes a thread blocked in `accept` on a listening socket. So: swap in a
    # listener whose `accept` fails (the loop ends on that `OSError`), make one throwaway connection so the blocked
    # `accept` returns, then close the real one.
    real = stub._listener
    stub._listener = _Closed()
    if isinstance(real, socket.socket):
        with contextlib.suppress(OSError):
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as poke, client.socket_address(stub.copy.socket_path) as address:
                poke.settimeout(2)
                poke.connect(address)
    with contextlib.suppress(OSError):
        real.close()
    t.join(5)
    assert not t.is_alive()


def test_round_trip_over_the_channel(tmp_path):
    stub, t = _serve(tmp_path)
    try:
        assert client.call(tmp_path, {"op": "ping", "n": 1}) == {"ok": True, "echo": {"op": "ping", "n": 1}}
        assert client.call(tmp_path, {"op": "ping", "n": 2}) == {"ok": True, "echo": {"op": "ping", "n": 2}}
    finally:
        _stop(stub, t)


def test_a_missing_server_is_not_listening(tmp_path):
    with pytest.raises(client.GatekeeperDown, match="not listening"):
        client.call(tmp_path, {"op": "ping"})


@POSIX
def test_posix_server_is_a_socket_with_mode_0600(tmp_path):
    import stat
    stub, t = _serve(tmp_path)
    try:
        st = os.lstat(tmp_path / client.SOCKET_NAME)
        assert stat.S_ISSOCK(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o600
    finally:
        _stop(stub, t)


# -- the Windows branches, on this system through stand-ins

class _FakePipeServer:
    made = []

    def __init__(self, address):
        self.address = address
        _FakePipeServer.made.append(address)

    def close(self):
        pass


def test_windows_bind_serves_a_pipe_and_leaves_a_marker(tmp_path, monkeypatch):
    monkeypatch.setattr(oscompat, "IS_WINDOWS", True)
    monkeypatch.setattr(oscompat, "IpcServer", _FakePipeServer, raising=False)
    monkeypatch.setattr(oscompat, "ipc_address", lambda p: "PIPE:" + Path(p).name)
    stub = _Stub(tmp_path / client.SOCKET_NAME)
    stub.bind()
    assert isinstance(stub._listener, _FakePipeServer) and stub._listener.address == "PIPE:gatekeeper.sock"
    assert (tmp_path / client.SOCKET_NAME).read_text() == ""  # the marker that says "up" to a look at the path
    stub.bind()  # a marker left by a killed run is replaced, never refused
    assert (tmp_path / client.SOCKET_NAME).exists()


def test_windows_call_maps_the_channel_errors_as_the_socket_does(tmp_path, monkeypatch):
    monkeypatch.setattr(oscompat, "IS_WINDOWS", True)
    seen = {}

    def fake(address, data, timeout, max_answer):
        seen.update(address=address, data=data)
        raise result

    monkeypatch.setattr(oscompat, "ipc_call", fake, raising=False)
    monkeypatch.setattr(oscompat, "ipc_address", lambda p: "PIPE:x")
    result = FileNotFoundError()
    with pytest.raises(client.GatekeeperDown, match="not listening"):
        client.call(tmp_path, {"op": "ping"})
    assert seen["address"] == "PIPE:x" and seen["data"] == b'{"op": "ping"}\n'
    result = TimeoutError()
    with pytest.raises(client.NoAnswer, match="did not answer"):
        client.call(tmp_path, {"op": "ping"})
    result = OSError(errno.EPIPE, "closed")
    with pytest.raises(client.NoAnswer):
        client.call(tmp_path, {"op": "ping"})
    monkeypatch.setattr(oscompat, "ipc_call", lambda *a: b'{"ok": true}\n', raising=False)
    assert client.call(tmp_path, {"op": "ping"}) == {"ok": True}
    monkeypatch.setattr(oscompat, "ipc_call", lambda *a: b"not json\n", raising=False)
    with pytest.raises(client.NoAnswer):
        client.call(tmp_path, {"op": "ping"})


def test_kit_python_path_follows_the_system(tmp_path, monkeypatch):
    kit = tmp_path / "kit"
    (kit / ".venv").mkdir(parents=True)
    (kit / "requirements.txt").write_text("x\n")
    calls = []
    monkeypatch.setattr(setupkit, "venv_python", lambda root: calls.append(root) or Path("/nonexistent/python"))
    assert always_on.kit_ready(kit) is False
    assert calls == [kit]


def test_relative_is_the_project_relative_text(tmp_path):
    root = (tmp_path / "proj").resolve()
    (root / "sub").mkdir(parents=True)
    run = SimpleNamespace(cwd=root, folder=root)
    assert alreadybuilt._relative(run, str(root / "sub" / "f.txt")) == "sub/f.txt"
    assert alreadybuilt._relative(run, "sub/g.txt") == "sub/g.txt"
    assert alreadybuilt._relative(run, str(root)) == "."
    assert alreadybuilt._relative(run, str(tmp_path / "other.txt")) == "../other.txt"
    for raw in (str(root / "sub" / "f.txt"), "sub/g.txt", str(tmp_path / "x")):
        assert alreadybuilt._relative(run, raw) == os.path.relpath(os.path.realpath(root / raw if not os.path.isabs(raw) else raw),
                                                                  os.path.realpath(root)).replace(os.sep, "/")  # the record has forward slashes


def test_the_refuse_link_check_runs_before_a_read_on_windows(tmp_path, monkeypatch):
    from gatekeeper import pictures, sync
    target = tmp_path / "t.bin"
    target.write_bytes(b"abc")
    seen = []
    monkeypatch.setattr(oscompat, "refuse_link", lambda p: seen.append(Path(p)) or (_ for _ in ()).throw(OSError(errno.ELOOP, "link")))
    assert pictures.read_plain(target) is None
    with pytest.raises(sync._Refused):
        sync._read_file(target, 10)
    assert seen == [target, target]


# -- the shared folder's temporary-file-then-rename writes

def test_sync_export_goes_through_oscompat_replace(tmp_path, monkeypatch):
    from gatekeeper import sync
    calls = []
    real = oscompat.replace
    monkeypatch.setattr(oscompat, "replace", lambda a, b: calls.append((Path(a).name, Path(b).name)) or real(a, b))
    target = tmp_path / "x.slip"
    sync._write_new(target, b"hello")
    assert calls and calls[0][1] == "x.slip" and target.read_bytes() == b"hello"


def test_bridge_has_its_own_retry_and_kit_python(tmp_path, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("bridge_for_test", SRC.parent.parent / "tools" / "shared-bridge" / "bridge.py")
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    # POSIX: the plain call
    (tmp_path / "a").write_text("1")
    (tmp_path / "b").write_text("0")
    bridge._replace(str(tmp_path / "a"), str(tmp_path / "b"))
    assert (tmp_path / "b").read_text() == "1"
    assert bridge._kit_python("K").replace("\\", "/") == ("K/.venv/bin/python" if os.name != "nt" else "K/.venv/Scripts/python.exe")
    # Windows rule, on any system: PermissionError is tried again, then raised
    monkeypatch.setattr(bridge, "_IS_WINDOWS", True)
    tries = []
    state = {"fail": 3}

    def flaky(src, dst):
        tries.append(1)
        if state["fail"]:
            state["fail"] -= 1
            raise PermissionError("in use")

    monkeypatch.setattr(bridge.os, "replace", flaky)
    bridge._replace("s", "d")
    assert len(tries) == 4
    state["fail"] = 10 ** 9
    monkeypatch.setattr(bridge.time, "sleep", lambda s: monkeypatch.setattr(bridge.time, "monotonic", lambda: 10 ** 9))
    with pytest.raises(PermissionError):
        bridge._replace("s", "d")
    assert bridge._kit_python("K").replace("\\", "/") == "K/.venv/Scripts/python.exe"
    with pytest.raises(OSError):
        link = tmp_path / "ln"
        monkeypatch.setattr(bridge.os.path, "islink", lambda p: True)
        bridge._refuse_link(link)


# -- the locks

def test_pending_lock_helpers_exclude_a_second_handle(tmp_path):
    """`client.note` appends under the lock `up` takes the file away under: while one handle holds it, a second cannot."""
    a = os.open(tmp_path / client.PENDING_LOCK_NAME, os.O_RDWR | os.O_CREAT, 0o600)
    b = os.open(tmp_path / client.PENDING_LOCK_NAME, os.O_RDWR)
    try:
        oscompat.flock(a, oscompat.LOCK_EX)
        with pytest.raises(BlockingIOError):
            oscompat.flock(b, oscompat.LOCK_EX | oscompat.LOCK_NB)
    finally:
        os.close(a)
        os.close(b)


def test_note_then_up_takes_the_file_under_the_lock(tmp_path):
    client.note(tmp_path, {"op": "submit", "request": {"action": "x"}})
    lines = (tmp_path / client.PENDING_NAME).read_bytes().split(b"\n")
    assert len(lines) == 2 and lines[1] == b"" and b"\r" not in lines[0]
    assert json.loads(lines[0])["request"] == {"op": "submit", "request": {"action": "x"}}  # the line holds the whole request


def test_in_use_sees_a_held_copy_lock(tmp_path):
    from gatekeeper import session
    copy = tmp_path / "c1"
    copy.mkdir()
    held = os.open(copy / ".gatekeeper.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        oscompat.flock(held, oscompat.LOCK_EX | oscompat.LOCK_NB)
        assert session._in_use(tmp_path) == "c1"
    finally:
        os.close(held)
    assert session._in_use(tmp_path) is None


def test_holdernote_lock_excludes_a_second_handle(tmp_path):
    from gatekeeper import holdernote
    seen = {}
    with holdernote._locked(tmp_path):
        folder = next(p for p in tmp_path.rglob("given-back.lock"))
        other = os.open(folder, os.O_RDWR)
        try:
            with pytest.raises(BlockingIOError):
                oscompat.flock(other, oscompat.LOCK_EX | oscompat.LOCK_NB)
            seen["held"] = True
        finally:
            os.close(other)
    assert seen["held"]


# -- Windows only

@WINDOWS
def test_windows_pipe_is_not_a_socket_file_and_round_trips(tmp_path):
    stub, t = _serve(tmp_path)
    try:
        assert oscompat.ipc_address(tmp_path / client.SOCKET_NAME).startswith("\\\\.\\pipe\\")
        assert client.call(tmp_path, {"op": "ping"})["ok"] is True
        long = {"op": "ping", "text": "x" * 200_000}
        assert client.call(tmp_path, long)["echo"] == long
    finally:
        _stop(stub, t)


@WINDOWS
def test_windows_a_missing_pipe_is_not_listening(tmp_path):
    with pytest.raises(client.GatekeeperDown, match="not listening"):
        client.call(tmp_path / "nothing-here", {"op": "ping"})


# -- a request over the line limit gets the error answer on every system (the pipe gives it whole: nothing to throw away)

class _OneMessage:
    """A connection that gives one over-long message, as `IpcConn.readline` does (limit + 1 bytes, no newline), then
    would wait for ever if asked for more."""

    def __init__(self):
        self.sent = []
        self.reads = 0

    def settimeout(self, seconds):
        pass

    def readline(self, limit):
        self.reads += 1
        if self.reads == 1:
            return b"x" * limit
        raise AssertionError("asked for the rest of a message that arrives whole")

    def sendall(self, data):
        self.sent.append(data)
        raise OSError("the caller went away")   # ends the loop after the first answer

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


def test_a_request_over_the_limit_is_answered_at_once_on_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(always_on.oscompat, "IS_WINDOWS", True)
    stub = _Stub(tmp_path / client.SOCKET_NAME)
    conn = _OneMessage()
    stub._serve_connection(conn)
    assert conn.reads == 1
    assert b"the request is longer than 1 MB" in conn.sent[0]


@WINDOWS
def test_windows_a_request_over_the_limit_gets_the_error_answer(tmp_path):
    stub, t = _serve(tmp_path)
    try:
        address = oscompat.ipc_address(tmp_path / client.SOCKET_NAME)
        data = b"x" * (client.MAX_LINE + 10) + b"\n"
        answer = json.loads(oscompat.ipc_call(address, data, 10.0, 8 * client.MAX_LINE))
        assert answer["ok"] is False and "longer than 1 MB" in answer["error"]
    finally:
        _stop(stub, t)


# -- the bridge's git children are ended with what they started, on Windows too

def _load_bridge():
    spec = importlib.util.spec_from_file_location(
        "bridge_kill_test", SRC.parent.parent / "tools" / "shared-bridge" / "bridge.py")
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    return bridge


def test_bridge_windows_branch_uses_taskkill_and_a_process_group(monkeypatch):
    bridge = _load_bridge()
    monkeypatch.setattr(bridge, "_IS_WINDOWS", True)
    monkeypatch.setattr(bridge.subprocess, "CREATE_NEW_PROCESS_GROUP", 512, raising=False)
    assert bridge._group_kwargs() == {"creationflags": 512}
    calls, killed = [], []
    monkeypatch.setattr(bridge.subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw)))
    child = SimpleNamespace(pid=4242, kill=lambda: killed.append(True))
    bridge._kill_tree(child)
    assert calls[0][0] == ["taskkill", "/T", "/F", "/PID", "4242"] and calls[0][1]["timeout"] > 0 and killed == [True]
    # a taskkill that cannot run (or hangs) does not stop the plain kill
    def broken(cmd, **kw):
        raise bridge.subprocess.TimeoutExpired(cmd, 15)
    monkeypatch.setattr(bridge.subprocess, "run", broken)
    bridge._kill_tree(child)
    assert killed == [True, True]
    monkeypatch.setattr(bridge.os, "killpg", lambda *a: pytest.fail("killpg on Windows"), raising=False)
    bridge.GitBridge.end_child(child, kill=True)


def test_bridge_run_group_raises_the_timeout_after_ending_the_tree_on_windows(monkeypatch):
    bridge = _load_bridge()
    monkeypatch.setattr(bridge, "_IS_WINDOWS", True)
    ended = []

    class Child:
        pid = 7
        returncode = 0

        def __init__(self):
            self.n = 0

        def communicate(self, *a, **k):
            self.n += 1
            if self.n == 1:
                raise bridge.subprocess.TimeoutExpired("git", 1)
            return b"", b""

    monkeypatch.setattr(bridge.subprocess, "Popen", lambda cmd, **kw: Child())
    monkeypatch.setattr(bridge, "_kill_tree", lambda p, hard=True: ended.append(p.pid))
    with pytest.raises(bridge.subprocess.TimeoutExpired):
        bridge.run_group(["git", "fetch"], {}, 1, None)
    assert ended == [7]


@WINDOWS
def test_windows_bridge_stops_a_sleeping_child_and_its_grandchild(tmp_path):
    bridge = _load_bridge()
    marker = tmp_path / "grandchild.pid"
    code = ("import subprocess, sys, time\n"
            "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
            f"open({str(marker)!r}, 'w').write(str(g.pid))\n"
            "time.sleep(120)\n")
    started = time.monotonic()
    with pytest.raises(bridge.subprocess.TimeoutExpired):
        bridge.run_group([sys.executable, "-c", code], dict(os.environ), 5, str(tmp_path))
    assert time.monotonic() - started < 60
    gpid = int(marker.read_text())
    deadline = time.monotonic() + 10
    while oscompat.pid_alive(gpid) and time.monotonic() < deadline:
        time.sleep(0.2)
    assert not oscompat.pid_alive(gpid)
