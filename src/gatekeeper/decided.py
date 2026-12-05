"""A helper's own one-line account of each choice it made (docs/decided.md): the cleaning and limits the
`decide` command shares with the read, and the read.

`python -m gatekeeper.decided DIR [--since ISO] [--json] [--show-query]` reads the copy's graph through
Relate's read-only server: it takes no copy lock, so it works while `up` runs. The part the hooks
import (`clean_texts`, the limits) loads nothing of Relate; the read imports what it needs when it runs.
"""

import argparse
import json
import re
import sys
from datetime import datetime, timezone

from . import saidback

DECIDED_MAX = 120  # the most characters of each of chose, why and over, after the one cleaner
CHOICE = "choice"
LEFT_OUT = "left out"  # anything a helper made smaller than what was asked
TYPES = (CHOICE, LEFT_OUT)

NOTE = ("A line is a helper's own account of its choice, written with the decide command; code cannot make "
        "a helper log one, so a piece of work that changed files and has no line is listed as 'no choices "
        "logged'. Nothing here has been overturned: overturning a line is not built.")

DECIDED = (
    "MATCH (a:Agent)-[:DECIDED]->(d:Decided) OPTIONAL MATCH (d)-[:ABOUT]->(w:Work) "
    "RETURN d.id AS id, d.type AS type, d.chose AS chose, d.why AS why, d.over AS over, d.at AS at, "
    "a.id AS agent, a.name AS name, a.tool AS tool, w.id AS work, w.title AS title, w.at AS work_at "
    "ORDER BY id, work_at, work")

WORK_WITH_FILES = (
    "MATCH (w:Work)-[:CHANGED]->(f:File) OPTIONAL MATCH (a:Agent)-[:TOOK]->(w) "
    "RETURN w.id AS work, w.title AS title, w.at AS at, a.id AS agent, a.name AS name, a.tool AS tool, "
    "count(f) AS files ORDER BY work, agent")

WORK_WITH_CHOICES = "MATCH (:Decided)-[:ABOUT]->(w:Work) RETURN DISTINCT w.id AS work ORDER BY work"

QUERIES = {
    "each choice, its helper and the task it is about": DECIDED,
    "each piece of work that changed files, with its helper and the number of files": WORK_WITH_FILES,
    "the work that has a choice logged": WORK_WITH_CHOICES,
}

AGENT_ID = re.compile(r"\Aagent-(.+)-[0-9a-f]{16}\Z")
TIME = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")


class DecidedError(Exception):
    """A plain reason the command or the read cannot go on."""


def clean_texts(chose, why, over="") -> tuple[str, str, str]:
    """The three texts through the one cleaner (`saidback.clean`), each checked: `chose` and `why` are
    not empty and none is longer than DECIDED_MAX characters (`over` may be empty). Raises DecidedError
    with one plain line."""
    out = []
    for name, flag, text, may_be_empty in (("what it chose", "--chose", chose, False), ("why", "--why", why, False),
                                           ("what it chose over", "--over", over, True)):
        text = saidback.clean(text)
        if not text and not may_be_empty:
            raise DecidedError(f"{name} ({flag}) is empty, so no choice was recorded")
        if len(text) > DECIDED_MAX:
            raise DecidedError(f"{name} ({flag}) is {len(text)} characters, longer than the {DECIDED_MAX} "
                               "allowed, so no choice was recorded")
        out.append(text)
    return out[0], out[1], out[2]


def laptop_of(agent_id: str) -> str | None:
    """The copy that made the Agent: its id is `agent-<copy>-<16 hex>`."""
    m = AGENT_ID.match(agent_id or "")
    return m.group(1) if m else None


def helper_of(agent: str, name, tool) -> dict:
    return {"agent": agent, "name": name, "program": tool, "laptop": laptop_of(agent)}


def since_text(since: str | None) -> str | None:
    """A UTC time as the graph writes it (`2026-12-05T18:00:00Z`), from a time the person typed (a Z or
    an offset, a date alone counts as midnight UTC); None for none. Raises DecidedError."""
    if since is None:
        return None
    try:
        t = datetime.fromisoformat(since.strip().replace("Z", "+00:00"))
    except ValueError:
        raise DecidedError(f"--since {since!r} is not a time (write it like 2026-12-05T18:00:00Z)") from None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def in_order(items: list[dict]) -> list[dict]:
    """Left out first, then the rest; each group newest first, then by id."""
    items = sorted(items, key=lambda i: i["id"])
    items.sort(key=lambda i: i["at"] or "", reverse=True)
    items.sort(key=lambda i: i["type"] != LEFT_OUT)
    return items


def read_decided(conn, this_copy: str, since: str | None = None) -> dict:
    """The choices, and the work with none, as plain dicts, in the order of docs/decided.md. `since` is
    a time as `since_text` makes it."""
    from . import sorting
    items: dict[str, dict] = {}
    for r in sorting.run(conn, DECIDED):
        item = items.get(r["id"])
        if item is None:
            items[r["id"]] = item = {
                "id": r["id"], "type": r["type"] or CHOICE, "chose": r["chose"] or "", "why": r["why"] or "",
                "over": r["over"] or "", "at": r["at"], "helper": helper_of(r["agent"], r["name"], r["tool"]),
                "task": None, "_key": ("", "")}
        key = (r["work_at"] or "", r["work"] or "")
        if r["work"] is not None and key >= item["_key"]:  # written again under a later task: the latest shows
            item["task"], item["_key"] = {"work": r["work"], "title": r["title"]}, key
    decided = in_order([{k: v for k, v in i.items() if k != "_key"} for i in items.values()
                        if since is None or (i["at"] or "") >= since])
    logged = {r["work"] for r in sorting.run(conn, WORK_WITH_CHOICES)}
    works: dict[str, dict] = {}
    for r in sorting.run(conn, WORK_WITH_FILES):
        if r["work"] in logged or (since is not None and (r["at"] or "") < since):
            continue
        best = works.get(r["work"])
        mine = (2, "") if r["agent"] is None else ((r["name"] or "").endswith(")"), r["agent"])  # a session's main Agent before an inner helper, nobody last
        if best is None or mine < best["_mine"]:
            works[r["work"]] = {"work": r["work"], "title": r["title"], "at": r["at"], "files": r["files"],
                                "helper": None if r["agent"] is None else helper_of(r["agent"], r["name"], r["tool"]),
                                "_mine": mine}
    quiet = sorted((w for w in works.values()), key=lambda w: w["work"])
    quiet = [{k: v for k, v in w.items() if k != "_mine"} for w in sorted(quiet, key=lambda w: w["at"] or "", reverse=True)]
    return {"copy": this_copy, "since": since, "count": len(decided),
            "left_out": sum(1 for i in decided if i["type"] == LEFT_OUT), "decided": decided,
            "no_choices_logged": quiet, "note": NOTE}


def show(copy_dir, since: str | None = None) -> dict:
    """Read the copy's choices (the dict `read_decided` makes), or raise DecidedError. A copy whose kinds in
    force have no Decided kind gives `no_kinds` and empty lists."""
    from .copy import Copy, CopyError
    from .pagedata import PageDataError, ReadOnlyConnection
    since = since_text(since)
    try:
        copy = Copy.open(copy_dir)
    except CopyError as e:
        raise DecidedError(str(e)) from None
    if "Decided" not in copy.kinds.fields:
        return {"copy": copy.name, "since": since, "count": 0, "left_out": 0, "decided": [],
                "no_choices_logged": [], "no_kinds": True, "note": NOTE}
    try:
        conn = ReadOnlyConnection(copy.graph_dir)
    except PageDataError as e:
        raise DecidedError(str(e)) from None
    try:
        return read_decided(conn, copy.name, since)
    except PageDataError as e:
        raise DecidedError(str(e)) from None
    finally:
        conn.close()


def line_of(i: dict) -> str:
    """One choice as one line."""
    h, t = i["helper"], i["task"]
    parts = [("LEFT OUT: " if i["type"] == LEFT_OUT else "") + i["chose"], f"why: {i['why']}"]
    if i["over"]:
        parts.append(f"over: {i['over']}")
    parts += [f"{h['name']}", f"program {h['program']}", f"laptop {h['laptop'] or 'unknown'}",
              f"task '{t['title']}'" if t else "no task", i["at"] or "unknown time"]
    return " | ".join(parts)


def quiet_line(w: dict) -> str:
    h = w["helper"]
    who = f"{h['name']} | program {h['program']} | laptop {h['laptop'] or 'unknown'}" if h else "no helper took it"
    return (f"no choices logged: '{w['title']}' changed {w['files']} file{'' if w['files'] == 1 else 's'} | "
            f"{who} | {w['at'] or 'unknown time'}")


class PlainParser(argparse.ArgumentParser):
    def error(self, message):
        raise DecidedError(message)


def main(argv=None) -> int:
    p = PlainParser(prog="python -m gatekeeper.decided",
                    description="List the choices helpers logged in a copy (read-only).")
    p.add_argument("dir", help="the copy folder")
    p.add_argument("--since", metavar="ISO", help="only what is at or after this UTC time")
    p.add_argument("--json", action="store_true", help="the same as JSON (what the app's feed reads)")
    p.add_argument("--show-query", action="store_true", help="also print the Cypher")
    try:
        args = p.parse_args(argv)
        data = show(args.dir, args.since)
    except DecidedError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({**data, "queries": QUERIES} if args.show_query else data, indent=2))
        return 0
    if data.get("no_kinds"):
        print(f"No choice is recorded: {data['copy']}'s kinds have no Decided, so it cannot hold one "
              "(`start` offers the kinds upgrade).")
    else:
        n = data["count"]
        print(f"{n} choice{'' if n == 1 else 's'} logged in {data['copy']} ({data['left_out']} left out):")
        for i in data["decided"]:
            print("  " + line_of(i))
        for w in data["no_choices_logged"]:
            print("  " + quiet_line(w))
    if args.show_query:
        print("Cypher of each graph read:")
        for what, text in QUERIES.items():
            print(f"-- {what}")
            print(text)
    print(data["note"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
