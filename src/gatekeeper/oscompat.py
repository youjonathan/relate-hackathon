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

`IS_WINDOWS` is `os.name == "nt"`.
"""
import os
import time
from pathlib import Path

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
    import errno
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
