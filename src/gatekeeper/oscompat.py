"""Where the operating systems differ: file locks, replacing a file, and the path text a signed record holds.

Nothing here imports `fcntl` or `msvcrt` at module level on the wrong system: on POSIX (Mac, Linux) the names below
ARE the `fcntl` ones, so swapping `fcntl.flock` for `oscompat.flock` changes nothing there; on Windows they are
small functions over `msvcrt.locking`.

File locks (`flock`, `LOCK_SH`, `LOCK_EX`, `LOCK_NB`, `LOCK_UN`)
    Every lock the code takes is `fcntl.flock(x, op)` with `op` one of `LOCK_EX`, `LOCK_EX | LOCK_NB` or `LOCK_UN`
    (survey: always_on.py:187, client.py:147, demotests.py:337, gatekeeper.py:490, hooks.py:657, invitecodes.py:390,
    session.py:709, overnight/merge.py:501 and :505, overnight/runner.py:180 and :184). `x` is a raw descriptor from
    `os.open` (always_on, client, demotests, gatekeeper, hooks, session) or a file object from `open(path, "a")`
    (invitecodes, merge, runner). `lockf` is not used anywhere. The non-blocking callers catch `OSError` or
    `BlockingIOError` for "somebody else holds it". `flock` here takes either kind of `x`.
    On Windows the lock is on byte 0 of the file (`msvcrt.locking`, which locks from the current position, so the
    position is moved to 0 for the call and put back after; callers need not seek). Contention with `LOCK_NB`
    raises `BlockingIOError`; without it the call waits (polling) until it has the lock. `LOCK_SH` is taken as
    exclusive, because msvcrt has no shared lock. `LOCK_UN` releases byte 0 and is safe when nothing is held. Closing
    the file releases the lock, as with `fcntl`. Two handles on one file exclude each other, also in one process.
    A caller that shares one descriptor between threads must not lock it from two threads at once (the position
    is moved for the call).
    Locking the same descriptor twice differs: `fcntl.flock` lets a second lock on a descriptor that already holds
    it succeed (the lock is per open file description), while `msvcrt` fails a second non-blocking lock on that
    descriptor with `BlockingIOError`, and a blocking one waits forever (nothing can release it). No caller does
    this today; the wiring piece must never lock a descriptor it already holds, and must open a second handle if
    two owners need the lock.

Other `fcntl`-shaped or POSIX-only uses the survey found (nothing here handles them; the wiring piece must)
    - No other `fcntl` call exists (no `F_GETFL`, `F_SETFL`, `fcntl.fcntl`, `lockf`).
    - `os.O_NONBLOCK` on `os.open` (sync.py:70 and :323, research.py:179, invitecodes.py:145, codexwake.py:57) so a
      named pipe never blocks the open: Windows has no `os.O_NONBLOCK`; use `getattr(os, "O_NONBLOCK", 0)` and
      check with `os.stat` that the target is a regular file before reading.
    - `os.O_NOFOLLOW` (sync.py:70, codexwake.py:57; and the `dir_fd` open in demotests.py before :337): Windows has
      neither; use `getattr(os, "O_NOFOLLOW", 0)` and refuse a link with `os.path.islink` / `Path.is_symlink`
      before opening. `os.open(..., dir_fd=)` is not supported on Windows.
    - The mode in `os.open(path, flags, 0o600)` is ignored on Windows (harmless).

`replace(src, dst)`
    POSIX: `os.replace`. Windows: `os.replace` again for up to about 2 seconds while it raises `PermissionError`
    (the target is open in another program, a virus scanner, a sync client), then the last error is raised.

`record_path(path, root)` and `local_path(recorded, root)`
    A signed record holds a file's path relative to the working folder, with forward slashes. Today
    hooks.py turns a path into that text in `Run.changed_paths` (hooks.py:1964-1965):
    `os.path.relpath(os.path.realpath(path), os.path.realpath(self.folder))`, and alreadybuilt.py:_relative (611)
    does the same. Both give "." for the folder itself, "../x" for something outside, and follow symbolic links
    (`realpath`) on both sides; a relative `path` is read from the process's own folder (the callers join it to
    the call's folder first). `record_path` is exactly that text on POSIX; on Windows it is the same call with
    `\\` turned to `/`, a `\\\\?\\` prefix dropped and drive letters compared without case (`ntpath.relpath` does
    that). Paths on different drives raise `ValueError`, as `relpath` does (hooks.py:1966 catches that).
    The callers' own filters (outside the folder, ".", too long) stay with the callers.
    `local_path` is the inverse: the recorded text back to a `Path` under `root` on this machine.

`ipc_address(sock_path)` and the pipe (`IpcServer`, `ipc_call`, `IpcConn`)
    Today `always_on.py` serves a Unix socket (`gatekeeper.sock`, mode 0600, one JSON object per line, lines up
    to MAX_LINE, an idle timeout per connection) and `client.py:call` talks to it (connect, one line out, read to
    the first newline, a deadline). POSIX is left to those callers: nothing here wraps the socket code, so Mac
    behaviour cannot change; `IpcServer` and `ipc_call` raise `RuntimeError` there. On Windows they carry the
    same bytes (the whole line, newline included, is one pipe message) over `multiprocessing.connection`
    (`AF_PIPE`), named by `ipc_address`: `\\\\.\\pipe\\<PRODUCT_NAME>-<16 hex of sha256 of the absolute, case-folded
    socket path>`, so two copies on one machine never share a pipe. A pipe that does not exist fails at once with
    `FileNotFoundError`, an `OSError` like the missing socket the callers already handle as "not listening". A
    pipe that is busy or silent fails with `TimeoutError` (also an `OSError`, as `socket.timeout` is). Who may
    open it: only the user running `up`, as the socket's mode 0600 does on the Mac. The server creates every
    instance itself with `CreateNamedPipeW` (through `ctypes`, not `multiprocessing`'s listener, which cannot set
    security), with a protected access list that names only the current user's SID (`D:P(A;;GA;;;<sid>)`, the SID
    read from the process token) and `PIPE_REJECT_REMOTE_CLIENTS`, so nobody else, administrators and the system
    included, and no machine over the network, can open it. The pipe is a message pipe, as `multiprocessing`'s
    client expects, so the framing is the same: one message per line. The first instance of the name is created
    with `FILE_FLAG_FIRST_PIPE_INSTANCE`, so another program cannot squat the name before `up` starts.
    `IpcConn` has the pieces of a socket the server loop uses: `settimeout`, `readline(limit)`, `sendall`,
    `close`, and works as a context manager. `IpcServer.accept()` raises `OSError` after `close()`, as an
    accept on a closed socket does.

Helpers for the non-socket points above: `O_NONBLOCK` and `O_NOFOLLOW` (the real flags on POSIX, 0 on Windows),
and `refuse_link(path)` (no-op on POSIX, where `O_NOFOLLOW` does it; on Windows raises `OSError` with
`ELOOP` for a symbolic link or junction, so call it before the `os.open`).

Process groups (`popen_group`, `kill_group`, `group_alive`, `group_id`)
    Survey: every helper is started with `start_new_session=True`, stopped with `os.killpg(pgid, sig)`, and
    asked "anyone left?" with `os.killpg(pgid, 0)` (procs.py:96, safety.py:160/171, merge.py:179/188,
    runner.py:801/849, claudecode.py:185-223, demotests.py:260-374). On POSIX the functions are exactly those
    calls. On Windows the child starts suspended in a new process group, is put into a job object with
    KILL_ON_JOB_CLOSE (nothing outlives this process), then resumed, so no grandchild escapes. The job is kept in
    a table keyed by the child's pid. `kill_group(pid, sig)` stops the whole job for any `sig` except 0, which only
    checks: both raise `ProcessLookupError` when nothing is left (or no job is known), as `os.killpg` does.

Asking about other processes (`pid_alive`, `process_command`, `parent_pid`, `process_name`, `process_start`)
    `os.kill(pid, 0)` on Windows does not check a process: Python turns any signal other than CTRL_C_EVENT and
    CTRL_BREAK_EVENT into `TerminateProcess`, so it KILLS it. Nothing may call it there; `pid_alive` is the check.
    POSIX: `pid_alive` is `os.kill(pid, 0)` (no such process -> False, not ours to signal -> True) and
    `process_command`, `parent_pid` and `process_name` are `ps -p PID -o command=`, `-o ppid=` and `-o comm=` (name
    cut to its base name), exactly what start.py, invitecodes.py and crew.py ran. Windows: `pid_alive` opens the
    process with PROCESS_QUERY_LIMITED_INFORMATION and compares `GetExitCodeProcess` with STILL_ACTIVE (an
    access-denied open means it exists: True; any other failure: None, "cannot tell"; nothing is ever sent to it).
    `parent_pid` and `process_name` (the program's name without `.exe`) read a `CreateToolhelp32Snapshot` list;
    `process_start` is the process's creation time as text (`GetProcessTimes`; None on POSIX, where holders.py
    reads `ps -o lstart=` itself). `process_command` is the full command line, read by PowerShell
    (`Get-CimInstance Win32_Process`, `.CommandLine`, `-NoProfile`, a timeout): a command line lives in the other
    process's memory and no documented call reads it, so the choice was between that and walking the other process's
    PEB by hand with offsets that differ by bitness; the CIM class is documented and works for any process the
    user's own account may see. It costs a PowerShell start (a fraction of a second); None when it cannot be read.
    `lsof` has no Windows form: start.py's `processes_in` answers None ("cannot tell").

`IS_WINDOWS` is `os.name == "nt"`.
"""
import errno
import hashlib
import os
import signal
import subprocess
import threading
import time
from pathlib import Path

from .name import PRODUCT_NAME

IS_WINDOWS = os.name == "nt"

if not IS_WINDOWS:
    import fcntl

    flock = fcntl.flock
    LOCK_SH = fcntl.LOCK_SH
    LOCK_EX = fcntl.LOCK_EX
    LOCK_NB = fcntl.LOCK_NB
    LOCK_UN = fcntl.LOCK_UN

    def replace(src, dst) -> None:
        os.replace(src, dst)

    def _real(p) -> str:
        return os.path.realpath(p)

    def _slashes(text: str) -> str:
        return text
else:
    import msvcrt

    LOCK_SH = 1   # the same numbers `fcntl` uses
    LOCK_EX = 2
    LOCK_NB = 4
    LOCK_UN = 8

    _POLL = 0.02   # seconds between tries of a waiting lock
    _POLL_MAX = 0.1
    _BUSY = (errno.EACCES, errno.EDEADLK, errno.EAGAIN)

    def flock(f, operation: int) -> None:
        """`fcntl.flock` over byte 0 of the file `f` (a descriptor or a file object). See the module docstring."""
        fd = f if isinstance(f, int) else f.fileno()
        here = os.lseek(fd, 0, os.SEEK_CUR)
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            if operation & LOCK_UN:
                try:
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass   # nothing was held
                return
            wait = _POLL
            while True:
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    return
                except OSError as e:
                    if e.errno not in _BUSY:
                        raise
                    if operation & LOCK_NB:
                        raise BlockingIOError(errno.EAGAIN, "the file is locked by another handle") from None
                time.sleep(wait)
                wait = min(wait * 2, _POLL_MAX)
        finally:
            os.lseek(fd, here, os.SEEK_SET)

    _REPLACE_FOR = 2.0   # seconds `replace` keeps trying

    def replace(src, dst) -> None:
        end = time.monotonic() + _REPLACE_FOR
        while True:
            try:
                os.replace(src, dst)
                return
            except PermissionError:
                if time.monotonic() >= end:
                    raise
                time.sleep(0.05)

    def _real(p) -> str:
        out = os.path.realpath(p)
        if out.startswith("\\\\?\\") and len(out) > 6 and out[5] == ":":
            out = out[4:]   # `\\?\C:\x` -> `C:\x`
        return out

    def _slashes(text: str) -> str:
        return text.replace("\\", "/")


def record_path(path, root) -> str:
    """The path as a signed record holds it: relative to `root`, forward slashes. See the module docstring."""
    return _slashes(os.path.relpath(_real(path), _real(root)))


def local_path(recorded: str, root) -> Path:
    """The inverse of `record_path`: the recorded text as a path on this machine, under `root`."""
    return Path(root).joinpath(*[part for part in recorded.split("/") if part])


# -- the non-socket POSIX points --

O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def refuse_link(path) -> None:
    """Windows has no `O_NOFOLLOW`: refuse a symbolic link (or junction) before opening. No-op on POSIX."""
    if IS_WINDOWS and (os.path.islink(path) or (hasattr(os.path, "isjunction") and os.path.isjunction(path))):
        raise OSError(errno.ELOOP, "refusing to follow a link", str(path))


# -- talking to `up` --

def _pipe_name(sock_path) -> str:
    key = os.path.abspath(os.fspath(sock_path)).casefold()
    return f"\\\\.\\pipe\\{PRODUCT_NAME}-{hashlib.sha256(key.encode('utf-8')).hexdigest()[:16]}"


def ipc_address(sock_path) -> str:
    """Where `up` is reached: the socket path itself on POSIX, a pipe name on Windows."""
    return os.fspath(sock_path) if not IS_WINDOWS else _pipe_name(sock_path)


if IS_WINDOWS:
    import ctypes
    import _winapi
    from ctypes import wintypes
    from multiprocessing.connection import Client, PipeConnection

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _adv = ctypes.WinDLL("advapi32", use_last_error=True)

    _TOKEN_QUERY = 0x0008
    _TOKEN_USER = 1
    _SDDL_REVISION_1 = 1
    _PIPE_ACCESS_DUPLEX = 0x00000003
    _FILE_FLAG_OVERLAPPED = 0x40000000
    _FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000
    _PIPE_TYPE_MESSAGE = 0x00000004
    _PIPE_READMODE_MESSAGE = 0x00000002
    _PIPE_WAIT = 0x00000000
    _PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
    _PIPE_UNLIMITED_INSTANCES = 255
    _PIPE_BUFSIZE = 8192
    _WAIT_FOREVER = 0xFFFFFFFF   # NMPWAIT_WAIT_FOREVER
    _INVALID_HANDLE = (1 << (8 * ctypes.sizeof(ctypes.c_void_p))) - 1

    class _SecurityAttributes(ctypes.Structure):
        _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                    ("bInheritHandle", wintypes.BOOL)]

    class _TokenUser(ctypes.Structure):
        _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]

    _k32.GetCurrentProcess.argtypes = []
    _k32.GetCurrentProcess.restype = wintypes.HANDLE
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.LocalFree.argtypes = [ctypes.c_void_p]
    _k32.LocalFree.restype = ctypes.c_void_p
    _k32.CreateNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                      wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    _k32.CreateNamedPipeW.restype = wintypes.HANDLE
    _adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    _adv.OpenProcessToken.restype = wintypes.BOOL
    _adv.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                         ctypes.POINTER(wintypes.DWORD)]
    _adv.GetTokenInformation.restype = wintypes.BOOL
    _adv.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    _adv.ConvertSidToStringSidW.restype = wintypes.BOOL
    _adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    _adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL

    def _fail(what: str):
        raise ctypes.WinError(ctypes.get_last_error())

    def _current_user_sid() -> str:
        """The text form (`S-1-5-...`) of the user this process runs as, read from the process token."""
        token = wintypes.HANDLE()
        if not _adv.OpenProcessToken(_k32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)):
            _fail("OpenProcessToken")
        try:
            size = wintypes.DWORD()
            _adv.GetTokenInformation(token, _TOKEN_USER, None, 0, ctypes.byref(size))   # sizes the buffer
            if not size.value:
                _fail("GetTokenInformation")
            buf = ctypes.create_string_buffer(size.value)
            if not _adv.GetTokenInformation(token, _TOKEN_USER, buf, size.value, ctypes.byref(size)):
                _fail("GetTokenInformation")
            sid = ctypes.cast(buf, ctypes.POINTER(_TokenUser)).contents.Sid
            text = ctypes.c_void_p()
            if not _adv.ConvertSidToStringSidW(sid, ctypes.byref(text)):
                _fail("ConvertSidToStringSidW")
            try:
                return ctypes.wstring_at(text.value)
            finally:
                _k32.LocalFree(text)
        finally:
            _k32.CloseHandle(token)

    def _create_pipe_instance(address: str, sid: str, first: bool) -> int:
        """One server instance of the pipe, readable and writable by `sid` alone (a protected access list, so
        nothing is inherited), with remote clients refused. `first` adds FILE_FLAG_FIRST_PIPE_INSTANCE."""
        sd = ctypes.c_void_p()
        if not _adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(f"D:P(A;;GA;;;{sid})", _SDDL_REVISION_1,
                                                                         ctypes.byref(sd), None):
            _fail("ConvertStringSecurityDescriptorToSecurityDescriptorW")
        try:
            attrs = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), sd.value, False)
            flags = _PIPE_ACCESS_DUPLEX | _FILE_FLAG_OVERLAPPED | (_FILE_FLAG_FIRST_PIPE_INSTANCE if first else 0)
            mode = _PIPE_TYPE_MESSAGE | _PIPE_READMODE_MESSAGE | _PIPE_WAIT | _PIPE_REJECT_REMOTE_CLIENTS
            handle = _k32.CreateNamedPipeW(address, flags, mode, _PIPE_UNLIMITED_INSTANCES, _PIPE_BUFSIZE,
                                           _PIPE_BUFSIZE, _WAIT_FOREVER, ctypes.byref(attrs))
            if not handle or handle == _INVALID_HANDLE:
                _fail("CreateNamedPipeW")
            return handle
        finally:
            _k32.LocalFree(sd)

    def _connect(address: str, timeout: float):
        """`Client` with a deadline: a missing pipe raises `FileNotFoundError` at once; a busy one waits up to
        `timeout` seconds, then `TimeoutError`."""
        box: dict = {}

        def work():
            try:
                box["conn"] = Client(address, family="AF_PIPE")
            except BaseException as e:  # carried to the caller
                box["error"] = e
            if box.get("abandoned") and "conn" in box:
                box["conn"].close()

        t = threading.Thread(target=work, daemon=True, name="ipc-connect")
        t.start()
        t.join(timeout)
        if t.is_alive():
            box["abandoned"] = True
            raise TimeoutError("the pipe did not accept the connection in time")
        if "error" in box:
            raise box["error"]
        return box["conn"]

    class IpcConn:
        """One end of a connection, with the socket pieces the server loop and the client use."""

        def __init__(self, conn, max_message: int):
            self._conn = conn
            self._timeout: float | None = None
            self._max = max_message

        def settimeout(self, seconds: float | None) -> None:
            self._timeout = seconds

        def readline(self, limit: int) -> bytes:
            """The next message (one line, newline included). `b""` when the other end closed. A message longer
            than `limit` comes back as `limit + 1` bytes not ending in a newline, as a socket reader sees it."""
            if self._timeout is not None and not self._conn.poll(self._timeout):
                raise TimeoutError("no message within the time allowed")
            try:
                data = self._conn.recv_bytes(self._max)
            except EOFError:
                return b""
            if len(data) > limit:
                return data[:limit] + b"\0"
            return data

        def sendall(self, data: bytes) -> None:
            self._conn.send_bytes(data)

        def close(self) -> None:
            self._conn.close()

        def __enter__(self):
            return self

        def __exit__(self, *exc) -> None:
            self.close()

    class IpcServer:
        """The server end: `accept()` blocks for the next client. `close()` wakes a blocked `accept`.
        Only the current user can open the pipe, and only from this machine (see the module docstring)."""

        def __init__(self, address: str, max_message: int = 8_000_000):
            self.address = address
            self._max = max_message
            self._closed = False
            self._lock = threading.Lock()
            self._sid = _current_user_sid()
            self._queue = [_create_pipe_instance(address, self._sid, True)]   # the listening instances

        def accept(self) -> IpcConn:
            # a new instance is queued before waiting, so a client never meets a gap with no free instance
            with self._lock:
                if self._closed:
                    raise OSError(errno.EBADF, "the pipe is closed")
                self._queue.append(_create_pipe_instance(self.address, self._sid, False))
                handle = self._queue.pop(0)
            try:
                ov = _winapi.ConnectNamedPipe(handle, overlapped=True)
            except OSError as e:
                if e.winerror != _winapi.ERROR_NO_DATA:   # a client connected, wrote and left already
                    _winapi.CloseHandle(handle)
                    raise
            else:
                try:
                    _winapi.WaitForMultipleObjects([ov.event], False, _winapi.INFINITE)
                except BaseException:
                    ov.cancel()
                    _winapi.CloseHandle(handle)
                    raise
                finally:
                    ov.GetOverlappedResult(True)
            conn = PipeConnection(handle)
            if self._closed:
                conn.close()
                raise OSError(errno.EBADF, "the pipe is closed")
            return IpcConn(conn, self._max)

        def close(self) -> None:
            with self._lock:
                if self._closed:
                    return
                self._closed = True
            try:   # a blocked accept only wakes when somebody connects
                _connect(self.address, 2.0).close()
            except OSError:
                pass
            with self._lock:
                queue, self._queue = self._queue, []
            for handle in queue:
                _winapi.CloseHandle(handle)

    def ipc_call(address: str, data: bytes, timeout: float, max_answer: int) -> bytes:
        """Send one line and return the answer line (to the first newline, `max_answer` at most). Raises
        `FileNotFoundError` when no pipe of that name exists, `TimeoutError` when no answer comes in `timeout`
        seconds, `OSError` for a broken pipe: the exceptions `client.call` maps from a socket."""
        deadline = time.monotonic() + timeout
        conn = IpcConn(_connect(address, timeout), max_answer)
        try:
            conn.sendall(data)
            conn.settimeout(max(deadline - time.monotonic(), 0.0))
            answer = conn.readline(max_answer)
            if answer == b"":
                raise OSError(errno.EPIPE, "the channel closed without answering")
            return answer.split(b"\n", 1)[0] + b"\n"
        finally:
            conn.close()
else:
    def IpcServer(*args, **kwargs):
        raise RuntimeError("POSIX serves a Unix socket directly (always_on.py); there is no pipe server")

    def ipc_call(*args, **kwargs):
        raise RuntimeError("POSIX calls the Unix socket directly (client.py); there is no pipe client")


# -- helpers and everything they start --

def group_id(pid: int) -> int:
    """The group a started helper belongs to: `os.getpgid(pid)` on POSIX, the pid itself on Windows."""
    return os.getpgid(pid) if not IS_WINDOWS else pid


if not IS_WINDOWS:
    def popen_group(argv, *, outlive: bool = False, **kwargs) -> subprocess.Popen:
        # `outlive` only matters on Windows: a new session already outlives its launcher here
        return subprocess.Popen(argv, start_new_session=True, **kwargs)

    def kill_group(pid: int, sig) -> None:
        os.killpg(pid, sig)

    def group_alive(pid: int) -> bool:
        try:
            os.killpg(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
else:
    _nt = ctypes.WinDLL("ntdll", use_last_error=True)

    _CREATE_SUSPENDED = 0x00000004
    _CREATE_NEW_PROCESS_GROUP = 0x00000200
    _PROCESS_SET_QUOTA = 0x0100
    _PROCESS_TERMINATE = 0x0001
    _PROCESS_SUSPEND_RESUME = 0x0800
    _PROCESS_DUP_HANDLE = 0x0040
    _JOB_OBJECT_QUERY = 0x0004
    _JOB_OBJECT_TERMINATE = 0x0008
    _DUPLICATE_SAME_ACCESS = 0x00000002
    _ERROR_ALREADY_EXISTS = 183
    _NO_SUCH_JOB = (2, 3, 123)   # file, path or name not found / invalid name
    _KILL_ON_JOB_CLOSE = 0x2000
    _EXTENDED_LIMIT_INFORMATION = 9
    _BASIC_ACCOUNTING_INFORMATION = 1

    class _BasicLimit(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class _IoCounters(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOps", "WriteOps", "OtherOps", "ReadBytes", "WriteBytes",
                                                   "OtherBytes")]

    class _ExtendedLimit(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", _BasicLimit), ("IoInfo", _IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    class _Accounting(ctypes.Structure):
        _fields_ = [("TotalUserTime", ctypes.c_int64), ("TotalKernelTime", ctypes.c_int64),
                    ("ThisPeriodTotalUserTime", ctypes.c_int64), ("ThisPeriodTotalKernelTime", ctypes.c_int64),
                    ("TotalPageFaultCount", wintypes.DWORD), ("TotalProcesses", wintypes.DWORD),
                    ("ActiveProcesses", wintypes.DWORD), ("TotalTerminatedProcesses", wintypes.DWORD)]

    _k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _k32.SetInformationJobObject.restype = wintypes.BOOL
    _k32.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                               ctypes.c_void_p]
    _k32.QueryInformationJobObject.restype = wintypes.BOOL
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.AssignProcessToJobObject.restype = wintypes.BOOL
    _k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.TerminateJobObject.restype = wintypes.BOOL
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenJobObjectW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.OpenJobObjectW.restype = wintypes.HANDLE
    _k32.DuplicateHandle.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE,
                                     ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD, wintypes.BOOL,
                                     wintypes.DWORD]
    _k32.DuplicateHandle.restype = wintypes.BOOL
    _nt.NtResumeProcess.argtypes = [wintypes.HANDLE]
    _nt.NtResumeProcess.restype = ctypes.c_long

    _jobs: dict[int, int] = {}   # pid -> job handle
    _jobs_lock = threading.Lock()

    def _job_name(pid: int) -> str:
        return f"Local\\{PRODUCT_NAME}-job-{pid}"

    def popen_group(argv, *, outlive: bool = False, **kwargs) -> subprocess.Popen:
        """Start `argv` suspended in a new process group and a job named for its pid, then resume it. Without
        `outlive` the job dies with this process (KILL_ON_JOB_CLOSE). With it the child lives on after this
        process exits, and keeps the job (and so its name) alive through a handle copied into it."""
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | _CREATE_SUSPENDED | _CREATE_NEW_PROCESS_GROUP
        proc = subprocess.Popen(argv, **kwargs)
        job = handle = None
        try:
            ctypes.set_last_error(0)
            job = _k32.CreateJobObjectW(None, _job_name(proc.pid))
            if not job:
                _fail("CreateJobObjectW")
            if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS and _active(job) > 0:
                # a job of an earlier child with this pid (reused) still has processes: it is not ours
                raise OSError(errno.EEXIST, "a job for this pid still has processes", proc.pid)
            info = _ExtendedLimit()
            info.BasicLimitInformation.LimitFlags = 0 if outlive else _KILL_ON_JOB_CLOSE
            if not _k32.SetInformationJobObject(job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(info),
                                                ctypes.sizeof(info)):
                _fail("SetInformationJobObject")
            handle = _k32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE | _PROCESS_SUSPEND_RESUME
                                      | _PROCESS_DUP_HANDLE, False, proc.pid)
            if not handle:
                _fail("OpenProcess")
            if not _k32.AssignProcessToJobObject(job, handle):
                _fail("AssignProcessToJobObject")
            if outlive:   # before it runs: the child's own handle keeps the job's name alive after we exit
                copy = wintypes.HANDLE()
                if not _k32.DuplicateHandle(_k32.GetCurrentProcess(), job, handle, ctypes.byref(copy), 0, False,
                                            _DUPLICATE_SAME_ACCESS):
                    _fail("DuplicateHandle")
            if _nt.NtResumeProcess(handle) != 0:
                raise OSError("NtResumeProcess failed")
        except BaseException:
            proc.kill()
            proc.wait()
            if job:
                _k32.CloseHandle(job)
            raise
        finally:
            if handle:
                _k32.CloseHandle(handle)
        with _jobs_lock:
            old = _jobs.pop(proc.pid, None)
            _jobs[proc.pid] = job
        if old:
            _k32.CloseHandle(old)
        return proc

    def _active(job: int) -> int:
        info = _Accounting()
        if not _k32.QueryInformationJobObject(job, _BASIC_ACCOUNTING_INFORMATION, ctypes.byref(info),
                                              ctypes.sizeof(info), None):
            _fail("QueryInformationJobObject")
        return info.ActiveProcesses

    def _forget(pid: int, job: int) -> None:
        with _jobs_lock:
            if _jobs.get(pid) == job:
                del _jobs[pid]
                _k32.CloseHandle(job)

    def _find(pid: int):
        """`(job handle, transient)`: from this process's table, else opened by name (a job another process
        started; `transient` then, so the caller closes it). `(None, False)` when no such job exists."""
        with _jobs_lock:
            job = _jobs.get(pid)
        if job is not None:
            return job, False
        ctypes.set_last_error(0)
        job = _k32.OpenJobObjectW(_JOB_OBJECT_QUERY | _JOB_OBJECT_TERMINATE, False, _job_name(pid))
        if not job:
            if ctypes.get_last_error() in _NO_SUCH_JOB:
                return None, False
            _fail("OpenJobObjectW")
        return job, True

    def group_alive(pid: int) -> bool:
        job, transient = _find(pid)
        if job is None:
            return False
        try:
            alive = _active(job) > 0
        finally:
            if transient:
                _k32.CloseHandle(job)
        if not alive and not transient:
            _forget(pid, job)
        return alive

    def kill_group(pid: int, sig) -> None:
        job, transient = _find(pid)
        if job is None:
            raise ProcessLookupError(errno.ESRCH, "no such process group", pid)
        try:
            if _active(job) == 0:
                if not transient:
                    _forget(pid, job)
                    job = None
                raise ProcessLookupError(errno.ESRCH, "no such process group", pid)
            if sig == 0:
                return
            if not _k32.TerminateJobObject(job, 1):
                _fail("TerminateJobObject")
        finally:
            if transient and job:
                _k32.CloseHandle(job)


# ---- asking about other processes (see the module docstring) ---------------------------------------

_PS_TIMEOUT = 10


def _ps(pid, field: str, timeout: float = _PS_TIMEOUT) -> str | None:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None
    try:
        out = subprocess.run(["ps", "-p", str(pid), "-o", field], capture_output=True, text=True,
                             timeout=timeout).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out or None


if not IS_WINDOWS:
    def pid_alive(pid) -> bool | None:
        """Whether a process with this id exists (`os.kill(pid, 0)`: it sends nothing)."""
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    def process_command(pid, timeout: float = _PS_TIMEOUT) -> str | None:
        """The command line of a running process as one text, or None."""
        return _ps(pid, "command=", timeout)

    def parent_pid(pid) -> int | None:
        out = _ps(pid, "ppid=")
        return int(out) if out and out.isdigit() else None

    def process_name(pid) -> str:
        """The program's base name (`ps -o comm=`, whole path, spaces kept), "" when unknown."""
        return os.path.basename(_ps(pid, "comm=") or "")

    def process_start(pid) -> str | None:
        return None
else:
    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _STILL_ACTIVE = 259
    _ERROR_ACCESS_DENIED = 5
    _ERROR_INVALID_PARAMETER = 87
    _TH32CS_SNAPPROCESS = 2
    _MAX_PATH = 260

    class _ProcessEntry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_wchar * _MAX_PATH)]

    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _k32.GetExitCodeProcess.restype = wintypes.BOOL
    _k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    _k32.GetProcessTimes.restype = wintypes.BOOL
    _k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
    _k32.Process32FirstW.restype = wintypes.BOOL
    _k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
    _k32.Process32NextW.restype = wintypes.BOOL

    def _valid_pid(pid) -> bool:
        return isinstance(pid, int) and not isinstance(pid, bool) and 0 < pid < 2 ** 32

    def pid_alive(pid) -> bool | None:
        """Whether a process with this id exists and has not ended. Sends it nothing. None: could not be told."""
        if not _valid_pid(pid):
            return False
        ctypes.set_last_error(0)
        handle = _k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            err = ctypes.get_last_error()
            if err == _ERROR_INVALID_PARAMETER:
                return False
            return True if err == _ERROR_ACCESS_DENIED else None
        try:
            code = wintypes.DWORD()
            if not _k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return None
            return code.value == _STILL_ACTIVE
        finally:
            _k32.CloseHandle(handle)

    def _snapshot_entry(pid):
        """The Toolhelp row of one process (parent id, exe file name), or None."""
        if not _valid_pid(pid):
            return None
        snap = _k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
        if not snap or snap == _INVALID_HANDLE:
            return None
        try:
            entry = _ProcessEntry()
            entry.dwSize = ctypes.sizeof(_ProcessEntry)
            ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                if entry.th32ProcessID == pid:
                    return entry.th32ParentProcessID, entry.szExeFile
                ok = _k32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            _k32.CloseHandle(snap)
        return None

    def parent_pid(pid) -> int | None:
        row = _snapshot_entry(pid)
        return row[0] if row else None

    def process_name(pid) -> str:
        """The program's name without `.exe` ("claude" for claude.exe), "" when unknown."""
        row = _snapshot_entry(pid)
        name = row[1] if row else ""
        return name[:-4] if name.lower().endswith(".exe") else name

    def process_start(pid) -> str | None:
        """The process's creation time (100-ns ticks since 1601, as text): with the pid it names one process for ever."""
        if not _valid_pid(pid):
            return None
        handle = _k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            made, ended, kernel, user = (wintypes.FILETIME() for _ in range(4))
            if not _k32.GetProcessTimes(handle, ctypes.byref(made), ctypes.byref(ended), ctypes.byref(kernel),
                                        ctypes.byref(user)):
                return None
            return str((made.dwHighDateTime << 32) | made.dwLowDateTime)
        finally:
            _k32.CloseHandle(handle)

    _CIM = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
            "(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine")

    def process_command(pid, timeout: float = _PS_TIMEOUT) -> str | None:
        """The full command line of a running process (PowerShell reading `Win32_Process`), or None."""
        if not _valid_pid(pid) or not pid_alive(pid):
            return None
        try:
            done = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _CIM.format(pid=pid)],
                                  capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            return None
        if done.returncode != 0:
            return None
        return done.stdout.decode("utf-8", "replace").strip() or None
