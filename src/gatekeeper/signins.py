"""Sign-ins: more than one sign-in of a tool per person per laptop (switch `work_list`, docs/work-list.md).

Room is read and handed out per sign-in, not per laptop and tool: two Claude Code sign-ins on one Mac and a Codex
sign-in beside them are three rows. A person names each sign-in with a label ("personal", "school") and says which
folder the tool keeps that sign-in in (Claude Code's `CLAUDE_CONFIG_DIR`, Codex's `CODEX_HOME`, OpenCode's data folder).

What lives where:
- The laptop's own signins file, `<kit home>/signins.json` (mode 600, never synced, never committed): a list of
  `{"tool", "label", "folder", "helpers", "stop_new_at", "give_back_at", "starts"}` (`helpers`: how many helpers may run
  under it at once, 1 to 8, default 1; the three lines of switch `signin_lines` are in "Lines per sign-in" of
  docs/work-list.md, defaults 85, 95 and 2).
  Only this laptop ever reads a folder.
- The plan: one `SignIn` item per sign-in (`tool`, `label`, `at`; id `signin-<copy>-<16 hex>` from `signin_id`), the
  link `RUNS_UNDER` from each helper's Agent to the sign-in it runs under, `READ_ROOM` from the SignIn to each of its
  `Room` readings, and `TO_SIGNIN` from a Handout to the sign-in it hands the part to. No token, key or path.

A label is the person's own name for a sign-in, never read from a token or key. A helper finds its sign-in by the
tool's folder in its own environment (`folder_of`) matched against the signins file; a helper whose folder is not in
the file runs under no named sign-in, and the laptop counts as one taker as before.

This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES` from here.
Everything else is imported inside the functions that need it."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

KIND = "SignIn"
FIELDS = ("tool", "label", "at")
TOOLS = ("claude", "codex", "opencode")
LABEL_MAX = 40
LABEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,39}")
FILE_NAME = "signins.json"

# the slip lines the laptop's helper needs: the SignIn item, a helper running under it, its room readings, and a
# Handout naming it
SLIP_LINES = (
    f"add {KIND} ({', '.join(FIELDS)})",
    f"link Agent RUNS_UNDER {KIND}",
    f"link {KIND} READ_ROOM Room",
    f"link Handout TO_SIGNIN {KIND}")

# the environment variable each tool reads its sign-in's folder from, and the folder it uses without one (under HOME)
FOLDER_ENV = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME", "opencode": "OPENCODE_DATA_DIR"}
DEFAULT_FOLDER = {"claude": ".claude", "codex": ".codex", "opencode": ".local/share/opencode"}

BAD_LABEL = ("A sign-in's label is 1 to 40 letters, digits, spaces, dots, hyphens or underscores, "   # stand-in words (picks page)
             "starting with a letter or digit.")
BAD_TOOL = "A sign-in's tool is claude, codex or opencode."   # stand-in words (picks page)
NOT_THERE = "This laptop has no {tool} sign-in called {label}."   # stand-in words (picks page)
TWICE = "This laptop already has a sign-in with that tool and label."   # stand-in words (picks page)
OFF = "Sign-ins are switched off here (the switch work_list in src/gatekeeper/app/switches.json)."   # stand-in words (picks page)
NO_KINDS = "This copy's kinds have no sign-ins yet; ./start offers the upgrade."   # stand-in words (picks page)
NO_SLIP = "This laptop's helper slip does not allow sign-ins yet; ./start offers a newer one."   # stand-in words (picks page)
NOT_UP = "The gatekeeper is not running, so nothing was recorded."   # stand-in words (picks page)
BAD_HELPERS = "A sign-in's helpers is a whole number from 1 to 8."   # stand-in words (picks page)
BAD_FOLDER = "A sign-in's folder is the full path of a folder that exists."   # stand-in words (picks page)
BAD_READING = "A reading is room, near or unknown, and what is left is digits from 0 to 100 or nothing."   # stand-in words (picks page)
BAD_STOP_NEW = "A sign-in's stop-new line is a whole number from 1 to 100, below its give-back line."   # stand-in words (picks page)
BAD_GIVE_BACK = "A sign-in's give-back line is a whole number from 1 to 100, above its stop-new line."   # stand-in words (picks page)
BAD_STARTS = "A sign-in's starts is a whole number from 1 to 8."   # stand-in words (picks page)
NO_READING_LINE = ("{tool} {label} has no room reading, so its lines do not apply; "   # stand-in words (picks page)
                   "the run's cap holds it instead.")
LINES_OFF = "The sign-in lines are switched off (switch signin_lines), so nothing was changed."   # stand-in words (picks page)
HELPERS_MAX = 8
STARTS_MAX = 8
STOP_NEW_AT = 85
GIVE_BACK_AT = 95
STARTS = 2
STAGGER_MINUTES = 10


class SignInError(Exception):
    """A plain reason a sign-in cannot be added, read or recorded."""


def signin_id(copy: str, tool: str, label: str) -> str:
    """The SignIn's id: `signin-<copy>-<first 16 hex of sha256("<tool>\\n<label>")>`, so the same sign-in is the same
    item on every run and the laptop is in the id."""
    digest = hashlib.sha256(f"{tool}\n{label}".encode()).hexdigest()[:16]
    return f"signin-{copy}-{digest}"


def laptop_of(signin: str) -> str | None:
    """The copy name a SignIn's id carries, or None for an id that is not one."""
    m = re.fullmatch(r"signin-(.+)-[0-9a-f]{16}", signin or "")
    return m.group(1) if m else None


def check_label(label) -> str:
    """The label trimmed, or SignInError(BAD_LABEL)."""
    if not isinstance(label, str) or not LABEL_RE.fullmatch(label.strip()):
        raise SignInError(BAD_LABEL)
    return label.strip()


def _entry(tool, label, folder, helpers, n=None, path=None, stop_new_at=STOP_NEW_AT, give_back_at=GIVE_BACK_AT,
           starts=STARTS) -> dict:
    where = f"Entry {n} of {FILE_NAME}: " if n else ""   # stand-in words (picks page)
    try:
        if tool not in TOOLS:
            raise SignInError(BAD_TOOL)
        label = check_label(label)
        if not isinstance(folder, str) or not os.path.isabs(folder):
            raise SignInError(BAD_FOLDER)
        if isinstance(helpers, bool) or not isinstance(helpers, int) or not 1 <= helpers <= HELPERS_MAX:
            raise SignInError(BAD_HELPERS)
        if isinstance(stop_new_at, bool) or not isinstance(stop_new_at, int):
            raise SignInError(BAD_STOP_NEW)
        if isinstance(give_back_at, bool) or not isinstance(give_back_at, int):
            raise SignInError(BAD_GIVE_BACK)
        if not 1 <= stop_new_at < give_back_at <= 100:
            raise SignInError(BAD_STOP_NEW if not 1 <= stop_new_at < 100 or stop_new_at >= give_back_at else BAD_GIVE_BACK)
        if isinstance(starts, bool) or not isinstance(starts, int) or not 1 <= starts <= STARTS_MAX:
            raise SignInError(BAD_STARTS)
    except SignInError as e:
        raise SignInError(where + str(e)) from None
    return {"tool": tool, "label": label, "folder": folder, "helpers": helpers, "stop_new_at": stop_new_at,
            "give_back_at": give_back_at, "starts": starts}


def _write(home, entries: list) -> None:
    """The file written whole, atomically, mode 600 (a private temporary file next to it, then a rename)."""
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    tmp = home / f".{FILE_NAME}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(entries, indent=2) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, home / FILE_NAME)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def load(home) -> list[dict]:
    """The laptop's sign-ins from `<home>/signins.json`, each `{"tool", "label", "folder", "helpers", "stop_new_at",
    "give_back_at", "starts"}` (`helpers` 1, the lines 85 and 95 and `starts` 2 when the entry has none); [] when there is no file.
    A file that cannot be read or has a bad entry raises SignInError with one plain line (nothing is guessed) that names
    the file as `signins.json`, never the folder it is in: the line reaches a run's notes and summary."""
    path = Path(home) / FILE_NAME
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as e:
        raise SignInError(f"{FILE_NAME} cannot be read ({type(e).__name__}).") from None   # stand-in words (picks page)
    try:
        found = json.loads(text)
    except ValueError:
        raise SignInError(f"{FILE_NAME} is not JSON, so no sign-in was read.") from None   # stand-in words (picks page)
    if not isinstance(found, list):
        raise SignInError(f"{FILE_NAME} is not a list, so no sign-in was read.")   # stand-in words (picks page)
    out, seen = [], set()
    for n, e in enumerate(found, 1):
        if not isinstance(e, dict):
            raise SignInError(f"Entry {n} of {FILE_NAME} is not an object.")   # stand-in words (picks page)
        entry = _entry(e.get("tool"), e.get("label"), e.get("folder"), e.get("helpers", 1), n, path,
                       e.get("stop_new_at", STOP_NEW_AT), e.get("give_back_at", GIVE_BACK_AT), e.get("starts", STARTS))
        if (entry["tool"], entry["label"]) in seen:
            raise SignInError(f"Entry {n} of {FILE_NAME} repeats a tool and label.")   # stand-in words (picks page)
        seen.add((entry["tool"], entry["label"]))
        out.append(entry)
    return out


def add(home, tool: str, label: str, folder: str, helpers: int = 1, *, stop_new_at: int = STOP_NEW_AT,
        give_back_at: int = GIVE_BACK_AT, starts: int = STARTS) -> dict:
    """Add one sign-in to the laptop's file (written atomically, mode 600). The folder must be an absolute path to a
    folder that exists. Refuses a bad tool or label, or one already there (`TWICE`)."""
    entry = _entry(tool, label, folder, helpers, stop_new_at=stop_new_at, give_back_at=give_back_at, starts=starts)
    if not Path(entry["folder"]).is_dir():
        raise SignInError(BAD_FOLDER)
    entries = load(home)
    if any(e["tool"] == entry["tool"] and e["label"] == entry["label"] for e in entries):
        raise SignInError(TWICE)
    _write(home, [*entries, entry])
    return entry


def change(home, tool: str, label: str, *, stop_new_at=None, give_back_at=None, starts=None) -> dict:
    """Change the lines of one sign-in already in the file (written atomically like `add`); a value left None stays as
    it is. Refuses a sign-in that is not there (`NOT_THERE`) and a value `add` would refuse."""
    entries = load(home)
    label = label.strip() if isinstance(label, str) else label
    for n, e in enumerate(entries):
        if e["tool"] == tool and e["label"] == label:
            new = _entry(e["tool"], e["label"], e["folder"], e["helpers"],
                         stop_new_at=e["stop_new_at"] if stop_new_at is None else stop_new_at,
                         give_back_at=e["give_back_at"] if give_back_at is None else give_back_at,
                         starts=e["starts"] if starts is None else starts)
            entries[n] = new
            _write(home, entries)
            return new
    raise SignInError(NOT_THERE.format(tool=tool, label=label))


def lines_on(copy_dir) -> bool:
    """Whether switches `signin_lines` and `work_list` are both on for this copy."""
    from . import switches
    return switches.is_on("signin_lines", copy_dir) and switches.is_on("work_list", copy_dir)


def readings_on(copy_dir) -> bool:
    """Whether the lines are on and `room` is on too (without readings the lines do not apply)."""
    from . import switches
    return lines_on(copy_dir) and switches.is_on("room", copy_dir)


def transcripts(project, config_dir=None) -> list[str]:
    """A project's Claude Code transcript folders (`<Claude config dir, CLAUDE_CONFIG_DIR or ~/.claude>/projects/
    <the project folder's path with every character that is not a letter or digit as a hyphen>`, and the same name
    with more after it, which are its worktrees). `project` None: the working folder as `hooks.find_folder` finds it.
    Folder paths only; none is read."""
    import glob
    from . import hooks
    folder = project or hooks.find_folder(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    if folder is None:
        return []
    base = Path(config_dir or os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser() / "projects"
    name = re.sub(r"[^A-Za-z0-9]", "-", str(folder))
    return [str(p) for p in sorted(base.glob(glob.escape(name) + "*")) if p.is_dir()]


def read_now(entry: dict, copy_dir, project, now, only_claude: bool, transcripts_of=None) -> dict:
    """One sign-in's precise local reading (`room.read_claude` / `room.read_codex` shape: `reading`, `left`, ...), the
    one `up` takes. Claude Code reads the copy's status file only when `only_claude` (this laptop has one Claude
    sign-in), else a status path that is not there, with the transcripts of the entry's folder (`transcripts_of(folder)`
    when given, else `transcripts(project, folder)`); Codex reads its rollouts; OpenCode and anything that fails read
    `unknown`. Never raises."""
    from . import room
    unknown = {"tool": entry.get("tool"), "reading": "unknown", "left": None, "at": None, "resets_at": None}
    try:
        if entry["tool"] == "claude":
            status = room.status_file(Path(copy_dir)) if only_claude else Path(entry["folder"]) / ".no-status-file"
            dirs = transcripts_of(entry["folder"]) if transcripts_of else transcripts(project, entry["folder"])
            return room.read_claude(status, dirs, now) or unknown
        if entry["tool"] == "codex":
            return room.read_codex(entry["folder"], now) or unknown
    except Exception:
        pass
    return unknown


def line_state(reading: dict, entry: dict) -> str:
    """`unknown` when the reading is unknown or has no `left`; else, with used = 100 - left, `give_back` at or above the
    entry's `give_back_at`, `stop_new` at or above its `stop_new_at`, else `room`. Pure."""
    left = reading.get("left") if isinstance(reading, dict) else None
    if reading.get("reading") == "unknown" or left is None:
        return "unknown"
    used = 100 - left
    if used >= entry.get("give_back_at", GIVE_BACK_AT):
        return "give_back"
    if used >= entry.get("stop_new_at", STOP_NEW_AT):
        return "stop_new"
    return "room"


def lines_text(entry: dict) -> str:
    """One sign-in's lines in words."""
    return f"takes nothing new at {entry.get('stop_new_at', STOP_NEW_AT)}%, gives back at {entry.get('give_back_at', GIVE_BACK_AT)}%"   # stand-in words (picks page)


def drop(home, tool: str, label: str) -> bool:
    """Remove one sign-in from the file; False when it was not there."""
    entries = load(home)
    left = [e for e in entries if not (e["tool"] == tool and e["label"] == (label.strip() if isinstance(label, str) else label))]
    if len(left) == len(entries):
        return False
    _write(home, left)
    return True


def folder_of(tool: str, environ=None) -> str:
    """The folder `tool` uses in this environment: its `FOLDER_ENV` variable when set, else `DEFAULT_FOLDER` under HOME,
    as an absolute path with `~` expanded and the path resolved."""
    if tool not in FOLDER_ENV:
        raise SignInError(BAD_TOOL)
    env = os.environ if environ is None else environ
    home = env.get("HOME") or str(Path.home())
    value = env.get(FOLDER_ENV[tool])
    if value:
        if value == "~" or value.startswith("~/"):
            value = home + value[1:]
        base = Path(value)
    else:
        base = Path(home) / DEFAULT_FOLDER[tool]
    return str(base.resolve())


def find(home, tool: str, environ=None) -> dict | None:
    """The laptop's sign-in this environment runs under: the entry of `load(home)` for `tool` whose folder resolves to
    `folder_of(tool, environ)`, else None."""
    want = folder_of(tool, environ)
    for e in load(home):
        if e["tool"] == tool and str(Path(e["folder"]).resolve()) == want:
            return e
    return None


def environ_for(entry: dict) -> dict:
    """The environment a helper started under `entry` needs: `{FOLDER_ENV[tool]: folder}`."""
    return {FOLDER_ENV[entry["tool"]]: entry["folder"]}


def kinds_allow(kinds) -> bool:
    """Whether the kinds in force hold `SignIn` with its fields and `RUNS_UNDER`, `READ_ROOM` (SignIn-Room) and
    `TO_SIGNIN`."""
    return (KIND in kinds.fields and set(FIELDS) <= set(kinds.fields[KIND]) and "Room" in kinds.fields
            and ("Agent", KIND) in kinds.links.get("RUNS_UNDER", ())
            and (KIND, "Room") in kinds.links.get("READ_ROOM", ())
            and ("Handout", KIND) in kinds.links.get("TO_SIGNIN", ()))


def ensure(copy_dir, tool: str, label: str) -> str:
    """Make sure the SignIn item for this laptop's `tool`/`label` is in the plan (written through the running
    gatekeeper as the laptop's helper when missing; an item that is there already counts as done). Returns its id.
    Raises SignInError, one plain line, when it cannot (kinds, slip, gatekeeper down, bad label)."""
    tool = tool if tool in TOOLS else _bad(BAD_TOOL)
    label = check_label(label)
    ctx, copy, name = _gate(copy_dir, SLIP_LINES)
    sid = signin_id(name, tool, label)
    if sid in _known(copy):
        return sid
    from . import research
    step = ("signin", {"action": "add_item", "kind": KIND, "item_id": sid, "fields": {"tool": tool, "label": label}})
    _send(ctx, [step], True, "sign-in")
    return sid


def record_room(copy_dir, signin: str, reading: str, left) -> str | None:
    """Record one coarse reading of a sign-in of this laptop: a `Room` item (`tool` the sign-in's, `reading`, `left` as
    digits or "") and `signin READ_ROOM room`, through the gatekeeper as the laptop's helper, only when it differs from
    the sign-in's newest reading in the plan. Returns the Room's id, or None when nothing changed. Raises SignInError."""
    from . import actions, research, room
    if reading not in room.READINGS:
        raise SignInError(BAD_READING)
    if left is None or left == "":
        digits = ""
    elif isinstance(left, bool) or not (isinstance(left, int) or (isinstance(left, str) and left.isdigit())) or not 0 <= int(left) <= 100:
        raise SignInError(BAD_READING)
    else:
        digits = str(int(left))
    ctx, copy, name = _gate(copy_dir, SLIP_LINES + room.SLIP_LINES)
    if laptop_of(signin) != name:
        raise SignInError(f"{signin} is not a sign-in of this laptop, so no reading was recorded.")   # stand-in words (picks page)
    mine = [r for r in _read(copy, rows) if r["id"] == signin]
    if not mine:
        raise SignInError(f"{signin} is not in the plan yet, so no reading was recorded.")   # stand-in words (picks page)
    newest = mine[0]
    if newest["at"] is not None and newest["reading"] == reading and ("" if newest["left"] is None else str(newest["left"])) == digits:
        return None
    rid = actions.new_item_id(room.KIND, name)
    steps = [("room", {"action": "add_item", "kind": room.KIND, "item_id": rid,
                       "fields": {"tool": newest["tool"], "reading": reading, "left": digits}}),
             research._link_step(room.LINK, signin, rid)]
    _send(ctx, steps, True, "reading")
    return rid


def runs_under(copy_dir, agent: str, signin: str) -> None:
    """Record `agent RUNS_UNDER signin` through the gatekeeper (a link that is there already counts as done)."""
    from . import research
    ctx, copy, name = _gate(copy_dir, SLIP_LINES)
    if laptop_of(signin) != name:
        raise SignInError(f"{signin} is not a sign-in of this laptop, so nothing was recorded.")   # stand-in words (picks page)
    _send(ctx, [research._link_step("RUNS_UNDER", agent, signin)], False, "sign-in link")


READINGS = ("room", "near", "unknown")


def _s(value) -> str:
    return value if isinstance(value, str) else ""


def _bad(line):
    raise SignInError(line)


def _read(copy, fn):
    """`fn(data)` on a read-only `PageData` of the copy, closed after; a plain SignInError when it cannot be read."""
    from .pagedata import PageData, PageDataError
    try:
        data = PageData(copy)
    except PageDataError as e:
        raise SignInError(f"The plan could not be read ({e}), so nothing was recorded.") from None   # stand-in words (picks page)
    try:
        return fn(data)
    except PageDataError as e:
        raise SignInError(f"The plan could not be read ({e}), so nothing was recorded.") from None   # stand-in words (picks page)
    finally:
        data.close()


def _known(copy) -> set:
    return {r["id"] for r in _read(copy, rows)}


def _gate(copy_dir, lines):
    """The checks every record shares, in order: the switch, the copy, the kinds, the running gatekeeper and the laptop's
    helper slip holding `lines`. Returns (the gate context, the copy folder, the copy's name)."""
    from . import client, hooks, research, switches, talkrecords
    from .copy import Copy, load_slipbook
    copy = Path(copy_dir)
    if not switches.is_on("work_list", copy):
        raise SignInError(OFF)
    name = client.copy_name(copy)
    if name is None:
        raise SignInError(f"{copy} is not a copy folder")   # stand-in words (picks page)
    kinds = research._kinds_in_force(copy)
    if not kinds_allow(kinds):
        raise SignInError(NO_KINDS)
    ctx = talkrecords._Gate(copy)
    try:
        answer = ctx.gate.call({"op": "ping"})
    except hooks.Abandon:
        raise SignInError("The gatekeeper was asked but did not answer in time; nothing was recorded.") from None   # stand-in words (picks page)
    if ctx.gate.down or answer is None or not answer.get("ok"):
        raise SignInError(NOT_UP)
    helper = talkrecords._helper_name(copy)
    try:
        book, _ = load_slipbook(Copy.open(copy))
        slip = book.current(helper) if helper else None
    except Exception:
        slip = None
    if not talkrecords._slip_allows(slip, kinds, lines):
        raise SignInError(NO_SLIP)
    return ctx, copy, name


def _send(ctx, steps, item_step: bool, label: str) -> None:
    from . import research
    try:
        research._run(ctx, steps, item_step, label)
    except research.ResearchError as e:
        raise SignInError(str(e)) from None


SIGNINS = "MATCH (s:SignIn) RETURN s.id AS id, s.tool AS tool, s.label AS label, s.at AS at ORDER BY s.id"
RUNNING = "MATCH (a:Agent)-[:RUNS_UNDER]->(s:SignIn) RETURN a.id AS agent, s.id AS signin"
ROOMS = ("MATCH (s:SignIn)-[:READ_ROOM]->(r:Room) RETURN s.id AS signin, r.reading AS reading, r.left AS left, "
         "r.at AS at ORDER BY r.at DESC, r.id DESC")


def _kinds_of(data):
    """The kinds in force a `PageData` reads under (a stand-in with no `kinds` is read from its copy folder)."""
    kinds = getattr(data, "kinds", None)
    if kinds is not None:
        return kinds
    from . import research
    return research._kinds_in_force(Path(data.root))


def rows(data) -> list[dict]:
    """Every SignIn in the plan with its newest room reading: `{"id", "copy", "tool", "label", "reading", "left", "at"}`
    (`reading` "unknown" and `left` None when it has none; `at` the reading's time or None), sorted by copy, tool, label.
    [] when the kinds have no SignIn. Reads through `data`'s read-only connection."""
    if not kinds_allow(_kinds_of(data)):
        return []

    def ask():
        newest: dict[str, dict] = {}
        for r in data._rows(ROOMS):
            newest.setdefault(r["signin"], r)
        out = []
        for r in data._rows(SIGNINS):
            copy = laptop_of(r["id"])
            if copy is None:
                continue
            seen = newest.get(r["id"])
            left = seen["left"] if seen else None
            out.append({"id": r["id"], "copy": copy, "tool": _s(r["tool"]), "label": _s(r["label"]),
                        "reading": seen["reading"] if seen and seen["reading"] in READINGS else "unknown",
                        "left": int(left) if isinstance(left, str) and left.isdigit() else None,
                        "at": seen["at"] if seen else None})
        return sorted(out, key=lambda x: (x["copy"], x["tool"], x["label"]))
    return data._read(ask)


def agents(data) -> dict:
    """{Agent id: SignIn id} from `RUNS_UNDER` (an Agent with two, the larger SignIn id wins)."""
    if not kinds_allow(_kinds_of(data)):
        return {}
    out: dict[str, str] = {}
    for r in data._read(lambda: data._rows(RUNNING)):
        if r["agent"] not in out or r["signin"] > out[r["agent"]]:
            out[r["agent"]] = r["signin"]
    return out


def for_assign(signin_rows: list[dict]) -> dict:
    """`handout.assign`'s `laptops` input keyed by SignIn id: `{id: {"room", "left", "holds": [], "lent": False}}`, the
    reading from the row ("unknown"/None when none). Pure."""
    return {r["id"]: {"room": r.get("reading") if r.get("reading") in READINGS else "unknown",
                      "left": r.get("left") if r.get("reading") in READINGS else None, "holds": [], "lent": False}
            for r in signin_rows}


# ---- the command line ---------------------------------------------------------------------------

def main(argv=None) -> int:
    """`python -m gatekeeper.signins add|set|list|drop --home DIR ...`: the laptop's own signins file. Exit 0, or 1 with one
    `error:` line."""
    parser = argparse.ArgumentParser(prog="python -m gatekeeper.signins",
                                     description="The sign-ins of this laptop (docs/work-list.md).")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("add", "set", "list", "drop"):
        p = sub.add_parser(name)
        p.add_argument("--home", required=True, help="the kit home that holds signins.json")
        if name != "list":
            p.add_argument("--tool", required=True, choices=TOOLS)
            p.add_argument("--label", required=True)
        if name in ("add", "set"):
            for flag in ("--stop-new-at", "--give-back-at", "--starts"):
                p.add_argument(flag, type=int, default=None)
        if name == "add":
            p.add_argument("--folder", help="the tool's folder for this sign-in (default: the one this environment uses)")
            p.add_argument("--helpers", type=int, default=1)
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 1
    on = lines_on(None)   # no copy folder on the command line: the file and the environment decide
    try:
        if args.command == "list":
            entries = load(args.home)
            for e in entries:
                print(f"{e['tool']} {e['label']}: {e['folder']} ({e['helpers']} helpers{'; ' + lines_text(e) if on else ''})")   # stand-in words (picks page)
            if not entries:
                print("This laptop has no sign-ins.")   # stand-in words (picks page)
        elif args.command == "add":
            lines = {k: v for k, v in (("stop_new_at", args.stop_new_at), ("give_back_at", args.give_back_at),
                                       ("starts", args.starts)) if v is not None}
            e = add(args.home, args.tool, args.label, args.folder or folder_of(args.tool), args.helpers, **lines)
            print(f"Added {e['tool']} {e['label']}: {e['folder']} ({e['helpers']} helpers{'; ' + lines_text(e) if on else ''}).")   # stand-in words (picks page)
        elif args.command == "set":
            if not on:
                raise SignInError(LINES_OFF)
            e = change(args.home, args.tool, args.label, stop_new_at=args.stop_new_at, give_back_at=args.give_back_at,
                       starts=args.starts)
            print(f"Changed {e['tool']} {e['label']}: {lines_text(e)}, {e['starts']} new starts in {STAGGER_MINUTES} minutes.")   # stand-in words (picks page)
        else:
            if drop(args.home, args.tool, args.label):
                print(f"Dropped {args.tool} {args.label}.")   # stand-in words (picks page)
            else:
                print(f"There was no {args.tool} sign-in called {args.label}.")   # stand-in words (picks page)
    except SignInError as e:
        print(f"error: {e}", file=sys.stderr)   # stand-in words (picks page)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
