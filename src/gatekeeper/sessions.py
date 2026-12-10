"""Which AI coding sessions are running, where, on what, and how a program on this laptop reaches
each one (docs/sessions.md).

`python -m gatekeeper.sessions DIR [--version VERSION_ID] [--all] [--json] [--show-query]` reads the
copy's graph through Relate's read-only server: it takes no copy lock, so it works while `up` runs.
It reads what the hooks recorded (a Session item for each session's main Agent, an Ended item when
its SessionEnd moment ran) and delivers nothing.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

from . import sorting

NOTE = ("A session that crashed leaves no Ended record, so it still shows here as running; "
        "nothing is delivered to any session by this read.")

SESSIONS = (
    "MATCH (a:Agent)-[:REGISTERED]->(s:Session) "
    "OPTIONAL MATCH (a)-[:ENDED]->(e:Ended) "
    "RETURN a.id AS agent, a.name AS name, a.tool AS tool, s.id AS item, s.session AS session, "
    "s.reach AS reach, s.folder AS folder, count(e) > 0 AS ended, max(e.at) AS ended_at "
    "ORDER BY agent")

TASKS = (
    "MATCH (a:Agent)-[:REGISTERED]->(:Session) "
    "MATCH (a)-[:TOOK]->(w:Work) OPTIONAL MATCH (w)-[:SERVES]->(c:Choice) "
    "RETURN a.id AS agent, w.id AS work, w.title AS title, w.at AS at, c.id AS choice, c.title AS part "
    "ORDER BY agent, at, work, choice")

QUERIES = {
    "sessions (a Session item, its Agent, and an Ended item if there is one)": SESSIONS,
    "each session's tasks (the Work its Agent TOOK and the part each SERVES)": TASKS,
    "current versions": sorting.CURRENT_VERSIONS,
    "who has heard a version (run for each current version)": sorting.HEARD,
}
VERSION_QUERY_NOTE = "with --version: the sorting of that version (docs/sorting.md), its queries are `sort_version`'s"

AGENT_ID = re.compile(r"\Aagent-(.+)-[0-9a-f]{16}\Z")


class SessionsError(Exception):
    """A plain reason the read cannot go on."""


def laptop_of(agent_id: str) -> str | None:
    """The copy that made the Agent: its id is `agent-<copy>-<16 hex>`."""
    m = AGENT_ID.match(agent_id or "")
    return m.group(1) if m else None


def socket_state(reach: str | None) -> str | None:
    """For a `uds:PATH` reach: whether the socket file is still there (best effort), else None."""
    if not reach or not reach.startswith("uds:"):
        return None
    return "exists" if os.path.exists(reach[4:]) else "missing"


def read_sessions(conn, this_copy: str, version: str | None = None, show_all: bool = False) -> dict:
    """The sessions as plain dicts. `this_copy` is the copy being read (the sessions it made are on
    this laptop). With `version`, only the sessions that current version touches (the sorting says
    stop or warning), each with whether it has heard it."""
    rows = sorting.run(conn, SESSIONS)
    tasks: dict[str, dict] = {}
    for r in sorting.run(conn, TASKS):
        best = tasks.get(r["agent"])
        key = (r["at"] or "", r["work"])
        if best is None or key > best["key"]:
            tasks[r["agent"]] = best = {"key": key, "work": r["work"], "title": r["title"], "at": r["at"],
                                        "serves": []}
        if key == best["key"] and r["choice"] is not None:
            best["serves"].append({"id": r["choice"], "title": r["part"]})
    current = [v["id"] for v in sorting.current_versions(conn)]
    heard = {v: {r["agent"]: r for r in sorting.heard(conn, v)} for v in current}
    touched = None
    if version is not None:
        if version not in current:
            raise SessionsError(f"{version} is not a current version (the current ones: "
                                f"{', '.join(current) if current else 'none'})")
        touched = {a["id"]: a for a in sorting.sort_version(conn, version)["agents"]
                   if a["answer"] in ("stop", "warning")}
    out = []
    for r in rows:
        if r["ended"] and not show_all:
            continue
        if touched is not None and r["agent"] not in touched:
            continue
        laptop = laptop_of(r["agent"])
        this = laptop == this_copy
        task = tasks.get(r["agent"])
        entry = {
            "name": r["name"], "program": r["tool"], "laptop": laptop, "this_laptop": this,
            "folder": r["folder"], "session": r["session"], "reach": r["reach"] or "",
            "socket": socket_state(r["reach"]) if this else None, "agent": r["agent"], "item": r["item"],
            "task": ({"work": task["work"], "title": task["title"], "at": task["at"], "serves": task["serves"]}
                     if task else None),
            "not_heard": [v for v in current if not (heard[v].get(r["agent"]) or {}).get("heard")],
            "ended": bool(r["ended"]), "ended_at": r["ended_at"] if r["ended"] else None}
        if touched is not None:
            a = touched[r["agent"]]
            entry["version"] = {"id": version, "answer": a["answer"], "heard": a["heard"], "heard_at": a["heard_at"]}
        out.append(entry)
    return {"copy": this_copy, "version": version, "current_versions": current, "sessions": out, "note": NOTE}


def line_of(s: dict) -> str:
    """One session as one line."""
    reach = s["reach"] or "none recorded"
    if s["socket"]:
        reach += f" (socket file {s['socket']})"
    parts = [f"{s['name']}", f"program {s['program']}", f"laptop {s['laptop'] or 'unknown'}",
             f"folder {s['folder']}", f"reach {reach}"]
    t = s["task"]
    if t:
        serves = ", ".join(f"'{p['title']}'" for p in t["serves"])
        parts.append(f"task '{t['title']}'" + (f" serving {serves}" if serves else ""))
    else:
        parts.append("task none taken")
    parts.append("has not heard " + (", ".join(s["not_heard"]) if s["not_heard"] else "nothing: has heard every current version"))
    if "version" in s:
        v = s["version"]
        parts.append(f"{v['id']}: {v['answer']}, " + (f"heard at {v['heard_at']}" if v["heard"] else "not heard"))
    if s["ended"]:
        parts.append(f"ended at {s['ended_at']}")
    return " | ".join(parts)


def show(copy_dir, version: str | None = None, show_all: bool = False) -> dict:
    """Read the copy's sessions (the dict `read_sessions` makes), or raise SessionsError."""
    from .copy import Copy, CopyError
    from .pagedata import PageDataError, ReadOnlyConnection
    try:
        copy = Copy.open(copy_dir)
    except CopyError as e:
        raise SessionsError(str(e)) from None
    if "Session" not in copy.kinds.fields:
        return {"copy": copy.name, "version": version, "current_versions": [], "sessions": [], "note": NOTE,
                "no_kinds": True}
    try:
        conn = ReadOnlyConnection(copy.graph_dir)
    except PageDataError as e:
        raise SessionsError(str(e)) from None
    try:
        return read_sessions(conn, copy.name, version, show_all)
    except PageDataError as e:
        raise SessionsError(str(e)) from None
    except ValueError as e:
        raise SessionsError(str(e)) from None
    finally:
        conn.close()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m gatekeeper.sessions",
                                description="List the AI coding sessions recorded in a copy (read-only).")
    p.add_argument("dir", help="the copy folder")
    p.add_argument("--version", metavar="VERSION_ID", help="only the sessions this current version touches")
    p.add_argument("--all", action="store_true", help="also the sessions that have ended")
    p.add_argument("--json", action="store_true", help="the same as JSON")
    p.add_argument("--show-query", action="store_true", help="also print the Cypher")
    args = p.parse_args(argv)
    try:
        data = show(args.dir, args.version, args.all)
    except SessionsError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({**data, "queries": QUERIES} if args.show_query else data, indent=2))
        return 0
    if data.get("no_kinds"):
        print(f"No session is recorded: {data['copy']}'s kinds have no Session, so it cannot hold one "
              "(`start` offers the kinds upgrade).")
    else:
        sessions = data["sessions"]
        what = (f"touched by {args.version}" if args.version else "running") if not args.all else \
            (f"touched by {args.version} (running and ended)" if args.version else "running and ended")
        print(f"{len(sessions)} session{'' if len(sessions) == 1 else 's'} {what} in {data['copy']}:")
        for s in sessions:
            print("  " + line_of(s))
    if args.show_query:
        print("Cypher of each graph read:")
        for what, text in QUERIES.items():
            print(f"-- {what}")
            print(text)
        print(f"-- {VERSION_QUERY_NOTE}")
    print(data["note"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
