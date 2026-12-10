"""The next part for this laptop: the glue between the plan, the laptops taking work and the hand-out rule.

The runner calls `next_for` whenever a helper slot frees (switch `runner_next` on, no `--parts`). It collects the plan's open
parts and every laptop now taking work, gives them to `handout.hand_out` (the one rule, docs/handout.md) and returns the part
for this laptop, if any. A part already handed to this laptop (by a person, or by the program in an earlier call) that its
run has not started comes first. Nothing here picks a part by its own rule, writes a Handout for another laptop or records
a pick as a person's.

The open list leaves out anything this laptop alone knows, but for its own run's merged needs: every laptop gives `assign` the
same inputs as far as their graphs are in step.

This module imports nothing heavy at load; everything else is imported inside the functions that need it."""

from pathlib import Path

# the files-first query: the Agents whose Work changed a File that some Work serving the part also changed
# (a link is walked once in a pattern, so a Work that serves the part itself is a query of its own)
FILES = ("MATCH (a:Agent)-[:TOOK]->(w:Work)-[:CHANGED]->(f:File)<-[:CHANGED]-(w2:Work)-[:SERVES]->(c:Choice) "
         "WHERE w <> w2 RETURN DISTINCT a.id AS agent, c.id AS part")
OWN_FILES = ("MATCH (a:Agent)-[:TOOK]->(w:Work)-[:CHANGED]->(:File), (w)-[:SERVES]->(c:Choice) "
             "RETURN DISTINCT a.id AS agent, c.id AS part")


def open_parts(the_plan: dict, tonight: dict, held: dict) -> list[str]:
    """The ids of the open parts in the plan's order: live parts `plan.why_not` lets start (every live part counts as
    tonight's), minus every part that has a Handout in force (`held` is `handout.current`'s answer), whoever it names. A part
    some laptop holds, or whose needs are not merged in this run, is not open."""
    from . import plan
    parts = the_plan["parts"]
    return [p["id"] for p in parts if p["id"] not in held and plan.why_not(the_plan, p, tonight, parts) is None]


def holds(the_plan: dict, me: str, running_parts) -> dict:
    """{copy name: [part ids]} the parts an Agent of that copy has taken now (the plan's `taken_by`), and for this copy
    also the parts its run is running."""
    from .. import decided
    out: dict[str, set] = {}
    for p in the_plan["parts"]:
        taken = p.get("taken_by")
        copy = decided.laptop_of(taken["agent"], me) if taken else None
        if copy:
            out.setdefault(copy, set()).add(p["id"])
    out.setdefault(me, set()).update(running_parts)
    return {c: sorted(ids) for c, ids in sorted(out.items())}


def laptops(data, the_plan: dict, me: str, running_parts, now, copy_dir=None) -> dict:
    """`assign`'s `laptops`: every laptop whose newest `Taking` runs past `now`, and this laptop always. With the switch `room`
    on, a laptop's `room` and `left` come from its newest reading; with it off or no reading they are "unknown" and None."""
    from .. import room, switches, taking
    names = set(taking.live(taking.newest(data), now)) | {me}
    readings = room.for_assign(data.rooms()) if switches.is_on("room", copy_dir) else {}
    held = holds(the_plan, me, running_parts)
    out = {}
    for name in sorted(names):
        seen = readings.get(name) or {}
        out[name] = {"room": seen.get("room", "unknown"), "left": seen.get("left"), "holds": held.get(name, []),
                     "lent": False}
    return out


def files_by(data, the_plan: dict, tonight: dict, me: str) -> dict:
    """{part id: [copy names]} for files first: this laptop for a part whose needs this run merged tonight, and every
    laptop whose Agents did Work that changed a File which some Work serving the part also changed (the laptop from the
    Agent's id). Reads only."""
    from .. import decided
    ids = {p["id"] for p in the_plan["parts"]}
    out: dict[str, set] = {}
    for p in the_plan["parts"]:
        if p["needs"] and all(n in tonight.get("merged", ()) for n in p["needs"]):
            out.setdefault(p["id"], set()).add(me)
    rows = data._read(lambda: data._rows(FILES) + data._rows(OWN_FILES))
    for r in rows:
        copy = decided.laptop_of(r["agent"], me)
        if copy and r["part"] in ids:
            out.setdefault(r["part"], set()).add(copy)
    return {part: sorted(copies) for part, copies in out.items()}


def mine(the_plan: dict, tonight: dict, held: dict, me: str) -> dict | None:
    """The part already handed to this laptop that its run has not started, finished, merged or skipped and no other live
    session holds, with a person's hand-off before the program's and then the plan's order; None for none. A part still
    waits for its needs. Returns {"part", "handout", "why", "by", "brief", "took"}."""
    from . import plan
    parts = the_plan["parts"]
    found = []
    for rank, p in enumerate(parts):
        h = held.get(p["id"])
        if h and h["laptop"] == me and plan.why_not(the_plan, p, tonight, parts) is None:
            found.append((h["by"] == "", rank, p, h))
    if not found:
        return None
    _, _, part, h = min(found, key=lambda f: f[:2])
    return {"part": part, "handout": h["handout"], "why": h["why"], "by": h["by"], "brief": h["brief"],
            "took": h["by"] == ""}


def next_for(copy_dir, the_plan: dict, tonight: dict, running_parts, now) -> dict | None:
    """The next part for this laptop, or None when nothing is for it now. `tonight` is the runner's own, `running_parts`
    the ids this run runs now, `now` a timezone-aware UTC time. Returns {"part": the plan's part dict, "handout": its id,
    "why": a line, "by": "" or the person, "brief": the Handout's brief ("" for none), "took": True when the program
    chose it}. Raises handout.HandoutError, one plain line, when the plan or the records cannot be read or recorded."""
    from .. import client, handout
    from ..pagedata import PageData, PageDataError
    copy = Path(copy_dir)
    me = client.copy_name(copy)
    if me is None:
        raise handout.HandoutError(f"{copy} is not a copy folder")
    try:
        data = PageData(copy)
    except PageDataError as e:
        raise handout.HandoutError(f"the plan could not be read ({e}), so nothing was handed out") from None
    try:
        try:
            held = handout.current(data)
            first = mine(the_plan, tonight, held, me)
            if first is None:
                opens = open_parts(the_plan, tonight, held)
                if not opens:
                    return None
                taking_now = laptops(data, the_plan, me, running_parts, now, copy)
                by_files = files_by(data, the_plan, tonight, me)
        except PageDataError as e:
            raise handout.HandoutError(f"the plan could not be read ({e}), so nothing was handed out") from None
    finally:
        data.close()
    by_id = {p["id"]: p for p in the_plan["parts"]}
    if first is not None:
        return first
    names = {p["id"]: p["title"] for p in the_plan["parts"]}
    got = handout.hand_out(copy, opens, taking_now, names, by_files)
    if got is None:
        return None
    return {"part": by_id[got["part"]], "handout": got["handout"], "why": got["why"], "by": "", "brief": "",
            "took": True}
