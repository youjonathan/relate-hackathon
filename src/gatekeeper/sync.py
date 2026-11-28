"""Swapping records between copies through a shared folder (see docs/sync.md).

Each copy writes `<shared>/<copy name>.jsonl` holding only its OWN records, and reads the
other copies' files. Reading never trusts the file: every line goes through
`Gatekeeper.receive`, which verifies and re-checks it.
"""

import json
import os
import stat
import sys
import tempfile
from pathlib import Path

from .copy import COPY_NAME
from .gatekeeper import ArrivalOutcome, Gatekeeper
from . import records
from .records import canonical

MAX_LINE = records.MAX_RECORD_LINE  # bytes; a longer line is unreadable


def export_records(gatekeeper: Gatekeeper, shared_dir) -> int:
    """Write this copy's own records (never received ones) to <shared>/<name>.jsonl,
    replacing the file atomically. Returns how many records were written."""
    shared = Path(shared_dir)
    shared.mkdir(parents=True, exist_ok=True)
    records = gatekeeper.own_records()  # read on the writer thread, so never mid-write
    text = "".join(canonical(r).decode("utf-8") + "\n" for r in records)
    target = shared / f"{gatekeeper.copy.name}.jsonl"
    fd, tmp = tempfile.mkstemp(dir=shared, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return len(records)


def _unreadable(origin: str, number: int, why: str) -> ArrivalOutcome:
    return ArrivalOutcome("stopped", origin, None, None, "unreadable line",
                          f"Line {number} of {origin}.jsonl {why}.")


def _read_lines(f, origin: str):
    """Yield (line number, parsed JSON or an ArrivalOutcome saying why not)."""
    number = 0
    while True:
        raw = f.readline(MAX_LINE + 1)
        if raw == b"":
            return
        number += 1
        if len(raw) > MAX_LINE:
            yield number, _unreadable(origin, number, "is longer than 1 MB")
            return
        try:
            yield number, json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            yield number, _unreadable(origin, number, "is not readable JSON")


def _open_regular(path: Path):
    """Open a record file for reading, or None if it is not a regular file. The open is
    non-blocking, so a named pipe cannot hang it; the type is checked on the open file, so
    a link to a pipe or a device is refused too."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            return None
        return os.fdopen(fd, "rb")
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


def _warn_to_stderr(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _wrong_file(origin: str, record) -> ArrivalOutcome | None:
    """A line whose `copy` is not the name of the file it was read from is stopped: a copy
    only ever writes its own file, so the line is a forgery (or the file was edited)."""
    if not isinstance(record, dict) or record.get("copy") == origin:
        return None
    seq = record.get("seq")
    return ArrivalOutcome(
        "stopped", origin, seq if isinstance(seq, int) and not isinstance(seq, bool) else None,
        None, f"wrong copy in {origin}.jsonl",
        f"A line in {origin}.jsonl claims to be from another copy; a copy only writes "
        "its own file.")


def pull(gatekeeper: Gatekeeper, shared_dir, warn=_warn_to_stderr) -> list[ArrivalOutcome]:
    """Receive every other copy's records, file by file in name order, each file in order.
    A file stops at its first `stopped` outcome; the next file is still read. Only regular
    files are read; anything else is skipped with a warning (`warn` gets the message)."""
    shared = Path(shared_dir)
    outcomes: list[ArrivalOutcome] = []
    if not shared.is_dir():
        return outcomes
    for path in sorted(shared.glob("*.jsonl")):
        origin = path.stem
        if not COPY_NAME.fullmatch(origin) or origin == gatekeeper.copy.name:
            continue
        try:
            f = _open_regular(path)
            if f is None:
                warn(f"warning: {path.name} in the shared folder is not a regular file; "
                     "skipped")
                continue
            with f:
                for _, item in _read_lines(f, origin):
                    if isinstance(item, ArrivalOutcome):
                        out = item
                    else:
                        out = _wrong_file(origin, item) or gatekeeper.receive(item)
                    outcomes.append(out)
                    if out.outcome == "stopped":
                        break
        except OSError:
            outcomes.append(_unreadable(origin, 0, "could not be read"))
    return outcomes


def sync(gatekeeper: Gatekeeper, shared_dir, warn=_warn_to_stderr) -> list[ArrivalOutcome]:
    """Export this copy's own records, then pull everyone else's. An export that cannot be
    done (a folder or other non-file in place of this copy's own file, or any write error) is
    warned about, naming the real file, and the pull still runs."""
    name = f"{gatekeeper.copy.name}.jsonl"
    target = Path(shared_dir) / name
    try:
        mode = os.lstat(target).st_mode  # does not follow links
    except FileNotFoundError:
        mode = None
    except OSError:
        mode = stat.S_IFREG  # let the export itself report the problem
    if mode is not None and not stat.S_ISREG(mode):
        warn(f"warning: {name} in the shared folder is not a regular file; "
             "this copy's records were not shared")
    else:
        try:
            export_records(gatekeeper, shared_dir)
        except OSError as e:
            warn(f"warning: could not write {name} in the shared folder "
                 f"({e.strerror or type(e).__name__}); this copy's records were not shared")
    return pull(gatekeeper, shared_dir, warn)
