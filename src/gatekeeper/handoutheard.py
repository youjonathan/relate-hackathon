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


# the work list's reads (switch `work_list`): the sign-in a Handout names, the one an Agent runs under, and the give-back a
# Handout carries on with who gave it back
_TO_SIGNIN = "MATCH (h:Handout)-[:TO_SIGNIN]->(s:SignIn) RETURN h.id AS id, s.id AS signin"
_RUNS_UNDER = "MATCH (a:Agent {id: $a})-[:RUNS_UNDER]->(s:SignIn) RETURN s.id AS id"
_CARRIES = ("MATCH (h:Handout)-[:CARRIES]->(g:GiveBack) OPTIONAL MATCH (a:Agent)-[:GAVE_BACK]->(g) "
            "RETURN h.id AS handout, g.id AS id, g.note AS note, g.branch AS branch, a.id AS agent, a.name AS helper")


def _work_list(copy_dir):
    """(give-backs read, sign-ins read): what the work list may read here. Both False with the switch `work_list` off, so
    nothing about a hand-off changes; each True when the kinds in force hold it."""
    from . import giveback, research, signins, switches
    if not switches.is_on("work_list", copy_dir):
        return False, False
    kinds = research._kinds_in_force(Path(copy_dir))
    return giveback.kinds_allow(kinds), signins.kinds_allow(kinds)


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


_UNKNOWN = object()


def handouts_to(conn, agent_id: str, copy_dir, tired=_UNKNOWN) -> list[dict]:
    """The hand-offs this Agent has not heard, oldest first and at most 200, each `{"id", "at", "by", "part",
    "title", "version"}` (`version` is the id of the version that holds the part now). Only a hand-off in force
    counts (`handout.in_force`: a newer one replaces it); a take-back (no laptop) and a hand-off of a part no
    current version holds are heard by nobody. It is heard on the Agent's own laptop (the Agent's id carries the
    copy's name; the helpers of that laptop are the Team page's, listed helpers included). When the hand-off was
    a tap on "Who takes <part>?" (the program's own reason line, `talkchat.TAKE_WHY_RE`) only the helper the tap named hears it; any other hand-off is heard by each helper of
    the laptop, only while no helper of the laptop has claimed the part since (`talkchat.unclaimed_laptops`). With the
    switch `fresh_helper` on a tired helper (`freshhelper.tired`) hears no hand-off a person's tap did not name it for;
    another helper of the laptop (and of the hand-off's sign-in) hears it, with `fresh` naming the tired helper's last
    note when there is one (`_fresh`). `tired` is this Agent's `freshhelper.tired` answer when the caller already has it.
    An inner helper never hears one: the hook asks for none (`Run.handout_news`). Reads only; a copy whose kinds
    lack Handout gives []."""
    from . import handout, sessions, sorting, talkchat
    laptop = sessions.laptop_of(agent_id)
    if not laptop:
        return []
    try:
        back, with_signins = _work_list(copy_dir)
        rows = sorting.run(conn, handout._HANDOUTS)
        replaced = {r["id"] for r in sorting.run(conn, handout._REPLACED)}
        gone = {}   # {Handout id: when it was given back}, read as `handout.current` reads it (only with the switch `work_list` on)
        if back:
            for r in sorting.run(conn, handout.RETURNED_AT):
                at = r["at"] if isinstance(r["at"], str) else ""
                gone[r["id"]] = max(gone.get(r["id"], ""), at)
        mine = in_force_for(rows, replaced, laptop, gone)
        if not mine:
            return []
        to_signin = {r["id"]: r["signin"] for r in sorting.run(conn, _TO_SIGNIN)} if with_signins else {}
        under = {r["id"] for r in sorting.run(conn, _RUNS_UNDER, {"a": agent_id})} if with_signins else set()
        carried = {}
        if back:
            for r in sorting.run(conn, _CARRIES):
                carried[r["handout"]] = {"id": r["id"], "note": r["note"], "branch": r["branch"], "agent": r["agent"],
                                         "helper": r["helper"]}
        heard = {r["id"] for r in sorting.run(conn, _HEARD, {"a": agent_id})}
        named = sorting.run(conn, _AGENT, {"a": agent_id})
        name = str((named[0].get("name") if named else "") or agent_id)
        live = {}
        for r in sorting.live_choices(conn):
            live.setdefault(r["id"], r)
        helpers = _helpers(conn, laptop, copy_dir)
        tired_me, tired_others = _tired_here(conn, agent_id, helpers, copy_dir, tired, with_signins)
    except Exception:   # a copy that cannot answer tells the helper nothing, and the rest of its view stands
        return []
    out = []
    for part, h in mine.items():
        if h["handout"] in heard or part not in live:
            continue
        if under and to_signin.get(h["handout"]) and to_signin[h["handout"]] not in under:
            continue   # it goes to a helper under another sign-in; a helper under none hears as before
        tapped = talkchat.TAKE_WHY_RE.match(h["why"])
        if tapped:
            if tapped.group(1) != name:
                continue   # the tap named another helper on this laptop
        elif not talkchat.unclaimed_laptops(helpers, {part: h}, set(live)):
            continue   # a helper of this laptop has claimed the part since
        elif tired_me:
            continue   # a tired helper gets no new part (switch `fresh_helper`); a person's tap is the one case it still hears
        entry = {"id": h["handout"], "at": h["at"], "by": h["by"], "part": part, "title": live[part]["title"] or part,
                 "version": live[part]["version"]}
        if h["handout"] in carried:
            entry["carries"] = carried[h["handout"]]
        elif tired_others and not tapped:
            fresh = _fresh(conn, tired_others, to_signin.get(h["handout"]) if with_signins else None, helpers,
                           h["handout"])
            if fresh:
                entry["fresh"] = fresh
        out.append(entry)
    return sorted(out, key=lambda h: (h["at"], h["id"]))[:200]


_RUNS_UNDER_ALL = "MATCH (a:Agent)-[:RUNS_UNDER]->(s:SignIn) RETURN a.id AS agent, s.id AS id"
_REGISTERED = "MATCH (a:Agent)-[:REGISTERED]->(:Session) RETURN a.id AS agent"
_HEARD_ALL = "MATCH (a:Agent)-[:HEARD]->(:Heard)-[:OF]->(h:Handout) RETURN a.id AS agent, h.id AS id"


def _tired_here(conn, agent_id: str, helpers: list[dict], copy_dir, mine=_UNKNOWN, with_signins=False):
    """(this Agent's `freshhelper.tired` answer or None, {id: {"name", "under", "heard"}} of the other helpers of the laptop
    that are tired and still live: a helper with an `Ended` record, an ended listing or a program no longer running
    (`holders.gone_reason`), and an inner helper, is passed over for nobody). Both empty
    with the switch `fresh_helper` off. One query counts the parts of every helper; `mine` is this Agent's answer when the
    caller has it."""
    from . import freshhelper, holders, sessions, sorting, switches
    if not switches.is_on("fresh_helper", copy_dir):
        return None, {}

    def read(statement, key="agent"):   # a read that fails is an empty set, never an error that silences hearing
        try:
            return {r[key] for r in sorting.run(conn, statement)}
        except Exception:
            return set()

    registered, listed = read(_REGISTERED), read(holders.LISTED)
    # an inner helper (no session record, no listing: `holders.holders`) never hears a hand-off, so it is passed over for nobody
    ids = [h["id"] for h in helpers if h["id"] != agent_id and (h["id"] in registered or h["id"] in listed or not registered)]
    if mine is _UNKNOWN:
        verdicts = freshhelper.tired_all(conn, copy_dir, [agent_id, *ids])
        mine = verdicts.pop(agent_id)
    else:
        verdicts = freshhelper.tired_all(conn, copy_dir, ids)
    weary = [i for i in ids if verdicts.get(i)]
    if not weary:
        return mine, {}
    # live as `holders` reads it: no `Ended` record, no listing a person ended, and a program still running (`gone_reason`)
    gone = read(holders.ENDED) | read(holders.LISTING_ENDED)
    laptop = sessions.laptop_of(agent_id) or ""
    weary = [i for i in weary if i not in gone and holders.gone_reason(
        copy_dir, laptop, {"ended": False, "laptop": sessions.laptop_of(i), "listed": i in listed, "agent": i}) is None]
    if not weary:
        return mine, {}
    under: dict = {}
    heard: dict = {}
    if with_signins:   # the SignIn kind is in this copy (`signins.kinds_allow`)
        try:
            for r in sorting.run(conn, _RUNS_UNDER_ALL):
                under.setdefault(r["agent"], set()).add(r["id"])
        except Exception:
            pass
    try:
        for r in sorting.run(conn, _HEARD_ALL):
            heard.setdefault(r["agent"], set()).add(r["id"])
    except Exception:
        pass
    others = {}
    for i in weary:
        named = sorting.run(conn, _AGENT, {"a": i})
        others[i] = {"name": str((named[0].get("name") if named else "") or i), "under": under.get(i, set()),
                     "heard": heard.get(i, set())}
    return mine, others


def _fresh(conn, tired_others: dict, signin, helpers: list[dict], handout_id: str):
    """`{"helper", "path", "branch"}` of the tired helper this hand-off was passed over for and has a note
    (`freshhelper.last_report`), else None. Only a tired helper that is live and would otherwise have heard the hand-off
    counts (`_tired_here` keeps the live ones): one that has not heard it yet, and, when it names a sign-in, one under that
    sign-in or under none. When several, the one with the newest Work."""
    from . import freshhelper
    best = []
    for helper in helpers:
        got = tired_others.get(helper["id"])
        if got is None or handout_id in got["heard"]:
            continue
        if signin and got["under"] and signin not in got["under"]:
            continue
        best.append((max((w["at"] or "" for w in helper["works"]), default=""), helper["id"]))
    for _, hid in sorted(best, reverse=True):
        note = freshhelper.last_report(conn, hid)
        if note:
            return {"helper": tired_others[hid]["name"], **note}
        break   # the newest Work's helper has no note: the usual line only
    return None


def in_force_for(rows: list, replaced: set, laptop: str, returned=frozenset()) -> dict:
    """The hand-offs in force that go to `laptop`: {part id: the entry}. `returned` is the Handouts a GiveBack RETURNS
    (ids, or {id: time} as `handout.in_force` reads it); the rule of `handout.current` and this one is the same one."""
    from . import handout
    return {p: h for p, h in handout.in_force(rows, replaced, returned).items() if h["laptop"] == laptop}


def line_text(h: dict) -> str:
    """The fixed line, nothing the hand-off carries but the three things: `<Person> handed you “<part>” (version
    <id>).` (`The program` when nobody asked), the person's name and the version as the helper's other lines give them.
    A hand-off that carries a give-back (`h["carries"]`, the switch `work_list`) is `giveback.carry_line`'s line instead."""
    from . import giveback, hooks
    who = hooks.person_name(h["by"]) if hooks.plain(h.get("by")) else "The program"
    part = f"“{hooks.plain(h.get('title'))}” (version {hooks.plain(h.get('version'), 64)})"
    back = h.get("carries")
    if back:   # a part carried on after a give-back: the one fixed line of `giveback.carry_line`, the note's path and no more
        agent = back.get("agent") or ""
        helper = "The program" if not agent or agent.endswith("-talkbox") else hooks.plain(back.get("helper") or "a helper")
        return giveback.carry_line(who, part, helper, hooks.plain(back.get("note"), 200), hooks.plain(back.get("branch"), 200))
    line = f"{who} handed you {part}."
    fresh = h.get("fresh")
    if fresh:   # passed over a tired helper (switch `fresh_helper`): the usual line, then the one fixed sentence about its note
        from . import freshhelper
        line += " " + freshhelper.fresh_line(fresh.get("helper"), fresh.get("path"), fresh.get("branch"))
    return line
