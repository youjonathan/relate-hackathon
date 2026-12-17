"""The Agents screen's routes on the page server (docs/agents-screen.md, the All-Nighter engine behind them).

Every route needs the page server's `--project`; without one each answers 409. The kit is the project's
(`layout.find_kit`) and its copy must be the page server's own copy. The helper programs come from the
server's own settings (`claude` and `codex`), never from a request. Two test-only variables,
`RELATE_AGENTS_CLAUDE_CMD` and `RELATE_AGENTS_CODEX_CMD`, replace those commands for the runs that
`POST /api/agents/overnight` starts; a click inside a running run (a start, a merge) uses that run's own
saved commands.

    GET  /api/agents                      the plan's parts (with what each needs), the newest run, and the helpers of the
                                          runs of the last 24 hours; `plan_error` when the plan cannot be read; each part's `working` names the
                                          running agents on it when two or more are
    POST /api/agents/weekly               {}: 202 {"id", "status": "reading"}: one tiny Claude call on a thread of its
                                          own, asked when the form opens (the page's own Origin, like every write)
    GET  /api/agents/weekly/<id>          {"status": "reading" | "done", "weekly_reading": bool} (404 for an unknown id)
    GET  /api/agents/<run>/<n>/diff       what a helper's branch changed, beside the plan part (read-only git)
    POST /api/agents/start                {"part", "program"}: one helper in the run that is going; 200 `started` true,
                                          or 200 `started` false with `needs_settings` when no run is going; 409 refusals
    POST /api/agents/overnight            {"parts", "until", "cap", "test", "codex", "helpers", "program"}:
                                          `all-nighter start`, detached; `"program": "codex"` is Codex only; `"parts": []`
                                          with the switch `runner_next` on starts a run that takes the plan's next parts itself
    POST /api/agents/<run>/<n>/merge      {}: 202, then the merge runs in a process of its own

The page server is single-threaded, so nothing long runs in a request but the two starts (a worktree, a
claim, a detached runner). A click's merge, whose tests can take minutes, runs in a separate process in its
own session (`python -P -m gatekeeper.agentroutes merge <run folder> <n>`), so stopping the page server
never leaves half a merge. It holds `merge.merge_lock` for the whole of its work (the temporary worktree
included), writes `helpers/<nn>/click-merge.json` (`{"state": "running"|"done", ...}`), and its result goes to
`merges.jsonl` and the helper's `record.json` as the runner writes it. Reads through Relate (the plan, the
sessions, the Decided lines) are kept for 5 seconds; files are read each time.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
from argparse import Namespace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import decided, hooks, oscompat, reviewdata, sessions, switches
from .appwrites import WriteError
from .overnight import (cards, checks, choose, claude, donewhen, layout, merge, plan, procs, prompt, runner, safety, summary,
                        workspace)
from .overnight.layout import OvernightError, RunPaths

NO_PROJECT = "the page server was started without --project, so the Agents screen has no project"
CACHE_SECONDS = 5.0
CODEX_CACHE_SECONDS = 30.0
GIT_TIMEOUT_SECONDS = 60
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
CLICK_FILE = "click-merge.json"
STILL_WORKING = "It is still working"  # stand-in words (picks page)
RUNNER_MERGES = "The run merges it itself when its tests pass"
ALREADY_MERGED = "It is already merged"
# the start lines the app leaves out: the screen itself shows the folder and how the run stands
APP_HIDES = ("The run's folder:", "See how it stands:", "Stop it:", "Read the morning summary:")
NO_RUN = "No run is going: give the stop time and the cap first."
KIT_ADVICE = "Start the kit in the project's folder (its start program), then come back."
_KIT_CUT = re.compile(r"(?::| ?,) (?:in that folder|which the kit's own start)|\. If you meant another project")


# ---- the stream, as plain lines ----------------------------------------------------------------

def screen_words(text) -> str:
    """An engine line or error in the words the screen uses: the kit errors drop the terminal advice (a folder to change into, a program to run)
    and say to start the kit in the project's folder."""
    text = str(text).replace("; give an hours cap such as --cap 6", ". Choose helper-hours.")
    if "--project DIR" in text or "not this program's start" in text:
        found = _KIT_CUT.search(text)
        head = text[:found.start()] if found else text
        return head.rstrip(" .,:") + ". " + KIT_ADVICE
    return text


ADVICE_CUT = re.compile(r"[;,.]? give (?:--until and --cap|an hours cap such as --cap 6|helper-hours such as 6)\.?$")
TELL_TALK = 'Tell All-Nighter in Talk what to use instead, for example "stop at 6".'  # stand-in words (picks page)


PARTS_CUT = re.compile(r"\. The parts you can pick are listed by .*$")
PICK_SHOWN = "Pick a part the screen shows."  # stand-in words (picks page)


def decided_words(text) -> str:
    """A refusal reached by a start whose settings All-Nighter decides, in the words the screen uses: the terminal advice
    (give --until and --cap, give helper-hours) is cut, and the line ends by saying to tell All-Nighter in Talk."""
    text = _one_line(text)
    listed = PARTS_CUT.search(text)
    if listed:   # a part that is not in the plan: the terminal's list command is no use on the screen
        return text[:listed.start()].rstrip(" .;,") + ". " + PICK_SHOWN
    found = ADVICE_CUT.search(text)
    if not found:
        return screen_words(text)
    return text[:found.start()].rstrip(" .;,") + ". " + TELL_TALK


def _one_line(text) -> str:
    return " ".join(str(text if text is not None else "").split())


def _cut(text, limit: int = TEXT_MAX) -> str:
    text = _one_line(text)
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _test_slot(kit, settings):
    """With the run's `laptop_slots` setting on, the click's merge takes one of this laptop's full-test-run slots for its
    test command (one blocking wait while all are taken, no longer than the test time limit); otherwise None."""
    if not settings.get("laptop_slots"):
        return None
    from .overnight import slots
    limit = 60 * float(settings.get("test_timeout_min", DEFAULT_TEST_TIMEOUT))
    return lambda: slots.take(kit.home, "test", timeout=limit)   # no longer than the test command may take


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


def _relative(text: str, worktree) -> str:
    """`text` with the helper's own worktree folder taken off the front of the paths inside it
    ("<worktree>/tests/a.py" becomes "tests/a.py"); paths outside the worktree stay as they are. A path
    that would then start with `~`, `-`, `$`, `+` or `=`, or none of the characters a path starts with (a comma or a colon
    after the folder), keeps `./` in front, so it never reads like the home folder or a flag."""
    if not worktree:
        return text
    roots = {str(worktree).rstrip("/")}
    with contextlib.suppress(OSError):
        roots.add(str(Path(worktree).resolve()))
    for root in sorted((r for r in roots if r), key=len, reverse=True):
        text = re.sub(r"(?<![\w./-])" + re.escape(root) + r"/(?=[\w.@%])", "", text)
        text = re.sub(r"(?<![\w./-])" + re.escape(root) + r"/(?![\w.@%])", "./", text)
        text = re.sub(r"(?<![\w./-])" + re.escape(root) + r"(?![\w./-])", ".", text)
    return text


def stream_to_output(program: str, lines, secrets=(), worktree=None) -> list[dict]:
    """A helper's stream lines, as [(time, raw line)], turned into plain `{"at","kind","text"}` entries
    (kind "text", "tool", "result" or "error"; each text at most 300 characters on one line). Claude's
    stream-json and Codex's JSON events are read; a line that is not JSON is shown as text. Any of `secrets`
    found in a line is replaced first (`_pairs`). Text is data: nothing is removed from it but whitespace,
    so the screen must show it as text. A path inside `worktree` (the helper's own folder) is shown relative to
    it, and a final "result" line that repeats the last "text" line is left out."""
    out: list[dict] = []
    last_text = None
    for at, raw in lines:
        raw = str(raw).strip()
        for secret, label in _pairs(secrets):
            raw = raw.replace(secret, label)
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
        for kind, text in found:
            text = _cut(_relative(_one_line(text), worktree))
            if not text:
                continue
            if kind == "result" and text == last_text:
                continue
            if kind == "text":
                last_text = text
            out.append({"at": at or None, "kind": kind, "text": text})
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


def can_merge(state: str, ended: bool, branch, merged: bool, merging: bool, test,
              runner_merges: bool = False) -> tuple[bool, str | None]:
    """(can_merge, why not in plain words). `runner_merges`: the run's runner is alive, the helper finished,
    the run has a test command and no merge line exists for it yet, so the run is about to merge it itself."""
    if merging:
        return False, "Merging now"
    if merged:
        return False, "Merged"
    if state == "running":
        return False, STILL_WORKING
    if not ended:
        return False, "It has not been wrapped up yet"
    if not branch:
        return False, "It has no branch"
    if not (test or "").strip():
        return False, "This run has no test command, so nothing merges"
    if runner_merges:
        return False, RUNNER_MERGES
    return True, None


# ---- what is kept for 5 seconds -----------------------------------------------------------------------

class _State:
    """Per page server: the 5-second reads, and the processes this server started that are being collected."""

    def __init__(self):
        self.lock = threading.Lock()
        self.cache: dict = {}
        self.reaped: set[int] = set()
        self.weekly: dict = {}  # weekly-reading probes of this server process, by id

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
        raise WriteError(409, screen_words(e)) from None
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


def _runner_alive_cached(state: _State, run: RunPaths, data: dict) -> bool:
    """Whether the run's runner lives, read through `ps` at most every 5 seconds for each run; a run that
    has its `stopped_at` is never asked."""
    if data.get("stopped_at"):
        return False
    return state.cached(("alive", run.root.name, data.get("runner_pid")), CACHE_SECONDS,
                        lambda: bool(runner._runner_alive(data)))


def _plan_read(state: _State, kit: layout.Kit) -> tuple[dict | None, str | None]:
    """The plan and, when it cannot be read, one plain line saying so."""
    def make():
        try:
            return plan.read_plan(kit.copy), None
        except Exception as e:  # whatever the read broke on, the screen still gets its answer
            return None, _cut(e, 200) or "the plan could not be read"
    return state.cached(("plan", str(kit.copy)), CACHE_SECONDS, make)


def _token_of(state: _State) -> str | None:
    return state.cached(("token",), CACHE_SECONDS, safety.stored_token)


def _hidden_of(state: _State, kit: layout.Kit) -> list:
    """What the screen never shows: the stored Claude token and the text of each private key the kit stores
    (`safety.key_texts`), as `_pairs` takes them. Read once every 5 seconds."""
    keys = state.cached(("keys", str(kit.copy)), CACHE_SECONDS, lambda: safety.key_texts(kit.copy))
    token = _token_of(state)
    return ([token] if token else []) + [(key, "[key]") for key in keys]


def _pairs(secrets) -> list[tuple[str, str]]:
    """`secrets` (one text, or a list of texts and `(text, marker)` pairs; a bare text is the token, marked
    "[token]") as `(text, marker)` pairs, the longest text first so a short piece never leaves the rest of a
    longer one showing."""
    if not secrets:
        return []
    items = [secrets] if isinstance(secrets, (str, tuple)) else list(secrets)
    pairs = [(i, "[token]") if isinstance(i, str) else tuple(i) for i in items]
    return sorted(((t, m) for t, m in pairs if t), key=lambda p: -len(p[0]))


def _hide(text: str, token) -> str:
    """`text` with the stored Claude token and the kit's private keys (`_hidden_of`; or just a token text) replaced
    by "[token]" and "[key]"."""
    if not text:
        return text
    for secret, label in _pairs(token):
        text = text.replace(secret, label)
    return text


def _hide_all(value, token):
    """`value` (text, or lists and dicts of it) with the stored token and keys replaced everywhere in its text."""
    if not token:
        return value
    if isinstance(value, str):
        return _hide(value, token)
    if isinstance(value, list):
        return [_hide_all(v, token) for v in value]
    if isinstance(value, dict):
        return {k: _hide_all(v, token) for k, v in value.items()}
    return value


def _sessions_read(state: _State, kit: layout.Kit) -> list[dict]:
    """The session list through Relate, kept 5 seconds under one key: the list read and the diff's session row share it."""
    def make():
        try:
            return sessions.show(kit.copy, show_all=True).get("sessions") or []
        except sessions.SessionsError:
            return []
    return state.cached(("sessions", str(kit.copy)), CACHE_SECONDS, make)


def _reads(state: _State, kit: layout.Kit, since: str | None) -> dict:
    """The reads through Relate, kept 5 seconds: the plan, the sessions, the Decided lines; and the token."""
    def make():
        out = {"sessions": [], "decided": [], "copy_name": None}
        out["sessions"] = _sessions_read(state, kit)
        try:
            read = decided.show(kit.copy, since=since)
            out["copy_name"] = read.get("copy")
            out["decided"] = [] if read.get("no_kinds") else read.get("decided") or []
        except decided.DecidedError:
            pass
        return out
    out = dict(state.cached(("reads", str(kit.copy), since), CACHE_SECONDS, make))
    out["plan"], out["plan_error"] = _plan_read(state, kit)
    out["token"] = _token_of(state)
    out["token_stored"] = bool(out["token"])
    out["hidden"] = _hidden_of(state, kit)
    return out


def _night(state: _State, run: RunPaths):
    return state.cached(("night", run.root.name), CACHE_SECONDS, lambda: runner.Night(run))


def _helper_state(record: dict, runner_alive: bool) -> str:
    if runner._is_running(record):
        if runner_alive or procs.alive(record.get("pid")):
            return "running"
        return "ended"
    return record.get("end_reason") or "ended"


def _tried(merges: list[dict], record: dict) -> list[dict]:
    """The merges.jsonl lines for this helper, oldest first."""
    return [m for m in merges if m.get("n") == record.get("n") and m.get("branch") == record.get("branch")]


def _run_tried(merges: list[dict], record: dict) -> bool:
    """Whether the run has tried its own merge of the helper's latest end. A helper that was sent back (its record
    has `resumed_at`) was merged once before it was sent back, so only a line at or after `resumed_at` counts,
    and there must be a second line (the first line and `resumed_at` can fall in the same second). A line whose
    time cannot be read does not count."""
    tried = _tried(merges, record)
    if not record.get("resumed_at"):
        return bool(tried)
    try:
        since = layout.parse_utc(record["resumed_at"])
    except (ValueError, TypeError):
        return False
    if len(tried) < 2:
        return False
    for m in tried[1:]:
        try:  # each line is read on its own: one bad time does not hide a later good line
            if layout.parse_utc(m.get("at")) >= since:
                return True
        except (ValueError, TypeError):
            continue
    return False


STOPPED_MERGE = "The merge stopped before it finished; press Merge to try again."


def _worker_alive(pid, run_root: Path, n: int) -> bool:
    """Whether `pid` is this click's merge worker: alive, and its command line names `gatekeeper.agentroutes merge`
    with this run folder and helper number (a reused process id is not the worker)."""
    if not procs.alive(pid):
        return False
    line = procs.command_of(pid)
    words = line.split()
    return ("gatekeeper.agentroutes" in words and "merge" in words and str(run_root) in line
            and words[-1:] == [str(n)])


def _click_of(run: RunPaths, n: int) -> dict | None:
    """The click's file; a file that says "running" while its worker is gone reads as "stopped"."""
    click = layout.read_json(run.helper(n).root / CLICK_FILE)
    if not click or click.get("state") != "running":
        return click
    if click.get("pid") is None:  # written by the page server just before the process started
        try:
            fresh = datetime.now(timezone.utc) - layout.parse_utc(click.get("started_at")) < timedelta(seconds=30)
        except (ValueError, TypeError):
            fresh = False
    else:
        fresh = _worker_alive(click["pid"], run.root, n)
    return click if fresh else dict(click, state="stopped")


def _click_running(click: dict | None) -> bool:
    """Whether a click's merge process is at work (`_click_of` has already checked the process)."""
    return bool(click and click.get("state") == "running")


def _merge_view(merges: list[dict], record: dict, click: dict | None) -> dict | None:
    """What the screen shows of a helper's merge. Merged is sticky: a merged line of any age, or a commit
    in the record, wins over a later line that says it was not merged."""
    if _click_running(click):
        return {"state": "running", "merged": None, "tests_passed": None, "reason": None, "commit": None,
                "at": click.get("started_at") or click.get("at")}
    tried = _tried(merges, record)
    won = next((m for m in tried if m.get("merged")), None)
    if won is not None:
        return {"state": "done", "merged": True, "tests_passed": won.get("tests_passed"), "reason": won.get("reason"),
                "commit": won.get("commit"), "at": won.get("at")}
    done = record.get("merge")
    if isinstance(done, dict) and done.get("commit"):
        return {"state": "done", "merged": True, "tests_passed": done.get("tests_passed"), "reason": None,
                "commit": done.get("commit"), "at": done.get("at")}
    if click and click.get("state") == "done" and click.get("merged"):
        return {"state": "done", "merged": True, "tests_passed": click.get("tests_passed"),
                "reason": click.get("reason"), "commit": click.get("commit"), "at": click.get("at")}
    if click and click.get("state") == "stopped":
        return {"state": "done", "merged": False, "tests_passed": None, "reason": STOPPED_MERGE, "commit": None,
                "at": click.get("started_at")}
    if tried:
        last = tried[-1]
        return {"state": "done", "merged": False, "tests_passed": last.get("tests_passed"),
                "reason": last.get("reason"), "commit": None, "at": last.get("at")}
    return None


def _merge_state(data: dict, record: dict, merges: list[dict], click: dict | None,
                 run_alive: bool) -> tuple[str, dict | None, bool, str | None]:
    """(the helper's state, its merge view, can_merge, why not): the one rule the list and the click share."""
    settings = data.get("settings") or {}
    state = _helper_state(record, run_alive)
    info = _merge_view(merges, record, click)
    merging = bool(info and info["state"] == "running")
    merged = bool(info and info["state"] == "done" and info["merged"])
    runs_it = bool(run_alive and state == "finished" and (settings.get("test") or "").strip() and not _run_tried(merges, record))
    ok, why = can_merge(state, bool(record.get("ended_at")), record.get("branch"), merged, merging,
                        settings.get("test"), runs_it)
    return state, info, ok, why


def _decided_for(items: list[dict], mine: list[dict], copy_name: str | None) -> dict[int, list[dict]]:
    """Each Decided line, by the Agent item id of the session that wrote it, handed to the helper whose own
    session (or Codex thread) that is: {id(record): [line]}. A person's or a teammate's session on the same
    part has another Agent id, so its lines never show as the helper's."""
    if not copy_name:
        return {}
    owner = {hooks.agent_item_id(copy_name, str(rec["session"])): rec for rec in mine if rec.get("session")}
    out: dict[int, list[dict]] = {}
    for item in items:
        rec = owner.get((item.get("helper") or {}).get("agent"))
        if rec is None:
            continue
        out.setdefault(id(rec), []).append({
            "at": item.get("at"), "chose": item.get("chose") or "", "why": item.get("why") or "",
            "over": item.get("over") or "", "left_out": item.get("type") == decided.LEFT_OUT})
    return out


def _agent_entry(run: RunPaths, data: dict, record: dict, ctx: dict) -> dict:
    n = int(record.get("n") or 0)
    program = record.get("program") if record.get("program") in PROGRAMS else "claude"
    part = record.get("part") or {}
    state, merge_info, ok, why = _merge_state(data, record, ctx["merges"][run.root.name], _click_of(run, n),
                                              ctx["alive"][run.root.name])
    reads = ctx["reads"]
    session = next((s for s in reads["sessions"] if record.get("session") and s.get("session") == record["session"]), None)
    paths = run.helper(n)
    token = reads.get("hidden")
    waiting = [{"id": c.get("id"), "question": c.get("question"), "why_person": c.get("why_person"),
                "source": c.get("source"), "call": c.get("call")}
               for c in ctx["cards"][run.root.name] if c.get("n") == n]
    entry = {
        "key": f"{run.root.name}/{n}", "run": run.root.name, "n": n, "program": program,
        "program_name": PROGRAM_NAMES.get(program, program), "part": {"id": part.get("id"), "title": part.get("title")},
        "state": state, "state_text": state_text(state), "branch": record.get("branch"),
        "started_at": record.get("started_at"), "ended_at": record.get("ended_at"),
        "plan": plan_line(session, str(part.get("id") or ""), reads["plan"]),
        "output": stream_to_output(program, _tail_lines(paths.stream), token or [], record.get("worktree")),
        "waiting": waiting, "decided": ctx["decided"].get(id(record), []),
        "merge": merge_info, "can_merge": ok, "merge_why_not": why}
    if ctx.get("named"):   # the switch `orchestrator_decides`: the name the Agents screen gives this helper, when its session is known
        entry["name"] = (session or {}).get("name")
    if (seen := checks.route_view(record)) is not None:
        entry["checks"] = seen
    return _hide_all(entry, token)


def working_by_part(session_list: list[dict], stale=()) -> dict[str, list[dict]]:
    """{part id: [{"name", "program", "laptop"}]} for the parts two or more agents are working on now: the sessions
    with no Ended record whose current (latest) task serves the part, leaving out this kit's helpers whose process
    groups are gone (`stale`: their session ids). Read from the same links the Graph and Agents screens read."""
    by_part: dict[str, list[dict]] = {}
    for s in session_list:
        if s.get("ended") or s.get("session") in stale:
            continue
        for served in ((s.get("task") or {}).get("serves") or []):
            row = {"name": s.get("name"), "program": s.get("program"), "laptop": s.get("laptop")}
            mine = by_part.setdefault(served["id"], [])
            if row not in mine:
                mine.append(row)
    return {pid: sorted(rows, key=lambda r: (str(r["name"]), str(r["laptop"]))) for pid, rows in by_part.items()
            if len(rows) >= 2}


def working_why(rows: list[dict]) -> str | None:
    """The one line that says why a part is held by two or more (`holders.why_two`): the cases the claim check cannot
    stop (switch `no_double_take`)."""
    from . import holders
    return holders.why_two(rows)


def _plan_view(state: _State, kit: layout.Kit, reads: dict, running_run: tuple[RunPaths, dict] | None) -> dict:
    the_plan = reads["plan"]
    if the_plan is None:
        return {"version": None, "fork": False, "parts": [], "not_live": []}
    versions = [{k: v.get(k) for k in ("id", "sentence", "signer", "at")} for v in the_plan.get("versions") or []]
    not_live = [{"id": p["id"], "title": p["title"]} for p in the_plan.get("not_live") or []]
    if the_plan.get("fork"):
        return {"version": None, "fork": True, "versions": versions, "parts": [], "not_live": not_live}
    tonight: dict = {}
    if running_run is not None:
        try:
            tonight = dict(_night(state, running_run[0]).tonight(runner._records(running_run[0])))
        except (OvernightError, OSError, KeyError):
            tonight = {}
    tonight.pop("picked", None)
    # every helper of this kit whose record is not running or whose process group is gone, the running run's
    # own included (one `ps` read); the "taken" check leaves out the running run's, which `tonight["sessions"]` holds
    dead = set(state.cached(("dead", str(kit.home)), CACHE_SECONDS, lambda: runner.stale_sessions(kit.home)))
    tonight["stale_sessions"] = dead - set(tonight.get("sessions") or ())
    every = the_plan.get("parts") or []
    working = working_by_part(reads["sessions"], dead)
    why_on = switches.is_on("no_double_take", kit.copy)
    titles = {p["id"]: p["title"] for p in every}
    parts = []
    for part in every:
        # every live part counts as pickable, so a part that waits for another live part can start: the
        # engine itself refuses or skips it by its own rules when the start or the run comes
        reason = plan.why_not(the_plan, part, tonight, every)
        if reason is not None and reason.startswith("waits for "):
            reason = None
        listed = donewhen.load(kit.home, part["id"])
        parts.append({"id": part["id"], "title": part["title"], "note": part.get("note") or "",
                      "parent": part.get("parent"), "can_start": reason is None, "why_not": reason,
                      "working": working.get(part["id"], []),
                      **({"working_why": working_why(working.get(part["id"], []))} if why_on else {}),
                      "needs": [{"id": n, "title": titles[n]} for n in part.get("needs") or [] if n in titles],
                      "done_when": ({"items": [str(i) for i in listed["items"]],
                                     "status": "accepted" if listed.get("status") == "accepted" else "draft"}
                                    if listed else None)})
    return {"version": versions[0] if len(versions) == 1 else None, "fork": False, "parts": parts,
            "not_live": not_live}


def _run_view(data: dict, running: bool, token=None) -> dict:
    settings = data.get("settings") or {}
    return _hide_all({"id": data.get("id"), "running": running, "started_at": data.get("started_at"),
            "stopped_at": data.get("stopped_at"), "stop_reason": data.get("stop_reason"),
            "ended_line": summary._stop_sentence(data) if data.get("stopped_at") else None,
            "until": settings.get("until"), "cap": settings.get("cap"),
            "cap_text": runner._cap_text(settings.get("cap") or {}), "test": settings.get("test"),
            "helpers": settings.get("helpers"), "parts": settings.get("parts") or [],
            "usage_line": data.get("usage_line"), "integration_branch": data.get("integration_branch"),
            "notes": [str(n) for n in data.get("notes") or []]}, token)


def _choice_view(data: dict, token=None) -> dict | None:
    """What All-Nighter chose for a run (switch `orchestrator_decides`): its line and the reasons, from run.json."""
    settings = data.get("settings") or {}
    choice = settings.get("choice")
    if not settings.get("decided") or not isinstance(choice, dict):
        return None
    return _hide_all({"line": str(choice.get("line") or ""), "why": dict(choice.get("why") or {})}, token)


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
    alive = {r.root.name: _runner_alive_cached(state, r, d) for r, d in runs[:1] + recent}
    newest = runs[0] if runs else None
    running_run = next(((r, d) for r, d in ([newest] if newest else []) + recent if alive.get(r.root.name)), None)
    ctx = {"reads": reads, "alive": alive, "decided": {}, "merges": {}, "cards": {}, "named": choose.is_on(kit.copy)}
    records_of = {}
    for r, d in recent:
        records_of[r.root.name] = runner._records(r)
        ctx["merges"][r.root.name] = layout.read_jsonl(r.merges)
        ctx["cards"][r.root.name] = cards.load(r)
    every = [rec for recs in records_of.values() for rec in recs]
    ctx["decided"] = _decided_for(reads["decided"], every, reads.get("copy_name"))
    agents = []
    for r, d in recent:
        for record in sorted(records_of[r.root.name], key=lambda x: x.get("n") or 0, reverse=True):
            agents.append(_agent_entry(r, d, record, ctx))
    answer = {"ok": True, "project": str(kit.project), "token_stored": bool(reads.get("token_stored")),
              "codex": _codex_ok(state), "plan": _hide_all(_plan_view(state, kit, reads, running_run), reads.get("hidden")),
              "run": _run_view(newest[1], bool(alive.get(newest[0].root.name)), reads.get("hidden")) if newest else None,
              "agents": agents,
              "takes_next": switches.is_on(runner.SWITCH_NEXT, kit.copy)}   # the switch `runner_next`: the run panel may offer "take the next parts itself"
    if choose.is_on(kit.copy):   # the switch `orchestrator_decides`: the newest run's choice, said in one line
        answer["choice"] = _choice_view(newest[1], reads.get("hidden")) if newest else None
    if reads["plan_error"]:
        answer["plan_error"] = _hide(reads["plan_error"], reads.get("hidden"))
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
    """A read-only git call: it takes no optional lock (`--no-optional-locks`), so it never makes a running helper's
    own `git add` or `commit` fail with "Another git process seems to be running"."""
    env = dict(safety.git_env(), GIT_OPTIONAL_LOCKS="0")
    return subprocess.run(safety.git_args("-C", str(kit.project), *args), capture_output=True,
                          text=True, env=env, timeout=GIT_TIMEOUT_SECONDS)


def _session_row(state: _State, kit: layout.Kit, record: dict) -> dict | None:
    """The session list row of the helper's session (what the Agents screen shows), from the 5-second sessions read
    that `_reads` uses too (`_sessions_read`), so no second `sessions.show` runs."""
    rows = _sessions_read(state, kit)
    return next((s for s in rows if record.get("session") and s.get("session") == record["session"]), None)


def _subjects(kit: layout.Kit, integration: str, branch: str, commit) -> list[str]:
    """The commit subjects of the helper's own work, oldest first: its branch past the run's branch, or, for a merged
    helper, the second side of its merge commit."""
    span = f"{commit}^1..{commit}^2" if commit else f"{integration}..{branch}"
    done = _git(kit, "log", "--format=%s", "--no-merges", "--reverse", span, "--")
    return done.stdout.splitlines() if done.returncode == 0 else []


def _diff(server, run_id: str, n: str) -> tuple[int, dict]:
    kit = _kit_of(server)
    state = _state_of(server)
    run, data, record = _find_helper(kit, run_id, n)
    branch, integration = record.get("branch"), data.get("integration_branch")
    if not branch or not integration:
        raise WriteError(404, "this helper has no branch")
    merged = _merge_view(layout.read_jsonl(run.merges), record, None)
    commit = merged["commit"] if merged and merged["merged"] else None
    # a branch that is merged is inside the run's branch, so its own changes are what the merge brought in
    span = [f"{commit}^1", commit] if commit else [f"{integration}...{branch}"]
    token = _hidden_of(state, kit)
    stat = _git(kit, "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--numstat", "-z", *span, "--")
    if stat.returncode != 0:
        raise WriteError(409, "git could not read this branch: " + (_first_line(_hide(stat.stderr, token)) or "no reason given"))
    files = []
    parts = stat.stdout.split("\0")
    at = 0
    while at < len(parts) and parts[at]:
        added, _, rest = parts[at].partition("\t")
        removed, _, path = rest.partition("\t")
        at += 1
        if not path:  # a rename: the old name, then the new one, in the next two pieces
            path = parts[at + 1] if at + 1 < len(parts) else ""
            at += 2
        files.append({"path": _hide(path, token), "added": int(added) if added.isdigit() else 0,
                      "removed": int(removed) if removed.isdigit() else 0})
    done = _git(kit, "diff", "--no-color", "--no-ext-diff", "--no-textconv", *span, "--")
    text = _hide(done.stdout, token) if done.returncode == 0 else ""
    whole = text  # the review counts and looks through the whole diff, not the part the screen is sent
    cut = len(text.encode("utf-8")) > DIFF_MAX
    if cut:
        text = text.encode("utf-8")[:DIFF_MAX].decode("utf-8", errors="ignore")
    part = record.get("part") or {}
    note = ""
    the_plan, _ = _plan_read(state, kit)
    for p in (the_plan or {}).get("parts") or []:
        if p["id"] == part.get("id"):
            note = p.get("note") or ""
    items = (data.get("settings") or {}).get("done_when", {}).get(part.get("id"))
    review = reviewdata.review(record, merged, donewhen.accepted_items(kit.home, str(part.get("id") or "")),
                               _session_row(state, kit, record), _subjects(kit, integration, branch, commit),
                               whole, f"{layout.DISPLAY}: ",
                               merged_elsewhere=bool(merged and merged["merged"] and not commit
                                                     and merged.get("reason") == ALREADY_MERGED))
    return 200, {"ok": True, "key": f"{run.root.name}/{int(n)}", "branch": branch, "against": integration,
                 "part": _hide_all({"id": part.get("id"), "title": part.get("title"), "note": note,
                                   "done_when": [str(i) for i in items] if items else None}, token),
                 "files": files, "diff": text, "cut": cut, "review": _hide_all(review, token)}


# ---- starting ----------------------------------------------------------------------------------------------------------

def _need(body: dict, name: str, kind, what: str):
    value = body.get(name)
    if not isinstance(value, kind) or (isinstance(value, str) and not value.strip()):
        raise WriteError(400, f"{name} is needed: {what}")
    return value


def _running(kit: layout.Kit) -> tuple[RunPaths, dict] | None:
    return next(((r, d) for r, d in _runs(kit) if _run_running(d)), None)


def _windows_refusal() -> tuple[int, dict] | None:
    """On Windows the overnight runner does not run (the command line's own refusal line); the buttons say the same."""
    if not oscompat.IS_WINDOWS:
        return None
    from .overnight.__main__ import WINDOWS_REFUSAL
    return 409, {"ok": False, "reason": WINDOWS_REFUSAL}


def _start(server, body: dict) -> tuple[int, dict]:
    if (refused := _windows_refusal()) is not None:
        return refused
    kit = _kit_of(server)
    state = _state_of(server)
    part_id = _need(body, "part", str, "the id of the part")
    program = _need(body, "program", str, "claude or codex")
    if program not in PROGRAMS:
        raise WriteError(400, "program is claude or codex")
    found = _running(kit)
    if found is None and choose.is_on(kit.copy):   # a part with no run going starts a run that All-Nighter decides
        code, answer = decided_start(server, [part_id])
        if code == 200:
            answer = {"ok": True, "started": True, "run": answer.get("run"), "lines": answer.get("lines")}
        return code, answer
    if found is None:
        # 200, so the browser's console stays quiet: the screen opens the settings panel on `needs_settings`
        return 200, {"ok": True, "started": False, "needs_settings": True, "reason": NO_RUN}
    run, _ = found
    try:
        record = runner.start_one(kit, run, part_id, program)
    except OvernightError as e:
        return 409, {"ok": False, "reason": _hide(screen_words(e), _hidden_of(state, kit))}
    _reap(state, record.get("pid"))
    with state.lock:
        state.cache.clear()
    if record.get("end_reason"):  # a failed claim: the helper never worked
        words = " ".join(str(record.get("claim_line") or "").split()) or state_text(record["end_reason"])
        return 409, {"ok": False, "reason": _hide(words, _hidden_of(state, kit))}
    code, answer = get_agents(server)
    entry = next((a for a in answer["agents"] if a["key"] == f"{run.root.name}/{record['n']}"), None)
    return 200, {"ok": True, "started": True, "agent": entry}


def decided_start(server, parts=None) -> tuple[int, dict]:
    """Starts a run whose every setting All-Nighter decides (switch `orchestrator_decides`): the same as `_overnight` with
    until, cap, test, Codex and helpers left out. `parts` None takes the plan's next parts."""
    kit = _kit_of(server)
    state = _state_of(server)
    if not choose.is_on(kit.copy):
        return 409, {"ok": False, "reason": "All-Nighter does not choose its settings here."}  # stand-in words (picks page)
    if parts is not None and (not isinstance(parts, list) or not parts or not all(isinstance(p, str) and p.strip() for p in parts)):
        raise WriteError(400, "parts is the ids of the parts to work on")
    if _running(kit) is not None:
        return 409, {"ok": False, "reason": "A run is already going: stop it or wait for it to end first."}  # stand-in words (picks page)
    before = {r.root.name for r, _ in _runs(kit)}
    args = Namespace(project=str(kit.project), home=None, idea=None, parts=[p.strip() for p in parts] if parts else None,
                     until=None, cap=None, test=None, test_timeout=DEFAULT_TEST_TIMEOUT, codex=False, codex_only=False,
                     codex_cmd=_codex_cmd(), claude=_claude_cmd(), helpers=None, model=None, modal=False, foreground=False)
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            runner.cmd_start(args)
    except OvernightError as e:
        return (409 if str(e) == runner.RUN_GOING else 400), {"ok": False, "reason": decided_words(e)}
    made = [(r, d) for r, d in _runs(kit) if r.root.name not in before]
    if not made:
        return 500, {"ok": False, "reason": "the run was started but its folder was not found"}
    run, data = made[0]
    _reap(state, data.get("runner_pid"))
    with state.lock:
        state.cache.clear()
    return 200, {"ok": True, "run": run.root.name, "lines": [screen_words(line) for line in out.getvalue().splitlines()
                                                   if line.strip() and not line.startswith(APP_HIDES)]}


SETTING_KEYS = ("until", "cap", "test", "codex", "helpers", "program")
CHOOSES_ITSELF = "All-Nighter chooses this itself; say what you want changed in Talk."  # stand-in words (picks page)


def _overnight(server, body: dict) -> tuple[int, dict]:
    if (refused := _windows_refusal()) is not None:
        return refused
    kit = _kit_of(server)
    state = _state_of(server)
    if choose.is_on(kit.copy):   # the switch `orchestrator_decides`: no settings are taken
        if any(k in body for k in SETTING_KEYS):
            raise WriteError(400, CHOOSES_ITSELF)
        return decided_start(server, body.get("parts") or None)
    parts = body.get("parts")
    takes_next = isinstance(parts, list) and not parts and switches.is_on(runner.SWITCH_NEXT, kit.copy)  # `parts: []`: the run takes the plan's next parts itself
    if not takes_next and (not isinstance(parts, list) or not parts or not all(isinstance(p, str) and p.strip() for p in parts)):
        raise WriteError(400, "parts is needed: the ids of the parts to work on")
    until = _need(body, "until", str, "the stop time, such as 08:00")
    cap = body.get("cap")
    if isinstance(cap, bool) or not isinstance(cap, (str, int, float)) or not str(cap).strip():
        raise WriteError(400, "cap is needed: helper-hours such as 6")
    test = body.get("test")
    if test is not None and not isinstance(test, str):
        raise WriteError(400, "test must be text or null")
    want_codex = body.get("codex", False)
    if not isinstance(want_codex, bool):
        raise WriteError(400, "codex must be true or false")
    program = body.get("program")
    if program is not None and program != "codex":
        raise WriteError(400, "program is codex when it is given (Codex only); leave it out for Claude")
    helpers = body.get("helpers")
    if helpers is None:
        helpers = DEFAULT_HELPERS
    if isinstance(helpers, bool) or not isinstance(helpers, int) or not 1 <= helpers <= 4:
        raise WriteError(400, "helpers is a number from 1 to 4")
    if _running(kit) is not None:
        return 409, {"ok": False, "reason": "A run is already going: stop it or wait for it to end first."}  # stand-in words (picks page)
    before = {r.root.name for r, _ in _runs(kit)}
    args = Namespace(project=str(kit.project), home=None, idea=None, parts=None if takes_next else [p.strip() for p in parts],
                     until=until.strip(), cap=str(cap).strip(), test=(test or "").strip() or None,
                     test_timeout=DEFAULT_TEST_TIMEOUT, codex=want_codex or program == "codex",
                     codex_only=program == "codex", codex_cmd=_codex_cmd(),
                     claude=_claude_cmd(), helpers=helpers, model=None, modal=False, foreground=False)
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            runner.cmd_start(args)
    except OvernightError as e:
        return (409 if str(e) == runner.RUN_GOING else 400), {"ok": False, "reason": screen_words(e)}
    made = [(r, d) for r, d in _runs(kit) if r.root.name not in before]
    if not made:
        return 500, {"ok": False, "reason": "the run was started but its folder was not found"}
    run, data = made[0]
    _reap(state, data.get("runner_pid"))
    with state.lock:
        state.cache.clear()
    return 200, {"ok": True, "run": run.root.name, "lines": [screen_words(line) for line in out.getvalue().splitlines()
                                                   if line.strip() and not line.startswith(APP_HIDES)]}


# ---- merging -------------------------------------------------------------------------------------------------------------

def _contained(kit: layout.Kit, branch: str, integration: str) -> bool:
    """Whether the helper's branch tip went into the run's branch by a merge: a merge commit on the run's branch
    has the tip as its second parent. A branch with no commits of its own is inside the run's branch but was
    never merged, so it is not counted."""
    tip = _git(kit, "rev-parse", "--verify", "-q", f"refs/heads/{branch}")
    if tip.returncode != 0 or not tip.stdout.strip():
        return False
    tip = tip.stdout.strip()
    log = _git(kit, "rev-list", "--merges", "--parents", f"refs/heads/{integration}", "--not", tip)
    if log.returncode != 0:
        return False
    return any(len(line.split()) >= 3 and line.split()[2] == tip for line in log.stdout.splitlines())


def _click_merge(run: RunPaths, data: dict, n: int) -> dict:
    """The merge of a click, in the worker process. Everything that touches the run's branch happens while
    `merge.merge_lock` is held: the checks, the temporary integration worktree (made, used and removed), the
    merge and the lines it leaves. Returns {"merged","commit","tests_passed","reason"} (plus "already": True
    when there was nothing to do: nothing is then written to merges.jsonl)."""
    kit = layout.find_kit(Path(data["project"]), Path(data["home"]))
    integration = data["integration_branch"]
    settings = data.get("settings") or {}
    tree = Path(data["integration_worktree"])
    paths = run.helper(n)
    with merge.merge_lock(tree):
        record = layout.read_json(paths.record) or {}
        part = record.get("part") or {}
        if not record.get("ended_at"):  # sent back and running again (the run holds this lock to start it): nothing is merged
            return {"merged": False, "commit": None, "tests_passed": None, "reason": STILL_WORKING}
        known = _merge_view(layout.read_jsonl(run.merges), record, None)
        if known and known["merged"]:
            return {"merged": True, "commit": known["commit"], "tests_passed": known["tests_passed"],
                    "reason": ALREADY_MERGED, "already": True}
        temporary = False
        try:
            try:
                if not tree.is_dir():
                    tree = workspace.add_integration_worktree(kit, run, integration)
                    temporary = True
                log_path = paths.root / "tests.txt"
                # first: whether something other than the run moved the run's branch (as the run's own merge checks
                # first). A moved branch can hold the helper's tip as a second parent, and is then not "merged".
                result = merge._moved_check(tree, log_path)
                if result is None:
                    try:
                        if _contained(kit, record["branch"], integration):
                            return {"merged": True, "commit": None, "tests_passed": None, "reason": ALREADY_MERGED,
                                    "already": True}
                    except Exception:  # the merge below says why git cannot read the branch
                        pass
                    result = merge.try_merge(tree, record["branch"], settings.get("test"),
                                             settings.get("test_timeout_min", DEFAULT_TEST_TIMEOUT), log_path,
                                             locked=True, test_slot=_test_slot(kit, settings))
                safety.hide_in_file(log_path, kit.copy)  # the test log is a file a helper can read
            except Exception as e:  # the click's merge never leaves the screen waiting for ever
                result = {"merged": False, "commit": None, "tests_passed": None,
                          "reason": "the merge could not be tried: " + (_first_line(str(e)) or type(e).__name__)}
            at = layout.utc_now()
            layout.append_jsonl(run.merges, {"n": n, "branch": record.get("branch"), "merged": result["merged"],
                                             "commit": result["commit"], "tests_passed": result["tests_passed"],
                                             "reason": result["reason"], "at": at})
            if result.get("card_question"):
                cards.save(run, [cards._card(part, n, result["card_question"], result.get("reason") or "",
                                             (prompt.line_words(plan.read_rights(kit.copy), result["card_line"])
                                              if result.get("card_line") else result.get("card_why") or cards.NOT_ALLOWED),
                                             "refused-call", None)])
            if result["merged"]:
                record = layout.read_json(paths.record) or record
                record["merge"] = {"commit": result["commit"], "at": at, "tests_passed": result["tests_passed"]}
                layout.write_json(paths.record, record)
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
    return result


def merge_worker(root: Path, n: int) -> int:
    """The process `POST .../merge` starts: tries the merge and tells `click-merge.json` how it went."""
    run = RunPaths(Path(root))
    data = layout.read_json(run.run_json)
    if data is None or layout.read_json(run.helper(n).record) is None:
        print(f"no such run or helper: {root} {n}", file=sys.stderr)
        return 1
    click = run.helper(n).root / CLICK_FILE
    started = layout.utc_now()
    layout.write_json(click, {"state": "running", "pid": os.getpid(), "started_at": started})
    try:
        result = _click_merge(run, data, n)
    except Exception as e:
        result = {"merged": False, "commit": None, "tests_passed": None,
                  "reason": "the merge could not be tried: " + (_first_line(str(e)) or type(e).__name__)}
    layout.write_json(click, {"state": "done", "pid": os.getpid(), "started_at": started, "at": layout.utc_now(),
                              "merged": bool(result["merged"]), "commit": result.get("commit"),
                              "tests_passed": result.get("tests_passed"), "reason": result.get("reason"),
                              "already": bool(result.get("already"))})
    return 0


def _spawn_merge(state: _State, kit: layout.Kit, run: RunPaths, n: int) -> None:
    """Starts the merge worker in its own session, so it outlives this page server, and collects its exit.
    The caller holds `state.lock`."""
    src = str(Path(__file__).resolve().parents[1])
    env = dict(os.environ)
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONSAFEPATH"] = "1"
    env["DO_NOT_TRACK"] = "1"
    env["RELATE_NO_BROWSER"] = "1"
    python = kit.python if kit.python and Path(kit.python).exists() else sys.executable
    folder = run.helper(n).root
    # the file says "running" before the process exists, so a second click or a read in between sees it;
    # the worker then writes its own process id into it (and, last, the result)
    layout.write_json(folder / CLICK_FILE, {"state": "running", "pid": None, "started_at": layout.utc_now()})
    try:
        with open(folder / "click-merge.txt", "ab") as out:
            proc = subprocess.Popen([python, "-P", "-m", "gatekeeper.agentroutes", "merge", str(run.root), str(n)],
                                    stdin=subprocess.DEVNULL, stdout=out, stderr=out, env=env, start_new_session=True)
    except BaseException:
        (folder / CLICK_FILE).unlink(missing_ok=True)
        raise
    state.reaped.add(proc.pid)  # the caller holds `state.lock`
    threading.Thread(target=proc.wait, name=f"merge-{run.root.name}-{n}", daemon=True).start()


def _merge(server, run_id: str, n: str) -> tuple[int, dict]:
    if (refused := _windows_refusal()) is not None:
        return refused
    kit = _kit_of(server)
    state = _state_of(server)
    run, data, record = _find_helper(kit, run_id, n)
    count = int(n)
    with state.lock:  # two clicks at once start one worker
        runs_alive = (not data.get("stopped_at")) and bool(runner._runner_alive(data))
        _, _, ok, why = _merge_state(data, record, layout.read_jsonl(run.merges), _click_of(run, count), runs_alive)
        if not ok:
            return 409, {"ok": False, "reason": why}
        _spawn_merge(state, kit, run, count)
        state.cache.clear()
    return 202, {"ok": True, "merging": True}


# ---- the hand-off from the page server ---------------------------------------------------------------------------------

def is_write(path: str) -> bool:
    """Whether `path` (a POST address) is one of the Agents write routes."""
    parts = path.rstrip("/").split("/")
    if parts[:3] != ["", "api", "agents"]:
        return False
    if len(parts) == 4:
        return parts[3] in ("start", "overnight", "weekly")
    return len(parts) == 6 and parts[5] == "merge" and bool(RUN_ID.fullmatch(parts[3])) and bool(COUNT.fullmatch(parts[4]))


WEEKLY_ID = re.compile(r"week-\d{1,9}")


def _weekly_start(server) -> tuple[int, dict]:
    """POST /api/agents/weekly: starts the one tiny Claude call on a thread of its own (the page server keeps
    answering) and says 202 with an id for `GET /api/agents/weekly/<id>`. A call already running is the one
    answered, so repeated posts cost one call. No stored token: answered at once as no reading, no call."""
    state = _state_of(server)
    token = _token_of(state)
    with state.lock:
        running = next((i for i, r in state.weekly.items() if r["status"] == "reading"), None)
        if running is not None:
            return 202, {"ok": True, "id": running, "status": "reading"}
        found = f"week-{len(state.weekly) + 1}"
        state.weekly[found] = {"status": "reading" if token else "done", "weekly_reading": False}
    if not token:
        return 202, {"ok": True, "id": found, "status": "done", "weekly_reading": False}
    claude_cmd = _claude_cmd()

    def work():
        try:
            got = claude.weekly_reading(claude_cmd, dict(os.environ)) is not None
        except Exception:  # a failed probe is no reading
            got = False
        with state.lock:
            state.weekly[found] = {"status": "done", "weekly_reading": got}
    threading.Thread(target=work, daemon=True).start()
    return 202, {"ok": True, "id": found, "status": "reading"}


def _weekly_read(server, found: str) -> tuple[int, dict]:
    """GET /api/agents/weekly/<id>: 200 `reading`, or `done` with `weekly_reading` true or false."""
    state = _state_of(server)
    with state.lock:
        rec = dict(state.weekly.get(found) or {}) if WEEKLY_ID.fullmatch(found) else {}
    if not rec:
        return 404, {"ok": False, "reason": "there is no such reading"}
    return 200, {"ok": True, "id": found, **rec}


def get(server, path: str) -> tuple[int, dict]:
    """GET /api/agents and /api/agents/<run>/<n>/diff."""
    if getattr(server.writes, "project", None) is None:
        return 409, {"ok": False, "reason": NO_PROJECT}
    parts = path.rstrip("/").split("/")
    if parts == ["", "api", "agents"]:
        return get_agents(server)
    if len(parts) == 5 and parts[:4] == ["", "api", "agents", "weekly"]:
        return _weekly_read(server, parts[4])
    if len(parts) == 6 and parts[:3] == ["", "api", "agents"] and parts[5] == "diff":
        return _diff(server, parts[3], parts[4])
    return 404, {"ok": False, "reason": "not found"}


def post(server, path: str, body: dict) -> tuple[int, dict]:
    """POST /api/agents/start, /api/agents/overnight and /api/agents/<run>/<n>/merge."""
    if getattr(server.writes, "project", None) is None:
        return 409, {"ok": False, "reason": NO_PROJECT}
    parts = path.rstrip("/").split("/")
    if parts[3:] == ["weekly"]:
        return _weekly_start(server)
    if parts[3:] == ["start"]:
        return _start(server, body)
    if parts[3:] == ["overnight"]:
        return _overnight(server, body)
    if len(parts) == 6 and parts[5] == "merge":
        return _merge(server, parts[3], parts[4])
    return 404, {"ok": False, "reason": "not found"}


def main(argv=None) -> int:
    """`python -P -m gatekeeper.agentroutes merge <run folder> <n>`: the merge worker (the page server starts it)."""
    argv = sys.argv[1:] if argv is None else list(argv)
    if len(argv) != 3 or argv[0] != "merge" or not COUNT.fullmatch(argv[2]):
        print("usage: python -m gatekeeper.agentroutes merge <run folder> <n>", file=sys.stderr)
        return 2
    return merge_worker(Path(argv[1]), int(argv[2]))


if __name__ == "__main__":
    raise SystemExit(main())
