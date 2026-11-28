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

# a choice is live under a current version when a PART_OF path reaches it from that version and the
# version drops neither the choice nor any choice on the path; one row per choice and version.
# The queries below take the live ids as $live.
LIVE_CHOICES = (
    f"MATCH (cv:Version) WHERE {_CURRENT % 'cv'} "
    "MATCH lp = (cv)<-[:PART_OF*1..]-(ch:Choice) "
    "WHERE NOT EXISTS { MATCH (cv)-[:DROPS]->(x:Choice) WHERE x IN nodes(lp) } "
    "RETURN DISTINCT ch.id AS id, ch.title AS title, cv.id AS version, "
    "EXISTS { MATCH (ch)-[:PART_OF]->(cv) } AS top ORDER BY id, version")

NON_LIVE_CHOICES = (
    "MATCH (c:Choice) WHERE NOT c.id IN $live RETURN c.id AS id, c.title AS title ORDER BY id")

DROPPED_CHOICES = (
    "MATCH (:Version {id: $v})-[:DROPS]->(:Choice)<-[:PART_OF*0..]-(c:Choice) "
    "RETURN DISTINCT c.id AS id, c.title AS title ORDER BY id")

WORKS = (
    "MATCH (a:Agent) OPTIONAL MATCH (a)-[:TOOK]->(w:Work) "
    "OPTIONAL MATCH (w)-[:SERVES]->(c:Choice) "
    "RETURN a.id AS agent, a.name AS agent_name, a.tool AS tool, w.id AS work, w.title AS work_title, "
    "c.id AS choice, c.title AS choice_title ORDER BY agent, work, choice")

STOPS = (
    "MATCH (a:Agent)-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) WHERE NOT c.id IN $live "
    "RETURN a.id AS agent, w.id AS work, c.id AS choice ORDER BY agent, work, choice")

CARRY_ON = (
    "MATCH (a:Agent)-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) WHERE c.id IN $live "
    "RETURN a.id AS agent, w.id AS work, c.id AS choice ORDER BY agent, work, choice")

# warning (a), in two reads and no path search: the files that work for a choice that is not live
# changed, and for each live Work and file it changed, one row per Agent, Work and file
FILES_OF_NON_LIVE = (
    "MATCH (dw:Work)-[:SERVES]->(dc:Choice) WHERE NOT dc.id IN $live "
    "MATCH (dw)-[:CHANGED]->(f:File) "
    "RETURN f.id AS file_id, collect(DISTINCT [dc.id, dw.id, dw.title]) AS dropped ORDER BY file_id")

FILES_OF_LIVE = (
    "MATCH (a:Agent)-[:TOOK]->(w:Work)-[:SERVES]->(lc:Choice) WHERE lc.id IN $live "
    "MATCH (w)-[:CHANGED]->(f:File) "
    "RETURN a.id AS agent, w.id AS work, lc.id AS choice, f.id AS file_id, f.path AS file "
    "ORDER BY agent, work, file_id")

# warning (b): the choices that NEED any of the given choices, one link only; run again on what it finds
NEEDS_STEP = (
    "MATCH (x:Choice)-[:NEEDS]->(y:Choice) WHERE y.id IN $frontier "
    "RETURN DISTINCT x.id AS id, x.title AS title, y.id AS needs ORDER BY id, needs")

# the versions back from each current version through REPLACES
CHAIN = (
    f"MATCH p = (cv:Version)-[:REPLACES*0..]->(u:Version) WHERE {_CURRENT % 'cv'} "
    "RETURN [n IN nodes(p) | n.id] AS ids ORDER BY ids")

# how a choice went out: the drops that reach it, and the versions it is part of
FATE_DROPS = (
    "MATCH p = (u:Version)-[:DROPS]->(:Choice)<-[:PART_OF*0..]-(c:Choice) "
    "WHERE c.id IN $ids AND u.id IN $versions "
    "RETURN c.id AS choice, u.id AS version, [n IN nodes(p) | n.id] AS ids ORDER BY choice, version")

FATE_PART_OF = (
    "MATCH p = (c:Choice)-[:PART_OF*1..]->(u:Version) "
    "WHERE c.id IN $ids AND u.id IN $versions "
    "RETURN c.id AS choice, u.id AS version, [n IN nodes(p) | n.id] AS ids ORDER BY choice, version")

HEARD = (
    "MATCH (a:Agent) "
    "OPTIONAL MATCH (a)-[:HEARD]->(h:Heard)-[:OF]->(:Version {id: $v}) "
    "RETURN a.id AS agent, count(h) > 0 AS heard, max(h.at) AS at ORDER BY agent")

READ_QUERIES = {
    "current_versions": CURRENT_VERSIONS, "version": VERSION, "live_choices": LIVE_CHOICES,
    "non_live_choices": NON_LIVE_CHOICES, "dropped_choices": DROPPED_CHOICES, "works": WORKS,
    "stops": STOPS, "carry_on": CARRY_ON, "files_of_non_live": FILES_OF_NON_LIVE, "files_of_live": FILES_OF_LIVE,
    "needs_step": NEEDS_STEP, "chain": CHAIN, "fate_drops": FATE_DROPS, "fate_part_of": FATE_PART_OF,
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


def live_choices(conn) -> list[dict]:
    return run(conn, LIVE_CHOICES)


def dropped_choices(conn, version_id: str) -> list[dict]:
    return run(conn, DROPPED_CHOICES, {"v": version_id})


def _live_ids(conn) -> list[str]:
    return sorted({r["id"] for r in live_choices(conn)})


def stops(conn, live: list[str] | None = None) -> list[dict]:
    return run(conn, STOPS, {"live": _live_ids(conn) if live is None else live})


def carry_on(conn, live: list[str] | None = None) -> list[dict]:
    return run(conn, CARRY_ON, {"live": _live_ids(conn) if live is None else live})


def warnings_shared_file(conn, live: list[str] | None = None) -> list[dict]:
    """Live Works that changed a file a Work for a choice that is not live also changed: one row per
    Agent, Work and file, with the non-live choices and Works that changed it."""
    live = _live_ids(conn) if live is None else live
    non = {r["file_id"]: r["dropped"] for r in run(conn, FILES_OF_NON_LIVE, {"live": live})}
    rows = []
    for r in run(conn, FILES_OF_LIVE, {"live": live}):
        dropped = [d for d in non.get(r["file_id"], []) if d[1] != r["work"]]
        if dropped:
            rows.append({**r, "dropped": dropped})
    return rows


def needs_reach(conn, start: list[str]) -> tuple[dict[str, dict], int]:
    """Spread against NEEDS one link at a time from the given choices.

    Returns {choice id: {"title", "needs"}} for every choice that needs, through any number of
    links, one of the start choices (`needs` is the choice it needs first, on a shortest chain,
    ties broken by ids), and how many times the one-link query ran.
    """
    seen = set(start)
    found: dict[str, dict] = {}
    frontier = sorted(start)
    runs = 0
    while frontier and runs < MAX_NEEDS_STEPS:
        rows = run(conn, NEEDS_STEP, {"frontier": frontier})
        runs += 1
        new: dict[str, dict] = {}
        for r in rows:
            if r["id"] not in seen and r["id"] not in new:
                new[r["id"]] = {"title": r["title"], "needs": r["needs"]}
        seen.update(new)
        found.update(new)
        frontier = sorted(new)
    return found, runs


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
                cur = found[cur]["needs"]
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


def _part_of_path(ids: list[str], titles: dict) -> dict:
    """The path c, ..., version of a PART_OF row, each link in its real direction."""
    items = [_item(i, "Choice", titles.get(i)) for i in ids[:-1]] + [_item(ids[-1], "Version", None)]
    return {"items": items, "links": [_link("PART_OF", ids[i], ids[i + 1]) for i in range(len(ids) - 1)]}


def _drop_path(ids: list[str], titles: dict) -> dict:
    """The path version, DROPS, choice, ..., c of a DROPS row."""
    items = [_item(ids[0], "Version", None)] + [_item(i, "Choice", titles.get(i)) for i in ids[1:]]
    return {"items": items, "links": [_link("DROPS", ids[0], ids[1])]
            + [_link("PART_OF", ids[i + 1], ids[i]) for i in range(1, len(ids) - 1)]}


class _Fates:
    """For choices that are not live: which version dropped each, or left it out, and the path back."""

    def __init__(self, conn, ids: list[str], chains: list[list[str]], first: str, titles: dict):
        versions = sorted({v for c in chains for v in c})
        params = {"ids": sorted(ids), "versions": versions}
        self.titles = titles
        self.drops: dict[tuple[str, str], list[list[str]]] = {}
        self.parts: dict[tuple[str, str], list[list[str]]] = {}
        if ids:
            for r in run(conn, FATE_DROPS, params):
                self.drops.setdefault((r["choice"], r["version"]), []).append(r["ids"])
            for r in run(conn, FATE_PART_OF, params):
                self.parts.setdefault((r["choice"], r["version"]), []).append(r["ids"])
        # every (current version, version back from it) on the chains, nearest first; V's own chain first
        self.entries = sorted(((c[0] != first, k, c[: k + 1]) for c in chains for k in range(len(c))),
                              key=lambda e: (e[0], e[1], e[2]))
        self.cache: dict[str, dict | None] = {}

    def of(self, choice: str) -> dict | None:
        if choice not in self.cache:
            self.cache[choice] = self._find(choice)
        return self.cache[choice]

    def _find(self, choice: str) -> dict | None:
        for _, k, ids in self.entries:
            u = ids[-1]
            chain_items = [_item(v, "Version", None) for v in ids]
            chain_links = [_link("REPLACES", ids[i], ids[i + 1]) for i in range(k)]
            drops = self.drops.get((choice, u))
            if drops:
                best = _drop_path(min(drops, key=lambda x: (len(x), x)), self.titles)
                return {"kind": "dropped", "version": u,
                        "items": chain_items + best["items"][1:], "links": chain_links + best["links"]}
            parts = self.parts.get((choice, u))
            if parts and k >= 1:
                best = _part_of_path(min(parts, key=lambda x: (len(x), x)), self.titles)
                return {"kind": "left out", "version": ids[k - 1],
                        "items": chain_items + best["items"][::-1][1:],
                        "links": chain_links + best["links"][::-1]}
        return None

    def info(self, choice: str) -> dict:
        f = self.of(choice)
        return {"kind": f["kind"], "version": f["version"]} if f else {"kind": "none", "version": None}


def _join(head: dict | None, items: list[dict], links: list[dict]) -> dict | None:
    if head is None:
        return None
    return {"items": head["items"] + items, "links": head["links"] + links}


def sort_version(conn, version_id: str) -> dict:
    """The whole sorting for one current version: each Agent's answer, why, Works, heard, path."""
    info = run(conn, VERSION, {"v": version_id})
    if not info:
        raise ValueError(f"no version {version_id!r}")
    if not info[0]["current"]:
        raise ValueError(f"version {version_id!r} is replaced, so it is not current")
    version = {k: info[0][k] for k in ("id", "sentence", "at", "signer", "idea")}
    current = current_versions(conn)
    dropped = dropped_choices(conn, version_id)

    live_rows = live_choices(conn)
    live = sorted({r["id"] for r in live_rows})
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
    non_files = {r["file_id"]: r["dropped"] for r in run(conn, FILES_OF_NON_LIVE, {"live": live})}
    file_rows = [r for r in run(conn, FILES_OF_LIVE, {"live": live}) if r["file_id"] in non_files]
    reach, needs_runs = needs_reach(conn, sorted(nonlive))
    needs_rows = [r for r in carry_rows if r["choice"] in reach]

    # how each choice that is not live went out, and the paths back from the current versions
    chains = [r["ids"] for r in run(conn, CHAIN)]
    need_fate = {r["choice"] for r in stop_rows}
    for r in file_rows:
        need_fate.update(d[0] for d in non_files[r["file_id"]])
    for r in needs_rows:
        cur = r["choice"]
        while cur in reach:
            cur = reach[cur]["needs"]
        need_fate.add(cur)
    fates = _Fates(conn, sorted(need_fate), chains, version_id, titles)
    carry_ids = sorted({r["choice"] for r in carry_rows})
    cur_ids = [v["id"] for v in current]
    up: dict[str, list[dict]] = {}
    if carry_ids:
        for r in run(conn, FATE_PART_OF, {"ids": carry_ids, "versions": cur_ids}):
            up.setdefault(r["choice"], []).append(r)

    paths: dict[str, dict[str, list[dict]]] = {}  # agent -> answer -> candidate paths
    seen_why: set[tuple] = set()

    def note(answer: str, agent: str, work: str, why: dict | None, path: dict | None) -> None:
        w = works[(agent, work)]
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
        return ([_item(work, "Work", work_titles[work]), _item(agent, "Agent", agents[agent]["name"])],
                [_link("SERVES", work, choice), _link("TOOK", agent, work)])

    for r in stop_rows:
        f = fates.of(r["choice"])
        wi, wl = tail(r["agent"], r["work"], r["choice"])
        note("stop", r["agent"], r["work"],
             {"way": "dropped choice", "choice": r["choice"], "choice_title": titles[r["choice"]],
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
                                _item(r["work"], "Work", work_titles[r["work"]]),
                                _item(r["agent"], "Agent", agents[r["agent"]]["name"])],
                         [_link("SERVES", dw, dc), _link("CHANGED", dw, fid),
                          _link("CHANGED", r["work"], fid), _link("TOOK", r["agent"], r["work"])])
        dropped_list = [{"choice": p[1], "title": titles[p[1]], "work": p[3], "fate": info(p[1])}
                        for p in sorted(pairs, key=lambda p: p[1])]
        note("warning", r["agent"], r["work"],
             {"way": "shared file", "file": r["file"], "dropped": dropped_list}, path)

    for r in needs_rows:
        chain, cur = [], r["choice"]
        while cur in reach:
            cur = reach[cur]["needs"]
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
             {"way": "needs", "choice": r["choice"], "choice_title": titles[r["choice"]], "needed": end,
              "needed_title": titles[end], "through": len(chain) - 1, "fate": fates.info(end)}, path)

    for r in carry_rows:
        cands = sorted(up.get(r["choice"], []), key=lambda x: (x["version"] != version_id, len(x["ids"]), x["ids"]))
        path = None
        if cands:
            best = _part_of_path(cands[0]["ids"], titles)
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
    return {"version": version, "current_versions": current, "fork": len(current) > 1, "dropped": dropped,
            "agents": out, "coverage": coverage, "needs_runs": needs_runs}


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
        raise ValueError(f"not a choice of the current version: {', '.join(unknown)}")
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
        conn.execute("MATCH (d:Version {id: $d}) UNWIND $ids AS cid MATCH (c:Choice {id: cid}) "
                     "CREATE (d)-[:DROPS]->(c)", {"d": DRAFT_ID, "ids": list(drop_ids)})
        result = sort_version(conn, DRAFT_ID)
    finally:
        _roll_back(conn)
    result["draft"] = True
    return result
