"""The judges' no-install page's data: a saved session played once, every write the gatekeeper
commits to one copy's store recorded as Cypher statements, so a browser can fill an empty
in-memory Relate database with them (`docs/web-page.md`).

    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.webreplay add --session demo/sessions/example --copy jonathan [--name N] [--title T] [--default]
    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.webreplay make
    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.webreplay check

`add` plays the session (instant pace, into a temporary folder) and writes `web/sessions/<name>/replay.json`
and its line in `web/sessions/index.json`; `make` remakes every listed session and `web/queries.json`;
`check` writes nothing and says which files are stale. Only `web/sessions/` and `web/queries.json` are
written. The recording lives in this process only: `relate.connect` and `Gatekeeper.receive` are wrapped
while the play runs, and no gatekeeper file is changed.
"""

import argparse
import contextlib
import copy as copy_mod
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

import relate

from . import eventstate, pagedata, records, researchstate, session, sorting
from .copy import kinds_in_force
from .gatekeeper import Gatekeeper

ROOT = Path(__file__).resolve().parents[2]
FORMAT = 1
REMAKE = "PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.webreplay make"
EXAMPLE = ("example", "jonathan", "The scripted example")
_CYPHER_START = ("MATCH", "OPTIONAL MATCH", "UNWIND", "WITH", "RETURN", "CALL", "CREATE", "MERGE", "SHOW")


class WebReplayError(Exception):
    """A refusal, in one plain line."""


# ---- recording ----------------------------------------------------------------------

class _Recorder:
    """Stands in for a Relate connection to the recorded graph folder. Every call goes to the real
    connection. A statement that changed the store (its stats say so) is kept when its transaction
    commits, or at once outside a transaction; a rollback drops what the transaction held."""

    def __init__(self, conn, sink: list):
        object.__setattr__(self, "_conn", conn)
        object.__setattr__(self, "_sink", sink)
        object.__setattr__(self, "_held", [])

    def _keep(self, query, params, cursor) -> None:
        stats = cursor.stats
        if not isinstance(stats, dict) or not any(stats.values()):
            return
        # a copy made now, in case the caller reuses the dict
        item = {"q": query, "p": json.loads(json.dumps(params)) if params else None}
        (self._held if not self._conn.autocommit else self._sink).append(item)

    def execute(self, query, params=None):
        cursor = self._conn.execute(query, params)
        self._keep(query, params, cursor)
        return cursor

    def executemany(self, *a, **k):
        raise WebReplayError("the gatekeeper used executemany on the store; the recording does not follow it")

    def cursor(self):
        raise WebReplayError("the gatekeeper used a cursor on the store; the recording does not follow it")

    def commit(self):
        out = self._conn.commit()
        self._sink.extend(self._held)
        self._held.clear()
        return out

    def rollback(self):
        out = self._conn.rollback()
        self._held.clear()
        return out

    def close(self):
        out = self._conn.close()
        self._held.clear()
        return out

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def __setattr__(self, name, value):
        if name == "autocommit":
            self._conn.autocommit = value  # switching to autocommit commits, as the client does
            if value:
                self._sink.extend(self._held)
                self._held.clear()
        else:
            object.__setattr__(self, name, value)


class _Walk(list):
    """The play's ordered records; iterating keeps the largest record time seen so far."""

    def __init__(self, items, progress: dict):
        super().__init__(items)
        self._progress = progress

    def __iter__(self):
        for entry in list.__iter__(self):
            when, item = entry[0], entry[3]
            if isinstance(item, dict) and isinstance(item.get("at"), str):
                if self._progress["when"] is None or when > self._progress["when"]:
                    self._progress["when"], self._progress["at"] = when, item["at"]
            yield entry


class _Book:
    """The steps so far and the committed writes not yet put on one. A write that lands after a `receive`
    call returned and before the next one began (the slips the gatekeeper reads again after a kinds
    upgrade, the close at the end) belongs to the step of the record just received."""

    def __init__(self, committed: list):
        self.committed, self.steps = committed, []

    def drain(self) -> list[dict]:
        out = list(self.committed)
        self.committed.clear()
        return out

    def settle(self) -> None:
        """Put what was written since the last step was taken on that step."""
        if self.steps:
            self.steps[-1]["statements"] += self.drain()


def _kinds_json(kinds) -> dict:
    return {"name": kinds.name, "add_only": kinds.add_only,
            "fields": {k: sorted(v) for k, v in sorted(kinds.fields.items())},
            "named_by": dict(sorted(kinds.named_by.items())),
            "links": {k: sorted([a, b] for a, b in v) for k, v in sorted(kinds.links.items())},
            "signed_kinds": sorted(kinds.signed_kinds),
            "signed_links": sorted([list(t) for t in kinds.signed_links]),
            "sha256": kinds.sha256}


def _kinds_in_force(dest: Path) -> dict:
    born = pagedata.load_kinds_file(dest / "kinds.toml")
    kinds, _ = kinds_in_force(dest, None, born)
    return _kinds_json(kinds)


def _log_lines(path: Path, offset: int) -> tuple[list[str], int]:
    """The complete lines of the log after `offset` bytes, and the offset after them."""
    pieces = path.read_bytes()[offset:].split(b"\n")[:-1]
    return [p.decode("utf-8") + "\n" for p in pieces], offset + sum(len(p) + 1 for p in pieces)


def record_session(folder: Path, copy: str) -> dict:
    """Play the saved session at `folder` for `copy` into a temporary folder and return the replay
    (a dict). Raises session.SessionError for a folder that is not a saved session, a copy it does not
    hold, or a play that is not clean."""
    sess = session.load_session(folder)
    if copy not in sess.copies:
        raise session.SessionError(f"{copy!r} is not a copy of this session ({', '.join(sess.copies)})")
    committed: list[dict] = []
    progress = {"when": None, "at": None}
    book = _Book(committed)
    steps = book.steps
    state = {"offset": 0, "kinds": None}
    with tempfile.TemporaryDirectory(prefix="webreplay-") as tmp:
        tmp = Path(tmp)
        play_root = tmp / "play"
        dest = play_root / copy
        graph = (dest / "graph").resolve()
        real_connect, real_receive, real_ordered = relate.connect, Gatekeeper.receive, session._ordered

        def connect(database=":memory:", *a, **k):
            conn = real_connect(database, *a, **k)
            if database != ":memory:" and Path(database).resolve() == graph and not k.get("read_only"):
                return _Recorder(conn, committed)
            return conn

        def receive(self, item):
            book.settle()
            res = real_receive(self, item)
            if res.outcome == "waiting":
                return res
            at = progress["at"]
            lines, state["offset"] = _log_lines(dest / "changes.jsonl", state["offset"])
            entries = [records.parse_entry(line) for line in lines]
            mine = [e for e in entries if e["record"] == item]
            if entries and not mine:
                raise session.SessionError(f"a record of {item.get('copy')} wrote {len(entries)} log "
                                           "entries and none holds that record")
            entry = None
            if mine:
                entry = copy_mod.deepcopy(mine[0])
                if "at" in entry:
                    entry["at"] = at
            step = {"n": len(steps), "at": at,
                    "origin": item.get("copy") if isinstance(item, dict) else res.origin_copy,
                    "what": session.describe(item), "outcome": session._verdict(res.outcome),
                    "statements": book.drain(), "entry": entry}
            now = _kinds_in_force(dest)
            if now != state["kinds"]:
                step["kinds"], state["kinds"] = now, now
            steps.append(step)
            return res

        relate.connect, Gatekeeper.receive, session._ordered = connect, receive, (
            lambda s: _Walk(real_ordered(s), progress))
        home = os.environ.get("HOME")
        os.environ["HOME"] = str(tmp / "home")
        (tmp / "home").mkdir()
        try:
            # the copy is made and the gatekeeper opened inside play; step 0 is what that wrote
            real_open = Gatekeeper.open.__func__

            def opened(cls, path, *a, **k):
                gk = real_open(cls, path, *a, **k)
                steps.append({"n": 0, "at": None, "origin": None, "what": "the copy is made",
                              "outcome": "made", "statements": book.drain(), "entry": None})
                state["kinds"] = _kinds_in_force(dest)
                steps[0]["_kinds"] = state["kinds"]
                return gk

            Gatekeeper.open = classmethod(opened)
            try:
                summary = session.play(folder, play_root, copy=copy, pace="instant")
            finally:
                Gatekeeper.open = classmethod(real_open)
        finally:
            relate.connect, Gatekeeper.receive, session._ordered = real_connect, real_receive, real_ordered
            if home is None:
                os.environ.pop("HOME", None)
            else:
                os.environ["HOME"] = home
        if not summary.ok:
            raise session.SessionError(f"{folder} did not play cleanly: " + " ".join(summary.lines()))
        book.settle()
    if not steps or steps[0]["n"] != 0:
        raise session.SessionError(f"{folder} played no copy")
    first_kinds = steps[0].pop("_kinds")
    ats = [s["at"] for s in steps[1:]]
    return {"format": FORMAT, "session": Path(folder).name, "copy": copy, "copies": list(sess.copies),
            "note": sess.note, "source_sha256": source_hash(Path(folder)), "kinds": first_kinds,
            "first_at": ats[0] if ats else None, "last_at": ats[-1] if ats else None, "steps": steps}


def source_hash(folder: Path) -> str:
    """One hash of the path and bytes of every file in the session folder, sorted by path."""
    digest = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file() and p.name != ".DS_Store"
                       and "__pycache__" not in p.parts):
        digest.update(path.relative_to(folder).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


# ---- the files ----------------------------------------------------------------------

def dumps(data) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"


def queries() -> dict:
    """Every module-level Cypher string of pagedata, sorting, eventstate and researchstate, by module and name."""
    out = {}
    for module in (pagedata, sorting, eventstate, researchstate):
        found = {name: value for name, value in vars(module).items()
                 if not name.startswith("_") and isinstance(value, str) and value.startswith(_CYPHER_START)}
        out[module.__name__.rsplit(".", 1)[-1]] = dict(sorted(found.items()))
    return out


def _index_path(root: Path) -> Path:
    return root / "web" / "sessions" / "index.json"


def _read_index(root: Path) -> dict | None:
    try:
        return json.loads(_index_path(root).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise WebReplayError(f"{_index_path(root)} is not readable JSON") from None


def _folder_of(root: Path, name: str) -> Path:
    """The saved session folder a listed session came from: the `session` of its replay, else its name."""
    try:
        said = json.loads((root / "web" / "sessions" / name / "replay.json").read_text(encoding="utf-8"))["session"]
    except (OSError, ValueError, KeyError, TypeError):
        said = name
    return root / "demo" / "sessions" / said


def _entry(name: str, copy: str, title: str, replay: dict) -> dict:
    return {"name": name, "copy": copy, "title": title, "note": replay["note"]}


def export_all(root: Path, index: dict | None) -> dict[str, str]:
    """Every file `make` writes, as {path relative to root: text}, from what `index` lists."""
    if index is None:
        index = {"format": FORMAT, "default": EXAMPLE[0],
                 "sessions": [{"name": EXAMPLE[0], "copy": EXAMPLE[1], "title": EXAMPLE[2], "note": None}]}
    files, listed = {}, []
    for entry in index["sessions"]:
        replay = record_session(_folder_of(root, entry["name"]), entry["copy"])
        files[f"web/sessions/{entry['name']}/replay.json"] = dumps(replay)
        listed.append(_entry(entry["name"], entry["copy"], entry["title"], replay))
    files["web/sessions/index.json"] = dumps({"format": FORMAT, "default": index["default"], "sessions": listed})
    files["web/queries.json"] = dumps(queries())
    return files


# ---- commands -----------------------------------------------------------------------

def cmd_add(root: Path, args) -> int:
    folder = Path(args.session)
    if not (root / "demo" / "sessions").resolve() == folder.resolve().parent:
        raise WebReplayError(f"{folder} is not a folder directly under {root / 'demo' / 'sessions'}")
    name = args.name or folder.name
    if not name or "/" in name or name.startswith(".") or name != name.strip():
        raise WebReplayError(f"{name!r} is not a usable session name")
    replay = record_session(folder, args.copy)
    if len(replay["steps"]) < 2:
        raise WebReplayError(f"{folder} holds no records, so there is nothing to replay")
    index = _read_index(root) or {"format": FORMAT, "default": name, "sessions": []}
    entry = _entry(name, args.copy, args.title or name, replay)
    sessions = index["sessions"]
    for i, old in enumerate(sessions):
        if old["name"] == name:
            sessions[i] = entry
            break
    else:
        sessions.append(entry)
    if args.default:
        index["default"] = name
    out = {f"web/sessions/{name}/replay.json": dumps(replay), "web/sessions/index.json": dumps(index)}
    _write(root, out)
    print(f"wrote web/sessions/{name}/replay.json ({len(replay['steps'])} steps)")
    return 0


def cmd_make(root: Path, args) -> int:
    files = export_all(root, _read_index(root))
    _write(root, files)
    for path in files:
        print(f"wrote {path}")
    return 0


def cmd_check(root: Path, args) -> int:
    files = export_all(root, _read_index(root))
    stale = []
    for path, text in files.items():
        try:
            same = (root / path).read_text(encoding="utf-8") == text
        except OSError:
            same = False
        if not same:
            stale.append(path)
    for path in stale:
        print(f"{path} is not what a fresh export gives: remake it with `{REMAKE}` and commit it")
    return 1 if stale else 0


def _write(root: Path, files: dict[str, str]) -> None:
    for path, text in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="webreplay")
    ap.add_argument("--root", default=str(ROOT), help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add")
    add.add_argument("--session", required=True)
    add.add_argument("--copy", required=True)
    add.add_argument("--name")
    add.add_argument("--title")
    add.add_argument("--default", action="store_true")
    sub.add_parser("make")
    sub.add_parser("check")
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 1 if e.code else 0
    os.environ.setdefault("DO_NOT_TRACK", "1")
    try:
        return {"add": cmd_add, "make": cmd_make, "check": cmd_check}[args.command](Path(args.root), args)
    except (WebReplayError, session.SessionError) as e:
        print(str(e).splitlines()[0] if str(e) else "the export failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
