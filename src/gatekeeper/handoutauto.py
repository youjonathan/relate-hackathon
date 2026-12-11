"""All-Nighter hands the parts nobody builds to free helpers itself (docs/handout.md, "All-Nighter hands parts out itself"),
with the switches `orchestrator_decides` and `talk` on. `up` runs `tick` every `EVERY_SECONDS`: it reads what Talk's
"Who takes <part>?" read, makes the same choice (`talkchat.take_part`), and when the pick is a helper of this laptop it
records a Handout for this laptop (`by` ""). A pick on another laptop is that laptop's `up` to hand, so one laptop records."""
import inspect
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import client, handout, switches, talkchat, talknext

SWITCH = "orchestrator_decides"
EVERY_SECONDS = 30
FIT = 60                # the longest part title kept in a hand-off's reason
PENDING_FOR = 120.0     # seconds a hand-off just recorded stands in for the reader, which follows the gatekeeper a moment late
ALIVE_WITHIN = 900.0    # a laptop shows life when a record of its own, or a step of one of its helpers, is at most this many seconds old
SETTLED = 120.0         # a room reading counts toward the rank only once it is this old, so every laptop has had it by sync
CONFIRM = 2             # the same pick must hold for this many ticks in a row before this laptop records it
WAIT_BASE = 120.0       # seconds a pick on another laptop may leave a part unhanded before this laptop falls back ...
WAIT_STEP = 60.0        # ... plus this many for each place this laptop has in the laptops' rank order
_RECENT: dict = {}      # (copy folder, part id) -> (monotonic time, the entry as `handout.current` gives it)
_SEEN: dict = {}        # copy folder -> {part id: pick's helper id}: the picks this laptop saw at its last tick
_WAIT: dict = {}        # copy folder -> {(part id, laptop): monotonic time this laptop first saw the part unhanded with that pick}
_clock = time.monotonic

WHY = "Handed by All-Nighter: {helper} takes “{part}”: {reason}"                      # stand-in words (picks page)
REASON = "it answers {n} of the {m} scoring lines"                                    # stand-in words (picks page)
REASON_PIN = "it has an open pin from {who}"                                          # stand-in words (picks page)
REASON_LEFT = "{laptop} has {left}% of their usage left"                              # stand-in words (picks page)
REASON_ROOM = "{laptop} has room"                                                     # stand-in words (picks page)
REASON_NEAR = "{laptop} is near the limit of their usage"                             # stand-in words (picks page)
REASON_UNKNOWN = "{helper}'s usage is not known"                                      # stand-in words (picks page)
HANDED = "Handed {part} to {helper}: {reason}"                                         # stand-in words (picks page)
WHY_MAX = 300


def enabled(copy_dir) -> bool:
    return switches.is_on(SWITCH, copy_dir) and switches.is_on("talk", copy_dir)


def pinned(data, helpers, event):
    """What `talkchat.take_part` gets as `pinned=`, read as Talk's "Who takes" item reads it: `talknext.unowned_pins` over
    `talknext.pins_read(data)` (nothing unless the switch `pins` is on), the open pins no helper serves, so a part with
    one is offered even when it answers no scoring line. None when there are none: `take_part` is then called without it."""
    live = {p["id"] for p in (event or {}).get("parts") or []}
    return talknext.unowned_pins(talknext.pins_read(data), helpers, live) or None


def _pin_who(pins) -> str:
    names = []
    for p in pins if isinstance(pins, (list, tuple)) else [pins]:
        n = p.get("by") or p.get("person") or p.get("name") if isinstance(p, dict) else p
        if isinstance(n, str) and n.strip():
            names.append(talkchat.who(n.strip()))
    return talkchat.join_names(sorted(set(names)))


def reason_words(take: dict, pick: dict, reading: dict | None) -> str:
    """The one reason line: how many scoring lines the part answers, an open pin when there is one, and the pick's
    laptop's usage (`reading` is `{"room", "left"}`, None when readings are off or the laptop has none)."""
    bits = [REASON.format(n=take["n"], m=take["m"])]
    who = _pin_who(take.get("pins")) if take.get("pins") else ""
    if who:
        bits.append(REASON_PIN.format(who=who))
    laptop = pick["laptop"]
    if reading is None or reading["room"] == "unknown":
        bits.append(REASON_UNKNOWN.format(helper=pick["name"]))
    elif reading["room"] == "near":
        bits.append(REASON_NEAR.format(laptop=laptop))
    elif reading["left"] is not None:
        bits.append(REASON_LEFT.format(laptop=laptop, left=reading["left"]))
    else:
        bits.append(REASON_ROOM.format(laptop=laptop))
    return ", and ".join([", ".join(bits[:-1]), bits[-1]]) if len(bits) > 1 else bits[0]


def why_of(helper: str, title: str, reason: str) -> str:
    text = WHY.format(helper=helper, part=talknext._fit(title, FIT), reason=reason + ".")
    return text if len(text) <= WHY_MAX else text[:WHY_MAX - 1] + "…"


def _held(copy_dir, data) -> dict:
    """The hand-offs in force, with the ones this laptop just recorded until the reader shows them."""
    held = handout.current(data)
    now = time.monotonic()
    for key, (when, entry) in list(_RECENT.items()):
        if key[0] != str(copy_dir):
            continue
        if (held.get(key[1]) or {}).get("handout") == entry["handout"] or now - when > PENDING_FOR:
            del _RECENT[key]
        else:
            held = {**held, key[1]: entry}
    return held


def _helpers_event(data, project):
    try:
        event = data.event(None, None, project)
    except Exception:   # no event, or one that cannot be read: nothing to choose from
        event = None
    return data.helpers()["helpers"], event


def _when(text, default=None):
    """An ISO time (`...Z`) or a datetime as an aware datetime; `default` when it cannot be read."""
    if isinstance(text, datetime):
        return text if text.tzinfo else text.replace(tzinfo=timezone.utc)
    try:
        return datetime.strptime(str(text), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return default


def alive_laptops(me: str, copies: dict, helpers: list, now) -> set:
    """The laptops that show life: this one always, and another when the newest record of its own that this copy holds
    (`PageData.copies`: claims, hears, Taking and Room records, a hand-off; a running overnight run writes a Taking at least
    every five minutes) or the newest step of one of its helpers (`last_seen`) is at most `ALIVE_WITHIN` seconds old. A laptop
    that shows none is one whose `up` is probably closed, and it is left out of the pick."""
    since = now - timedelta(seconds=ALIVE_WITHIN)
    seen = {o.get("copy"): _when(o.get("newest_record_at")) for o in (copies or {}).get("others") or []}
    for h in helpers:
        t = _when(h.get("last_seen"))
        if t is not None and h.get("laptop") and (seen.get(h["laptop"]) is None or t > seen[h["laptop"]]):
            seen[h["laptop"]] = t
    return {me} | {lap for lap, t in seen.items() if lap and t is not None and t >= since}


def settled_rooms(rooms: list, now) -> list:
    """The readings that count toward the rank: a reading younger than `SETTLED` seconds is left out (it reads as unknown),
    since another laptop may not have it yet and would rank the laptops differently."""
    cut = now - timedelta(seconds=SETTLED)
    return [r for r in rooms if (_when(r.get("at")) or cut) <= cut]


def _takes_pinned() -> bool:
    params = inspect.signature(talkchat.take_part).parameters
    return "pinned" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())


def _brief_of(title: str) -> str:
    return talkchat.TAKE_BRIEF.format(part=title)


def _pick(ordered: list, me: str, part: str, waited: dict) -> tuple | None:
    """The `(helper, reading)` this laptop is to hand `part` to, or None. The first of `ordered`; when that is on another
    laptop, this laptop waits for it, and once the part has stood unhanded with that pick for `WAIT_BASE` plus `WAIT_STEP`
    times this laptop's place in the laptops' rank order, it leaves the laptops ahead of it out and takes its own best
    free helper (the places differ, so two laptops rarely fall back at once)."""
    if not ordered:
        return None
    if ordered[0][0]["laptop"] == me:
        return ordered[0]
    order = list(dict.fromkeys(f["laptop"] for f, _ in ordered))
    if me not in order:
        return None
    first = waited.setdefault((part, ordered[0][0]["laptop"]), _clock())
    if _clock() - first <= WAIT_BASE + WAIT_STEP * order.index(me):
        return None
    return next(x for x in ordered if x[0]["laptop"] == me)


def tick(copy_dir, now=None, project=None) -> list[str]:
    """One round: hand out parts to free helpers of this laptop until nothing is offered or the pick is another
    laptop's. Returns the ids of the Handouts recorded. Nothing at all with a switch off. A person's hand-off and a
    take-back are never replaced or undone. A pick is recorded only when it has held for `CONFIRM` ticks in a row. The rank
    reads only settled records (`settled_rooms`) and only laptops that show life (`alive_laptops`). Raises
    `handout.HandoutError` (one plain line) when a record is refused. `now` is an ISO time or a datetime."""
    from .pagedata import PageData
    copy_dir = Path(copy_dir)
    if not enabled(copy_dir):
        return []
    me = client.copy_name(copy_dir)
    if me is None:
        return []
    when = _when(now) or datetime.now(timezone.utc)
    data = PageData(copy_dir)
    try:
        held = _held(copy_dir, data)
        helpers, event = _helpers_event(data, project)
        versions = [c["id"] for c in data.changes()["changes"] if c.get("current")]
        rooms = settled_rooms(data.rooms(), when) if switches.is_on("room", copy_dir) else None
        alive = alive_laptops(me, data.copies(), helpers, when)
        extra_pins = pinned(data, helpers, event)
    finally:
        data.close()
    key = str(copy_dir)
    if not event or not event.get("event"):
        _SEEN.pop(key, None), _WAIT.pop(key, None)
        return []
    tools = {h["id"]: h.get("tool") for h in helpers}
    barred = {p for p, h in held.items() if not h.get("laptop")}   # taken back: only a person hands it again
    event = {**event, "parts": [p for p in event.get("parts") or [] if p["id"] not in barred]}
    if extra_pins:   # a taken-back part is offered by no pin either: a take-back is never replaced or undone
        extra_pins = {k: v for k, v in extra_pins.items() if k not in barred} or None
    before, seen, waited = _SEEN.get(key, {}), {}, _WAIT.get(key, {})
    kept_waits = {}
    made, sim = [], dict(held)
    while True:
        extra = {"pinned": extra_pins} if extra_pins is not None and _takes_pinned() else {}
        take = talkchat.take_part(helpers, event, sim, versions, held={}, **extra)
        if take is None:
            break
        free = [f for f in take["free"] if f["laptop"] in alive]
        ordered = [(f, None) for f in free] if rooms is None else talkchat.room_order(free, rooms, tools)
        part = take["part"]["id"]
        pick = _pick(ordered, me, part, waited)
        if pick is not None and pick[0]["laptop"] != me:
            pick = None
        for k in waited:
            if k[0] == part:
                kept_waits[k] = waited[k]
        if pick is None:
            break
        if before.get(part) != pick[0]["id"]:   # first sight of this pick: record it only if it holds at the next tick
            seen[part] = pick[0]["id"]
            break
        title = take["part"]["title"] or part
        why = why_of(pick[0]["name"], title, reason_words(take, pick[0], pick[1]))
        hid = handout.record(copy_dir, part, me, why, by="", replaces=(sim.get(part) or {}).get("handout"),
                             brief=_brief_of(title))
        entry = {"handout": hid, "laptop": me, "by": "", "why": why, "at": "9999", "brief": _brief_of(title)}
        _RECENT[(key, part)] = (time.monotonic(), entry)
        sim[part] = entry
        made.append(hid)
    _SEEN[key], _WAIT[key] = seen, kept_waits
    return made
