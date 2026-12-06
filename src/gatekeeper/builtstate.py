"""What the team's other helpers built, as read-only Relate queries (docs/already-built.md).

`facts_for` is what one helper is told: the libraries and files others added, the files both changed,
and the things of the same kind (two database libraries) each side made. `same_kind` is every such pair
across the team, which the card in the queue reads. Each read is a few named Cypher queries run on any
connection `sorting.run` takes; nothing is locked and nothing is written. A store whose kinds have no
Dependency yet answers the same as one where nothing was added; every other read error is raised.
"""

import fnmatch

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

# the reads that only a store whose kinds hold Dependency, ADDED and CREATED can answer
KIND_READS = (ADDED, CREATED)
HEALTHY = "MATCH (a:Agent) RETURN a.id AS id LIMIT 1"

# lock files: never "a file both changed", never a created file told as shared
LOCK_FILES = ("package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb", "bun.lock",
              "poetry.lock", "uv.lock", "Pipfile.lock", "pdm.lock", "Cargo.lock", "go.sum")

# things that go together are one thing, never a pair: a name's family (decision: two things pair only across families)
FAMILY_GROUPS = (("npm:prisma", "npm:@prisma/client"), ("npm:chart.js", "npm:react-chartjs-2"),
                 ("npm:next-auth", "npm:@auth/core"))
FAMILY_PREFIXES = ("npm:passport", "npm:@clerk/", "npm:@auth0/", "npm:supertokens-", "npm:@kinde-oss/", "npm:@nivo/",
                   "npm:d3")
# database libraries have a role; two of them pair only within one role
DRIVERS = ("pypi:psycopg", "pypi:psycopg2", "pypi:psycopg2-binary", "pypi:asyncpg", "pypi:pymysql", "pypi:mysqlclient",
           "pypi:mysql-connector-python", "pypi:aiosqlite", "pypi:pymongo", "pypi:motor", "npm:pg", "npm:mysql2",
           "npm:mysql", "npm:better-sqlite3", "npm:sqlite3", "npm:sqlite", "npm:mongodb", "npm:@libsql/client",
           "npm:@neondatabase/serverless", "pypi:neo4j", "npm:neo4j-driver")
CACHES = ("pypi:redis", "npm:redis", "npm:ioredis")

QUERIES = {"agent_works": AGENT_WORKS, "added": ADDED, "created": CREATED, "changed": CHANGED}


def _rows(conn, statement: str) -> list[dict]:
    """The rows of one read. Only a store whose kinds lack Dependency answers a read of what was added or
    created with nothing (the store still answers a read of its Agents); any other error is raised."""
    try:
        return run(conn, statement)
    except Exception:
        if statement in KIND_READS:
            try:
                run(conn, HEALTHY)
            except Exception:
                raise
            else:
                return []
        raise


def is_lock_file(path) -> bool:
    return str(path or "").replace("\\", "/").rsplit("/", 1)[-1] in LOCK_FILES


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

    def person_of(self, work_id: str) -> set[str]:
        """The people the Agents that took this Work work for (none for an Agent with no person)."""
        return {self.agents[a]["person"] for a in self.works.get(work_id, {}).get("agents", ()) if self.agents[a]["person"]}

    def same_person_and_part(self, w1: str, w2: str) -> bool:
        """Whether two pieces of work are of one person and serve a part in common."""
        return bool(self.person_of(w1) & self.person_of(w2) and set(self.works[w1]["parts"]) & set(self.works[w2]["parts"]))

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
                cat = alreadybuilt.category_of_file(r["name"], folder=False)
            out.append({"kind": kind, "thing": r["thing"], "name": name, "manager": manager, "category": cat,
                        "work": r["work"], "at": _at(team, r["work"])})
    return out


def _by_work_and_category(team: Team) -> dict:
    """{(work, category): [{thing, name, kind}]}: each Work's things of each category, each thing once."""
    out: dict[tuple, list] = {}
    for t in _things(team):
        if not t["category"]:
            continue
        group = out.setdefault((t["work"], t["category"]), [])
        row = {"thing": t["thing"], "name": t["name"], "kind": t["kind"]}
        if row not in [{k: g[k] for k in row} for g in group]:
            group.append({**row, "manager": t["manager"], "category": t["category"]})
    for group in out.values():
        group.sort(key=lambda r: r["thing"])
    return out


def family(thing: dict) -> str:
    """What a library is one thing with: `prisma` and `@prisma/client` are one family, `passport` and
    `passport-local` are one, and every other name is its own."""
    full = f"{thing.get('manager')}:{thing['name']}".lower()
    for group in FAMILY_GROUPS:
        if full in group:
            return group[0]
    for prefix in FAMILY_PREFIXES:
        if full.startswith(prefix) and (prefix.endswith(("/", "-")) or full == prefix or full.startswith(prefix + "-")):
            return prefix
    return full


def role(thing: dict) -> str:
    """A database library's role: `driver`, `cache` or `library`."""
    full = f"{thing.get('manager')}:{thing['name']}".lower()
    return "driver" if full in DRIVERS else "cache" if full in CACHES else "library"


def pairs_with(x: dict, y: dict) -> bool:
    """Whether two things of one category are two different things: a library with a library (of another
    family, and for the database of the same role) or a file with a file (another file)."""
    if x["kind"] != y["kind"] or x["thing"] == y["thing"]:
        return False
    if x["kind"] == "file":
        return True
    if family(x) == family(y):
        return False
    return x["category"] != "database" or role(x) == role(y)


def _differ(mine: list, theirs: list) -> bool:
    """Whether some thing on one side pairs with some thing on the other."""
    return any(pairs_with(x, y) for x in mine for y in theirs)


def _side(team: Team, work: str, things: list, with_agent: bool = True, with_ids: bool = False) -> dict:
    ids, titles = team.parts_of([work])
    side = {"work": work, "things": [{k: t[k] for k in ("thing", "name", "kind")} for t in things], "parts": titles}
    if with_ids:   # the queue's card filters by part id
        side["part_ids"] = ids
    if with_agent:
        side.update(team.who(work))
    return side


def facts_for(conn, agent_id: str) -> dict:
    """What the other helpers built, for one Agent: `dependencies`, `files`, `same_file` and `same_kind`,
    each newest first and at most 200. "Others" are the Agents that share no Work with this one."""
    team = Team(conn)
    mine_works = set(team.agents.get(agent_id, {}).get("works", ()))
    mine_agents = {agent_id} | {a for w in mine_works for a in team.works[w]["agents"]}
    my_part_ids, _ = team.parts_of(mine_works)
    my_people = {team.agents[a]["person"] for a in mine_agents if a in team.agents and team.agents[a]["person"]}

    def other(work_id: str) -> bool:
        if work_id in mine_works or team.works[work_id]["agents"] & mine_agents:
            return False
        return not (team.person_of(work_id) & my_people and set(team.works[work_id]["parts"]) & set(my_part_ids))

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
        if r["work"] not in team.works or not other(r["work"]) or is_lock_file(r["name"]):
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
        if alreadybuilt.manifest_kind(r["name"]) is not None or is_lock_file(r["name"]):
            continue
        who = team.who(r["work"])
        key = f"file:{r['thing']}:{who['agent']}"
        _, titles = team.parts_of([r["work"]])
        row = {"key": key, "file": r["thing"], "path": r["name"], "mine": my_titles, **who, "parts": titles,
               "at": _at(team, r["work"])}
        if key not in same_file or row["at"] > same_file[key]["at"]:
            same_file[key] = row

    same: dict[str, dict] = {}
    grouped = _by_work_and_category(team)
    for (mw, cat), mine_things in grouped.items():
        if mw not in mine_works:
            continue
        for (tw, tcat), their_things in grouped.items():
            if tcat != cat or tw in mine_works or not other(tw) or not _differ(mine_things, their_things):
                continue
            key = f"same:{cat}:{'|'.join(sorted((mw, tw)))}"
            row = {"key": key, "category": cat, "mine": _side(team, mw, mine_things, False),
                   "theirs": _side(team, tw, their_things), "at": max(_at(team, mw), _at(team, tw))}
            if key not in same or row["at"] > same[key]["at"]:
                same[key] = row

    return {"dependencies": _newest(list(dependencies.values())), "files": _newest(list(files.values())),
            "same_file": _newest(list(same_file.values())), "same_kind": _newest(list(same.values()))}


def same_kind(conn) -> list[dict]:
    """Every pair of Work of two helpers who share no Work, across the whole team, where each added or
    created things of one category and at least one thing differs: one entry per (category, pair of Work),
    newest first: `{key, category, a, b, at}`, where `a` and `b` are `{work, things: [{thing, name, kind}],
    parts, part_ids, agent, agent_name, person}` ordered by Work id."""
    team = Team(conn)
    grouped = sorted(_by_work_and_category(team).items())
    pairs: dict[str, dict] = {}
    for i, ((wx, cat), xs) in enumerate(grouped):
        for (wy, ycat), ys in grouped[i + 1:]:
            if ycat != cat or wx == wy or team.works[wx]["agents"] & team.works[wy]["agents"] \
                    or team.same_person_and_part(wx, wy) or not _differ(xs, ys):
                continue
            (wa, ta), (wb, tb) = sorted(((wx, xs), (wy, ys)), key=lambda p: p[0])
            key = f"same:{cat}:{wa}|{wb}"
            pairs[key] = {"key": key, "category": cat, "a": _side(team, wa, ta, with_ids=True), "b": _side(team, wb, tb, with_ids=True),
                          "at": max(_at(team, wx), _at(team, wy))}
    return _newest(list(pairs.values()))
