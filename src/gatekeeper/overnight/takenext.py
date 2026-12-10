"""The next part for this laptop: the glue between the plan, the laptops taking work and the hand-out rule.

The runner calls `next_for` whenever a helper slot frees (switch `runner_next` on, no `--parts`). It collects the plan's open
parts and every laptop now taking work, gives them to `handout.assign` (the one rule, docs/handout.md) and returns the part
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


# the Agents' Work that serves a part, with the Work's time (set by the gatekeeper when it is written): a helper's claim
ACTED = ("MATCH (a:Agent)-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) RETURN DISTINCT a.id AS agent, c.id AS part, w.at AS at")


def acted_on(data, me: str) -> dict:
    """{part id: [(copy name, time of the Work)]} for the Work that some Agent TOOK and that SERVES the part: a helper
    claimed it (`hooks.claim` adds the Work with its time, `SERVES` to the part and `TOOK` from the Agent). Reads only."""
    from .. import decided
    out: dict[str, list] = {}
    for r in data._read(lambda: data._rows(ACTED)):
        copy = decided.laptop_of(r["agent"], me)
        if copy:
            out.setdefault(r["part"], []).append((copy, r["at"] if isinstance(r["at"], str) else ""))
    return out


def was_acted(h: dict, part: str, acted: dict | None) -> bool:
    """Whether an Agent of the laptop the Handout names has Work serving the part at or after the Handout's `at` (the
    gatekeeper's times have one-second steps, so a tie counts)."""
    return any(copy == h["laptop"] and at >= h["at"] for copy, at in (acted or {}).get(part, ()))


def lapsed(held: dict, taking_names, acted: dict | None) -> dict:
    """{part id: handout id} for each program Handout (`by` empty) in force that no longer holds its part: its laptop is
    not taking work (`taking_names`) and has not acted on it. A person's Handout and a take-back (`laptop` "") always
    hold; `taking_names` None means every laptop counts as taking work."""
    if taking_names is None:
        return {}
    return {part: h["handout"] for part, h in held.items()
            if h["by"] == "" and h["laptop"] != "" and h["laptop"] not in taking_names and not was_acted(h, part, acted)}


def open_parts(the_plan: dict, tonight: dict, held: dict, taking_names=None, acted=None) -> list[str]:
    """The ids of the open parts in the plan's order: leaf parts only, live parts `plan.why_not` lets start (every live
    part counts as tonight's), minus every part that has a Handout in force (`held` is `handout.current`'s answer),
    whoever it names, but for a program Handout that has lapsed (`lapsed`: pass `taking_names`, the laptops taking work,
    and `acted`, `acted_on`'s answer). A part some laptop holds, or whose needs are not merged in this run, is not open.
    A person who wants a parent part names it with `--parts` or hands it by Handout."""
    from . import plan
    parts = the_plan["parts"]
    gone = lapsed(held, taking_names, acted)
    return [p["id"] for p in parts if p.get("leaf", True) and (p["id"] not in held or p["id"] in gone)
            and plan.why_not(the_plan, p, tonight, parts) is None]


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
    """`assign`'s `laptops`: every other laptop whose newest `Taking` runs past `now` and that holds fewer parts than its `helpers` (none saying
    means 1), and this laptop always (the runner asks only when a slot is free here). With the switch `room`
    on, a laptop's `room` and `left` come from its newest reading; with it off or no reading they are "unknown" and None."""
    from .. import room, switches, taking
    rows = taking.newest(data)
    helpers = {r["copy"]: r["helpers"] for r in rows}
    names = set(taking.live(rows, now)) | {me}
    readings = room.for_assign(data.rooms()) if switches.is_on("room", copy_dir) else {}
    held = holds(the_plan, me, running_parts)
    out = {}
    for name in sorted(names):
        if name != me and len(held.get(name, [])) >= (helpers.get(name) or 1):
            continue   # every helper slot of that laptop is held: it is not taking work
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


def mine(the_plan: dict, tonight: dict, held: dict, me: str, acted=None) -> dict | None:
    """The part already handed to this laptop that its run has not started, finished, merged or skipped, no other live
    session holds and none of this laptop's helpers has acted on since the Handout (`acted_on`'s answer), with a person's hand-off before the program's and then the plan's order; None for none. A part still
    waits for its needs. Returns {"part", "handout", "why", "by", "brief", "took"}."""
    from . import plan
    parts = the_plan["parts"]
    found = []
    for rank, p in enumerate(parts):
        h = held.get(p["id"])
        if h and h["laptop"] == me and not was_acted(h, p["id"], acted) and plan.why_not(the_plan, p, tonight, parts) is None:
            found.append((h["by"] == "", rank, p, h))
    if not found:
        return None
    _, _, part, h = min(found, key=lambda f: f[:2])
    return {"part": part, "handout": h["handout"], "why": h["why"], "by": h["by"], "brief": h["brief"],
            "took": h["by"] == ""}


def _taking_names(data, me: str, now) -> set:
    """The copy names taking work now (their newest `Taking` runs past `now`), and this laptop always."""
    from .. import taking
    return set(taking.live(taking.newest(data), now)) | {me}


def _read_all(copy: Path, me: str, the_plan: dict, tonight: dict, running_parts, now, for_hand_out: bool):
    """Everything the choice reads from the graph, in one read: {"held", "acted", "names", "first", "opens", "lapse",
    "taking_now", "by_files"}. With `for_hand_out` False the last three are None (`anything_left` needs no more)."""
    from .. import handout
    from ..pagedata import PageData, PageDataError
    try:
        data = PageData(copy)
    except PageDataError as e:
        raise handout.HandoutError(f"the plan could not be read ({e}), so nothing was handed out") from None
    try:
        try:
            held = handout.current(data)
            acted = acted_on(data, me)
            names = _taking_names(data, me, now)
            first = mine(the_plan, tonight, held, me, acted)
            opens = open_parts(the_plan, tonight, held, names, acted)
            out = {"held": held, "acted": acted, "names": names, "first": first, "opens": opens,
                   "lapse": lapsed(held, names, acted), "taking_now": None, "by_files": None}
            if for_hand_out and first is None and opens:
                out["taking_now"] = laptops(data, the_plan, me, running_parts, now, copy)
                out["by_files"] = files_by(data, the_plan, tonight, me)
            return out
        except PageDataError as e:
            raise handout.HandoutError(f"the plan could not be read ({e}), so nothing was handed out") from None
    finally:
        data.close()


def next_for(copy_dir, the_plan: dict, tonight: dict, running_parts, now) -> dict | None:
    """The next part for this laptop, or None when nothing is for it now. `tonight` is the runner's own, `running_parts`
    the ids this run runs now, `now` a timezone-aware UTC time. Returns {"part": the plan's part dict, "handout": its id,
    "why": a line, "by": "" or the person, "brief": the Handout's brief ("" for none), "took": True when the program
    chose it}. Raises handout.HandoutError, one plain line, when the plan or the records cannot be read or recorded.
    The one rule is `handout.assign`; a part whose program Handout lapsed (`lapsed`) is given again with a Handout that
    REPLACES the lapsed one, a record `handout.hand_out` cannot make as it leaves every part with a Handout out."""
    from .. import client, handout
    copy = Path(copy_dir)
    me = client.copy_name(copy)
    if me is None:
        raise handout.HandoutError(f"{copy} is not a copy folder")
    got = _read_all(copy, me, the_plan, tonight, running_parts, now, True)
    if got["first"] is not None:
        return got["first"]
    if not got["opens"]:
        return None
    by_id = {p["id"]: p for p in the_plan["parts"]}
    names = {p["id"]: p["title"] for p in the_plan["parts"]}
    mine_now = handout.assign(got["opens"], got["taking_now"], names, got["by_files"]).get(me)
    if not mine_now or mine_now["part"] is None:
        return None
    part = mine_now["part"]
    hid = handout.record(copy, part, me, mine_now["why"], by="", replaces=got["lapse"].get(part))
    return {"part": by_id[part], "handout": hid, "why": mine_now["why"], "by": "", "brief": "", "took": True}


def anything_left(copy_dir, the_plan: dict, tonight: dict, running_parts, now) -> bool:
    """Whether the runner may still get work from the plan: True while a part is open (`open_parts`), a Handout in force
    hands this laptop a part it has not acted on, or a live part is held by another laptop taking work (that laptop's
    helpers may yet merge a need or give the part back). Reads only; raises handout.HandoutError as `next_for` does."""
    from .. import client, handout
    copy = Path(copy_dir)
    me = client.copy_name(copy)
    if me is None:
        raise handout.HandoutError(f"{copy} is not a copy folder")
    got = _read_all(copy, me, the_plan, tonight, running_parts, now, False)
    if got["first"] is not None or got["opens"]:
        return True
    others = got["names"] - {me}
    if any(ids for copy_name, ids in holds(the_plan, me, running_parts).items() if copy_name in others):
        return True
    live = {p["id"] for p in the_plan["parts"]}
    gone = set(tonight.get("merged", ())) | set(tonight.get("skipped", ()))
    return any(h["laptop"] in others and part in live and part not in gone and not was_acted(h, part, got["acted"])
               for part, h in got["held"].items())  # a part its holder acted on never comes back (`mine`); a helper still on it is in `holds`
