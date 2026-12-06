"""Which open part of the plan goes to which laptop: the one place that decides it, so no laptop
picks a part for itself. Pure: it reads nothing and writes nothing, and the same inputs give the
same answer on every laptop. It imports nothing of the gatekeeper (`docs/handout.md`)."""

ROOMS = ("room", "near", "unknown")
_RANK = {"room": 0, "unknown": 1}


def _check(open_parts, laptops, names):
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


def assign(open_parts, laptops, names=None):
    """Give each laptop that may take work at most one new part. Returns
    {copy name: {"part": id or None, "why": one plain line}} for every laptop given."""
    _check(open_parts, laptops, names)
    names = names or {}
    held = set()
    for facts in laptops.values():
        held.update(facts.get("holds", []))
    free = [p for p in open_parts if p not in held]

    def key(name):
        facts = laptops[name]
        left = facts.get("left")
        return (_RANK[facts["room"]], left is None, -(left or 0), name)

    takers = sorted((n for n in laptops if laptops[n]["room"] != "near"), key=key)
    out = {}
    for name in sorted(laptops):
        if laptops[name]["room"] == "near":
            out[name] = {"part": None,
                         "why": "This laptop is near its limit, so it takes nothing new."}
    for i, name in enumerate(takers):
        if i < len(free):
            part = free[i]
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
