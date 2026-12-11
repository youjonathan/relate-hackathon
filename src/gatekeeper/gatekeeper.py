"""The gatekeeper: the one program that writes to a copy's graph.

Helpers never write. They submit requests; one writer thread checks each against the
helper's signed slip, applies accepted ones to the store and records them in the change
log. The change log is the truth: the graph can always be rebuilt by replaying it.

Each accepted change is signed with the helper's private key (kept in the copy's `keys/`
folder, never given to the helper) and logged as an `own` entry. Records from other copies
arrive through `receive`: the sender is never trusted, so each is verified and re-checked
against this copy's own slips and store before it is replayed.
"""

import json
import os
import queue
import shutil
import tempfile
import dataclasses
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Literal

import relate

from . import actions, changes, demo, endings, keys, kindsupgrade, labels as labels_mod, passkeys, rights, sshkeys
from . import oscompat
from .actions import InvalidAction
from .copy import Copy, CopyError, load_helper_key, load_slipbook
from .ledger import Ledger
from .records import (RecordError, canonical, clash_entry, clash_update_entry, entry_line,
                      export_size, is_settlement, is_upgrade, make_record, own_entry, parse_entry,
                      parse_record, received_entry, refused_entry, stale_entry,
                      superseded_entry, too_big_reason, verify_record)
from .slips import HELPER_NAME, OWNER, Verdict, slip_views
from .store import ClashError, RefusalItem, Store, refusal_id_for, same_snapshot

HEADLINE_MAX = 60
REASON_MAX = 300
REQUEST_LOG_MAX = 10_000
REQUEST_LOG_START = 2_000
UNFINISHED_LINE = "the line is not finished"


class GatekeeperError(Exception):
    """The gatekeeper cannot start or cannot do what was asked; the message says why."""


class ChangeReplayError(GatekeeperError):
    """A change of mind in the log whose passkey signature no slip backs. Rebuilding cannot
    help, so the message never says to."""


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


@dataclass(frozen=True)
class ArrivalOutcome:
    outcome: Literal["received", "refused", "stale", "clash", "clash_update", "superseded",
                     "skipped", "stopped", "waiting"]
    origin_copy: str | None
    origin_seq: int | None
    helper: str | None
    headline: str
    reason: str
    missing: tuple[str, ...] = ()
    slip_version: int | None = None
    refusal_id: str | None = None
    clash_id: str | None = None
    waiting_for: tuple[tuple[str, int], ...] = ()  # (copy, record number) still to be read

    def to_dict(self) -> dict:
        return {"outcome": self.outcome, "origin_copy": self.origin_copy,
                "origin_seq": self.origin_seq, "helper": self.helper,
                "headline": self.headline, "reason": self.reason,
                "missing": list(self.missing), "slip_version": self.slip_version,
                "refusal_id": self.refusal_id, "clash_id": self.clash_id,
                "waiting_for": {c: n for c, n in self.waiting_for}}


# ---- the change log ------------------------------------------------------------------

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_entries(path: Path) -> list[dict]:
    """Every entry in order; a malformed line or a gap in `n` is an error naming the line."""
    if not path.exists():
        return []
    entries: list[dict] = []
    try:
        with open(path, "r", encoding="utf-8", newline="") as f:
            for n, line in enumerate(f, 1):
                try:
                    if not line.endswith("\n"):
                        raise RecordError(UNFINISHED_LINE)
                    e = parse_entry(line)
                    if e["n"] != n:
                        raise RecordError(f"n should be {n}")
                except RecordError as ex:
                    raise GatekeeperError(
                        f"{path.name} line {n} is malformed ({ex}); not starting. "
                        "Fix or restore the log, then rebuild the graph.") from None
                entries.append(e)
    except UnicodeDecodeError:
        raise GatekeeperError(f"{path.name} is not valid text; not starting. "
                              "Fix or restore the log, then rebuild the graph.") from None
    return entries


def _check_structure(entries: list[dict], copy_name: str, path_name: str) -> None:
    """Own seq gap-free from 1; each other copy's seq gap-free from 1 in log order."""
    own = 0
    seen: dict[str, int] = {}

    def bad(n, why):
        raise GatekeeperError(f"{path_name} line {n} is malformed ({why}); not starting. "
                              "Fix or restore the log, then rebuild the graph.")

    for e in entries:
        rec, n = e["record"], e["n"]
        if e["kind"] == "own":
            if rec["copy"] != copy_name:
                bad(n, "an own record belongs to another copy")
            own += 1
            if rec["seq"] != own:
                bad(n, f"own seq should be {own}")
        else:
            origin = rec["copy"]
            if origin == copy_name:
                bad(n, f"a {e['kind']} record names this copy as its origin")
            seen[origin] = seen.get(origin, 0) + 1
            if rec["seq"] != seen[origin]:
                bad(n, f"seq from {origin} should be {seen[origin]}")


def _check_signatures(entries: list[dict], book, path_name: str, owner_key) -> None:
    """Every entry's record must verify with the key in the newest slip known for its
    helper, and that slip must name the record's copy (the helper is bound to one copy).
    A record signed as `owner` (a settlement) must verify with the owner public key; no
    slip is involved. Only records with a valid signature are ever logged, refused ones
    included."""
    for e in entries:
        rec = e["record"]
        if rec["helper"] == OWNER:
            if not verify_record(rec, owner_key):
                raise GatekeeperError(
                    f"{path_name} line {e['n']} ({e['kind']} record {rec['seq']} from "
                    f"{rec['copy']} by {OWNER}): the signature does not verify with the "
                    "owner's key (the record was changed, or signed by someone else); "
                    "not starting.")
            continue
        slip = book.current(rec["helper"])
        where = (f"{path_name} line {e['n']} ({e['kind']} record {rec['seq']} "
                 f"from {rec['copy']} by {rec['helper']})")
        if slip is None:
            raise GatekeeperError(f"{where}: no slip is known for {rec['helper']}; not starting.")
        if slip.key is None:
            raise GatekeeperError(f"{where}: the newest slip for {rec['helper']} has no key; "
                                  "not starting.")
        if not verify_record(rec, slip.key):
            raise GatekeeperError(f"{where}: the signature does not verify with {rec['helper']}'s "
                                  "key in the newest slip (the record was changed, or signed by "
                                  "someone else); not starting.")
        if slip.copy != rec["copy"]:
            raise GatekeeperError(f"{where}: the newest slip for {rec['helper']} binds it to "
                                  f"copy {slip.copy}, not {rec['copy']}; not starting.")


def _read_log(copy: Copy) -> tuple[list[dict], object, list[str]]:
    """The checked log: entries, the slip book and its errors. Any break is a GatekeeperError."""
    entries = _read_entries(copy.changes_path)
    _check_structure(entries, copy.name, copy.changes_path.name)
    book, errors = load_slipbook(copy)
    _check_signatures(entries, book, copy.changes_path.name, copy.owner_public_key)
    return entries, book, errors


def _target_id(action_dict: dict, kinds) -> str | None:
    t = action_dict.get("item_id", action_dict.get("from_id"))
    if t is None and action_dict.get("action") == "change_of_mind":
        try:  # a refused change touches the version it meant to replace, if there is one
            t = changes.parse_statement(action_dict.get("statement")).replaces or None
        except Exception:
            t = None
    if t is None and action_dict.get("action") == "person_statement":
        try:  # a refused demo statement touches the demo it meant to replace, or the step run
            t = demo.parse_statement(action_dict.get("statement")).touches
        except Exception:
            t = None
    if t is None and action_dict.get("action") == "add_if_absent":
        try:  # the id the named field gives, the same on every copy
            t = actions.named_item_id(action_dict.get("kind"), action_dict.get("fields"), kinds)
        except Exception:
            t = None
    return t if isinstance(t, str) else None


def _verdict(step: str, headline: str, reason: str, missing=(), slip_version=None) -> dict:
    return {"step": step, "headline": _short(headline, HEADLINE_MAX),
            "reason": _short(reason, REASON_MAX), "missing": list(missing),
            "slip_version": slip_version}


def _refusal_item(record: dict, verdict: dict, at: str, kinds) -> RefusalItem:
    """The one place a Refusal item is built, at arrival and in replay alike."""
    return RefusalItem(
        refusal_id=refusal_id_for(record["copy"], record["seq"]), helper=record["helper"],
        slip_version=verdict["slip_version"], missing=tuple(verdict["missing"]),
        headline=verdict["headline"], reason=verdict["reason"], step=verdict["step"],
        origin_copy=record["copy"], origin_seq=record["seq"],
        action_json=canonical(record["action"]).decode("utf-8"),
        target_id=_target_id(record["action"], kinds), at=at)


def _replay(entries: list[dict], store: Store, owner_key_id: str, book) -> Ledger:
    """Replay in log order, and check every entry against what the gatekeeper would decide.

    The store starts with the copy's born kinds; a kinds upgrade record switches the store to the
    newer kinds from that entry on, so an entry before it is checked by the kinds it was.
    Own and received entries are applied (a settlement with `apply_settlement`, as it was);
    refused ones become Refusal items; and every stale, clash, clash_update and superseded
    entry must be exactly what `Ledger.decide` says about its record at that point in the log
    (the clash id, the base, the sides and the moves are worked out again, never read from the
    entry), or the replay stops. An own record's `seen` must be what the copy had read at that
    point. Slips are NOT re-checked here: each entry was checked when it arrived, and the
    signatures are checked separately. The one exception is a change of mind: its passkey
    signature is checked again against the passkey, credential and origin of any slip this copy holds for the person (`_replay_change`); the same goes for a demo statement (demo steps or a demo run).
    Returns the ledger the log leads to."""
    ledger = Ledger()
    positions: dict[str, int] = {}
    for e in entries:
        rec, kind = e["record"], e["kind"]
        try:
            if kind == "own" and rec["seen"] != positions:
                raise GatekeeperError("the record's `seen` is not what this copy had read "
                                      f"then ({positions})")
            if kind in ("own", "received"):
                _replay_applied(e, store, ledger, owner_key_id, book)
            elif kind == "refused":
                store.apply_refusal(_refusal_item(rec, e["verdict"], e["at"], store.kinds))
            else:
                _replay_edit_outcome(e, store, ledger)
            if kind != "own":
                positions[rec["copy"]] = rec["seq"]
        except ChangeReplayError as ex:
            raise ChangeReplayError(f"log entry {e['n']} cannot be replayed: {ex}") from None
        except Exception as ex:  # a bad entry must stop the replay, whatever it is
            raise GatekeeperError(f"log entry {e['n']} cannot be replayed: {ex}") from None
    return ledger


# the record actions a person signs with a passkey: a change of mind and a person statement
# (demo steps, a demo run, an event or an answers list)
PERSON_ACTIONS = ("change_of_mind", "person_statement")


def _person_request(name, statement, assertion, credential, github_sig) -> dict:
    """The request a person's change or statement makes: the passkey pair or `github_sig`. Both
    given (or a half of the pair beside a signature) stay in the request, so `from_dict` refuses
    it with its reason."""
    request = {"action": name, "statement": statement}
    if github_sig is not None:
        request["github_sig"] = github_sig
    if assertion is not None or credential is not None or github_sig is None:
        request["assertion"], request["credential"] = assertion, credential
    return request


def _parse_person_statement(action):
    """The parsed statement a person's signed action carries (a change of mind or a demo
    statement)."""
    if isinstance(action, actions.PersonStatement):
        return demo.parse_statement(action.statement)
    return changes.parse_statement(action.statement)


def _apply_person_statement(store: Store, st, at: str, origin: str, arrived: bool = False):
    """Check a parsed person's statement against the graph and write all of it in one batch."""
    if isinstance(st, changes.Statement):
        return store.apply_change(st, at, origin)
    if rights.is_statement(st):
        return rights.apply(store, st, at, origin)
    return store.apply_person_statement(st, at, origin, arrived)


def _replay_change(rec: dict, store: Store, book) -> None:
    """Replay one person's signed record (a change of mind or a demo statement): its passkey
    signature must verify against the passkey, credential and origin of some owner-signed person
    slip this copy holds for the signer (a newer slip that changes them does not stop earlier
    records replaying), then the whole statement is applied in one batch."""
    action = actions.from_dict(rec["action"], store.kinds)
    actions.validate(action, store.kinds, rec["copy"])
    st = _parse_person_statement(action)
    if st.person != rec["helper"]:
        raise GatekeeperError(f"the statement names {st.person}, not {rec['helper']}")
    # replay tries every slip of the person, each by its own form: the `github_from` cut-off is
    # for records arriving from another copy only, so a passkey change signed between writing a
    # switch slip and installing it still replays (only the person can make a passkey assertion)
    for slip in book.history(rec["helper"]):
        if slip.is_person and not slip.blocked and _form_problem(action, slip) is None:
            break
    else:
        if action.github_sig is not None:
            raise ChangeReplayError("the GitHub signature does not match the GitHub key of any "
                                    f"slip this copy holds for {rec['helper']}")
        raise ChangeReplayError("the passkey signature does not match the passkey, credential "
                                f"and origin of any slip this copy holds for {rec['helper']}")
    result = _apply_person_statement(store, st, rec["at"], rec["copy"], arrived=True)
    if result.outcome != "applied":
        raise GatekeeperError(f"{result.outcome}: {result.detail}")


def _item_of(st) -> str:
    """The id a person's statement adds (the version, the demo or the run), for an outcome."""
    return st.version if isinstance(st, changes.Statement) else st.item_id


def _cut_off(newest, copy_name, seq) -> str | None:
    """For a person switched from a passkey to GitHub, whether the record numbered `seq` from
    `copy_name` is "before" or "after" the newest slip's `github_from` cut-off; None when the
    slip has none or the record is from another copy."""
    if newest is None or newest.form != "github" or newest.github_from is None \
            or copy_name != newest.copy:
        return None
    return "before" if seq < newest.github_from else "after"


def _same_carrier_passkey(slip, newest) -> bool:
    return slip.form == "passkey" and slip.key_id == newest.key_id and slip.copy == newest.copy


def _slip_for_record(book, helper, copy_name, seq):
    """(the slip, a problem) for a person's record numbered `seq` from `copy_name`, on arrival and
    for local writes: the newest slip, except that a switched person's record before the
    `github_from` cut-off is checked against the latest passkey slip of the history with the
    newest's `key` and `copy`. When the history holds none, the problem says so (step `slip`)."""
    newest = book.current(helper)
    if _cut_off(newest, copy_name, seq) == "before":
        for slip in reversed(book.history(helper)):
            if not slip.blocked and _same_carrier_passkey(slip, newest):
                return slip, None
        return newest, ("slip", "no passkey slip backs a record before the switch",
                        f"{helper}'s slip (version {newest.version}) says records numbered "
                        f"{newest.github_from} and later on copy {newest.copy} are GitHub's, "
                        "and the earlier ones were signed by a passkey, but this copy holds no "
                        "passkey slip of the person with the same key and copy to check them by.")
    return newest, None


def _form_problem(action, slip) -> str | None:
    """None if the person's slip, by its own form, backs the record: a GitHub slip needs a
    `github_sig` its key made, a passkey slip its own credential and an assertion over exactly
    the statement. The record's form never chooses the check. Else why not."""
    if slip.form == "github":
        if action.github_sig is None:
            return "the record is signed with a passkey, and this slip holds a GitHub key"
        return sshkeys.signature_problem(slip.github_key, action.github_sig, action.statement)
    if action.github_sig is not None:
        return "the record is signed with a GitHub key, and this slip holds a passkey"
    if action.credential != slip.credential:
        return "the passkey is not the one in the slip"
    return _assertion_problem(action, slip)


def _assertion_problem(action, slip) -> str | None:
    """None if the passkey in the person's slip signed exactly the statement; else why not."""
    try:
        passkeys.verify_assertion(action.statement.encode("utf-8"), action.assertion,
                                  passkeys.b64u_decode(slip.passkey, "passkey"), {slip.origin})
    except passkeys.PasskeyError as e:
        return str(e)
    return None


def _replay_applied(e: dict, store: Store, ledger: Ledger, owner_key_id: str, book) -> None:
    rec = e["record"]
    if is_upgrade(rec):  # the kinds in force change here, for every later entry of the log
        try:
            new = kindsupgrade.step(store.kinds_history, store.kinds, rec["action"])
        except kindsupgrade.UpgradeError as ex:
            raise GatekeeperError(str(ex)) from None
        if new is not None:
            store.set_kinds(new)
        return
    if rec["action"].get("action") in PERSON_ACTIONS:
        _replay_change(rec, store, book)
        return
    if is_settlement(rec):
        helpers = ledger.settlement_helpers(rec["action"])
        set_field = store.apply_settlement(rec["action"], owner_key_id, rec["copy"],
                                           rec["seq"], rec["at"], helpers)
        ledger.settled(rec, set_field)
        return
    act = rec["action"]
    if act["action"] == "edit_field":
        if e["kind"] == "own":
            if ledger.waiting_on(act["item_id"], act["field"]) is not None:
                raise GatekeeperError(f"{act['field']} on {act['item_id']} was edited here "
                                      "while a clash on it was waiting for a person")
        else:
            d = ledger.decide(rec)
            if d.kind != "normal":
                raise GatekeeperError(f"this record should have been logged as {d.kind}, "
                                      "not as applied")
    result = store.apply(actions.from_dict(act, store.kinds), rec["helper"],
                         at=rec["at"], origin=rec["copy"])
    if result.outcome != "applied":
        raise GatekeeperError(f"{result.outcome}: {result.detail}")
    ledger.applied(rec)
    if act["action"] == "remove_item":
        store.close_clashes_on(act["item_id"])
        ledger.removed(act["item_id"])


def _replay_edit_outcome(e: dict, store: Store, ledger: Ledger) -> None:
    rec, kind = e["record"], e["kind"]
    act = rec["action"]
    d = ledger.decide(rec)
    if kind == "stale":
        if act["action"] != "edit_field":
            raise GatekeeperError("a stale entry must hold an edit_field record")
        if d.kind in ("same", "frozen"):
            current = ledger.current.get((act["item_id"], act["field"]))
        elif d.kind == "normal":
            result = store.apply(actions.from_dict(act, store.kinds), rec["helper"],
                                 at=rec["at"], origin=rec["copy"])
            if result.outcome != "stale":
                raise GatekeeperError(f"this record was {result.outcome}, not stale")
            current = result.current_value
        else:
            raise GatekeeperError(f"this record should have been logged as {d.kind}, not stale")
        if canonical(current) != canonical(e["current_value"]):
            raise GatekeeperError("the logged current value is not the value this copy held")
        ledger.unapplied(rec)
        return
    want = {"clash": "clash", "clash_update": "update", "superseded": "superseded"}[kind]
    if d.kind != want:
        raise GatekeeperError(f"this record should have been logged as {d.kind}, not {kind}")
    if d.clash_id != e["clash_id"]:
        raise GatekeeperError(f"the clash is {d.clash_id}, not {e['clash_id']}")
    if kind == "clash":
        if d.base != e["base"]:
            raise GatekeeperError(f"the clash's base is {d.base}, not {e['base']}")
        store.apply_clash(ledger.clash_item(rec, d))
        ledger.clash_made(rec, d)
    elif kind == "clash_update":
        store.apply_clash_update(d.clash_id, d.side, d.dissolve)
        ledger.clash_updated(rec, d)
    else:
        ledger.unapplied(rec)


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
                oscompat.flock(fd, oscompat.LOCK_EX | oscompat.LOCK_NB)
                return fd
            except BlockingIOError:
                if attempt < max(1, attempts):
                    time.sleep(wait)
    except BaseException:
        os.close(fd)
        raise
    os.close(fd)
    raise GatekeeperError(
        "another running All-Nighter or a rebuild is using this copy; wait for it to finish and try again")  # stand-in words (picks page)


def _drop_copy_lock(fd: int | None) -> None:
    if fd is not None:
        os.close(fd)  # closing the descriptor releases the flock


def _set_aside_torn_tail(path: Path) -> Path | None:
    """After a killed run: an unfinished last line in the change log is a write nobody was
    told about. It is cut off the log and kept, as it was, in changes.torn-<UTC time>.txt
    beside it (never deleted). Returns that file, or None if the log ends cleanly."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if not data or data.endswith(b"\n"):
        return None
    cut = data.rfind(b"\n") + 1
    aside, n = path.with_name(f"changes.torn-{_utc_stamp()}.txt"), 1
    while aside.exists():
        n += 1
        aside = path.with_name(f"changes.torn-{_utc_stamp()}-{n}.txt")
    with open(aside, "wb") as f:
        f.write(data[cut:])
        f.flush()
        os.fsync(f.fileno())
    with open(path, "r+b") as f:
        f.truncate(cut)
        f.flush()
        os.fsync(f.fileno())
    return aside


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
        self._next_seq = 1  # this copy's next own record seq
        self._next_n = 1  # the next log entry number
        self._positions: dict[str, int] = {}  # highest seq handled, by origin copy
        self._own_records: list[dict] = []
        self._ledger = Ledger()  # who wrote each field, and the clashes (ledger.py)
        self._owner_key_id = keys.key_id(copy.owner_public_key)
        self._failed: str | None = None
        self._copy_lock_fd: int | None = None
        self._graph_existed: bool | None = None  # None until the copy lock is held
        self._close_error: BaseException | None = None
        self.refusal_log_failures = 0
        self.crashed = False  # the last run did not close cleanly (the marker was there)
        self.rebuilt_aside: Path | None = None  # the old graph, if this start rebuilt it
        self.rebuilt = False  # this start rebuilt the graph from the log
        self.torn_tail: Path | None = None  # an unfinished last log line, set aside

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
                self.copy.marker_path.unlink(missing_ok=True)  # closed cleanly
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
        try:  # the kinds in force come from the log, so they are worked out with the lock held
            c = self.copy = Copy.open(c.root)
        except CopyError as e:
            raise GatekeeperError(str(e)) from None
        # The marker is written once a start succeeds and removed on a clean close, so finding
        # it now means the last run was killed: the log is the truth and the graph is rebuilt
        # from it if they differ. Without it, a difference still stops the start.
        crashed = self.crashed = c.marker_path.exists()
        if crashed:
            self.torn_tail = _set_aside_torn_tail(c.changes_path)
        graph_existed = self._graph_existed = c.graph_dir.is_dir()  # Store.open creates it
        try:
            self._store = self._open_store(attempts, wait)
        except Exception as e:
            if not crashed or isinstance(e, GatekeeperError):
                raise
            self._store = None  # a graph the kill left unreadable: rebuilt below
        entries, book, slip_errors = _read_log(c)
        if entries and not graph_existed and not crashed:
            raise GatekeeperError(
                "the graph folder is missing but the change log has entries; "
                "not starting. Rebuild the graph from the log.")
        with tempfile.TemporaryDirectory(prefix="gatekeeper-check-") as tmp:
            with Store.open(Path(tmp) / "graph", c.born) as check:
                try:
                    ledger = _replay(entries, check, self._owner_key_id, book)
                except ChangeReplayError as e:
                    raise ChangeReplayError(f"{e}; not starting. A slip that names the key "
                                            "the change was signed with has to be installed "
                                            "first.") from None
                except GatekeeperError as e:
                    raise GatekeeperError(f"{e}; not starting. Rebuild the graph.") from None
                views = slip_views(book)
                try:
                    check.project_permissions(views)
                except Exception as e:
                    raise GatekeeperError(
                        f"the permission layer cannot be made from the slips ({e}); "
                        "not starting.") from None
                expected = check.snapshot()
        # The layer is a copy of the signed slip files, so it is remade into the real graph
        # before the comparison: a hand edit to it is undone, anything else still stops us.
        def graph_matches() -> bool:
            try:
                self._store.project_permissions(views)  # e.g. an id a hand edit gave another kind
                return same_snapshot(self._store.snapshot(), expected)
            except Exception:  # or a date value a replayed log can never hold
                return False

        matches = graph_matches()
        if not matches and crashed:
            self._release_store()
            self.rebuilt_aside = Gatekeeper._rebuild_locked(c)  # the old graph is set aside
            self.rebuilt = True
            self._store = self._open_store(attempts, wait)
            matches = graph_matches()
        if not matches:
            raise GatekeeperError(
                "the graph does not match the change log (something changed it outside "
                "All-Nighter, or a write was not logged); not starting. "
                "Rebuild the graph from the log.")
        self._next_n = len(entries) + 1
        for e in entries:
            rec = e["record"]
            if e["kind"] == "own":
                self._own_records.append(rec)
            else:
                self._positions[rec["copy"]] = rec["seq"]
        self._ledger = ledger
        self._next_seq = len(self._own_records) + 1
        self._book, self.slip_errors = book, slip_errors
        c.marker_path.write_text(f"{os.getpid()}\n", encoding="utf-8")

    def _open_store(self, attempts: int, wait: float) -> Store:
        for attempt in range(1, max(1, attempts) + 1):
            try:
                return Store.open(self.copy.graph_dir, self.copy.kinds)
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
                raise GatekeeperError("All-Nighter is closed")
            self._queue.put((fn, fut))
        return fut.result()

    def submit(self, helper: str, request: dict) -> Outcome:
        """Check and, if allowed, apply one request. Blocks until done; never raises
        because of what the request contains."""
        return self._call(lambda: self._handle(helper, request))

    def submit_change(self, person: str, statement_text: str, assertion: dict | None = None,
                      credential: str | None = None, github_sig: str | None = None) -> Outcome:
        """Check and, if allowed, apply a person's signed change of mind (`docs/changes.md`).
        The channel names the person, never the request. The gatekeeper signs the record with
        that person's carrier key from `keys/` (refused if this copy holds none, as for a
        helper). The proof is the passkey's `assertion` and `credential`, or a `github_sig`, never
        both; the person's slip decides which one counts. Blocks until done; never raises because
        of what the arguments contain."""
        return self.submit(person, _person_request("change_of_mind", statement_text, assertion,
                                                   credential, github_sig))

    def submit_person_statement(self, person: str, statement_text: str,
                                assertion: dict | None = None, credential: str | None = None,
                                github_sig: str | None = None) -> Outcome:
        """Check and, if allowed, apply a person's signed demo statement, demo steps or a demo run
        (`docs/demo.md`), with every check a change of mind gets. The channel names the person,
        never the request; the record is signed with that person's carrier key, as for
        `submit_change`; the proof is either form as there. Blocks until done; never raises because
        of what the arguments contain."""
        return self.submit(person, _person_request("person_statement", statement_text, assertion,
                                                   credential, github_sig))

    def check_person_statement(self, statement_text: str) -> dict:
        """Whether a draft demo statement fits this copy's graph, saving nothing and checking no
        signature: `{"what", "item"}` if it fits, else `DemoError` with the reason (as
        `preview_change` refuses a change that does not fit). Meant for the app to call before it
        asks for a passkey; the statement is checked again when it is signed."""
        return self._call(lambda: self._check_person_statement(statement_text))

    def _check_person_statement(self, statement_text) -> dict:
        st = demo.parse_statement(statement_text)
        demo.require_kinds(self.copy.kinds, st)
        if rights.is_statement(st):
            rights.check_facts(st, rights.facts(self._store, st), self.copy.name)
            if (why := rights.starter_problem(st) or rights.stale_problem(st, self._store.connection)) is not None:
                raise demo.DemoError(why)
        else:
            demo.check_facts(st, self._store.demo_facts(st), self.copy.name)
        if (big := demo.size_problem(statement_text, st.person, self.copy.name)) is not None:
            raise demo.DemoError(big)
        return {"what": demo.what_of(st), "item": st.item_id}

    def preview_change(self, statement_text: str) -> dict:
        """What a statement would do, without making it: `sorting.what_if` for the statement's
        stays and goes on this copy's graph, which saves nothing. Raises `ChangeError` if the
        text is not a change of mind that fits this graph, or is an idea's first version (it
        replaces nothing to compare with). The statement is not signed or checked for a
        signature."""
        return self._call(lambda: self._preview(statement_text))

    def _preview(self, statement_text) -> dict:
        from . import sorting  # a read-only question; imported here so the writer needs it only now
        changes.require_kinds(self.copy.kinds)
        st = changes.parse_statement(statement_text)
        changes.require_fields(st, self.copy.kinds)
        changes.check_facts(st, self._store.change_facts(st), self.copy.name)
        if (big := changes.size_problem(statement_text, st.person, self.copy.name)) is not None:
            raise changes.ChangeError(big)
        if not st.replaces:
            raise changes.ChangeError("an idea's first version replaces nothing, so there is "
                                      "nothing to compare it with")
        res = sorting.what_if(self._store.connection, st.replaces, st.sentence, list(st.goes))
        return endings.leave_out_ended(self._store.connection, res, self.copy.changes_path, signed=False)

    def receive(self, obj) -> ArrivalOutcome:
        """Check and, if allowed, replay one record that came from another copy. Blocks
        until done; never raises because of what the record contains."""
        return self._call(lambda: self._receive(obj))

    def positions(self) -> dict[str, int]:
        """The highest record seq handled from each other copy."""
        return self._call(lambda: dict(self._positions))

    def own_records(self) -> list[dict]:
        """This copy's own records in seq order (never received ones)."""
        return self._call(lambda: list(self._own_records))

    def label(self, work_id: str, version_id: str) -> str:
        """How the piece of work stands against the signed version: "built before the change",
        "built before it heard" or "built after it heard" (`docs/labels.md`). Worked out now from
        the change log's records. Raises `labels.LabelError` if the version is not signed there
        or the work is not a piece of work there."""
        return self._call(lambda: labels_mod.label_of(
            labels_mod.read_log(self.copy.changes_path), work_id, version_id))

    def labels(self, version_id: str) -> "labels_mod.Labelled":
        """A label for every piece of work under the version's idea, with how many there are."""
        return self._call(lambda: labels_mod.labels_of(
            labels_mod.read_log(self.copy.changes_path), version_id))

    def recovery_lines(self) -> list[str]:
        """What a start after a killed run did, in one or two plain lines (none if the last
        run closed cleanly): the unfinished log line cut off, and the graph rebuilt."""
        if not self.crashed:
            return []
        lines = []
        if self.torn_tail is not None:
            lines.append("the last run did not close cleanly; an unfinished last line of the "
                         f"change log was set aside at {self.torn_tail}")
        if self.rebuilt and self._graph_existed is False:
            lines.append("the last run did not close cleanly and the graph was missing, so it "
                         "was rebuilt from the log")
        elif self.rebuilt_aside is not None:
            lines.append("the last run did not close cleanly and the graph did not match the "
                         "change log, so it was rebuilt from the log; the old graph is set "
                         f"aside at {self.rebuilt_aside}")
        elif self.rebuilt:
            lines.append("the last run did not close cleanly and the graph did not match the "
                         "change log, so it was rebuilt from the log")
        elif not lines:
            lines.append("the last run did not close cleanly; the graph matches the change log")
        return lines

    def info(self) -> dict:
        """Where the log stands: the last change number, how many own records there are, and
        the highest record read from each other copy."""
        return self._call(lambda: {"last_change": self._next_n - 1,
                                   "own_records": len(self._own_records),
                                   "positions": dict(self._positions)})

    def refuse_outside(self, helper: str, request, headline: str, reason: str) -> Outcome:
        """Note a request that a channel refused before it reached `submit` (it is written to
        refusals.jsonl like any refusal) and return the refused outcome."""
        def run():
            out = self._outcome("refused", helper, headline, reason)
            self._log_refusal(helper, request, out)
            return out
        return self._call(run)

    def snapshot(self) -> dict:
        """The whole graph as `Store.snapshot()` gives it, read on the writer thread."""
        return self._call(lambda: self._store.snapshot())

    def why_refused(self, refusal_id: str) -> dict | None:
        """`Store.why_refused`: why a record was refused on arrival (None if unknown id)."""
        return self._call(lambda: self._store.why_refused(refusal_id))

    def settle(self, clash_id: str, winner_copy: str, owner_private_key) -> Outcome:
        """Settle a waiting clash with the owner's key: the value written by `winner_copy`
        wins and is set on the item. Blocks until done; never raises because of its arguments.

        The key must be this copy's owner key (its id must equal the id of `owner.pub`);
        the clash must exist and be waiting; `winner_copy` must be the copy of one of its
        two values. The change is applied, then signed as a record from `owner` with the next
        own seq and logged as an `own` entry, so the other copy re-checks it on arrival like
        any other record (`sync` carries it). Returns `accepted` (with `seq` and the item),
        `refused` (wrong key) or `invalid` (no such clash, already settled, winner not
        offered). It is not reachable from `submit`, `serve` or a slip: only a program
        holding the owner's private key can call it.
        """
        return self._call(lambda: self._settle(clash_id, winner_copy, owner_private_key))

    def _settle(self, clash_id, winner_copy, owner_private_key) -> Outcome:
        def no(kind, headline, reason, **kw):
            out = self._outcome(kind, OWNER, headline, reason, **kw)
            self._log_refusal(OWNER, {"action": "settle_clash", "clash_id": clash_id,
                                      "winner_copy": winner_copy}, out)
            return out

        if self._failed:
            return no("invalid", "All-Nighter stopped", self._failed)
        try:
            same_key = keys.key_id(owner_private_key.public_key()) == self._owner_key_id
        except Exception:
            same_key = False
        if not same_key:
            return no("refused", "not the owner's key",
                      "Only the key that matches this copy's owner.pub can settle a clash.")
        if not isinstance(clash_id, str) or not isinstance(winner_copy, str):
            return no("invalid", "bad settle request",
                      "The clash id and the winning copy must be text.")
        info = self._store.explain_clash(clash_id)
        if info is None:
            return no("invalid", "no such clash", f"This copy has no clash {clash_id}.")
        item_id = info["item_id"]
        if info["status"] != "waiting":
            return no("invalid", "already settled", f"Clash {clash_id} is already settled.",
                      item_id=item_id)
        wins = [v for v in info["values"] if v["copy"] == winner_copy]
        if len(wins) != 1 or len(info["values"]) != 2:
            offered = ", ".join(sorted({v["copy"] for v in info["values"]}))
            return no("invalid", "that copy has no value here",
                      f"Pick one of the copies that wrote a value: {offered}.", item_id=item_id)
        winner = wins[0]
        loser = next(v for v in info["values"] if v is not winner)
        state = self._ledger.clashes.get(clash_id)
        if state is None or state.base is None:
            return no("invalid", "no such clash", f"This copy has no clash {clash_id}.",
                      item_id=item_id)
        action = {"action": "settle_clash", "clash_id": clash_id, "item_id": item_id,
                  "field": info["field"], "value": winner["value"],
                  "winner_copy": winner["copy"], "winner_seq": winner["seq"],
                  "loser_copy": loser["copy"], "loser_seq": loser["seq"],
                  "loser_value": loser["value"],
                  "base": state.base}
        seq, at = self._next_seq, _now()
        try:
            set_field = self._store.apply_settlement(
                action, self._owner_key_id, self.copy.name, seq, at,
                self._ledger.settlement_helpers(action))
        except ClashError as e:
            return no("invalid", "the settlement is not valid", f"{e}.", item_id=item_id)
        try:
            record = make_record(seq, self.copy.name, OWNER, at, action, owner_private_key,
                                 self._seen())
            self._append(self.copy.changes_path, own_entry(self._next_n, record))
        except Exception:
            self._failed = ("A change was applied but could not be written to the change log; "
                            "All-Nighter has stopped. Restart it and rebuild the graph.")
            return self._outcome("invalid", OWNER, "All-Nighter stopped", self._failed,
                                 item_id=item_id)
        self._next_seq = seq + 1
        self._next_n += 1
        self._own_records.append(record)
        self._ledger.settled(record, set_field)
        return self._outcome(
            "accepted", OWNER, f"{OWNER}: settled {clash_id}",
            f"{info['field']} on {item_id} is now {winner['value']!r} (from {winner['copy']}).",
            seq=seq, item_id=item_id, current_value=winner["value"])

    def upgrade_kinds(self, kinds_bytes: bytes, owner_private_key) -> Outcome:
        """Put a newer kinds file in force with the owner's key. Blocks until done; never raises
        because of its arguments.

        The key must be this copy's owner key; the file must be a readable kinds file that only
        adds to the kinds in force (`kindsupgrade.problems`; the refusal names the kind, link or
        field). The record, an `upgrade_kinds` signed as `owner` with the copy's next own seq
        and carrying the file's whole text, is logged first and then the kinds are put in force, so
        the other copies re-check it on arrival like any other record (`sync` carries it). Returns
        `accepted` (with `seq`), `refused` (wrong key) or `invalid` (not a kinds file, does more
        than add, or already in force). It is not reachable from `submit`, `serve` or a slip."""
        return self._call(lambda: self._upgrade_kinds(kinds_bytes, owner_private_key))

    def _upgrade_kinds(self, kinds_bytes, owner_private_key) -> Outcome:
        def no(kind, headline, reason):
            out = self._outcome(kind, OWNER, headline, reason)
            self._log_refusal(OWNER, {"action": kindsupgrade.ACTION}, out)
            return out

        if self._failed:
            return no("invalid", "All-Nighter stopped", self._failed)
        try:
            same_key = keys.key_id(owner_private_key.public_key()) == self._owner_key_id
        except Exception:
            same_key = False
        if not same_key:
            return no("refused", "not the owner's key",
                      "Only the key that matches this copy's owner.pub can upgrade the kinds.")
        if not isinstance(kinds_bytes, bytes):
            return no("invalid", "not a kinds file", "The newer kinds file must be bytes.")
        try:
            text = kinds_bytes.decode("utf-8")
            new = kindsupgrade.read(kinds_bytes)
        except (UnicodeDecodeError, kindsupgrade.UpgradeError) as e:
            return no("invalid", "not a kinds file", f"{e}.")
        if new.sha256 in self.copy.kinds_history:
            return no("invalid", "already in force",
                      "This copy has these kinds in force already; nothing to upgrade.")
        wrong = kindsupgrade.problems(self.copy.kinds, new)
        if wrong and kindsupgrade.held(self.copy.kinds, new):
            return no("invalid", "already in force",
                      "The kinds in force here hold everything in this file already; nothing to upgrade.")
        if wrong:
            return no("invalid", "the newer kinds do more than add",
                      "Only adding is taken: " + "; ".join(wrong) + ".")
        old = self.copy.kinds
        action = kindsupgrade.make_action(text, old.sha256)
        seq, at = self._next_seq, _now()
        if (big := too_big_reason(export_size(seq, self.copy.name, OWNER, at, action,
                                              self._seen()))) is not None:
            return no("invalid", "the record is too big to share", big)
        try:
            record = make_record(seq, self.copy.name, OWNER, at, action, owner_private_key,
                                 self._seen())
            self._append(self.copy.changes_path, own_entry(self._next_n, record))
        except Exception:
            self._failed = ("A kinds upgrade could not be written to the change log; "
                            "All-Nighter has stopped. Restart it.")
            return self._outcome("invalid", OWNER, "All-Nighter stopped", self._failed)
        self._next_seq = seq + 1
        self._next_n += 1
        self._own_records.append(record)
        try:
            self._take_kinds(new)
        except Exception:
            self._failed = ("The kinds upgrade was logged but could not be put in force; "
                            "All-Nighter has stopped. Restart it.")
            return self._outcome("invalid", OWNER, "All-Nighter stopped", self._failed, seq=seq)
        return self._outcome("accepted", OWNER, f"{OWNER}: kinds upgrade",
                             "The newer kinds are in force: "
                             + "; ".join(kindsupgrade.additions(old, new)) + ".", seq=seq)

    def reload_slips(self) -> None:
        def run():
            self._book, self.slip_errors = load_slipbook(self.copy)
            self._store.project_permissions(slip_views(self._book))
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
            return out("invalid", helper, "All-Nighter stopped", self._failed)
        if not isinstance(helper, str) or not HELPER_NAME.fullmatch(helper):
            return out("invalid", helper, "bad helper name",
                       "The helper name is not a valid name like \"cloud-helper\".")
        if helper == OWNER:
            return out("invalid", helper, "bad helper name",
                       f"The name {OWNER!r} is reserved for the owner's own records; "
                       "no helper can use it.")
        if not isinstance(request, dict):
            return out("invalid", helper, "not a request", "A request must be a dict.")
        if "helper" in request:
            return out("invalid", helper, "request names a helper",
                       "A request may not carry a helper key; the channel sets who is asking.")
        if (request.get("action") == "add_item" and "item_id" not in request
                and isinstance(request.get("kind"), str)):
            request = {**request, "item_id": actions.new_item_id(request["kind"],
                                                                 self.copy.name)}
        private, why_not = self._signing_key(helper)
        if private is None:
            slip = self._book.current(helper)
            return out("refused", helper, f"{helper} cannot sign on this copy", why_not,
                       slip_version=slip.version if slip else None)
        if request.get("action") in PERSON_ACTIONS:
            return self._decide_person_record(helper, request, private)
        try:
            action = actions.from_dict(request, self.copy.kinds)
            actions.validate(action, self.copy.kinds, self.copy.name)
        except Exception as e:
            return out("invalid", helper, "request is not valid", f"{e}.")
        item = None if isinstance(action, (actions.AddLink, actions.RemoveLink)) \
            else action.item_id
        facts = self._store.facts_for(action)
        try:
            actions.validate_with_facts(action, facts, self.copy.kinds)
        except InvalidAction as e:
            return out("invalid", helper, "request is not valid", f"{e}.", item_id=item)
        verdict = self._slip_verdict(helper, action, facts)
        if not verdict.allowed:
            return out("refused", helper, verdict.headline, verdict.reason,
                       item_id=item, missing=verdict.missing,
                       slip_version=verdict.slip_version)
        if isinstance(action, actions.EditField) and \
                self._ledger.waiting_on(action.item_id, action.field) is not None:
            return out("refused", helper, f"{item} {action.field} is waiting for a person",
                       f"Both copies changed {action.field} on {item} while apart, and the "
                       "owner has not settled it yet, so nothing can edit it on this copy.",
                       item_id=item, slip_version=verdict.slip_version)
        if (big := self._size_problem(helper, actions.to_dict(action))) is not None:
            return out("invalid", helper, "the record is too big to share", big, item_id=item,
                       slip_version=verdict.slip_version)
        at = _now()  # the record's own time: the item's `at` on an add-only copy is this
        result = self._store.apply(action, helper, facts, at=at, origin=self.copy.name, local=True)
        if result.outcome == "stale":
            return out("stale", helper, f"{item} changed since you read it",
                       f"{result.detail}.", item_id=item, slip_version=verdict.slip_version,
                       current_value=result.current_value)
        if result.outcome != "applied":
            return out("invalid", helper, "request is not valid", f"{result.detail}.",
                       item_id=item, slip_version=verdict.slip_version)
        outcome, record = self._record_own(helper, private, actions.to_dict(action), at,
                                           result.detail, item, verdict.slip_version)
        if record is not None:
            self._ledger.applied(record)
            self._removed(action)
        return outcome

    def _size_problem(self, helper, action_dict) -> str | None:
        """Plain words if the record this copy would sign for the action is longer than a sync
        line holds, else None. Checked before anything is applied, signed or logged."""
        return too_big_reason(export_size(self._next_seq, self.copy.name, helper, _now(),
                                          action_dict, self._seen()))

    def _record_own(self, helper, private, action_dict, at, detail, item, slip_version):
        """Sign and log an action the store has applied: `(accepted outcome, record)`, or, if
        the log cannot be written, `(invalid outcome, None)` and the gatekeeper stops."""
        out = self._outcome
        seq = self._next_seq
        try:
            record = make_record(seq, self.copy.name, helper, at, action_dict, private,
                                 self._seen())
            self._append(self.copy.changes_path, own_entry(self._next_n, record))
        except Exception:
            self._failed = ("A change was applied but could not be written to the change log; "
                            "All-Nighter has stopped. Restart it and rebuild the graph.")
            return out("invalid", helper, "All-Nighter stopped", self._failed, item_id=item), None
        self._next_seq = seq + 1
        self._next_n += 1
        self._own_records.append(record)
        return out("accepted", helper, f"{helper}: {detail}", f"{detail}.", seq=seq,
                   item_id=item, slip_version=slip_version), record

    def _decide_person_record(self, helper, request, private) -> Outcome:
        """A person's signed change of mind or demo statement: checked like an arriving one
        (`_change_problem`), then applied in one batch, signed with the person's carrier key and
        logged."""
        out = self._outcome
        slip = self._book.current(helper)
        version = slip.version if slip else None
        try:
            action = actions.from_dict(request, self.copy.kinds)
            actions.validate(action, self.copy.kinds, self.copy.name)
            st = _parse_person_statement(action)
        except Exception as e:
            return out("invalid", helper, "request is not valid", f"{e}.", slip_version=version)
        item = _item_of(st)
        slip, problem = _slip_for_record(self._book, helper, self.copy.name, self._next_seq)
        problem = self._change_problem(helper, self.copy.name, action, st, slip, problem)
        if problem is not None:
            step, headline, reason = problem
            return out("refused" if step == "slip" else "invalid", helper, headline, reason,
                       item_id=item, slip_version=version)
        if (why := rights.starter_problem(st) if rights.is_statement(st) else None) is not None:
            return out("invalid", helper, "the rights drop a kind the starter names", why,
                       item_id=item, slip_version=version)
        if rights.is_statement(st) and self._facts_fit(st):  # the facts first, so a statement that does not fit says that (as `_check_person_statement` does)
            why = rights.stale_problem(st, self._store.connection)
        else:
            why = None
        if why is not None:
            return out("invalid", helper, "the rights in force changed", why,
                       item_id=item, slip_version=version)
        if (big := self._size_problem(helper, actions.to_dict(action))) is not None:
            return out("invalid", helper, "the record is too big to share", big,
                       item_id=item, slip_version=version)
        at = _now()
        result = _apply_person_statement(self._store, st, at, self.copy.name)
        if result.outcome != "applied":
            return out("invalid", helper, "request is not valid", f"{result.detail}.",
                       item_id=item, slip_version=version)
        outcome, _ = self._record_own(helper, private, actions.to_dict(action), at,
                                      result.detail, item, version)
        return outcome

    def _facts_fit(self, st) -> bool:
        """Whether a rights statement fits this copy's graph (`rights.check_facts`); the apply step
        that follows says why when it does not."""
        try:
            rights.check_facts(st, rights.facts(self._store, st), self.copy.name)
        except changes.ChangeError:  # a DemoError is one; the id and copy checks raise the plain kind
            return False
        return True

    def _change_problem(self, helper, copy_name, action, st, slip,
                        cut_problem=None) -> tuple[str, str, str] | None:
        """`(step, headline, reason)` for what is wrong with a person's signed record (a change of
        mind or a demo statement): its signer and its passkey signature, or None. One function
        for both, so they get the same checks in the same order. Step is `slip` (the person's
        slip does not back it) or `invalid`. (The demo-only tampered gatekeeper overrides this
        for local writes.)"""
        if cut_problem is not None:  # `_slip_for_record`: no passkey slip backs a record before the cut-off
            return cut_problem
        noun, with_article = "change", "a change"
        if isinstance(action, actions.PersonStatement):
            if isinstance(st, (demo.DemoSteps, demo.DemoRun)):
                noun, with_article = "demo step or run", "a demo step or run"
            elif st.what == "judgment":
                noun, with_article = "judgment", "a judgment"
            elif st.what == "overturn":
                noun, with_article = "overturn", "an overturn"
            elif st.what == "list-helper":
                noun, with_article = "listing", "a listing"
            elif st.what == "end-listing":
                noun, with_article = "ending of a listing", "the ending of a listing"
            elif st.what == "rights":
                noun, with_article = "rights", "the team's rights"
            elif st.what == "ask answer":
                noun, with_article = "answer to an ask", "an answer to an ask"
            else:
                noun, with_article = "event or answers", "an event or answers list"
        if slip is None or not slip.is_person:
            return ("slip", "a helper cannot answer an ask" if noun == "answer to an ask"
                    else f"a helper cannot sign {with_article}",
                    f"{helper} is not a person: its slip holds no passkey or GitHub key, so "
                    f"nothing it signs can be a person's {noun}.")
        if st.person != helper:
            return ("invalid", "the statement names another person",
                    f"The statement is for {st.person}, but {helper} signed the record.")
        if st.copy != copy_name:
            return ("invalid", "the statement names another copy",
                    f"The statement is for copy {st.copy}, but the record is from {copy_name}.")
        if slip.form == "github":
            if action.github_sig is None:
                return ("slip", "this person signs with GitHub",
                        f"{helper}'s slip (version {slip.version}) holds a GitHub key, so a "
                        f"{noun} that is not signed with that key is refused.")
            why = sshkeys.signature_problem(slip.github_key, action.github_sig,
                                               action.statement)
            if why is not None:
                return ("slip", f"the GitHub signature does not match this {noun}",
                        f"{why[:1].upper()}{why[1:]}; {helper}'s GitHub key did not sign "
                        "exactly this statement.")
            return None
        if action.github_sig is not None:
            return ("slip", "this person signs with a passkey",
                    f"{helper}'s slip (version {slip.version}) holds a passkey, so a {noun} "
                    "signed with a GitHub key is refused.")
        if action.credential != slip.credential:
            return ("slip", "the passkey is not the one in the slip",
                    f"The credential sent is not the one in {helper}'s slip "
                    f"(version {slip.version}).")
        why = _assertion_problem(action, slip)
        if why is not None:
            return ("slip", f"the passkey signature does not match this {noun}",
                    f"{why[:1].upper()}{why[1:]}; {helper}'s passkey did not sign exactly this "
                    "statement.")
        return None

    def _seen(self) -> dict:
        """What this copy has read of the other copies right now, for the next record it
        signs: the read positions, which never hold this copy's own name."""
        return dict(self._positions)

    def _signing_key(self, helper: str):
        """(the helper's private key, None), or (None, why not). The key must be held in
        keys/, match the key in the newest slip for the helper, and the slip must name
        this copy."""
        try:
            held = load_helper_key(self.copy, helper)
        except CopyError as e:
            return None, f"{e}."
        if held is None:
            return None, f"This copy holds no key for {helper}, so it cannot sign for it."
        slip = self._book.current(helper)
        if slip is None or slip.key_id is None:
            return None, f"{helper}'s newest slip names no key, so nothing it signs could be checked."
        if slip.key_id != keys.key_id(held.public_key()):
            return None, f"The key held for {helper} is not the key in its slip (version {slip.version})."
        if slip.copy != self.copy.name:
            return None, (f"{helper}'s slip (version {slip.version}) binds it to copy "
                          f"{slip.copy}, not {self.copy.name}.")
        return held, None

    def _slip_verdict(self, helper: str, action, facts) -> Verdict:
        """The slip check for a local write. (The demo-only tampered gatekeeper overrides it.)"""
        return self._book.check(helper, action, facts)

    @staticmethod
    def _append(path: Path, record: dict) -> None:
        if path.name == "changes.jsonl":
            line = entry_line(record)
        else:
            line = json.dumps(record, separators=(",", ":"), allow_nan=False) + "\n"
        with open(path, "a", encoding="utf-8", newline="") as f:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())

    # -- one arriving record (writer thread) --

    def _receive(self, obj) -> ArrivalOutcome:
        try:
            return self._arrive(obj)
        except Exception as e:  # nothing another copy sends may crash the gatekeeper
            return self._stopped(None, "could not be handled",
                                 f"The record could not be handled ({type(e).__name__}).")

    @staticmethod
    def _stopped(record, headline, reason) -> ArrivalOutcome:
        r = record if isinstance(record, dict) else {}
        return ArrivalOutcome("stopped", r.get("copy"), r.get("seq"), r.get("helper"),
                              _short(headline, HEADLINE_MAX), _short(reason, REASON_MAX))

    def _arrive(self, obj) -> ArrivalOutcome:
        if self._failed:
            return self._stopped(None, "All-Nighter stopped", self._failed)
        try:
            record = parse_record(obj)
            canonical(record)  # must be writable to the log exactly as it is
        except Exception as e:
            return self._stopped(None, "not a record", f"The record is not readable ({e}).")
        origin, seq, helper = record["copy"], record["seq"], record["helper"]

        def done(kind, headline, reason, **kw):
            return ArrivalOutcome(kind, origin, seq, helper, _short(headline, HEADLINE_MAX),
                                  _short(reason, REASON_MAX), **kw)

        if origin == self.copy.name:
            return done("skipped", "this copy's own record", "A record from this copy is "
                        "never taken back in.")
        position = self._positions.get(origin, 0)
        if seq <= position:
            return done("skipped", "already handled",
                        f"Record {seq} from {origin} was handled already.")
        if seq > position + 1:
            return self._stopped(record, "a record is missing",
                                 f"record {position + 1} from {origin} is missing")
        at = _now()

        def forged(headline, reason):
            return self._stopped(record, headline, reason)

        bad_sig = f"bad signature on record {seq} from {origin}"
        if is_settlement(record) or is_upgrade(record):
            # step 3 for an owner's record: the owner's key, no slip and no slip-copy binding
            what = "settlement" if is_settlement(record) else "kinds upgrade"
            if not verify_record(record, self.copy.owner_public_key):
                return forged(bad_sig, f"The {what}'s signature does not verify with the "
                                       "owner's key: it was changed, or signed with another key.")
            if is_upgrade(record):
                return self._waiting(record) or self._arrive_upgrade(record, at, done)
            return self._waiting(record) or self._arrive_settlement(record, at, done)
        slip = self._book.current(helper)
        version = slip.version if slip else None
        # step 3: the signature and the helper's copy, from the newest slip this copy knows.
        # A record that fails here is not logged and does not move the read position.
        if slip is None:
            return forged(bad_sig, f"This copy knows no slip for {helper}, so the signature "
                                   "cannot be checked.")
        if slip.key is None:
            return forged(bad_sig, f"{helper}'s newest slip (version {version}) has no key, "
                                   "so the signature cannot be checked.")
        if not verify_record(record, slip.key):
            return forged(bad_sig, f"The record's signature does not verify with {helper}'s key "
                                   f"in its slip (version {version}): it was changed, or "
                                   "signed with another key.")
        if slip.copy != origin:
            return forged(f"forged record {seq} from {origin}",
                          f"{helper}'s slip (version {version}) binds it to copy {slip.copy}, "
                          f"so it cannot write records for {origin}.")
        # a signed record waits until this copy has read all its writer had read (docs/sync.md)
        waiting = self._waiting(record)
        if waiting is not None:
            return waiting
        if record["action"].get("action") in PERSON_ACTIONS:
            return self._arrive_person_record(record, slip, at, done)
        # step 4 and 5: shape and facts, from THIS copy's store
        try:
            action = actions.from_dict(record["action"], self.copy.kinds)
            actions.validate(action, self.copy.kinds, origin)
            facts = self._store.facts_for(action)
            actions.validate_with_facts(action, facts, self.copy.kinds)
        except InvalidAction as e:
            return self._refuse(record, at, _verdict(
                "invalid", "the change is not valid here", f"{e}.", slip_version=version))
        # step 6: the newest slip this copy knows
        verdict = self._book.check(helper, action, facts)
        if not verdict.allowed:
            return self._refuse(record, at, _verdict(
                "slip", verdict.headline, verdict.reason, verdict.missing,
                verdict.slip_version))
        # step 7: what this copy and the sender had each seen decides how an edit is taken
        decision = (self._ledger.decide(record) if isinstance(action, actions.EditField)
                    else None)
        if decision is not None and decision.kind != "normal":
            return self._arrive_concurrent(record, action, at, decision, verdict, done)
        # step 8: apply
        result = self._store.apply(action, helper, facts, at=record["at"], origin=origin)
        if result.outcome == "applied":
            entry = received_entry(self._next_n, at, record)
            if not self._log_arrival(entry):
                return self._stopped(record, "All-Nighter stopped", self._failed)
            self._ledger.applied(record)
            self._removed(action)
            return done("received", f"{helper}: {result.detail}", f"{result.detail}.",
                        slip_version=verdict.slip_version)
        if result.outcome == "stale":
            return self._stale(record, at, result.current_value, result.detail, verdict, done)
        return self._refuse(record, at, _verdict(
            "invalid", "the change is not valid here", f"{result.detail}.",
            slip_version=verdict.slip_version))

    def _waiting(self, record: dict) -> ArrivalOutcome | None:
        """`waiting` if the record's signed `seen` names a record of a third copy that this copy
        has not read yet; otherwise None. A waiting record is not logged and the read position
        does not move: the next pull reads it again. A record that claims to have read more of
        this copy's own records than this copy has written is stopped: it could never be
        satisfied, and would hold back every record that depends on it."""
        own = self.copy.name
        claimed = record["seen"].get(own, 0)
        if claimed > self._next_seq - 1:
            return self._stopped(
                record, f"record {record['seq']} from {record['copy']} reads what was never written",
                f"It claims to have read records this copy never wrote: its writer says it had read "
                f"{own} record {claimed}; this copy has written {self._next_seq - 1}.")
        need =tuple(sorted((c, n) for c, n in record["seen"].items()
                            if c != self.copy.name and self._positions.get(c, 0) < n))
        if not need:
            return None
        what = ", ".join(f"record {n} from {c}" for c, n in need)
        origin, seq = record["copy"], record["seq"]
        return ArrivalOutcome(
            "waiting", origin, seq, record["helper"],
            _short(f"record {seq} from {origin} is waiting", HEADLINE_MAX),
            _short(f"Its writer had read {what}; this copy has not. It waits, and the records "
                   f"after it from {origin} wait behind it.", REASON_MAX),
            waiting_for=need)

    def _arrive_person_record(self, record: dict, slip, at: str, done) -> ArrivalOutcome:
        """A change of mind or demo statement whose carrier signature has been checked: it must
        be a person's (a slip with a passkey), the passkey must have signed exactly its statement,
        and the statement must fit this copy's graph; then all of it is applied in one batch."""
        origin, helper, version = record["copy"], record["helper"], slip.version
        try:
            action = actions.from_dict(record["action"], self.copy.kinds)
            actions.validate(action, self.copy.kinds, origin)
            st = _parse_person_statement(action)
        except InvalidAction as e:
            return self._refuse(record, at, _verdict(
                "invalid", "the change is not valid here", f"{e}.", slip_version=version))
        eff, problem = _slip_for_record(self._book, helper, origin, record["seq"])
        problem = self._change_problem(helper, origin, action, st, eff, problem)
        if problem is not None:
            step, headline, reason = problem
            return self._refuse(record, at, _verdict(step, headline, reason,
                                                     slip_version=version))
        result = _apply_person_statement(self._store, st, record["at"], origin, arrived=True)
        if result.outcome != "applied":
            return self._refuse(record, at, _verdict(
                "invalid", "the change is not valid here", f"{result.detail}.",
                slip_version=version))
        if not self._log_arrival(received_entry(self._next_n, at, record)):
            return self._stopped(record, "All-Nighter stopped", self._failed)
        return done("received", f"{helper}: {result.detail}", f"{result.detail}.",
                    slip_version=version)

    def _removed(self, action) -> None:
        """An item was removed (here or by a record that arrived): its waiting clashes are
        closed (docs/clashes.md). The store is changed first; a failure here stops the
        gatekeeper like any other write that cannot be finished."""
        if isinstance(action, actions.RemoveItem):
            try:
                self._store.close_clashes_on(action.item_id)
            except Exception:
                self._failed = ("A removal was applied but its clashes could not be closed; "
                                "All-Nighter has stopped. Restart it and rebuild the graph.")
                raise
            self._ledger.removed(action.item_id)

    def _stale(self, record, at, current, detail, verdict, done) -> ArrivalOutcome:
        """An edit that changes nothing here: logged as stale, the graph is unchanged."""
        if not self._log_arrival(stale_entry(self._next_n, at, record, current)):
            return self._stopped(record, "All-Nighter stopped", self._failed)
        self._ledger.unapplied(record)
        return done("stale", f"{record['helper']}: changed here since it was read",
                    f"{detail}.", slip_version=verdict.slip_version)

    def _arrive_concurrent(self, record, action, at, d, verdict, done) -> ArrivalOutcome:
        """An incoming edit that the sender wrote without having seen this copy's latest
        write to the field (docs/clashes.md): the ledger's decision `d` says what it is."""
        origin, helper = record["copy"], record["helper"]
        version = verdict.slip_version
        field = f"{action.item_id} {action.field}"
        if d.kind in ("same", "frozen"):
            current = self._ledger.current.get((action.item_id, action.field))
            why = (f"{field} already holds that value" if d.kind == "same" else
                   f"{field} is waiting in a clash between two other copies")
            return self._stale(record, at, current, why, verdict, done)
        if d.kind == "superseded":
            if not self._log_arrival(superseded_entry(self._next_n, at, record, d.clash_id)):
                return self._stopped(record, "All-Nighter stopped", self._failed)
            self._ledger.unapplied(record)
            return done("superseded", f"{helper}: the owner settled {action.field} meanwhile",
                        f"{field} was settled in {d.clash_id} by the owner without this "
                        "change; the owner's value stands.", slip_version=version,
                        clash_id=d.clash_id)
        try:
            if d.kind == "update":
                self._store.apply_clash_update(d.clash_id, d.side, d.dissolve)
            else:
                self._store.apply_clash(self._ledger.clash_item(record, d))
        except Exception as e:  # a duplicate clash or any other error: nothing is logged
            return self._stopped(record, "could not record the clash",
                                 f"The clash could not be written ({type(e).__name__}).")
        if d.kind == "update":
            if not self._log_arrival(clash_update_entry(self._next_n, at, record, d.clash_id)):
                return self._stopped(record, "All-Nighter stopped", self._failed)
            self._ledger.clash_updated(record, d)
            if d.dissolve:
                return done("clash_update", f"{helper}: {action.field} now agrees",
                            f"{origin} changed {field} again before it knew of {d.clash_id}, "
                            "and the two sides now hold the same value; the clash is dropped.",
                            slip_version=version, clash_id=d.clash_id)
            return done("clash_update", f"{helper}: newer {action.field} in a clash",
                        f"{origin} changed {field} again before it knew of {d.clash_id}; "
                        "its side of the clash now holds the newer value.",
                        slip_version=version, clash_id=d.clash_id)
        if not self._log_arrival(clash_entry(self._next_n, at, record, d.clash_id, d.base)):
            return self._stopped(record, "All-Nighter stopped", self._failed)
        self._ledger.clash_made(record, d)
        return done("clash", f"{helper}: both copies changed {action.field}",
                    f"{field} was changed on {origin} and here while apart; both values are "
                    f"kept in {d.clash_id} until the owner settles it.",
                    slip_version=version, clash_id=d.clash_id)

    def _arrive_settlement(self, record: dict, at: str, done) -> ArrivalOutcome:
        """A settlement whose owner signature has been checked: the store re-checks it against
        its own Clash like any other change (nothing here touches slips)."""
        act = record["action"]
        try:
            set_field = self._store.apply_settlement(
                act, self._owner_key_id, record["copy"], record["seq"], record["at"],
                self._ledger.settlement_helpers(act))
        except ClashError as e:
            return self._refuse(record, at, _verdict(
                "invalid", "the settlement is not valid here", f"{e}."))
        if not self._log_arrival(received_entry(self._next_n, at, record)):
            return self._stopped(record, "All-Nighter stopped", self._failed)
        self._ledger.settled(record, set_field)
        return done("received", f"{OWNER}: settled {act['clash_id']}",
                    f"{act['field']} on {act['item_id']} is now {act['value']!r}.",
                    clash_id=act["clash_id"])

    def _arrive_upgrade(self, record: dict, at: str, done) -> ArrivalOutcome:
        """A kinds upgrade whose owner signature has been checked: it is taken when the file only
        adds to the kinds in force here, whatever it upgrades from; one the kinds in force already
        hold is logged and changes nothing; one that each side lacks something of is refused
        (`kindsupgrade.step`). Records that use the new kinds come after it in its writer's own
        order, or name it in their signed `seen` and wait for it (`_waiting`)."""
        try:
            new = kindsupgrade.step(self.copy.kinds_history, self.copy.kinds, record["action"])
        except kindsupgrade.UpgradeError as e:
            return self._refuse(record, at, _verdict(
                "invalid", "the kinds upgrade is not taken here", f"{e}."))
        if new is not None:
            try:
                self._take_kinds(new)
            except Exception as e:
                self._failed = ("The kinds upgrade could not be put in force; All-Nighter has "
                                "stopped. Restart it and rebuild the graph.")
                return self._stopped(record, "All-Nighter stopped", f"{self._failed} ({e})")
        if not self._log_arrival(received_entry(self._next_n, at, record)):
            return self._stopped(record, "All-Nighter stopped", self._failed)
        if new is None:
            return done("received", f"{OWNER}: kinds upgrade already in force",
                        "The kinds in force here hold everything in this file already; nothing changed.")
        return done("received", f"{OWNER}: kinds upgrade taken",
                    "The newer kinds are in force here from this record on.")

    def _take_kinds(self, new) -> None:
        """Put newer kinds in force on this running gatekeeper: the store, the copy, the slip
        book and the permission layer. The slips are the ones already read (slips are read at
        start and by `reload_slips`, never by an upgrade); their layer gets the new kinds' Kind
        and Field items."""
        self._store.set_kinds(new)
        self.copy = dataclasses.replace(self.copy, kinds=new,
                                        kinds_history=(*self.copy.kinds_history, new.sha256))
        self._book = self._book.with_kinds(new)  # the slips this run holds, not the folder again
        self._store.project_permissions(slip_views(self._book))

    def _refuse(self, record: dict, at: str, verdict: dict) -> ArrivalOutcome:
        """Write the Refusal item, then log the refusal. A failure writing the item means
        nothing was logged and the caller stops reading that sender."""
        item = _refusal_item(record, verdict, at, self.copy.kinds)
        try:
            self._store.apply_refusal(item)
        except Exception as e:  # a duplicate id or any other error
            return self._stopped(record, "could not record the refusal",
                                 f"The refusal could not be written ({type(e).__name__}).")
        if not self._log_arrival(refused_entry(self._next_n, at, record, verdict)):
            return self._stopped(record, "All-Nighter stopped", self._failed)
        return ArrivalOutcome("refused", record["copy"], record["seq"], record["helper"],
                              verdict["headline"], verdict["reason"],
                              tuple(verdict["missing"]), verdict["slip_version"],
                              item.refusal_id)

    def _log_arrival(self, entry: dict) -> bool:
        try:
            self._append(self.copy.changes_path, entry)
        except Exception:
            self._failed = ("A record was handled but could not be written to the change log; "
                            "All-Nighter has stopped. Restart it and rebuild the graph.")
            return False
        self._next_n += 1
        rec = entry["record"]
        self._positions[rec["copy"]] = rec["seq"]
        return True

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
        log is replayed as written, refusal items included: slips are NOT re-checked, because
        each entry was checked when it arrived. A log that fails the structural or signature
        rules is not rebuilt from.
        """
        from .copy import CopyError
        try:
            copy = Copy.open(copy_dir)
        except CopyError as e:
            raise GatekeeperError(str(e)) from None
        fd = _take_copy_lock(copy, lock_attempts, lock_wait)
        try:
            try:  # the kinds in force come from the log: worked out again with the lock held
                copy = Copy.open(copy_dir)
            except CopyError as e:
                raise GatekeeperError(str(e)) from None
            return Gatekeeper._rebuild_locked(copy)
        finally:
            _drop_copy_lock(fd)

    @staticmethod
    def _rebuild_locked(copy: Copy) -> Path | None:
        entries, book, _ = _read_log(copy)
        if copy.graph_dir.is_dir():
            try:
                Store.open(copy.graph_dir, copy.kinds, index=False).close()  # is anything holding it?
            except relate.OperationalError as e:
                if _is_locked(e):
                    raise GatekeeperError(
                        "another program holds the store; stop All-Nighter before rebuilding"
                    ) from None
            except Exception:
                pass  # a damaged graph is what rebuild is for
        fresh = copy.root / f"graph.rebuilding-{_utc_stamp()}"
        if fresh.exists():
            shutil.rmtree(fresh)  # only ever our own half-built folder
        try:
            with Store.open(fresh, copy.born) as store:
                _replay(entries, store, keys.key_id(copy.owner_public_key), book)
                store.project_permissions(slip_views(book))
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
