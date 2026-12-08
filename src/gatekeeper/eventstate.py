"""The home screen's questions, read from the graph (docs/event-check.md): how many hours are left,
which scoring lines have something answering them, which required items a demo step shows.

Read-only, as `demostate.py` is, and through the same `Reader`: any Relate connection (an embedded
read-only one, or the page server's `ReadOnlyConnection`), the same plain-dict answers for the
command and the page, and each read keeps its Cypher text. The two walks are one Cypher query each,
and each starts with `MATCH` (the read-only server takes nothing else).

A part counts as answering a line only when it is live under a current version of the idea, as the
sorting means it (`sorting.LIVE_STEP`): a `PART_OF` path from the part up to the version that no
choice on it is dropped from by that version. Never through `NEEDS`.
"""

import json
from pathlib import Path

from . import demo, demostate, event
from .demostate import DemoStateError, Reader
from .hooks import person_name

NOTHING_ANSWERS = "nothing answers it"
NOTHING_SHOWS = "nothing in the record shows it yet"

# the Versions of the idea that no Version replaces, each with the choices it drops: the first half of
# the live-part walks
_CURRENT_VERSIONS = (
    "(v:Version)-[:OF]->(:Idea {id: $i}) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(v) }")
# a choice is live under v when a PART_OF path reaches v and v drops no choice on it
_LIVE_PATH = "ALL(n IN nodes(p) WHERE n = v OR NOT EXISTS { MATCH (v)-[:DROPS]->(n) })"

EVENT_FACTS = (
    "MATCH (e:Event {id: $e}) OPTIONAL MATCH (e)-[:RECORDED_BY]->(p:Person) "
    "RETURN e.id AS id, e.name AS name, e.at AS at, e.deadline AS deadline, "
    "e.deadline_words AS deadline_words, e.sources AS sources, e.line_order AS line_order, "
    "e.item_order AS item_order, p.name AS signer")

EVENT_LINES = (
    "MATCH (l:ScoringLine)-[:LISTED_IN]->(:Event {id: $e}) "
    "RETURN l.id AS id, l.name AS name, l.points AS points, l.words AS words, l.source AS source "
    "ORDER BY id")

EVENT_ITEMS = (
    "MATCH (r:RequiredItem)-[:LISTED_IN]->(:Event {id: $e}) "
    "RETURN r.id AS id, r.words AS words, r.source AS source ORDER BY id")

ANSWERS_FACTS = (
    "MATCH (a:Answers {id: $a}) OPTIONAL MATCH (a)-[:RECORDED_BY]->(p:Person) "
    "OPTIONAL MATCH (a)-[:ANSWERS_EVENT]->(e:Event) "
    "RETURN a.id AS id, a.at AS at, p.name AS signer, e.id AS event")

# the walk for the scoring lines: every mark of the current answers list whose thing is a part, with
# the current versions of the idea it is live under (none: it is not live, so it does not count)
LINE_WALK = (
    "MATCH (a:Answers {id: $a})<-[:MARK_IN]-(m:Mark)-[:MARK_THING]->(c:Choice), "
    "(m)-[:MARK_TARGET]->(l:ScoringLine) "
    f"OPTIONAL MATCH p = (c)-[:PART_OF*1..]->(v:Version)-[:OF]->(:Idea {{id: $i}}) "
    "WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(v) } AND " + _LIVE_PATH + " "
    "RETURN l.id AS line, c.id AS part, c.title AS title, collect(DISTINCT v.id) AS live_under "
    "ORDER BY line, part")

# the walk for the required items: every mark of the current answers list whose thing is a demo step,
# and whether that step is a step of the idea's current demo
ITEM_WALK = (
    "MATCH (a:Answers {id: $a})<-[:MARK_IN]-(m:Mark)-[:MARK_THING]->(s:DemoStep), "
    "(m)-[:MARK_TARGET]->(r:RequiredItem) "
    "RETURN r.id AS item, s.id AS step, s.title AS title, "
    "EXISTS { MATCH (s)-[:STEP_OF]->(:Demo {id: $d}) } AS current ORDER BY item, step")

# every part live under a current version of the idea, for a marks editor
LIVE_PARTS = (
    f"MATCH {_CURRENT_VERSIONS} OPTIONAL MATCH (v)-[:DROPS]->(d:Choice) "
    "WITH v, collect(d.id) AS dropped "
    "MATCH p = (c:Choice)-[:PART_OF*1..]->(v) "
    "WHERE ALL(n IN nodes(p) WHERE n.id = v.id OR NOT n.id IN dropped) "
    "RETURN c.id AS id, c.title AS title, collect(DISTINCT v.id) AS live_under ORDER BY id")

# who cut a part that is not live: the part or the part it is nested under that a version of the idea
# drops, nearest first
CUT_OF = (
    "MATCH q = (c:Choice)-[:PART_OF*0..]->(d:Choice) WHERE c.id IN $ids "
    "MATCH (v:Version)-[:DROPS]->(d), (v)-[:OF]->(:Idea {id: $i}) "
    "OPTIONAL MATCH (v)-[:SIGNED_BY]->(s:Person) "
    "RETURN c.id AS part, d.id AS cut_part, d.title AS cut_title, length(q) AS distance, "
    "v.id AS version, v.at AS at, s.name AS signer ORDER BY part, distance, at, version")

WALKS = {
    "event_facts": ("the current event", EVENT_FACTS),
    "event_lines": ("the event's scoring lines", EVENT_LINES),
    "event_items": ("the event's required items", EVENT_ITEMS),
    "answers_facts": ("the idea's current answers list", ANSWERS_FACTS),
    "line_walk": ("the walk: which parts answer which scoring line", LINE_WALK),
    "item_walk": ("the walk: which demo steps show which required item", ITEM_WALK),
    "live_parts": ("the parts live under the idea's current versions", LIVE_PARTS),
    "cut_of": ("who cut a part that no longer counts", CUT_OF),
}
_WHAT = {text: what for what, text in WALKS.values()}
_WHAT.update({text: name.replace("_", " ") for name, text in demostate.READ_QUERIES.items()})
_WHAT[event.CURRENT_EVENTS] = "the events no event replaces"
_WHAT[event.CURRENT_ANSWERS] = "the idea's answers lists no list replaces"

OTHER_SOURCES = ("the pasted pages named in the event's sources are not read: the event keeps their "
                 "address, date read and sha256 only",)

CANNOT_SEE = (
    "Whether a part really answers a line, or a step really shows an item: a mark says what the "
    "person who made it thinks.",
    "Whether the words of a line or an item are on the event's page: that is checked when the draft "
    "is made, against the paste the laptop saved.",
    "A part that is live under the idea but has no mark: it answers nothing, whatever it is for.",
    "Whether the demo still works: a step's state is the demo check's (docs/demo-check.md), with what "
    "that cannot see.",
)


class EventStateError(DemoStateError):
    """A read that cannot be answered; `status` is the page's code for it (404 or 422)."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def resolve_idea(reader, idea: str | None) -> str | None:
    """The idea a request is about: the one asked for (404 if it is not here), else the copy's only
    idea; None for a copy with no idea yet; 422 when there are several."""
    ideas = [r["id"] for r in reader(demostate.IDEAS)]
    if idea is not None:
        if idea not in ideas:
            raise EventStateError(f"there is no idea {idea} in this copy", 404)
        return idea
    if len(ideas) > 1:
        raise EventStateError("this copy has more than one idea (" + ", ".join(ideas)
                              + "): give idea=ID", 422)
    return ideas[0] if ideas else None


def _ordered(rows: list[dict], order_text) -> list[dict]:
    """Rows in the order the event lists them (a JSON list of ids), any it does not list after."""
    try:
        order = json.loads(order_text or "[]")
    except (TypeError, ValueError):
        order = []
    by_id = {r["id"]: r for r in rows}
    ids = [i for i in order if i in by_id]
    ids += sorted(i for i in by_id if i not in ids)
    return [by_id[i] for i in ids]


def _sources(text) -> list[dict]:
    try:
        entries = json.loads(text or "[]")
    except (TypeError, ValueError):
        entries = []
    out = []
    for e in entries:
        key, read, sha, address = (str(e).split("|", 3) + ["", "", "", ""])[:4]
        out.append({"key": key, "address": address, "read": read, "sha256": sha})
    return out


def _points(text):
    try:
        return int(text)
    except (TypeError, ValueError):
        return text


def read_event(reader, event_id: str) -> dict:
    """The event as signed: its facts, its sources, its scoring lines and required items in the
    order it lists them, each with its source key and the source's address and date read."""
    [facts] = reader(EVENT_FACTS, {"e": event_id})
    sources = _sources(facts["sources"])
    by_key = {s["key"]: s for s in sources}

    def source_of(row):
        s = by_key.get(row["source"], {})
        return {"source": row["source"], "source_address": s.get("address"), "source_read": s.get("read")}

    lines = [{"id": r["id"], "name": r["name"], "points": _points(r["points"]), "words": r["words"],
              **source_of(r)}
             for r in _ordered(reader(EVENT_LINES, {"e": event_id}), facts["line_order"])]
    items = [{"id": r["id"], "words": r["words"], **source_of(r)}
             for r in _ordered(reader(EVENT_ITEMS, {"e": event_id}), facts["item_order"])]
    return {"id": facts["id"], "name": facts["name"], "deadline": facts["deadline"] or None,
            "deadline_words": facts["deadline_words"] or None, "at": facts["at"],
            "signed_by": facts["signer"], "sources": sources, "lines": lines, "items": items}


def _why(part: str, cuts: list[dict]) -> str:
    """Why a marked part does not count, in one plain line, from who cut it if the graph says."""
    if not cuts:
        return "it is not in any current version of the idea"
    c = min(cuts, key=lambda r: (r["distance"], r["at"] or "", r["version"]))
    when = f" at {c['at']}" if c["at"] else ""
    cut = f"{person_name(c['signer'])} cut" if c["signer"] else None
    if c["cut_part"] == part:
        return f"{cut} it{when}" if cut else f"it was cut{when}"
    title = c["cut_title"] or c["cut_part"]
    return f"{cut} {title}{when}, the part it is nested under" if cut else f"{title} was cut{when}, the part it is nested under"


def event_state(conn, changes_path, idea: str | None = None, now=None, project=None, tests: bool = False) -> dict:
    """The home screen's questions for an idea (`docs/event-check.md`), as plain data.

    `conn` is a Relate connection (or a `Reader`), `changes_path` the copy's `changes.jsonl` (the
    demo check reads it for each step's state), `now` the clock (a datetime or a UTC time as text;
    the real time when None), `project` as for `demostate.demo_state`. Returns `{"idea", "event",
    "clock", "lines", "items", "answers", "parts", "steps", "queries", "reads", "cannot_see",
    "other_sources"}`; `event` is None when no event is signed (and `lines` and `items` are then
    empty). `idea` is the idea id, or None for a copy with no idea.

    With `tests` (the switch `demo_tests`, docs/event-check.md) each entry of `steps` also has `state`,
    `test` and `test_again` as `demostate.demo_state(..., tests=True)` gives them, the states used
    elsewhere are the tests-on states, and the answer has `tests` (`demostate`'s part, None for a copy with
    no demo); without it no key is added anywhere."""
    reader = conn if isinstance(conn, Reader) else Reader(conn)
    idea_id = resolve_idea(reader, idea)
    current = demo.pick_current(reader(event.CURRENT_EVENTS))
    ev = read_event(reader, current) if current else None
    answers_id = demo.pick_current(reader(event.CURRENT_ANSWERS, {"i": idea_id})) if idea_id else None
    demo_id = demo.pick_current(reader(demo.CURRENT_DEMOS, {"i": idea_id})) if idea_id else None
    demo_deadline = reader(demostate.DEMO_FACTS, {"d": demo_id})[0]["deadline"] if demo_id else None
    clock = demostate.deadline_line(demo_deadline, now, demostate.event_deadline(reader))

    parts, steps, states, tests_part = [], [], {}, None
    if idea_id:
        parts = [{"id": r["id"], "title": r["title"]} for r in reader(LIVE_PARTS, {"i": idea_id})]
    if demo_id:
        state = demostate.demo_state(reader, changes_path, idea_id, now=now, project=project, tests=tests)
        ordered_steps = sorted(state["steps"], key=lambda s: s["number"])
        steps = [{"id": s["id"], "title": s["text"],
                  **({"state": s["state"], "test": s["test"], "test_again": s["test_again"]} if tests else {})}
                 for s in ordered_steps]
        tests_part = state.get("tests")
        states = {s["id"]: s["state"] for s in state["steps"]}

    answers = None
    answered: dict[str, list[dict]] = {}
    not_counting: dict[str, list[dict]] = {}
    shown: dict[str, list[dict]] = {}
    older: dict[str, list[dict]] = {}
    if answers_id:
        [a] = reader(ANSWERS_FACTS, {"a": answers_id})
        marks = []
        line_rows = reader(LINE_WALK, {"a": answers_id, "i": idea_id})
        gone = [r["part"] for r in line_rows if not r["live_under"]]
        cuts = reader(CUT_OF, {"ids": sorted(set(gone)), "i": idea_id}) if gone else []
        for r in line_rows:
            marks.append([r["part"], r["line"]])
            if r["live_under"]:
                answered.setdefault(r["line"], []).append({"id": r["part"], "title": r["title"]})
            else:
                mine = [c for c in cuts if c["part"] == r["part"]]
                not_counting.setdefault(r["line"], []).append(
                    {"id": r["part"], "title": r["title"], "why": _why(r["part"], mine)})
        for r in reader(ITEM_WALK, {"a": answers_id, "d": demo_id or ""}):
            marks.append([r["step"], r["item"]])
            if r["current"]:
                shown.setdefault(r["item"], []).append(
                    {"id": r["step"], "title": r["title"], "state": states.get(r["step"])})
            else:
                older.setdefault(r["item"], []).append(
                    {"id": r["step"], "title": r["title"],
                     "why": "it is a step of an older demo, not the current one"})
        answers = {"id": a["id"], "at": a["at"], "signed_by": a["signer"], "event": a["event"],
                   "marks": sorted(marks)}

    lines = [{**ln, "answered_by": answered.get(ln["id"], []),
              "not_counting": not_counting.get(ln["id"], [])} for ln in ev["lines"]] if ev else []
    items = [{**it, "shown_by": shown.get(it["id"], []), "not_counting": older.get(it["id"], [])}
             for it in ev["items"]] if ev else []
    if ev:
        ev = {k: ev[k] for k in ("id", "name", "deadline", "deadline_words", "at", "signed_by", "sources")}
    out = {"idea": idea_id, "event": ev, "clock": clock, "lines": lines, "items": items,
           "answers": answers, "parts": parts, "steps": steps,
           "queries": [{"what": _WHAT.get(q["cypher"], q["name"]), "cypher": q["cypher"],
                        "times": q["times"]} for q in reader.queries()],
           "reads": reader.reads, "cannot_see": list(CANNOT_SEE),
           "other_sources": list(OTHER_SOURCES) + ([f"the change log ({Path(changes_path).name}), read "
                                                    "for each step's state"] if demo_id else [])}
    if tests:
        out["tests"] = tests_part
    return out
