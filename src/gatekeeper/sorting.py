"""What one signed version means for each helper, as Relate queries (docs/sorting.md).

Every question is a named read-only Cypher query with `$parameters`; each starts with
MATCH, so the page can send it through Relate's read-only server unchanged. A function
per question runs it on a connection and returns plain dicts. `sort_version` gives the
whole sorting for a version; `what_if` gives it for a draft version that is thrown away.
"""

from .schema import ITEM_ID

DRAFT_ID = "draft-version"
SHORT = 40

# a version is current when no version replaces it
_CURRENT = "NOT EXISTS { MATCH (:Version)-[:REPLACES]->(%s) }"


def _live(var: str) -> str:
    """A choice is live: a PART_OF path to a current version, and no current version DROPS it
    or any choice on that path."""
    return (f"(EXISTS {{ MATCH ({var})-[:PART_OF*1..]->(cv:Version) WHERE {_CURRENT % 'cv'} }} "
            f"AND NOT EXISTS {{ MATCH ({var})-[:PART_OF*0..]->(:Choice)<-[:DROPS]-(xv:Version) "
            f"WHERE {_CURRENT % 'xv'} }})")


# how a path is returned: its items from the version to the helper, and each link with its real direction
_PATH = ("[n IN nodes(p) | {id: n.id, kind: labels(n)[0], name: coalesce(n.title, n.name, n.path, n.id)}] AS items, "
         "[r IN relationships(p) | {link: type(r), from: startNode(r).id, to: endNode(r).id}] AS links")

CURRENT_VERSIONS = (
    f"MATCH (v:Version) WHERE {_CURRENT % 'v'} "
    "OPTIONAL MATCH (v)-[:SIGNED_BY]->(s:Person) "
    "RETURN v.id AS id, v.sentence AS sentence, v.at AS at, s.name AS signer ORDER BY id")

VERSION = (
    "MATCH (v:Version {id: $v}) "
    "OPTIONAL MATCH (v)-[:SIGNED_BY]->(s:Person) "
    "OPTIONAL MATCH (v)-[:OF]->(i:Idea) "
    "RETURN v.id AS id, v.sentence AS sentence, v.at AS at, s.name AS signer, i.title AS idea, "
    f"{_CURRENT % 'v'} AS current")

LIVE_CHOICES = (
    f"MATCH (ch:Choice) WHERE {_live('ch')} "
    "RETURN ch.id AS id, ch.title AS title, "
    f"EXISTS {{ MATCH (ch)-[:PART_OF]->(top:Version) WHERE {_CURRENT % 'top'} }} AS top "
    "ORDER BY id")

DROPPED_CHOICES = (
    "MATCH (:Version {id: $v})-[:DROPS]->(:Choice)<-[:PART_OF*0..]-(c:Choice) "
    "RETURN DISTINCT c.id AS id, c.title AS title ORDER BY id")

WORKS = (
    "MATCH (a:Agent) OPTIONAL MATCH (a)-[:TOOK]->(w:Work) "
    "OPTIONAL MATCH (w)-[:SERVES]->(c:Choice) "
    "RETURN a.id AS agent, a.name AS agent_name, a.tool AS tool, w.id AS work, w.title AS work_title, "
    "c.id AS choice, c.title AS choice_title ORDER BY agent, work, choice")

# how a choice went out: from the version back through REPLACES to the version that DROPS it
# (or a choice above it); `dv` is that version. Not every non-live choice has such a path.
_DROP_PATH = "(:Version {id: $v})-[:REPLACES*0..]->(dv:Version)-[:DROPS]->(:Choice)<-[:PART_OF*0..]-(%s)"
_NODE = "{id: n.id, kind: labels(n)[0], name: coalesce(n.title, n.name, n.path, n.id)}"
_REL = "{link: type(r), from: startNode(r).id, to: endNode(r).id}"


def _joined(*tail: str) -> str:
    """The path's items and links followed by the given tail items and links (a null path stays null)."""
    items = ", ".join(t for t in tail[0::2])
    links = ", ".join(t for t in tail[1::2])
    return (f"[n IN nodes(p) | {_NODE}] + [{items}] AS items, "
            f"[r IN relationships(p) | {_REL}] + [{links}] AS links")


def _item(var: str, kind: str, name: str) -> str:
    return f"{{id: {var}.id, kind: '{kind}', name: {name}}}"


STOPS = (
    "MATCH (a:Agent)-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) "
    f"WHERE NOT {_live('c')} "
    f"OPTIONAL MATCH p = {_DROP_PATH % 'c'} "
    "RETURN a.id AS agent, w.id AS work, c.id AS choice, dv.id AS dropped_by, "
    + _joined(_item("w", "Work", "w.title"), "{link: 'SERVES', from: w.id, to: c.id}",
              _item("a", "Agent", "a.name"), "{link: 'TOOK', from: a.id, to: w.id}")
    + " ORDER BY agent, work, choice, dropped_by")

WARNINGS_SHARED_FILE = (
    "MATCH (dw:Work)-[:SERVES]->(dc:Choice) "
    f"WHERE NOT {_live('dc')} "
    "MATCH (dw)-[:CHANGED]->(f:File)<-[:CHANGED]-(w:Work)<-[:TOOK]-(a:Agent) "
    "MATCH (w)-[:SERVES]->(lc:Choice) "
    f"WHERE w <> dw AND {_live('lc')} "
    f"OPTIONAL MATCH p = {_DROP_PATH % 'dc'}<-[:SERVES]-(dw)-[:CHANGED]->(f)<-[:CHANGED]-(w)<-[:TOOK]-(a) "
    "RETURN a.id AS agent, w.id AS work, lc.id AS choice, f.path AS file, dw.title AS dropped_work, "
    "dc.id AS dropped_choice, dc.title AS dropped_title, dv.id AS dropped_by, "
    f"[n IN nodes(p) | {_NODE}] AS items, [r IN relationships(p) | {_REL}] AS links "
    "ORDER BY agent, work, file, dropped_choice, dropped_by")

WARNINGS_NEEDS = (
    "MATCH (dc:Choice)<-[:NEEDS*1..]-(lc:Choice)<-[:SERVES]-(w:Work)<-[:TOOK]-(a:Agent) "
    f"WHERE NOT {_live('dc')} AND {_live('lc')} "
    f"OPTIONAL MATCH p = {_DROP_PATH % 'dc'}<-[:NEEDS*1..]-(lc)<-[:SERVES]-(w)<-[:TOOK]-(a) "
    "RETURN a.id AS agent, w.id AS work, lc.id AS choice, lc.title AS choice_title, "
    f"dc.id AS needed, dc.title AS needed_title, dv.id AS dropped_by, "
    f"[n IN nodes(p) | {_NODE}] AS items, [r IN relationships(p) | {_REL}] AS links "
    "ORDER BY agent, work, needed, dropped_by")

CARRY_ON = (
    "MATCH p = (:Version {id: $v})<-[:PART_OF*1..]-(lc:Choice)<-[:SERVES]-(w:Work)<-[:TOOK]-(a:Agent) "
    f"WHERE {_live('lc')} "
    f"RETURN a.id AS agent, w.id AS work, lc.id AS choice, {_PATH} ORDER BY agent, work, choice")

HEARD = (
    "MATCH (a:Agent) "
    "OPTIONAL MATCH (a)-[:HEARD]->(h:Heard)-[:OF]->(:Version {id: $v}) "
    "RETURN a.id AS agent, count(h) > 0 AS heard, max(h.at) AS at ORDER BY agent")

READ_QUERIES = {
    "current_versions": CURRENT_VERSIONS, "version": VERSION, "live_choices": LIVE_CHOICES,
    "dropped_choices": DROPPED_CHOICES, "works": WORKS, "stops": STOPS,
    "warnings_shared_file": WARNINGS_SHARED_FILE, "warnings_needs": WARNINGS_NEEDS,
    "carry_on": CARRY_ON, "heard": HEARD,
}

SERIOUS = {"stop": 3, "warning": 2, "carry on": 1}


def short(text: str | None, n: int = SHORT) -> str:
    text = text or ""
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def run(conn, statement: str, params: dict | None = None) -> list[dict]:
    """Run a statement on a Relate connection, or on a function(statement, params) -> rows."""
    if callable(conn):
        return conn(statement, params or {})
    return [r.data() for r in conn.execute(statement, params or {}).fetchall()]


def current_versions(conn) -> list[dict]:
    return run(conn, CURRENT_VERSIONS)


def live_choices(conn) -> list[dict]:
    return run(conn, LIVE_CHOICES)


def dropped_choices(conn, version_id: str) -> list[dict]:
    return run(conn, DROPPED_CHOICES, {"v": version_id})


def stops(conn, version_id: str) -> list[dict]:
    return run(conn, STOPS, {"v": version_id})


def warnings_shared_file(conn, version_id: str) -> list[dict]:
    return run(conn, WARNINGS_SHARED_FILE, {"v": version_id})


def warnings_needs(conn, version_id: str) -> list[dict]:
    return run(conn, WARNINGS_NEEDS, {"v": version_id})


def carry_on(conn, version_id: str) -> list[dict]:
    return run(conn, CARRY_ON, {"v": version_id})


def heard(conn, version_id: str) -> list[dict]:
    return run(conn, HEARD, {"v": version_id})


def _shortest(rows: list[dict]) -> dict:
    """The shortest path; ties broken by item ids, so the answer is the same every time."""
    return min(rows, key=lambda r: (len(r["links"]), [i["id"] for i in r["items"]]))


def sort_version(conn, version_id: str) -> dict:
    """The whole sorting for one current version: each Agent's answer, why, Works, heard, path."""
    info = run(conn, VERSION, {"v": version_id})
    if not info:
        raise ValueError(f"no version {version_id!r}")
    if not info[0]["current"]:
        raise ValueError(f"version {version_id!r} is replaced, so it is not current")
    version = {k: info[0][k] for k in ("id", "sentence", "at", "signer", "idea")}
    dropped = dropped_choices(conn, version_id)

    agents: dict[str, dict] = {}
    works: dict[str, dict] = {}
    for r in run(conn, WORKS):
        ag = agents.setdefault(r["agent"], {"id": r["agent"], "name": r["agent_name"], "tool": r["tool"],
                                            "works": []})
        if r["work"] is None:
            continue
        w = works.get(r["work"])
        if w is None:
            w = works[r["work"]] = {"id": r["work"], "title": r["work_title"], "agent": r["agent"],
                                    "choices": [], "answer": None}
            ag["works"].append(w)
        if r["choice"] is not None:
            w["choices"].append({"id": r["choice"], "title": r["choice_title"]})

    # per Work: its answer, why, and the paths that show it
    reasons: dict[str, list[dict]] = {}
    paths: dict[str, dict[str, list[dict]]] = {}  # agent -> answer -> paths

    def note(answer: str, row: dict, why: dict | None) -> None:
        w = works[row["work"]]
        if w["answer"] is None or SERIOUS[answer] > SERIOUS[w["answer"]]:
            w["answer"] = answer
        if why is not None:
            reasons.setdefault(row["work"], []).append(why)
        if row["items"] is not None:
            paths.setdefault(row["agent"], {}).setdefault(answer, []).append(row)

    for r in stops(conn, version_id):
        title = next((c["title"] for c in works[r["work"]]["choices"] if c["id"] == r["choice"]), None)
        note("stop", r, {"answer": "stop", "way": "dropped choice", "choice": r["choice"],
                         "choice_title": title, "dropped_by": r["dropped_by"]})
    for r in warnings_shared_file(conn, version_id):
        note("warning", r, {"answer": "warning", "way": "shared file", "file": r["file"],
                            "dropped_choice": r["dropped_choice"], "dropped_title": r["dropped_title"],
                            "dropped_work": r["dropped_work"], "dropped_by": r["dropped_by"]})
    for r in warnings_needs(conn, version_id):
        note("warning", r, {"answer": "warning", "way": "needs", "choice": r["choice"],
                            "choice_title": r["choice_title"], "needed": r["needed"],
                            "needed_title": r["needed_title"], "dropped_by": r["dropped_by"]})
    for r in carry_on(conn, version_id):
        note("carry on", r, None)

    hear = {r["agent"]: r for r in heard(conn, version_id)}
    out = []
    for ag in sorted((a for a in agents.values() if a["works"]), key=lambda a: a["id"]):
        answers = [w["answer"] for w in ag["works"] if w["answer"]]
        answer = max(answers, key=SERIOUS.get) if answers else None
        for w in ag["works"]:
            w["why"] = reasons.get(w["id"], [])
        why = [x for w in ag["works"] if w["answer"] == answer for x in w["why"]] if answer else []
        path = None
        if answer and paths.get(ag["id"], {}).get(answer):
            best = _shortest(paths[ag["id"]][answer])
            path = {"items": best["items"], "links": best["links"]}
        h = hear.get(ag["id"], {"heard": False, "at": None})
        out.append({"id": ag["id"], "name": ag["name"], "tool": ag["tool"], "answer": answer,
                    "why": why, "works": ag["works"], "heard": bool(h["heard"]),
                    "heard_at": h["at"] if h["heard"] else None, "path": path})
    sorted_n = sum(1 for a in out if a["answer"])
    coverage = {"with_work": len(out), "sorted": sorted_n, "heard": sum(1 for a in out if a["heard"])}
    return {"version": version, "dropped": dropped, "agents": out, "coverage": coverage}


def _roll_back(conn) -> None:
    try:
        conn.rollback()
    finally:
        conn.autocommit = True


def what_if(conn, current_id: str, sentence: str, drop_ids: list[str]) -> dict:
    """The sorting for a draft that replaces the current version and drops the named choices.

    The draft is written inside one batch of changes that is always rolled back, so the
    store is the same afterwards.
    """
    if not isinstance(sentence, str) or not sentence.strip():
        raise ValueError("the draft needs a sentence")
    live = {c["id"]: c for c in live_choices(conn)}
    unknown = [d for d in drop_ids if d not in live]
    if unknown:
        raise ValueError(f"not a choice of the current version: {', '.join(unknown)}")
    cur = run(conn, VERSION, {"v": current_id})
    if not cur or not cur[0]["current"]:
        raise ValueError(f"{current_id!r} is not a current version")
    stay = [c["id"] for c in live.values() if c["top"] and c["id"] not in drop_ids]
    conn.autocommit = False
    try:
        conn.execute("CREATE (d:Version {id: $d}) SET d.sentence = $s", {"d": DRAFT_ID, "s": sentence})
        conn.execute("MATCH (d:Version {id: $d}), (c:Version {id: $c}) CREATE (d)-[:REPLACES]->(c)",
                     {"d": DRAFT_ID, "c": current_id})
        conn.execute("MATCH (d:Version {id: $d}), (c:Version {id: $c})-[:OF]->(i:Idea) CREATE (d)-[:OF]->(i)",
                     {"d": DRAFT_ID, "c": current_id})
        conn.execute("MATCH (d:Version {id: $d}), (c:Version {id: $c})-[:SIGNED_BY]->(p:Person) "
                     "CREATE (d)-[:SIGNED_BY]->(p)", {"d": DRAFT_ID, "c": current_id})
        conn.execute("MATCH (d:Version {id: $d}) UNWIND $ids AS cid MATCH (c:Choice {id: cid}) "
                     "CREATE (c)-[:PART_OF]->(d)", {"d": DRAFT_ID, "ids": stay})
        conn.execute("MATCH (d:Version {id: $d}) UNWIND $ids AS cid MATCH (c:Choice {id: cid}) "
                     "CREATE (d)-[:DROPS]->(c)", {"d": DRAFT_ID, "ids": list(drop_ids)})
        result = sort_version(conn, DRAFT_ID)
    finally:
        _roll_back(conn)
    result["draft"] = True
    return result
