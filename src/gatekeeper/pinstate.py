"""The pins as the page reads them (docs/pins.md, `GET /api/pins`): the pictures, the pins on them with who each went to
and whether each has heard it, the replies, the state, and the one offer a pin may make ("done?"). Read only, through the
page server's `PageData` (`data._read`, `data._rows`), a handful of Relate queries for one poll.

`state` is the newest PinState (by `at`, then the record's place in the change log when two tie on the second, then id; `open` when none), read as `heard` when it is `open`, the pin was sent to
at least one helper and every helper it was sent to has a Heard OF it.

`offer_done` (the rule): true when `state` is `open` or `heard` and some helper the pin was SENT_TO has a Heard OF the pin
and, strictly after that Heard's `at`, a Work that helper TOOK (`Agent TOOK Work`) that SERVES one of the pin's parts and
CHANGED at least one File. The graph keeps no time for a file, so the Work's own `at` (when it was taken) stands for it.
A pin with no parts never offers."""

from pathlib import Path

from . import pins, sorting, switches

_PICTURES = ("MATCH (p:Picture) OPTIONAL MATCH (p)-[:OF]->(s:DemoStep) RETURN p.id AS id, p.at AS at, p.by AS by, "
             "p.hash AS hash, p.ext AS ext, p.width AS width, p.height AS height, p.source AS source, "
             "p.seconds AS seconds, p.address AS address, s.id AS step, s.title AS step_title ORDER BY p.id")
_PICTURE_PARTS = "MATCH (p:Picture)-[:ABOUT]->(c:Choice) RETURN p.id AS owner, c.id AS part, c.title AS title ORDER BY c.id"
_STEP_PARTS = "MATCH (s:DemoStep)-[:SHOWS]->(c:Choice) RETURN s.id AS owner, c.id AS part, c.title AS title ORDER BY c.id"
_PINS = ("MATCH (n:Pin)-[:PINNED_ON]->(p:Picture) RETURN n.id AS id, p.id AS picture, n.at AS at, n.by AS by, n.n AS n, "
         "n.x AS x, n.y AS y, n.w AS w, n.h AS h, n.words AS words, n.drawn AS drawn ORDER BY n.id")
_PIN_PARTS = "MATCH (n:Pin)-[:ABOUT]->(c:Choice) RETURN n.id AS owner, c.id AS part, c.title AS title ORDER BY c.id"
_SENT = "MATCH (n:Pin)-[:SENT_TO]->(a:Agent) RETURN n.id AS pin, a.id AS agent, a.name AS name ORDER BY a.id"
_HEARD = ("MATCH (a:Agent)-[:HEARD]->(h:Heard)-[:OF]->(n:Pin) RETURN n.id AS pin, a.id AS agent, h.at AS at "
          "ORDER BY h.at, h.id")
_REPLIES = ("MATCH (r:PinReply)-[:OF]->(n:Pin) OPTIONAL MATCH (a:Agent)-[:REPLIED]->(r) RETURN r.id AS id, n.id AS pin, "
            "r.at AS at, r.by AS by, r.words AS words, a.id AS agent ORDER BY r.at, r.id")
_STATES = "MATCH (s:PinState)-[:OF]->(n:Pin) RETURN s.id AS id, n.id AS pin, s.at AS at, s.state AS state ORDER BY s.at, s.id"
# a helper's work that changed a file, with the parts it serves: the pin's "done?" offer reads this
_CHANGING = ("MATCH (a:Agent)-[:TOOK]->(w:Work)-[:CHANGED]->(:File) MATCH (w)-[:SERVES]->(c:Choice) "
             "RETURN DISTINCT a.id AS agent, w.id AS work, w.at AS at, c.id AS part ORDER BY w.id, c.id")
_AGENTS = f"MATCH (a:Agent) WHERE {sorting.NOT_CREW} RETURN a.id AS id, a.name AS name ORDER BY a.name, a.id"
_ORDER = {"open": 0, "heard": 0, "done": 1, "wont": 2}


def _s(value) -> str:
    return value if isinstance(value, str) else ""


def _num(value, whole: bool = False):
    """A stored text number as a number (`n`, pixels as ints, fractions as floats); "" or anything else stays what a person
    reads, `""`."""
    try:
        return int(value) if whole else float(value)
    except (TypeError, ValueError):
        return ""


def _parts(rows) -> dict:
    out: dict[str, list] = {}
    for r in rows:
        entry = {"id": _s(r["part"]), "title": _s(r.get("title"))}
        if entry not in out.setdefault(r["owner"], []):
            out[r["owner"]].append(entry)
    return out


def _tied_seqs(data, states) -> dict:
    """{id: its record's `seq` in the change log} for states (and replies) of one pin written in the same second (`at` is whole
    seconds). The log is read only then. A copy numbers its own records in the order it wrote them, so two states from one
    copy tie-break by what was written last; states from different copies that tie fall back to the id."""
    seen: dict[tuple, list] = {}
    for s in states:
        seen.setdefault((s["pin"], _s(s.get("at"))), []).append(s["id"])
    tied = {i for ids in seen.values() if len(ids) > 1 for i in ids}
    if not tied:
        return {}
    out = {}
    for e in data._log_entries()[0]:
        rec = e.get("record") or {}
        act = rec.get("action") or {}
        if act.get("action") == "add_item" and act.get("item_id") in tied and isinstance(rec.get("seq"), int):
            out[act["item_id"]] = rec["seq"]
    return out


def _file_exists(copy: Path, hash_: str, ext: str) -> bool:
    return bool(pins.HASH.fullmatch(hash_) and ext in pins.PICTURE_EXTS and (copy / "pictures" / f"{hash_}.{ext}").is_file())


def _empty(person, can: bool, why: str) -> dict:
    return {"switched_on": True, "can_record": can, "why": why, "pictures": [], "pins": [], "counts": {}, "parts": [],
            "helpers": [], "people": [person] if person else []}


def read(copy_dir, data, person: str | None) -> dict:
    """`GET /api/pins`: the pictures, pins, counts, parts, helpers and people the Pins screen draws (docs/pins.md; each
    picture also has `here`, whether its file is in `<copy>/pictures/`, and each pin `drawn_here`, whether its drawn copy
    is). `data` is the page server's `PageData`. A copy whose kinds have no pins yet answers with nothing in it."""
    from . import research
    copy = Path(copy_dir)
    can, why = pins.may_record(copy)
    if not pins._kinds_allow(research._kinds_in_force(copy)):
        return _empty(person, can, why)

    def ask():
        run = data._rows
        return {"pictures": run(_PICTURES), "picture_parts": run(_PICTURE_PARTS), "step_parts": run(_STEP_PARTS),
                "pins": run(_PINS), "pin_parts": run(_PIN_PARTS), "sent": run(_SENT), "replies": run(_REPLIES),
                "states": run(_STATES), "changing": run(_CHANGING), "agents": run(_AGENTS),
                "live": sorting.live_choices(run),
                "heard": run(_HEARD)}   # last: a hearing seen here has its pin in the reads before it
    r = data._read(ask)
    live = {}
    for c in r["live"]:
        live.setdefault(c["id"], _s(c.get("title")))
    picture_parts, step_parts, pin_parts = _parts(r["picture_parts"]), _parts(r["step_parts"]), _parts(r["pin_parts"])

    pictures = []
    for p in r["pictures"]:
        parts = step_parts.get(p["step"], []) if p.get("step") else picture_parts.get(p["id"], [])
        h, ext = _s(p.get("hash")), _s(p.get("ext"))
        pictures.append({"id": p["id"], "hash": h, "ext": ext, "url": f"/api/pictures/{h}.{ext}", "width": _num(p.get("width"), True),
                         "height": _num(p.get("height"), True), "source": _s(p.get("source")), "step": _s(p.get("step")),
                         "step_title": _s(p.get("step_title")), "seconds": _num(p.get("seconds"), True), "address": _s(p.get("address")),
                         "parts": parts, "at": _s(p.get("at")), "by": _s(p.get("by")), "here": _file_exists(copy, h, ext)})
    pictures.sort(key=lambda p: (p["at"], p["id"]), reverse=True)

    names = {a["id"]: _s(a.get("name")) or a["id"] for a in r["agents"]}
    heard: dict[tuple, str] = {}
    for h in r["heard"]:
        heard.setdefault((h["pin"], h["agent"]), _s(h.get("at")))
    sent: dict[str, list] = {}
    for s in r["sent"]:
        sent.setdefault(s["pin"], [])
        if s["agent"] not in sent[s["pin"]]:
            sent[s["pin"]].append(s["agent"])
    seqs = _tied_seqs(data, [*r["states"], *r["replies"]])
    replies: dict[str, list] = {}
    for x in sorted(r["replies"], key=lambda x: (_s(x.get("at")), seqs.get(x["id"], 0), x["id"])):
        replies.setdefault(x["pin"], []).append({"id": x["id"], "at": _s(x.get("at")), "by": _s(x.get("by")),
                                                 "agent": _s(x.get("agent")), "words": _s(x.get("words"))})
    newest: dict[str, tuple] = {}
    for s in r["states"]:
        key = (_s(s.get("at")), seqs.get(s["id"], 0), s["id"])
        if s["pin"] not in newest or key > newest[s["pin"]][0]:
            newest[s["pin"]] = (key, _s(s.get("state")))
    changing: dict[str, list] = {}
    for c in r["changing"]:
        changing.setdefault(c["agent"], []).append((_s(c.get("at")), c["part"]))

    out = []
    for n in r["pins"]:
        pid = n["id"]
        parts = pin_parts.get(pid, [])
        part_ids = {p["id"] for p in parts}
        agents = sent.get(pid, [])
        state = newest[pid][1] if pid in newest else "open"
        if state not in pins.STATES:
            state = "open"
        if state == "open" and agents and all((pid, a) in heard for a in agents):
            state = "heard"
        offer = state in ("open", "heard") and any(
            (pid, a) in heard and any(at > heard[(pid, a)] and part in part_ids for at, part in changing.get(a, []))
            for a in agents)
        drawn = _s(n.get("drawn"))
        out.append({"id": pid, "picture": n["picture"], "n": _num(n.get("n"), True), "x": _num(n.get("x")), "y": _num(n.get("y")),
                    "w": _num(n.get("w")), "h": _num(n.get("h")), "words": _s(n.get("words")),
                    "drawn_url": f"/api/pictures/{drawn}.png" if drawn else "", "drawn_here": bool(drawn) and _file_exists(copy, drawn, "png"),
                    "at": _s(n.get("at")), "by": _s(n.get("by")), "parts": parts,
                    "to": [{"agent": a, "name": names.get(a, a), "heard": (pid, a) in heard, "heard_at": heard.get((pid, a))}
                           for a in agents],
                    "state": state, "offer_done": offer, "replies": replies.get(pid, [])})
    out.sort(key=lambda p: (p["at"], p["id"]), reverse=True)
    out.sort(key=lambda p: _ORDER[p["state"]])

    counts: dict[str, int] = {}
    for p in out:
        if p["state"] in ("open", "heard"):
            for part in p["parts"]:
                counts[part["id"]] = counts.get(part["id"], 0) + 1
    people = {_s(x["by"]) for x in [*pictures, *out, *(y for p in out for y in p["replies"])] if x["by"]}
    if person:
        people.add(person)
    return {"switched_on": switches.is_on("pins", copy), "can_record": can, "why": why, "pictures": pictures, "pins": out,
            "counts": counts, "parts": [{"id": i, "title": t} for i, t in sorted(live.items())],
            "helpers": [{"id": i, "name": n} for i, n in names.items()], "people": sorted(people)}
