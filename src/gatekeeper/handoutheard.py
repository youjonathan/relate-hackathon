"""A hand-off reaches the helper (docs/handout.md, "Hearing a hand-off").

A `Handout` says "this part goes to that laptop". The helper it goes to hears one fixed line the program makes from the
record, at its next step: who handed it, which part, which version. The line is the program's own words, never a
model's, and the person's tap that made the hand-off stays the person's own click. Read and recorded the way a
message is: `Agent -[:HEARD]-> Heard -[:OF]-> Handout`.

This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES` from here.
"""

from __future__ import annotations

from pathlib import Path

LINE = "link Heard OF Handout"
SLIP_LINES = (LINE,)  # on top of `add Heard (at)` and `link Agent HEARD Heard`, which the hooks' own lines hold
HANDOUTS_SHOWN = 5  # the most hand-offs one step shows a helper
CHAIN_MAX = 1000  # the most versions walked back to number a version

_VERSION_TO = "MATCH (:Version {id: $v})-[:REPLACES]->(o:Version) RETURN o.id AS id, o.at AS at ORDER BY o.id"
_VERSION_AT = "MATCH (v:Version {id: $v}) RETURN v.at AS at"
_AGENT = "MATCH (a:Agent {id: $a}) RETURN a.name AS name"
_HEARD = ("MATCH (a:Agent {id: $a})-[:HEARD]->(:Heard)-[:OF]->(h:Handout) RETURN DISTINCT h.id AS id")


def kinds_allow(kinds) -> bool:
    """Whether the copy's kinds hold the Handout kind and `Heard OF Handout` with `Agent HEARD Heard`."""
    from . import handout
    return (handout._kinds_allow(kinds) and "Heard" in kinds.fields
            and ("Heard", handout.KIND) in kinds.links.get("OF", ())
            and ("Agent", "Heard") in kinds.links.get("HEARD", ()))


def may_hear(kinds, slip) -> bool:
    """Whether the laptop's helper identity may record a hand-off heard: the copy's kinds allow it (`kinds_allow`)
    and its slip grants `add Heard (at)`, `link Agent HEARD Heard` and `link Heard OF Handout`. Without it no line
    is shown (it could never be recorded heard); the way forward is the newer slip `./start` offers."""
    if slip is None or not kinds_allow(kinds):
        return False
    adds = any(g.verb == "add" and g.kind == "Heard" and "at" in g.fields for g in slip.grants)
    links = {(g.from_kind, g.link, g.to_kind) for g in slip.grants if g.verb == "link"}
    return adds and {("Agent", "HEARD", "Heard"), ("Heard", "OF", "Handout")} <= links


def may_hear_here(copy_dir) -> bool:
    """`may_hear` for the copy folder's own kinds and the slip its helper holds on disk (the wake's look, which
    has no gatekeeper's book in hand). False, never an error, when either cannot be read."""
    try:
        from . import research, talkrecords
        from .copy import Copy, load_slipbook
        copy = Path(copy_dir)
        helper = talkrecords._helper_name(copy)
        if helper is None:
            return False
        book, _ = load_slipbook(Copy.open(copy))
        return may_hear(research._kinds_in_force(copy), book.current(helper))
    except Exception:
        return False


def _version_number(conn, current: str, handed_at: str) -> int:
    """The number of the plan version that was current when the hand-off was recorded: versions are counted from
    the first of their chain (one REPLACES link at a time) as 1, 2, 3, and the hand-off belongs to the newest
    version whose time is not after its own. A hand-off older than every version (clocks that differ) belongs to the
    version that holds the part now."""
    from . import sorting
    chain, seen, here = [], {current}, current
    for _ in range(CHAIN_MAX):
        at = sorting.run(conn, _VERSION_AT, {"v": here})
        chain.append((str(at[0].get("at") or "") if at else "", here))
        found = sorting.run(conn, _VERSION_TO, {"v": here})
        found = [r for r in found if r["id"] not in seen]
        if not found:
            break
        here = found[0]["id"]
        seen.add(here)
    chain.reverse()  # the first version first
    number = len(chain)  # the version that holds the part now
    if handed_at:
        before = [i for i, (at, _) in enumerate(chain) if at and at <= handed_at]
        if before:
            number = before[-1] + 1
    return number


def handouts_to(conn, agent_id: str) -> list[dict]:
    """The hand-offs this Agent has not heard, oldest first and at most 200, each `{"id", "at", "by", "part",
    "title", "brief", "version"}`. Only a hand-off in force counts (`handout.in_force`: a newer one replaces it); a
    take-back (no laptop) and a hand-off of a part no current version holds are heard by nobody. It is heard by the
    Agent's own laptop's helpers (the Agent's id carries the copy's name); when the hand-off was a tap on "Who takes
    <part>?" (the program's own reason line, `talkchat.TAKE_WHY_RE`) only by the helper the tap named. Reads only;
    a copy whose kinds lack Handout gives []."""
    from . import handout, sessions, sorting
    laptop = sessions.laptop_of(agent_id)
    if not laptop:
        return []
    try:
        rows = sorting.run(conn, handout._HANDOUTS)
        replaced = {r["id"] for r in sorting.run(conn, handout._REPLACED)}
        mine = in_force_for(rows, replaced, laptop)
        if not mine:
            return []
        heard = {r["id"] for r in sorting.run(conn, _HEARD, {"a": agent_id})}
        named = sorting.run(conn, _AGENT, {"a": agent_id})
        name = str((named[0].get("name") if named else "") or agent_id)
        live = {}
        for r in sorting.live_choices(conn):
            live.setdefault(r["id"], r)
    except Exception:   # a copy that cannot answer tells the helper nothing, and the rest of its view stands
        return []
    from .talkchat import TAKE_WHY_RE
    out = []
    for part, h in mine.items():
        if h["handout"] in heard or part not in live:
            continue
        tapped = TAKE_WHY_RE.match(h["why"])
        if tapped and tapped.group(1) != name:
            continue   # the tap named another helper on this laptop
        try:
            number = _version_number(conn, live[part]["version"], h["at"])
        except Exception:
            number = 1
        out.append({"id": h["handout"], "at": h["at"], "by": h["by"], "part": part, "title": live[part]["title"] or part,
                    "brief": h["brief"], "version": number})
    return sorted(out, key=lambda h: (h["at"], h["id"]))[:200]


def in_force_for(rows: list, replaced: set, laptop: str) -> dict:
    """The hand-offs in force that go to `laptop`: {part id: the entry}."""
    from . import handout
    return {p: h for p, h in handout.in_force(rows, replaced).items() if h["laptop"] == laptop}


def line_text(h: dict) -> str:
    """The fixed line: `<Person> handed you “<part>” (v<n>).` (`The program` when nobody asked), then ` Brief:
    “<brief>”` when the hand-off has one, all on one line."""
    from . import handout, hooks
    who = hooks.plain(h.get("by"), handout.BY_MAX) or "The program"
    out = f"{who} handed you “{hooks.plain(h.get('title'))}” (v{int(h.get('version') or 1)})."
    brief = hooks.plain(h.get("brief"), handout.BRIEF_MAX)
    return out + (f" Brief: “{brief}”" if brief else "")
