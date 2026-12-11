"""A fresh helper for the next part (switch `fresh_helper`).

A helper (one Agent: one Claude Code, Codex or OpenCode session) that has carried too many parts, or whose conversation
is too full, gets no new part; the next part goes to a fresh helper on the same sign-in, which starts with the last
part's note. This module is the contract: the two settings (how many parts, how full), the count of parts an Agent has
carried, the reading of how full its conversation is, `tired` (the one question the hand-off hearing asks) and
`last_report` (the note the fresh helper starts from).

The settings live in `<kit home>/fresh-helper.json` (the folder `signins.json` lives in; never synced, never committed).
The fullness reading is `<copy>/context/<agent id>.json`, written by the Claude Code status line command (`room.statusline`)
with the switch on; the copy folder is never synced, so neither file leaves the laptop.

This module imports nothing heavy at load: a hook run and the status line command both import it. Everything else is
imported inside the functions that need it."""

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

PARTS = 3          # a helper that has carried this many parts gets no new one
PERCENT = 60       # a helper whose conversation is fuller than this gets no new part
SETTINGS_FILE = "fresh-helper.json"
PARTS_RANGE = (1, 20)
PERCENT_RANGE = (10, 95)
CONTEXT_DIR = "context"
STALE = timedelta(hours=12)   # a reading older than this is not used

# the Agent's own Work that serves a part: the same shape as `overnight.takenext.ACTED`
CARRIED = "MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) RETURN DISTINCT c.id AS part"
CARRIED_ALL = "MATCH (a:Agent)-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) RETURN DISTINCT a.id AS agent, c.id AS part"

# stand-in words (picks page): the plain lines a bad setting is refused with
BAD_PARTS = f"The number of parts must be a whole number from {PARTS_RANGE[0]} to {PARTS_RANGE[1]}; nothing was changed."   # stand-in words (picks page)
BAD_PERCENT = f"The percent must be a whole number from {PERCENT_RANGE[0]} to {PERCENT_RANGE[1]}; nothing was changed."   # stand-in words (picks page)
NOT_WRITTEN = "The settings could not be written; nothing was changed."   # stand-in words (picks page)


class FreshHelperError(Exception):
    """A plain reason a setting cannot be changed."""


def _read_file(path) -> dict | None:
    """A file a helper may own, as a dict, or None: only a regular file is opened (never a named pipe or a link, which
    would hang or lead out of the folder) and at most `codexwake.STATE_CAP` bytes are read (`codexwake.read_json_file`)."""
    from . import codexwake
    return codexwake.read_json_file(path)


def _whole(value, low: int, high: int):
    """`value` as a whole number in `low`..`high`, else None (a bool, a fraction or text is not a whole number)."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if low <= value <= high else None


def settings(home) -> dict:
    """`{"parts", "percent"}` from `<home>/fresh-helper.json`; a missing file, a bad file or a bad value gives that
    value's default. Never raises."""
    data = _read_file(Path(home) / SETTINGS_FILE) or {}
    parts = _whole(data.get("parts"), *PARTS_RANGE)
    percent = _whole(data.get("percent"), *PERCENT_RANGE)
    return {"parts": PARTS if parts is None else parts, "percent": PERCENT if percent is None else percent}


def set_settings(home, parts=None, percent=None) -> dict:
    """Change `parts` and/or `percent` (None leaves one as it is), write the file atomically (mode 600) and return the
    two settings. Raises `FreshHelperError` with one plain line for a value out of range; nothing is written then."""
    if parts is not None and _whole(parts, *PARTS_RANGE) is None:
        raise FreshHelperError(BAD_PARTS)
    if percent is not None and _whole(percent, *PERCENT_RANGE) is None:
        raise FreshHelperError(BAD_PERCENT)
    now = settings(home)
    if parts is not None:
        now["parts"] = parts
    if percent is not None:
        now["percent"] = percent
    _write_json(Path(home) / SETTINGS_FILE, now, NOT_WRITTEN)
    return now


def _write_json(path: Path, data: dict, plain: str | None = None, folder_mode: int | None = None) -> None:
    """Write `data` as JSON atomically with mode 600. With `plain` an OS error is a `FreshHelperError` saying it."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if folder_mode is not None:
            os.chmod(path.parent, folder_mode)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except OSError:
        if plain is None:
            raise
        raise FreshHelperError(plain) from None


def carried(data_or_conn, agent_id: str) -> int:
    """How many distinct parts (Choice ids) this Agent has Work on. `data_or_conn` is a store connection or a
    function(statement, params) -> rows (what `sorting.run` takes), or a `PageData`. 0 when it cannot be read."""
    from . import sorting
    try:
        if hasattr(data_or_conn, "_read") and hasattr(data_or_conn, "_rows"):
            return len({r["part"] for r in data_or_conn._read(lambda: data_or_conn._rows(CARRIED, {"a": agent_id}))})
        return len({r["part"] for r in sorting.run(data_or_conn, CARRIED, {"a": agent_id})})
    except Exception:
        return 0


def carried_all(data_or_conn) -> dict | None:
    """`{agent id: how many distinct parts it has Work on}` for every Agent, in one query. `data_or_conn` is what
    `carried` takes. None when it cannot be read (a caller that has a fallback runs it; an empty copy is {})."""
    from . import sorting
    out: dict[str, set] = {}
    try:
        if hasattr(data_or_conn, "_read") and hasattr(data_or_conn, "_rows"):
            rows = data_or_conn._read(lambda: data_or_conn._rows(CARRIED_ALL))
        else:
            rows = sorting.run(data_or_conn, CARRIED_ALL)
    except Exception:
        return None
    for r in rows:
        out.setdefault(r["agent"], set()).add(r["part"])
    return {k: len(v) for k, v in out.items()}


def context_file(copy_dir, agent_id: str) -> Path:
    """`<copy>/context/<agent id>.json`: how full this Agent's conversation was when its status line last ran."""
    return Path(copy_dir) / CONTEXT_DIR / f"{agent_id}.json"


def write_fullness(copy_dir, agent_id: str, used_percent: int, now: datetime | None = None) -> None:
    """Write the reading (`at` and `used_percent`, nothing else): folder mode 700, file mode 600, atomically."""
    at = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _write_json(context_file(copy_dir, agent_id), {"at": at, "used_percent": int(used_percent)}, folder_mode=0o700)


def fullness(copy_dir, agent_id: str, now: datetime | None = None):
    """The percent of the conversation window used (0..100), from the Agent's context file; None when there is no file,
    it is not a number from 0 to 100, it cannot be read (a named pipe or a link is not read), or it is older than 12 hours."""
    got = _read_file(context_file(copy_dir, agent_id))
    try:
        used = got["used_percent"]
        at = datetime.strptime(got["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (ValueError, KeyError, TypeError):
        return None
    if isinstance(used, bool) or not isinstance(used, (int, float)):
        return None
    if not math.isfinite(used) or not 0 <= used <= 100:   # json takes NaN and 1e999; neither is a reading
        return None
    if (now or datetime.now(timezone.utc)) - at > STALE:
        return None
    return int(used)


def _verdict(copy_dir, agent_id: str, n: int, mine: dict):
    """`tired`'s answer for an Agent that has carried `n` parts under the settings `mine` (the switch is already known on)."""
    p = fullness(copy_dir, agent_id)
    if n >= mine["parts"]:
        why = "parts"
    elif p is not None and p > mine["percent"]:
        why = "full"
    else:
        return None
    return {"why": why, "parts": n, "percent": p, "count_only": p is None}


def tired(conn, copy_dir, agent_id: str, home=None, count=None):
    """None when the switch `fresh_helper` is off or the helper is not tired. Otherwise
    `{"why": "parts" | "full", "parts": n, "percent": p or None, "count_only": bool}`: tired when it has carried at
    least `settings.parts` parts (the fourth goes to a fresh helper) or its conversation is fuller than
    `settings.percent`; "parts" wins when both hold; `count_only` is True when there is no fullness reading.
    `home` is the kit home, the copy folder's parent by default; `count` is the Agent's part count when the caller
    has it (then `conn` is not read)."""
    from . import switches
    if not switches.is_on("fresh_helper", copy_dir):
        return None
    mine = settings(home if home is not None else Path(copy_dir).parent)
    return _verdict(copy_dir, agent_id, carried(conn, agent_id) if count is None else count, mine)


def tired_all(conn, copy_dir, agent_ids, home=None) -> dict:
    """`{agent id: tired's answer or None}` for each of `agent_ids`, with one query for the counts, the switch and the
    settings read once. All None with the switch off."""
    from . import switches
    ids = list(agent_ids)
    if not ids or not switches.is_on("fresh_helper", copy_dir):
        return {a: None for a in ids}
    mine = settings(home if home is not None else Path(copy_dir).parent)
    counts = carried_all(conn) or {}   # a count that cannot be read is no one tired: the hand-off is heard
    return {a: _verdict(copy_dir, a, counts.get(a, 0), mine) for a in ids}


def last_report(conn, agent_id: str):
    """The note a fresh helper starts from, `{"part", "path", "branch"}`, or None. Today this is the newest `GiveBack`
    this Agent `GAVE_BACK` (its `note` and `branch`). This is the one place the per-part report record of the sibling
    build `part-reports` feeds later: the newest of that record and the give-back note."""
    from . import sorting
    try:
        rows = sorting.run(conn, "MATCH (a:Agent {id: $a})-[:GAVE_BACK]->(g:GiveBack)-[:GIVES_BACK]->(c:Choice) "
                                 "RETURN c.id AS part, g.note AS path, g.branch AS branch, g.at AS at, g.id AS id",
                           {"a": agent_id})
    except Exception:
        return None
    rows = [r for r in rows if isinstance(r.get("path"), str) and r["path"]]
    if not rows:
        return None
    r = max(rows, key=lambda r: (r["at"] if isinstance(r["at"], str) else "", r["id"]))
    return {"part": r["part"], "path": r["path"], "branch": r["branch"] if isinstance(r["branch"], str) else ""}


# what a helper hears (the program's own fixed words, made from the record only; the note's text is never in them)
FRESH_LINE = "{helper} was passed over for this part. Start from its note: {path}{branch}."   # stand-in words (picks page)
TIRED_PARTS = "You have carried {n} parts, so new parts go to a fresh helper under the same sign-in."   # stand-in words (picks page)
TIRED_FULL = "Your conversation is {percent}% full, so new parts go to a fresh helper under the same sign-in."   # stand-in words (picks page)
TIRED_COUNT_ONLY = " Its fullness could not be read, so the count alone decided."   # stand-in words (picks page)
TURNED_AWAY = "No other part is named for you: new parts go to a fresh helper under the same sign-in."   # stand-in words (picks page)
TOLD_SUFFIX = ".told"


def fresh_line(helper, path, branch) -> str:
    """The sentence a fresh helper hears after the usual hand-off line: the tired helper it was passed over for and that
    helper's note (path, and the branch when there is one), cut as `handoutheard.line_text` cuts them."""
    from . import hooks
    branch = hooks.plain(branch, 200)
    return FRESH_LINE.format(helper=hooks.plain(helper or "a helper"), path=hooks.plain(path, 200),
                             branch=f" (branch {branch})" if branch else "")


def tired_line(got: dict) -> str:
    """The one line a tired helper sees, from `tired`'s answer."""
    if got["why"] == "parts":
        line = TIRED_PARTS.format(n=int(got["parts"]))
        return line + TIRED_COUNT_ONLY if got.get("count_only") else line
    return TIRED_FULL.format(percent=int(got["percent"]))


def agent_id_of(copy_name: str, session_id: str) -> str:
    """`hooks.agent_item_id(copy_name, session_id)` made without importing `hooks` (the status line runs at every
    refresh): `agent-<copy>-<16 hex of sha256(session id + newline)>`."""
    import hashlib
    from . import actions
    digest = hashlib.sha256((session_id + "\n").encode("utf-8", "surrogatepass")).hexdigest()[:16]
    return f"{actions.id_prefix('Agent', copy_name)}{digest}"


def told_file(copy_dir, agent_id: str) -> Path:
    """`<copy>/context/<agent id>.told`: kept once the tired helper has seen its line (never synced)."""
    return Path(copy_dir) / CONTEXT_DIR / f"{agent_id}{TOLD_SUFFIX}"


def was_told(copy_dir, agent_id: str) -> bool:
    return told_file(copy_dir, agent_id).exists()


def mark_told(copy_dir, agent_id: str) -> None:
    """Keep the mark (mode 600, folder mode 700); an OS error is swallowed (the session's own state keeps it then)."""
    path = told_file(copy_dir, agent_id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
        os.close(fd)
        os.chmod(path, 0o600)
    except OSError:
        pass


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(prog="python -m gatekeeper.freshhelper")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("set")
    s.add_argument("--home", required=True)
    s.add_argument("--parts", type=int)
    s.add_argument("--percent", type=int)
    sh = sub.add_parser("show")
    sh.add_argument("--home", required=True)
    args = p.parse_args(argv)
    try:
        got = set_settings(args.home, args.parts, args.percent) if args.cmd == "set" else settings(args.home)
    except FreshHelperError as e:
        print(e, file=sys.stderr)
        return 1
    print(f"parts {got['parts']}\npercent {got['percent']}")   # stand-in words (picks page)
    return 0


if __name__ == "__main__":
    sys.exit(main())
