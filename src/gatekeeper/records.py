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

from . import actions, keys
from .slips import HELPER_NAME

_AT = re.compile(r"\A\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\Z")
_RECORD_KEYS = {"seq", "copy", "helper", "at", "action", "sig"}
_STEPS = ("signature", "slip", "invalid")
_KIND_KEYS = {
    "own": {"n", "kind", "record"},
    "received": {"n", "kind", "at", "record"},
    "refused": {"n", "kind", "at", "record", "verdict"},
    "stale": {"n", "kind", "at", "record", "current_value"},
}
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
                private_key) -> dict:
    body = {"seq": seq, "copy": copy, "helper": helper, "at": at, "action": action_dict}
    return {**body, "sig": keys.sign(private_key, canonical(body))}


def verify_record(record, public_key) -> bool:
    """True only for a good signature over the record without `sig`; never raises."""
    try:
        body = {k: v for k, v in record.items() if k != "sig"}
        return keys.verify(public_key, canonical(body), record["sig"])
    except Exception:
        return False


def parse_record(obj) -> dict:
    if not isinstance(obj, dict) or obj.keys() != _RECORD_KEYS:
        raise RecordError("a record needs exactly: seq, copy, helper, at, action, sig")
    if not _is_int(obj["seq"]) or obj["seq"] < 1:
        raise RecordError("seq must be a whole number, 1 or more")
    for key in ("copy", "helper"):
        if not isinstance(obj[key], str) or not HELPER_NAME.fullmatch(obj[key]):
            raise RecordError(f"bad {key} name")
    if not isinstance(obj["at"], str) or not _AT.fullmatch(obj["at"]):
        raise RecordError("at must be a UTC time like 2026-11-26T12:00:00Z")
    if not isinstance(obj["sig"], str):
        raise RecordError("sig must be text")
    try:
        actions.from_dict(obj["action"])
    except actions.InvalidAction as e:
        raise RecordError(f"bad action: {e}") from None
    return obj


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


def entry_line(entry: dict) -> str:
    return canonical(entry).decode("utf-8") + "\n"


def _check_verdict(v) -> None:
    if not isinstance(v, dict) or v.keys() != _VERDICT_KEYS:
        raise RecordError("verdict needs exactly: step, headline, reason, missing, slip_version")
    if v["step"] not in _STEPS:
        raise RecordError("verdict step must be signature, slip or invalid")
    if not isinstance(v["headline"], str) or not isinstance(v["reason"], str):
        raise RecordError("verdict headline and reason must be text")
    if not isinstance(v["missing"], list) or not all(isinstance(m, str) for m in v["missing"]):
        raise RecordError("verdict missing must be a list of text")
    if v["slip_version"] is not None and not _is_int(v["slip_version"]):
        raise RecordError("verdict slip_version must be a whole number or null")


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
        raise RecordError("kind must be own, received, refused or stale")
    if e.keys() != _KIND_KEYS[kind]:
        raise RecordError(f"a {kind} entry needs exactly: {', '.join(sorted(_KIND_KEYS[kind]))}")
    if not _is_int(e["n"]) or e["n"] < 1:
        raise RecordError("n must be a whole number, 1 or more")
    if "at" in e and (not isinstance(e["at"], str) or not _AT.fullmatch(e["at"])):
        raise RecordError("at must be a UTC time like 2026-11-26T12:00:00Z")
    parse_record(e["record"])
    if kind == "refused":
        _check_verdict(e["verdict"])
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
