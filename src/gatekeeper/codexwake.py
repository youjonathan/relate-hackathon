"""The wake for Codex (docs/always-on.md, "The wake"), behind the switch `wake`: when a record arrives for
an idle interactive Codex session on this laptop, `up` runs `codex queue --thread <id> --message "..."`
once for that record. Only an open Codex picks it up (the open TUI watches the queue); an ended thread is
the joining session's runner's, so `--resume` is never given. The text says only that something arrived:
the facts reach the agent through its prompt hook, which runs on a queued message and ends its text with the
line the Claude Code half ends with (`hooks.WAKE_READ` or `hooks.WAKE_QUIET`; docs/hooks.md).

The graph is read on the gatekeeper's writer thread (`read`); the helper-owned state file of a session is read
here, on the wake thread, as a regular file only and with a size cap, so a helper cannot block signing.
"""

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import handoutheard, hooks, sessions, sorting
from . import oscompat


def _seconds(name: str, default: float) -> float:
    """A timing, settable by the environment so the tests stay fast."""
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


TEXT = hooks.WAKE_PROMPT  # what the queued message says by itself (defined in `hooks`, whose prompt hook compares with it)
LIMIT = _seconds("RELATE_WAKE_LIMIT", 15.0)  # seconds a `codex queue` call may take
RETRY_AFTER = _seconds("RELATE_WAKE_RETRY_AFTER", 30.0)  # seconds before a failed wake is tried again
TRIES = 3  # failed calls for one record (of one session) before it is given up on
UNKNOWN_WAIT = _seconds("RELATE_WAKE_UNKNOWN_WAIT", 10.0)  # seconds after a record for a session whose hook records no last moment
POLL = _seconds("RELATE_WAKE_POLL", 2.0)  # seconds between rounds while a record waits for its session or a retry
FILE = "wake.json"  # in the copy folder: what has been woken, so a restart wakes nothing twice
THREAD = re.compile(r"\A[0-9A-Za-z][0-9A-Za-z_-]{0,127}\Z")  # a thread id never starts with "-" (an option)
PREFIX = "codex-thread:"
IDLE = ("Stop", "SessionStart")  # the last moments after which a session is idle
STATE_CAP = 2_000_000  # bytes of a session's state file that are read


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_json_file(path) -> dict | None:
    """A helper-owned JSON file as a dict, or None. Only a regular file is opened (checked before, opened
    without blocking and without following a link, checked again), and at most STATE_CAP bytes are read."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
        oscompat.refuse_link(path)
        fd = os.open(path, os.O_RDONLY | oscompat.O_NONBLOCK | oscompat.O_NOFOLLOW | getattr(os, "O_BINARY", 0))
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = b""
        while len(data) <= STATE_CAP:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            data += chunk
        if len(data) > STATE_CAP:
            return None
        got = json.loads(data.decode("utf-8"))
        return got if isinstance(got, dict) else None
    except (OSError, ValueError, RecursionError, MemoryError):  # a file of nested brackets is not a state file
        return None
    finally:
        os.close(fd)


def session_state(folder, session: str) -> dict | None:
    """The session's state file in its working folder (written by its hook), or None when it cannot be read."""
    return read_json_file(Path(folder) / hooks.CODEX_STATE_DIR / f"{hooks.sha16(session)}.json")


def told_overturns(data) -> set[str] | None:
    """The overturns the session's hook has told, or None when its state file is unknown (then nothing is
    known to be unheard)."""
    if data is None:
        return None
    try:
        return {i for a in data.get("agents", {}).values() for i in a.get("told_overturns", [])}
    except (AttributeError, TypeError):
        return None


def told_handouts(data) -> set[str] | None:
    """The hand-offs the session's hook has told, or None when its state file is unknown (then nothing is known
    to be unheard)."""
    if data is None:
        return None
    try:
        return {i for a in data.get("agents", {}).values() for i in a.get("told_handouts", [])}
    except (AttributeError, TypeError):
        return None


def told_pins(data) -> set[str] | None:
    """The pins the session's hook has told, or None when its state file is unknown (then nothing is known to be
    unheard)."""
    if data is None:
        return None
    try:
        return {i for a in data.get("agents", {}).values() for i in a.get("told_pins", [])}
    except (AttributeError, TypeError):
        return None


def candidates(conn, copy_name: str, kinds, only: str | None = None, handouts: bool = False, copy_dir=None,
               pins: bool = False) -> list[dict]:
    """For each running Codex session made on this copy with a thread to reach (only `only`'s when given): its
    Agent, folder, session, thread id and the graph's side of what it may not have heard: the versions it has
    not heard (a current version the sorting gives it), the ids of the overturns of its own lines and, with `handouts`
    (the slip can record a hand-off heard) and the `talk` switch on for `copy_dir`, the hand-offs to it not yet heard. Read-only and reads no helper-owned file (it runs on the writer thread)."""
    rows = [r for r in sorting.run(conn, sessions.SESSIONS)
            if r["tool"] == hooks.CODEX_TOOL and not r["ended"] and sessions.laptop_of(r["agent"]) == copy_name
            and (only is None or r["agent"] == only)
            and (r["reach"] or "").startswith(PREFIX) and THREAD.match(r["reach"][len(PREFIX):])]
    out = []
    for r in rows:
        view = hooks.view_on(conn, r["agent"], None, False, with_live=False, kinds=kinds, messages=False, copy_dir=copy_dir,
                             handouts=handouts, pins=pins)
        versions = [v["id"] for v in view["versions"].values() if not v["heard"] and v["answer"] is not None]
        overturns = [o["id"] for o in view.get("overturns") or []] if view.get("overturns") else []
        handed = [h["id"] for h in view.get("handouts") or []]
        pinned = [p["id"] for p in view.get("pins") or []]
        if versions or overturns or handed or pinned:
            out.append({"agent": r["agent"], "thread": r["reach"][len(PREFIX):], "folder": r["folder"],
                        "session": r["session"], "versions": versions, "overturns": overturns, "handouts": handed,
                        "pins": pinned})
    return out


def keys_of(c: dict, data) -> list[str]:
    """The keys of what the session has not heard: its unheard versions and the overturns its hook has not told
    (none when its state file is unknown)."""
    told, handed, pinned = told_overturns(data), told_handouts(data), told_pins(data)
    return ([f"version:{v}" for v in c["versions"]]
            + [f"overturn:{o}" for o in c["overturns"] if told is not None and o not in told]
            + [f"handout:{h}" for h in c.get("handouts", []) if handed is not None and h not in handed]
            + [f"pin:{p}" for p in c.get("pins", []) if pinned is not None and p not in pinned])


class Waker:
    def __init__(self, copy_dir):
        self.path = Path(copy_dir) / FILE
        self.codex: str | None = None  # the path of the last lookup
        self.woken: dict[str, str] = {}  # "agent|key" -> when
        self.failed: dict[str, tuple[int, float]] = {}  # "agent|key" -> (failed calls, time of the last)
        self.first_seen: dict[str, float] = {}  # "agent|key" -> when this program first saw it unheard
        self.handouts = False  # whether this laptop's helper slip can record a hand-off heard (read at each round)
        self.pins = False  # whether this laptop's helper slip can record a pin heard and the `pins` switch is on (read at each round)
        self.deferred = False  # a record waits for its session to be idle, for a retry or for `codex`
        self.calls = 0
        self.last: dict | None = None
        self.last_error: str | None = None
        self._said: str | None = None
        self.call_until: float | None = None  # while a call may be made or running: the time (monotonic) its own limit ends; `up`'s stop waits for it
        self.quiet = lambda: False  # `up` sets this true once its store is closed, so an abandoned round says nothing more
        try:
            text = self.path.read_text(encoding="utf-8")
        except OSError:
            return  # no file yet (or none that can be read): nothing has been woken
        try:
            woken = json.loads(text)["woken"]
            if not isinstance(woken, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in woken.items()):
                raise TypeError("woken is not a name-to-time object")
            self.woken = dict(woken)
        except (ValueError, KeyError, TypeError, RecursionError) as e:  # a damaged file reads as empty, said once
            self._fail(f"{FILE} in the copy folder is damaged ({type(e).__name__}); read as empty")

    def info(self) -> dict:
        return {"codex": self.codex, "woken": len(self.woken), "calls": self.calls, "last": self.last,
                "last_error": self.last_error}

    def _save(self) -> None:
        tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"woken": self.woken}, indent=1) + "\n", encoding="utf-8")
        oscompat.replace(tmp, self.path)

    def run(self, read, kinds, copy_name: str, stop=lambda: False) -> None:
        """One round: `read(fn)` runs `fn(conn, last)` on the gatekeeper's writer thread (only the graph is read
        there). `stop()` is checked between sessions and calls. Never raises."""
        self.deferred = False
        try:
            self.handouts = hooks.talk_on(self.path.parent) and handoutheard.may_hear_here(self.path.parent)
            self.pins = hooks.may_hear_pins_here(self.path.parent)
            for c in read(lambda conn, last: candidates(conn, copy_name, kinds, handouts=self.handouts, copy_dir=self.path.parent,
                                                        pins=self.pins)):
                if stop():
                    return
                try:
                    self._session(c, read, kinds, copy_name, stop)
                except Exception as e:  # one session's trouble skips that session only, never the round
                    self._fail(f"session {c.get('session')}: {type(e).__name__}: {e}")
        except Exception as e:
            self._fail(f"{type(e).__name__}: {e}")

    def _fail(self, text: str) -> None:
        self.last_error = f"{_now()} {text}"
        if text != self._said and not self.quiet():  # the same trouble is said once, not at every round
            print(f"warning: wake: {text}", file=sys.stderr, flush=True)
        self._said = text

    def _look(self, c: dict, data) -> tuple[str, list[str]]:
        """("skip" | "defer" | "ready", the unwoken keys): whether this session is to be woken now."""
        if data is not None and data.get("mode") == "record":
            return "skip", []  # the hook tells nothing in record mode: a wake would be an empty turn
        if data is not None and data.get("wake_hooks") and not (data.get("mode") and isinstance(data.get("moment"), dict)):
            return "skip", []  # a state with the version mark but no mode or moment (hooks write both together with `wake` on, so this is not one they leave): nothing is known, and the older-hook wait is only for hooks that never write the mark
        new = [k for k in (f"{c['agent']}|{k}" for k in keys_of(c, data)) if k not in self.woken]
        if not new:
            return "skip", []
        now = time.monotonic()
        for k in new:
            self.first_seen.setdefault(k, now)
        moment = data.get("moment") if data is not None else None
        if isinstance(moment, dict):
            at = moment.get("at")
            fresh = not isinstance(at, (int, float)) or time.time() - at < hooks.BUSY_STALE
            if moment.get("event") not in IDLE and fresh:  # mid-turn: it hears at its next step
                return "defer", new
            # a mid-turn moment nobody renewed for BUSY_STALE seconds is a session that crashed or was interrupted: idle
        elif now - max(self.first_seen[k] for k in new) < UNKNOWN_WAIT:
            return "defer", new
        return "ready", new

    def _session(self, c: dict, read, kinds, copy_name: str, stop) -> None:
        how, new = self._look(c, session_state(c["folder"], c["session"]))
        if how == "defer":
            self.deferred = True
        if how != "ready":
            return
        now = time.monotonic()
        if all(k in self.failed and now - self.failed[k][1] < RETRY_AFTER for k in new):
            self.deferred = True  # every one of them failed lately: tried again after RETRY_AFTER
            return
        codex = shutil.which("codex")
        self.codex = codex
        if codex is None:
            self.deferred = True  # the records stay pending: `codex` may be there at a later round
            self._fail("codex was not found on the path; the records stay pending")
            return
        if stop():
            return
        # right before queueing: is it still unheard, and is its session still idle?
        again = read(lambda conn, last: candidates(conn, copy_name, kinds, only=c["agent"], handouts=self.handouts,
                                                   copy_dir=self.path.parent, pins=self.pins))
        if not again:
            return
        how, new = self._look(again[0], session_state(c["folder"], c["session"]))
        if how == "defer":
            self.deferred = True
        self.call_until = time.monotonic() + LIMIT + 1.0  # set before the stop check, so a stop that comes after it waits for the call
        try:
            if how != "ready" or stop():
                return
            self._call(c, new, codex)
        finally:
            self.call_until = None

    def _call(self, c: dict, new: list[str], codex: str) -> None:
        self.calls += 1
        try:
            done = subprocess.run([codex, "-c", "check_for_update_on_startup=false", "queue", "--thread", c["thread"], "--message", TEXT],
                                  capture_output=True, text=True, timeout=LIMIT, stdin=subprocess.DEVNULL,
                                  env=os.environ.copy())
            ok, why = done.returncode == 0, f"exit {done.returncode}: {(done.stderr or done.stdout).strip()[:200]}"
        except subprocess.TimeoutExpired:
            # the call may have queued the message already: counted as sent, never retried (no second delivery)
            self._fail(f"`codex queue` for thread {c['thread']} gave no answer in {LIMIT:g} s; counted as sent")
            self._sent(c, new)
            return
        except OSError as e:
            ok, why = False, f"{type(e).__name__}: {e}"
        if ok:
            self._sent(c, new)
            return
        self._fail(f"`codex queue` for thread {c['thread']} failed ({why})")
        done_for = []
        for k in new:
            n = self.failed.get(k, (0, 0.0))[0] + 1
            self.failed[k] = (n, time.monotonic())
            if n >= TRIES:
                done_for.append(k)
        if done_for:
            self._give_up(done_for, f"gave up after {TRIES} failed calls")
        self.deferred = self.deferred or any(k not in self.woken for k in new)

    def _sent(self, c: dict, keys: list[str]) -> None:
        for k in keys:
            self.woken[k] = _now()
            self.failed.pop(k, None)
            self.first_seen.pop(k, None)
        self._save()
        self.last = {"at": _now(), "agent": c["agent"], "thread": c["thread"], "records": len(keys)}
        print(f"up: woke Codex thread {c['thread']} ({len(keys)} new record{'s' if len(keys) != 1 else ''})",
              file=sys.stderr, flush=True)

    def _give_up(self, keys: list[str], why: str) -> None:
        """Count the records as woken so a broken `codex` is not called every round for them."""
        self._fail(why)
        for k in keys:
            self.woken[k] = f"given up {_now()}"
            self.failed.pop(k, None)
            self.first_seen.pop(k, None)
        self._save()
