"""Swapping records between copies through a shared folder (see docs/sync.md).

Each copy writes `<shared>/<copy name>.jsonl` holding only its OWN records, and reads the
other copies' files. Reading never trusts the file: every line goes through
`Gatekeeper.receive`, which verifies and re-checks it.
"""

import json
import os
import tempfile
from pathlib import Path

from .copy import COPY_NAME
from .gatekeeper import ArrivalOutcome, Gatekeeper
from .records import canonical

MAX_LINE = 1_000_000  # bytes; a longer line is unreadable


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


def _read_lines(path: Path):
    """Yield (line number, parsed JSON or an ArrivalOutcome saying why not)."""
    origin = path.stem
    with open(path, "rb") as f:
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


def pull(gatekeeper: Gatekeeper, shared_dir) -> list[ArrivalOutcome]:
    """Receive every other copy's records, file by file in name order, each file in order.
    A file stops at its first `stopped` outcome; the next file is still read."""
    shared = Path(shared_dir)
    outcomes: list[ArrivalOutcome] = []
    if not shared.is_dir():
        return outcomes
    for path in sorted(shared.glob("*.jsonl")):
        if not COPY_NAME.fullmatch(path.stem) or path.stem == gatekeeper.copy.name:
            continue
        try:
            for _, item in _read_lines(path):
                out = item if isinstance(item, ArrivalOutcome) else gatekeeper.receive(item)
                outcomes.append(out)
                if out.outcome == "stopped":
                    break
        except OSError:
            outcomes.append(_unreadable(path.stem, 0, "could not be read"))
    return outcomes


def sync(gatekeeper: Gatekeeper, shared_dir) -> list[ArrivalOutcome]:
    """Export this copy's own records, then pull everyone else's."""
    export_records(gatekeeper, shared_dir)
    return pull(gatekeeper, shared_dir)
