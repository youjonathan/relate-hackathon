"""Signed change records and the log entries that hold them.

A record is one accepted change, signed by the gatekeeper with the helper's
private key. A copy's `changes.jsonl` holds log entries: its own records, and
records received from other copies (kept exactly as received, never re-signed),
plus the ones it refused. Pure formats: nothing here opens a database, and the
readers check shape only (not signatures, not slips, not the order of `n`
beyond gaps), because the gatekeeper needs the slips for that.
"""

import json
import re
from pathlib import Path

from . import actions, keys, kindsupgrade, schema
from .slips import HELPER_NAME, OWNER

_AT = re.compile(r"\A\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\Z")
MAX_RECORD_LINE = 1_000_000  # bytes: the longest line a sync reader takes (`sync.py`)
_SIG_LENGTH = 88  # a signature is the base64 of 64 bytes
_RECORD_KEYS = {"seq", "copy", "helper", "at", "action", "seen", "sig"}
_STEPS = ("slip", "invalid")
_KIND_KEYS = {
    "own": {"n", "kind", "record"},
    "received": {"n", "kind", "at", "record"},
    "refused": {"n", "kind", "at", "record", "verdict"},
    "stale": {"n", "kind", "at", "record", "current_value"},
    "clash": {"n", "kind", "at", "record", "clash_id", "base"},
    "clash_update": {"n", "kind", "at", "record", "clash_id"},
    "superseded": {"n", "kind", "at", "record", "clash_id"},
}
_CLASH_KINDS = ("clash", "clash_update", "superseded")
_SETTLE_KEYS = {"action", "clash_id", "item_id", "field", "value", "winner_copy", "winner_seq",
                "loser_copy", "loser_seq", "loser_value", "base"}
_VERDICT_KEYS = {"step", "headline", "reason", "missing", "slip_version"}


class RecordError(ValueError):
    """A record or log line that is not exactly the format; the message says why."""


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_value(v) -> bool:
    return isinstance(v, (str, int, float, bool))


# ---- records ---------------------------------------------------------------

def make_record(seq: int, copy: str, helper: str, at: str, action_dict: dict,
                private_key, seen: dict | None = None) -> dict:
    """`seen` is what the writing copy had read of the other copies when it wrote the record:
    `{other copy name: highest seq read}` (signed, so a sender cannot change it later)."""
    body = {"seq": seq, "copy": copy, "helper": helper, "at": at, "action": action_dict,
            "seen": dict(seen or {})}
    return {**body, "sig": keys.sign(private_key, canonical(body))}


def export_size(seq: int, copy: str, helper: str, at: str, action_dict: dict,
                seen: dict | None = None) -> int:
    """The bytes of the line `sync` writes for this record, newline included, signature
    included (a signature always has the same length)."""
    body = {"seq": seq, "copy": copy, "helper": helper, "at": at, "action": action_dict,
            "seen": dict(seen or {}), "sig": "x" * _SIG_LENGTH}
    return len(canonical(body)) + 1


def too_big_reason(size: int) -> str | None:
    """Plain words if a record line of `size` bytes is more than a sync can carry, else None."""
    if size <= MAX_RECORD_LINE:
        return None
    return (f"Written out, the record would be {size:,} bytes, and a copy reads at most "
            f"{MAX_RECORD_LINE:,} bytes in a line, so no other copy could take it (and it "
            "would block every later record from this copy). Make it smaller: fewer or "
            "shorter choices, or a shorter sentence or reason.")


def verify_record(record, public_key) -> bool:
    """True only for a good signature over the record without `sig`; never raises."""
    try:
        body = {k: v for k, v in record.items() if k != "sig"}
        return keys.verify(public_key, canonical(body), record["sig"])
    except Exception:
        return False


def parse_record(obj) -> dict:
    if not isinstance(obj, dict) or obj.keys() != _RECORD_KEYS:
        raise RecordError("a record needs exactly: seq, copy, helper, at, action, seen, sig")
    if not _is_int(obj["seq"]) or obj["seq"] < 1:
        raise RecordError("seq must be a whole number, 1 or more")
    for key in ("copy", "helper"):
        if not isinstance(obj[key], str) or not HELPER_NAME.fullmatch(obj[key]):
            raise RecordError(f"bad {key} name")
    if not isinstance(obj["at"], str) or not _AT.fullmatch(obj["at"]):
        raise RecordError("at must be a UTC time like 2026-11-26T12:00:00Z")
    if not isinstance(obj["sig"], str):
        raise RecordError("sig must be text")
    check_seen(obj["seen"], obj["copy"])
    act = obj["action"]
    is_settle = isinstance(act, dict) and act.get("action") == "settle_clash"
    is_upgrade_ = isinstance(act, dict) and act.get("action") == kindsupgrade.ACTION
    if obj["helper"] == OWNER and not (is_settle or is_upgrade_):
        raise RecordError("a record signed as owner must be a settle_clash or an upgrade_kinds")
    if is_settle:
        if obj["helper"] != OWNER:
            raise RecordError("only the owner can settle a clash")
        check_settlement(act)
        return obj
    if is_upgrade_:
        if obj["helper"] != OWNER:
            raise RecordError("only the owner can upgrade the kinds")
        if (why := kindsupgrade.shape_problem(act)) is not None:
            raise RecordError(why)
        return obj
    try:
        actions.from_dict(act)
    except actions.InvalidAction as e:
        raise RecordError(f"bad action: {e}") from None
    return obj


def check_seen(seen, own_copy: str) -> None:
    """`seen` maps other copies' names to the highest seq the writer had read (1 or more);
    the writer's own name is never in it. An empty map is fine."""
    if not isinstance(seen, dict):
        raise RecordError("seen must be a map of copy name to the highest record number read")
    for name, n in seen.items():
        if not isinstance(name, str) or not HELPER_NAME.fullmatch(name):
            raise RecordError("bad copy name in seen")
        if name == own_copy:
            raise RecordError("seen may not name the record's own copy")
        if not _is_int(n) or n < 1:
            raise RecordError("each number in seen must be a whole number, 1 or more")


def saw(record: dict, other: dict) -> bool:
    """Did `record` see `other` (both records)? Yes if `other` is an earlier record of the same
    copy, or the record's `seen` reaches `other`'s seq on `other`'s copy."""
    if other["copy"] == record["copy"]:
        return other["seq"] < record["seq"]
    return record["seen"].get(other["copy"], 0) >= other["seq"]


def check_settlement(act: dict) -> None:
    if act.keys() != _SETTLE_KEYS:
        raise RecordError("a settle_clash needs exactly: " + ", ".join(sorted(_SETTLE_KEYS)))
    for key in ("clash_id", "item_id"):
        if not isinstance(act[key], str) or not schema.ITEM_ID.fullmatch(act[key]):
            raise RecordError(f"bad {key} in settle_clash")
    if not isinstance(act["field"], str) or not schema.IDENTIFIER.fullmatch(act["field"]):
        raise RecordError("bad field in settle_clash")
    check_base(act["base"])
    for side in ("winner", "loser"):
        if not isinstance(act[f"{side}_copy"], str) or not HELPER_NAME.fullmatch(act[f"{side}_copy"]):
            raise RecordError(f"bad {side}_copy in settle_clash")
        if not _is_int(act[f"{side}_seq"]) or act[f"{side}_seq"] < 1:
            raise RecordError(f"{side}_seq must be a whole number, 1 or more")
    if act["winner_copy"] == act["loser_copy"]:
        raise RecordError("a settle_clash needs two different copies")
    for key in ("value", "loser_value"):
        if not schema.is_value(act[key]):
            raise RecordError(f"{key} in settle_clash must be a string, number or true/false")


def is_settlement(record) -> bool:
    """True for a record whose action is a settle_clash (shape is checked by parse_record)."""
    try:
        return record["action"]["action"] == "settle_clash"
    except (TypeError, KeyError):
        return False


def is_upgrade(record) -> bool:
    """True for a record whose action is an upgrade_kinds (shape is checked by parse_record)."""
    try:
        return record["action"]["action"] == kindsupgrade.ACTION
    except (TypeError, KeyError):
        return False


# ---- log entries -----------------------------------------------------------

def own_entry(n: int, record: dict) -> dict:
    return {"n": n, "kind": "own", "record": record}


def received_entry(n: int, at: str, record: dict) -> dict:
    return {"n": n, "kind": "received", "at": at, "record": record}


def refused_entry(n: int, at: str, record: dict, verdict: dict) -> dict:
    return {"n": n, "kind": "refused", "at": at, "record": record, "verdict": verdict}


def stale_entry(n: int, at: str, record: dict, current_value) -> dict:
    return {"n": n, "kind": "stale", "at": at, "record": record,
            "current_value": current_value}


def clash_entry(n: int, at: str, record: dict, clash_id: str, base: list) -> dict:
    """The record that arrived and clashed with this copy's own writes; `base` is the base
    vector, a sorted list of `[copy, seq]`: for each copy, the newest write of it that both
    sides had seen. Everything else (the two sides) is worked out again from the log, never
    stored."""
    return {"n": n, "kind": "clash", "at": at, "record": record, "clash_id": clash_id,
            "base": base}


def clash_update_entry(n: int, at: str, record: dict, clash_id: str) -> dict:
    """The record moved its copy's side of a waiting clash; the field itself did not change."""
    return {"n": n, "kind": "clash_update", "at": at, "record": record, "clash_id": clash_id}


def superseded_entry(n: int, at: str, record: dict, clash_id: str) -> dict:
    """The record was overtaken by the owner's settlement of `clash_id`; nothing changed."""
    return {"n": n, "kind": "superseded", "at": at, "record": record, "clash_id": clash_id}


def entry_line(entry: dict) -> str:
    return canonical(entry).decode("utf-8") + "\n"


def _check_verdict(v) -> None:
    if not isinstance(v, dict) or v.keys() != _VERDICT_KEYS:
        raise RecordError("verdict needs exactly: step, headline, reason, missing, slip_version")
    if v["step"] not in _STEPS:
        raise RecordError("verdict step must be slip or invalid")
    if not isinstance(v["headline"], str) or not isinstance(v["reason"], str):
        raise RecordError("verdict headline and reason must be text")
    if not isinstance(v["missing"], list) or not all(isinstance(m, str) for m in v["missing"]):
        raise RecordError("verdict missing must be a list of text")
    if v["slip_version"] is not None and not _is_int(v["slip_version"]):
        raise RecordError("verdict slip_version must be a whole number or null")


def check_base(v) -> None:
    """A base vector: a list of `[copy, seq]` pairs, one per copy, sorted by copy name."""
    if not isinstance(v, list):
        raise RecordError("base must be a list of [copy, seq] pairs")
    names = []
    for pair in v:
        if not isinstance(pair, list) or len(pair) != 2:
            raise RecordError("each base entry must be a [copy, seq] pair")
        copy, seq = pair
        if not isinstance(copy, str) or not HELPER_NAME.fullmatch(copy):
            raise RecordError("bad copy name in base")
        if not _is_int(seq) or seq < 1:
            raise RecordError("base seq must be a whole number, 1 or more")
        names.append(copy)
    if names != sorted(set(names)):
        raise RecordError("base must list each copy once, sorted by copy name")


def _no_constant(name: str):
    raise RecordError(f"{name} is not allowed")


def parse_entry(line: str) -> dict:
    if not isinstance(line, str) or not line.endswith("\n"):
        raise RecordError("the line is unfinished (no newline at the end)")
    try:
        e = json.loads(line, parse_constant=_no_constant)
    except json.JSONDecodeError as ex:
        raise RecordError(f"not valid JSON ({ex.msg})") from None
    if not isinstance(e, dict):
        raise RecordError("an entry must be an object")
    kind = e.get("kind")
    if not isinstance(kind, str) or kind not in _KIND_KEYS:
        raise RecordError("kind must be own, received, refused, stale, clash, clash_update or "
                          "superseded")
    if e.keys() != _KIND_KEYS[kind]:
        raise RecordError(f"a {kind} entry needs exactly: {', '.join(sorted(_KIND_KEYS[kind]))}")
    if not _is_int(e["n"]) or e["n"] < 1:
        raise RecordError("n must be a whole number, 1 or more")
    if "at" in e and (not isinstance(e["at"], str) or not _AT.fullmatch(e["at"])):
        raise RecordError("at must be a UTC time like 2026-11-26T12:00:00Z")
    parse_record(e["record"])
    if kind == "refused":
        _check_verdict(e["verdict"])
    if kind in _CLASH_KINDS:
        if is_settlement(e["record"]) or e["record"]["action"]["action"] != "edit_field":
            raise RecordError(f"a {kind} entry must hold a helper's edit_field record")
        if not isinstance(e["clash_id"], str) or not schema.ITEM_ID.fullmatch(e["clash_id"]):
            raise RecordError("bad clash_id")
    if kind == "clash":
        check_base(e["base"])
    if kind == "stale" and e["current_value"] is not None and not _is_value(e["current_value"]):
        raise RecordError("current_value must be a string, number, true/false or null")
    return e


def read_entries(path: str | Path) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    entries = []
    with open(path, "r", encoding="utf-8", newline="") as f:
        for number, line in enumerate(f, 1):
            try:
                e = parse_entry(line)
                if e["n"] != len(entries) + 1:
                    raise RecordError(f"n should be {len(entries) + 1}")
            except RecordError as ex:
                raise RecordError(f"{path.name} line {number}: {ex}") from None
            entries.append(e)
    return entries
