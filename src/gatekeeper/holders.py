"""Who holds each part of the plan now, and whether a holder is still there (docs/holders.md, switch `no_double_take`).

A helper holds a part from its claim (`hooks.claim`: a Work it TOOK that SERVES the part) until it takes another task,
its session ends (an `Ended` record), a person ends its listing (`ENDED_BY`), or its program's process is gone. Silence
is never a reason: a helper's busy mark is renewed only at the start and end of a tool call, so a helper inside one long
test call says nothing for as long as the test runs. No silence limit is used here at all.

The process check is local: a claim made on this laptop writes the claiming program's process id and start time to
`<copy>/holders/<agent key>.json` (never synced). A holder on another laptop, or one with no such file, is gone only when
the record says so (its `Ended`, written by its own laptop).

The reads are pure functions over rows, so the hooks, `up`, the Agents screen and the tests share them. Nothing here
writes to the graph: the hooks and `up` do, and the give-back note is `holdernote.py`.

`python -m gatekeeper.holders DIR [--json]` prints the parts held now, by whom, and the line that says why when a part
is held by two or more (the cases the check cannot stop: two copies apart, and helpers without hooks)."""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from . import oscompat

SWITCH = "no_double_take"
FOLDER = "holders"  # in the copy folder: one small file per claiming Agent of this laptop, and `given-back.json`
DONE_FILE = "given-back.json"
EVERY_SECONDS = 60  # how often `up` looks for holders of this laptop that have gone
EVERY_ENV = "RELATE_HOLDERS_EVERY"  # tests only: seconds between `up`'s looks in place of `EVERY_SECONDS`


def every_seconds() -> float:
    try:
        return max(0.2, float(os.environ.get(EVERY_ENV) or EVERY_SECONDS))
    except ValueError:
        return EVERY_SECONDS

# every Work some Agent took that serves a part, with the Work's time (set by the gatekeeper)
WORKS = ("MATCH (a:Agent)-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) "
         "RETURN a.id AS agent, a.name AS name, a.tool AS tool, w.id AS work, w.at AS at, c.id AS part, c.title AS title "
         "ORDER BY agent, at, work")
# every Work an Agent took, served part or not (a later task with no part still ends the holding of the earlier one)
TOOK = "MATCH (a:Agent)-[:TOOK]->(w:Work) RETURN a.id AS agent, w.id AS work, w.at AS at"
SESSIONS = ("MATCH (a:Agent)-[:REGISTERED]->(s:Session) "
            "RETURN a.id AS agent, s.session AS session, s.folder AS folder")
ENDED = "MATCH (a:Agent)-[:ENDED]->(e:Ended) RETURN a.id AS agent, max(e.at) AS at"
LISTED = "MATCH (a:Agent)-[:LISTED_BY]->(p:Person) RETURN a.id AS agent, p.name AS by"
LISTING_ENDED = "MATCH (a:Agent)-[:ENDED_BY]->(p:Person) RETURN a.id AS agent"

HOOKED = ("claude-code", "codex", "opencode")  # the programs whose helpers run the claim (OpenCode through its plugin)
SHELLS = {"sh", "bash", "dash", "zsh", "fish", "ksh", "env", "sandbox-exec", "bwrap", "nice", "nohup", "timeout",
          "script", "stdbuf", "relate-hook", ".relate-hook"}
_AGENT = re.compile(r"\Aagent-(.+)-(?:[0-9a-f]{16}|listed[a-z0-9]+)\Z")


def laptop_of(agent_id: str) -> str | None:
    """The copy that made the Agent (`agent-<copy>-<16 hex>`, or `agent-<copy>-listed...` for a listed helper)."""
    m = _AGENT.match(agent_id or "")
    return m.group(1) if m else None


# ---- the reads ----------------------------------------------------------------------------------

def _rows(conn, statement: str, params=None) -> list[dict]:
    from . import sorting
    try:
        return sorting.run(conn, statement, params or {})
    except Exception:  # a kinds file without the link (an older copy) reads as nothing
        return []


def read_rows(conn) -> dict:
    """Everything `holders` needs, in one go, through a read-only connection."""
    return {"works": _rows(conn, WORKS), "took": _rows(conn, TOOK), "sessions": _rows(conn, SESSIONS),
            "ended": _rows(conn, ENDED), "listed": _rows(conn, LISTED), "listing_ended": _rows(conn, LISTING_ENDED)}


def holders(rows: dict) -> dict[str, list[dict]]:
    """{part id: [holder]} for every part a helper holds by its latest task. A holder is an Agent with a session record
    (a hook registered it) or a person's listing, whose newest Work serves the part; an inner helper (no session, no
    listing) shares its session's Work and is never a holder of its own. Each holder is {"agent", "name", "program",
    "laptop", "work", "since", "title", "session", "folder", "listed", "ended", "ended_at"}: `ended` is True when an
    `Ended` or a listing's end is recorded (then the part is free by the record)."""
    sessions = {r["agent"]: r for r in rows.get("sessions") or []}
    listed = {r["agent"] for r in rows.get("listed") or []}
    ended = {r["agent"]: r.get("at") for r in rows.get("ended") or []}
    gone_listing = {r["agent"] for r in rows.get("listing_ended") or []}
    newest: dict[str, tuple] = {}
    for r in rows.get("took") or []:
        key = (r.get("at") or "", r.get("work") or "")
        if r["agent"] not in newest or key > newest[r["agent"]]:
            newest[r["agent"]] = key
    out: dict[str, list[dict]] = {}
    for r in rows.get("works") or []:
        agent = r["agent"]
        if agent not in sessions and agent not in listed:
            continue
        if newest.get(agent, ("", "")) != (r.get("at") or "", r.get("work") or ""):
            continue  # not its latest task
        s = sessions.get(agent) or {}
        row = {"agent": agent, "name": r.get("name") or agent, "program": r.get("tool") or "",
               "laptop": laptop_of(agent), "work": r["work"], "since": r.get("at") or "", "title": r.get("title") or "",
               "session": s.get("session"), "folder": s.get("folder"), "listed": agent in listed,
               "ended": agent in ended or agent in gone_listing, "ended_at": ended.get(agent)}
        mine = out.setdefault(r["part"], [])
        if all(h["agent"] != agent for h in mine):
            mine.append(row)
    for part in out:
        out[part].sort(key=lambda h: (h["since"], h["agent"]))
    return out


def read(copy_dir) -> dict[str, list[dict]]:
    """`holders` read from the copy's graph through Relate's read-only server (no lock; works while `up` runs)."""
    from .pagedata import ReadOnlyConnection
    conn = ReadOnlyConnection(Path(copy_dir) / "graph")
    try:
        return holders(read_rows(conn))
    finally:
        conn.close()


# ---- is the holder's program still running? (this laptop only) ---------------------------------

def agent_key(agent_id: str) -> str:
    from .hooks import sha16
    return sha16(agent_id)


def proc_path(copy_dir, agent_id: str) -> Path:
    return Path(copy_dir) / FOLDER / f"{agent_key(agent_id)}.json"


GONE, UNKNOWN = "gone", "unknown"  # `_proc_stat`'s two answers that are not a running process
KNOWN_PROGRAMS = {"claude", "node", "codex", "opencode", "bun", "deno"}  # what a claim may name as its program by itself


def _proc_stat(pid: int):
    """(name, parent pid, start mark) of a running process; `GONE` when it is certainly not running (no such process,
    or a zombie); `UNKNOWN` when it could not be told. Linux reads `/proc`; elsewhere `ps` with LC_ALL=C and TZ=UTC
    (the start time is printed in the local zone, which may differ between the claim's environment and `up`'s).
    Windows: the process list and the creation time, through `oscompat`."""
    if oscompat.IS_WINDOWS:
        alive = oscompat.pid_alive(pid)
        if alive is False:
            return GONE
        name, parent, started = oscompat.process_name(pid), oscompat.parent_pid(pid), oscompat.process_start(pid)
        if alive is None or not name or parent is None or started is None:
            return UNKNOWN
        return name, parent, started
    if Path("/proc/self/stat").exists():
        try:
            text = Path(f"/proc/{pid}/stat").read_text()
        except FileNotFoundError:
            return GONE
        except OSError:
            return UNKNOWN
        try:
            name = text[text.index("(") + 1:text.rindex(")")]
            fields = text[text.rindex(")") + 2:].split()
            if fields[0] == "Z":
                return GONE
            return name, int(fields[1]), fields[19]
        except (ValueError, IndexError):
            return UNKNOWN
    try:
        done = subprocess.run(["ps", "-o", "stat=,ppid=,lstart=,comm=", "-p", str(pid)], capture_output=True, text=True,
                              timeout=5, env={**os.environ, "LC_ALL": "C", "TZ": "UTC"})
    except (OSError, subprocess.SubprocessError):
        return UNKNOWN
    out = done.stdout.strip()
    if not out:
        return GONE if done.returncode == 1 and not done.stderr.strip() else UNKNOWN
    words = out.split()
    if words[0].startswith("Z"):
        return GONE
    if len(words) < 8:
        return UNKNOWN
    try:
        return " ".join(words[7:]), int(words[1]), " ".join(words[2:7])
    except ValueError:
        return UNKNOWN


def program_process(start: int | None = None, known_only: bool = False) -> dict | None:
    """The program this command runs under: from the parent process up, the first that is not a shell or a wrapper.
    The session-start hook is run by the program itself, so there any name counts; a claim may run under a helper's own
    wrapper (`make`, `uv run`...), which exits at once, so with `known_only` a process counts only when its name is a
    known helper program. {"pid", "started", "name"} or None."""
    pid = start if start is not None else os.getppid()
    for _ in range(12):
        if pid <= 1:
            return None
        st = _proc_stat(pid)
        if not isinstance(st, tuple):
            return None
        name, parent, started = st
        base = os.path.basename(name).lstrip("-")
        if base not in SHELLS and (not known_only or base in KNOWN_PROGRAMS):
            return {"pid": pid, "started": started, "name": base}
        pid = parent  # a shell, or (with `known_only`) a wrapper: walk on up
    return None


def _kept(copy_dir, agent_id: str) -> dict:
    try:
        data = json.loads(proc_path(copy_dir, agent_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_kept(copy_dir, agent_id: str, data: dict) -> None:
    path = proc_path(copy_dir, agent_id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"agent": agent_id, **data}), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def remember_process(copy_dir, agent_id: str, proc: dict | None, replace: bool = True) -> None:
    """Keep the Agent's program process on this laptop (best effort: a sandbox that keeps the helper out of the copy
    folder leaves no file, and then only the record can free the part). The session-start hook replaces it (a resumed
    session is a new process); a claim only fills it in when nothing is kept (`replace` False)."""
    if not proc:
        return
    kept = _kept(copy_dir, agent_id)
    if kept.get("pid") and not replace:
        return
    _write_kept(copy_dir, agent_id, {**kept, "pid": proc["pid"], "started": proc["started"],
                                     "name": proc.get("name", ""), "at": time.time()})


def remember_branch(copy_dir, agent_id: str, part: str, branch: str | None) -> None:
    """Keep the branch the Agent's working folder was on when it claimed the part: the give-back note goes there and
    nowhere else."""
    kept = _kept(copy_dir, agent_id)
    branches = kept.get("branches") if isinstance(kept.get("branches"), dict) else {}
    branches[part] = branch or ""
    _write_kept(copy_dir, agent_id, {**kept, "branches": branches})


def claimed_branch(copy_dir, agent_id: str, part: str) -> str | None:
    branches = _kept(copy_dir, agent_id).get("branches")
    got = branches.get(part) if isinstance(branches, dict) else None
    return got if isinstance(got, str) and got else None


def process_gone(copy_dir, agent_id: str) -> bool:
    """True only when this laptop kept the Agent's program process and that process is certainly not running now (or
    its id now belongs to a later process). No file, a file that cannot be read, or a process that cannot be looked at
    is False: never free a part on a guess."""
    kept = _kept(copy_dir, agent_id)
    try:
        pid, started = int(kept["pid"]), str(kept["started"])
    except (KeyError, ValueError, TypeError):
        return False
    st = _proc_stat(pid)
    if st == GONE:
        return True
    return isinstance(st, tuple) and st[2] != started


def overnight_gone(copy_dir) -> set[str]:
    """Session ids of this kit's All-Nighter helpers whose run says they are not running or whose process groups are gone
    (`runner.stale_sessions`, read from the run folders beside the copy). Nothing when `ps` cannot list processes: a
    listing that failed would make every helper look gone."""
    if oscompat.IS_WINDOWS:   # the overnight runner refuses to run there: no helpers of its own to look for
        return set()
    try:
        listing = subprocess.run(["ps", "-ax", "-o", "pid="], capture_output=True, text=True, timeout=10)
        if listing.returncode or not listing.stdout.strip():
            return set()
        from .overnight import runner
        return runner.stale_sessions(Path(copy_dir).resolve().parent)
    except Exception:
        return set()


def gone_reason(copy_dir, me: str, holder: dict, overnight=None) -> str | None:
    """Why the holder no longer holds its part, or None while it does: "ended" (the record says so, on any laptop) or
    "process" (a holder of this laptop whose program is no longer running). Never silence."""
    if holder["ended"]:
        return "ended"
    if holder["laptop"] != me or holder["listed"]:
        return None
    if process_gone(copy_dir, holder["agent"]):
        return "process"
    if holder.get("session") and overnight is not None and holder["session"] in overnight:
        return "process"
    return None


# ---- held by two: the cases the check cannot stop -----------------------------------------------

# stand-in words (picks page)
WHY_APART = ("{a} and {b} took it on two laptops whose copies had not swapped records yet, so neither claim "
             "could be turned away.")
# stand-in words (picks page)
WHY_NO_HOOKS = "{a} was listed by a person and runs no claim check, so nothing turned the second take away."
# stand-in words (picks page)
WHY_SAME_TIME = "Both took it before either claim was checked (the check was off, or both claimed at the same moment)."


def why_two(held: list[dict]) -> str | None:
    """The one line that says why a part is held by two or more live holders, or None for fewer."""
    if len(held) < 2:
        return None
    laptops = []
    for h in held:
        if h.get("laptop") not in laptops:
            laptops.append(h.get("laptop"))
    if len(laptops) >= 2:
        a = next(h for h in held if h.get("laptop") == laptops[0])
        b = next(h for h in held if h.get("laptop") == laptops[1])
        return WHY_APART.format(a=_who(a), b=_who(b))
    odd = next((h for h in held if h.get("listed") or (h.get("program") or "") not in HOOKED), None)
    if odd is not None:
        return WHY_NO_HOOKS.format(a=_who(odd))
    return WHY_SAME_TIME


def _who(h: dict) -> str:
    from .hooks import plain
    name = plain(h.get("name") or h.get("agent") or "a helper", 60)
    return f"{name} ({h['laptop']})" if h.get("laptop") else name


def live(copy_dir, me: str, by_part: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """Only the holders that still hold (`gone_reason` None), for every part."""
    overnight = None
    out = {}
    for part, held in by_part.items():
        keep = []
        for h in held:
            if h["laptop"] == me and not h["ended"] and h.get("session") and overnight is None:
                overnight = overnight_gone(copy_dir)
            if gone_reason(copy_dir, me, h, overnight) is None:
                keep.append(h)
        if keep:
            out[part] = keep
    return out


def summary(copy_dir) -> dict:
    """{"parts": [{"part", "title", "holders": [...], "why"}]} for the parts held now, the ones held by two first."""
    from . import client
    me = client.copy_name(copy_dir) or ""
    held = live(copy_dir, me, read(copy_dir))
    parts = [{"part": p, "title": hs[0]["title"], "holders": hs, "why": why_two(hs)} for p, hs in held.items()]
    parts.sort(key=lambda p: (p["why"] is None, p["title"], p["part"]))
    return {"copy": me, "parts": parts}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m gatekeeper.holders",
                                description="The parts held now, by whom, and why a part is held by two.")
    p.add_argument("copy")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    try:
        data = summary(a.copy)
    except Exception as e:
        print(f"error: the holders could not be read: {e}", file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps(data, indent=1))
        return 0
    from .hooks import local_time, plain
    if not data["parts"]:
        print("No part is held now.")  # stand-in words (picks page)
    for part in data["parts"]:
        names = ", ".join(f"{_who(h)} since {local_time(h['since']) or '?'}" for h in part["holders"])
        print(f"{plain(part['title'], 80)} ({part['part']}): {names}")
        if part["why"]:
            print(f"  held by {len(part['holders'])}: {part['why']}")  # stand-in words (picks page)
    return 0


if __name__ == "__main__":
    sys.exit(main())
