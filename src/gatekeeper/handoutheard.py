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


def _helpers(conn, laptop: str, copy_dir) -> list[dict]:
    """The Agents of `laptop` in the shape `talkchat.unclaimed_laptops` reads: `{"id", "laptop", "tool", "works":
    [{"id", "at", "choices": [{"id"}]}]}`. The works come from the queries the Team page's helper list reads
    (`sorting.WORKS`, `pagedata.WORK_TIMES`, `pagedata.AGENTS`); each Agent's laptop is the Team page's own
    (`pagedata.laptops_in` over the copy's change log), so a listed helper counts on its listing's laptop."""
    from . import pagedata, sorting
    works: dict = {}
    for r in sorting.run(conn, sorting.WORKS):
        if r["work"] is None:
            continue
        w = works.setdefault(r["agent"], {}).setdefault(r["work"], {"id": r["work"], "at": None, "choices": []})
        if r["choice"] is not None:
            w["choices"].append({"id": r["choice"]})
    for r in sorting.run(conn, pagedata.WORK_TIMES):
        if r["work"] in works.get(r["agent"], {}):
            works[r["agent"]][r["work"]]["at"] = r["at"]
    laptops = pagedata.laptops_in(pagedata.log_entries_of(Path(copy_dir))[0])
    return [{"id": r["id"], "laptop": laptops.get(r["id"]) or "", "tool": r["tool"],
             "works": list(works.get(r["id"], {}).values())}
            for r in sorting.run(conn, pagedata.AGENTS) if laptops.get(r["id"]) == laptop]


def handouts_to(conn, agent_id: str, copy_dir) -> list[dict]:
    """The hand-offs this Agent has not heard, oldest first and at most 200, each `{"id", "at", "by", "part",
    "title", "version"}` (`version` is the id of the version that holds the part now). Only a hand-off in force
    counts (`handout.in_force`: a newer one replaces it); a take-back (no laptop) and a hand-off of a part no
    current version holds are heard by nobody. It is heard on the Agent's own laptop (the Agent's id carries the
    copy's name; the helpers of that laptop are the Team page's, listed helpers included). When the hand-off was
    a tap on "Who takes <part>?" (the program's own reason line, `talkchat.TAKE_WHY_RE`) only the helper the tap named hears it; any other hand-off is heard by each helper of
    the laptop, only while no helper of the laptop has claimed the part since (`talkchat.unclaimed_laptops`).
    An inner helper never hears one: the hook asks for none (`Run.handout_news`). Reads only; a copy whose kinds
    lack Handout gives []."""
    from . import handout, sessions, sorting, talkchat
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
        helpers = _helpers(conn, laptop, copy_dir)
    except Exception:   # a copy that cannot answer tells the helper nothing, and the rest of its view stands
        return []
    out = []
    for part, h in mine.items():
        if h["handout"] in heard or part not in live:
            continue
        tapped = talkchat.TAKE_WHY_RE.match(h["why"])
        if tapped:
            if tapped.group(1) != name:
                continue   # the tap named another helper on this laptop
        elif not talkchat.unclaimed_laptops(helpers, {part: h}, set(live)):
            continue   # a helper of this laptop has claimed the part since
        out.append({"id": h["handout"], "at": h["at"], "by": h["by"], "part": part, "title": live[part]["title"] or part,
                    "version": live[part]["version"]})
    return sorted(out, key=lambda h: (h["at"], h["id"]))[:200]


def in_force_for(rows: list, replaced: set, laptop: str) -> dict:
    """The hand-offs in force that go to `laptop`: {part id: the entry}."""
    from . import handout
    return {p: h for p, h in handout.in_force(rows, replaced).items() if h["laptop"] == laptop}


def line_text(h: dict) -> str:
    """The fixed line, nothing the hand-off carries but the three things: `<Person> handed you “<part>” (version
    <id>).` (`The program` when nobody asked), the person's name and the version as the helper's other lines give them."""
    from . import hooks
    who = hooks.person_name(h["by"]) if hooks.plain(h.get("by")) else "The program"
    return f"{who} handed you “{hooks.plain(h.get('title'))}” (version {hooks.plain(h.get('version'), 64)})."
