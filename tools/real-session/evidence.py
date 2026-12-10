#!/usr/bin/env python3
"""Turn what one machine saved into the real-session protocol's evidence (tools/real-session/PROTOCOL.md).
The runner calls it on either machine (over ssh on the other one). `events`, `mtimes`, `arrivals` and
`clock` use the standard library only; `heard` and `saidback` read the copy's graph through the repo's
read-only connection and need the repo's `.venv` python (they add `<repo>/src` to the path themselves).

  evidence.py events TRANSCRIPT [TRANSCRIPT ...] --clock mac|other --worktree W   (one JSON line per tool call)
  evidence.py mtimes --machine mac|other --helper H1=W1 --helper H2=W2 ...        (mtimes/<machine>.json)
  evidence.py heard COPY_DIR --helper H1=W1 ... [--version change1=VERSION_ID ...] (the heard item)
  evidence.py saidback COPY_DIR --helper H1=W1 ... [--version ...]                 (saidback.json)
  evidence.py arrivals COPY_DIR --version change1=VERSION_ID ... [--machine mac]   (run.json arrivals items)
  evidence.py records COPY_DIR --item NAME=ID ...                                  (is each id in this copy's change log, and when; how many requests it refused)
  evidence.py clock                                                                (time.time())
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SOURCE_LOG = "change log entry"


def iso(t: float) -> str:
    d = datetime.fromtimestamp(t, timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def strip_root(path, worktree) -> str:
    """`path` relative to the worktree (also when it is spelled through a link, as /var and /private/var)."""
    p = str(path).replace("\\", "/")
    for root in dict.fromkeys([str(worktree), os.path.realpath(worktree)]):
        w = root.rstrip("/") + "/"
        if p.startswith(w):
            return p[len(w):]
    while p.startswith("./"):
        p = p[2:]
    return p


ACTIONS = {"Write": "write", "Edit": "edit", "MultiEdit": "edit", "NotebookEdit": "edit", "Bash": "bash", "Read": "read"}


def events(transcripts, clock: str, worktree) -> list:
    """One event per tool call, in order: `t` is the read time of the line that carries the call."""
    out, seen = [], set()
    for tpath in transcripts:
        with open(tpath, encoding="utf-8") as f:
            for raw in f:
                try:
                    wrapper = json.loads(raw)
                    obj = json.loads(wrapper["line"])
                except (ValueError, KeyError, TypeError):
                    continue
                content = (obj.get("message") or {}).get("content") if isinstance(obj, dict) and obj.get("type") == "assistant" else None
                for block in content if isinstance(content, list) else []:
                    if not (isinstance(block, dict) and block.get("type") == "tool_use"):
                        continue
                    if block.get("id") in seen:
                        continue
                    seen.add(block.get("id"))
                    tool, tin = block.get("name"), block.get("input") or {}
                    action = ACTIONS.get(tool, "other")
                    path = tin.get("file_path") or tin.get("notebook_path")
                    ev = {"t": wrapper["read_at"], "clock": clock, "tool": tool,
                          "path": None if action == "bash" or not isinstance(path, str) else strip_root(path, worktree),
                          "action": action}
                    if action == "bash":
                        ev["command"] = tin.get("command")
                    out.append(ev)
    return out


def mtimes(machine: str, helpers: dict) -> dict:
    """Every file in each helper's worktree except `.git`, with its modification time (UTC, this clock)."""
    files = []
    for helper, root in helpers.items():
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d != ".git"]
            for name in filenames:
                if name == ".git":  # a linked worktree's pointer file
                    continue
                full = os.path.join(dirpath, name)
                try:
                    m = os.lstat(full).st_mtime
                except OSError:
                    continue
                files.append({"helper": helper, "path": os.path.relpath(full, root).replace(os.sep, "/"), "mtime": iso(m)})
    files.sort(key=lambda x: (x["helper"], x["path"]))
    return {"machine": machine, "taken_at": iso(time.time()), "files": files}


# ---- reading the graph -----------------------------------------------------------------------------

def graph_rows(copy_dir, statement: str) -> list:
    sys.path[:0] = [str(REPO / "src")]
    from gatekeeper import sorting
    from gatekeeper.pagedata import ReadOnlyConnection
    conn = ReadOnlyConnection(Path(copy_dir) / "graph")
    try:
        return sorting.run(conn, statement, {})
    finally:
        conn.close()


def helper_of(agent_name: str, helpers: dict):
    """The helper whose worktree folder the Agent is named for (`<folder> <8 characters of the session>`; an
    inner helper's name has a type in brackets and belongs to no one here)."""
    if "(" in agent_name:
        return None
    for helper, root in helpers.items():
        if agent_name.startswith(Path(root).name + " "):
            return helper
    return None


def version_name(vid, names: dict):
    return names.get(vid, vid)


def heard(copy_dir, helpers: dict, names: dict) -> dict:
    rows = graph_rows(copy_dir, "MATCH (a:Agent)-[:HEARD]->(h:Heard)-[:OF]->(v:Version) "
                                "RETURN a.name AS agent, v.id AS version, h.at AS at ORDER BY h.at")
    items = [{"helper": helper_of(r["agent"], helpers), "version": version_name(r["version"], names), "at": r["at"]}
             for r in rows]
    return {"read": True, "items": [i for i in items if i["helper"]]}


def saidback(copy_dir, helpers: dict, names: dict) -> dict:
    rows = graph_rows(copy_dir, "MATCH (a:Agent)-[:SAID]->(s:SaidBack)-[:OF]->(v:Version) "
                                "RETURN a.name AS agent, v.id AS version, s.line AS line, s.at AS at ORDER BY s.at")
    items = [{"helper": helper_of(r["agent"], helpers), "version": version_name(r["version"], names),
              "line": r["line"], "at": r["at"]} for r in rows]
    return {"read": True, "items": [i for i in items if i["helper"]]}


def version_of_entry(entry: dict):
    """(version id, time this copy applied it) for a change-log entry that is a signed change, else None."""
    record = entry.get("record")
    action = (record or {}).get("action") if isinstance(record, dict) else None
    if not isinstance(action, dict) or action.get("action") != "change_of_mind" or entry.get("kind") not in ("own", "received"):
        return None
    statement = action.get("statement")
    try:
        version = json.loads(statement)["version"]
    except (ValueError, KeyError, TypeError):
        sys.path[:0] = [str(REPO / "src")]
        from gatekeeper.changes import parse_statement
        version = parse_statement(statement).version
    return version, entry.get("at") or record.get("at")


def arrivals(copy_dir, versions: dict, machine=None) -> list:
    """For each named version, when this copy applied it: its change log entry's time (an own entry carries
    the record's time, a received one the time it arrived)."""
    found = {}
    log = Path(copy_dir) / "changes.jsonl"
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            try:
                got = version_of_entry(json.loads(line))
            except Exception:
                continue
            if got and got[0] not in found:
                found[got[0]] = got[1]
    out = []
    for name, vid in versions.items():
        item = {"version": name, "machine": machine, "at": found.get(vid),
                "source": SOURCE_LOG if vid in found else "not in the change log"}
        out.append(item)
    return out


def records(copy_dir, items: dict) -> dict:
    """For each named item id, the first change-log entry that holds it (it was accepted here: the log holds nothing else): its time and kind,
    and in all how many requests this copy refused (`refusals.jsonl`). Reads files only."""
    log, found = Path(copy_dir) / "changes.jsonl", {}
    lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    for name, wanted in items.items():
        found[name] = {"found": False, "at": None, "kind": None}
        for line in lines:
            if wanted in line:
                try:
                    entry = json.loads(line)
                    at = entry.get("at") or (entry.get("record") or {}).get("at")
                except (ValueError, AttributeError):
                    entry, at = {}, None
                found[name] = {"found": True, "at": at, "kind": entry.get("kind")}
                break
    refusals = Path(copy_dir) / "refusals.jsonl"
    refused = len([l for l in refusals.read_text(encoding="utf-8").splitlines() if l.strip()]) if refusals.exists() else 0
    return {"items": found, "refused": refused}


def pairs(items, what: str) -> dict:
    out = {}
    for item in items or []:
        key, _, value = item.partition("=")
        if not key or not value:
            raise SystemExit(f"evidence.py: {what} must be NAME=VALUE, not {item!r}")
        out[key] = value
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="evidence.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("events")
    e.add_argument("transcripts", nargs="+")
    e.add_argument("--clock", choices=("mac", "other"), required=True)
    e.add_argument("--worktree", required=True)
    m = sub.add_parser("mtimes")
    m.add_argument("--machine", choices=("mac", "other"), required=True)
    m.add_argument("--helper", action="append", required=True)
    for name in ("heard", "saidback"):
        g = sub.add_parser(name)
        g.add_argument("copy")
        g.add_argument("--helper", action="append", required=True)
        g.add_argument("--version", action="append")
    a = sub.add_parser("arrivals")
    a.add_argument("copy")
    a.add_argument("--version", action="append", required=True)
    a.add_argument("--machine", choices=("mac", "other"))
    r = sub.add_parser("records")
    r.add_argument("copy")
    r.add_argument("--item", action="append", default=[])
    sub.add_parser("clock")
    args = ap.parse_args(argv)
    if args.cmd == "events":
        for ev in events(args.transcripts, args.clock, args.worktree):
            print(json.dumps(ev))
        return 0
    if args.cmd == "mtimes":
        print(json.dumps(mtimes(args.machine, pairs(args.helper, "--helper")), indent=1))
    elif args.cmd in ("heard", "saidback"):
        fn = heard if args.cmd == "heard" else saidback
        print(json.dumps(fn(args.copy, pairs(args.helper, "--helper"), {v: k for k, v in pairs(args.version, "--version").items()}), indent=1))
    elif args.cmd == "arrivals":
        print(json.dumps(arrivals(args.copy, pairs(args.version, "--version"), args.machine), indent=1))
    elif args.cmd == "records":
        print(json.dumps(records(args.copy, pairs(args.item, "--item")), indent=1))
    else:
        print(repr(time.time()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
