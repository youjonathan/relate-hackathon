"""The gatekeeper: the one program that writes to a copy's graph.

Helpers never write. They submit requests; one writer thread checks each against the
helper's signed slip, applies accepted ones to the store and records them in the change
log. The change log is the truth: the graph can always be rebuilt by replaying it.
"""

import fcntl
import json
import os
import queue
import re
import shutil
import tempfile
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Literal

import relate

from . import actions
from .actions import InvalidAction
from .copy import Copy, load_slipbook
from .slips import HELPER_NAME
from .store import Store, same_snapshot

HEADLINE_MAX = 60
REASON_MAX = 300
REQUEST_LOG_MAX = 10_000
REQUEST_LOG_START = 2_000
_AT = re.compile(r"\A\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\Z")
UNFINISHED_LINE = "the line is not finished"


class GatekeeperError(Exception):
    """The gatekeeper cannot start or cannot do what was asked; the message says why."""


@dataclass(frozen=True)
class Outcome:
    outcome: Literal["accepted", "refused", "stale", "invalid"]
    helper: str
    seq: int | None
    item_id: str | None
    headline: str
    reason: str
    missing: tuple[str, ...] = ()
    slip_version: int | None = None
    current_value: object = None

    def to_dict(self) -> dict:
        return {"outcome": self.outcome, "helper": self.helper, "seq": self.seq,
                "item_id": self.item_id, "headline": self.headline, "reason": self.reason,
                "missing": list(self.missing), "slip_version": self.slip_version,
                "current_value": self.current_value}


# ---- change records (the one place a later signature is added) -----------------------

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def change_record(seq: int, copy_name: str, helper: str, at: str, action: dict) -> dict:
    return {"seq": seq, "copy": copy_name, "helper": helper, "at": at, "action": action}


def parse_change_record(line: str) -> dict:
    """Strict reader of one change-log line; raises ValueError if it is not exactly a record."""
    rec = json.loads(line)
    if not isinstance(rec, dict) or rec.keys() != {"seq", "copy", "helper", "at", "action"}:
        raise ValueError("a change record needs exactly: seq, copy, helper, at, action")
    if isinstance(rec["seq"], bool) or not isinstance(rec["seq"], int) or rec["seq"] < 1:
        raise ValueError("seq must be a whole number, 1 or more")
    for key in ("copy", "helper"):
        if not isinstance(rec[key], str) or not HELPER_NAME.fullmatch(rec[key]):
            raise ValueError(f"bad {key}")
    if not isinstance(rec["at"], str) or not _AT.fullmatch(rec["at"]):
        raise ValueError("at must be a UTC time like 2026-11-26T12:00:00Z")
    if not isinstance(rec["action"], dict):
        raise ValueError("action must be an object")
    return rec


def _read_log(path: Path, copy_name: str) -> list[dict]:
    """All records in order; any malformed line, wrong copy or gap in seq is an error."""
    if not path.exists():
        return []
    records = []
    with open(path, "r", encoding="utf-8", newline="") as f:
        for n, line in enumerate(f, 1):
            try:
                if not line.endswith("\n"):
                    raise ValueError(UNFINISHED_LINE)
                rec = parse_change_record(line)
                if rec["copy"] != copy_name:
                    raise ValueError("the record belongs to another copy")
                if rec["seq"] != len(records) + 1:
                    raise ValueError(f"seq should be {len(records) + 1}")
            except ValueError as e:
                raise GatekeeperError(
                    f"{path.name} line {n} is malformed ({e}); not starting. "
                    "Fix or restore the log, then rebuild the graph.") from None
            records.append(rec)
    return records


def _replay(records: list[dict], store: Store) -> None:
    """Apply logged actions in seq order. Does NOT re-check slips: each entry was checked
    when it was accepted, and the log is the owner's own record."""
    for rec in records:
        try:
            action = actions.from_dict(rec["action"])
            result = store.apply(action, rec["helper"])
        except Exception as e:  # a bad entry must stop the replay, whatever it is
            raise GatekeeperError(f"change {rec['seq']} cannot be replayed: {e}") from None
        if result.outcome != "applied":
            raise GatekeeperError(
                f"change {rec['seq']} did not replay ({result.outcome}: {result.detail})")


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _is_locked(e: BaseException) -> bool:
    return isinstance(e, relate.OperationalError) and "storage locked" in str(e)


def _take_copy_lock(copy: Copy, attempts: int, wait: float) -> int:
    """Take the copy-level lock (exclusive, non-blocking, retried); returns the open file
    descriptor, which holds the lock until `_drop_copy_lock`. flock locks belong to the
    open file, so two openers in one process also exclude each other."""
    fd = os.open(copy.lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        for attempt in range(1, max(1, attempts) + 1):
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fd
            except BlockingIOError:
                if attempt < max(1, attempts):
                    time.sleep(wait)
    except BaseException:
        os.close(fd)
        raise
    os.close(fd)
    raise GatekeeperError(
        "another gatekeeper or rebuild is using this copy; wait for it to finish and try again")


def _drop_copy_lock(fd: int | None) -> None:
    if fd is not None:
        os.close(fd)  # closing the descriptor releases the flock


def _short(text: str, limit: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


# ---- the gatekeeper ------------------------------------------------------------------

class Gatekeeper:
    def __init__(self, copy: Copy):
        self.copy = copy
        self.slip_errors: list[str] = []
        self._queue: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._closed = False
        self._thread: threading.Thread | None = None
        # touched only on the writer thread:
        self._store: Store | None = None
        self._book = None
        self._next_seq = 1
        self._failed: str | None = None
        self._copy_lock_fd: int | None = None
        self._graph_existed: bool | None = None  # None until the copy lock is held
        self._close_error: BaseException | None = None
        self.refusal_log_failures = 0

    @classmethod
    def open(cls, copy_dir, *, lock_attempts: int = 40, lock_wait: float = 0.25) -> "Gatekeeper":
        from .copy import CopyError
        try:
            copy = Copy.open(copy_dir)
        except CopyError as e:
            raise GatekeeperError(str(e)) from None
        gk = cls(copy)
        ready: Future = Future()
        gk._thread = threading.Thread(
            target=gk._main, args=(ready, lock_attempts, lock_wait),
            name=f"gatekeeper-{copy.name}", daemon=True)
        gk._thread.start()
        try:
            ready.result()
        except BaseException:
            gk._thread.join()
            raise
        return gk

    # -- writer thread --

    def _main(self, ready: Future, attempts: int, wait: float) -> None:
        try:
            self._start(attempts, wait)
        except BaseException as e:
            try:
                self._release_store()
                if self._graph_existed is False:
                    shutil.rmtree(self.copy.graph_dir, ignore_errors=True)  # our empty folder
            except BaseException:
                pass  # the start error is the one to report
            finally:
                _drop_copy_lock(self._copy_lock_fd)
                self._copy_lock_fd = None
                ready.set_exception(e)
            return
        ready.set_result(None)
        try:
            while True:
                item = self._queue.get()
                if item is None:
                    break
                fn, fut = item
                try:
                    fut.set_result(fn())
                except BaseException as e:
                    fut.set_exception(e)
        finally:
            try:
                self._release_store()
            except BaseException as e:
                self._close_error = e
            finally:
                _drop_copy_lock(self._copy_lock_fd)
                self._copy_lock_fd = None

    def _release_store(self) -> None:
        store, self._store = self._store, None
        if store is not None:
            store.close()

    def _start(self, attempts: int, wait: float) -> None:
        # Order matters: the copy lock first, then the store, and only then the log, so
        # the log is read after any other gatekeeper has finished writing to it.
        c = self.copy
        self._copy_lock_fd = _take_copy_lock(c, attempts, wait)
        graph_existed = self._graph_existed = c.graph_dir.is_dir()  # Store.open creates it
        self._store = self._open_store(attempts, wait)
        records = _read_log(c.changes_path, c.name)
        if records and not graph_existed:
            raise GatekeeperError(
                "the graph folder is missing but the change log has entries; "
                "not starting. Rebuild the graph from the log.")
        with tempfile.TemporaryDirectory(prefix="gatekeeper-check-") as tmp:
            with Store.open(Path(tmp) / "graph") as check:
                try:
                    _replay(records, check)
                except GatekeeperError as e:
                    raise GatekeeperError(f"{e}; not starting. Rebuild the graph.") from None
                expected = check.snapshot()
        try:
            matches = same_snapshot(self._store.snapshot(), expected)
        except Exception:  # e.g. a date value a replayed log can never hold
            matches = False
        if not matches:
            raise GatekeeperError(
                "the graph does not match the change log (something changed it outside "
                "the gatekeeper, or a write was not logged); not starting. "
                "Rebuild the graph from the log.")
        self._next_seq = len(records) + 1
        self._book, self.slip_errors = load_slipbook(c)

    def _open_store(self, attempts: int, wait: float) -> Store:
        for attempt in range(1, max(1, attempts) + 1):
            try:
                return Store.open(self.copy.graph_dir)
            except relate.OperationalError as e:
                if not _is_locked(e):
                    raise
                if attempt >= max(1, attempts):
                    break
                time.sleep(wait)
        raise GatekeeperError(
            "another program holds the store (storage locked); close it and try again")

    # -- calling in from any thread --

    def _call(self, fn: Callable):
        fut: Future = Future()
        with self._lock:
            if self._closed:
                raise GatekeeperError("the gatekeeper is closed")
            self._queue.put((fn, fut))
        return fut.result()

    def submit(self, helper: str, request: dict) -> Outcome:
        """Check and, if allowed, apply one request. Blocks until done; never raises
        because of what the request contains."""
        return self._call(lambda: self._handle(helper, request))

    def reload_slips(self) -> None:
        def run():
            self._book, self.slip_errors = load_slipbook(self.copy)
        self._call(run)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._queue.put(None)
        self._thread.join()
        if self._close_error is not None:
            err, self._close_error = self._close_error, None
            raise GatekeeperError(f"the store did not close cleanly ({err})") from None

    def __enter__(self) -> "Gatekeeper":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- one request (writer thread) --

    def _handle(self, helper, request) -> Outcome:
        try:
            out = self._decide(helper, request)
        except Exception as e:  # nothing a helper sends may crash the gatekeeper
            out = self._outcome("invalid", helper, "could not be handled",
                                f"The request could not be handled ({type(e).__name__}).")
        if out.outcome != "accepted":
            self._log_refusal(helper, request, out)
        return out

    @staticmethod
    def _outcome(kind, helper, headline, reason, **kw) -> Outcome:
        helper = helper if isinstance(helper, str) else _short(repr(helper), 64)
        return Outcome(kind, _short(helper, 64), kw.pop("seq", None), kw.pop("item_id", None),
                       _short(headline, HEADLINE_MAX), _short(reason, REASON_MAX), **kw)

    def _decide(self, helper, request) -> Outcome:
        out = self._outcome
        if self._failed:
            return out("invalid", helper, "gatekeeper stopped", self._failed)
        if not isinstance(helper, str) or not HELPER_NAME.fullmatch(helper):
            return out("invalid", helper, "bad helper name",
                       "The helper name is not a valid name like \"cloud-helper\".")
        if not isinstance(request, dict):
            return out("invalid", helper, "not a request", "A request must be a dict.")
        if "helper" in request:
            return out("invalid", helper, "request names a helper",
                       "A request may not carry a helper key; the channel sets who is asking.")
        if (request.get("action") == "add_item" and "item_id" not in request
                and isinstance(request.get("kind"), str)):
            request = {**request, "item_id": actions.new_item_id(request["kind"])}
        try:
            action = actions.from_dict(request)
            actions.validate(action)
        except Exception as e:
            return out("invalid", helper, "request is not valid", f"{e}.")
        item = None if isinstance(action, (actions.AddLink, actions.RemoveLink)) \
            else action.item_id
        facts = self._store.facts_for(action)
        try:
            actions.validate_with_facts(action, facts)
        except InvalidAction as e:
            return out("invalid", helper, "request is not valid", f"{e}.", item_id=item)
        verdict = self._book.check(helper, action, facts)
        if not verdict.allowed:
            return out("refused", helper, verdict.headline, verdict.reason,
                       item_id=item, missing=verdict.missing,
                       slip_version=verdict.slip_version)
        result = self._store.apply(action, helper, facts)
        if result.outcome == "stale":
            return out("stale", helper, f"{item} changed since you read it",
                       f"{result.detail}.", item_id=item, slip_version=verdict.slip_version,
                       current_value=result.current_value)
        if result.outcome != "applied":
            return out("invalid", helper, "request is not valid", f"{result.detail}.",
                       item_id=item, slip_version=verdict.slip_version)
        seq = self._next_seq
        try:
            self._append(self.copy.changes_path, change_record(
                seq, self.copy.name, helper, _now(), actions.to_dict(action)))
        except Exception:
            self._failed = ("A change was applied but could not be written to the change log; "
                            "the gatekeeper has stopped. Restart it and rebuild the graph.")
            return out("invalid", helper, "gatekeeper stopped", self._failed, item_id=item)
        self._next_seq = seq + 1
        return out("accepted", helper, f"{helper}: {result.detail}", f"{result.detail}.",
                   seq=seq, item_id=item, slip_version=verdict.slip_version)

    @staticmethod
    def _append(path: Path, record: dict) -> None:
        line = json.dumps(record, separators=(",", ":"), allow_nan=False) + "\n"
        with open(path, "a", encoding="utf-8", newline="") as f:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())

    def _log_refusal(self, helper, request, out: Outcome) -> None:
        try:
            try:
                text = json.dumps(request, allow_nan=False)
            except Exception:
                logged: dict = {"unreadable": True}
            else:
                if len(text) <= REQUEST_LOG_MAX:
                    logged = request
                else:
                    logged = {"truncated": True, "start": text[:REQUEST_LOG_START]}
            self._append(self.copy.refusals_path, {
                "at": _now(), "helper": out.helper, "outcome": out.outcome,
                "headline": out.headline, "reason": out.reason,
                "missing": list(out.missing), "slip_version": out.slip_version,
                "request": logged})
        except Exception:
            # a refusal that cannot be noted must not turn into a crash; it is counted
            self.refusal_log_failures += 1

    # -- rebuild --

    @staticmethod
    def rebuild(copy_dir, *, lock_attempts: int = 40, lock_wait: float = 0.25) -> Path | None:
        """Rebuild graph/ by replaying changes.jsonl. Run it with no gatekeeper running.

        The old graph/ is moved to graph.before-rebuild-<UTC timestamp>/ (never deleted);
        the path of that folder is returned (None if there was no graph/ to move). The
        copy's own log is replayed as written: slips are NOT re-checked, because each entry
        was checked when it was accepted.
        """
        from .copy import CopyError
        try:
            copy = Copy.open(copy_dir)
        except CopyError as e:
            raise GatekeeperError(str(e)) from None
        fd = _take_copy_lock(copy, lock_attempts, lock_wait)
        try:
            return Gatekeeper._rebuild_locked(copy)
        finally:
            _drop_copy_lock(fd)

    @staticmethod
    def _rebuild_locked(copy: Copy) -> Path | None:
        records = _read_log(copy.changes_path, copy.name)
        if copy.graph_dir.is_dir():
            try:
                Store.open(copy.graph_dir).close()  # is anything holding it?
            except relate.OperationalError as e:
                if _is_locked(e):
                    raise GatekeeperError(
                        "another program holds the store; stop the gatekeeper before rebuilding"
                    ) from None
            except Exception:
                pass  # a damaged graph is what rebuild is for
        fresh = copy.root / f"graph.rebuilding-{_utc_stamp()}"
        if fresh.exists():
            shutil.rmtree(fresh)  # only ever our own half-built folder
        try:
            with Store.open(fresh) as store:
                _replay(records, store)
        except BaseException:
            shutil.rmtree(fresh, ignore_errors=True)
            raise
        aside = None
        if copy.graph_dir.exists():
            aside = copy.root / f"graph.before-rebuild-{_utc_stamp()}"
            n = 1
            while aside.exists():
                n += 1
                aside = copy.root / f"graph.before-rebuild-{_utc_stamp()}-{n}"
            os.rename(copy.graph_dir, aside)
        os.rename(fresh, copy.graph_dir)
        return aside
