"""Which open part of the plan goes to which laptop: the one place that decides it, so no laptop
picks a part for itself, and the Handout record that says so in the graph (docs/handout.md).

`assign` is pure: it reads nothing and writes nothing, and the same inputs give the same answer on every
laptop. `record`, `current` and `hand_out` write and read the Handout through the running gatekeeper, the way
`talkrecords` does a talk turn.

This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES` through
`talkrecords` (tests/test_fast_hooks.py). Everything else is imported inside the functions that need it."""

import re
import secrets
from pathlib import Path

KIND = "Handout"
FIELDS = ("at", "laptop", "by", "why", "brief")

# the slip lines the laptop's helper needs to record a handout
SLIP_LINES = (
    f"add {KIND} ({', '.join(FIELDS)})",
    f"link {KIND} HANDS Choice",
    f"link {KIND} REPLACES {KIND}")

WHY_MAX = 300
BY_MAX = 100
BRIEF_MAX = 2000

NO_KINDS = "This copy's kinds have no handouts yet; ./start offers the upgrade."
NO_SLIP = "This laptop's helper slip does not allow handouts yet; ./start offers a newer one."
NOT_UP = "The gatekeeper is not running, so nothing was recorded."


class HandoutError(Exception):
    """A plain reason a handout cannot be recorded or read."""


ROOMS = ("room", "near", "unknown")
_RANK = {"room": 0, "unknown": 1, "near": 2}


def _check(open_parts, laptops, names, files_by=None):
    if not isinstance(open_parts, (list, tuple)):
        raise ValueError("The open parts must be a list of part ids.")
    seen = set()
    for part in open_parts:
        if not isinstance(part, str):
            raise ValueError("Every part id must be text.")
        if part in seen:
            raise ValueError(f"The part id {part} is listed twice.")
        seen.add(part)
    if not isinstance(laptops, dict):
        raise ValueError("The laptops must be a dict of copy name to its facts.")
    for name, facts in laptops.items():
        if not isinstance(name, str):
            raise ValueError("Every copy name must be text.")
        if not isinstance(facts, dict):
            raise ValueError(f"The facts of {name} must be a dict.")
        if facts.get("room") not in ROOMS:
            raise ValueError(f"The room of {name} must be room, near or unknown.")
        left = facts.get("left")
        if left is not None:
            if isinstance(left, bool) or not isinstance(left, (int, float)) or not 0 <= left <= 100:
                raise ValueError(f"The amount left of {name} must be a number from 0 to 100.")
        holds = facts.get("holds", [])
        if not isinstance(holds, (list, tuple)) or not all(isinstance(h, str) for h in holds):
            raise ValueError(f"What {name} holds must be a list of part ids.")
    if names is not None:
        if not isinstance(names, dict) or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in names.items()):
            raise ValueError("The names must be a dict of part id to part name.")
    if files_by is not None:
        if not isinstance(files_by, dict) or not all(
                isinstance(k, str) and isinstance(v, (list, tuple)) and all(isinstance(n, str) for n in v)
                for k, v in files_by.items()):
            raise ValueError("The files-by list must be a dict of part id to a list of copy names.")


def rank_key(entry: dict) -> tuple:
    """How a laptop's reading ranks (room first, then not known, then near; a known larger `left` first): the one key
    `assign` and Talk's buttons both order by."""
    left = entry.get("left")
    return (_RANK[entry["room"]], left is None, -(left or 0))


def assign(open_parts, laptops, names=None, files_by=None):
    """Give each laptop that may take work at most one new part. Returns
    {copy name: {"part": id or None, "why": one plain line}} for every laptop given.

    `files_by` is {part id: [copy names whose helpers already changed that part's files]}: a part it
    names a taking laptop for goes to that laptop first (the first in rank order when several, and a laptop
    takes one part only); the remaining parts then go in the plan's order."""
    _check(open_parts, laptops, names, files_by)
    names = names or {}
    files_by = files_by or {}
    held = set()
    for facts in laptops.values():
        held.update(facts.get("holds", []))
    free = [p for p in open_parts if p not in held]

    def key(name):
        return (*rank_key(laptops[name]), name)

    takers = sorted((n for n in laptops if laptops[n]["room"] != "near"), key=key)
    out = {}
    for name in sorted(laptops):
        if laptops[name]["room"] == "near":
            out[name] = {"part": None,
                         "why": "This laptop is near its limit, so it takes nothing new."}
    given = {}
    for part in free:
        near = [n for n in takers if n not in given and n in files_by.get(part, ())]
        if near:
            given[near[0]] = part
            who = names.get(part) or part
            out[near[0]] = {"part": part,
                            "why": f"{who} is open, and this laptop's helpers already changed its files."}
    rest = iter([p for p in free if p not in given.values()])
    for name in takers:
        if name in given:
            continue
        part = next(rest, None)
        if part is not None:
            who = names.get(part) or part
            tail = ("this laptop has room." if laptops[name]["room"] == "room" else
                    "this laptop's room is not known, so it still takes work.")
            out[name] = {"part": part, "why": f"{who} is the next open part in the plan, and {tail}"}
        elif not free:
            out[name] = {"part": None, "why": "No part of the plan is open."}
        else:
            out[name] = {"part": None,
                         "why": "Every open part is taken by a laptop ahead of this one."}
    return {name: out[name] for name in sorted(out)}


# ---- the record ---------------------------------------------------------------------------------

def handout_id(copy_name: str) -> str:
    """A new handout's id: `handout-<copy>-<16 random hex>`."""
    from . import actions
    return f"{actions.id_prefix(KIND, copy_name)}{secrets.token_hex(8)}"


def _kinds_allow(kinds) -> bool:
    return (KIND in kinds.fields and set(FIELDS) <= set(kinds.fields[KIND])
            and (KIND, "Choice") in kinds.links.get("HANDS", ())
            and (KIND, KIND) in kinds.links.get("REPLACES", ()))


def may_record(copy_dir) -> tuple[bool, str]:
    """Whether this copy's kinds and the laptop's helper slip allow recording a handout: (True, "") or
    (False, the plain reason)."""
    from . import research, talkrecords
    from .copy import Copy, load_slipbook
    copy = Path(copy_dir)
    kinds = research._kinds_in_force(copy)
    if not _kinds_allow(kinds):
        return False, NO_KINDS
    helper = talkrecords._helper_name(copy)
    if helper is None:
        return False, NOT_UP
    try:
        book, _ = load_slipbook(Copy.open(copy))
    except Exception:
        return False, NO_SLIP
    slip = book.current(helper)
    if slip is None:
        return False, NO_SLIP
    from . import slips
    held = {g.line() for g in slip.grants}
    try:
        if all(slips.parse_grant(line, kinds).line() in held for line in SLIP_LINES):
            return True, ""
    except ValueError:
        pass
    return False, NO_SLIP


def _text(value, what: str, limit: int, required: bool) -> str:
    from . import talkrecords
    try:
        return talkrecords._text(value, what, limit, required)
    except talkrecords.TalkRecordError as e:
        raise HandoutError(str(e).replace("the turn was not recorded", "the handout was not recorded")) from None


def clean_brief(value) -> str:
    """The brief cleaned: trimmed, line ends made plain, no control character but a newline. Raises
    HandoutError, one plain line, for text with a bad character or one longer than `BRIEF_MAX` (never cut)."""
    if not isinstance(value, str):
        raise HandoutError("the brief is not text, so the handout was not recorded")
    cleaned = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if re.search(r"[\x00-\x09\x0b-\x1f\x7f]", cleaned):
        raise HandoutError("the brief holds a character that cannot be kept, so the handout was not recorded")
    if len(cleaned) > BRIEF_MAX:
        raise HandoutError(f"the brief is {len(cleaned)} characters, longer than the {BRIEF_MAX} allowed, "
                           "so the handout was not recorded")
    return cleaned


def _plan(data) -> set[str]:
    """The ids of the parts in the plan now (live under a current version)."""
    from . import sorting
    return {c["id"] for c in data._read(lambda: sorting.live_choices(data._rows))}


_HANDOUTS = ("MATCH (h:Handout)-[:HANDS]->(c:Choice) RETURN h.id AS id, h.at AS at, h.laptop AS laptop, "
             "h.by AS by, h.why AS why, h.brief AS brief, c.id AS part ORDER BY h.id")
_REPLACED = "MATCH (r:Handout)-[:REPLACES]->(h:Handout) RETURN h.id AS id"


def _s(value) -> str:
    return value if isinstance(value, str) else ""


def current(data) -> dict:
    """{part id: {"handout", "laptop", "by", "why", "at", "brief"}} for every part that has a Handout: the one in
    force. A Handout another one REPLACES is not in force; of the rest for one part (two laptops wrote before
    their graphs were in step) a person's (`by` not empty) wins over the program's, then the earliest `at`,
    then the smaller laptop name. Read through `data`'s own read-only connection; a copy whose kinds have no
    Handout gives {}."""
    from . import research
    if not _kinds_allow(research._kinds_in_force(Path(data.root))):
        return {}
    rows = data._read(lambda: data._rows(_HANDOUTS))
    replaced = {r["id"] for r in data._read(lambda: data._rows(_REPLACED))}
    return in_force(rows, replaced)


def in_force(rows: list, replaced: set) -> dict:
    """`current`'s rule on rows read already (`_HANDOUTS`' columns) and the ids that another Handout REPLACES: the
    same answer wherever the rows were read."""
    best: dict[str, tuple] = {}
    for r in rows:
        if r["id"] in replaced or not isinstance(r.get("part"), str):
            continue
        entry = {"handout": r["id"], "laptop": _s(r.get("laptop")), "by": _s(r.get("by")),
                 "why": _s(r.get("why")), "at": _s(r.get("at")), "brief": _s(r.get("brief"))}
        rank = (entry["by"] == "", entry["at"], entry["laptop"], entry["handout"])
        if r["part"] not in best or rank < best[r["part"]][0]:
            best[r["part"]] = (rank, entry)
    return {part: best[part][1] for part in sorted(best)}


def record(copy_dir, part, laptop, why, by="", replaces=None, brief="") -> str:
    """Record a Handout through the running gatekeeper as the laptop's helper: the item, `HANDS` to the part
    and, when `replaces` names an earlier Handout of the same part, `REPLACES` to it. `laptop` is a copy name
    the plan knows, or "" for "taken back from every laptop"; `by` is "" when the program chose it, else the
    person who asked; `brief` is the helper's brief (at most `BRIEF_MAX` characters, "" for none). Returns the Handout's id; raises HandoutError with one plain line when nothing was
    recorded."""
    from . import actions, client, hooks, research, talkrecords
    from .pagedata import PageData, PageDataError
    copy = Path(copy_dir)
    if not isinstance(part, str) or not isinstance(laptop, str):
        raise HandoutError("the part and the laptop must be text, so nothing was recorded")
    why = _text(why, "reason", WHY_MAX, True)
    by = _text(by, "name of who asked", BY_MAX, False)
    brief = clean_brief(brief)
    name = client.copy_name(copy)
    if name is None:
        raise HandoutError(f"{copy} is not a copy folder")
    if not _kinds_allow(research._kinds_in_force(copy)):
        raise HandoutError(NO_KINDS)
    ctx = talkrecords._Gate(copy)
    try:
        answer = ctx.gate.call({"op": "ping"})
    except hooks.Abandon:
        raise HandoutError("the gatekeeper was asked but did not answer in time; nothing was recorded") from None
    if ctx.gate.down or answer is None or not answer.get("ok"):
        raise HandoutError(NOT_UP)
    ok, reason = may_record(copy)
    if not ok:
        raise HandoutError(reason)
    try:
        data = PageData(copy)
    except PageDataError as e:
        raise HandoutError(f"the plan could not be read ({e}), so nothing was recorded") from None
    try:
        try:
            parts = _plan(data)
            known = data.copies()
            every = {r["id"]: r["part"] for r in data._read(lambda: data._rows(_HANDOUTS))}
        except PageDataError as e:
            raise HandoutError(f"the plan could not be read ({e}), so nothing was recorded") from None
    finally:
        data.close()
    if part not in parts:
        raise HandoutError(f"The part {part} is not a part in the plan now, so nothing was recorded.")
    names = {known.get("copy"), *(o.get("copy") for o in known.get("others", []))}
    if laptop and laptop not in names:
        raise HandoutError(f"{laptop} is not a copy name the plan knows, so nothing was recorded.")
    if replaces is not None and (not isinstance(replaces, str) or every.get(replaces) != part):
        raise HandoutError(f"{replaces} is not a handout of the part {part}, so nothing was recorded.")
    hid = handout_id(name)
    steps = [("handout", {"action": "add_item", "kind": KIND, "item_id": hid,
                          "fields": {"laptop": laptop, "by": by, "why": why, "brief": brief}}),
             research._link_step("HANDS", hid, part),
             *([research._link_step("REPLACES", hid, replaces)] if replaces else [])]
    try:
        research._run(ctx, steps, True, "handout")
    except research.ResearchError as e:
        raise HandoutError(str(e)) from None
    return hid


def hand_out(copy_dir, open_parts, laptops, names=None, files_by=None):
    """Hand this laptop (the copy's own name) its part, if it gets one: leave out of `open_parts` every part
    that has a Handout in force (handed to a laptop, or taken back by a person), run `assign`, and when this
    laptop gets a part record a Handout for this laptop only (`by` "", the why from `assign`).
    Returns {"part", "handout", "why"}, or None. Never records a Handout for another laptop."""
    from . import client
    from .pagedata import PageData, PageDataError
    me = client.copy_name(copy_dir)
    if me is None:
        raise HandoutError(f"{copy_dir} is not a copy folder")
    try:
        data = PageData(Path(copy_dir))
    except PageDataError as e:
        raise HandoutError(f"the plan could not be read ({e}), so nothing was handed out") from None
    try:
        try:
            held = current(data)
        except PageDataError as e:
            raise HandoutError(f"the plan could not be read ({e}), so nothing was handed out") from None
    finally:
        data.close()
    left = [p for p in open_parts if p not in held]
    got = assign(left, laptops, names, files_by).get(me)
    if not got or got["part"] is None:
        return None
    hid = record(copy_dir, got["part"], me, got["why"], by="")
    return {"part": got["part"], "handout": hid, "why": got["why"]}
