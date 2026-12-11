"""Pins (docs/pins.md): a note pinned on a picture, kept with the picture and the spot, heard by the helper whose current
task serves the part, shown to the team. This module is the contract every piece of the pins build shares: the kind and
link names, the limits, the slip lines, and the writes. A pin, its picture, its replies and its states are helpers'
records, written through the running gatekeeper as the laptop's one helper identity after a person's click (`by` is the
person who clicked), the way `talkrecords.record_message` writes a Message. Never a person's signature, never a passkey
prompt. Helpers never write a pin; a helper may write a reply.

Every value is kept as text (the store takes text, bools, ints and floats; text is what every other record here uses and
what syncs without surprises): `n`, `width`, `height` and `seconds` as digits, the fractions `x`, `y`, `w`, `h` as decimal
text with at most six places (`0.4213`, `0`, `1`).

This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES` from here
(tests/test_fast_hooks.py). Everything else is imported inside the functions that need it."""

import math
import re
import secrets
from pathlib import Path

PICTURE = "Picture"
PIN = "Pin"
REPLY = "PinReply"
STATE = "PinState"
PICTURE_FIELDS = ("at", "by", "hash", "ext", "width", "height", "source", "seconds", "address")
PIN_FIELDS = ("at", "by", "n", "x", "y", "w", "h", "words", "drawn")
REPLY_FIELDS = ("at", "by", "words")
STATE_FIELDS = ("at", "by", "state")

SOURCES = ("demo-step", "pasted", "video-frame", "capture", "design-version")
STATES = ("open", "done", "wont")
PICTURE_EXTS = {"png": "image/png", "jpg": "image/jpeg"}
MAX_PICTURE_BYTES = 5 * 1024 * 1024
WORDS_MAX = 500
BY_MAX = 100
ADDRESS_MAX = 500
HASH = re.compile(r"[0-9a-f]{64}")
_BAD_CHAR = re.compile(r"[\x00-\x09\x0b-\x1f\x7f]")
_EPS = 1e-9

# the slip lines the laptop's helper needs to record pictures, pins, replies, states and a helper's hearing of a pin
SLIP_LINES = (
    f"add {PICTURE} ({', '.join(PICTURE_FIELDS)})",
    f"add {PIN} ({', '.join(PIN_FIELDS)})",
    f"add {REPLY} ({', '.join(REPLY_FIELDS)})",
    f"add {STATE} ({', '.join(STATE_FIELDS)})",
    f"link {PIN} PINNED_ON {PICTURE}",
    f"link {PICTURE} OF DemoStep",
    f"link {REPLY} OF {PIN}",
    f"link {STATE} OF {PIN}",
    f"link Heard OF {PIN}",
    f"link {PIN} ABOUT Choice",
    f"link {PICTURE} ABOUT Choice",
    f"link {PIN} SENT_TO Agent",
    f"link Agent REPLIED {REPLY}")

_LINKS = {"PINNED_ON": {(PIN, PICTURE)}, "REPLIED": {("Agent", REPLY)}, "SENT_TO": {(PIN, "Agent")},
          "ABOUT": {(PIN, "Choice"), (PICTURE, "Choice")},
          "OF": {(PICTURE, "DemoStep"), (REPLY, PIN), (STATE, PIN), ("Heard", PIN)}}

NO_KINDS = "This copy's kinds have no pins yet; ./start offers the upgrade."  # stand-in words (picks page)
NO_SLIP = "This laptop's helper slip does not allow pins yet; ./start offers a newer one."  # stand-in words (picks page)
NOT_UP = "All-Nighter is not running, so nothing was recorded."  # stand-in words (picks page)


class PinsError(Exception):
    """A plain one-line reason a pin record cannot be made."""


# ---- ids --------------------------------------------------------------------------------------

def _new_id(kind: str, copy_name: str) -> str:
    from . import actions
    return f"{actions.id_prefix(kind, copy_name)}{secrets.token_hex(8)}"


def picture_id(copy_name: str) -> str:
    """A new picture's id: `picture-<copy>-<16 random hex>`."""
    return _new_id(PICTURE, copy_name)


def pin_id(copy_name: str) -> str:
    """A new pin's id: `pin-<copy>-<16 random hex>`."""
    return _new_id(PIN, copy_name)


def reply_id(copy_name: str) -> str:
    """A new reply's id: `pinreply-<copy>-<16 random hex>`."""
    return _new_id(REPLY, copy_name)


def state_id(copy_name: str) -> str:
    """A new state's id: `pinstate-<copy>-<16 random hex>`."""
    return _new_id(STATE, copy_name)


# ---- what the kinds and the slip allow ---------------------------------------------------------

def _kinds_allow(kinds) -> bool:
    fields = {PICTURE: PICTURE_FIELDS, PIN: PIN_FIELDS, REPLY: REPLY_FIELDS, STATE: STATE_FIELDS}
    return (all(k in kinds.fields and set(f) <= set(kinds.fields[k]) for k, f in fields.items())
            and all(pair in kinds.links.get(link, ()) for link, pairs in _LINKS.items() for pair in pairs))


def may_record(copy_dir) -> tuple[bool, str]:
    """Whether this copy's kinds and the laptop's helper slip allow recording pins: (True, "") or (False, the plain
    reason)."""
    from . import research, talkrecords
    from .copy import Copy, load_slipbook
    copy = Path(copy_dir)
    kinds = research._kinds_in_force(copy)
    if not _kinds_allow(kinds):
        return False, NO_KINDS
    helper = talkrecords._helper_name(copy)
    if helper is None:
        return False, NOT_UP
    try:
        book, _ = load_slipbook(Copy.open(copy))
    except Exception:
        return False, NO_SLIP
    if not talkrecords._slip_allows(book.current(helper), kinds, SLIP_LINES):
        return False, NO_SLIP
    return True, ""


# ---- checks on what is given -------------------------------------------------------------------

def _text(value, what: str, limit: int, required: bool = True) -> str:
    if not isinstance(value, str):
        raise PinsError(f"the {what} is not text, so nothing was recorded")
    cleaned = value.strip()
    if _BAD_CHAR.search(cleaned):
        raise PinsError(f"the {what} holds a character that cannot be kept, so nothing was recorded")
    if required and not cleaned:
        raise PinsError(f"the {what} is empty, so nothing was recorded")
    if len(cleaned) > limit:
        raise PinsError(f"the {what} is {len(cleaned)} characters, longer than the {limit} allowed, so nothing was recorded")
    return cleaned


def _id(value, what: str) -> str:
    from .schema import ITEM_ID
    if not isinstance(value, str) or not ITEM_ID.fullmatch(value):
        raise PinsError(f"the {what} id is not a valid id, so nothing was recorded")
    return value


def _ids(values, what: str) -> list[str]:
    if values is None:
        return []
    if isinstance(values, (str, bytes)) or not hasattr(values, "__iter__"):
        raise PinsError(f"the {what} are not a list, so nothing was recorded")
    return list(dict.fromkeys(_id(v, what) for v in values))


def _whole(value, what: str, low: int = 0) -> str:
    if isinstance(value, str) and re.fullmatch(r"\d{1,9}", value):
        value = int(value)
    if not isinstance(value, int) or isinstance(value, bool) or value < low or value > 999_999_999:
        raise PinsError(f"the {what} is not a whole number from {low} up, so nothing was recorded")
    return str(value)


def _fraction(value, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0 or value > 1:
        raise PinsError(f"the {what} is not a number from 0 to 1, so nothing was recorded")
    return float(value)


def _frac_text(value: float) -> str:
    return (f"{value:.6f}".rstrip("0").rstrip(".")) or "0"


# ---- recording ---------------------------------------------------------------------------------

def _ready(copy: Path):
    """The copy's name and the gate, after the checks every write makes: a copy folder, the kinds, `up` answering and
    the slip. Raises PinsError."""
    from . import client, hooks, research, talkrecords
    name = client.copy_name(copy)
    if name is None:
        raise PinsError(f"{copy} is not a copy folder")
    if not _kinds_allow(research._kinds_in_force(copy)):
        raise PinsError(NO_KINDS)
    ctx = talkrecords._Gate(copy)
    try:
        answer = ctx.gate.call({"op": "ping"})
    except hooks.Abandon:
        raise PinsError("All-Nighter was asked but did not answer in time; nothing was recorded") from None  # stand-in words (picks page)
    if ctx.gate.down or answer is None or not answer.get("ok"):
        raise PinsError(NOT_UP)
    ok, why = may_record(copy)
    if not ok:
        raise PinsError(why)
    return name, ctx


def _kinds_of(copy: Path, wanted: list[tuple[str, str]]) -> None:
    """Check that every `(id, kind)` in `wanted` is an item of that kind in the graph. Raises PinsError."""
    from . import research
    try:
        found = research.read_items(copy, [item for item, _ in wanted])
    except research.ResearchError as e:
        raise PinsError(str(e)) from None
    for item, kind in wanted:
        if found.get(item, ("",))[0] != kind:
            what = {"Agent": "an AI helper in the plan", "Choice": "a part in the plan", "DemoStep": "a step of the demo",
                    PICTURE: "a picture", PIN: "a pin"}.get(kind, f"a {kind}")
            raise PinsError(f"{item} is not {what}, so nothing was recorded")


def _write(copy: Path, ctx, steps, label: str) -> None:
    from . import research
    try:
        research._run(ctx, steps, True, label)
    except research.ResearchError as e:
        raise PinsError(str(e)) from None


def _link(link, a, b):
    from . import research
    return research._link_step(link, a, b)


def record_picture(copy_dir, *, hash, ext, width, height, source, by, step=None, part=None, seconds=None,
                   address=None) -> str:
    """Record one picture the team can pin on (the file is already at `<copy>/pictures/<hash>.<ext>`): a `Picture` item,
    `OF` the demo step when `step` is given and `ABOUT` the part when `part` is. `hash` is the sha256 hex of the file,
    `ext` `png` or `jpg`, `width` and `height` pixels, `source` one of `SOURCES`, `by` the person who clicked, `seconds` a
    video frame's time (given only for `video-frame`) and `address` a capture's page address (given only for `capture`).
    Returns the picture's id; raises PinsError, one plain line, with nothing recorded."""
    copy = Path(copy_dir)
    if not isinstance(hash, str) or not HASH.fullmatch(hash):
        raise PinsError("the picture's hash is not 64 lowercase hex characters, so nothing was recorded")
    if ext not in PICTURE_EXTS:
        raise PinsError("the picture is not a PNG or a JPEG, so nothing was recorded")
    if source not in SOURCES:
        raise PinsError(f"the picture's source is not one of {', '.join(SOURCES)}, so nothing was recorded")
    fields = {"by": _text(by, "name of who added it", BY_MAX), "hash": hash, "ext": ext,
              "width": _whole(width, "picture's width", 1), "height": _whole(height, "picture's height", 1),
              "source": source, "seconds": "", "address": ""}
    if seconds is not None and seconds != "":
        if source != "video-frame":
            raise PinsError("only a video frame has a time, so nothing was recorded")
        fields["seconds"] = _whole(seconds, "frame's time in seconds")
    if address is not None and address != "":
        if source != "capture":
            raise PinsError("only a capture has a page address, so nothing was recorded")
        fields["address"] = _text(address, "page address", ADDRESS_MAX)
    step = _id(step, "step") if step else None
    part = _id(part, "part") if part else None
    wanted = [*([(step, "DemoStep")] if step else []), *([(part, "Choice")] if part else [])]
    name, ctx = _ready(copy)
    if wanted:
        _kinds_of(copy, wanted)
    pid = picture_id(name)
    steps = [("picture", {"action": "add_item", "kind": PICTURE, "item_id": pid, "fields": fields}),
             *([_link("OF", pid, step)] if step else []), *([_link("ABOUT", pid, part)] if part else [])]
    _write(copy, ctx, steps, "picture")
    return pid


def record_pin(copy_dir, *, picture, x, y, w, h, words, by, parts, to, n, drawn=None) -> str:
    """Record a person's pin on a picture: a `Pin` item, `PINNED_ON` the picture, `ABOUT` each of `parts`, `SENT_TO` each agent
    in `to`. `x`, `y`, `w`, `h` are fractions 0 to 1 of the picture (`w` = `h` = 0 for a point; the box stays inside the
    picture), `n` the number the author saw (1 up), `words` 1 to `WORDS_MAX` characters, `by` the person who clicked and
    `drawn` the hash of the drawn copy, or None. Returns the pin's id; raises PinsError, one plain line, with nothing
    recorded."""
    copy = Path(copy_dir)
    picture = _id(picture, "picture")
    parts, to = _ids(parts, "parts"), _ids(to, "helpers")
    fx, fy, fw, fh = _fraction(x, "x"), _fraction(y, "y"), _fraction(w, "width"), _fraction(h, "height")
    if fx + fw > 1 + _EPS or fy + fh > 1 + _EPS:
        raise PinsError("the pin's box runs past the picture's edge, so nothing was recorded")
    if drawn is not None and drawn != "" and (not isinstance(drawn, str) or not HASH.fullmatch(drawn)):
        raise PinsError("the drawn copy's hash is not 64 lowercase hex characters, so nothing was recorded")
    fields = {"by": _text(by, "name of who pinned it", BY_MAX), "n": _whole(n, "pin's number", 1),
              "x": _frac_text(fx), "y": _frac_text(fy), "w": _frac_text(fw), "h": _frac_text(fh),
              "words": _text(words, "words", WORDS_MAX), "drawn": drawn or ""}
    name, ctx = _ready(copy)
    _kinds_of(copy, [(picture, PICTURE), *((p, "Choice") for p in parts), *((a, "Agent") for a in to)])
    pid = pin_id(name)
    steps = [("pin", {"action": "add_item", "kind": PIN, "item_id": pid, "fields": fields}),
             _link("PINNED_ON", pid, picture), *(_link("ABOUT", pid, p) for p in parts), *(_link("SENT_TO", pid, a) for a in to)]
    _write(copy, ctx, steps, "pin")
    return pid


def record_reply(copy_dir, *, pin, words, by, agent=None) -> str:
    """Record a reply to a pin: a `PinReply` item `OF` the pin; with `agent` (a helper's id) also `REPLIED` from that
    agent, which is how a helper's reply is written (`by` is then the helper's name). Returns the reply's id; raises
    PinsError, one plain line, with nothing recorded."""
    copy = Path(copy_dir)
    pin = _id(pin, "pin")
    agent = _id(agent, "helper") if agent else None
    fields = {"by": _text(by, "name of who replied", BY_MAX), "words": _text(words, "words", WORDS_MAX)}
    name, ctx = _ready(copy)
    _kinds_of(copy, [(pin, PIN), *([(agent, "Agent")] if agent else [])])
    rid = reply_id(name)
    steps = [("reply", {"action": "add_item", "kind": REPLY, "item_id": rid, "fields": fields}),
             _link("OF", rid, pin), *([_link("REPLIED", agent, rid)] if agent else [])]
    _write(copy, ctx, steps, "reply")
    return rid


def record_state(copy_dir, *, pin, state, by) -> str:
    """Record a pin's state (`open`, `done` or `wont`): a `PinState` item `OF` the pin; the newest one is in force.
    Returns its id; raises PinsError, one plain line, with nothing recorded."""
    copy = Path(copy_dir)
    pin = _id(pin, "pin")
    if state not in STATES:
        raise PinsError(f"the state is not one of {', '.join(STATES)}, so nothing was recorded")
    fields = {"by": _text(by, "name of who changed it", BY_MAX), "state": state}
    name, ctx = _ready(copy)
    _kinds_of(copy, [(pin, PIN)])
    sid = state_id(name)
    steps = [("state", {"action": "add_item", "kind": STATE, "item_id": sid, "fields": fields}), _link("OF", sid, pin)]
    _write(copy, ctx, steps, "pin state")
    return sid


def record_heard(copy_dir, *, agent, pin) -> str:
    """Record that a helper heard a pin: a `Heard` item `OF` the pin and the agent's `HEARD` link to it. The id is worked
    out from the agent and the pin (`hooks.heard_item_id`), so hearing it twice is one record. Returns the Heard's id;
    raises PinsError, one plain line, with nothing recorded."""
    from . import hooks
    copy = Path(copy_dir)
    agent, pin = _id(agent, "helper"), _id(pin, "pin")
    name, ctx = _ready(copy)
    _kinds_of(copy, [(agent, "Agent"), (pin, PIN)])
    hid = hooks.heard_item_id(name, agent, pin)
    steps = [("heard", {"action": "add_item", "kind": "Heard", "item_id": hid, "fields": {}}),
             _link("OF", hid, pin), _link("HEARD", agent, hid)]
    _write(copy, ctx, steps, "hearing")
    return hid


# ---- reading -----------------------------------------------------------------------------------

def _key(record, seqs) -> tuple:
    at = record.get("at")
    return (at if isinstance(at, str) else "", (seqs or {}).get(record["id"], 0), str(record["id"]))


def newest(records, seqs=None) -> dict:
    """{pin id: its newest record} from PinState rows (`pin`, `id`, `at`): the newest `at`, then the record's place in the
    change log (`seqs`: {record id: seq}, see `tied_seqs`) when two share a second, then the id. The Pins screen, the
    helper's hook note and the talk box all read a pin's state through this one rule."""
    out: dict = {}
    for r in records:
        if r["pin"] not in out or _key(r, seqs) > _key(out[r["pin"]], seqs):
            out[r["pin"]] = r
    return out


def tied_seqs(entries, records) -> dict:
    """{id: the `seq` of the change-log record that added it} for the `records` (rows with `pin`, `id`, `at`) written by one
    pin in the same second (`at` is whole seconds); `entries` are the log's entries. Empty when none tie. A copy numbers
    its own records in the order it wrote them; states from different copies that tie fall back to the id."""
    seen: dict[tuple, list] = {}
    for s in records:
        seen.setdefault((s["pin"], s.get("at") if isinstance(s.get("at"), str) else ""), []).append(s["id"])
    tied = {i for ids in seen.values() if len(ids) > 1 for i in ids}
    if not tied:
        return {}
    out = {}
    for e in entries:
        rec = e.get("record") or {}
        act = rec.get("action") or {}
        if act.get("action") == "add_item" and act.get("item_id") in tied and isinstance(rec.get("seq"), int):
            out[act["item_id"]] = rec["seq"]
    return out


def owners_of(helpers, live, part_ids) -> list[str]:
    """The ids of the helpers whose current task serves any of `part_ids`, sorted: the same reading the talk box uses
    (`talkchat.current_tasks`: a helper's latest claim, never the talk box's or the crew's). `helpers` and `live` are
    what `talkchat.current_tasks` takes."""
    from . import talkchat
    wanted = set(part_ids or ())
    return sorted(h for h, task in talkchat.current_tasks(helpers, live).items() if wanted & set(task["parts"]))
