"""The wake for Codex (docs/always-on.md, "The wake"), behind the switch `wake`: when a record arrives for
an idle interactive Codex session on this laptop, `up` runs `codex queue --thread <id> --message "..."`
once for that record. Only an open Codex picks it up (the open TUI watches the queue); an ended thread is
the joining session's runner's, so `--resume` is never given. The text says only that something arrived:
the facts reach the agent through its prompt hook, which runs on a queued message (docs/hooks.md).
"""

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import hooks, sessions, sorting

TEXT = "All-Nighter: something for this session arrived from your team; read it before you go on."
LIMIT = 15.0  # seconds a `codex queue` call may take
RETRY_AFTER = 30.0  # seconds before a failed wake is tried again
TRIES = 3  # failed calls for one record before it is given up on
FILE = "wake.json"  # in the copy folder: what has been woken, so a restart wakes nothing twice
THREAD = re.compile(r"\A[0-9A-Za-z][0-9A-Za-z_-]{0,127}\Z")  # a thread id never starts with "-" (an option)
PREFIX = "codex-thread:"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def told_overturns(folder, session: str) -> set[str] | None:
    """The overturns the session's hook has told (its state file in the working folder), or None when
    that file cannot be read (then nothing is known to be unheard)."""
    path = Path(folder) / hooks.CODEX_STATE_DIR / f"{hooks.sha16(session)}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {i for a in data.get("agents", {}).values() for i in a.get("told_overturns", [])}
    except (OSError, ValueError, AttributeError):
        return None


def message_query_possible(kinds) -> bool:
    """The talk box: a `Message` kind with a `TO` link to Agent. A copy without them has no such record."""
    return "Message" in kinds.fields and ("Message", "Agent") in kinds.links.get("TO", ())


def pending(conn, copy_name: str, kinds) -> list[dict]:
    """For each running Codex session made on this copy with a thread to reach: its Agent, thread id and
    the keys of what it has not heard (a current version the sorting gives it, an overturn of its own line
    its hook has not told, a talk-box message to it). Read-only; sessions with nothing unheard are left out."""
    rows = [r for r in sorting.run(conn, sessions.SESSIONS)
            if r["tool"] == hooks.CODEX_TOOL and not r["ended"] and sessions.laptop_of(r["agent"]) == copy_name
            and (r["reach"] or "").startswith(PREFIX) and THREAD.match(r["reach"][len(PREFIX):])]
    out = []
    for r in rows:
        view = hooks.view_on(conn, r["agent"], None, False, with_live=False, kinds=kinds)
        keys = [f"version:{v['id']}" for v in view["versions"].values() if not v["heard"] and v["answer"] is not None]
        told = told_overturns(r["folder"], r["session"]) if view.get("overturns") else None
        keys += [f"overturn:{o['id']}" for o in view.get("overturns") or [] if told is not None and o["id"] not in told]
        if message_query_possible(kinds):
            keys += [f"message:{m['id']}" for m in sorting.run(
                conn, "MATCH (m:Message)-[:TO]->(a:Agent {id: $a}) RETURN m.id AS id ORDER BY id", {"a": r["agent"]})]
        if keys:
            out.append({"agent": r["agent"], "thread": r["reach"][len(PREFIX):], "keys": keys})
    return out


class Waker:
    def __init__(self, copy_dir, codex: str | None):
        self.path = Path(copy_dir) / FILE
        self.codex = codex  # the path found at `up`'s start, or None
        self.woken: dict[str, str] = {}  # "agent|key" -> when
        self.failed: dict[str, tuple[int, float]] = {}  # "agent|key" -> (failed calls, time of the last)
        self.calls = 0
        self.last: dict | None = None
        self.last_error: str | None = None
        try:
            self.woken = dict(json.loads(self.path.read_text(encoding="utf-8")).get("woken", {}))
        except (OSError, ValueError, AttributeError):
            pass

    def info(self) -> dict:
        return {"codex": self.codex, "woken": len(self.woken), "calls": self.calls, "last": self.last,
                "last_error": self.last_error}

    def _save(self) -> None:
        tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"woken": self.woken}, indent=1) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)

    def run(self, read, kinds, copy_name: str) -> None:
        """One round: `read(fn)` runs `fn(conn)` on the gatekeeper's writer thread. Never raises."""
        try:
            todo = read(lambda conn, last: pending(conn, copy_name, kinds))
            for w in todo:
                self._wake(w)
        except Exception as e:
            self._fail(f"{type(e).__name__}: {e}")

    def _fail(self, text: str) -> None:
        self.last_error = f"{_now()} {text}"
        print(f"warning: wake: {text}", file=sys.stderr, flush=True)

    def _wake(self, w: dict) -> None:
        keys = [f"{w['agent']}|{k}" for k in w["keys"]]
        new = [k for k in keys if k not in self.woken]
        if not new:
            return
        count, at = max((self.failed.get(k, (0, 0.0)) for k in new), key=lambda x: x[0])
        if count and time.monotonic() - at < RETRY_AFTER:
            return
        if self.codex is None:
            self._give_up(new, "codex was not found on the path when `up` started")
            return
        self.calls += 1
        try:
            done = subprocess.run([self.codex, "queue", "--thread", w["thread"], "--message", TEXT],
                                  capture_output=True, text=True, timeout=LIMIT, stdin=subprocess.DEVNULL,
                                  env=os.environ.copy())
            ok, why = done.returncode == 0, f"exit {done.returncode}: {(done.stderr or done.stdout).strip()[:200]}"
        except subprocess.TimeoutExpired:
            ok, why = False, f"no answer in {LIMIT:g} s"
        except OSError as e:
            ok, why = False, f"{type(e).__name__}: {e}"
        if ok:
            for k in new:
                self.woken[k] = _now()
                self.failed.pop(k, None)
            self._save()
            self.last = {"at": _now(), "agent": w["agent"], "thread": w["thread"], "records": len(new)}
            print(f"up: woke Codex thread {w['thread']} ({len(new)} new record{'s' if len(new) != 1 else ''})",
                  file=sys.stderr, flush=True)
            return
        self._fail(f"`codex queue` for thread {w['thread']} failed ({why})")
        for k in new:
            n = self.failed.get(k, (0, 0.0))[0] + 1
            self.failed[k] = (n, time.monotonic())
        if count + 1 >= TRIES:
            self._give_up(new, f"gave up after {TRIES} failed calls")

    def _give_up(self, keys: list[str], why: str) -> None:
        """Count the records as woken so a broken `codex` is not called every round for them."""
        self._fail(why)
        for k in keys:
            self.woken[k] = f"given up {_now()}"
            self.failed.pop(k, None)
        self._save()
