"""All-Nighter hands the parts nobody builds to free helpers itself (docs/handout.md, "All-Nighter hands parts out itself"),
with the switches `orchestrator_decides` and `talk` on. `up` runs `tick` every `EVERY_SECONDS`: it reads what Talk's
"Who takes <part>?" read, makes the same choice (`talkchat.take_part`), and when the pick is a helper of this laptop it
records a Handout for this laptop (`by` ""). A pick on another laptop is that laptop's `up` to hand, so one laptop records."""
import time
from pathlib import Path

from . import client, handout, switches, talkchat, talknext

SWITCH = "orchestrator_decides"
EVERY_SECONDS = 30
FIT = 60                # the longest part title kept in a hand-off's reason
PENDING_FOR = 120.0     # seconds a hand-off just recorded stands in for the reader, which follows the gatekeeper a moment late
_RECENT: dict = {}      # (copy folder, part id) -> (monotonic time, the entry as `handout.current` gives it)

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


def pinned(data):
    """The hook for open pins: what `talkchat.take_part` gets as `pinned=`, so a part with an open pin is offered too
    (the pins build's `talknext.unowned_pins` plugs in here). None here: `take_part` is then called without it."""
    return None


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


def _brief_of(title: str) -> str:
    return talkchat.TAKE_BRIEF.format(part=title)


def tick(copy_dir, now=None, project=None) -> list[str]:
    """One round: hand out parts to free helpers of this laptop until nothing is offered or the pick is another
    laptop's. Returns the ids of the Handouts recorded. Nothing at all with a switch off. A person's hand-off and a
    take-back are never replaced or undone. Raises `handout.HandoutError` (one plain line) when a record is refused."""
    from .pagedata import PageData
    copy_dir = Path(copy_dir)
    if not enabled(copy_dir):
        return []
    me = client.copy_name(copy_dir)
    if me is None:
        return []
    data = PageData(copy_dir)
    try:
        held = _held(copy_dir, data)
        helpers, event = _helpers_event(data, project)
        versions = [c["id"] for c in data.changes()["changes"] if c.get("current")]
        rooms = data.rooms() if switches.is_on("room", copy_dir) else None
        extra_pins = pinned(data)
    finally:
        data.close()
    if not event or not event.get("event"):
        return []
    tools = {h["id"]: h.get("tool") for h in helpers}
    barred = {p for p, h in held.items() if not h.get("laptop")}   # taken back: only a person hands it again
    event = {**event, "parts": [p for p in event.get("parts") or [] if p["id"] not in barred]}
    made, sim = [], dict(held)
    while True:
        extra = {} if extra_pins is None else {"pinned": extra_pins}
        take = talkchat.take_part(helpers, event, sim, versions, held={}, **extra)
        if take is None:
            break
        if rooms is None:
            ordered = [(f, None) for f in take["free"]]
        else:
            ordered = talkchat.room_order(take["free"], rooms, tools)
        pick = next(((f, r) for f, r in ordered if f["laptop"]), None)
        if pick is None or pick[0]["laptop"] != me:
            break
        part = take["part"]["id"]
        title = take["part"]["title"] or part
        why = why_of(pick[0]["name"], title, reason_words(take, pick[0], pick[1]))
        hid = handout.record(copy_dir, part, me, why, by="", replaces=(sim.get(part) or {}).get("handout"),
                             brief=_brief_of(title))
        entry = {"handout": hid, "laptop": me, "by": "", "why": why, "at": "9999", "brief": _brief_of(title)}
        _RECENT[(str(copy_dir), part)] = (time.monotonic(), entry)
        sim[part] = entry
        made.append(hid)
    return made
