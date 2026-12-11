"""The file locks, file opens, command channel and shared-folder writes of the modules that went through `oscompat`:
imports, the lock helpers, `always_on` and `client` over the channel, recorded path text, and the Windows branches
(monkeypatched where Linux can run them). The Windows-only tests run on the GitHub Windows machine."""

import errno
import importlib
import json
import os
import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from gatekeeper import alreadybuilt, always_on, client, oscompat, setupkit

POSIX = pytest.mark.skipif(os.name == "nt", reason="POSIX only")
WINDOWS = pytest.mark.skipif(os.name != "nt", reason="Windows only")

MODULES = ["always_on", "client", "session", "holdernote", "invitecodes", "gatekeeper", "sync", "research", "codexwake",
           "alreadybuilt", "pictures", "teamrelease"]
SRC = Path(__file__).resolve().parent.parent / "src" / "gatekeeper"


@pytest.mark.parametrize("name", MODULES)
def test_module_imports(name):
    importlib.import_module(f"gatekeeper.{name}")


@pytest.mark.parametrize("name", MODULES)
def test_no_posix_only_names_left(name):
    text = (SRC / f"{name}.py").read_text(encoding="utf-8")
    for bad in ("import fcntl", "fcntl.", "os.O_NONBLOCK", "os.O_NOFOLLOW"):
        assert bad not in text, (name, bad)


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


def _stop(stub, t):
    stub._listener.close()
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
                                                                  os.path.realpath(root))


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
    assert json.loads(lines[0])["request"] == {"action": "x"}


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
