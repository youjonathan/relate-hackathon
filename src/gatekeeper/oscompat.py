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
    open it: the server relies on the default pipe security, whose access list gives full control to the
    creating user, administrators and the system, and only read access to everyone else (a client needs write
    access to send, so another user cannot talk to it); the first instance of the name is created with
    `FILE_FLAG_FIRST_PIPE_INSTANCE`, so another program cannot squat the name before `up` starts.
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
    from multiprocessing.connection import Client, Listener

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
        """The server end: `accept()` blocks for the next client. `close()` wakes a blocked `accept`."""

        def __init__(self, address: str, max_message: int = 8_000_000):
            self.address = address
            self._max = max_message
            self._closed = False
            self._listener = Listener(address, family="AF_PIPE")

        def accept(self) -> IpcConn:
            if self._closed:
                raise OSError(errno.EBADF, "the pipe is closed")
            conn = self._listener.accept()
            if self._closed:
                conn.close()
                raise OSError(errno.EBADF, "the pipe is closed")
            return IpcConn(conn, self._max)

        def close(self) -> None:
            if self._closed:
                return
            self._closed = True
            try:   # a blocked accept only wakes when somebody connects
                _connect(self.address, 2.0).close()
            except OSError:
                pass
            self._listener.close()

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
    def popen_group(argv, **kwargs) -> subprocess.Popen:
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
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _nt = ctypes.WinDLL("ntdll", use_last_error=True)

    _CREATE_SUSPENDED = 0x00000004
    _CREATE_NEW_PROCESS_GROUP = 0x00000200
    _PROCESS_SET_QUOTA = 0x0100
    _PROCESS_TERMINATE = 0x0001
    _PROCESS_SUSPEND_RESUME = 0x0800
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
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL
    _nt.NtResumeProcess.argtypes = [wintypes.HANDLE]
    _nt.NtResumeProcess.restype = ctypes.c_long

    _jobs: dict[int, int] = {}   # pid -> job handle
    _jobs_lock = threading.Lock()

    def _fail(what: str):
        raise ctypes.WinError(ctypes.get_last_error())

    def popen_group(argv, **kwargs) -> subprocess.Popen:
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | _CREATE_SUSPENDED | _CREATE_NEW_PROCESS_GROUP
        proc = subprocess.Popen(argv, **kwargs)
        job = handle = None
        try:
            job = _k32.CreateJobObjectW(None, None)
            if not job:
                _fail("CreateJobObjectW")
            info = _ExtendedLimit()
            info.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
            if not _k32.SetInformationJobObject(job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(info),
                                                ctypes.sizeof(info)):
                _fail("SetInformationJobObject")
            handle = _k32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE | _PROCESS_SUSPEND_RESUME, False,
                                      proc.pid)
            if not handle:
                _fail("OpenProcess")
            if not _k32.AssignProcessToJobObject(job, handle):
                _fail("AssignProcessToJobObject")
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

    def group_alive(pid: int) -> bool:
        with _jobs_lock:
            job = _jobs.get(pid)
        if job is None:
            return False
        if _active(job) > 0:
            return True
        _forget(pid, job)
        return False

    def kill_group(pid: int, sig) -> None:
        with _jobs_lock:
            job = _jobs.get(pid)
        if job is None or not group_alive(pid):
            raise ProcessLookupError(errno.ESRCH, "no such process group", pid)
        if sig == 0:
            return
        if not _k32.TerminateJobObject(job, 1):
            _fail("TerminateJobObject")
