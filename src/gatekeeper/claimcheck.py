"""The claim check: no part taken twice (docs/holders.md, switch `no_double_take`).

`hooks.claim_in` calls `check` before it records a task on a part. It reads who holds the part now (`holders`), gives
back every holder of this laptop that has gone (`holdernote`), and turns the claim away when another live helper still
holds the part: the helper hears who holds it and since when, and the next part ready for it. The task is not recorded
as work; the turn-away is one `Decided` line by the turned-away helper, when the copy can record one.

A person's hand-out still decides: a part a person handed to a laptop (a Handout in force with `by` not empty) may be
taken by a helper of that laptop whoever holds it elsewhere, and a helper of any other laptop is turned away from it.

What it cannot stop: two copies that have not swapped records (each sees only its own claim), a helper that has no
hooks (a listed helper's Work is written by a person's statement, never by a claim), and two claims at the same
moment on one laptop (both read before either is written). The part then shows as held by two, with `holders.why_two`.
"""

from datetime import datetime, timezone
from pathlib import Path

FRESH_HELPER_SWITCH = "fresh_helper"  # the switch for a tired helper hearing no hand-off (`freshhelper`)


def _handout_for(conn, part: str) -> dict | None:
    from . import handout, sorting
    try:
        rows = sorting.run(conn, handout._HANDOUTS)
        replaced = {r["id"] for r in sorting.run(conn, handout._REPLACED)}
    except Exception:
        return None
    return handout.in_force(rows, replaced).get(part)


def _title(conn, part: str) -> str:
    from . import sorting
    try:
        rows = sorting.run(conn, "MATCH (c:Choice {id: $c}) RETURN c.title AS title", {"c": part})
    except Exception:
        return ""
    return (rows[0].get("title") or "") if rows else ""


def _tired(copy: Path, agent_id: str | None, carried: dict | None = None) -> bool:
    """Whether the switch `fresh_helper` is on here and this helper is tired (`freshhelper.tired`). `carried` is the
    parts-per-Agent count the claim's own read gave (`facts`); only without it (an `up` that does not send it) is a read-only
    connection opened."""
    if not agent_id:
        return False
    try:
        from . import freshhelper, switches
        if not switches.is_on(FRESH_HELPER_SWITCH, copy):
            return False
        if carried is not None:
            return bool(freshhelper.tired(None, copy, agent_id, count=carried.get(agent_id, 0)))
        from .pagedata import ReadOnlyConnection
        conn = ReadOnlyConnection(copy / "graph")
        try:
            return bool(freshhelper.tired(conn, copy, agent_id))
        finally:
            conn.close()
    except Exception:
        return False


def next_part(copy: Path, me: str, refused: str, agent_id: str | None = None, tired: bool | None = None) -> dict | None:
    """The next part ready for this laptop, as runner-next picks it (`overnight.takenext`): one handed to this laptop
    first, else the first open part in the plan's order. Reads only (no Handout is written); None for none, and for a
    tired helper (switch `fresh_helper`): a fresh helper takes the next part, so none is named. `tired` is the
    caller's answer when it has it."""
    if _tired(copy, agent_id) if tired is None else tired:
        return None
    try:
        from .overnight import plan, takenext
        the_plan = plan.read_plan(copy)
        got = takenext._read_all(copy, me, the_plan, {}, [], datetime.now(timezone.utc), False)
    except Exception:
        return None
    first = got.get("first")
    if first and first["part"]["id"] != refused:
        return first["part"]
    by_id = {p["id"]: p for p in the_plan["parts"]}
    for pid in got.get("opens") or []:
        if pid != refused and pid in by_id:
            return by_id[pid]
    return None


def facts(conn, part: str, copy: Path | None = None) -> dict:
    """What the claim check reads about one part: its holders (`holders.holders`), the person's or program's Handout in
    force for it and its title; with the switch `fresh_helper` on (read from the environment, or from `copy`'s switches
    file) also `carried`, the parts each Agent carries (`freshhelper.carried_all`), so a turned-away claim asks no second
    server whether its helper is tired. `up` answers the same through its `holders` op, on its own connection."""
    from . import freshhelper, holders, switches
    out = {"held": holders.holders(holders.read_rows(conn)).get(part, []), "handout": _handout_for(conn, part),
           "title": _title(conn, part)}
    if switches.is_on(FRESH_HELPER_SWITCH, copy):
        out["carried"] = freshhelper.carried_all(conn)
    return out


def _read(copy: Path, part: str, gate) -> dict:
    """`facts` from the running `up` (no second Relate server to start, which costs most of a claim's time); from
    Relate's read-only server only when `up` is down or too old to know the op."""
    if not gate.down:
        answer = gate.call({"op": "holders", "part": part})
        if answer and answer.get("ok") and isinstance(answer.get("held"), list):
            return {"held": answer["held"], "handout": answer.get("handout"), "title": answer.get("title") or "",
                    "carried": answer["carried"] if isinstance(answer.get("carried"), dict) else None}
    from .pagedata import ReadOnlyConnection
    conn = ReadOnlyConnection(copy / "graph")
    try:
        return facts(conn, part, copy)
    finally:
        conn.close()


def check(copy: Path, me: str, agent_id: str, part: str, gate, own_works=()) -> dict | None:
    """None when the claim may go on; else {"holder": the holder dict or None, "handout": the person's Handout or None,
    "title", "tired": the helper is tired (switch `fresh_helper`), "next": the next part or None}. Gives back the gone holders of this laptop on the way (best effort)."""
    from . import holdernote, holders
    read = _read(copy, part, gate)
    held, handed, title = read["held"], read["handout"], read["title"]
    overnight = None
    live, back = [], []
    for h in held:
        if h["agent"] == agent_id or h["work"] in own_works:
            continue  # this helper itself, or an inner helper of its session
        if h["laptop"] == me and not h["ended"] and h.get("session") and overnight is None:
            overnight = holders.overnight_gone(copy)
        gone = holders.gone_reason(copy, me, h, overnight)
        if gone == "process" and not gate.down:
            back.append(h)
        elif gone is None:
            live.append(h)
    if back:  # rare: the note's facts need a read of their own
        from .pagedata import ReadOnlyConnection
        conn = ReadOnlyConnection(copy / "graph")
        try:
            for h in back:
                holdernote.give_back(copy, me, h, part, "process", gate, conn)
        finally:
            conn.close()
    person_hand = handed if handed and handed.get("by") and handed.get("laptop") else None
    if person_hand is not None:
        if person_hand["laptop"] != me:
            tired = _tired(copy, agent_id, read.get("carried"))
            return {"holder": live[0] if live else None, "handout": person_hand, "title": title, "tired": tired,
                    "next": next_part(copy, me, part, agent_id, tired)}
        live = [h for h in live if h["laptop"] == me]  # handed here by a person: holders elsewhere do not count
    if not live:
        return None
    tired = _tired(copy, agent_id, read.get("carried"))
    return {"holder": live[0], "handout": None, "title": title, "tired": tired,
            "next": next_part(copy, me, part, agent_id, tired)}


def statement(found: dict, part_title: str, copy_dir, session: str | None) -> str:
    """What the turned-away helper hears: who holds the part and since when (or which laptop a person handed it to),
    that nothing was recorded, and the next part ready with the command that takes it."""
    from .hooks import claim_command, local_time, person_name, plain, quoted
    title = quoted(part_title or "this part", 120)
    h, given = found.get("holder"), found.get("handout")
    if given is not None:
        first = (f"{person_name(given['by'])} handed {title} to laptop {plain(given['laptop'], 40)}, "  # stand-in words (picks page)
                 "so your task was not recorded.")
    else:
        since = local_time(h.get("since")) or "earlier"
        where = f" on laptop {plain(h['laptop'], 40)}" if h.get("laptop") else ""
        first = (f"{title} is already taken: {plain(h.get('name'), 80)}{where} has held it since {since}, "  # stand-in words (picks page)
                 "so your task was not recorded.")
    nxt = found.get("next")
    if nxt:
        cmd = claim_command(copy_dir, session).replace("PART_ID", nxt["id"])
        second = (f"The next part ready is {quoted(nxt.get('title') or nxt['id'], 120)} ({nxt['id']}). "  # stand-in words (picks page)
                  f"To take it, run: {cmd}")
    elif found.get("tired"):   # switch `fresh_helper`: the next part goes to a fresh helper, not to this one
        from . import freshhelper
        second = freshhelper.TURNED_AWAY
    else:
        second = "No other part is ready now; ask your person before you take one."  # stand-in words (picks page)
    return f"{first} {second}"


def record_turn_away(gate, copy: Path, name: str, agent_id: str, found: dict, part: str, part_title: str) -> bool:
    """The one line in the plan's record: a `Decided` by the turned-away helper (type `choice`) saying it left the part
    to its holder. Only when the copy's kinds and this laptop's slip allow choices; never noted while `up` is down."""
    from . import decided
    from .hooks import decide_allowed, decided_item_id, local_time, plain, settled
    if gate.down or not decide_allowed(copy):
        return False
    h, given = found.get("holder"), found.get("handout")
    who = (f"laptop {given['laptop']}" if given is not None else plain((h or {}).get("name"), 60))
    chose = f"Left {plain(part_title or part, 70)} to {who}"[:decided.DECIDED_MAX]  # stand-in words (picks page)
    if given is not None:
        why = f"a person handed it to {given['laptop']}; the claim was turned away"  # stand-in words (picks page)
    else:
        why = f"held since {local_time(h.get('since')) or 'earlier'}; the claim was turned away"  # stand-in words (picks page)
    why = why[:decided.DECIDED_MAX]
    try:
        chose, why, _ = decided.clean_texts(chose, why, "")
    except decided.DecidedError:
        return False
    did = decided_item_id(name, agent_id, decided.CHOICE, chose, f"{why}|{part}|{(h or {}).get('work', '')}", "")
    made = gate.submit({"action": "add_item", "kind": "Decided", "item_id": did,
                        "fields": {"chose": chose, "why": why, "over": "", "type": decided.CHOICE}}, note=False)
    if not (made and (settled(made) or "taken" in str(made.get("reason")))):
        return False
    linked = gate.submit({"action": "add_link", "link": "DECIDED", "from_id": agent_id, "to_id": did}, note=False)
    return settled(linked)
