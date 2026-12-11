"""What All-Nighter did in a turn, as the chat shows it (docs/talk.md, "What I did this turn"): each message that is
an action carries an `act`, and `fold` takes the actions out of the feed and puts them in groups (above their own turn's
reply, or by time), one group, with one grey summary line ("Handed out 2 parts, warned 1 helper"). The screen only draws the
group; nothing here is asked of a model or written to the graph.

The act: `{"kind", "line", "names", "detail", "brief", "reassign"}` (`make`). The kinds and their summary words are
`KINDS`. A message with no `act` of its own folds by its id when `PREFIXES` names it, so a build that adds lines
without an `act` (the pins' "pin:<id>") folds in without changing. `SOURCES` is the slot for other builds' actions.
"""

import re

# the summary phrase of each kind: (singular, plural) with the count after the words; the first phrase's first word is capitalised
# stand-in words (picks page), except "Handed out 2 parts, warned 1 helper", which the V1 drawing says
KINDS = {
    "handout": ("handed out {n} part", "handed out {n} parts"),
    "warned": ("warned {n} helper", "warned {n} helpers"),
    "message": ("sent {n} message", "sent {n} messages"),
    "drafted": ("drafted {n} change", "drafted {n} changes"),
    "decided": ("made {n} call", "made {n} calls"),
    "pin": ("passed on {n} pin", "passed on {n} pins"),
    "did": ("did {n} thing", "did {n} things"),
}

# id to kind for a message with no `act` of its own: a key is an id prefix, or an id suffix when it starts with "*"
PREFIXES = {
    "pin:": "pin",
}

# functions `f(inputs) -> list of messages` (each built with talkchat.msg and carrying an `act`), called by
# talkchat.build for the Team conversation and merged by time before folding; the orchestrator build appends its own
SOURCES: list = []

SAYS = re.compile(r"“(?P<a>.*)” \((?P<na>.*)\) and “(?P<b>.*)” \((?P<nb>.*)\) both change (?P<path>.*)\.\Z", re.S)


def make(kind: str, line: str, names=(), detail: str = "", brief: str = "", reassign: str = "") -> dict:
    """An act; `names` that the line does not hold are left out, since the screen shows them brighter by finding them."""
    return {"kind": kind if kind in KINDS else "did", "line": line, "names": [n for n in names if n and n in line],
            "detail": detail, "brief": brief, "reassign": reassign}


def warned(says: str) -> dict:
    """The act of the heads-up turn's sentence (`talkheadsup.SAYS_WORDS`): who was warned, or its own sentence."""
    found = SAYS.match(says or "")
    if not found:
        return make("warned", says)
    a, b = found["na"], found["nb"]
    # stand-in words (picks page)
    return make("warned", f"Warned {a} and {b} that “{found['a']}” and “{found['b']}” both change {found['path']}",
                [a, b], detail=says)


def _waits(m: dict) -> bool:
    """A message with a reply button waits for this person's tap: never an action."""
    return any(b.get("kind") == "reply" for b in m.get("buttons") or [])


def act_of(m: dict) -> dict | None:
    """The act of a message: its own, else by its id through `PREFIXES`, else None."""
    own = m.get("act")
    if isinstance(own, dict):
        a = {**make("did", ""), **own}
        if a["kind"] not in KINDS:
            a["kind"] = "did"   # a kind this build does not know is still one thing done
        return a
    if m.get("from") != "agent" or _waits(m):
        return None
    for key, kind in PREFIXES.items():
        i = str(m.get("id") or "")
        if i.endswith(key[1:]) if key.startswith("*") else i.startswith(key):
            return make(kind, str(m.get("text") or ""))
    return None


def summary(acts: list) -> str:
    """"Handed out 2 parts, warned 1 helper": each kind once, in order of first appearance, with its count."""
    counts: dict = {}
    for a in acts:
        k = (a.get("act") or a)["kind"]
        counts[k] = counts.get(k, 0) + 1
    words = [KINDS[k][0 if n == 1 else 1].format(n=n) for k, n in counts.items()]
    return (words[0][:1].upper() + words[0][1:] + "".join(", " + w for w in words[1:])) if words else ""


def _group(acts: list) -> dict:
    first = acts[0]
    text = summary(acts)
    return {"id": "acts:" + first["id"], "from": "agent", "kind": "acts", "status": "ready", "at": first.get("at") or "",
            "to": first.get("to") or "", "text": text, "summary": text, "note": "", "buttons": [], "edit": None, "acts": acts}


def _turn(m: dict) -> str:
    """The turn a message belongs to: the part of its id before the first ":". A design round's line is a turn of its own."""
    i = str(m.get("id") or "")
    return i if i.startswith("design:") else i.split(":", 1)[0]


def fold(messages: list) -> list:
    """One conversation's messages (oldest first), time order kept, with each action in a group. An action of a turn that
    has a reply (a message of the same turn that is not an action) joins the group placed just above that turn's first
    reply message. An action of no reply (a hand-off from a tap, a heads-up, a pin line, an action from `SOURCES`) joins
    the actions of no reply next to it in time, in a group that stays at its own place. Nothing moves above an earlier
    message, so a new action lands at the bottom of the chat."""
    found = [act_of(m) for m in messages]
    replying = {_turn(m) for m, a in zip(messages, found) if a is None and m.get("from") not in ("me", "person")}
    kept: dict = {}      # turn -> its actions, for the turns that have a reply
    for m, a in zip(messages, found):
        if a is not None and _turn(m) in replying:
            kept.setdefault(_turn(m), []).append(m if m.get("act") == a else {**m, "act": a})
    out, loose, given = [], [], set()

    def close():
        if loose:
            out.append(_group(list(loose)))
            loose.clear()

    for m, a in zip(messages, found):
        if a is not None:
            if _turn(m) not in replying:
                loose.append(m if m.get("act") == a else {**m, "act": a})
            continue
        close()
        t = _turn(m)
        if m.get("from") not in ("me", "person") and t in kept and t not in given:
            given.add(t)
            out.append(_group(kept[t]))
        out.append(m)
    close()
    return messages if len(out) == len(messages) and all(a is b for a, b in zip(out, messages)) else out


def flat(messages: list) -> list:
    """The messages with each group replaced by its actions: what a read or a tap looks through."""
    return [x for m in messages for x in (m["acts"] if m.get("kind") == "acts" else [m])]
