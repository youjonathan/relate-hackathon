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
