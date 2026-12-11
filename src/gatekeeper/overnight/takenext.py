"""The next part for this laptop: the glue between the plan, the laptops taking work and the hand-out rule.

The runner calls `next_for` whenever a helper slot frees (switch `runner_next` on, no `--parts`). It collects the plan's open
parts and every laptop now taking work, gives them to `handout.assign` (the one rule, docs/handout.md) and returns the part
for this laptop, if any. A part already handed to this laptop (by a person, or by the program in an earlier call) that its
run has not started comes first. Nothing here picks a part by its own rule, writes a Handout for another laptop or records
a pick as a person's.

The open list leaves out anything this laptop alone knows, but for its own run's merged needs: every laptop gives `assign` the
same inputs as far as their graphs are in step.

This module imports nothing heavy at load; everything else is imported inside the functions that need it."""

from datetime import datetime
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


def released(data, me: str) -> set:
    """{(Agent id, part id)}: the Agents whose hold on a part a give-back ended (switch `work_list`; none with it off or kinds
    without give-backs). A GiveBack of the part by an Agent releases that Agent when it was made at or after the Agent's
    newest Work on the part (a helper that gave its part back keeps running, so the plan's `taken_by` still names it). A
    GiveBack the program made from the record (the laptop's talk-box Agent, because the helper's process died with no `Ended`
    record) releases each other Agent of that laptop whose newest Work on the part is strictly older (a helper started on
    the part in the give-back's own second is not released). A claim made after the give-back holds the part again."""
    from .. import decided, giveback, switches
    if not switches.is_on("work_list", data.root):
        return set()
    gbs = [g for g in giveback.every(data) if g["part"] and g["at"]]
    if not gbs:
        return set()
    newest: dict[tuple, str] = {}
    for r in data._read(lambda: data._rows(ACTED)):
        key = (r["agent"], r["part"])
        newest[key] = max(newest.get(key, ""), r["at"] if isinstance(r["at"], str) else "")
    out = set()
    for g in gbs:
        giver = g.get("agent") or ""
        for (agent, part), at in newest.items():
            if part != g["part"]:
                continue
            if agent == giver and at <= g["at"]:
                out.add((agent, part))
            elif giver.endswith("-talkbox") and agent != giver and at < g["at"] \
                    and decided.laptop_of(agent, me) == decided.laptop_of(giver, me):
                out.add((agent, part))
    return out


def release(the_plan: dict, gone: set) -> dict:
    """The plan with `taken_by` cleared for each part whose holder `released` says gave it up (the same plan object when none)."""
    if not gone:
        return the_plan
    parts = [{**p, "taken_by": None} if p.get("taken_by") and (p["taken_by"]["agent"], p["id"]) in gone else p
             for p in the_plan["parts"]]
    return {**the_plan, "parts": parts}


def merged_parts(home) -> dict:
    """{part id: the latest time one of this laptop's own runs merged it} from the run folders under the kit home
    (`<home>/overnight/<run id>/helpers/<nn>/record.json`: the helper's `part` and its `merge`). Reads only; a folder or
    record that cannot be read or has no time is left out."""
    from . import layout
    out: dict[str, datetime] = {}
    for run in layout.list_runs(home):
        for record in sorted((run / "helpers").glob("*/record.json")):
            data = layout.read_json(record)
            merge = data.get("merge") if isinstance(data, dict) else None
            part = (data.get("part") or {}).get("id") if isinstance(data, dict) else None
            if not part or not isinstance(merge, dict):
                continue
            try:
                at = layout.parse_utc(merge["at"])
            except (KeyError, TypeError, ValueError):
                continue
            if part not in out or at > out[part]:
                out[part] = at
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
    """`assign`'s `laptops`: every other laptop whose newest `Taking` runs past `now` and that is not full (its newest `free` is not 0;
    a record with no `free` is full while it holds as many parts as its `helpers`, none saying means 1), and this laptop always (the runner asks only when a slot is free here). With the switch `room`
    on, a laptop's `room` and `left` come from its newest reading; with it off or no reading they are "unknown" and None."""
    from .. import room, switches, taking
    rows = taking.newest(data)
    helpers = {r["copy"]: r["helpers"] for r in rows}
    free = {r["copy"]: r.get("free") for r in rows}
    names = set(taking.live(rows, now)) | {me}
    readings = room.for_assign(data.rooms()) if switches.is_on("room", copy_dir) else {}
    held = holds(the_plan, me, running_parts)
    out = {}
    for name in sorted(names):
        if name != me and (free[name] == 0 if free.get(name) is not None
                           else len(held.get(name, [])) >= (helpers.get(name) or 1)):
            continue   # the laptop says no slot is free (or, saying nothing, every slot is held): it is not taking work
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


def mine(the_plan: dict, tonight: dict, held: dict, me: str, merged=None) -> dict | None:
    """The part already handed to this laptop that its run has not started, finished, merged or skipped tonight, no other
    live session holds and this laptop's own earlier runs have not merged since the Handout (`merged_parts`' answer;
    a part acted on but not merged, such as one whose helper was stopped at the stop time, comes back), with a person's
    hand-off before the program's and then the plan's order; None for none. A part still waits for its needs.
    Returns {"part", "handout", "why", "by", "brief", "took"}."""
    from . import plan
    from .layout import parse_utc
    parts = the_plan["parts"]
    found = []
    for rank, p in enumerate(parts):
        h = held.get(p["id"])
        if not h or h["laptop"] != me or plan.why_not(the_plan, p, tonight, parts) is not None:
            continue
        done = (merged or {}).get(p["id"])
        if done is not None and done >= parse_utc(h["at"]):   # one-second steps, so a tie counts
            continue
        found.append((h["by"] == "", rank, p, h))
    if not found:
        return None
    _, _, part, h = min(found, key=lambda f: f[:2])
    out = {"part": part, "handout": h["handout"], "why": h["why"], "by": h["by"], "brief": h["brief"],
           "took": h["by"] == ""}
    if h.get("signin"):   # handed to one of this laptop's sign-ins (switch `work_list`)
        out["signin"] = h["signin"]
    return out


def _taking_names(data, me: str, now) -> set:
    """The copy names taking work now (their newest `Taking` runs past `now`), and this laptop always."""
    from .. import taking
    return set(taking.live(taking.newest(data), now)) | {me}


def _read_all(copy: Path, me: str, the_plan: dict, tonight: dict, running_parts, now, for_hand_out: bool, home=None):
    """Everything the choice reads from the graph, in one read: {"plan", "held", "acted", "names", "first", "opens", "lapse",
    "taking_now", "by_files", "waiting"} ("plan" is the plan with the holds a give-back ended cleared, `release`; "waiting" is
    `giveback.open_givebacks`' answer, {} with the switch `work_list` off). With `for_hand_out` False the last three are None (`anything_left` needs no more)."""
    from .. import handout
    from ..pagedata import PageData, PageDataError
    try:
        data = PageData(copy)
    except PageDataError as e:
        raise handout.HandoutError(f"the plan could not be read ({e}), so nothing was handed out") from None
    try:
        try:
            from .. import giveback, switches
            the_plan = release(the_plan, released(data, me))
            held = handout.current(data)
            acted = acted_on(data, me)
            names = _taking_names(data, me, now)
            first = mine(the_plan, tonight, held, me, merged_parts(home or copy.parent))
            opens = open_parts(the_plan, tonight, held, names, acted)
            out = {"plan": the_plan, "held": held, "acted": acted, "names": names, "first": first, "opens": opens,
                   "lapse": lapsed(held, names, acted), "taking_now": None, "by_files": None, "waiting": {}}
            if switches.is_on("work_list", copy) and opens:
                out["waiting"] = giveback.open_givebacks(data)
            if for_hand_out and first is None and opens:
                out["taking_now"] = laptops(data, the_plan, me, running_parts, now, copy)
                out["by_files"] = files_by(data, the_plan, tonight, me)
            return out
        except PageDataError as e:
            raise handout.HandoutError(f"the plan could not be read ({e}), so nothing was handed out") from None
    finally:
        data.close()


def next_for(copy_dir, the_plan: dict, tonight: dict, running_parts, now, home=None) -> dict | None:
    """The next part for this laptop, or None when nothing is for it now. `tonight` is the runner's own, `running_parts`
    the ids this run runs now, `now` a timezone-aware UTC time, `home` the kit home whose run folders say what this laptop merged (the copy's parent when not given). Returns {"part": the plan's part dict, "handout": its id,
    "why": a line, "by": "" or the person, "brief": the Handout's brief ("" for none), "took": True when the program
    chose it}. Raises handout.HandoutError, one plain line, when the plan or the records cannot be read or recorded.
    The one rule is `handout.assign`; a part whose program Handout lapsed (`lapsed`) is given again with a Handout that
    REPLACES the lapsed one, a record `handout.hand_out` cannot make as it leaves every part with a Handout out."""
    from .. import client, handout
    copy = Path(copy_dir)
    me = client.copy_name(copy)
    if me is None:
        raise handout.HandoutError(f"{copy} is not a copy folder")
    mine_signins = _my_signins(copy, me, home)
    if mine_signins is not None:
        return _next_for_signins(copy, me, mine_signins, the_plan, tonight, running_parts, now, home)
    got = _read_all(copy, me, the_plan, tonight, running_parts, now, True, home)
    if got["first"] is not None:
        return got["first"]
    if not got["opens"]:
        return None
    the_plan = got["plan"]
    by_id = {p["id"]: p for p in the_plan["parts"]}
    names = {p["id"]: p["title"] for p in the_plan["parts"]}
    mine_now = handout.assign(got["opens"], got["taking_now"], names, got["by_files"]).get(me)
    if not mine_now or mine_now["part"] is None:
        return None
    part = mine_now["part"]
    back = got["waiting"].get(part)   # a given-back part goes out carrying its give-back, with or without sign-ins
    hid = handout.record(copy, part, me, mine_now["why"], by="", replaces=got["lapse"].get(part),
                         carries=back["id"] if back else None)
    return {"part": by_id[part], "handout": hid, "why": mine_now["why"], "by": "", "brief": "", "took": True}


# ---- the work list: one taker for each sign-in (switch `work_list`, docs/work-list.md) -------------------

def _my_signins(copy: Path, me: str, home) -> list | None:
    """This laptop's sign-ins (`signins.load`) when the work list applies here: the switch `work_list` is on, the file has
    at least one and the kinds hold sign-ins; else None, and every call below behaves as it always did."""
    from .. import research, signins, switches
    if not switches.is_on("work_list", copy):
        return None
    try:
        mine = signins.load(home or copy.parent)
    except signins.SignInError as e:
        from .. import handout
        raise handout.HandoutError(str(e)) from None
    if not mine or not signins.kinds_allow(research._kinds_in_force(copy)):
        return None
    return [{**e, "id": signins.signin_id(me, e["tool"], e["label"])} for e in mine]


def files_by_agents(data, the_plan: dict) -> dict:
    """{part id: [Agent ids]} whose Work changed a File that the part's own Work, or some other Work serving it, changed
    (the two queries `files_by` reads, kept by Agent so a sign-in can be told). Reads only."""
    ids = {p["id"] for p in the_plan["parts"]}
    out: dict[str, set] = {}
    for r in data._read(lambda: data._rows(FILES) + data._rows(OWN_FILES)):
        if r["part"] in ids:
            out.setdefault(r["part"], set()).add(r["agent"])
    return {part: sorted(agents) for part, agents in out.items()}


def _taker_entries(data, the_plan, me, mine_signins, running_parts, now, copy, held):
    """Everyone `assign` may give a part to, keyed by sign-in id (this laptop's and other laptops' sign-ins) or by copy
    name (a laptop taking work with no SignIn): {key: facts}.

    The one rule for every sign-in, this laptop's too, so that each laptop gives `assign` the same takers as far as the
    graphs are in step (a sign-in's `helpers` is in a laptop's own `signins.json` only, so no other laptop can use it): a
    sign-in of a laptop that is taking work (`laptops`) is a taker when it holds no part, or when its laptop's newest live
    `Taking` says `free` is above 0 (the one count of slots the laptop publishes). A laptop with no live `Taking` is seen by
    no other laptop; for this laptop's own sign-ins then, and only then, `helpers` decides (a sign-in is a taker while it holds
    fewer parts than its helpers). A sign-in of this laptop that is a taker by the shared rule but holds as many parts as its
    own `helpers` stays in the list, so this laptop and the others agree who is ahead; `full_here` names it, and the part
    `assign` gives it is not taken here (no laptop takes it; the next call, after the sign-in or the laptop's `Taking`
    moved, gives it again). The price: a part can wait a round, and no part is ever handed to two laptops."""
    from .. import handout, signins, taking
    rows = signins.rows(data)
    by_agent = signins.agents(data)
    taken_under: dict[str, set] = {}
    for p in the_plan["parts"]:
        taken = p.get("taken_by")
        sid = by_agent.get(taken["agent"]) if taken else None
        if sid:
            taken_under.setdefault(sid, set()).add(p["id"])
    handed: dict[str, set] = {}
    for part, h in held.items():
        if h.get("signin"):
            handed.setdefault(h["signin"], set()).add(part)

    def holds(sid):
        return sorted(handed.get(sid, set()) | taken_under.get(sid, set()))
    newest = taking.newest(data)
    live_now = set(taking.live(newest, now))
    published = {r["copy"]: r for r in newest if r["copy"] in live_now}
    seen = {r["id"]: r for r in rows}
    readings = signins.for_assign([r for r in rows if r["copy"] == me])

    def slot_free(copy_name):
        row = published.get(copy_name)
        return row is not None and isinstance(row.get("free"), int) and row["free"] > 0
    out = {}
    for e in mine_signins:
        mine_holds = holds(e["id"])
        if mine_holds and not slot_free(me) and (me in published or len(mine_holds) >= e["helpers"]):
            continue   # it holds a part and no slot is published free (nobody else counts it either)
        facts = readings.get(e["id"]) or signins.for_assign([{"id": e["id"]}])[e["id"]]
        out[e["id"]] = {**facts, "holds": mine_holds}
    others = laptops(data, the_plan, me, running_parts, now, copy)
    for name in sorted(others):
        if name == me:
            continue
        theirs = [r for r in rows if r["copy"] == name]
        if not theirs:
            out[name] = others[name]
            continue
        for r in theirs:
            h = holds(r["id"])
            if h and not slot_free(name):
                continue   # it holds a part, and its laptop does not say a slot is free
            out[r["id"]] = {**signins.for_assign([r])[r["id"]], "holds": h}
    return out


def full_here(data, the_plan, mine_signins, held) -> set:
    """The ids of this laptop's sign-ins that hold as many parts as their own `helpers`: a part `assign` gives one of them
    is not taken here (see `_taker_entries`)."""
    from .. import signins
    by_agent = signins.agents(data)
    count: dict[str, set] = {}
    for p in the_plan["parts"]:
        taken = p.get("taken_by")
        sid = by_agent.get(taken["agent"]) if taken else None
        if sid:
            count.setdefault(sid, set()).add(p["id"])
    for part, h in held.items():
        if h.get("signin"):
            count.setdefault(h["signin"], set()).add(part)
    return {e["id"] for e in mine_signins if len(count.get(e["id"], ())) >= e["helpers"]}


BACK_AFTER_RESET = "{label} has room again after its reset, so {part} goes back to it: its helpers already changed these files."   # stand-in words (picks page)


def started_lately(data, now) -> dict:
    """{SignIn id: how many Handouts were made to it in the `signins.STAGGER_MINUTES` minutes before `now`}: every Handout
    with a `TO_SIGNIN` link counts, one a GiveBack returned, one that carried a give-back on or one another replaced
    too. Reads only."""
    from datetime import timedelta
    from .. import handout, signins, taking
    since = now - timedelta(minutes=signins.STAGGER_MINUTES)
    at = {r["id"]: taking._parse(r.get("at")) for r in data._read(lambda: data._rows(handout._HANDOUTS))}
    out: dict[str, int] = {}
    for r in data._read(lambda: data._rows(handout.TO_SIGNIN)):
        when = at.get(r["id"])
        if "signin" in r and when is not None and when > since:
            out[r["signin"]] = out.get(r["signin"], 0) + 1
    return out


def _next_for_signins(copy: Path, me: str, mine_signins: list, the_plan: dict, tonight: dict, running_parts, now, home):
    """`next_for` for a laptop with sign-ins: the same choice, with one taker for each sign-in."""
    from .. import decided, giveback, handout, signins
    from ..pagedata import PageData, PageDataError
    ids = {e["id"]: e for e in mine_signins}
    try:
        for e in mine_signins:
            signins.ensure(copy, e["tool"], e["label"])
    except signins.SignInError as e:
        raise handout.HandoutError(str(e)) from None
    try:
        data = PageData(copy)
    except PageDataError as e:
        raise handout.HandoutError(f"the plan could not be read ({e}), so nothing was handed out") from None
    try:
        try:
            the_plan = release(the_plan, released(data, me))
            held = handout.current(data)
            acted = acted_on(data, me)
            names = _taking_names(data, me, now)
            first = mine(the_plan, tonight, held, me, merged_parts(home or copy.parent))
            opens = open_parts(the_plan, tonight, held, names, acted)
            lapse = lapsed(held, names, acted)
            carried = giveback.carried(data)
            if first is not None:
                sid = first.get("signin")
                return {**first, "signin": ids.get(sid), "carries": carried.get(first["handout"])}
            if not opens:
                return None
            takers = _taker_entries(data, the_plan, me, mine_signins, running_parts, now, copy, held)
            by_agent = signins.agents(data)
            files = {}
            for part, agents in files_by_agents(data, the_plan).items():
                files.setdefault(part, set()).update(by_agent.get(a) or decided.laptop_of(a, me) or "" for a in agents)
            for p in the_plan["parts"]:   # a part whose needs this run merged tonight goes first to this laptop's sign-ins
                if p["needs"] and all(n in tonight.get("merged", ()) for n in p["needs"]):
                    files.setdefault(p["id"], set()).update(ids)
            files = {part: sorted(v - {""}) for part, v in files.items()}
            waiting = giveback.open_givebacks(data)
            full = full_here(data, the_plan, mine_signins, held)
            lines = signins.lines_on(copy)
            gave_under = {}
            if lines:   # switch signin_lines: a sign-in handed `starts` parts lately takes none this round
                lately = started_lately(data, now)
                full |= {e["id"] for e in mine_signins if lately.get(e["id"], 0) >= e.get("starts", signins.STARTS)}
                to_signin = {r["id"]: r["signin"] for r in data._read(lambda: data._rows(handout.TO_SIGNIN)) if "signin" in r}
                gave_under = {part: to_signin.get(g["returns"]) or by_agent.get(g["agent"]) for part, g in waiting.items()
                              if g["reason"] == "near"}   # the sign-in of the Handout it returned, else its helper's
        except PageDataError as e:
            raise handout.HandoutError(f"the plan could not be read ({e}), so nothing was handed out") from None
    finally:
        data.close()
    by_id = {p["id"]: p for p in the_plan["parts"]}
    titles = {p["id"]: p["title"] for p in the_plan["parts"]}
    given = handout.assign(opens, takers, titles, files)
    winners = sorted((k for k in ids if given.get(k, {}).get("part") and k not in full),
                     key=lambda k: (*handout.rank_key(takers[k]), k))
    if not winners:
        return None
    sid = winners[0]
    part, why = given[sid]["part"], given[sid]["why"]
    back = waiting.get(part)
    if lines and back and gave_under.get(part) == sid:   # given back at the reset line by this very sign-in
        why = BACK_AFTER_RESET.format(label=ids[sid]["label"], part=titles.get(part) or part)[:300]
    hid = handout.record(copy, part, me, why, by="", replaces=lapse.get(part), signin=sid,
                         carries=back["id"] if back else None)
    return {"part": by_id[part], "handout": hid, "why": why, "by": "", "brief": "", "took": True,
            "signin": ids[sid], "carries": back["id"] if back else None}


def anything_left(copy_dir, the_plan: dict, tonight: dict, running_parts, now, home=None) -> bool:
    """Whether the runner may still get work from the plan: True while a part is open (`open_parts`), a Handout in force
    hands this laptop a part it has not been through (`mine`), a live part is claimed by a running session with no Handout
    in force (from any laptop, this one too: it reopens when that session ends), or a program Handout in force names another
    laptop taking work that has not acted on it (it may lapse back). A part held under a Handout that another laptop acted on
    never comes back, so it is not waited for. Reads only; raises handout.HandoutError as `next_for` does."""
    from .. import client, handout
    copy = Path(copy_dir)
    me = client.copy_name(copy)
    if me is None:
        raise handout.HandoutError(f"{copy} is not a copy folder")
    got = _read_all(copy, me, the_plan, tonight, running_parts, now, False, home)
    if got["first"] is not None or got["opens"]:
        return True
    the_plan = got["plan"]
    gone = set(tonight.get("merged", ())) | set(tonight.get("skipped", ()))
    stale = set(tonight.get("stale_sessions", ()))
    if any(p.get("taken_by") and p["taken_by"]["session"] not in stale and p["id"] not in got["held"] and p["id"] not in gone
           for p in the_plan["parts"]):
        return True
    others = got["names"] - {me}
    live = {p["id"] for p in the_plan["parts"]}
    return any(h["laptop"] in others and h["by"] == "" and part in live and part not in gone
               and not was_acted(h, part, got["acted"]) for part, h in got["held"].items())
