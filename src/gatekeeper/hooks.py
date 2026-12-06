"""Claude Code's hooks for a running gatekeeper (docs/hooks.md).

One program for every hook moment: Claude Code runs `python -m gatekeeper.hooks run --copy DIR
--mode MODE` with the hook's JSON on stdin. It talks to the running `up` only through
`client.call` and never opens the copy for writing; it reads the graph by asking the running `up`
(the `unheard`, `start` and `choice` operations, answered from the store `up` already holds) and
only when the copy's last change number has moved since it last looked. When no gatekeeper answers it lets the work through, notes what it
would have recorded (`client.note`) and tells nothing. A hook that fails lets the call through.

The other commands: `claim` (take a task), `install`, `uninstall` and `status` (the hook entries
in each working folder's `.claude/settings.local.json`, and with `--codex` its `.codex/hooks.json`).
`run --program codex` is the same program for Codex's hooks (docs/hooks.md).
"""

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import shlex
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from . import actions, client, saidback
from .client import GatekeeperDown, NoAnswer

MODES = ("record", "tell", "stop")
MODULE = "gatekeeper.hooks"
RUN_MARK = f"-m {MODULE} run"  # what marks a hook command as this program's own
TOOL = "claude-code"
CODEX_TOOL = "codex"
PROGRAMS = (TOOL, CODEX_TOOL)
CALL_WAIT = 5.0  # seconds to wait for the gatekeeper's answer
HOOK_TIMEOUT = 30  # seconds Claude Code lets a hook run
STATE_DIR = Path(".claude") / "relate-hooks"
SETTINGS = Path(".claude") / "settings.local.json"
EXCLUDES = ("/.claude/settings.local.json", "/.claude/relate-hooks/")
CODEX_STATE_DIR = Path(".codex") / "relate-hooks"
CODEX_SETTINGS = Path(".codex") / "hooks.json"
CODEX_EXCLUDES = ("/.codex/hooks.json", "/.codex/relate-hooks/")
CODEX_EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop")
PATCH_TOOLS = ("apply_patch", "Edit", "Write")  # the names Codex's file edits may arrive under
PATCH_PATH = re.compile(r"^[ \t]*\*\*\* (?:Add File|Update File|Delete File|Move to):[ \t]*(.+?)[ \t]*$", re.M)
CODEX_APPROVE = ("Codex runs these hooks only after a person approves them: open Codex in this folder, trust "
                 "the folder when asked, then type /hooks and trust each Relate hook. A reinstall that changes "
                 "the mode, copy or person needs approving again.")
SESSION_ENV = "RELATE_HOOKS_SESSION"
NAME_MAX = 40  # a choice, file or task name shown to a helper is cut here
SENTENCE_MAX = 1500  # a signed sentence longer than this is cut, and says so
LIVE_SHOWN = 12
SAID_MAX = saidback.SAID_MAX  # the most characters in a helper's own line about a change
CONTEXT_MAX = 9000  # the most characters one hook adds to a helper's context
SHELL_KEEP = 3600  # seconds a shell call's start time is kept in the session state
SHELL_FILES_MAX = 50  # the most files recorded for one shell call
SHARED_SHOWN = 5  # Codex: the most shared-file reasons shown for one version
GIT_WAIT = 5.0  # seconds a `git status` for a shell call's changed files may take
CODEX_CONTEXT_MAX = 6000  # Codex shows only about 2,500 tokens of one hook's text and cuts the rest
WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
# the events this program is installed for; PreToolUse only in stop mode
EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse")


# the slip lines the laptop's helper needs for everything the hooks record; `hooks.SLIP_LINES` is
# these followed by `research.SLIP_LINES` and `alreadybuilt.SLIP_LINES` (worked out on first use: `research` imports this module)
_HOOK_SLIP_LINES = (
    "add Agent (name, tool)", "add Work (title)", "add File (path)", "add Heard (at)",
    "link Agent TOOK Work", "link Work SERVES Choice", "link Work SERVES Option", "link Work CHANGED File",
    "link Agent HEARD Heard", "link Heard OF Version", "link Agent WORKS_FOR Person",
    "add SaidBack (line, at)", "link Agent SAID SaidBack", "link SaidBack OF Version",
    "add Raised (options, at)", "link Raised RAISES SaidBack", "link Raised RAISED_ON Work")


def __getattr__(name):
    if name == "SLIP_LINES":
        from . import alreadybuilt, research
        lines = globals()["SLIP_LINES"] = _HOOK_SLIP_LINES + research.SLIP_LINES + alreadybuilt.SLIP_LINES
        return lines
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def kinds_allow_say_back(kinds) -> bool:
    """True when the kinds file has the SaidBack kind with its two links."""
    return ("SaidBack" in kinds.fields and ("Agent", "SaidBack") in kinds.links.get("SAID", ())
            and ("SaidBack", "Version") in kinds.links.get("OF", ()))


def slip_allows_say_back(slip) -> bool:
    """True when the helper's slip grants the three lines the say-back command needs."""
    if slip is None:
        return False
    adds = any(g.verb == "add" and g.kind == "SaidBack" and {"line", "at"} <= set(g.fields) for g in slip.grants)
    links = {(g.from_kind, g.link, g.to_kind) for g in slip.grants if g.verb == "link"}
    return adds and {("Agent", "SAID", "SaidBack"), ("SaidBack", "OF", "Version")} <= links


def may_say_back(kinds, slip) -> bool:
    """Whether the laptop's helper identity may record a line: the copy's kinds have SaidBack and
    its slip grants `add SaidBack (line, at)`, `link Agent SAID SaidBack`, `link SaidBack OF Version`."""
    return kinds_allow_say_back(kinds) and slip_allows_say_back(slip)


UNKNOWN_OP = "unknown op"  # what a running `up` that predates the read operations answers


def restart_note() -> None:
    print("hooks: the running gatekeeper is older than this code; restart `up` to make hooks fast",
          file=sys.stderr)


class HooksError(Exception):
    """A plain reason a command cannot go on."""


class Abandon(Exception):
    """The request was sent and no answer came: stop this run and let the call through."""


# ---- small helpers --------------------------------------------------------------------------

def sha16(*parts: str) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8", "surrogatepass")).hexdigest()[:16]


def plain(text, n: int = NAME_MAX) -> str:
    """A name for a helper to read: one line, control characters gone, cut short."""
    text = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", str(text or ""))).strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def quoted(text) -> str:
    return '"' + plain(text).replace('"', "'") + '"'


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def short_session(session: str, codex: bool = False) -> str:
    """The short form of a session id shown in an Agent's name: the first 8 characters (Claude
    Code), or the last 8 (Codex)."""
    return session[-8:] if codex else session[:8]


def agent_item_id(copy_name: str, session_id: str, agent_id: str = "") -> str:
    """The Agent's id, worked out from the session id (and the inner helper's id) the same way
    every time, carrying the copy's name: `agent-<copy>-<16 hex>`."""
    return f"{actions.id_prefix('Agent', copy_name)}{sha16(session_id, agent_id or '')}"


def heard_item_id(copy_name: str, agent_id: str, version_id: str) -> str:
    return f"{actions.id_prefix('Heard', copy_name)}{sha16(agent_id, version_id)}"


def said_item_id(copy_name: str, agent_id: str, version_id: str) -> str:
    """One line per helper per version: the id is worked out from both."""
    return f"{actions.id_prefix('SaidBack', copy_name)}{sha16(agent_id, version_id)}"


def said_line(text) -> str:
    """A helper's line on one line (`saidback.clean`)."""
    return saidback.clean(text)


def _kinds(copy_dir):
    from .kinds import load
    return load(Path(copy_dir) / "kinds.toml")


def named_id(copy_dir, kind: str, value: str) -> str:
    field = _kinds(copy_dir).named_by[kind]
    return actions.named_item_id(kind, {field: value}, _kinds(copy_dir))


def hook_command(copy_dir, mode: str, person: str, program: str = TOOL) -> str:
    """The shell line Claude Code (or Codex, with `program`) runs for every hook moment."""
    src = Path(__file__).resolve().parents[1]
    env = [f"PYTHONPATH={shlex.quote(str(src))}", "DO_NOT_TRACK=1"]
    with contextlib.suppress(Exception):
        from .pagedata import relate_program
        env.append(f"RELATE_PROGRAM={shlex.quote(relate_program())}")
    return (" ".join(env) + f" {shlex.quote(sys.executable)} {RUN_MARK} --copy "
            f"{shlex.quote(str(copy_dir))} --mode {mode} --person {shlex.quote(person)}"
            + (f" --program {program}" if program != TOOL else ""))


def claim_command(copy_dir, session: str | None = None) -> str:
    """The command that takes a task; with `session` (Codex has no shell variable to carry it) the
    command names the session it records under."""
    src = Path(__file__).resolve().parents[1]
    named = f"--session {shlex.quote(session)} " if session else ""
    return (f"PYTHONPATH={shlex.quote(str(src))} {shlex.quote(sys.executable)} -m {MODULE} claim "
            f"--copy {shlex.quote(str(copy_dir))} {named}--choice PART_ID \"task title\"")


def say_back_command(copy_dir, version_id: str = "VERSION_ID", session: str = "SESSION_ID") -> str:
    src = Path(__file__).resolve().parents[1]
    return (f"PYTHONPATH={shlex.quote(str(src))} {shlex.quote(sys.executable)} -m {MODULE} say-back "
            f"--copy {shlex.quote(str(copy_dir))} --version {shlex.quote(version_id)} "
            f"--session {shlex.quote(session)} \"one line\"")


# ---- the state each session keeps in its working folder -------------------------------------

def find_folder(start) -> Path | None:
    """The working folder that holds `.claude/relate-hooks` (or `.codex/relate-hooks`), looking
    upward from `start`."""
    p = Path(start).resolve()
    for d in (p, *p.parents):
        if (d / STATE_DIR).is_dir() or (d / CODEX_STATE_DIR).is_dir():
            return d
    return None


def git_top(start) -> Path:
    """The top of the git working tree that holds `start`: the first folder upward holding a `.git`
    file or folder (no subprocess), else `start` itself."""
    p = Path(start).resolve()
    for d in (p, *p.parents):
        if (d / ".git").exists():
            return d
    return p


def session_files(folder) -> list[Path]:
    """Every session state file in the folder, in both state folders (`install.json` is not one)."""
    return [f for d in (STATE_DIR, CODEX_STATE_DIR) for f in (Path(folder) / d).glob("*.json")
            if f.name != "install.json"]


def program_of(folder, session: str) -> str:
    """Which program a session in this folder belongs to, by where its state file is; a session
    with none yet is Claude Code's (as `claim` has always treated it)."""
    name = f"{sha16(session)}.json"
    if not (Path(folder) / STATE_DIR / name).exists() and (Path(folder) / CODEX_STATE_DIR / name).exists():
        return CODEX_TOOL
    return TOOL


class State:
    """One session's file in the working folder: its Agents, current Work, files recorded and
    what it was told. A lock file keeps two hooks of one session from writing it at once."""

    def __init__(self, folder, session_id: str, state_dir: Path = STATE_DIR):
        self.folder = Path(folder)
        self.dir = self.folder / state_dir
        self.id = sha16(session_id)
        self.path = self.dir / f"{self.id}.json"
        self.data: dict = {}
        self._lock = None

    def __enter__(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        self._lock = os.open(self.dir / f"{self.id}.lock", os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(self._lock, fcntl.LOCK_EX)
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        return self

    def __exit__(self, *exc):
        try:
            if exc[0] is None:
                self.save()
        finally:
            os.close(self._lock)

    def save(self) -> None:
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".tmp-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=1)
        os.replace(tmp, self.path)

    def agent(self, key: str) -> dict:
        return self.data.setdefault("agents", {}).setdefault(key, {})


def newest_session(folder) -> Path | None:
    files = sorted(session_files(folder), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None


# ---- talking to the gatekeeper -------------------------------------------------------------

class Gate:
    """`client.call` and `client.note` for the one copy. After a `GatekeeperDown` every recordable
    request is noted and nothing else is sent; after a `NoAnswer` the run is abandoned and the
    request is never noted (it may have been applied)."""

    def __init__(self, copy_dir):
        self.copy = Path(copy_dir)
        self.down = False
        self.noted = 0

    def call(self, request: dict) -> dict | None:
        if self.down:
            return None
        try:
            return client.call(self.copy, request, timeout=CALL_WAIT)
        except GatekeeperDown:
            self.down = True
            return None
        except NoAnswer:
            raise Abandon from None

    def submit(self, request: dict, note: bool = True) -> dict | None:
        """The outcome dict, or None when the gatekeeper is down (the request is then noted)."""
        if not self.down:
            answer = self.call({"op": "submit", "request": request})
            if answer is not None:
                return answer.get("outcome") if answer.get("ok") else {
                    "outcome": "invalid", "reason": str(answer.get("error")), "headline": "not accepted"}
        if note:
            client.note(self.copy, {"op": "submit", "request": request})
            self.noted += 1
        return None


def settled(outcome: dict | None) -> bool:
    """True when the thing asked for is in the graph now: accepted, or already there."""
    if outcome is None:
        return False
    if outcome.get("outcome") == "accepted":
        return True
    return "already" in f"{outcome.get('reason', '')} {outcome.get('headline', '')}"


def add_item(gate, kind, item_id, fields):
    return gate.submit({"action": "add_item", "kind": kind, "item_id": item_id, "fields": fields})


def add_link(gate, link, from_id, to_id):
    return gate.submit({"action": "add_link", "link": link, "from_id": from_id, "to_id": to_id})


# ---- reading the graph ---------------------------------------------------------------------

def _dropped_root(below: dict, choice) -> str | None:
    """The part the version drops itself that `choice` is dropped under (its own title when the
    version drops it directly), or None when `choice` is not among the dropped parts."""
    if choice not in below:
        return None
    from . import sorting
    ids = sorting._up(below, choice)  # the part, the part above it, ..., the version
    return below[ids[-2]]["title"]


def version_entry(v: dict, heard: bool) -> dict:
    """One current version as a hook tells it, before the sorting's answer is put in."""
    return {"id": v["id"], "signer": v["signer"], "at": v["at"], "sentence": v["sentence"],
            "heard": heard, "answer": None, "why": [], "dropped": []}


def fill_entry(entry: dict, res: dict, below: dict, agent_id: str) -> dict:
    """Put the sorting's answer for one Agent (`res` is `sorting.sort_version`'s result, `below` is
    `sorting.dropped_under`) into a version's entry: what the version drops, and the Agent's answer
    and why. An Agent with no recorded work keeps the answer None."""
    me = next((a for a in res["agents"] if a["id"] == agent_id), None)
    entry["dropped"] = [{"id": d["id"], "title": d["title"]} for d in res["dropped"]]
    if me is not None:
        entry["answer"] = me["answer"]
        entry["why"] = [{"way": w.get("way"), "choice_title": w.get("choice_title"),
                         "dropped_root_title": _dropped_root(below, w.get("choice")),
                         "file": w.get("file"), "needed_title": w.get("needed_title"),
                         "dropped_titles": [d.get("title") for d in w.get("dropped", [])]}
                        for w in me["why"]]
    return entry


def view_on(conn, agent_id: str, person_id: str | None, all_versions: bool, with_live: bool = True) -> dict:
    """What this Agent needs to know from the graph, on any connection that `sorting.run` takes:
    each current version (signer, time, sentence, whether the Agent heard it, the sorting's answer
    for it and why, what the version drops), the choices that are live (when `with_live`), and
    whether the Person exists. Only unheard versions are sorted unless `all_versions` (stop mode
    needs every answer). The running `up` answers from this on its own store connection."""
    from . import sorting
    have = {r["id"] for r in sorting.run(conn, "MATCH (a:Agent {id: $id}) RETURN a.id AS id", {"id": agent_id})}
    person = bool(person_id) and bool(sorting.run(
        conn, "MATCH (p:Person {id: $id}) RETURN p.id AS id", {"id": person_id}))
    versions = {}
    for v in sorting.current_versions(conn):
        mine = {r["agent"]: r for r in sorting.heard(conn, v["id"])}.get(agent_id)
        heard = bool(mine and mine["heard"])
        entry = version_entry(v, heard)
        if all_versions or not heard:
            res = sorting.sort_version(conn, v["id"])
            below = sorting.dropped_under(conn, v["id"])  # each dropped part and the part it is under
            fill_entry(entry, res, below, agent_id)
        versions[v["id"]] = entry
    view = {"agent_exists": agent_id in have, "person": person, "versions": versions}
    if with_live:
        view["live"] = [list(x) for x in sorted({(r["id"], r["title"]) for r in sorting.live_choices(conn)})]
    from . import questionhooks  # nothing is added to the view of a copy with no Question
    asked = questionhooks.facts(conn, agent_id, list(versions))
    for vid, found in asked.pop("versions", {}).items():
        versions[vid].update(found)
    view.update(asked)
    return view


def read_choice(copy_dir, choice_id: str) -> bool:
    """Whether a Choice has this id, through Relate's read-only server."""
    from . import sorting
    from .pagedata import ReadOnlyConnection
    conn = ReadOnlyConnection(Path(copy_dir) / "graph")
    try:
        return bool(sorting.run(conn, "MATCH (c:Choice {id: $id}) RETURN c.id AS id", {"id": choice_id}))
    finally:
        conn.close()


def read_view(copy_dir, agent_id: str, person_id: str | None, all_versions: bool) -> dict:
    """`view_on` through Relate's live read-only server (`pagedata.ReadOnlyConnection`): the way
    the hooks read before they asked `up`. Kept so a test can compare the two."""
    from .pagedata import ReadOnlyConnection
    conn = ReadOnlyConnection(Path(copy_dir) / "graph")
    try:
        return view_on(conn, agent_id, person_id, all_versions)
    finally:
        conn.close()


# ---- what a helper is told -----------------------------------------------------------------

def why_text(why: list, shared_shown: int | None = None) -> str:
    """The sorting's reasons as one plain line. Every title and file path was written by a helper,
    so each is shown as a quoted name: one line, control characters gone, cut short."""
    parts, shared = [], 0
    for w in why:
        if w.get("way") == "shared file" and shared_shown is not None:
            shared += 1
            if shared > shared_shown:
                continue
        if w.get("way") == "dropped choice":
            parts.append(f"its work serves {quoted(w.get('choice_title'))}, which is no longer live")
        elif w.get("way") == "shared file":
            names = ", ".join(quoted(t) for t in (w.get("dropped_titles") or [])[:3])
            parts.append(f"its work changed {quoted(w.get('file'))}, which work for {names} also changed")
        else:
            parts.append(f"{quoted(w.get('choice_title'))} needs {quoted(w.get('needed_title'))}, "
                         "which is no longer live")
    if shared_shown is not None and shared > shared_shown:
        parts.append(f"and {shared - shared_shown} more shared files")
    return "; ".join(dict.fromkeys(parts))


def meaning(entry: dict, shared_shown: int | None = None) -> str:
    """What one version means for this Agent's work, from the sorting's fields."""
    answer = entry["answer"]
    if answer is None:
        return "this helper has no recorded work under a part, so the sorting has no answer for it."
    if answer == "carry on":
        return "nothing changes for this helper's work: its work serves a part the change keeps."
    return f"{answer}: {why_text(entry['why'], shared_shown)}."


def dropped_text(entry: dict) -> str:
    names = [quoted(d["title"]) for d in entry["dropped"]]
    if not names:
        return "This change drops no part."
    more = f" and {len(names) - 5} more" if len(names) > 5 else ""
    return f"This change drops: {', '.join(names[:5])}{more}."


def local_time(at) -> str | None:
    """A saved UTC time as HH:MM on this laptop's clock, or None when it is missing or unreadable."""
    try:
        return datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone().strftime("%H:%M")
    except (TypeError, ValueError):
        return None


def person_name(name) -> str:
    """A signer's name for a person to read: a name stored all in lower case starts with a capital."""
    name = plain(name or "someone", 60)
    return name[:1].upper() + name[1:] if name.islower() else name


def _list(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def opening_text(entry: dict) -> str:
    """The first sentence a helper hears, built from the data only: the part its work serves, who
    made the change and when (the laptop's own time). A stopped helper is told to stop; the
    opening names a part only when this change drops it (directly or with the part it is under),
    otherwise it names none. Names are plain and cut short."""
    signer = person_name(entry["signer"])
    at = local_time(entry["at"])
    answer = entry["answer"]
    if answer == "stop":
        served, roots = [], []
        for w in entry["why"]:
            # a part counts only when this change drops it (directly or with the part it is under)
            if w.get("way") == "dropped choice" and w.get("dropped_root_title"):
                served.append(plain(w.get("choice_title")))
                roots.append(plain(w.get("dropped_root_title")))
        served, roots = list(dict.fromkeys(served)), list(dict.fromkeys(roots))
        if not served:
            return (f"{signer} made a change" + (f" at {at}." if at else ".")
                    + " The part your task serves is no longer in the product. Stop.")
        withs = [s for s in served if s not in roots]
        when = f"by {signer} at {at}" if at else f"by {signer}"
        first = f"{_list(roots)} {'was' if len(roots) == 1 else 'were'} dropped {when}"
        if withs:
            first += f", and {_list(withs)} with {'it' if len(roots) == 1 else 'them'}"
            task = f"{_list(served)} {'was' if len(served) == 1 else 'were'} your task{'' if len(served) == 1 else 's'}."
        else:
            task = "That was your task." if len(served) == 1 else "Those were your tasks."
        return f"{first}. {task} Stop."
    made = f"{signer} made a change at {at}." if at else f"{signer} made a change."
    if answer == "warning":
        return f"{made} Your task may be affected."
    if answer == "carry on":
        return f"{made} Your task carries on."
    return made


def sentence_text(sentence) -> str:
    """The signer's own words, on one line: line breaks and control characters shown as spaces."""
    text = re.sub(r"[\x00-\x1f\x7f\x85\u2028\u2029]+", " ", sentence or "")
    if len(text) > SENTENCE_MAX:
        return f"{text[:SENTENCE_MAX]} (the first {SENTENCE_MAX} of {len(text)} characters)"
    return text


def _question_lines(entry: dict, copy_dir, session: str) -> tuple[list[str], list[str]]:
    """What a version adds about open questions (`questionhooks.version_lines`): no lines for a
    version with no question in it."""
    if not (entry.get("asks") or entry.get("picks") or entry.get("mine")):
        return [], []
    from . import questionhooks
    return questionhooks.version_lines(entry, copy_dir, session)


def version_facts(entry: dict, agent_name: str, copy_dir=None, session: str = "SESSION_ID", codex: bool = False,
                  option_copy=None, clash: str | None = None) -> str:
    signer = person_name(entry["signer"])
    lead, extra = _question_lines(entry, option_copy, session)
    cap = CODEX_CONTEXT_MAX - sum(len(x) + 1 for x in lead + extra)
    lines = [opening_text(entry),
             f"A change is current: version {plain(entry['id'], 64)}, made by {signer} at {entry['at'] or 'an unknown time'}.",
             f"Sentence from {signer}, word for word: \"{sentence_text(entry['sentence'])}\"",
             dropped_text(entry),
             f"For this helper ({plain(agent_name, 60)}): {meaning(entry, SHARED_SHOWN if codex else None)}"]
    if copy_dir is not None:  # a fact about the command that records the helper's own reading
        lines.append("This helper's own reading of this change, one line in its own words for the people "
                     f"on the team, is recorded by running: {say_back_command(copy_dir, str(entry['id']), session)}")
    if clash and copy_dir is None:  # the sentence about `--clash` goes only after the say-back command
        clash = None
    if clash and codex and len("\n".join([*lines, clash])) > cap:  # Codex cuts it before the say-back fact itself
        clash = None
    if codex:  # Codex cuts a hook's text past its cap: cut the middle facts, never the first, the sentence or the last
        for drop in (3, 1):
            if len("\n".join(lines)) > cap:
                lines.pop(drop)
        over = len("\n".join(lines)) - cap
        if over > 0:  # still too long: the "what it means" line (just before the say-back statement) is cut short
            at = -2 if copy_dir is not None else -1
            lines[at] = plain(lines[at], max(60, len(lines[at]) - over))
    if extra:  # the asks and picks lines come before what the change means for this helper
        at = len(lines) - (2 if copy_dir is not None else 1)
        lines[at:at] = extra
    if lead:  # the first sentence for this helper's option replaces the opening when the sorting has no answer
        lines[0:0 if entry["answer"] is not None else 1] = lead
    if clash:  # the sentence on raising a clash: the last line, after the say-back command
        lines.append(clash)
    return "\n".join(lines)


def deny_reason(entry: dict, shared_shown: int | None = None) -> str:
    signer = person_name(entry["signer"])
    lead, extra = _question_lines(entry, None, "SESSION_ID")
    opening = " ".join([*lead, *([] if lead and entry["answer"] is None else [opening_text(entry)])])
    return (f"{opening} The gatekeeper's sorting stops this helper. This change was made by {signer} "
            f"at {entry['at'] or 'an unknown time'}. Sentence from {signer}, word for word: "
            f"\"{sentence_text(entry['sentence'])}\" {dropped_text(entry)} {''.join(x + ' ' for x in extra)}"
            f"For this helper: {meaning(entry, shared_shown)}")


def intro_text(copy_dir, live: list, work: dict | None, session: str | None = None, options=None) -> str:
    lines = ["Work in this folder is recorded with a gatekeeper that keeps a shared record for the team. "
             f"A task is recorded by running: {claim_command(copy_dir, session)}"]
    task = None
    if work and work.get("option"):  # a task on an option: the line says whether it is settled
        from . import questionhooks
        work, task = questionhooks.task_for_intro(work, options)
    if work:
        lines.append(task or f"This session's current task is {quoted(work.get('title'))}, serving the part "
                     f"{quoted(work.get('choice_title') or work.get('choice'))}.")
    if live:
        shown = "; ".join(f"{c} {quoted(t)}" for c, t in live[:LIVE_SHOWN])
        more = f" (and {len(live) - LIVE_SHOWN} more)" if len(live) > LIVE_SHOWN else ""
        lines.append(f"The parts that are live now ({min(len(live), LIVE_SHOWN)} of {len(live)} shown): {shown}{more}.")
    else:
        lines.append("No part is live yet (0 of 0).")
    return "\n".join(lines)


NOTE_STATEMENT = ("Something read for this project (a page, a thread, a talk, another team's entry) is saved "
                  "for the whole team as a research note, with what it supports, contradicts or concerns, "
                  "by running the command below. Pasted or copied text is saved to a file first and the file passed "
                  "with --text-file FILE; for a web page, its web address goes in --address URL instead of "
                  "--text-file. An --address is a web address or a short label, never an id: ")


def with_note_statement(intro: str, copy_dir, session: str) -> str:
    """The session-start text with the statement of the note command after its first line (the one
    about how a task is recorded)."""
    from . import research
    first, _, rest = intro.partition("\n")
    return "\n".join([first, NOTE_STATEMENT + research.note_command(copy_dir, session), *([rest] if rest else [])])


# ---- one hook run --------------------------------------------------------------------------

class Run:
    """One hook call: its input, the copy, the mode and this session's state."""

    def __init__(self, copy_dir, mode: str, person: str, data: dict, program: str = TOOL):
        self.copy = Path(copy_dir)
        self.mode, self.person, self.data = mode, person, data
        self.program = program
        self.codex = program == CODEX_TOOL
        self.tool = CODEX_TOOL if self.codex else TOOL
        self.state_dir = CODEX_STATE_DIR if self.codex else STATE_DIR
        self.event = data.get("hook_event_name")
        self.session = str(data.get("session_id") or "")
        self.inner = str(data.get("agent_id") or "")
        if self.codex:  # no CLAUDE_PROJECT_DIR: the top of the git tree that holds the session's cwd
            self.cwd = Path(data.get("cwd") or os.getcwd()).resolve()
            self.folder = git_top(self.cwd)
        else:
            self.folder = Path(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or os.getcwd()).resolve()
            self.cwd = self.folder
        self.gate = Gate(self.copy)
        self.copy_name = client.copy_name(self.copy) or "copy"
        self.agent_id = agent_item_id(self.copy_name, self.session, self.inner)
        self.key = self.inner or "main"
        # Codex session ids are time-ordered, so their first characters repeat: its Agents use the last 8
        self.agent_name = plain(f"{self.folder.name} {short_session(self.session, self.codex)}" + (f" ({data.get('agent_type') or self.inner[:6]})"
                                                                           if self.inner else ""), 100)
        self.person_id = None
        with contextlib.suppress(Exception):
            self.person_id = named_id(self.copy, "Person", person)
        self.st: State | None = None
        self.shell_start: float | None = None

    # -- registering the Agent and its Work
    def register(self) -> None:
        ag = self.st.agent(self.key)
        ag.setdefault("id", self.agent_id)
        if not ag.get("registered"):
            request = {"action": "add_item", "kind": "Agent", "item_id": self.agent_id,
                       "fields": {"name": self.agent_name, "tool": self.tool}}
            outcome = self.gate.submit(request, note=False)
            if settled(outcome) or (outcome and "taken" in outcome.get("reason", "")):
                ag["registered"] = True
            elif outcome is None and not ag.get("noted"):
                client.note(self.copy, {"op": "submit", "request": request})  # once per session
                self.gate.noted += 1
                ag["noted"] = True
        work = self.st.data.get("work")
        if self.inner and work and ag.get("registered") and work["id"] not in ag.setdefault("took", []):
            # an inner helper works on the session's current task, which several Agents may take
            add_link(self.gate, "TOOK", self.agent_id, work["id"])
            ag["took"].append(work["id"])  # when down it is noted, once

    def link_person(self, view: dict) -> None:
        ag = self.st.agent(self.key)
        if ag.get("works_for") or not view["person"] or not view["agent_exists"] or not self.person_id:
            return
        add_link(self.gate, "WORKS_FOR", self.agent_id, self.person_id)
        if not self.gate.down:
            ag["works_for"] = True

    # -- reading, cached by the copy's last change number
    def view(self) -> dict | None:
        """The current view of the graph for this Agent, or None (the gatekeeper is down or the
        graph cannot be read: the call goes through, nothing is told). One call to `up`: it
        answers `unchanged` when the copy's last change number is the cached one."""
        ag = self.st.agent(self.key)
        all_versions = self.mode == "stop"
        start = self.event == "SessionStart"  # session start also needs the live choices
        cached = ag.get("view")
        usable = bool(cached) and cached.get("all") == all_versions and (not start or "live" in cached)
        answer = self.gate.call({"op": "start" if start else "unheard", "agent": self.agent_id,
                                 "person": self.person_id, "all": all_versions,
                                 "since": cached.get("last_change") if usable else None})
        if answer is not None and not answer.get("ok") and UNKNOWN_OP in str(answer.get("error")):
            return self.view_by_server(ag, all_versions)
        if answer is None or not answer.get("ok"):
            return None
        if answer.get("unchanged") and usable:
            return cached
        view = answer.get("view")
        if not isinstance(view, dict):
            return None
        view.update(last_change=answer.get("last_change"), all=all_versions,
                    say_back=answer.get("say_back") if isinstance(answer.get("say_back"), bool) else None,
                    notes=answer.get("notes") if isinstance(answer.get("notes"), bool) else None,
                    **({"raise": answer["raise"]} if isinstance(answer.get("raise"), bool) else {}))
        ag["view"] = view
        return view

    def view_by_server(self, ag: dict, all_versions: bool) -> dict | None:
        """A running `up` that does not know the read operations (it started before this code was
        installed): read through Relate's read-only server instead, so the helper is still told."""
        restart_note()
        status = self.gate.call({"op": "status"})
        if status is None or not status.get("ok"):
            return None
        try:
            view = read_view(self.copy, self.agent_id, self.person_id, all_versions)
        except Exception:
            return None
        view.update(last_change=status["status"].get("last_change"), all=all_versions, say_back=None, notes=None)
        ag["view"] = view
        return view

    def says_back(self, view: dict) -> bool:
        """Whether the statement of the say-back command is true here and for this helper: the
        running gatekeeper's answer when it sends one, else the copy's kinds file (no statement
        when that cannot be read). An inner helper is never told it: the command records under the
        session's main Agent."""
        if self.inner:
            return False
        flag = view.get("say_back")
        if isinstance(flag, bool):
            return flag
        try:
            return kinds_allow_say_back(_kinds(self.copy))
        except Exception:
            return False

    def may_note(self, view: dict) -> bool:
        """Whether the statement of the note command is true here: the running gatekeeper's answer
        when it sends one, else the copy's kinds file (no statement when that cannot be read). An
        inner helper is told it too: its notes record under the session's own Agent."""
        flag = view.get("notes")
        if isinstance(flag, bool):
            return flag
        try:
            from . import research
            return research.kinds_allow_notes(_kinds(self.copy))
        except Exception:
            return False

    def pending(self, view: dict) -> list[dict]:
        told = set(self.st.agent(self.key).setdefault("told", []))
        return [e for e in view["versions"].values() if not e["heard"] and e["id"] not in told]

    def record_heard(self, entries: list[dict]) -> None:
        ag = self.st.agent(self.key)
        for e in entries:
            hid = heard_item_id(self.copy_name, self.agent_id, e["id"])
            add_item(self.gate, "Heard", hid, {})
            add_link(self.gate, "OF", hid, e["id"])
            add_link(self.gate, "HEARD", self.agent_id, hid)
            ag.setdefault("told", []).append(e["id"])

    def hear(self, intro: bool = False) -> str | None:
        """Everything this Agent has not heard, as facts; recorded as heard. None when there is
        nothing to say or the mode does not tell."""
        if self.mode == "record" and self.st.agent(self.key).get("works_for"):
            return None
        view = self.view()
        if view is None:
            return None
        self.link_person(view)
        if self.mode == "record":
            return None
        entries = sorted(self.pending(view), key=lambda e: (e["at"] or "", e["id"]), reverse=True)  # newest first
        parts = [intro_text(self.copy, view["live"], self.st.data.get("work"),
                            self.session if self.codex else None, view.get("options"))] if intro else []
        # a helper that any current version stops (or whose option was set aside) is refused every
        # call in stop mode, so it cannot run a command and is told none, whichever version the facts are about
        stop_mode_stopped = self.mode == "stop" and (self.stopped() is not None or self.set_aside() is not None)
        if parts and not stop_mode_stopped and self.may_note(view):
            parts[0] = with_note_statement(parts[0], self.copy, self.session)
        if parts and view.get("open_questions"):  # after the live parts: what the team has not decided yet
            from . import questionhooks
            asked = questionhooks.open_questions_line(view["open_questions"], None if stop_mode_stopped else self.copy,
                                                      self.session)
            parts[0] += f"\n{asked}" if asked else ""
        used = len(parts[0]) if parts else 0
        told = []
        clash = None
        for e in entries:
            tell_command = self.says_back(view) and not stop_mode_stopped
            if tell_command and clash is None:  # one sentence on `--clash`, where the switch is on and the copy and slip take it
                from . import questionhooks
                clash = questionhooks.clash_sentence(view) or ""
            facts = version_facts(e, self.agent_name, self.copy if tell_command else None, self.session, self.codex,
                                  None if stop_mode_stopped else self.copy, clash or None)
            if used + len(facts) + 2 > (CODEX_CONTEXT_MAX if self.codex else CONTEXT_MAX) and (told or parts):
                break  # the rest follow at the next step
            parts.append(facts)
            told.append(e)
            used += len(facts) + 2
        from . import alreadybuilt  # what the team's other helpers set up: the last block
        built = alreadybuilt.hear(self, view, used, CODEX_CONTEXT_MAX if self.codex else CONTEXT_MAX, stop_mode_stopped)
        if built:
            parts.append(built)
        text = "\n\n".join(parts) if parts else None
        if told and not self.gate.down:
            try:  # the text is built first, so a Heard record that is lost never loses it
                self.record_heard(told)
            except Abandon:
                pass
        return text

    # -- files
    def note_shell_start(self) -> None:
        """Codex: a shell call's start time, kept under its `tool_use_id` (older entries dropped)."""
        if self.data.get("tool_name") != "Bash" or not self.data.get("tool_use_id"):
            return
        t = time.time()
        starts = {k: v for k, v in self.st.data.get("shell", {}).items() if t - v < SHELL_KEEP}
        starts[str(self.data["tool_use_id"])] = t
        self.st.data["shell"] = starts

    def take_shell_start(self) -> float | None:
        starts = self.st.data.get("shell")
        if not isinstance(starts, dict) or self.data.get("tool_name") != "Bash":
            return None
        return starts.pop(str(self.data.get("tool_use_id")), None)

    def shell_changed(self, start: float | None) -> list[str]:
        """Files git reports as modified, added or untracked (not ignored) in the working folder whose
        modification time is at or after the call's start less a second. A deletion cannot be timed
        and is skipped; no start time, or no git repo, gives none."""
        if start is None:
            return []
        try:
            out = subprocess.run(["git", "--no-optional-locks", "-C", str(self.folder), "status", "--porcelain=v1", "-z",
                                  "--untracked-files=all"],
                                 capture_output=True, timeout=GIT_WAIT).stdout.decode("utf-8", "surrogateescape")
        except (OSError, subprocess.SubprocessError):
            return []
        found, entries = [], iter(out.split("\0"))
        for entry in entries:
            if len(entry) < 4:
                continue
            code, path = entry[:2], entry[3:]
            if code[0] in "RC":
                next(entries, None)  # a rename's or copy's old path follows
            if "D" in code or path.startswith(str(self.state_dir) + "/"):
                continue
            with contextlib.suppress(OSError):
                st = (self.folder / path).stat()  # a nested repo or folder shows as `nested/`: not a file
                if stat.S_ISREG(st.st_mode) and st.st_mtime >= start - 1:
                    found.append(str(self.folder / path))
        if len(found) > SHELL_FILES_MAX:
            print(f"hooks: {len(found) - SHELL_FILES_MAX} more files changed in this shell call than the "
                  f"{SHELL_FILES_MAX} recorded; the rest were skipped", file=sys.stderr)
        return found[:SHELL_FILES_MAX]

    def changed_paths(self) -> list[str]:
        tool, tin = self.data.get("tool_name"), self.data.get("tool_input") or {}
        raw: list[str] = []
        if self.codex:  # an apply_patch call: the paths in its patch text; a shell call: what git shows changed in it
            raw = patch_paths(tool, tin) if tool != "Bash" else self.shell_changed(self.shell_start)
        elif tool in WRITE_TOOLS:
            raw = [p for p in (tin.get("file_path"), tin.get("notebook_path")) if isinstance(p, str)]
        elif tool == "Bash":
            diff = (self.data.get("tool_response") or {}).get("bashEditDiff") if isinstance(
                self.data.get("tool_response"), dict) else None
            if isinstance(diff, dict) and isinstance(diff.get("changedFiles"), list):
                raw = [p for p in diff["changedFiles"] if isinstance(p, str)]
        out = []
        for p in raw:
            path = Path(p) if os.path.isabs(p) else self.cwd / p
            try:
                rel = os.path.relpath(os.path.realpath(path), os.path.realpath(self.folder))
            except ValueError:
                continue
            if rel.startswith("..") or rel == "." or len(rel) > 1000 or rel.startswith(str(self.state_dir)):
                continue  # outside the working folder (or our own state): not part of the work
            if rel not in out:
                out.append(rel)
        return out

    def record_files(self) -> None:
        work = self.st.data.get("work")
        if not work:
            return
        done = self.st.data.setdefault("files", {}).setdefault(work["id"], [])
        for rel in self.changed_paths():
            if rel in done:
                continue
            self.gate.submit({"action": "add_if_absent", "kind": "File", "fields": {"path": rel}})
            link = add_link(self.gate, "CHANGED", work["id"], named_id(self.copy, "File", rel))
            if self.gate.down or settled(link):  # down: both are noted and taken in later
                done.append(rel)

    # -- the stop and the guard
    def stopped(self) -> dict | None:
        view = self.view()
        if view is None:
            return None
        for e in view["versions"].values():
            if e["answer"] == "stop":
                return e
        return None

    def set_aside(self) -> dict | None:
        """In `stop` mode, the helper's Work on an option that was set aside (never in another mode,
        and never with the `questions` switch off): every tool call is refused (`questionhooks.set_aside`)."""
        from . import questionhooks
        if self.mode != "stop" or not questionhooks.on():
            return None
        return questionhooks.set_aside(self.view())


def patch_paths(tool, tin) -> list[str]:
    """The paths a Codex file edit (an apply_patch call) names, from its patch text
    (`*** Add File: P`, `*** Update File: P`, `*** Delete File: P`, `*** Move to: P`), and a
    `file_path` if one is given. Any other tool names none."""
    if tool not in PATCH_TOOLS or not isinstance(tin, dict):
        return []
    out = []
    for key in ("command", "input", "patch"):
        if isinstance(tin.get(key), str):
            out += [m.strip() for m in PATCH_PATH.findall(tin[key])]
    if isinstance(tin.get("file_path"), str):
        out.append(tin["file_path"])
    return list(dict.fromkeys(p for p in out if p))


def codex_guard_reason(run: Run) -> str | None:
    """`guard_reason` for Codex: a patch of `.codex/hooks.json`, `.codex/config.toml`, anything under
    `.codex/relate-hooks/` or the copy folder (names compared without regard to case), and a shell
    command that names the copy folder, any `.codex` folder, `hooks.json`,
    `relate-hooks`, `hooks install`, `hooks uninstall` or `dangerously-bypass-hook-trust`. One exact
    `claim` or `say-back` command passes."""
    tool, tin = run.data.get("tool_name"), run.data.get("tool_input") or {}
    copy_real = os.path.realpath(run.copy)
    why = ("this call would change the gatekeeper's hook settings or the copy folder, "
           "which the hooks refuse while the switch is on stop")
    if tool in PATCH_TOOLS:
        copy_low = copy_real.lower()  # the Mac's disk does not tell .Codex from .codex
        for p in patch_paths(tool, tin):
            path = os.path.realpath(p if os.path.isabs(p) else run.cwd / p).lower()
            parts = Path(path).parts
            if path == copy_low or path.startswith(copy_low + os.sep):
                return why
            if Path(path).parent.name == ".codex" and Path(path).name in ("hooks.json", "config.toml"):
                return why
            if ".codex" in parts and "relate-hooks" in parts:
                return why
    elif tool == "Bash":
        cmd = str(tin.get("command") or "")
        if len(cmd) <= FORM_MAX and (CLAIM_FORM.match(cmd) or SAY_BACK_FORM.match(cmd)):
            return None
        if NEAR_MISS.match(cmd):
            return NEAR_MISS_WHY
        low = cmd.lower()
        names = (str(run.copy).lower(), copy_real.lower(), ".codex", "hooks.json", "relate-hooks",
                 "hooks install", "hooks uninstall", "dangerously-bypass-hook-trust")
        if any(n in low for n in names):
            return why
    return None


def guard_reason(run: Run) -> str | None:
    """Why this tool call may not go ahead whatever the sorting says: it edits the hook settings,
    the hooks' own state, or the copy folder. A guard, not a wall."""
    tool, tin = run.data.get("tool_name"), run.data.get("tool_input") or {}
    copy_real = os.path.realpath(run.copy)
    why = ("this call would change the gatekeeper's hook settings or the copy folder, "
           "which the hooks refuse while the switch is on stop")
    if tool in WRITE_TOOLS:
        for p in (tin.get("file_path"), tin.get("notebook_path")):
            if not isinstance(p, str):
                continue
            path = os.path.realpath(p if os.path.isabs(p) else run.folder / p)
            parts = Path(path).parts
            if path == copy_real or path.startswith(copy_real + os.sep):
                return why
            if Path(path).parent.name == ".claude" and Path(path).name.startswith("settings"):
                return why
            if ".claude" in parts and "relate-hooks" in parts:
                return why
    elif tool == "Bash":
        cmd = str(tin.get("command") or "")
        if len(cmd) <= FORM_MAX and (CLAIM_FORM.match(cmd) or SAY_BACK_FORM.match(cmd) or NOTE_FORM.match(cmd)):
            return None
        if NEAR_MISS.match(cmd):
            return NEAR_MISS_WHY
        names = (str(run.copy), copy_real, "settings.local.json", ".claude/settings", "relate-hooks",
                 f"-m {MODULE} install", f"-m {MODULE} uninstall", "disableAllHooks")
        if any(n in cmd for n in names):
            return why
    return None


# What the guard lets through is one claim or say-back command and nothing else on the line. An
# assignment's value and the program path hold only path-safe characters or quoted strings with no
# `$`, backtick or backslash, so no `;`, `&`, `|`, `$( )` or redirection can ride in them.
_SAFE = r"[A-Za-z0-9_./:=+\-@,~]"
_QUOTED = r"""(?:'[^'$`\\\n]*'|"[^"$`\\\n]*")"""
_WORD = rf"(?:{_SAFE}|{_QUOTED})"
_PYTHON_IN_QUOTES = r"""(?:'[^'$`\\\n]*python[^'$`\\\n]*'|"[^"$`\\\n]*python[^"$`\\\n]*")"""
_PROGRAM = rf"(?:{_WORD}*python{_WORD}*|{_WORD}*{_PYTHON_IN_QUOTES}{_WORD}*)"
_START = (rf"\A[ \t]*(?:[A-Za-z_][A-Za-z0-9_]*={_WORD}*[ \t]+)*{_PROGRAM}[ \t]+"
          r"-m[ \t]+gatekeeper\.hooks[ \t]+")

# after `claim` or `say-back`: words of path-safe characters and quoted strings, so an argument (a
# copy path, a task title, the line) may be one single-quoted string (anything but `'`) or one
# double-quoted string (anything but `"`, `$`, backtick and backslash) with any punctuation inside
_LINE_WORD = rf"""(?:{_SAFE}|'[^']*'|"[^"$`\\]*")"""

# one claim command and nothing else on the line
CLAIM_FORM = re.compile(_START + rf"claim(?:[ \t]+{_LINE_WORD}+)*[ \t]*\Z")

# one say-back command and nothing else on the line
SAY_BACK_FORM = re.compile(_START + rf"say-back(?:[ \t]+{_LINE_WORD}+)*[ \t]*\Z")

# one note or note-link command and nothing else on the line
NOTE_FORM = re.compile(_START + rf"note(?:-link)?(?:[ \t]+{_LINE_WORD}+)*[ \t]*\Z")

# a longer command never matches the forms: the check stays quick at any length, and a hook that
# runs out of time lets the call through
FORM_MAX = 4000

# a command that starts like a claim or say-back but is not the strict form: its own refusal reason
NEAR_MISS = re.compile(rf"\A[ \t]*[^\n;&|`<>()]*?-m[ \t]+{re.escape(MODULE)}[ \t]+(?:claim|say-back|note-link|note)\b")
NEAR_MISS_WHY = ("this looks like a claim, say-back, note or note-link command but is not one the hooks pass: it must be "
                 "that one command alone, at most 4000 characters, with each argument a plain word, "
                 "one double-quoted string with no \" $ ` or backslash inside, or one single-quoted "
                 "string with no ' inside, and nothing after it; say the line again in such a string "
                 "(leave out quotes, $ and backslashes)")


class CommandParser(argparse.ArgumentParser):
    def error(self, message):
        raise HooksError(message)


def parse_helper_command(cmd: str):
    """The sub command (`claim`, `say-back`, `note` or `note-link`) and its arguments from one command
    line that passed `CLAIM_FORM`, `SAY_BACK_FORM` or `NOTE_FORM`; None when it cannot be read."""
    try:
        words = shlex.split(cmd)
        i = next(n for n, w in enumerate(words[:-2]) if w == "-m" and words[n + 1] == MODULE)
        sub, rest = words[i + 2], words[i + 3:]
        if sub in ("note", "note-link"):
            from . import research
            top = CommandParser(prog="hooks", add_help=False)
            research.add_arguments(top.add_subparsers(dest="cmd", required=True))
            return sub, top.parse_args([sub, *rest])
        p = CommandParser(prog=sub, add_help=False)
        p.add_argument("--copy", required=True)
        p.add_argument("--session")
        p.add_argument("--folder")
        if sub == "claim":
            only = p.add_mutually_exclusive_group(required=True)
            only.add_argument("--choice")
            only.add_argument("--option")
            p.add_argument("title")
        elif sub == "say-back":
            p.add_argument("--version", required=True)
            p.add_argument("--clash", action="store_true")
            p.add_argument("--option", action="append")
            p.add_argument("line")
        else:
            return None
        return sub, p.parse_args(rest)
    except (ValueError, StopIteration, HooksError):
        return None


def helper_command(run: Run) -> bool:
    """Whether this call is exactly one `claim`, `say-back`, `note` or `note-link` command of a Codex
    helper (not an inner helper): Codex's sandbox keeps the helper's own shell from the state folder and the socket, so the
    hook, which runs outside it, does the work."""
    if not run.codex or run.inner or run.data.get("tool_name") != "Bash":
        return False
    cmd = str((run.data.get("tool_input") or {}).get("command") or "")
    return len(cmd) <= FORM_MAX and bool(CLAIM_FORM.match(cmd) or SAY_BACK_FORM.match(cmd) or NOTE_FORM.match(cmd))


def pre_tool(reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def perform_note(run: Run, sub: str, ns) -> list[str]:
    """A Codex helper's `note` or `note-link`, done here under this session's own Agent. The text
    file the helper names is read by the hook, outside the sandbox, so only a file inside the
    helper's working folder is read."""
    from . import research
    if ns.person:
        raise HooksError("a Codex helper's notes are recorded under its own helper, so --person was not run")
    common = dict(supports=ns.supports, contradicts=ns.contradicts, concerns=ns.concerns,
                  session=run.session, folder=run.folder)
    try:
        if sub == "note-link":
            return research.note_link(run.copy, note_id=ns.note, **common)
        if ns.text_file is not None:
            where = os.path.realpath(os.path.expanduser(ns.text_file))
            home = os.path.realpath(run.folder)
            if where != home and not where.startswith(home + os.sep):
                raise HooksError("the text file is outside this working folder, so no note was recorded; "
                                 "save the text inside the folder and name it there")
        return research.note(run.copy, title=ns.title, summary=ns.summary, address=ns.address,
                             text_file=ns.text_file, read=ns.read, replaces=ns.replaces, run=ns.run,
                             about_people=ns.about_people, **common)
    except research.ResearchError as e:
        raise HooksError(str(e)) from None


def perform_helper_command(run: Run) -> dict | None:
    """Do the helper's `claim`, `say-back`, `note` or `note-link` here, and answer allow with the command rewritten to
    print what really happened (`updatedInput`; Codex 0.172.0 runs the rewritten command)."""
    parsed = parse_helper_command(str(run.data["tool_input"]["command"]))
    if parsed is None:
        return None
    sub, ns = parsed
    if ns.session and ns.session != run.session:
        return pre_tool(f"this {sub} command names session {plain(ns.session, 60)}, but the hook runs for session "
                        f"{plain(run.session, 60)}, so it was not run")
    if os.path.realpath(os.path.expanduser(ns.copy)) != os.path.realpath(run.copy):
        return pre_tool(f"this {sub} command names a copy other than the one the hooks are set up for, so it was not run")
    if ns.folder and os.path.realpath(os.path.expanduser(ns.folder)) != os.path.realpath(run.folder):
        return pre_tool(f"this {sub} command names a working folder other than the one the hooks run in, so it was not run")
    code = 0
    try:
        if sub in ("note", "note-link"):
            lines = perform_note(run, sub, ns)
        elif sub == "claim":
            name = client.copy_name(run.copy)
            if name is None:
                raise HooksError(f"{run.copy} is not a copy folder")
            lines = claim_in(run.st, run.copy, name, ns.choice or ns.option, clean_title(ns.title), run.folder, run.session,
                             CODEX_TOOL, ns.option)
        else:
            lines = say_back(run.copy, ns.version, ns.line, run.folder, run.session, ns.clash, ns.option, run.st)
    except HooksError as e:
        lines, code = [f"error: {e}"], 1
    command = "printf '%s\\n' " + " ".join(shlex.quote(line) for line in lines) + ("; exit 1" if code else "")
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                   "updatedInput": {"command": command}}}


def handle(run: Run) -> dict | None:
    """The hook's JSON answer, or None to say nothing."""
    ev = run.event
    if ev == "PreToolUse":
        if run.codex:
            run.note_shell_start()
        does = helper_command(run)  # Codex: a claim or say-back is done here, in every mode
        if run.mode != "stop" and not does:
            return None
        reason = None
        if run.mode == "stop":
            reason = codex_guard_reason(run) if run.codex else guard_reason(run)
            if reason is None:
                e = run.stopped()
                reason = deny_reason(e, SHARED_SHOWN if run.codex else None) if e else None
                from . import questionhooks
                reason, carried = questionhooks.refusal(run, reason, e)  # an option set aside stops the helper too
                if carried:
                    with contextlib.suppress(Abandon):  # the refusal carried the sentences: they were heard
                        run.record_heard(carried)
        if reason is None:
            if not does:
                return None
            with contextlib.suppress(Abandon):
                return perform_helper_command(run)
            return None
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                       "permissionDecisionReason": reason}}
    if ev not in ("SessionStart", "UserPromptSubmit", "PostToolUse") and not (ev == "Stop" and run.codex):
        return None
    with contextlib.suppress(Abandon):
        run.register()
    if ev == "PostToolUse":
        if run.codex:
            run.shell_start = run.take_shell_start()
        with contextlib.suppress(Abandon):
            run.record_files()
            from . import alreadybuilt  # files made and libraries added (the `built` switch)
            alreadybuilt.record(run)
    text = run.hear(intro=(ev == "SessionStart"))
    if ev == "Stop":  # Codex: what is not heard yet goes back to the helper as the reason to go on
        return {"decision": "block", "reason": text} if text else None
    if ev == "SessionStart" and not run.codex:
        env_file = os.environ.get("CLAUDE_ENV_FILE")
        if env_file:
            with contextlib.suppress(OSError), open(env_file, "a") as f:
                f.write(f"export {SESSION_ENV}={shlex.quote(run.session)}\n")
    if not text:
        return None
    return {"hookSpecificOutput": {"hookEventName": ev, "additionalContext": text}}


def run_hook(copy_dir, mode: str, person: str, stdin_text: str, program: str = TOOL) -> dict | None:
    try:
        data = json.loads(stdin_text)
        if not isinstance(data, dict) or not data.get("session_id"):
            return None
        run = Run(copy_dir, mode, person, data, program)
        with State(run.folder, run.session, run.state_dir) as st:
            run.st = st
            st.data.setdefault("person", person)
            st.data["copy"] = str(copy_dir)
            st.data["session_id"] = run.session
            return handle(run)
    except Abandon:
        return None
    except Exception as e:  # a failing hook never stops the work
        print(f"hooks: {type(e).__name__}: {str(e)[:200]}", file=sys.stderr)
        return None


# ---- taking a task -------------------------------------------------------------------------

def find_session(folder, session: str | None, what: str, strict: bool = False) -> tuple[Path, str]:
    """The working folder and the session a command records under: `--session`, else the variable
    the session-start hook sets, else the newest session in the working folder. With `strict` (the
    say-back command) the last step needs the folder to hold exactly one session."""
    base = Path(folder).resolve() if folder else find_folder(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    if base is None:
        raise HooksError(f"no session has started in this working folder yet, so there is no helper to record {what} under")
    session = session or os.environ.get(SESSION_ENV)
    if not session:
        if strict:
            count = len(session_files(base))
            if count > 1:
                raise HooksError(f"this working folder has {count} sessions and the command was not told which one is "
                                 f"speaking (no --session and no {SESSION_ENV}), so no line was recorded.")
        newest = newest_session(base)
        if newest is None:
            raise HooksError("no session has started in this working folder yet")
        session = json.loads(newest.read_text(encoding="utf-8")).get("session_id")
    return base, session


def clean_title(title: str) -> str:
    title = title.strip()
    if not title or len(title) > 200:
        raise HooksError("the task title is empty or longer than 200 characters")
    return title


def claim(copy_dir, choice: str, title: str, folder=None, session: str | None = None,
          option: str | None = None) -> list[str]:
    """Add a Work that SERVES `choice` (or, with `option`, that Option: `choice` is then the option's
    id too) and that this session's Agent TOOK. Returns the plain lines to print; raises HooksError
    when it could not."""
    title = clean_title(title)
    base, session = find_session(folder, session, "the task")
    copy = Path(copy_dir)
    name = client.copy_name(copy)
    if name is None:
        raise HooksError(f"{copy} is not a copy folder")
    program = program_of(base, session)
    with State(base, session, CODEX_STATE_DIR if program == CODEX_TOOL else STATE_DIR) as st:
        return claim_in(st, copy, name, choice, title, base, session, program, option)


def claim_in(st, copy: Path, name: str, choice: str, title: str, base: Path, session: str, program: str,
             option: str | None = None) -> list[str]:
    """`claim`'s work on a session state that is already open (the hook holds it while it claims
    for a Codex helper, whose own shell may not write there)."""
    gate = Gate(copy)
    person = st.data.get("person") or ""
    run = Run(copy, "record", person, {"session_id": session, "hook_event_name": "claim"}, program)
    run.folder, run.st = base, st
    run.agent_name = plain(f"{base.name} {short_session(session, program == CODEX_TOOL)}", 100)
    run.gate = gate
    try:
        if option is not None:  # a task on an option: refused unless the option is open
            from . import questionhooks
            try:
                questionhooks.check_option(gate, copy, option, session)
            except questionhooks.hooks.HooksError as e:  # run as `-m gatekeeper.hooks` this file is `__main__`, with its own class
                raise HooksError(str(e)) from None
        elif not gate.down:
            answer = gate.call({"op": "choice", "id": choice})
            if answer is not None and not answer.get("ok") and UNKNOWN_OP in str(answer.get("error")):
                restart_note()
                found = read_choice(copy, choice)
            elif answer is not None and not answer.get("ok"):
                raise HooksError(f"the gatekeeper could not look for the part: {answer.get('error')}")
            else:
                found = answer is None or bool(answer.get("found"))
            if not found:
                raise HooksError(f"no part has the id {choice}; the task was not recorded")
        run.register()
        work_id = f"{actions.id_prefix('Work', name)}{secrets.token_hex(4)}"
        outcomes = [add_item(gate, "Work", work_id, {"title": title}),
                    add_link(gate, "SERVES", work_id, choice),
                    add_link(gate, "TOOK", run.agent_id, work_id)]
    except Abandon:
        raise HooksError("the gatekeeper was asked but did not answer in time; the task may or may not be "
                         "recorded, and nothing was noted. Check again before asking twice") from None
    if gate.down:
        lines = [f"The gatekeeper is not running. The task {quoted(title)} was written down "
                 f"({gate.noted} notes) and the gatekeeper takes it in the next time it starts."]
    else:
        bad = [o for o in outcomes if not settled(o)]
        if bad:
            raise HooksError(f"the gatekeeper did not take the task: {bad[0].get('headline')}: {bad[0].get('reason')}")
        lines = [f"Recorded the task {quoted(title)} under {choice} (3 of 3 steps accepted)."]
    st.data["work"] = {"id": work_id, "title": plain(title, 200), "choice": choice, **({"option": option} if option else {})}
    st.agent("main").pop("view", None)
    return lines


# ---- saying it back ------------------------------------------------------------------------

def read_heard(copy_dir, agent_id: str, version_id: str, hid: str) -> bool:
    """Whether the Agent has heard the version, through Relate's read-only server."""
    from . import sorting
    from .pagedata import ReadOnlyConnection
    conn = ReadOnlyConnection(Path(copy_dir) / "graph")
    try:
        return bool(sorting.run(conn, HEARD_QUERY, {"a": agent_id, "h": hid, "v": version_id}))
    finally:
        conn.close()


# the one question both paths ask: a Heard item the Agent HEARD that is OF the version
HEARD_QUERY = ("MATCH (a:Agent {id: $a})-[:HEARD]->(h:Heard {id: $h})-[:OF]->(v:Version {id: $v}) "
               "RETURN h.id AS id")


def say_back(copy_dir, version: str, line: str, folder=None, session: str | None = None,
             clash: bool = False, options=None, st=None) -> list[str]:
    """Record this session's Agent's own line about a version it has heard: a SaidBack item, the
    SAID link from the Agent and the OF link to the version. Returns the plain lines to print;
    raises HooksError when nothing was recorded. Nothing is noted when the gatekeeper is down. With `clash`
    the raise follows (`questionhooks.record_raise`); `st` is the session's open state when the caller holds it."""
    text = said_line(line)
    if not text:
        raise HooksError("the line is empty, so no line was recorded")
    ways = _raise_ways(clash, options)
    if len(text) > SAID_MAX:
        raise HooksError(f"the line is {len(text)} characters, longer than the {SAID_MAX} allowed, so no line was recorded")
    base, session = find_session(folder, session, "the line", strict=True)
    copy = Path(copy_dir)
    name = client.copy_name(copy)
    if name is None:
        raise HooksError(f"{copy} is not a copy folder")
    agent = agent_item_id(name, session)
    hid, sid = heard_item_id(name, agent, version), said_item_id(name, agent, version)
    gate = Gate(copy)
    down = "The gatekeeper is not running, so the line was not recorded."
    try:
        answer = gate.call({"op": "heard", "agent": agent, "version": version})
        if gate.down:
            raise HooksError(down)
        if answer is not None and not answer.get("ok") and UNKNOWN_OP in str(answer.get("error")):
            restart_note()
            heard = read_heard(copy, agent, version, hid)
        elif answer is None or not answer.get("ok"):
            raise HooksError(f"the gatekeeper could not look for what this helper heard: {(answer or {}).get('error')}")
        else:
            heard = bool(answer.get("heard"))
        if not heard:
            raise HooksError(f"This helper has not heard {version}, so no line was recorded for it.")
        work = _raise_ready(clash, copy, base, session, st)
        steps = (lambda: gate.submit({"action": "add_item", "kind": "SaidBack", "item_id": sid,
                                      "fields": {"line": text}}, note=False),
                 lambda: gate.submit({"action": "add_link", "link": "SAID", "from_id": agent, "to_id": sid}, note=False),
                 lambda: gate.submit({"action": "add_link", "link": "OF", "from_id": sid, "to_id": version}, note=False))
        item_there, made = False, []  # the item was there already; the links this run made
        for n, step in enumerate(steps):
            outcome = step()
            if outcome is None:
                raise HooksError(down if n == 0 else
                                 "the gatekeeper stopped answering part way, so the line may be only partly recorded; nothing was noted. "
                                 "Run the command again to finish it")
            if outcome.get("outcome") == "accepted":
                if n:
                    made.append(("SAID", "OF")[n - 1])
            elif n == 0 and "taken" in str(outcome.get("reason")):
                item_there = True  # an earlier run made the item; the links are made below if missing
                if clash:
                    _same_line(copy, sid, text, version)
            elif not (n and settled(outcome)):  # a link that is already there counts as done
                raise HooksError(f"the gatekeeper did not take the line: {outcome.get('headline')}: {outcome.get('reason')}")
        if item_there and not made and not clash:
            raise HooksError(f"A line for {version} is already recorded for this helper; it stays as it was.")
        if clash:
            said = ([f'Recorded for {version}: "{text}" (3 of 3 steps accepted)'] if not item_there else
                    [f"Finished the line for {version} that was only partly recorded: the {' and '.join(made)} link "
                     "was missing and is made now; the line already there stays as it was"] if made else [])
            return said + _record_raise(gate, copy, name, agent, sid, version, ways, work, down)
        if item_there:
            return [f"Finished the line for {version} that was only partly recorded: the {' and '.join(made)} link "
                    "was missing and is made now; the line already there stays as it was"]
    except Abandon:
        raise HooksError("the gatekeeper was asked but did not answer in time; the line may or may not be "
                         "recorded, and nothing was noted. Check again before asking twice") from None
    return [f'Recorded for {version}: "{text}" (3 of 3 steps accepted)']


def _same_line(copy, said_id: str, text: str, version: str) -> None:
    """With `clash` and a line already recorded: refuse, before anything more is recorded, a line that differs."""
    from . import questionhooks
    try:
        questionhooks.check_same_line(copy, said_id, text, version)
    except questionhooks.RaiseError as e:
        raise HooksError(str(e)) from None


def _raise_ways(clash: bool, options) -> list[str]:
    """The cleaned ways of a raise (`questionhooks.clean_options`), checked before anything is recorded."""
    from . import questionhooks
    try:
        return questionhooks.clean_options(clash, options)
    except questionhooks.RaiseError as e:
        raise HooksError(str(e)) from None


def _raise_ready(clash: bool, copy, base, session: str, st) -> str | None:
    """With `clash`: refuse, naming what is missing, when the copy or the slip cannot take a raise; the
    id of this session's Work (None when it has no task). Without it, None."""
    if not clash:
        return None
    from . import questionhooks
    work = questionhooks.session_work(base, session, st)
    try:
        questionhooks.check_raise(copy, work is not None)
    except questionhooks.RaiseError as e:
        raise HooksError(str(e)) from None
    return work


def _record_raise(gate, copy, name: str, agent: str, said_id: str, version: str, ways: list[str], work, down: str) -> list[str]:
    from . import questionhooks
    try:
        return questionhooks.record_raise(gate, copy, name, agent, said_id, version, ways, work, down)
    except questionhooks.RaiseError as e:
        raise HooksError(str(e)) from None


# ---- the hook entries in each working folder's settings file -------------------------------

def worktrees(folder) -> list[Path]:
    """Every working folder of the repo that holds `folder` (just `folder` when it is no repo)."""
    folder = Path(folder).resolve()
    try:
        out = subprocess.run(["git", "-C", str(folder), "worktree", "list", "--porcelain"],
                             capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return [folder]
    found = [Path(line[len("worktree "):]) for line in out.splitlines() if line.startswith("worktree ")]
    found = [p.resolve() for p in found if p.is_dir()]
    return found or [folder]


def exclude_file(folder) -> Path | None:
    try:
        out = subprocess.run(["git", "-C", str(folder), "rev-parse", "--path-format=absolute", "--git-path",
                              "info/exclude"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return Path(out) if out else None


def read_settings(path: Path) -> tuple[dict, str | None]:
    if not path.exists():
        return {}, None
    text = path.read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except ValueError:
        raise HooksError(f"{path} is not valid JSON; nothing was changed") from None
    if not isinstance(data, dict):
        raise HooksError(f"{path} is not a JSON object; nothing was changed")
    if not isinstance(data.get("hooks", {}), dict):
        raise HooksError(f"{path} has a hooks entry that is not an object; nothing was changed")
    return data, text


def detect_format(text: str | None) -> tuple:
    """The indent (a number of spaces, a tab, or None for a one-line file) and whether the file
    ended with a newline, so a rewrite keeps the file's own look. A new file gets 2 and a newline."""
    if text is None or text.strip() in ("", "{}"):
        return 2, True if text is None else text.endswith("\n")
    m = re.search(r"\n([ \t]+)\S", text)
    indent = None if m is None else ("\t" if m.group(1).startswith("\t") else len(m.group(1)))
    return indent, text.endswith("\n")


def write_settings(path: Path, data: dict, text: str | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    indent, newline = detect_format(text)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=indent) + ("\n" if newline else ""))
    os.replace(tmp, path)


def is_ours(handler) -> bool:
    return isinstance(handler, dict) and RUN_MARK in str(handler.get("command", ""))


def strip_ours(hooks: dict, copy_dir: str | None = None) -> int:
    """Remove this program's handlers from a `hooks` object, leaving every other handler, group
    and event as it was. Returns how many handlers went."""
    removed = 0
    for event in list(hooks):
        groups = hooks[event]
        if not isinstance(groups, list):
            continue
        changed = False
        for group in list(groups):
            handlers = group.get("hooks") if isinstance(group, dict) else None
            if not isinstance(handlers, list):
                continue
            keep = [h for h in handlers if not (is_ours(h) and (copy_dir is None or f"--copy {shlex.quote(copy_dir)} " in h["command"]))]
            if len(keep) != len(handlers):
                removed += len(handlers) - len(keep)
                changed = True
                if keep:
                    group["hooks"] = keep
                else:
                    groups.remove(group)
        if changed and not groups:
            del hooks[event]  # only an event whose last group we took out; another's empty list stays
    return removed


def install_one(folder: Path, copy_dir, person: str, mode: str) -> str:
    path = folder / SETTINGS
    data, text = read_settings(path)
    marker = folder / STATE_DIR / "install.json"
    if not marker.exists():  # whether the file had a hooks entry before we came, so uninstall can tell
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"had_hooks_entry": "hooks" in data}), encoding="utf-8")
    hooks = data.setdefault("hooks", {})
    strip_ours(hooks)
    command = hook_command(copy_dir, mode, person)
    for event in EVENTS:
        if event == "PreToolUse" and mode != "stop":
            continue
        group = {"matcher": "*", "hooks": [{"type": "command", "command": command, "timeout": HOOK_TIMEOUT}]}
        if event in ("SessionStart", "UserPromptSubmit"):
            group = {"hooks": group["hooks"]}
        hooks.setdefault(event, []).append(group)
    write_settings(path, data, text)
    add_excludes(folder, EXCLUDES)
    return f"{folder}: hooks installed ({mode} mode)"


def add_excludes(folder: Path, lines) -> None:
    ex = exclude_file(folder)
    if ex is not None:
        ex.parent.mkdir(parents=True, exist_ok=True)
        have = ex.read_text(encoding="utf-8").splitlines() if ex.exists() else []
        add = [line for line in lines if line not in have]
        if add:
            with open(ex, "a", encoding="utf-8") as f:
                if have and not ex.read_text(encoding="utf-8").endswith("\n"):
                    f.write("\n")
                f.write("\n".join(add) + "\n")


def tracked(folder: Path, rel: Path) -> bool:
    """Whether git tracks this file in this working folder."""
    try:
        return subprocess.run(["git", "-C", str(folder), "ls-files", "--error-unmatch", str(rel)],
                              capture_output=True, text=True).returncode == 0
    except OSError:
        return False


def install_codex_one(folder: Path, copy_dir, person: str, mode: str) -> list[str]:
    """Our entries in `FOLDER/.codex/hooks.json`, merged the way the Claude Code settings are: no
    matcher on any group (Codex runs them for every call)."""
    path = folder / CODEX_SETTINGS
    data, text = read_settings(path)
    marker = folder / CODEX_STATE_DIR / "install.json"
    if not marker.exists():
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"had_hooks_entry": "hooks" in data}), encoding="utf-8")
    hooks = data.setdefault("hooks", {})
    strip_ours(hooks)
    command = hook_command(copy_dir, mode, person, CODEX_TOOL)
    for event in CODEX_EVENTS:  # PreToolUse in every mode: it runs the helper's claim and say-back
        hooks.setdefault(event, []).append(
            {"hooks": [{"type": "command", "command": command, "timeout": HOOK_TIMEOUT}]})
    write_settings(path, data, text)
    add_excludes(folder, CODEX_EXCLUDES)
    lines = [f"{folder}: Codex hooks installed ({mode} mode)"]
    if tracked(folder, CODEX_SETTINGS):
        lines.append(f"{folder}: {CODEX_SETTINGS} is tracked by git here, so our entries will show in `git status` there")
    return lines


def uninstall_one(folder: Path, settings: Path = SETTINGS, state_dir: Path = STATE_DIR) -> str:
    """Take out our entries and nothing else. The file is never deleted, an entry or an empty list
    that is not ours is never touched, and the file keeps its own indentation."""
    path = folder / settings
    if not path.exists():
        return f"{folder}: no settings file; nothing to remove"
    data, text = read_settings(path)
    hooks = data.get("hooks", {})
    removed = strip_ours(hooks)
    if removed:
        had = True
        with contextlib.suppress(OSError, ValueError):
            had = json.loads((folder / state_dir / "install.json").read_text(encoding="utf-8"))["had_hooks_entry"]
        if not hooks and not had:
            del data["hooks"]  # we made the entry, so it goes with our last handler
        write_settings(path, data, text)
        (folder / state_dir / "install.json").unlink(missing_ok=True)
    return f"{folder}: removed {removed} hook entries" if removed else f"{folder}: no hook entries of ours"


def parse_entry(handler: dict) -> dict:
    """The copy, mode and person a hook command of ours was installed with."""
    try:
        words = shlex.split(handler["command"])
    except ValueError:
        return {}
    out = {}
    for flag in ("--copy", "--mode", "--person"):
        if flag in words and words.index(flag) + 1 < len(words):
            out[flag[2:]] = words[words.index(flag) + 1]
    return out


def status_in(folder: Path, settings: Path) -> dict:
    try:
        data, _ = read_settings(folder / settings)
    except HooksError:
        return {"folder": str(folder), "installed": False, "problem": "its settings file cannot be read"}
    found = [h for groups in data.get("hooks", {}).values() if isinstance(groups, list)
             for g in groups if isinstance(g, dict) for h in g.get("hooks", []) if is_ours(h)]
    if not found:
        return {"folder": str(folder), "installed": False}
    return {"folder": str(folder), "installed": True, **parse_entry(found[0]), "entries": len(found)}


def status_of(folder: Path) -> dict:
    """The Claude Code entries' status (the keys it has always had) and, under `codex`, the same
    for `.codex/hooks.json`."""
    row = status_in(folder, SETTINGS)
    row["codex"] = {k: v for k, v in status_in(folder, CODEX_SETTINGS).items() if k != "folder"}
    return row


# ---- the command line ----------------------------------------------------------------------

def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog=f"python -m {MODULE}")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="one hook moment, the hook's JSON on stdin")
    r.add_argument("--copy", required=True)
    r.add_argument("--mode", choices=MODES, required=True)
    r.add_argument("--person", default="")
    r.add_argument("--program", choices=PROGRAMS, default=TOOL)
    c = sub.add_parser("claim", help="take a task: a Work that serves a part")
    c.add_argument("--copy", required=True)
    only = c.add_mutually_exclusive_group(required=True)
    only.add_argument("--choice")
    only.add_argument("--option", help="an option of an open question, instead of a part")
    c.add_argument("--session")
    c.add_argument("--folder")
    c.add_argument("title")
    sb = sub.add_parser("say-back", help="record this helper's own line about a version it has heard")
    sb.add_argument("--copy", required=True)
    sb.add_argument("--version", required=True)
    sb.add_argument("--session")
    sb.add_argument("--folder")
    sb.add_argument("--clash", action="store_true", help="also raise a clash: this change clashes with this helper's work")
    sb.add_argument("--option", action="append", help="a way the team could go (up to 3, with --clash)")
    sb.add_argument("line")
    from . import research
    research.add_arguments(sub)
    i = sub.add_parser("install", help="write the hook entries into each working folder of the repo")
    i.add_argument("folder")
    i.add_argument("--copy", required=True)
    i.add_argument("--person", required=True)
    i.add_argument("--mode", choices=MODES, required=True)
    i.add_argument("--codex", action="store_true", help="also write the entries into .codex/hooks.json")
    u = sub.add_parser("uninstall", help="remove this program's entries only")
    u.add_argument("folder")
    s = sub.add_parser("status", help="which working folders of the repo have the hooks")
    s.add_argument("folder")
    args = p.parse_args(argv)
    if args.cmd == "run":
        try:
            out = run_hook(args.copy, args.mode, args.person, sys.stdin.read(), args.program)
            if out:
                print(json.dumps(out))
        except BaseException as e:  # a hook never fails the work, whatever happens
            print(f"hooks: {type(e).__name__}", file=sys.stderr)
        return 0
    if args.cmd in ("note", "note-link"):
        return research.run_command(args)
    try:
        if args.cmd == "claim":
            for line in claim(args.copy, args.choice or args.option, args.title, args.folder, args.session, args.option):
                print(line)
            return 0
        if args.cmd == "say-back":
            for out_line in say_back(args.copy, args.version, args.line, args.folder, args.session,
                                      args.clash, args.option):
                print(out_line)
            return 0
        folders = worktrees(args.folder)
        if args.cmd == "install":
            if not (Path(args.copy) / "copy.toml").is_file():
                raise HooksError(f"{args.copy} is not a copy folder")
            for f in folders:
                read_settings(f / SETTINGS)  # refuse before changing anything
                if args.codex:
                    read_settings(f / CODEX_SETTINGS)
            for f in folders:
                print(install_one(f, Path(args.copy).resolve(), args.person, args.mode))
                if args.codex:
                    for line in install_codex_one(f, Path(args.copy).resolve(), args.person, args.mode):
                        print(line)
            print(f"installed in {len(folders)} of {len(folders)} working folders")
            if args.codex:
                print(CODEX_APPROVE)
        elif args.cmd == "uninstall":
            for f in folders:
                read_settings(f / SETTINGS)
            for f in folders:
                print(uninstall_one(f))
                if (f / CODEX_SETTINGS).exists():
                    try:
                        print("Codex " + uninstall_one(f, CODEX_SETTINGS, CODEX_STATE_DIR))
                    except HooksError as e:  # a file that cannot be read is not known to hold ours: leave it
                        print(f"Codex {f}: {e}")
            print(f"checked {len(folders)} of {len(folders)} working folders")
        else:
            rows = [status_of(f) for f in folders]
            for row in rows:
                if row["installed"]:
                    print(f"{row['folder']}: hooks installed ({row.get('mode')} mode, copy {row.get('copy')}, "
                          f"person {row.get('person')}, {row['entries']} entries)")
                else:
                    print(f"{row['folder']}: no hooks" + (f" ({row['problem']})" if row.get("problem") else ""))
            for row in rows:
                cx = row["codex"]
                if cx["installed"]:
                    print(f"{row['folder']}: Codex hooks installed ({cx.get('mode')} mode, copy {cx.get('copy')}, "
                          f"person {cx.get('person')}, {cx['entries']} entries)")
            print(f"{sum(1 for r_ in rows if r_['installed'])} of {len(rows)} working folders have the hooks")
            print(f"Codex: {sum(1 for r_ in rows if r_['codex']['installed'])} of {len(rows)} working folders have the hooks")
        return 0
    except HooksError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
