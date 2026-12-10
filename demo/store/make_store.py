"""Remake a committed Relate store of a played saved session, for judges to open.

    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python demo/store/make_store.py
    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python demo/store/make_store.py --session FOLDER --copy NAME --to FOLDER

With no arguments: plays demo/sessions/example/ the way `./try` does (gatekeeper.trycmd) into a
temporary folder and copies the Relate store of the `jonathan` copy to demo/store/graph/, replacing what
is there. With `--session`, `--copy` and `--to` (all three or none): plays that saved session and
writes that copy's store to the `--to` folder, replacing it. Nothing else is written. Commit the
result; tests/test_committed_store.py fails until you do. A bad session folder or copy name, or a `--to` that exists and is not a Relate store (or holds the
saved sessions or this script, or sits in a copy's folder), prints one line and exits 1, writing nothing.
"""

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

import relate

from gatekeeper import session, sorting, trycmd

STORE = Path(__file__).resolve().parent / "graph"
SESSIONS = Path(__file__).resolve().parents[1] / "sessions"


def play_example(root: Path) -> Path:
    """Play the example into `root`, the way `./try` does; the played copy's graph folder."""
    return trycmd._play_example(root, "instant")


def play_session(folder: Path, copy: str, root: Path) -> Path:
    """Play the saved session at `folder` into `root` (instant pace); the played `copy`'s graph folder.
    Raises session.SessionError for a folder that is not a saved session, a copy it does not hold, or
    a play with a refused record."""
    summary = session.play(folder, root, copy=copy, pace="instant")
    if not summary.ok:
        raise session.SessionError(f"{folder} did not play cleanly: " + " ".join(summary.lines()))
    return summary.path / "graph"


def dump(graph: Path) -> tuple[list[dict], list[dict]]:
    """Every item (kind and properties) and every link (type, both ends, properties) of a store,
    read through Relate, in a fixed order."""
    conn = relate.connect(str(graph), read_only=True)
    try:
        items = sorting.run(conn, "MATCH (n) RETURN labels(n) AS kind, properties(n) AS props")
        links = sorting.run(conn, "MATCH (a)-[r]->(b) RETURN type(r) AS type, labels(a) AS from_kind, "
                            "properties(a).id AS from_id, labels(b) AS to_kind, properties(b).id AS to_id, "
                            "properties(r) AS props")
    finally:
        conn.close()
    key = lambda x: json.dumps(x, sort_keys=True, default=str)
    return sorted(items, key=key), sorted(links, key=key)


def refuse_to(to: Path) -> str | None:
    """One plain line saying why `to` may not be replaced, or None when it may. A `--to` that exists must
    be a Relate store (it holds a `.relate/` folder, as every store this script writes does), and must
    not be, contain or sit inside the saved sessions or this script, and its parent folder must not hold
    a `copy.toml` (a copy's own `graph/` folder)."""
    real = to.resolve()
    script = Path(__file__).resolve()
    for keep in (SESSIONS, script):
        if real == keep or keep.is_relative_to(real) or real.is_relative_to(keep):
            return f"{to} is, holds or sits inside {keep}: give another --to folder"
    if (real.parent / "copy.toml").exists():
        return f"{to} is inside a copy's folder (its parent holds copy.toml): give another --to folder"
    if to.exists() and not (to.is_dir() and (to / ".relate").is_dir()):
        return f"{to} exists and is not a Relate store: give a folder that does not exist yet, or an earlier store"
    return None


def write_store(graph: Path, to: Path) -> int:
    """Copy a played graph folder to `to`, replacing it; print the path and the counts."""
    if to.exists():
        shutil.rmtree(to)
    shutil.copytree(graph, to)
    items, links = dump(to)
    # The writer's lock files are not part of the store. The `.cypherlite.lock` files stay: Relate
    # refuses a read-only open of a folder without them.
    for writer in to.rglob(".cypherlite.writer"):
        writer.unlink()
    print(f"wrote {to}")
    print(f"{len(items)} items, {len(links)} links")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="make_store.py", add_help=True)
    ap.add_argument("--session")
    ap.add_argument("--copy")
    ap.add_argument("--to")
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 1 if e.code else 0
    given = [a for a in (args.session, args.copy, args.to) if a is not None]
    if given and len(given) != 3:
        print("--session, --copy and --to go together: give all three or none")
        return 1
    if given and (why := refuse_to(Path(args.to))):
        print(why)
        return 1
    with tempfile.TemporaryDirectory(prefix="make-store-") as tmp:
        try:
            if given:
                graph = play_session(Path(args.session), args.copy, Path(tmp))
            else:
                graph = play_example(Path(tmp))
        except session.SessionError as e:
            print(str(e))
            return 1
        return write_store(graph, Path(args.to) if given else STORE)


if __name__ == "__main__":
    sys.exit(main())
