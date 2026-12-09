"""What one signed version means for each helper, as Relate queries (docs/sorting.md).

Every question is a named read-only Cypher query with `$parameters`; each starts with
MATCH, so the page can send it through Relate's read-only server unchanged. A function
per question runs it on a connection and returns plain dicts. `sort_version` gives the
whole sorting for a version; `what_if` gives it for a draft version that is thrown away.

Nothing here lists paths over NEEDS or over a shared file. NEEDS is followed one link at
a time (`NEEDS_STEP`, run again on the choices just found) and each path is built once
per helper from what the queries return.
"""

SHORT = 40
DRAFT_ID = "draft-version"
MAX_NEEDS_STEPS = 10_000  # a safety stop; the spread ends by itself when nothing new is found

# a crew job's Agent (docs/crew.md) is not a helper that hears or works: every read of Agents skips it.
# The same word as research.CREW_TOOL (tests/test_research_reads.py checks they agree).
# The talk box's Agent (docs/decided.md) is no helper either. NON_HELPER_TOOLS is the one list of tools whose Agents
# every read of helpers leaves out (`NOT_CREW` is the query part that does it).
CREW_TOOL = "crew"
TALKBOX_TOOL = "talk box"
NON_HELPER_TOOLS = (CREW_TOOL, TALKBOX_TOOL)
NOT_CREW = "(a.tool IS NULL OR (" + " AND ".join(f"a.tool <> '{t}'" for t in NON_HELPER_TOOLS) + "))"

# a version is current when no version replaces it
_CURRENT = "NOT EXISTS { MATCH (:Version)-[:REPLACES]->(%s) }"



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

# A choice is live under a current version when a PART_OF path reaches it from that version and the
# version drops neither the choice nor any choice on the path. It is found one link at a time: start
# from the version, then repeat LIVE_STEP on the choices just found until nothing new turns up.
LIVE_STEP = (
    "MATCH (c:Choice)-[:PART_OF]->(p) WHERE p.id IN $frontier "
    "AND NOT EXISTS { MATCH (:Version {id: $v})-[:DROPS]->(c) } "
    "RETURN DISTINCT c.id AS id, c.title AS title, p.id AS parent ORDER BY id, parent")

NON_LIVE_CHOICES = (
    "MATCH (c:Choice) WHERE NOT c.id IN $live RETURN c.id AS id, c.title AS title ORDER BY id")

# the choices a version drops, and then (DROPPED_STEP, one link at a time) every choice nested under one
DROPS_OF = (
    "MATCH (u:Version {id: $v})-[:DROPS]->(d:Choice) "
    "RETURN d.id AS id, d.title AS title, u.id AS parent ORDER BY id")

DROPPED_STEP = (
    "MATCH (c:Choice)-[:PART_OF]->(p:Choice) WHERE p.id IN $frontier "
    "RETURN DISTINCT c.id AS id, c.title AS title, p.id AS parent ORDER BY id, parent")

# the versions back from the current ones, one REPLACES link at a time
REPLACES_STEP = (
    "MATCH (n:Version)-[:REPLACES]->(o:Version) WHERE n.id IN $frontier "
    "RETURN DISTINCT o.id AS id, o.id AS title, n.id AS parent ORDER BY id, parent")

WORKS = (
    f"MATCH (a:Agent) WHERE {NOT_CREW} OPTIONAL MATCH (a)-[:TOOK]->(w:Work) "
    "OPTIONAL MATCH (w)-[:SERVES]->(c:Choice) "
    "RETURN a.id AS agent, a.name AS agent_name, a.tool AS tool, w.id AS work, w.title AS work_title, "
    "c.id AS choice, c.title AS choice_title ORDER BY agent, work, choice")

STOPS = (
    f"MATCH (a:Agent)-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) WHERE NOT c.id IN $live AND {NOT_CREW} "
    "RETURN a.id AS agent, w.id AS work, c.id AS choice ORDER BY agent, work, choice")

CARRY_ON = (
    f"MATCH (a:Agent)-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) WHERE c.id IN $live AND {NOT_CREW} "
    "RETURN a.id AS agent, w.id AS work, c.id AS choice ORDER BY agent, work, choice")

# warning (a), in two reads and no path search: the files that work for a choice that is not live
# changed, and for each live Work and file it changed, one row per Agent, Work and file
FILES_OF_NON_LIVE = (
    "MATCH (dw:Work)-[:SERVES]->(dc:Choice) WHERE NOT dc.id IN $live "
    "MATCH (dw)-[:CHANGED]->(f:File) WITH f, dc, dw ORDER BY f.id, dc.id, dw.id "
    "RETURN f.id AS file_id, collect(DISTINCT [dc.id, dw.id, dw.title]) AS dropped ORDER BY file_id")

FILES_OF_LIVE = (
    f"MATCH (a:Agent)-[:TOOK]->(w:Work)-[:SERVES]->(lc:Choice) WHERE lc.id IN $live AND {NOT_CREW} "
    "MATCH (w)-[:CHANGED]->(f:File) "
    "RETURN a.id AS agent, w.id AS work, lc.id AS choice, f.id AS file_id, f.path AS file "
    "ORDER BY agent, work, file_id")

# warning (b): the choices that NEED any of the given choices, one link only; run again on what it finds
NEEDS_STEP = (
    "MATCH (x:Choice)-[:NEEDS]->(y:Choice) WHERE y.id IN $frontier "
    "RETURN DISTINCT x.id AS id, x.title AS title, y.id AS parent ORDER BY id, parent")

HEARD = (
    f"MATCH (a:Agent) WHERE {NOT_CREW} "
    "OPTIONAL MATCH (a)-[:HEARD]->(h:Heard)-[:OF]->(:Version {id: $v}) "
    "RETURN a.id AS agent, count(h) > 0 AS heard, max(h.at) AS at ORDER BY agent")

READ_QUERIES = {
    "current_versions": CURRENT_VERSIONS, "version": VERSION, "live_step": LIVE_STEP,
    "non_live_choices": NON_LIVE_CHOICES, "drops_of": DROPS_OF, "dropped_step": DROPPED_STEP,
    "replaces_step": REPLACES_STEP, "works": WORKS, "stops": STOPS, "carry_on": CARRY_ON,
    "files_of_non_live": FILES_OF_NON_LIVE, "files_of_live": FILES_OF_LIVE, "needs_step": NEEDS_STEP,
    "heard": HEARD,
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


def _spread(conn, step: str, params: dict, roots: list[str], first: str | None = None):
    """Spread one link at a time: run the one-link query on the choices just found until nothing new
    turns up. Returns ({id: {"title", "parent"}} for everything found, how many times a query ran).
    Each item keeps the parent it was first found through (nearest first, ties broken by ids), so the
    shortest path is rebuilt from the parents; a path never has to be listed."""
    found: dict[str, dict] = {}
    runs = 0
    if first is not None:
        for r in run(conn, first, params):
            found.setdefault(r["id"], {"title": r["title"], "parent": r["parent"]})
        runs += 1
        frontier = sorted(found)
    else:
        frontier = sorted(roots)
    seen = set(roots) | set(found)
    while frontier and runs < MAX_NEEDS_STEPS:
        new: dict[str, dict] = {}
        for r in run(conn, step, {**params, "frontier": frontier}):
            if r["id"] not in seen and r["id"] not in new:
                new[r["id"]] = {"title": r["title"], "parent": r["parent"]}
        runs += 1
        seen.update(new)
        found.update(new)
        frontier = sorted(new)
    return found, runs


def live_under(conn, version_id: str) -> tuple[dict[str, dict], int]:
    """The choices live under one version: {id: {"title", "parent"}} and how many queries ran."""
    return _spread(conn, LIVE_STEP, {"v": version_id}, [version_id])


def live_choices(conn, spreads: dict | None = None) -> list[dict]:
    """One row per choice and current version it is live under; `top` says it is part of the version itself."""
    rows = []
    if spreads is None:
        spreads = {v["id"]: live_under(conn, v["id"])[0] for v in current_versions(conn)}
    for version, found in spreads.items():
        rows += [{"id": c, "title": f["title"], "version": version, "top": f["parent"] == version}
                 for c, f in found.items()]
    return sorted(rows, key=lambda r: (r["id"], r["version"]))


def dropped_under(conn, version_id: str) -> dict[str, dict]:
    """The choices a version drops and every choice nested under one: {id: {"title", "parent"}}."""
    return _spread(conn, DROPPED_STEP, {"v": version_id}, [], first=DROPS_OF)[0]


def dropped_choices(conn, version_id: str, live: list[str] | None = None) -> list[dict]:
    """The choices the version drops that are not live after it (one still part of a kept choice stays out)."""
    gone = set(_live_ids(conn) if live is None else live)
    return [{"id": c, "title": f["title"]} for c, f in sorted(dropped_under(conn, version_id).items())
            if c not in gone]


def _live_ids(conn) -> list[str]:
    return sorted({r["id"] for r in live_choices(conn)})


def stops(conn, live: list[str] | None = None) -> list[dict]:
    return run(conn, STOPS, {"live": _live_ids(conn) if live is None else live})


def carry_on(conn, live: list[str] | None = None) -> list[dict]:
    return run(conn, CARRY_ON, {"live": _live_ids(conn) if live is None else live})


def _dropped_in_order(dropped: list) -> list:
    """The `[choice, work, title]` triples `collect` gathers, by choice then work: a collected list has no
    order of its own, and the page's in-memory engine and Relate's differ (the JS copy sorts the same way)."""
    return sorted(dropped, key=lambda d: (d[0], d[1]))


def warnings_shared_file(conn, live: list[str] | None = None) -> list[dict]:
    """Live Works that changed a file a Work for a choice that is not live also changed: one row per
    Agent, Work and file, with the non-live choices and Works that changed it."""
    live = _live_ids(conn) if live is None else live
    non = {r["file_id"]: _dropped_in_order(r["dropped"]) for r in run(conn, FILES_OF_NON_LIVE, {"live": live})}
    rows = []
    for r in run(conn, FILES_OF_LIVE, {"live": live}):
        dropped = [d for d in non.get(r["file_id"], []) if d[1] != r["work"]]
        if dropped:
            rows.append({**r, "dropped": dropped})
    return rows


def needs_reach(conn, start: list[str]) -> tuple[dict[str, dict], int]:
    """Spread against NEEDS one link at a time from the given choices.

    Returns {choice id: {"title", "parent"}} for every choice that needs, through any number of
    links, one of the start choices (`parent` is the choice it needs first, on a shortest chain,
    ties broken by ids), and how many times the one-link query ran.
    """
    return _spread(conn, NEEDS_STEP, {}, sorted(start))


def warnings_needs(conn, live: list[str] | None = None) -> list[dict]:
    """Live choices that need a choice that is not live: {choice, needed, via}."""
    live = _live_ids(conn) if live is None else live
    nonlive = [r["id"] for r in run(conn, NON_LIVE_CHOICES, {"live": live})]
    found, _ = needs_reach(conn, nonlive)
    out = []
    for c in sorted(found):
        if c in live:
            via, cur = [], c
            while cur in found:
                cur = found[cur]["parent"]
                via.append(cur)
            out.append({"choice": c, "needed": via[-1], "via": via[:-1]})
    return out


def heard(conn, version_id: str) -> list[dict]:
    return run(conn, HEARD, {"v": version_id})


def _key(path: dict) -> tuple:
    """Shortest first; ties broken by item ids, so the answer is the same every time."""
    return len(path["links"]), [i["id"] for i in path["items"]]


def _item(id_: str, kind: str, name: str | None) -> dict:
    return {"id": id_, "kind": kind, "name": name or id_}


def _link(link: str, from_id: str, to_id: str) -> dict:
    return {"link": link, "from": from_id, "to": to_id}


def _up(found: dict, start: str) -> list[str]:
    """start, its parent, that one's parent, ... up to the root a spread began from."""
    ids = [start]
    while ids[-1] in found:
        ids.append(found[ids[-1]]["parent"])
    return ids


def _part_of_path(ids: list[str], titles: dict) -> dict:
    """The path c, ..., version, each link in its real direction."""
    items = [_item(i, "Choice", titles.get(i)) for i in ids[:-1]] + [_item(ids[-1], "Version", None)]
    return {"items": items, "links": [_link("PART_OF", ids[i], ids[i + 1]) for i in range(len(ids) - 1)]}


def _drop_path(ids: list[str], titles: dict) -> dict:
    """The path version, DROPS, choice, ..., c from ids [c, ..., d, version]."""
    ids = ids[::-1]
    items = [_item(ids[0], "Version", None)] + [_item(i, "Choice", titles.get(i)) for i in ids[1:]]
    return {"items": items, "links": [_link("DROPS", ids[0], ids[1])]
            + [_link("PART_OF", ids[i + 1], ids[i]) for i in range(1, len(ids) - 1)]}


class _Fates:
    """For choices that are not live: which version dropped each, or left it out, and the path back.

    Walks the REPLACES history from the current versions one link at a time. A version's drop counts
    only if the choice was not live under that version; a choice that was live under it and is gone
    from the newer version was left out of that newer version.
    """

    def __init__(self, conn, current: list[str], first: str, titles: dict, live: dict[str, dict]):
        self.conn, self.titles = conn, titles
        self.runs = 0
        self.live = dict(live)  # version -> {choice: {"title", "parent"}}; filled in as the walk needs it
        self.drops: dict[str, dict] = {}
        entries = []
        for cv in current:
            parents, n = _spread(conn, REPLACES_STEP, {}, [cv])
            self.runs += n
            for u in [cv] + sorted(parents):
                ids = _up(parents, u)[::-1]  # cv, ..., u
                entries.append((cv != first, len(ids) - 1, ids))
        self.entries = sorted(entries)
        self.cache: dict[str, dict | None] = {}

    def _live(self, u: str) -> dict:
        if u not in self.live:
            self.live[u] = live_under(self.conn, u)[0]
        return self.live[u]

    def _repeated(self, u: str, choice: str) -> bool:
        """The draft repeats the drops of the version it replaces; those belong to that version."""
        return u == DRAFT_ID and any(len(e[2]) == 2 and e[2][0] == DRAFT_ID and choice in self._drops(e[2][1])
                                     for e in self.entries)

    def _drops(self, u: str) -> dict:
        if u not in self.drops:
            self.drops[u] = dropped_under(self.conn, u)
        return self.drops[u]

    def of(self, choice: str) -> dict | None:
        if choice not in self.cache:
            self.cache[choice] = self._find(choice)
        return self.cache[choice]

    def _find(self, choice: str) -> dict | None:
        for _, k, ids in self.entries:
            u = ids[-1]
            chain_items = [_item(v, "Version", None) for v in ids]
            chain_links = [_link("REPLACES", ids[i], ids[i + 1]) for i in range(k)]
            if choice in self._live(u):
                if k == 0:
                    continue
                best = _part_of_path(_up(self._live(u), choice), self.titles)
                return {"kind": "left out", "version": ids[k - 1],
                        "items": chain_items + best["items"][::-1][1:],
                        "links": chain_links + best["links"][::-1]}
            if choice in self._drops(u) and not self._repeated(u, choice):
                best = _drop_path(_up(self._drops(u), choice), self.titles)
                return {"kind": "dropped", "version": u,
                        "items": chain_items + best["items"][1:], "links": chain_links + best["links"]}
        return None

    def info(self, choice: str) -> dict:
        f = self.of(choice)
        return {"kind": f["kind"], "version": f["version"]} if f else {"kind": "none", "version": None}


def _join(head: dict | None, items: list[dict], links: list[dict]) -> dict | None:
    if head is None:
        return None
    return {"items": head["items"] + items, "links": head["links"] + links}


class SortingChanged(Exception):
    """The store changed under `sort_version` while it was reading, on every one of its tries
    (docs/sorting.md, "Reading while the store changes")."""


SORT_TRIES = 3


def _got(found: dict, key, what: str):
    """`found[key]`, or `SortingChanged` when the id was not read (it arrived after the read that lists it)."""
    try:
        return found[key]
    except KeyError:
        raise SortingChanged(f"{what} {key!r} arrived while the sorting was reading") from None


def sort_version(conn, version_id: str) -> dict:
    """The whole sorting for one current version: each Agent's answer, why, Works, heard, path.

    It asks many questions one after the other, and a live read-only connection sees each commit of
    `up` as it lands, so the questions can be answered from different moments. An answer that does
    not hold together (an id one question gave that another did not read, or the current versions
    changed meanwhile) is read again, up to `SORT_TRIES` times; then `SortingChanged`."""
    last = None
    for _ in range(SORT_TRIES):
        try:
            return _sort_version_once(conn, version_id)
        except SortingChanged as e:
            last = e
        except KeyError as e:  # an id a later question gave that an earlier one never read
            last = SortingChanged(f"an id was not read while the sorting was reading: {e}")
    raise last


def _sort_version_once(conn, version_id: str) -> dict:
    info = run(conn, VERSION, {"v": version_id})
    if not info:
        raise ValueError(f"no version {version_id!r}")
    if not info[0]["current"]:
        raise ValueError(f"version {version_id!r} is replaced, so it is not current")
    version = {k: info[0][k] for k in ("id", "sentence", "at", "signer", "idea")}
    current = current_versions(conn)
    cur_ids = [v["id"] for v in current]
    if version_id not in cur_ids:
        raise SortingChanged(f"version {version_id!r} stopped being current while the sorting was reading")
    spreads = {}
    live_runs = 0
    for v in cur_ids:
        spreads[v], n = live_under(conn, v)
        live_runs += n
    live_rows = live_choices(conn, spreads)
    live = sorted({r["id"] for r in live_rows})
    dropped = dropped_choices(conn, version_id, live)
    nonlive = {r["id"]: r["title"] for r in run(conn, NON_LIVE_CHOICES, {"live": live})}
    titles = dict(nonlive)
    titles.update({r["id"]: r["title"] for r in live_rows})

    # every Agent with each Work it took (a Work taken by several Agents is listed under each)
    agents: dict[str, dict] = {}
    works: dict[tuple[str, str], dict] = {}
    work_titles: dict[str, str] = {}
    for r in run(conn, WORKS):
        ag = agents.setdefault(r["agent"], {"id": r["agent"], "name": r["agent_name"], "tool": r["tool"],
                                            "works": []})
        if r["work"] is None:
            continue
        work_titles[r["work"]] = r["work_title"]
        w = works.get((r["agent"], r["work"]))
        if w is None:
            w = works[(r["agent"], r["work"])] = {"id": r["work"], "title": r["work_title"], "choices": [],
                                                  "answer": None, "why": []}
            ag["works"].append(w)
        if r["choice"] is not None:
            w["choices"].append({"id": r["choice"], "title": r["choice_title"]})

    stop_rows = run(conn, STOPS, {"live": live})
    carry_rows = run(conn, CARRY_ON, {"live": live})
    non_files = {r["file_id"]: _dropped_in_order(r["dropped"]) for r in run(conn, FILES_OF_NON_LIVE, {"live": live})}
    file_rows = [r for r in run(conn, FILES_OF_LIVE, {"live": live}) if r["file_id"] in non_files]
    reach, needs_runs = needs_reach(conn, sorted(nonlive))
    needs_rows = [r for r in carry_rows if r["choice"] in reach]

    # how each choice that is not live went out, and the paths back from the current versions
    fates = _Fates(conn, cur_ids, version_id, titles, spreads)
    need_fate = {r["choice"] for r in stop_rows}
    for r in file_rows:
        need_fate.update(d[0] for d in non_files[r["file_id"]])
    for r in needs_rows:
        cur = r["choice"]
        while cur in reach:
            cur = reach[cur]["parent"]
        need_fate.add(cur)

    paths: dict[str, dict[str, list[dict]]] = {}  # agent -> answer -> candidate paths
    seen_why: set[tuple] = set()

    def note(answer: str, agent: str, work: str, why: dict | None, path: dict | None) -> None:
        w = _got(works, (agent, work), "the Work")
        if w["answer"] is None or SERIOUS[answer] > SERIOUS[w["answer"]]:
            w["answer"] = answer
        if why is not None:
            key = (agent, work, answer, why["way"], why.get("choice"), why.get("needed"), why.get("file"))
            if key not in seen_why:
                seen_why.add(key)
                w["why"].append({"answer": answer, **why})
        if path is not None:
            paths.setdefault(agent, {}).setdefault(answer, []).append(path)

    def tail(agent: str, work: str, choice: str) -> tuple[list[dict], list[dict]]:
        return ([_item(work, "Work", _got(work_titles, work, "the Work")),
                 _item(agent, "Agent", _got(agents, agent, "the Agent")["name"])],
                [_link("SERVES", work, choice), _link("TOOK", agent, work)])

    for r in stop_rows:
        f = fates.of(r["choice"])
        wi, wl = tail(r["agent"], r["work"], r["choice"])
        note("stop", r["agent"], r["work"],
             {"way": "dropped choice", "choice": r["choice"], "choice_title": _got(titles, r["choice"], "the Choice"),
              "fate": fates.info(r["choice"])}, _join(f, wi, wl))

    info_cache: dict[str, dict] = {}

    def info(choice: str) -> dict:
        if choice not in info_cache:
            info_cache[choice] = fates.info(choice)
        return info_cache[choice]

    file_pairs: dict[str, list[tuple]] = {}
    for r in file_rows:
        fid = r["file_id"]
        if fid not in file_pairs:
            far = 10 ** 6
            file_pairs[fid] = sorted(((len(fates.of(d[0])["links"]) if fates.of(d[0]) else far), d[0], d[1], d[2])
                                     for d in non_files[fid])
        pairs = [p for p in file_pairs[fid] if p[2] != r["work"]]
        if not pairs:
            continue
        _, dc, dw, dwt = pairs[0]
        head = fates.of(dc)
        path = None
        if head is not None:
            path = _join(head, [_item(dw, "Work", dwt), _item(fid, "File", r["file"]),
                                _item(r["work"], "Work", _got(work_titles, r["work"], "the Work")),
                                _item(r["agent"], "Agent", _got(agents, r["agent"], "the Agent")["name"])],
                         [_link("SERVES", dw, dc), _link("CHANGED", dw, fid),
                          _link("CHANGED", r["work"], fid), _link("TOOK", r["agent"], r["work"])])
        dropped_list = [{"choice": p[1], "title": _got(titles, p[1], "the Choice"), "work": p[3], "fate": info(p[1])}
                        for p in sorted(pairs, key=lambda p: p[1])]
        note("warning", r["agent"], r["work"],
             {"way": "shared file", "file": r["file"], "dropped": dropped_list}, path)

    for r in needs_rows:
        chain, cur = [], r["choice"]
        while cur in reach:
            cur = reach[cur]["parent"]
            chain.append(cur)
        end = chain[-1]
        head = fates.of(end)
        path = None
        if head is not None:
            mids = chain[:-1][::-1]  # from the needed choice back toward this one
            ids = [end] + mids + [r["choice"]]
            items = [_item(c, "Choice", titles.get(c)) for c in ids[1:]]
            links = [_link("NEEDS", ids[i + 1], ids[i]) for i in range(len(ids) - 1)]
            wi, wl = tail(r["agent"], r["work"], r["choice"])
            path = _join(head, items + wi, links + wl)
        note("warning", r["agent"], r["work"],
             {"way": "needs", "choice": r["choice"], "choice_title": _got(titles, r["choice"], "the Choice"), "needed": end,
              "needed_title": _got(titles, end, "the Choice"), "through": len(chain) - 1, "fate": fates.info(end)}, path)

    for r in carry_rows:
        under = sorted((v for v in cur_ids if r["choice"] in spreads[v]),
                       key=lambda v: (v != version_id, len(_up(spreads[v], r["choice"])), v))
        path = None
        if under:
            best = _part_of_path(_up(spreads[under[0]], r["choice"]), titles)
            wi, wl = tail(r["agent"], r["work"], r["choice"])
            path = {"items": best["items"][::-1] + wi, "links": best["links"][::-1] + wl}
        note("carry on", r["agent"], r["work"], None, path)

    hear = {r["agent"]: r for r in heard(conn, version_id)}
    out = []
    for ag in sorted((a for a in agents.values() if a["works"]), key=lambda a: a["id"]):
        answers = [w["answer"] for w in ag["works"] if w["answer"]]
        answer = max(answers, key=SERIOUS.get) if answers else None
        why = []
        if answer:
            for w in ag["works"]:
                for entry in w["why"]:
                    if entry["answer"] == answer and entry not in why:
                        why.append(entry)
        path = None
        if answer and paths.get(ag["id"], {}).get(answer):
            path = min(paths[ag["id"]][answer], key=_key)
        h = hear.get(ag["id"], {"heard": False, "at": None})
        out.append({"id": ag["id"], "name": ag["name"], "tool": ag["tool"], "answer": answer,
                    "why": why, "works": ag["works"], "heard": bool(h["heard"]),
                    "heard_at": h["at"] if h["heard"] else None, "path": path,
                    "path_missing": bool(answer in ("stop", "warning") and path is None)})
    coverage = {"with_work": len(out), "sorted": sum(1 for a in out if a["answer"]),
                "heard": sum(1 for a in out if a["heard"])}
    if [v["id"] for v in current_versions(conn)] != cur_ids:
        raise SortingChanged("the current versions changed while the sorting was reading")
    return {"version": version, "current_versions": current, "fork": len(current) > 1, "dropped": dropped,
            "agents": out, "coverage": coverage, "needs_runs": needs_runs, "live_runs": live_runs,
            "history_runs": fates.runs}


def _roll_back(conn) -> None:
    try:
        conn.rollback()
    finally:
        conn.autocommit = True


def what_if(conn, current_id: str, sentence: str, drop_ids: list[str]) -> dict:
    """The sorting for a draft that replaces the current version and drops the named choices.

    The draft takes only the choices of `current_id` itself (those with a PART_OF path to it that
    it does not drop), never another current version's. It is written inside one batch of changes
    that is always rolled back, so the store is the same afterwards.
    """
    if not isinstance(sentence, str) or not sentence.strip():
        raise ValueError("the draft needs a sentence")
    cur = run(conn, VERSION, {"v": current_id})
    if not cur or not cur[0]["current"]:
        raise ValueError(f"{current_id!r} is not a current version")
    own = {r["id"]: r for r in live_choices(conn) if r["version"] == current_id}
    unknown = [d for d in drop_ids if d not in own]
    if unknown:
        raise ValueError(f"not a part of the current version: {', '.join(unknown)}")
    stay = [c["id"] for c in own.values() if c["top"] and c["id"] not in drop_ids]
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
        # the draft repeats every DROPS link the version has, so a draft that drops nothing new answers as it does
        conn.execute("MATCH (d:Version {id: $d}), (c:Version {id: $c})-[:DROPS]->(x:Choice) "
                     "CREATE (d)-[:DROPS]->(x)", {"d": DRAFT_ID, "c": current_id})
        conn.execute("MATCH (d:Version {id: $d}) UNWIND $ids AS cid MATCH (c:Choice {id: cid}) "
                     "CREATE (d)-[:DROPS]->(c)", {"d": DRAFT_ID, "ids": list(drop_ids)})
        result = sort_version(conn, DRAFT_ID)
    finally:
        _roll_back(conn)
    result["draft"] = True
    result["dropped"] = [{"id": d, "title": own[d]["title"]} for d in sorted(drop_ids)]
    return result
