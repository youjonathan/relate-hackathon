"""What the team's other helpers built, as read-only Relate queries (docs/already-built.md).

`facts_for` is what one helper is told: the libraries and files others added, the files both changed,
and the things of the same kind (two database libraries) each side made. `same_kind` is every such pair
across the team, which the card in the queue reads. Each read is a few named Cypher queries run on any
connection `sorting.run` takes; nothing is locked and nothing is written. A store whose kinds have no
Dependency yet answers the same as one where nothing was added.
"""

from . import alreadybuilt
from .sorting import NOT_CREW, run

MAX = 200  # the most entries of each list

# every Agent's Work with the parts it serves: one row per Agent, Work and part
AGENT_WORKS = (
    f"MATCH (a:Agent)-[:TOOK]->(w:Work) WHERE {NOT_CREW} "
    "OPTIONAL MATCH (a)-[:WORKS_FOR]->(p:Person) "
    "OPTIONAL MATCH (w)-[:SERVES]->(c:Choice) "
    "RETURN a.id AS agent, a.name AS agent_name, p.name AS person, w.id AS work, w.at AS at, "
    "c.id AS part, c.title AS part_title ORDER BY agent, work, part")

# the libraries a piece of work added, the files it made, and every file it changed
ADDED = ("MATCH (w:Work)-[:ADDED]->(d:Dependency) "
         "RETURN w.id AS work, d.id AS thing, d.name AS name ORDER BY work, thing")
CREATED = ("MATCH (w:Work)-[:CREATED]->(f:File) "
           "RETURN w.id AS work, f.id AS thing, f.path AS name ORDER BY work, thing")
CHANGED = ("MATCH (w:Work)-[:CHANGED]->(f:File) "
           "RETURN w.id AS work, f.id AS thing, f.path AS name ORDER BY work, thing")

QUERIES = {"agent_works": AGENT_WORKS, "added": ADDED, "created": CREATED, "changed": CHANGED}


def _rows(conn, statement: str) -> list[dict]:
    try:
        return run(conn, statement)
    except Exception:  # a store made before the kinds were added has no such label or link
        return []


class Team:
    """The Agents, their Work, the parts, and the things added, created and changed, read once."""

    def __init__(self, conn):
        self.agents: dict[str, dict] = {}   # id -> {name, person, works}
        self.works: dict[str, dict] = {}    # id -> {at, parts: {id: title}, agents}
        for r in _rows(conn, AGENT_WORKS):
            agent = self.agents.setdefault(r["agent"], {"name": r["agent_name"], "person": r["person"], "works": set()})
            agent["works"].add(r["work"])
            work = self.works.setdefault(r["work"], {"at": r["at"] or "", "parts": {}, "agents": set()})
            work["agents"].add(r["agent"])
            if r["part"]:
                work["parts"][r["part"]] = r["part_title"] or ""
        self.added = _rows(conn, ADDED)
        self.created = _rows(conn, CREATED)
        self.changed = _rows(conn, CHANGED)

    def owner(self, work_id: str) -> str | None:
        """The Agent shown for a piece of work: of those that took it (an inner helper shares its
        session's), the one with the shortest name, then the smallest id."""
        agents = self.works.get(work_id, {}).get("agents") or ()
        return min(agents, key=lambda a: (len(self.agents[a]["name"] or ""), a), default=None)

    def parts_of(self, work_ids) -> tuple[list[str], list[str]]:
        """(part ids, part titles) of the given Work, each part once, in id order."""
        found: dict[str, str] = {}
        for w in work_ids:
            found.update(self.works.get(w, {}).get("parts", {}))
        ids = sorted(found)
        return ids, [found[i] for i in ids]

    def who(self, work_id: str) -> dict:
        agent = self.owner(work_id)
        info = self.agents.get(agent, {})
        return {"agent": agent, "agent_name": info.get("name"), "person": info.get("person")}


def _at(team: Team, work_id: str) -> str:
    return team.works.get(work_id, {}).get("at") or ""


def _newest(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: (r["at"], r["key"]), reverse=True)[:MAX]


def _split(name: str) -> tuple[str, str]:
    manager, _, bare = (name or "").partition(":")
    return (manager, bare) if bare else ("pypi", name or "")


def _things(team: Team) -> list[dict]:
    """Every library added and file created, one row per (thing, Work), with its category."""
    out = []
    for kind, rows in (("dependency", team.added), ("file", team.created)):
        for r in rows:
            if r["work"] not in team.works:
                continue
            if kind == "dependency":
                manager, bare = _split(r["name"])
                cat, name = alreadybuilt.category_of_dependency(r["name"]), bare
            else:
                manager, name = "", r["name"]
                cat = alreadybuilt.category_of_file(r["name"])
            out.append({"kind": kind, "thing": r["thing"], "name": name, "manager": manager, "category": cat,
                        "work": r["work"], "at": _at(team, r["work"])})
    return out


def _side(team: Team, t: dict, with_agent: bool = True) -> dict:
    ids, titles = team.parts_of([t["work"]])
    side = {"thing": t["thing"], "name": t["name"], "kind": t["kind"], "parts": titles}
    if with_agent:
        side.update(team.who(t["work"]))
    return side


def facts_for(conn, agent_id: str) -> dict:
    """What the other helpers built, for one Agent: `dependencies`, `files`, `same_file` and `same_kind`,
    each newest first and at most 200. "Others" are the Agents that share no Work with this one."""
    team = Team(conn)
    mine_works = set(team.agents.get(agent_id, {}).get("works", ()))
    mine_agents = {agent_id} | {a for w in mine_works for a in team.works[w]["agents"]}
    my_part_ids, _ = team.parts_of(mine_works)

    def other(work_id: str) -> bool:
        return work_id not in mine_works and not (team.works[work_id]["agents"] & mine_agents)

    dependencies: dict[str, dict] = {}
    for r in team.added:
        if r["work"] not in team.works or not other(r["work"]):
            continue
        who = team.who(r["work"])
        key = f"dep:{r['thing']}:{who['agent']}"
        manager, bare = _split(r["name"])
        _, titles = team.parts_of([r["work"]])
        row = {"key": key, "dep": r["thing"], "name": bare, "manager": manager, **who, "parts": titles,
               "at": _at(team, r["work"])}
        if key not in dependencies or row["at"] > dependencies[key]["at"]:
            dependencies[key] = row

    files: dict[str, dict] = {}
    for r in team.created:
        if r["work"] not in team.works or not other(r["work"]):
            continue
        ids, titles = team.parts_of([r["work"]])
        why = alreadybuilt.shared_why(r["name"], bool(set(ids) & set(my_part_ids)))
        if why is None:
            continue
        key = f"new:{r['thing']}"
        row = {"key": key, "file": r["thing"], "path": r["name"], **team.who(r["work"]), "parts": titles,
               "at": _at(team, r["work"]), "why": why}
        if key not in files or row["at"] > files[key]["at"]:
            files[key] = row

    _, my_titles = team.parts_of(mine_works)
    mine_files = {r["thing"] for r in team.changed if r["work"] in mine_works}
    same_file: dict[str, dict] = {}
    for r in team.changed:
        if r["thing"] not in mine_files or r["work"] not in team.works or not other(r["work"]):
            continue
        who = team.who(r["work"])
        key = f"file:{r['thing']}:{who['agent']}"
        _, titles = team.parts_of([r["work"]])
        row = {"key": key, "file": r["thing"], "path": r["name"], "mine": my_titles, **who, "parts": titles,
               "at": _at(team, r["work"])}
        if key not in same_file or row["at"] > same_file[key]["at"]:
            same_file[key] = row

    same: dict[str, dict] = {}
    things = _things(team)
    for mine in (t for t in things if t["work"] in mine_works and t["category"]):
        for theirs in (t for t in things if t["category"] == mine["category"] and t["thing"] != mine["thing"]
                       and other(t["work"])):
            key = f"same:{mine['category']}:{'|'.join(sorted((mine['thing'], theirs['thing'])))}"
            row = {"key": key, "category": mine["category"], "mine": _side(team, mine, False),
                   "theirs": _side(team, theirs), "at": max(mine["at"], theirs["at"])}
            if key not in same or row["at"] > same[key]["at"]:
                same[key] = row

    return {"dependencies": _newest(list(dependencies.values())), "files": _newest(list(files.values())),
            "same_file": _newest(list(same_file.values())), "same_kind": _newest(list(same.values()))}


def same_kind(conn) -> list[dict]:
    """Every pair of things of the same kind that two helpers who share no Work added or created,
    across the whole team, each pair once, newest first: `{key, category, a, b, at}`, where `a` and `b`
    are `{thing, name, kind, agent, agent_name, person, parts}` ordered by thing id."""
    team = Team(conn)
    things = [t for t in _things(team) if t["category"]]
    pairs: dict[str, dict] = {}
    for i, x in enumerate(things):
        for y in things[i + 1:]:
            if x["category"] != y["category"] or x["thing"] == y["thing"]:
                continue
            if team.works[x["work"]]["agents"] & team.works[y["work"]]["agents"]:
                continue
            a, b = sorted((x, y), key=lambda t: t["thing"])
            key = f"same:{x['category']}:{a['thing']}|{b['thing']}"
            row = {"key": key, "category": x["category"], "a": _side(team, a), "b": _side(team, b),
                   "at": max(x["at"], y["at"])}
            if key not in pairs or row["at"] > pairs[key]["at"]:
                pairs[key] = row
    return _newest(list(pairs.values()))
