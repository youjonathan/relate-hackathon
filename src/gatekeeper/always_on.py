"""The gatekeeper that stays running: `python -m gatekeeper up` (docs/always-on.md).

One `up` per laptop opens the copy once and keeps it (and the copy lock) for its whole life.
It syncs through the shared folder on a timer, answers one JSON request per line on the Unix
socket `gatekeeper.sock` in the copy folder (every call goes through the gatekeeper's one
writer thread), and keeps `state.json` current for anything that wants to look without asking.
"""

import faulthandler as _fh  # DIAG
import sys as _sys, time as _t  # DIAG
def _diag(what): print(f"DIAG {_t.time():.3f} {what}", file=_sys.stderr, flush=True)  # DIAG
_diag("always_on import begins")  # DIAG
_stats = {"n": 0, "total": 0.0, "slow": []}  # DIAG
def _wrap_execute():  # DIAG
    from relate import connection as _c  # DIAG
    orig = _c.Connection.execute  # DIAG
    def timed(self, *a, **k):  # DIAG
        t = _t.time()  # DIAG
        try: return orig(self, *a, **k)  # DIAG
        finally:  # DIAG
            d = _t.time() - t; _stats["n"] += 1; _stats["total"] += d  # DIAG
            if d > 0.4: _diag(f"slow execute {d:.2f}s: {str(a[0])[:100]!r}")  # DIAG
    _c.Connection.execute = timed  # DIAG
def _disk_probe(where):  # DIAG
    import os as _o, tempfile as _tf  # DIAG
    ds = []  # DIAG
    for _i in range(15):  # DIAG
        t = _t.time(); fd, pth = _tf.mkstemp(dir=where); _o.write(fd, b"x"); _o.fsync(fd); _o.close(fd); _o.unlink(pth); ds.append(_t.time() - t)  # DIAG
    _diag(f"disk probe {where}: avg {sum(ds)/len(ds)*1000:.0f} ms max {max(ds)*1000:.0f} ms")  # DIAG
try: _wrap_execute()  # DIAG
except Exception as _e: _diag(f"wrap failed {_e!r}")  # DIAG
_fh.dump_traceback_later(12, repeat=True, file=_sys.stderr)  # DIAG
import contextlib
import json
import os
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import changes, codexwake, demo, demostate, demotests, handoutauto, handoutheard, room, switches
from . import oscompat, setupkit
from . import sync as sync_mod
from .client import MAX_LINE, PENDING_LOCK_NAME, socket_address
from .gatekeeper import Gatekeeper, GatekeeperError, Outcome

_diag("always_on imports done")  # DIAG
LETGO_ENDED_BACK = 3600  # a session the record says ended up to this long before `up` started is still given back
IDLE_SECONDS = 300  # a connection that sends nothing for this long is closed
MARKER_PACE = 2.0  # seconds: a burst of accepted records asks the bridge for at most one push in this time
INBOUND_POLL = 0.5  # seconds between looks at what other copies put in the shared folder while waiting for the next round
# One time limit for the whole stop (requests in hand and every thread share it). Every thread is woken by an event at
# the stop; what is left to wait for is a round in progress: a stopped demo test (about 6 s), a `codex queue` call
# (`codexwake.LIMIT`, 15 s, which must be allowed to finish so a record is not nudged twice), a sync round. `join --stop`
# waits 90 s for this, so it comfortably exceeds it.
STOP_WAIT = 20.0
WORKING_NAME = "pending.working.jsonl"
PROGRESS_NAME = "pending.working.progress"
# this laptop's own Agent's readings, newest first (the tick writes a tool again only when its newest differs)
SIGNIN_NO_KINDS = "this copy's kinds have no sign-ins or room readings yet, so the sign-ins' room is not read; ./start offers the upgrade"   # stand-in words (picks page)
ROOM_AGENT = "MATCH (a:Agent {id: $a}) RETURN a.id AS id"
ROOM_NEWEST = ("MATCH (:Agent {id: $a})-[:READ_ROOM]->(r:Room) RETURN r.tool AS tool, r.reading AS reading, "
               "r.left AS left, r.at AS at ORDER BY r.at DESC")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _atomic_write(path: Path, text: str) -> None:
    """Write a file so a reader sees the old text or the new, never half: a temporary file in
    the same folder, flushed to disk, then `os.replace`."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        oscompat.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _error(text: str) -> dict:
    return {"ok": False, "error": text}


def _shown(text, limit: int = 40) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


class AlwaysOn:
    def __init__(self, gk: Gatekeeper, shared, helper: str, every: float, project=None, push_marker=None):
        self.gk, self.copy = gk, gk.copy
        self.shared, self.helper, self.every = Path(shared), helper, every
        # git mode only (`--push-marker`): after a sync round that follows an accepted person's change, this file is
        # written so the bridge pushes at once; it lives outside the shared folder and holds only the time
        self.push_marker = Path(push_marker) if push_marker is not None else None
        self._marker_due = False
        self._marker_at = None  # monotonic time of the last marker left
        self._inbound_seen = ()  # what the shared folder held when the last round ended: this copy's own writes are not news
        self.stop_event = threading.Event()
        self.sync_now = threading.Event()
        self._stopping = False
        self._busy = 0
        self._cond = threading.Condition()
        self._sync_lock = threading.Lock()  # one sync round (and note intake) at a time
        self._state_lock = threading.Lock()
        self._listener: socket.socket | None = None
        self._threads: list[threading.Thread] = []
        self._started_at = _now()
        self._last_sync: dict | None = None
        self.wake_now = threading.Event()  # a round of the Codex wake is due (docs/always-on.md, "The wake")
        self._waker: codexwake.Waker | None = None  # made when the switch `wake` is first found on
        self._state_lock_waker = threading.Lock()
        self._wake_thread: threading.Thread | None = None  # started when the switch `wake` is first read on
        self._wake_lock = threading.Lock()
        self._room_thread: threading.Thread | None = None  # started when the switch `room` is first read on
        self._handout_thread: threading.Thread | None = None  # started when the switch `orchestrator_decides` is first read on (with `talk`)
        self._letgo_thread: threading.Thread | None = None  # started when the switch `no_double_take` is first read on
        self._started_at = time.time()
        # the demo tests' re-run (docs/always-on.md, "Running a demo test again"): `project` comes only from this
        # laptop's own command line, never from a record; the room reading (`_room_transcripts`) finds Claude Code's
        # transcript folders from it too
        self.project = Path(project).resolve() if project is not None else None
        self.tests_now = threading.Event()  # a round of the demo tests' re-run is due
        self._tests_thread: threading.Thread | None = None  # started when the switch `demo_tests` is first read on
        self._tests_lock = threading.Lock()
        self._tests_ran: dict[str, str] = {}  # step id -> what was last run for it (the newest result's id and the reasons)
        self._tests_info = {"running": None, "last": None, "error": None}
        self._checkout: Path | None = None
        self._looked = None  # (change log size, the checkout's HEAD, the tests file's state) at the last good look at the demo steps
        self._ro = None  # the demo-tests thread's own read-only connection to the store (made on first look)
        self._file_error = False  # the error in `_tests_info` is the tests file's
        self._shut = False  # the store is closed (set by `stop`): a thread that was abandoned says nothing more
        self._closed = False  # the final state file (`up` false) has been written: no later write may undo it
        self._slips = sync_mod.SlipSharing()  # the slip exchange's memory between rounds
        self._waiting: list[dict] = []  # records the last sync left waiting
        self._notes = {"taken": 0, "refused": 0, "unreadable": 0}
        self._taking_notes = False  # True while a pending file is being taken in
        self._info = {"last_change": 0, "own_records": 0, "positions": {}}
        self._ops = {"status": self._op_status, "submit": self._op_submit,
                     "change": self._op_change, "preview": self._op_preview,
                     "person_statement": self._op_person_statement,
                     "check_statement": self._op_check_statement,
                     "sync": self._op_sync, "ping": self._op_ping, "unheard": self._op_unheard,
                     "start": self._op_start, "choice": self._op_choice,
                     "heard": self._op_heard, "may_decide": self._op_may_decide,
                     "rights": self._op_rights, "built": self._op_built, "option": self._op_option,
                     "pin_heard": self._op_pin_heard,
                     "holders": self._op_holders}

    # -- state file --

    def state(self, up: bool = True) -> dict:
        if up:
            with contextlib.suppress(GatekeeperError):
                self._info = self.gk.info()
        out = {"copy": self.copy.name, "up": up, "pid": os.getpid(), "helper": self.helper,
                "started_at": self._started_at, "socket": str(self.copy.socket_path),
                "shared": str(self.shared), "every": self.every,
                "last_sync": self._last_sync, "last_change": self._info["last_change"],
                "own_records": self._info["own_records"], "positions": self._info["positions"],
                "waiting": list(self._waiting), "slips_held": self._slips.held,
                "slips_refused": self._slips.refused_list(), "notes": dict(self._notes),
                "taking_notes": self._taking_notes}
        if switches.is_on("wake", self.copy.root):  # with the switch off the file has no `wake` key
            out["wake"] = {"on": True, **self._the_waker().info()}
        if self.project is not None and switches.is_on(demotests.SWITCH, self.copy.root):  # with the switch off, or no project, no `demo_tests` key
            out["demo_tests"] = {"on": True, "project": str(self.project), **self._tests_info}
        return out

    def _the_waker(self) -> codexwake.Waker:
        with self._state_lock_waker:
            if self._waker is None:
                self._waker = codexwake.Waker(self.copy.root)
                self._waker.quiet = lambda: self._shut
            return self._waker

    def write_state(self, up: bool = True) -> None:
        with self._state_lock:
            if self._closed:
                return  # after the final write nothing is written, so `"up": true` never comes back
            self._closed = not up
            _atomic_write(self.copy.state_path, json.dumps(self.state(up), indent=1) + "\n")

    def _write_state_quietly(self) -> None:
        try:
            self.write_state()
        except Exception as e:  # a state file that cannot be written must not stop a request
            print(f"warning: could not write state.json ({type(e).__name__})", file=sys.stderr,
                  flush=True)

    # -- notes taken while down --

    def take_in_notes(self) -> dict | None:
        """Take in `pending.jsonl`, in order, through the same checks as `submit`; refused
        ones are in refusals.jsonl (the gatekeeper writes them there). The file is moved aside
        as pending.done-<UTC time>.jsonl, never deleted; a line that cannot be read is counted
        and stays in that file. A file half taken in when a run was killed carries on from the
        line it had reached. Returns the counts, or None if there was nothing."""
        self._taking_notes = True
        try:
            return self._take_in_notes()
        finally:
            self._taking_notes = False

    def _take_in_notes(self) -> dict | None:
        root = self.copy.root
        working, progress = root / WORKING_NAME, root / PROGRESS_NAME
        total = {"taken": 0, "refused": 0, "unreadable": 0}
        found = False
        while True:
            if not working.exists():
                lock = os.open(root / PENDING_LOCK_NAME, os.O_RDWR | os.O_CREAT, 0o600)
                try:
                    oscompat.flock(lock, oscompat.LOCK_EX)  # `client.note` appends under this lock
                    if not self.copy.pending_path.exists():
                        break
                    if self.copy.pending_path.stat().st_size == 0:
                        self.copy.pending_path.unlink()
                        break
                    _atomic_write(progress, "0\n")
                    os.rename(self.copy.pending_path, working)
                finally:
                    os.close(lock)
            found = True
            counts = self._process_working(working, progress)
            for k, v in counts.items():
                total[k] += v
        return total if found else None

    def _process_working(self, working: Path, progress: Path) -> dict:
        counts = {"taken": 0, "refused": 0, "unreadable": 0}
        try:
            done = int(progress.read_text().strip())
        except (OSError, ValueError):
            done = 0
        lines = working.read_bytes().split(b"\n")
        for index, raw in enumerate(lines):
            if index < done or not raw.strip():
                continue
            result = self._take_one(raw)
            counts[result] += 1
            self._notes[result] += 1  # shown by `status` as each note is taken in
            _atomic_write(progress, f"{index + 1}\n")
        aside = working.with_name(f"pending.done-{_stamp()}.jsonl")
        n = 1
        while aside.exists():
            n += 1
            aside = working.with_name(f"pending.done-{_stamp()}-{n}.jsonl")
        os.rename(working, aside)
        with contextlib.suppress(OSError):
            progress.unlink()
        return counts

    def _take_one(self, raw: bytes) -> str:
        try:
            note = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            return "unreadable"
        if not isinstance(note, dict) or "request" not in note:
            return "unreadable"
        request = note["request"]
        if not (isinstance(request, dict) and request.get("op") == "submit"
                and "request" in request):
            self.gk.refuse_outside(
                self.helper, request, "a note that is not a helper request",
                "Only helper requests are taken in from a note; a person's signed change needs "
                "the person present.")
            return "refused"
        return "taken" if self._submit(request["request"]).outcome == "accepted" else "refused"

    # -- one sync round --

    def sync_round(self) -> dict:
        """Take in any notes, then exchange slips, export and pull as `sync.sync` does (a new
        slip is read before the pull, so a record from a just-admitted helper is taken in this
        round). Returns what it
        brought. One round at a time."""
        with self._sync_lock:
            self.take_in_notes()
            outs = sync_mod.sync(self.gk, self.shared, slip_state=self._slips)
            counts: dict[str, int] = {}
            arrivals = []
            for o in outs:
                if o.outcome != "skipped":
                    counts[o.outcome] = counts.get(o.outcome, 0) + 1
                    arrivals.append(o.to_dict())
            self._waiting = [{"copy": o.origin_copy, "seq": o.origin_seq,
                              "waits_for": {c: n for c, n in o.waiting_for}}
                             for o in outs if o.outcome == "waiting"]
            self._info = self.gk.info()
            self._last_sync = {"at": _now(), "exported": self._info["own_records"],
                               "brought": counts, "arrivals": sum(counts.values())}
            self._ensure_wake_thread()
            self._ensure_room_thread()
            self._ensure_handout_thread()
            self._ensure_letgo_thread()
            self.wake_now.set()
            self._ensure_tests_thread()
            self.tests_now.set()
            self._write_state_quietly()
            self._inbound_seen = self._inbound_signature()
            return {"exported": self._info["own_records"], "brought": counts,
                    "arrivals": arrivals}

    def _sync_loop(self) -> None:
        while not self.stop_event.is_set():
            if self._marker_due and self._marker_at is not None:
                # records accepted in a burst share one round and one marker: wait out the pace first, so they all go in it
                left = self._marker_at + MARKER_PACE - time.monotonic()
                if left > 0 and self.stop_event.wait(left):
                    return
            due, self._marker_due = self._marker_due, False  # a record accepted from here on waits for the next round
            try:
                try:
                    self.sync_round()
                finally:
                    self._inbound_seen = self._inbound_signature()   # a round that fails is not run again for its own writes
                if due:
                    self._leave_push_marker()
                    self._marker_at = time.monotonic()
            except Exception as e:
                if self.stop_event.is_set():
                    return
                self._marker_due = self._marker_due or due
                self._last_sync = {"at": _now(), "error": f"{type(e).__name__}: {e}"}
                print(f"warning: sync did not finish ({type(e).__name__}: {e})",
                      file=sys.stderr, flush=True)
                self._write_state_quietly()
            self._wait_for_round()
            self.sync_now.clear()

    def _inbound_signature(self) -> tuple:
        """What other copies have put in the shared folder (their .jsonl files and the slips, joins and invites folders), by size
        and time; one stat each, so it is cheap to look at twice a second."""
        out = []
        try:
            for p in self.shared.glob("*.jsonl"):
                if p.name != f"{self.copy.name}.jsonl":
                    st = p.stat()
                    out.append((p.name, st.st_size, st.st_mtime_ns))
            for d in ("slips", "joins", "invites"):
                st = (self.shared / d).stat()
                out.append((d, st.st_size, st.st_mtime_ns))
        except OSError:
            pass
        return tuple(sorted(out))

    def _wait_for_round(self) -> None:
        """Wait `every` seconds for the next round, but start it at once when a change is asked for (`sync_now`) or another copy's
        records arrive in the shared folder (the git-mode bridge just fetched them), so a teammate's change is heard in under a second.
        Only in git mode (`--push-marker`); a shared folder waits for the timer, or `sync_now` from a `sync` request."""
        if self.push_marker is None:
            self.sync_now.wait(self.every)
            return
        end = time.monotonic() + self.every
        while not self.stop_event.is_set():
            left = end - time.monotonic()
            if left <= 0 or self.sync_now.wait(min(INBOUND_POLL, left)):
                return
            if self._inbound_signature() != self._inbound_seen:
                return

    def _leave_push_marker(self) -> None:
        """Tell the git-mode bridge an accepted record is in the shared folder now (nothing without `--push-marker`)."""
        if self.push_marker is None:
            return
        with contextlib.suppress(OSError):
            self.push_marker.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write(self.push_marker, f"{_now()}\n")

    def _ensure_wake_thread(self) -> None:
        """Start the `gatekeeper-wake` thread once the switch `wake` is read on (at the start and after each sync round);
        with the switch off no thread is made."""
        with self._wake_lock:
            if self._wake_thread is not None or self.stop_event.is_set() or not switches.is_on("wake", self.copy.root):
                return
            t = threading.Thread(target=self._wake_loop, name="gatekeeper-wake", daemon=True)
            self._wake_thread = t
            t.start()
            self._threads.append(t)

    def _wake_loop(self) -> None:
        """Wake Codex sessions with something unheard, one round each time something may have arrived
        (after a sync round and after an accepted person's change); a round is a no-op with the switch off."""
        wait = None
        while not self.stop_event.is_set():
            self.wake_now.wait(wait)  # a record that waits for its session or a retry is looked at again after `POLL`
            self.wake_now.clear()
            wait = None
            if self.stop_event.is_set():
                return
            if switches.is_on("wake", self.copy.root):
                waker = self._the_waker()
                waker.run(self._read, self.gk.copy.kinds, self.gk.copy.name, self.stop_event.is_set)
                wait = codexwake.POLL if waker.deferred else None
                self._write_state_quietly()

    # -- the demo tests, run again after a change (docs/demo-tests.md, "Running again after a change") --

    def _ensure_tests_thread(self) -> None:
        """Start the `gatekeeper-demo-tests` thread once the switch `demo_tests` is read on and a project folder was
        given (at the start and after each sync round); with the switch off or no project no thread is made."""
        with self._tests_lock:
            if (self._tests_thread is not None or self.project is None or self.stop_event.is_set()
                    or not switches.is_on(demotests.SWITCH, self.copy.root)):
                return
            t = threading.Thread(target=self._tests_loop, name="gatekeeper-demo-tests", daemon=True)
            self._tests_thread = t
            t.start()
            self._threads.append(t)

    def _tests_loop(self) -> None:
        """One round each time something may have changed (after a sync round and after an accepted person's
        change). One test at a time, here, never on the writer thread."""
        try:
            while not self.stop_event.is_set():
                self.tests_now.wait()
                self.tests_now.clear()
                if self.stop_event.is_set():
                    return
                if switches.is_on(demotests.SWITCH, self.copy.root):
                    self._tests_round()
        finally:
            self._close_reader()

    def _open_reader(self):
        """This thread's own read-only connection to the store, as the page server has (Relate's live read-only
        server): it reads while the writer thread writes and never waits behind it."""
        from .pagedata import ReadOnlyConnection  # not at the top: `up` without the switch never loads it
        return ReadOnlyConnection(self.copy.graph_dir)

    def _close_reader(self) -> None:
        ro, self._ro = self._ro, None
        if ro is not None:
            with contextlib.suppress(Exception):
                ro.close()

    def _signature(self) -> tuple:
        """What could have changed the answer: the change log's size (it only grows), the checkout's HEAD (read
        without taking git's lock) and the state of its tests file (exists, size, modification time)."""
        try:
            size = self.copy.changes_path.stat().st_size
        except OSError:
            size = None
        try:
            head = subprocess.run(["git", "-C", str(self._checkout), "rev-parse", "HEAD"], capture_output=True,
                                  text=True, timeout=10, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"}).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            head = None
        try:
            st = demotests.tests_path(self._checkout).stat()
            file = (st.st_size, st.st_mtime_ns)
        except OSError:
            file = None
        return size, head or None, file

    def _look(self) -> list[dict]:
        """The runner's view of every idea that has a current demo (step ids are unique across ideas), read on
        this thread's own connection."""
        if self._ro is None or self._ro.broken:
            self._close_reader()
            self._ro = self._open_reader()
        reader = demostate.Reader(self._ro)
        view: list[dict] = []
        for idea in reader(demostate.IDEAS):
            if demo.pick_current(reader(demo.CURRENT_DEMOS, {"i": idea["id"]})) is None:
                continue  # an idea whose steps are not confirmed yet has nothing to run
            view += demostate.runner_view(self._ro, self.copy.changes_path, self.project, self.copy.name, idea["id"])
        return view

    def _tests_error(self, text: str | None) -> None:
        if text and text != self._tests_info["error"] and not self._shut:  # the same trouble is said once
            print(f"warning: demo tests: {text}", file=sys.stderr, flush=True)
        self._tests_info["error"] = text

    def _tests_round(self) -> None:
        """Run, once each and one after the other, the tests of the steps this laptop has a result for, that have a
        reason to be tested again and a test in THIS checkout's own tests file. Never raises."""
        try:
            if self._checkout is None:
                self._checkout = demotests.checkout_of(self.project)
            signature = self._signature()  # taken before the look, so a change during it is looked at next round
            if signature == self._looked:
                return  # nothing changed since the last good look
            try:  # the tests file first: it is cheap, and with no test in it there is nothing to look at
                tests = demotests.load_tests(self._checkout)
            except demotests.DemoTestsError as e:
                self._file_error = True
                return self._tests_error(str(e))
            if self._file_error:  # the tests file reads now; a result that was not recorded stays said
                self._file_error = False
                self._tests_error(None)
            if not tests:
                self._looked = signature
                return
            if demotests.checkout_busy(self._checkout):
                return  # another run holds the checkout: its result is not recorded yet, so look again next round
            try:
                view = self._look()
            except Exception as e:  # said in one line, never silently; the next round looks again
                self._file_error = True
                return self._tests_error(f"could not read the demo steps: {_shown(f'{type(e).__name__}: {e}', 200)}")
            if demotests.checkout_busy(self._checkout):
                return  # one began during the look: the view may miss its result
            self._looked = signature
            for row in view:
                if self.stop_event.is_set():
                    return
                again = row["test_again"]
                test = tests.get(row["id"])
                if row["test"] is None or not again or test is None:
                    continue
                # what this run is for: the newest result and the reasons since it. The same pair is never run twice,
                # so a result that could not be recorded does not run the test over and over.
                key = json.dumps([row["test"]["id"], again], sort_keys=True, default=str)
                if self._tests_ran.get(row["id"]) == key:
                    continue
                self._tests_ran[row["id"]] = key
                self._run_demo_test(test)
        except Exception as e:  # one round's trouble never stops the next
            self._tests_error(f"{type(e).__name__}: {e}")

    def _run_demo_test(self, test) -> None:
        self._tests_info["running"] = test.step
        self._write_state_quietly()
        try:
            result = demotests.run_test(test, self._checkout, self.stop_event)
        except demotests.TestStopped:
            return
        finally:
            self._tests_info["running"] = None
        recorded = False
        try:
            for action in demotests.testrun_actions(self.copy.name, test.step, result):
                out = self._submit(action)
                if out.outcome != "accepted":
                    raise demotests.DemoTestsError(f"All-Nighter did not take the result: {out.reason or out.headline}")
            recorded = True
        except Exception as e:
            self._file_error = False
            self._tests_error(f"{test.step}: {e}")
        else:
            self._tests_error(None)
            demotests.record_still(self.copy.root, test.step, result)
            self.sync_now.set()
        self._tests_info["last"] = {"step": test.step, "result": result["result"], "at": _now(), "recorded": recorded}
        self._write_state_quietly()

    # -- the socket --

    def bind(self) -> None:
        path = self.copy.socket_path
        try:
            mode = os.lstat(path).st_mode
        except FileNotFoundError:
            mode = None
        if mode is not None and oscompat.IS_WINDOWS:
            os.unlink(path)  # left by a run that was killed: we hold the copy lock
        elif mode is not None:
            if not stat.S_ISSOCK(mode):
                raise GatekeeperError(f"{path.name} in the copy folder is not a socket; "
                                      "not starting")
            os.unlink(path)  # left by a run that was killed: we hold the copy lock
        if oscompat.IS_WINDOWS:
            # a named pipe, open to this user alone (`oscompat.IpcServer`); an empty file at the socket's path says "up"
            # to the callers that look for `gatekeeper.sock`
            self._listener = oscompat.IpcServer(oscompat.ipc_address(path))
            path.write_text("")
            return
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old = os.umask(0o177)
        try:
            with socket_address(path) as address:
                listener.bind(address)
        finally:
            os.umask(old)
        os.chmod(path, 0o600)
        listener.listen(64)
        self._listener = listener

    def _accept_loop(self) -> None:
        while True:
            try:
                conn = self._listener.accept()
                if not oscompat.IS_WINDOWS:
                    conn = conn[0]
            except OSError:
                return  # closed by stop
            threading.Thread(target=self._serve_connection, args=(conn,), daemon=True,
                             name="gatekeeper-conn").start()

    def _serve_connection(self, conn: socket.socket) -> None:
        with conn:
            conn.settimeout(IDLE_SECONDS)
            reader = conn if oscompat.IS_WINDOWS else conn.makefile("rb")  # an `IpcConn` reads lines itself
            try:
                while True:
                    raw = reader.readline(MAX_LINE + 1)
                    if raw == b"":
                        return
                    if not raw.endswith(b"\n") and len(raw) > MAX_LINE:
                        while not oscompat.IS_WINDOWS:  # throw the rest of the long line away (a pipe message comes whole: nothing more follows)
                            rest = reader.readline(65536)
                            if rest == b"" or rest.endswith(b"\n"):
                                break
                        answer = _error("the request is longer than 1 MB")
                    else:
                        answer = self._answer(raw)
                    try:
                        data = json.dumps(answer, allow_nan=False, default=str)
                    except (ValueError, TypeError, RecursionError):
                        data = json.dumps(_error("the answer could not be written as JSON"))
                    conn.sendall(data.encode("utf-8") + b"\n")
            except OSError:
                return  # the caller went away

    def _answer(self, raw: bytes) -> dict:
        try:
            request = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            return _error("the request is not JSON")
        if not isinstance(request, dict) or not isinstance(request.get("op"), str):
            return _error('a request is a JSON object with an "op"')
        handler = self._ops.get(request["op"])
        if handler is None:
            return _error(f"unknown op {_shown(request['op'])!r}")
        with self._cond:
            if self._stopping:
                return _error("All-Nighter is stopping")
            self._busy += 1
        try:
            return handler(request)
        except changes.ChangeError as e:
            return _error(str(e))
        except GatekeeperError as e:
            return _error(str(e))
        except Exception as e:  # nothing a caller sends may stop the channel
            return _error(f"the request could not be handled ({type(e).__name__})")
        finally:
            with self._cond:
                self._busy -= 1
                self._cond.notify_all()

    # -- the operations --

    def _submit(self, request) -> Outcome:
        """A helper request, signed as the laptop's one helper; never a person's change."""
        if isinstance(request, dict) and request.get("action") == "change_of_mind":
            return self.gk.refuse_outside(
                self.helper, request, "a person's change does not go this way",
                "A person's signed change goes through the change operation, with the "
                "person's own passkey or GitHub key.")
        if isinstance(request, dict) and request.get("action") == "person_statement":
            return self.gk.refuse_outside(
                self.helper, request, "a person's statement does not go this way",
                "A person's signed demo steps, demo run, event or answers list go through "
                "the person_statement operation, with the person's own passkey or GitHub "
                "key.")
        return self.gk.submit(self.helper, request)

    def _op_ping(self, request) -> dict:
        return {"ok": True, "pong": True, "copy": self.copy.name}

    def _op_status(self, request) -> dict:
        return {"ok": True, "status": self.state()}

    def _op_submit(self, request) -> dict:
        if "request" not in request:
            return _error('a submit needs a "request"')
        out = self._submit(request["request"])
        if out.outcome == "accepted" and self.push_marker is not None:   # git mode only: a shared folder keeps the timer's pace
            self._marker_due = True  # every signed record leaves the laptop at once, a helper's too
            self.sync_now.set()
        self._write_state_quietly()
        return {"ok": True, "outcome": out.to_dict()}

    def _person_op(self, request, noun, article, submit) -> dict:
        """A person's change or statement: the passkey's `assertion` (an object) and `credential`
        (text), or a `github_sig` (text); the person's slip decides which one counts, so a
        record of the wrong form is refused with a reason that names the right one."""
        person, statement = request.get("person"), request.get("statement")
        assertion, credential = request.get("assertion"), request.get("credential")
        sig = request.get("github_sig")
        if "github_sig" in request:
            if not (isinstance(person, str) and isinstance(statement, str)
                    and isinstance(sig, str) and "assertion" not in request
                    and "credential" not in request):
                return _error(f"{article} {noun} signed with GitHub needs a person, a statement "
                              "and a github_sig (text), and no assertion or credential")
            out = submit(person, statement, github_sig=sig)
        else:
            if not (isinstance(person, str) and isinstance(statement, str)
                    and isinstance(assertion, dict) and isinstance(credential, str)):
                return _error(f"{article} {noun} needs a person, a statement and either a "
                              "credential (text) and an assertion (an object) or a github_sig "
                              "(text)")
            out = submit(person, statement, assertion, credential)
        if out.outcome == "accepted":
            self._marker_due = True  # the bridge is told after the round that shares it
            self.sync_now.set()  # share it straight away
            self.wake_now.set()  # and wake a Codex session that has not heard it
            self.tests_now.set()  # and see whether a demo test is to run again
        self._write_state_quietly()
        return {"ok": True, "outcome": out.to_dict()}

    def _op_change(self, request) -> dict:
        return self._person_op(request, "change", "a", self.gk.submit_change)

    def _op_person_statement(self, request) -> dict:
        return self._person_op(request, "person_statement", "a", self.gk.submit_person_statement)

    def _op_check_statement(self, request) -> dict:
        statement = request.get("statement")
        if not isinstance(statement, str):
            return _error("a check_statement needs a statement (text)")
        return {"ok": True, "checked": self.gk.check_person_statement(statement)}

    def _op_preview(self, request) -> dict:
        statement = request.get("statement")
        if not isinstance(statement, str):
            return _error("a preview needs a statement (text)")
        return {"ok": True, "preview": self.gk.preview_change(statement)}

    def _read(self, fn):
        """Run a read-only question on the writer thread, on the store's own connection, so it
        never overlaps a write. `fn` gets the connection and the last change number."""
        return self.gk._call(lambda: fn(self.gk._store.connection, self.gk._next_n - 1))

    def _view(self, request, with_live: bool) -> dict:
        agent, person = request.get("agent"), request.get("person")
        since = request.get("since")
        if not isinstance(agent, str) or not agent:
            return _error('this needs an "agent" (text)')
        if person is not None and not isinstance(person, str):
            return _error('"person" is text or nothing')
        if not isinstance(request.get("all", False), bool):
            return _error('"all" is true or false')
        if since is not None and (not isinstance(since, int) or isinstance(since, bool)):
            return _error('"since" is a change number or nothing')
        from . import hooks  # the one place the answer's shape is made, shared with the hook's old path

        from . import research

        book = self.gk._book.current(self.helper)
        say_back = hooks.may_say_back(self.gk.copy.kinds, book)
        say_back_overturn = hooks.may_say_back_overturn(self.gk.copy.kinds, book)  # the same, for a line about an overturn
        notes = research.may_note(self.gk.copy.kinds, book)
        # whether THIS gatekeeper, with the kinds in force and the slip it holds now, would take a
        # session's records (a newer slip on disk that it has not read yet does not count)
        sessions = hooks.may_register_sessions(self.gk.copy.kinds, book)
        decided = hooks.may_decide(self.gk.copy.kinds, book)  # the same, for a helper's choices
        kinds = self.gk.copy.kinds
        messages = hooks.may_hear_messages(kinds, book)  # the same, for a message heard: none is sent unless it can be recorded
        handouts = handoutheard.may_hear(kinds, book)  # the same, for a hand-off heard
        pins = hooks.may_hear_pins(kinds, book)  # the same, for a pin heard and answered
        asks = hooks.kinds_allow_asks(kinds) and hooks.slip_allows_asks(book)  # whether this copy can take an Ask (the hooks skip the rights check when not)
        overturns = hooks.kinds_allow_overturns(kinds)  # whether a person's overturn of a helper's line can be told
        from . import questionhooks
        try:
            may_raise = questionhooks.may_raise(kinds, book, self.gk.copy.root)
        except Exception:   # a failing raise check tells no helper about raising (as an older `up`); the other answers stand
            may_raise = False

        def read(conn, last):
            if since is not None and since == last:
                return {"ok": True, "last_change": last, "unchanged": True, "sessions": sessions, "decided": decided,
                        "asks": asks, "overturns": overturns}
            view = hooks.view_on(conn, agent, person, bool(request.get("all", False)), with_live, kinds, messages, self.gk.copy.root, handouts, pins)
            return {"ok": True, "last_change": last, "view": view, "say_back": say_back, "say_back_overturn": say_back_overturn,
                    "notes": notes,
                    "sessions": sessions, "decided": decided, "asks": asks, "overturns": overturns,
                    **({"raise": True} if may_raise else {})}
        return self._read(read)

    def _op_unheard(self, request) -> dict:
        """The current versions this agent has not heard, each with the sorting's answer for it
        (every version's answer when `all`), whether the person exists. Never writes."""
        return self._view(request, with_live=False)

    def _op_start(self, request) -> dict:
        """What a session's start needs: `unheard` and the live choices. Never writes."""
        return self._view(request, with_live=True)

    def _op_rights(self, request) -> dict:
        """The team's rights in force and this Agent's answers to its asks (docs/rights.md). Never writes."""
        agent = request.get("agent")
        if not isinstance(agent, str) or not agent:
            return _error('this needs an "agent" (text)')
        from . import rights
        return self._read(lambda conn, last: rights.op_answer(conn, agent))

    def _op_choice(self, request) -> dict:
        choice = request.get("id")
        if not isinstance(choice, str) or not choice:
            return _error('this needs an "id" (text)')
        from . import sorting
        return self._read(lambda conn, last: {"ok": True, "found": bool(sorting.run(
            conn, "MATCH (c:Choice {id: $id}) RETURN c.id AS id", {"id": choice}))})

    def _op_heard(self, request) -> dict:
        """Whether an Agent has heard a version: a Heard item it HEARD that is OF the version. The
        say-back command asks before it records a line. Never writes."""
        agent, version = request.get("agent"), request.get("version")
        if not isinstance(agent, str) or not agent or not isinstance(version, str) or not version:
            return _error('this needs an "agent" and a "version" (text)')
        from . import hooks, sorting
        hid = hooks.heard_item_id(self.copy.name, agent, version)
        return self._read(lambda conn, last: {"ok": True, "heard": bool(sorting.run(
            conn, hooks.HEARD_QUERY, {"a": agent, "h": hid, "v": version}))})

    def _op_pin_heard(self, request) -> dict:
        """Whether an Agent has heard a pin: a Heard item it HEARD that is OF the pin. The pin-reply command asks before
        it records a reply. Never writes."""
        agent, pin = request.get("agent"), request.get("pin")
        if not isinstance(agent, str) or not agent or not isinstance(pin, str) or not pin:
            return _error('this needs an "agent" and a "pin" (text)')
        from . import sorting
        return self._read(lambda conn, last: {"ok": True, "heard": bool(sorting.run(
            conn, "MATCH (a:Agent {id: $a})-[:HEARD]->(:Heard)-[:OF]->(p:Pin {id: $p}) RETURN p.id AS id", {"a": agent, "p": pin}))})

    def _op_may_decide(self, request) -> dict:
        """Whether this gatekeeper, with the kinds in force and the slip it holds now, would take a
        helper's choice (a Decided item and its two links). The decide command asks before it records."""
        from . import hooks
        out = {"ok": True, "decided": hooks.may_decide(self.gk.copy.kinds, self.gk._book.current(self.helper))}
        agent = request.get("agent")
        if isinstance(agent, str) and agent:   # with an Agent named, also whether it is in the graph
            from . import sorting
            out["agent_exists"] = self._read(lambda conn, last: bool(sorting.run(
                conn, "MATCH (a:Agent {id: $id}) RETURN a.id AS id", {"id": agent})))
        return out

    def _op_option(self, request) -> dict:
        """Whether an Option has this id, its question and its state (`open`, `picked` or `set aside`,
        with the part a picked option became and who picked). `claim --option` asks before it
        records a task. Never writes."""
        option = request.get("id")
        if not isinstance(option, str) or not option:
            return _error('this needs an "id" (text)')
        from . import questionhooks
        return self._read(lambda conn, last: {"ok": True, **questionhooks.option_info(conn, option)})

    def _op_holders(self, request) -> dict:
        """Who holds one part now, the Handout in force for it and its title (`claimcheck.facts`): the claim check asks
        here, so a claim starts no Relate read-only server of its own (docs/holders.md). Never writes."""
        part = request.get("part")
        if not isinstance(part, str) or not part:
            return _error('this needs a "part" (text)')
        from . import claimcheck
        return self._read(lambda conn, last: {"ok": True, **claimcheck.facts(conn, part)})

    def _op_sync(self, request) -> dict:
        return {"ok": True, "sync": self.sync_round()}

    # -- life --

    def start(self) -> None:
        """Take in notes, open the socket, write the state file, start the threads."""
        _diag("start: take_in_notes begins")  # DIAG
        with self._sync_lock:
            self.take_in_notes()
        _diag("start: bind begins")  # DIAG
        self.bind()
        _diag("start: bind done")  # DIAG
        from . import teamrelease
        # The release this laptop runs, for the team to read. It asks git (two calls, each allowed 20 s), so it never holds
        # up the start: the pipe is already made, and a caller would wait on it until the accept thread runs.
        threading.Thread(target=teamrelease.write_marker, args=(self.copy, self.helper, self.shared),
                         name="gatekeeper-release", daemon=True).start()
        switches.write_run(self.copy.root)  # the switches this run holds, where every hook of the copy reads them
        self._write_state_quietly()
        for target, name in ((self._accept_loop, "gatekeeper-accept"), (self._sync_loop, "gatekeeper-sync")):
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()
            self._threads.append(t)
        self._ensure_wake_thread()
        self._ensure_room_thread()
        self._ensure_handout_thread()
        self._ensure_letgo_thread()
        self._ensure_tests_thread()
        self.tests_now.set()

    def room_tick(self) -> None:
        """One look at this laptop's room readings, run by the `gatekeeper-room` thread every `room.EVERY_SECONDS`
        and only with the switch `room` on; never on the writer thread's hot path, never raises. It reads both tools
        through `room`, and for each tool whose reading or `left` differs from the newest `Room` this laptop's own
        Agent (the talk box's) wrote, as read from the graph, adds a `Room` item and its `READ_ROOM` link as the
        laptop's helper. A copy whose kinds or slip lack the `Room` lines writes nothing and says so once
        (docs/room.md, "In the plan")."""
        try:
            self._room_look()
        except Exception as e:  # a reading that cannot be taken must never stop `up`
            if not getattr(self, "_shut", False):  # a bare instance (no __init__) has no `_shut` yet; room_tick must never raise
                print(f"warning: room reading did not finish ({type(e).__name__}: {e})", file=sys.stderr, flush=True)

    def _room_say_once(self, line: str, key: str = "_room_said") -> None:
        """Says `line` on stderr unless it is the last line said under `key` (the sign-ins' readings keep their own, so the
        laptop's readings and theirs do not make each other repeat)."""
        if getattr(self, key, None) != line:
            setattr(self, key, line)
            print(f"room: {line}", file=sys.stderr, flush=True)

    def _room_transcripts(self, config_dir=None) -> list[str]:
        """This project's Claude Code transcript folders (`signins.transcripts`; the project is `up --project`, else the
        working folder as `hooks.find_folder` finds it). Folder paths only; none is read."""
        from . import signins
        return signins.transcripts(getattr(self, "project", None), config_dir)

    def _room_look(self) -> None:
        try:
            self._room_look_laptop()
        finally:  # the sign-ins' readings are separate: a laptop reading that stops early must not hide them
            if switches.is_on("work_list", self.copy.root):
                try:
                    self._room_look_signins()
                except Exception as e:  # a reading that cannot be taken must never stop `up`
                    print(f"warning: sign-in room reading did not finish ({type(e).__name__}: {e})",   # stand-in words (picks page)
                          file=sys.stderr, flush=True)

    def _room_look_signins(self) -> None:
        """With both `room` and `work_list` on: one reading for each of this laptop's own sign-ins (the laptop's
        `signins.json`, read here, never synced), written as a `Room` linked from its `SignIn` (`signins.record_room`,
        only when it differs from the sign-in's newest reading in the plan). Each sign-in is read in its own folder:
        Codex through `room.read_codex(folder, now)`.

        Claude Code's percent comes from the status line, which writes ONE file for the whole copy
        (`room.status_file`), not one per config folder, so that file cannot be told apart by sign-in: whichever
        sign-in's session drew its status line last wrote it. What is chosen: the status file is used only when this
        laptop has exactly one Claude sign-in (then it can only be that one's); with several, each reads only the
        limit-hit entries in its own `<folder>/projects` transcripts (a sign-in that hit its limit is `near` with
        none left) and is `unknown` otherwise. Nothing but a folder path is opened, and no path, token or file
        content is ever written to the plan."""
        from datetime import datetime, timezone
        from . import signins, talkrecords
        try:
            entries = signins.load(self.copy.root.parent)
        except signins.SignInError as e:
            return self._room_say_once(f"the sign-ins could not be read: {e}", "_signin_said")   # stand-in words (picks page)
        if not entries:   # a laptop with no sign-ins of its own: nothing to read, nothing to say
            return None
        kinds = self.gk.copy.kinds
        if room.KIND not in kinds.fields or room.LINK not in kinds.links or not signins.kinds_allow(kinds):
            return self._room_say_once(SIGNIN_NO_KINDS, "_signin_said")
        slip = self.gk._book.current(self.helper)
        if not (talkrecords._slip_allows(slip, kinds, room.SLIP_LINES)
                and talkrecords._slip_allows(slip, kinds, signins.SLIP_LINES)):
            return self._room_say_once(room.NO_SLIP, "_signin_said")
        now = datetime.now(timezone.utc)
        only_claude = sum(1 for e in entries if e["tool"] == "claude") == 1
        lines = signins.lines_on(self.copy.root)
        for entry in entries:
            if entry["tool"] not in ("claude", "codex"):
                continue  # OpenCode has no reading
            reading = signins.read_now(entry, self.copy.root, getattr(self, "project", None), now, only_claude,
                                       self._room_transcripts)
            records = room.coarse([reading] if reading else [])
            if not records:
                continue
            sid = signins.signin_id(self.copy.name, entry["tool"], entry["label"])
            ensured = self.__dict__.setdefault("_signins_ensured", set())
            if sid not in ensured:  # the SignIn item is made once for each run of `up`; being there already counts as done
                signins.ensure(self.copy.root, entry["tool"], entry["label"])
                ensured.add(sid)
            seen = records[0]["reading"]
            if lines and signins.line_state(reading, entry) in ("stop_new", "give_back"):
                seen = "near"  # the sign-in's own line is crossed: every laptop's hand-out passes it over
            signins.record_room(self.copy.root, sid, seen, records[0]["left"])

    def _room_look_laptop(self) -> None:
        from datetime import datetime, timezone
        from . import actions, decided, sorting, talkrecords
        kinds = self.gk.copy.kinds
        if room.KIND not in kinds.fields or room.LINK not in kinds.links:
            return self._room_say_once(room.NO_KINDS)
        if not talkrecords._slip_allows(self.gk._book.current(self.helper), kinds, room.SLIP_LINES):
            return self._room_say_once(room.NO_SLIP)
        now = datetime.now(timezone.utc)
        codex_home = os.environ.get("CODEX_HOME") or str(Path.home() / ".codex")
        readings = [room.read_codex(codex_home, now),
                    room.read_claude(room.status_file(self.copy.root), self._room_transcripts(), now)]
        records = room.coarse([r for r in readings if r])
        agent = f"agent-{self.copy.name}-talkbox"
        newest = self._read(lambda conn, last: {r["tool"]: (r["reading"], r["left"]) for r in reversed(sorting.run(
            conn, ROOM_NEWEST, {"a": agent}))})
        made_agent = bool(records) and bool(self._read(lambda conn, last: sorting.run(conn, ROOM_AGENT, {"a": agent})))
        for rec in records:
            left = "" if rec["left"] is None else str(rec["left"])
            if newest.get(rec["tool"]) == (rec["reading"], left):
                continue
            if not made_agent:  # the talk box's Agent is this laptop's own; being there already counts as done
                out = self._submit({"action": "add_item", "kind": "Agent", "item_id": agent,
                                    "fields": {"name": decided.TALKBOX_NAME, "tool": sorting.TALKBOX_TOOL}})
                if out.outcome != "accepted" and "taken" not in str(out.reason):
                    return self._room_say_once(f"the Agent was not taken: {out.reason}")
                made_agent = True
            rid = actions.new_item_id(room.KIND, self.copy.name)
            made = self._submit({"action": "add_item", "kind": room.KIND, "item_id": rid,
                                 "fields": {"tool": rec["tool"], "reading": rec["reading"], "left": left}})
            if made.outcome != "accepted":
                return self._room_say_once(f"a reading was not taken: {made.reason}")
            linked = self._submit({"action": "add_link", "link": room.LINK, "from_id": agent, "to_id": rid})
            if linked.outcome != "accepted":
                self._room_say_once(f"a reading's link was not taken: {linked.reason}")

    def _room_loop(self) -> None:
        while not self.stop_event.wait(room.EVERY_SECONDS):
            if switches.is_on("room", self.copy.root):
                try:
                    self.room_tick()
                except Exception as e:  # a reading that cannot be taken must never stop `up`
                    if not self._shut:
                        print(f"warning: room reading did not finish ({type(e).__name__}: {e})",
                              file=sys.stderr, flush=True)

    def _ensure_room_thread(self) -> None:
        """Start the `gatekeeper-room` thread once the switch `room` is read on (at the start and after each sync
        round); with the switch off no thread is made."""
        with self._wake_lock:
            if self._room_thread is not None or self.stop_event.is_set() or not switches.is_on("room", self.copy.root):
                return
            t = threading.Thread(target=self._room_loop, name="gatekeeper-room", daemon=True)
            self._room_thread = t
            t.start()
            self._threads.append(t)

    def handout_tick(self) -> None:
        """One round of All-Nighter handing parts to free helpers itself (`handoutauto.tick`, docs/handout.md), run by
        the `gatekeeper-handout` thread every `handoutauto.EVERY_SECONDS` after the room tick and only with the switches
        `orchestrator_decides` and `talk` on. A failure logs one line and never stops `up`."""
        try:
            handoutauto.tick(self.copy.root, _now(), self.project)
        except Exception as e:
            print(f"warning: handing parts out did not finish ({type(e).__name__}: {e})", file=sys.stderr, flush=True)

    def _handout_loop(self) -> None:
        while not self.stop_event.wait(handoutauto.EVERY_SECONDS):
            if handoutauto.enabled(self.copy.root):
                self.handout_tick()

    def _ensure_handout_thread(self) -> None:
        with self._wake_lock:
            if self._handout_thread is not None or self.stop_event.is_set() or not handoutauto.enabled(self.copy.root):
                return
            t = threading.Thread(target=self._handout_loop, name="gatekeeper-handout", daemon=True)
            self._handout_thread = t
            t.start()
            self._threads.append(t)

    # -- a holder that has gone lets go (docs/holders.md, switch `no_double_take`) --

    def letgo_tick(self) -> list:
        """One look for holders of this laptop that have gone (their session ended, or their program's process is gone):
        each is freed (`Ended`, when only the process says so) and its part given back with a state note on its branch
        (`holdernote.sweep`). Never on silence; never raises."""
        from . import holdernote

        class _Gate:
            down = False

            def submit(gate_self, request, note=False):
                return self._submit(request).to_dict()
        since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self._started_at - LETGO_ENDED_BACK))
        try:
            done = holdernote.sweep(self.copy.root, self.copy.name, _Gate(), ended_since=since)
        except Exception as e:  # a look that cannot be taken must never stop `up`
            if not self._shut:
                print(f"warning: the look for holders that have gone did not finish ({type(e).__name__}: {e})",
                      file=sys.stderr, flush=True)
            return []
        for d in done:
            where = (f"a note on {d['branch']}" if d.get("note") == "branch" else
                     "a note on this laptop" if d.get("note") == "local" else "no note")
            print(f"let go: {d['agent']} no longer holds {d['part']} ({d['gone']}); {where}", file=sys.stderr, flush=True)  # stand-in words (picks page)
        if any(d.get("freed") and d.get("gone") == "process" for d in done):
            self.sync_now.set()
        return done

    def _letgo_loop(self) -> None:
        from . import holders
        while not self.stop_event.wait(holders.every_seconds()):
            if switches.is_on(holders.SWITCH, self.copy.root):
                self.letgo_tick()

    def _ensure_letgo_thread(self) -> None:
        """Start the `gatekeeper-letgo` thread once the switch `no_double_take` is read on (at the start and after each
        sync round); with the switch off no thread is made."""
        from . import holders
        with self._wake_lock:
            if (self._letgo_thread is not None or self.stop_event.is_set()
                    or not switches.is_on(holders.SWITCH, self.copy.root)):
                return
            t = threading.Thread(target=self._letgo_loop, name="gatekeeper-letgo", daemon=True)
            self._letgo_thread = t
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        """Finish the requests in hand, close the gatekeeper cleanly, remove the socket and
        write the state file once more with `up` false."""
        with self._cond:
            self._stopping = True
        self.stop_event.set()
        self.sync_now.set()
        self.wake_now.set()
        self.tests_now.set()
        if self._listener is not None:
            with contextlib.suppress(OSError):
                self._listener.close()
            with contextlib.suppress(OSError):
                os.unlink(self.copy.socket_path)
        deadline = time.monotonic() + STOP_WAIT
        with self._cond:
            self._cond.wait_for(lambda: self._busy == 0, max(0.0, deadline - time.monotonic()))
            late = [f"{self._busy} request{'s' if self._busy != 1 else ''} in hand"] if self._busy else []
        for t in self._threads:
            if t.name in ("gatekeeper-sync", "gatekeeper-wake", "gatekeeper-room", "gatekeeper-handout", "gatekeeper-demo-tests", "gatekeeper-letgo"):
                end = deadline
                if t.name == "gatekeeper-wake" and self._waker is not None and self._waker.call_until is not None:
                    end = max(end, self._waker.call_until)  # a `codex queue` call begun is waited for to its own limit
                t.join(max(0.0, end - time.monotonic()))
                if t.is_alive():
                    late.append(t.name)
        if late:
            # What an abandoned piece leaves is safe: every record is written by the store's writer thread, which
            # `gk.close()` below lets finish what it holds; files are written whole (`_atomic_write`, `os.replace`), a
            # stray temporary file is harmless; a note file half taken in carries on from its progress file next run;
            # a later write of the state file is refused (`_closed`); a helper process a thread started runs on by itself.
            # The one thing that must not be abandoned is a `codex queue` call (it is marked as woken only after it
            # returns, and its message is delivered anyway): the wake thread's wait therefore runs to the end of the
            # call's own limit, above.
            print(f"up: stop: did not finish within {STOP_WAIT:g} s: {', '.join(late)}; closing anyway",
                  file=sys.stderr, flush=True)
        self._shut = True
        error = None
        try:
            self.gk.close()
        except GatekeeperError as e:
            error = e
        with contextlib.suppress(OSError):
            self.write_state(up=False)
        switches.clear_run(self.copy.root)  # the run is over: its switches are not the next run's
        if error is not None:
            raise error

    def _op_built(self, request) -> dict:
        """What the team's other helpers built, for one agent (`builtstate.facts_for`), and whether the
        copy's kinds and this laptop's helper slip let the hooks record a library and a created file. With
        `"facts": false` only that flag and the last change number, the facts unread. With `since` equal
        to the last change number: `unchanged` and no facts. Never writes."""
        agent, since = request.get("agent"), request.get("since")
        if not isinstance(agent, str) or not agent:
            return _error('this needs an "agent" (text)')
        if since is not None and (not isinstance(since, int) or isinstance(since, bool)):
            return _error('"since" is a change number or nothing')
        from . import alreadybuilt, builtstate
        record = alreadybuilt.may_record(self.gk.copy.kinds, self.gk._book.current(self.helper))

        def read(conn, last):
            if request.get("facts") is False:
                return {"ok": True, "last_change": last, "record": record}
            if since is not None and since == last:
                return {"ok": True, "last_change": last, "unchanged": True, "record": record}
            return {"ok": True, "last_change": last, "facts": builtstate.facts_for(conn, agent), "record": record}
        return self._read(read)


RELEASE_LOOK = 60.0   # seconds between looks at which commit this kit is at


def kit_ready(kit: Path, timeout: float = 30.0) -> bool:
    """Whether the kit's own Python can run this code and its packages are the ones `requirements.txt` pins (the stamp
    `.venv/.requirements-sha256` that `setup` writes is the sha256 of that file). False while an update has the kit half
    installed (no `.venv`, or packages not yet put in)."""
    import hashlib
    py = setupkit.venv_python(kit)
    try:
        want = hashlib.sha256((kit / "requirements.txt").read_bytes()).hexdigest()
        if (kit / ".venv" / ".requirements-sha256").read_text().strip() != want:
            return False
        r = subprocess.run([str(py), "-c", "import gatekeeper.always_on"], cwd=str(kit), capture_output=True,
                           timeout=timeout, env={**os.environ, "PYTHONPATH": str(kit / "src")})
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def follow_kit(up, started: str | None, kit: Path | None = None) -> bool:
    """When this kit is at another release than the one `up` started with (the kit was moved to another commit, for example
    by the app's update; `release.same`, so a new tag on the same commit is no move) and the kit is ready to run
    (`kit_ready`), writes the new release marker and returns True so `run` starts itself again on the new code. False
    when nothing changed, the kit cannot be named, or the kit is not ready yet (it is looked at again next time)."""
    from . import release, teamrelease
    kit = release.REPO if kit is None else kit
    try:
        now = release.ref_of(kit)
    except RuntimeError:
        return False
    if started is None or release.same(now, started, kit):
        return False
    if not kit_ready(kit):
        return False
    teamrelease.write_marker(up.copy, up.helper, up.shared, now)
    return True


def reexec() -> None:
    """Starts this same command again in this process (same process id), so new code is read."""
    os.execv(sys.executable, [sys.executable, *sys.orig_argv[1:]])


def run(copy_dir, shared, helper: str, every: float, project=None, push_marker=None) -> int:
    """Run `up` until SIGTERM or Ctrl-C; returns 0 after a clean close."""
    root = Path(copy_dir).resolve()
    _diag("run: Gatekeeper.open begins")  # DIAG
    import tempfile as _tf2  # DIAG
    _disk_probe(str(root)); _disk_probe(_tf2.gettempdir())  # DIAG
    gk = Gatekeeper.open(root, lock_attempts=4)
    _diag(f"run: Gatekeeper.open done; {_stats['n']} executes, {_stats['total']:.2f}s inside them")  # DIAG
    up = AlwaysOn(gk, shared, helper, every, project, push_marker)
    for signum in (signal.SIGTERM, signal.SIGINT, *([signal.SIGBREAK] if hasattr(signal, "SIGBREAK") else [])):  # Windows: Ctrl-Break is its SIGTERM
        signal.signal(signum, lambda *_: up.stop_event.set())
    try:
        for line in gk.recovery_lines():
            print(line, file=sys.stderr, flush=True)
        for e in gk.slip_errors:
            print(f"slip problem: {e}", file=sys.stderr, flush=True)
        up.start()
    except BaseException:
        with contextlib.suppress(Exception):
            gk.close()
        raise
    _fh.cancel_dump_traceback_later()  # DIAG
    print(f"up: copy {gk.copy.name}, helper {helper}, socket {gk.copy.socket_path}, syncing "
          f"every {every:g} s with {up.shared}, process id {os.getpid()}",
          file=sys.stderr, flush=True)
    from . import release
    try:
        started = release.ref_of()
    except RuntimeError:
        started = None
    next_look, moved = time.monotonic() + RELEASE_LOOK, False
    while not up.stop_event.wait(1.0):
        if time.monotonic() >= next_look:
            next_look = time.monotonic() + RELEASE_LOOK
            if follow_kit(up, started):
                moved = True
                break
    up.stop()
    print(f"up: copy {gk.copy.name} closed cleanly", file=sys.stderr, flush=True)
    if moved:
        print("up: the kit moved to another release; starting again on it", file=sys.stderr, flush=True)
        try:
            reexec()
        except OSError as e:
            print(f"up: could not start again on the new release ({e}); carrying on with the code already loaded",
                  file=sys.stderr, flush=True)
            return run(copy_dir, shared, helper, every, project, push_marker)
    return 0
