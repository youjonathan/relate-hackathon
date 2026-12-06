"""The Agents screen's routes on the page server (docs/overnight.md, the All-Nighter engine behind them).

Every route needs the page server's `--project`; without one each answers 409. The kit is the project's
(`layout.find_kit`) and its copy must be the page server's own copy. The helper programs come from the
server's own settings (`claude` and `codex`; the test-only environment variables `RELATE_AGENTS_CLAUDE_CMD`
and `RELATE_AGENTS_CODEX_CMD`, read when a route runs, replace them), never from a request.

    GET  /api/agents                      the plan's parts, the newest run, and the helpers of the runs of the last 24 hours
    GET  /api/agents/<run>/<n>/diff       what a helper's branch changed, beside the plan part (read-only git)
    POST /api/agents/start                {"part", "program"}: one helper in the run that is going (409 `needs_settings` when none)
    POST /api/agents/overnight            {"parts", "until", "cap", "test", "codex", "helpers"}: `all-nighter start`, detached
    POST /api/agents/<run>/<n>/merge      {}: 202, then the merge runs in a thread of its own (`merges.jsonl` and the record say how it went)

The page server is single-threaded, so nothing long runs in a request but the two starts (a worktree, a
claim, a detached runner); a merge, whose tests can take minutes, runs in a thread. Reads through Relate
(the plan, the sessions, the Decided lines) are kept for 5 seconds; files are read each time. The whole
contract (every name in the answers) is in the Agents builder's brief; the shapes are in `get_agents`,
`_agent_entry` and `_diff`.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import threading
import time
from argparse import Namespace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import decided, sessions
from .appwrites import WriteError
from .overnight import cards, donewhen, layout, merge, plan, procs, runner, safety, summary, workspace
from .overnight.layout import OvernightError, RunPaths

NO_PROJECT = "the page server was started without --project, so the Agents screen has no project"
CACHE_SECONDS = 5.0
CODEX_CACHE_SECONDS = 30.0
RECENT = timedelta(hours=24)
MAX_RUNS = 5
OUTPUT_LINES = 40
TAIL_BYTES = 400_000
TEXT_MAX = 300
DIFF_MAX = 200_000
DEFAULT_HELPERS = 2
DEFAULT_TEST_TIMEOUT = 20
RUN_ID = re.compile(r"\d{8}-\d{6}")
COUNT = re.compile(r"\d{1,4}")
PROGRAMS = ("claude", "codex")
PROGRAM_NAMES = summary.PROGRAMS


# ---- the stream, as plain lines ----------------------------------------------------------------

def _one_line(text) -> str:
    return " ".join(str(text if text is not None else "").split())


def _cut(text, limit: int = TEXT_MAX) -> str:
    text = _one_line(text)
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _first_line(text) -> str:
    for line in str(text or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


def _tool_text(name, given) -> str:
    """"Bash: <command>", "Edit: <file>" and the like."""
    name = str(name or "tool")
    given = given if isinstance(given, dict) else {}
    keys = {"Bash": ("command",), "Edit": ("file_path",), "MultiEdit": ("file_path",), "Write": ("file_path",),
            "Read": ("file_path",), "NotebookEdit": ("notebook_path",), "Grep": ("pattern",), "Glob": ("pattern",),
            "WebFetch": ("url",), "WebSearch": ("query",), "Task": ("description",), "Agent": ("description",)}
    detail = next((given[k] for k in keys.get(name, ()) if given.get(k)), None)
    if detail is None:
        detail = next((v for v in given.values() if isinstance(v, str) and v.strip()), "")
    return f"{name}: {_one_line(detail)}" if detail else name


def _result_text(block: dict) -> str:
    content = block.get("content")
    if isinstance(content, list):
        content = " ".join(str(b.get("text") or "") for b in content if isinstance(b, dict))
    return str(content or "")


def _claude_entries(obj: dict) -> list[tuple[str, str]]:
    kind = obj.get("type")
    out: list[tuple[str, str]] = []
    message = obj.get("message") if isinstance(obj.get("message"), dict) else {}
    content = message.get("content")
    blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
    if kind == "assistant":
        for block in blocks:
            if block.get("type") == "text" and str(block.get("text") or "").strip():
                out.append(("text", str(block["text"])))
            elif block.get("type") == "tool_use":
                out.append(("tool", _tool_text(block.get("name"), block.get("input"))))
    elif kind == "user":
        for block in blocks:
            if block.get("type") == "tool_result" and block.get("is_error") is True:
                out.append(("error", _first_line(_result_text(block)) or "a tool call failed"))
    elif kind == "result":
        text = str(obj.get("result") or "").strip() or str(obj.get("subtype") or "").replace("_", " ")
        if text:
            out.append(("result", text))
    return out


def _codex_entries(obj: dict) -> list[tuple[str, str]]:
    kind = obj.get("type")
    item = obj.get("item") if isinstance(obj.get("item"), dict) else None
    if kind in ("error", "turn.failed"):
        error = obj.get("error")
        text = obj.get("message") or (error.get("message") if isinstance(error, dict) else error) or "an error"
        return [("error", _first_line(text) or "an error")]
    if kind == "turn.completed":
        return []
    if kind != "item.completed" or item is None:
        return []
    what = item.get("type")
    if what == "agent_message" and str(item.get("text") or "").strip():
        return [("text", str(item["text"]))]
    if what == "command_execution":
        out = [("tool", _tool_text("Bash", {"command": cards._unwrap(item.get("command"))}))]
        status = str(item.get("status") or "")
        code = item.get("exit_code")
        if status in ("declined", "rejected", "failed") or (isinstance(code, int) and code != 0):
            out.append(("error", _first_line(item.get("aggregated_output")) or f"the command {status or 'failed'}"
                        + (f" (exit {code})" if code is not None else "")))
        return out
    if what == "file_change":
        changes = item.get("changes") if isinstance(item.get("changes"), list) else []
        paths = [str(c.get("path")) for c in changes if isinstance(c, dict) and c.get("path")]
        return [("tool", "Edit: " + ", ".join(paths[:3]) + (" and more" if len(paths) > 3 else ""))] if paths else []
    if what == "mcp_tool_call":
        return [("tool", _tool_text(f"{item.get('server') or 'mcp'}.{item.get('tool') or 'tool'}", item.get("arguments")))]
    if what == "error":
        return [("error", _first_line(item.get("message")) or "an error")]
    return []


def stream_to_output(program: str, lines, secrets=()) -> list[dict]:
    """A helper's stream lines, as [(time, raw line)], turned into plain `{"at","kind","text"}` entries
    (kind "text", "tool", "result" or "error"; each text at most 300 characters on one line). Claude's
    stream-json and Codex's JSON events are read; a line that is not JSON is shown as text. Any of `secrets`
    found in a line is replaced by "[token]" first. Text is data: nothing is removed from it but whitespace,
    so the screen must show it as text."""
    out: list[dict] = []
    for at, raw in lines:
        raw = str(raw).strip()
        for secret in secrets:
            if secret:
                raw = raw.replace(secret, "[token]")
        if not raw:
            continue
        try:
            obj = json.loads(raw) if raw.startswith("{") else None
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            found = (_codex_entries if program == "codex" else _claude_entries)(obj)
        else:
            found = [("text", raw)]
        out += [{"at": at or None, "kind": kind, "text": _cut(text)} for kind, text in found if _cut(text)]
    return out


def _tail_lines(path: Path, count: int = OUTPUT_LINES) -> list[tuple[str, str]]:
    """The last `count` stamped lines of a stream file as (time, line), reading only its end."""
    try:
        with open(path, "rb") as handle:
            size = handle.seek(0, os.SEEK_END)
            handle.seek(max(0, size - TAIL_BYTES))
            data = handle.read()
            cut_start = size > TAIL_BYTES
    except OSError:
        return []
    text = data.decode("utf-8", errors="replace")
    rows = text.splitlines()
    if cut_start and rows:
        rows = rows[1:]  # the first line of the end is probably cut
    out = []
    for line in rows[-count:]:
        when, tab, rest = line.partition("\t")
        out.append((when, rest) if tab else ("", line))
    return out


# ---- words ---------------------------------------------------------------------------------------

def state_text(state: str) -> str:
    """Plain words for a helper's state; the summary's own words for an end reason."""
    if state == "running":
        return "Working"
    words = summary.HELPER_ENDS.get(state)
    if words is None:
        return "Ended with no record of why" if state in ("ended", "stopped-unrecorded") else f"Ended ({state})"
    if words.startswith("was "):
        words = words[4:]
    return words[:1].upper() + words[1:]


def plan_line(session: dict | None, part_id: str, plan_data: dict | None) -> dict:
    """{"on_current": bool|null, "line": str}: whether the helper's session has heard every current version."""
    plan_data = plan_data or {}
    if part_id and part_id in {p["id"] for p in plan_data.get("not_live") or []}:
        return {"on_current": False, "line": "Its part is no longer in the plan"}
    if session is None:
        return {"on_current": None, "line": "Not known yet"}
    unheard = list(session.get("not_heard") or [])
    if unheard:
        by_id = {v["id"]: v for v in plan_data.get("versions") or []}
        sentence = next((by_id[v]["sentence"] for v in unheard if v in by_id and by_id[v].get("sentence")), None)
        if sentence:
            return {"on_current": False, "line": f"Still on the old plan: it has not heard “{sentence}”"}
        return {"on_current": False, "line": "Still on the old plan: it has not heard the current version"}
    return {"on_current": True, "line": "On the current plan"}


def can_merge(state: str, ended: bool, branch, merged: bool, merging: bool, test) -> tuple[bool, str | None]:
    """(can_merge, why not in plain words)."""
    if merging:
        return False, "Merging now"
    if merged:
        return False, "Merged"
    if state == "running":
        return False, "It is still working"
    if not ended:
        return False, "It has not been wrapped up yet"
    if not branch:
        return False, "It has no branch"
    if not (test or "").strip():
        return False, "This run has no test command, so nothing merges"
    return True, None


# ---- what is kept for 5 seconds -----------------------------------------------------------------------

class _State:
    """Per page server: the 5-second reads, the merges in flight, the runners and helpers being collected."""

    def __init__(self):
        self.lock = threading.Lock()
        self.cache: dict = {}
        self.merging: dict[tuple[str, int], str] = {}
        self.reaped: set[int] = set()

    def cached(self, key, ttl: float, make):
        now = time.monotonic()
        with self.lock:
            hit = self.cache.get(key)
        if hit is not None and now - hit[0] < ttl:
            return hit[1]
        value = make()
        with self.lock:
            self.cache[key] = (time.monotonic(), value)
        return value


def _state_of(server) -> _State:
    found = getattr(server, "agents_state", None)
    if found is None:
        found = server.agents_state = _State()
    return found


def _reap(state: _State, pid) -> None:
    """A process this server started has its exit collected when it ends, so it never stays a zombie child
    (the runner goes on supervising the helper; only the child's exit status is read here)."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0 or pid == os.getpid():
        return
    with state.lock:
        if pid in state.reaped:
            return
        state.reaped.add(pid)

    def wait():
        try:
            os.waitpid(pid, 0)
        except (ChildProcessError, OSError):
            pass

    threading.Thread(target=wait, name=f"reap-{pid}", daemon=True).start()


def _claude_cmd() -> str:
    return os.environ.get("RELATE_AGENTS_CLAUDE_CMD") or "claude"


def _codex_cmd() -> str:
    return os.environ.get("RELATE_AGENTS_CODEX_CMD") or "codex"


def _kit_of(server) -> layout.Kit:
    """The project's kit, or a WriteError with the plain reason (409)."""
    project = getattr(server.writes, "project", None)
    if project is None:
        raise WriteError(409, NO_PROJECT)
    try:
        kit = layout.find_kit(project)
    except OvernightError as e:
        raise WriteError(409, str(e)) from None
    if Path(kit.copy).resolve() != Path(server.writes.root).resolve():
        raise WriteError(409, "the project's kit belongs to another copy than the one this page server shows, "
                              "so the Agents screen leaves it alone")
    return kit


# ---- reading the runs --------------------------------------------------------------------------------------

def _started(data: dict) -> datetime | None:
    try:
        return layout.parse_utc(data.get("started_at"))
    except (ValueError, TypeError):
        return None


def _runs(kit: layout.Kit) -> list[tuple[RunPaths, dict]]:
    """Every run of the kit's home, newest first, with its run.json."""
    out = []
    for root in reversed(layout.list_runs(kit.home)):
        data = layout.read_json(root / "run.json")
        if data is not None:
            out.append((RunPaths(root), data))
    return out


def _run_running(data: dict) -> bool:
    return not data.get("stopped_at") and runner._runner_alive(data)


def _reads(state: _State, kit: layout.Kit, since: str | None) -> dict:
    """The reads through Relate, kept 5 seconds: the plan, the sessions, the Decided lines; and the token."""
    def make():
        out = {"plan": None, "plan_error": None, "sessions": [], "decided": []}
        try:
            out["plan"] = plan.read_plan(kit.copy)
        except OvernightError as e:
            out["plan_error"] = str(e)
        try:
            out["sessions"] = sessions.show(kit.copy, show_all=True).get("sessions") or []
        except sessions.SessionsError:
            pass
        try:
            read = decided.show(kit.copy, since=since)
            out["decided"] = [] if read.get("no_kinds") else read.get("decided") or []
        except decided.DecidedError:
            pass
        out["token"] = safety.stored_token()
        out["token_stored"] = bool(out["token"])
        return out
    return state.cached(("reads", str(kit.copy), since), CACHE_SECONDS, make)


def _night(state: _State, run: RunPaths):
    return state.cached(("night", run.root.name), CACHE_SECONDS, lambda: runner.Night(run))


def _helper_state(record: dict, runner_alive: bool) -> str:
    if runner._is_running(record):
        if runner_alive or procs.alive(record.get("pid")):
            return "running"
        return "ended"
    return record.get("end_reason") or "ended"


def _merge_view(merges: list[dict], record: dict, merging_since: str | None) -> dict | None:
    if merging_since:
        return {"state": "running", "merged": None, "tests_passed": None, "reason": None, "commit": None,
                "at": merging_since}
    tried = [m for m in merges if m.get("n") == record.get("n") and m.get("branch") == record.get("branch")]
    if tried:
        last = tried[-1]
        return {"state": "done", "merged": bool(last.get("merged")), "tests_passed": last.get("tests_passed"),
                "reason": last.get("reason"), "commit": last.get("commit") if last.get("merged") else None,
                "at": last.get("at")}
    done = record.get("merge")
    if isinstance(done, dict) and done.get("commit"):
        return {"state": "done", "merged": True, "tests_passed": done.get("tests_passed"), "reason": None,
                "commit": done.get("commit"), "at": done.get("at")}
    return None


def _within(at: str, record: dict) -> bool:
    """Whether a time (a Decided line's) falls in the helper's working time, with a minute after its end."""
    try:
        when = layout.parse_utc(at)
        if record.get("started_at") and when < layout.parse_utc(record["started_at"]) - timedelta(seconds=2):
            return False
        return not record.get("ended_at") or when <= layout.parse_utc(record["ended_at"]) + timedelta(seconds=60)
    except (ValueError, TypeError):
        return False


def _decided_for(items: list[dict], mine: list[dict], helpers_parts: list[dict]) -> dict[int, list[dict]]:
    """Each Decided line, by the part the summary's own matching gives it, handed to the helpers on that
    part whose working time holds the line's time: {id(record): [line]}."""
    out: dict[int, list[dict]] = {}
    for item in items:
        part = summary._match(item.get("task"), helpers_parts)
        if part is None:
            continue
        at = item.get("at") or ""
        for rec in mine:
            if (rec.get("part") or {}).get("id") != part.get("id"):
                continue
            if not _within(at, rec):
                continue
            out.setdefault(id(rec), []).append({
                "at": item.get("at"), "chose": item.get("chose") or "", "why": item.get("why") or "",
                "over": item.get("over") or "", "left_out": item.get("type") == decided.LEFT_OUT})
    return out


def _agent_entry(server_state: _State, run: RunPaths, data: dict, record: dict, ctx: dict) -> dict:
    n = int(record.get("n") or 0)
    program = record.get("program") if record.get("program") in PROGRAMS else "claude"
    part = record.get("part") or {}
    settings = data.get("settings") or {}
    state = _helper_state(record, ctx["alive"][run.root.name])
    merging = server_state.merging.get((run.root.name, n))
    merge_info = _merge_view(ctx["merges"][run.root.name], record, merging)
    merged = bool(merge_info and merge_info["merged"] and merge_info["state"] == "done")
    ended = bool(record.get("ended_at"))
    ok, why = can_merge(state, ended, record.get("branch"), merged, bool(merging), settings.get("test"))
    reads = ctx["reads"]
    session = next((s for s in reads["sessions"] if record.get("session") and s.get("session") == record["session"]), None)
    paths = run.helper(n)
    token = reads.get("token")
    waiting = [{"id": c.get("id"), "question": c.get("question"), "why_person": c.get("why_person"),
                "source": c.get("source"), "call": c.get("call")}
               for c in ctx["cards"][run.root.name] if c.get("n") == n]
    return {
        "key": f"{run.root.name}/{n}", "run": run.root.name, "n": n, "program": program,
        "program_name": PROGRAM_NAMES.get(program, program), "part": {"id": part.get("id"), "title": part.get("title")},
        "state": state, "state_text": state_text(state), "branch": record.get("branch"),
        "started_at": record.get("started_at"), "ended_at": record.get("ended_at"),
        "plan": plan_line(session, str(part.get("id") or ""), reads["plan"]),
        "output": stream_to_output(program, _tail_lines(paths.stream), [token] if token else []),
        "waiting": waiting, "decided": ctx["decided"].get(id(record), []),
        "merge": merge_info, "can_merge": ok, "merge_why_not": why}


def _plan_view(state: _State, kit: layout.Kit, reads: dict, running_run: tuple[RunPaths, dict] | None) -> dict:
    the_plan = reads["plan"]
    if the_plan is None:
        return {"version": None, "fork": False, "parts": [], "not_live": []}
    versions = the_plan.get("versions") or []
    version = ({k: versions[0].get(k) for k in ("id", "sentence", "signer", "at")} if len(versions) == 1 else None)
    tonight: dict = {}
    if running_run is not None:
        try:
            tonight = _night(state, running_run[0]).tonight(runner._records(running_run[0]))
        except (OvernightError, OSError, KeyError):
            tonight = {}
    parts = []
    for part in the_plan.get("parts") or []:
        reason = plan.why_not(the_plan, part, tonight, [part])
        listed = donewhen.load(kit.home, part["id"])
        parts.append({"id": part["id"], "title": part["title"], "note": part.get("note") or "",
                      "parent": part.get("parent"), "can_start": reason is None, "why_not": reason,
                      "done_when": ({"items": [str(i) for i in listed["items"]],
                                     "status": "accepted" if listed.get("status") == "accepted" else "draft"}
                                    if listed else None)})
    return {"version": version, "fork": bool(the_plan.get("fork")), "parts": parts,
            "not_live": [{"id": p["id"], "title": p["title"]} for p in the_plan.get("not_live") or []]}


def _run_view(data: dict, running: bool) -> dict:
    settings = data.get("settings") or {}
    return {"id": data.get("id"), "running": running, "started_at": data.get("started_at"),
            "stopped_at": data.get("stopped_at"), "stop_reason": data.get("stop_reason"),
            "ended_line": summary._stop_sentence(data) if data.get("stopped_at") else None,
            "until": settings.get("until"), "cap": settings.get("cap"),
            "cap_text": runner._cap_text(settings.get("cap") or {}), "test": settings.get("test"),
            "helpers": settings.get("helpers"), "parts": settings.get("parts") or [],
            "usage_line": data.get("usage_line"), "integration_branch": data.get("integration_branch"),
            "notes": [str(n) for n in data.get("notes") or []]}


def _codex_ok(state: _State) -> bool:
    command = _codex_cmd()
    return state.cached(("codex", command), CODEX_CACHE_SECONDS, lambda: runner._command_ok(command))


def get_agents(server) -> tuple[int, dict]:
    kit = _kit_of(server)
    state = _state_of(server)
    runs = _runs(kit)
    now = datetime.now(timezone.utc)
    recent = [(r, d) for r, d in runs if (_started(d) or now - 2 * RECENT) >= now - RECENT][:MAX_RUNS]
    since = min((d.get("started_at") for _, d in recent if d.get("started_at")), default=None)
    reads = _reads(state, kit, since)
    alive = {r.root.name: (not d.get("stopped_at")) and runner._runner_alive(d) for r, d in runs[:1] + recent}
    newest = runs[0] if runs else None
    running_run = next(((r, d) for r, d in ([newest] if newest else []) + recent if alive.get(r.root.name)), None)
    ctx = {"reads": reads, "alive": alive, "decided": {}, "merges": {}, "cards": {}}
    records_of = {}
    for r, d in recent:
        records_of[r.root.name] = runner._records(r)
        ctx["merges"][r.root.name] = layout.read_jsonl(r.merges)
        ctx["cards"][r.root.name] = cards.load(r)
    every = [rec for recs in records_of.values() for rec in recs]
    ctx["decided"] = _decided_for(reads["decided"], every, [{"part": rec.get("part") or {}} for rec in every])
    agents = []
    for r, d in recent:
        for record in sorted(records_of[r.root.name], key=lambda x: x.get("n") or 0, reverse=True):
            agents.append(_agent_entry(state, r, d, record, ctx))
    answer = {"ok": True, "project": str(kit.project), "token_stored": bool(reads.get("token_stored")),
              "codex": _codex_ok(state), "plan": _plan_view(state, kit, reads, running_run),
              "run": _run_view(newest[1], bool(alive.get(newest[0].root.name))) if newest else None,
              "agents": agents}
    if reads["plan_error"]:
        answer["plan_error"] = reads["plan_error"]
    return 200, answer


# ---- the diff ------------------------------------------------------------------------------------------------------

def _find_helper(kit: layout.Kit, run_id: str, n: str) -> tuple[RunPaths, dict, dict]:
    if not RUN_ID.fullmatch(run_id) or not COUNT.fullmatch(n):
        raise WriteError(404, "no such run or helper")
    root = layout.run_root(kit.home, run_id)
    data = layout.read_json(root / "run.json")
    record = layout.read_json(RunPaths(root).helper(int(n)).record) if data is not None else None
    if data is None or record is None or record.get("n") != int(n):
        raise WriteError(404, "no such run or helper")
    return RunPaths(root), data, record


def _git(kit: layout.Kit, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(safety.git_args("-C", str(kit.project), *args), capture_output=True, text=True,
                          env=safety.git_env(), timeout=60)


def _diff(server, run_id: str, n: str) -> tuple[int, dict]:
    kit = _kit_of(server)
    run, data, record = _find_helper(kit, run_id, n)
    branch, integration = record.get("branch"), data.get("integration_branch")
    if not branch or not integration:
        raise WriteError(404, "this helper has no branch")
    merged = _merge_view(layout.read_jsonl(run.merges), record, None)
    commit = merged["commit"] if merged and merged["merged"] else None
    # a branch that is merged is inside the run's branch, so its own changes are what the merge brought in
    span = [f"{commit}^1", commit] if commit else [f"{integration}...{branch}"]
    stat = _git(kit, "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--numstat", *span, "--")
    if stat.returncode != 0:
        raise WriteError(409, "git could not read this branch: " + (_first_line(stat.stderr) or "no reason given"))
    files = []
    for line in stat.stdout.splitlines():
        added, _, rest = line.partition("\t")
        removed, _, path = rest.partition("\t")
        files.append({"path": path, "added": int(added) if added.isdigit() else 0,
                      "removed": int(removed) if removed.isdigit() else 0})
    done = _git(kit, "diff", "--no-color", "--no-ext-diff", "--no-textconv", *span, "--")
    text = done.stdout if done.returncode == 0 else ""
    cut = len(text.encode("utf-8")) > DIFF_MAX
    if cut:
        text = text.encode("utf-8")[:DIFF_MAX].decode("utf-8", errors="ignore")
    part = record.get("part") or {}
    note = ""
    reads = _reads(_state_of(server), kit, None)
    for p in (reads["plan"] or {}).get("parts") or []:
        if p["id"] == part.get("id"):
            note = p.get("note") or ""
    items = (data.get("settings") or {}).get("done_when", {}).get(part.get("id"))
    return 200, {"ok": True, "key": f"{run.root.name}/{int(n)}", "branch": branch, "against": integration,
                 "part": {"id": part.get("id"), "title": part.get("title"), "note": note,
                          "done_when": [str(i) for i in items] if items else None},
                 "files": files, "diff": text, "cut": cut}


# ---- starting ----------------------------------------------------------------------------------------------------------

def _need(body: dict, name: str, kind, what: str):
    value = body.get(name)
    if not isinstance(value, kind) or (isinstance(value, str) and not value.strip()):
        raise WriteError(400, f"{name} is needed: {what}")
    return value


def _running(kit: layout.Kit) -> tuple[RunPaths, dict] | None:
    return next(((r, d) for r, d in _runs(kit) if _run_running(d)), None)


def _start(server, body: dict) -> tuple[int, dict]:
    kit = _kit_of(server)
    state = _state_of(server)
    part_id = _need(body, "part", str, "the id of the part")
    program = _need(body, "program", str, "claude or codex")
    if program not in PROGRAMS:
        raise WriteError(400, "program is claude or codex")
    found = _running(kit)
    if found is None:
        return 409, {"ok": False, "needs_settings": True,
                     "reason": "No run is going: give the stop time and the cap first."}
    run, _ = found
    try:
        record = runner.start_one(kit, run, part_id, program)
    except OvernightError as e:
        return 409, {"ok": False, "reason": str(e)}
    _reap(state, record.get("pid"))
    with state.lock:
        state.cache.clear()
    code, answer = get_agents(server)
    entry = next((a for a in answer["agents"] if a["key"] == f"{run.root.name}/{record['n']}"), None)
    return 200, {"ok": True, "agent": entry}


def _overnight(server, body: dict) -> tuple[int, dict]:
    kit = _kit_of(server)
    state = _state_of(server)
    parts = body.get("parts")
    if not isinstance(parts, list) or not parts or not all(isinstance(p, str) and p.strip() for p in parts):
        raise WriteError(400, "parts is needed: the ids of the parts to work on")
    until = _need(body, "until", str, "the stop time, such as 08:00")
    cap = body.get("cap")
    if isinstance(cap, bool) or not isinstance(cap, (str, int, float)) or not str(cap).strip():
        raise WriteError(400, "cap is needed: helper-hours such as 6, or a percent such as 80%")
    test = body.get("test")
    if test is not None and not isinstance(test, str):
        raise WriteError(400, "test must be text or null")
    want_codex = body.get("codex", False)
    if not isinstance(want_codex, bool):
        raise WriteError(400, "codex must be true or false")
    helpers = body.get("helpers")
    if helpers is None:
        helpers = DEFAULT_HELPERS
    if isinstance(helpers, bool) or not isinstance(helpers, int) or not 1 <= helpers <= 4:
        raise WriteError(400, "helpers is a number from 1 to 4")
    if _running(kit) is not None:
        return 409, {"ok": False, "reason": "A run is already going: stop it or wait for it to end first."}
    before = {r.root.name for r, _ in _runs(kit)}
    args = Namespace(project=str(kit.project), home=None, idea=None, parts=[p.strip() for p in parts],
                     until=until.strip(), cap=str(cap).strip(), test=(test or "").strip() or None,
                     test_timeout=DEFAULT_TEST_TIMEOUT, codex=want_codex, codex_cmd=_codex_cmd(),
                     claude=_claude_cmd(), helpers=helpers, model=None, modal=False, foreground=False)
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            runner.cmd_start(args)
    except OvernightError as e:
        return 400, {"ok": False, "reason": str(e)}
    made = [(r, d) for r, d in _runs(kit) if r.root.name not in before]
    if not made:
        return 500, {"ok": False, "reason": "the run was started but its folder was not found"}
    run, data = made[0]
    _reap(state, data.get("runner_pid"))
    with state.lock:
        state.cache.clear()
    return 200, {"ok": True, "run": run.root.name, "lines": [line for line in out.getvalue().splitlines() if line.strip()]}


# ---- merging -------------------------------------------------------------------------------------------------------------

def _merge_job(state: _State, kit: layout.Kit, run: RunPaths, data: dict, n: int) -> None:
    """The merge, in a thread: try_merge into the run's integration worktree (a temporary one when the run's
    own is gone), then the result in merges.jsonl and the helper's record, as `Night.end_helper` writes it."""
    key = (run.root.name, n)
    tree = Path(data["integration_worktree"])
    temporary = False
    try:
        record = layout.read_json(run.helper(n).record) or {}
        settings = data.get("settings") or {}
        part = record.get("part") or {}
        try:
            if not tree.is_dir():
                tree = workspace.add_integration_worktree(kit, run, data["integration_branch"])
                temporary = True
            result = merge.try_merge(tree, record["branch"], settings.get("test"),
                                     settings.get("test_timeout_min", DEFAULT_TEST_TIMEOUT), run.helper(n).root / "tests.txt")
        except Exception as e:  # the click's merge never leaves the screen waiting for ever
            result = {"merged": False, "commit": None, "tests_passed": None,
                      "reason": "the merge could not be tried: " + (_first_line(str(e)) or type(e).__name__)}
        at = layout.utc_now()
        layout.append_jsonl(run.merges, {"n": n, "branch": record.get("branch"), "merged": result["merged"],
                                         "commit": result["commit"], "tests_passed": result["tests_passed"],
                                         "reason": result["reason"], "at": at})
        if result.get("card_question"):
            cards.save(run, [cards._card(part, n, result["card_question"], result.get("reason") or "",
                                         result.get("card_why") or cards.NOT_ALLOWED, "refused-call", None)])
        record = layout.read_json(run.helper(n).record) or record
        if result["merged"]:
            record["merge"] = {"commit": result["commit"], "at": at, "tests_passed": result["tests_passed"]}
            layout.write_json(run.helper(n).record, record)
        layout.log(run, f"helper {n:02d}: " + ("merged" if result["merged"] else "not merged")
                   + f" (a click on the Agents screen): {result['reason']}")
        worktree = Path(record.get("worktree") or "")
        if result["merged"] and worktree.is_dir():
            layout.log(run, workspace.remove_worktree(kit, worktree)[1])
    finally:
        if temporary:
            try:
                layout.log(run, workspace.remove_worktree(kit, tree)[1])
            except Exception as e:
                layout.log(run, f"the temporary working folder {tree.name} could not be removed: {e}")
        with state.lock:
            state.merging.pop(key, None)
            state.cache.clear()


def _merge(server, run_id: str, n: str) -> tuple[int, dict]:
    kit = _kit_of(server)
    state = _state_of(server)
    run, data, record = _find_helper(kit, run_id, n)
    count = int(n)
    key = (run.root.name, count)
    with state.lock:
        merging = key in state.merging
    runs_alive = (not data.get("stopped_at")) and runner._runner_alive(data)
    shown = _helper_state(record, runs_alive)
    done = _merge_view(layout.read_jsonl(run.merges), record, state.merging.get(key))
    ok, why = can_merge(shown, bool(record.get("ended_at")), record.get("branch"),
                        bool(done and done["state"] == "done" and done["merged"]), merging,
                        (data.get("settings") or {}).get("test"))
    if not ok:
        return 409, {"ok": False, "reason": why}
    with state.lock:
        if key in state.merging:
            return 409, {"ok": False, "reason": "Merging now"}
        state.merging[key] = layout.utc_now()
    try:
        threading.Thread(target=_merge_job, args=(state, kit, run, data, count), name=f"merge-{run_id}-{count}",
                         daemon=True).start()
    except BaseException:
        with state.lock:
            state.merging.pop(key, None)
        raise
    return 202, {"ok": True, "merging": True}


# ---- the hand-off from the page server ---------------------------------------------------------------------------------

def is_write(path: str) -> bool:
    """Whether `path` (a POST address) is one of the Agents write routes."""
    parts = path.rstrip("/").split("/")
    if parts[:3] != ["", "api", "agents"]:
        return False
    if len(parts) == 4:
        return parts[3] in ("start", "overnight")
    return len(parts) == 6 and parts[5] == "merge" and bool(RUN_ID.fullmatch(parts[3])) and bool(COUNT.fullmatch(parts[4]))


def get(server, path: str) -> tuple[int, dict]:
    """GET /api/agents and /api/agents/<run>/<n>/diff."""
    if getattr(server.writes, "project", None) is None:
        return 409, {"ok": False, "reason": NO_PROJECT}
    parts = path.rstrip("/").split("/")
    if parts == ["", "api", "agents"]:
        return get_agents(server)
    if len(parts) == 6 and parts[:3] == ["", "api", "agents"] and parts[5] == "diff":
        return _diff(server, parts[3], parts[4])
    return 404, {"ok": False, "reason": "not found"}


def post(server, path: str, body: dict) -> tuple[int, dict]:
    """POST /api/agents/start, /api/agents/overnight and /api/agents/<run>/<n>/merge."""
    if getattr(server.writes, "project", None) is None:
        return 409, {"ok": False, "reason": NO_PROJECT}
    parts = path.rstrip("/").split("/")
    if parts[3:] == ["start"]:
        return _start(server, body)
    if parts[3:] == ["overnight"]:
        return _overnight(server, body)
    if len(parts) == 6 and parts[5] == "merge":
        return _merge(server, parts[3], parts[4])
    return 404, {"ok": False, "reason": "not found"}
