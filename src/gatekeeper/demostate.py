"""Can we demo right now? The reads (docs/demo-check.md): for each step of an idea's current demo,
its state, what changed under it since it was last run, and what a draft cut would break.

Read-only. The graph is read through any Relate connection (an embedded read-only one, or the
page server's `ReadOnlyConnection`) with named Cypher queries, one link at a time as `sorting.py`
does; the change log is read from the copy's `changes.jsonl` (`labels.read_log`), in causal order
(`records.saw`), so two copies holding the same records give the same answer. File modification
times are read only when a project folder is given. Every answer is a plain dict.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from . import changes, demo, labels, sorting
from .records import saw

BROKEN = "broken by a cut"
NEVER_RUN = "never run"
WORKED = "worked"
RUN_AGAIN = "run it again"
STATES = (BROKEN, RUN_AGAIN, NEVER_RUN, WORKED)

# what no answer can see; the page, the command and docs/demo-check.md show these lines word for word
CANNOT_SEE = (
    "Edits to recorded files made on other laptops.",
    "Files no task recorded: no `claim`, Codex or OpenCode helpers, and Bash edits that Claude Code "
    "did not report.",
    "Code a part depends on that is not recorded under it.",
    "Whether the demo really still works.",
    "A file's time can move for a checkout or a rebase, which errs towards \"run it again\".",
)
FILE_TIME_SOURCE = "on this laptop, by the file's modification time"
LOG_SOURCE = "the change log"

IDEAS = "MATCH (i:Idea) RETURN i.id AS id, i.title AS title ORDER BY id"

IDEA_VERSIONS = (
    "MATCH (v:Version)-[:OF]->(:Idea {id: $i}) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(v) } "
    "RETURN v.id AS id ORDER BY id")

DEMO_FACTS = (
    "MATCH (d:Demo {id: $d}) OPTIONAL MATCH (d)-[:SIGNED_BY]->(p:Person) "
    "RETURN d.id AS id, d.at AS at, d.deadline AS deadline, d.order AS ord, p.name AS signer")

DEMO_STEPS = (
    "MATCH (s:DemoStep)-[:STEP_OF]->(:Demo {id: $d}) OPTIONAL MATCH (s)-[:SHOWS]->(c:Choice) "
    "RETURN s.id AS id, s.title AS text, c.id AS part, c.title AS part_title ORDER BY id, part")

RUNS = (
    "MATCH (r:Run)-[:OF]->(s:DemoStep) WHERE s.id IN $steps OPTIONAL MATCH (r)-[:SIGNED_BY]->(p:Person) "
    "RETURN r.id AS id, r.at AS at, s.id AS step, p.name AS signer ORDER BY id")

# nested under a part: the sorting's own one-link read (PART_OF pointing in from other choices)
NESTED_STEP = sorting.DROPPED_STEP

# the parts a part needs, one link at a time (the sorting's NEEDS_STEP reads the other way)
NEEDS_OUT = (
    "MATCH (x:Choice)-[:NEEDS]->(y:Choice) WHERE x.id IN $frontier "
    "RETURN DISTINCT y.id AS id, y.title AS title, x.id AS parent ORDER BY id, parent")

# the part a part is nested under, one link at a time (to find which part was cut)
UP_STEP = (
    "MATCH (c:Choice)-[:PART_OF]->(p:Choice) WHERE c.id IN $frontier "
    "RETURN DISTINCT p.id AS id, p.title AS title, c.id AS parent ORDER BY id, parent")

DROPPED_BY = (
    "MATCH (v:Version)-[:DROPS]->(d:Choice) WHERE d.id IN $ids OPTIONAL MATCH (v)-[:SIGNED_BY]->(p:Person) "
    "RETURN d.id AS part, v.id AS version, v.at AS at, p.name AS signer ORDER BY part, at, version")

PART_TITLES = "MATCH (c:Choice) WHERE c.id IN $ids RETURN c.id AS id, c.title AS title"

FILE_PATHS = "MATCH (f:File) WHERE f.id IN $ids RETURN f.id AS id, f.path AS path"

# the sorting's LIVE_STEP with the choices a draft would drop left out as well
LIVE_STEP_CUT = (
    "MATCH (c:Choice)-[:PART_OF]->(p) WHERE p.id IN $frontier "
    "AND NOT EXISTS { MATCH (:Version {id: $v})-[:DROPS]->(c) } AND NOT c.id IN $cut "
    "RETURN DISTINCT c.id AS id, c.title AS title, p.id AS parent ORDER BY id, parent")

READ_QUERIES = {
    "ideas": IDEAS, "idea_versions": IDEA_VERSIONS, "current_demos": demo.CURRENT_DEMOS,
    "demo_facts": DEMO_FACTS, "demo_steps": DEMO_STEPS, "runs": RUNS, "live_step": sorting.LIVE_STEP,
    "live_step_cut": LIVE_STEP_CUT, "nested_step": NESTED_STEP, "needs_out": NEEDS_OUT,
    "up_step": UP_STEP, "dropped_by": DROPPED_BY, "part_titles": PART_TITLES, "file_paths": FILE_PATHS,
}
_NAMES = {text: name for name, text in READ_QUERIES.items()}


class DemoStateError(ValueError):
    """A read that cannot be answered; the message says why in one plain line."""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Reader:
    """Runs statements on a connection and keeps each distinct one, with how often it ran, so a
    command can show the Cypher of every graph read it made. Callable, so the sorting's functions
    take it as their connection."""

    def __init__(self, conn):
        self.conn = conn
        self.ran: dict[str, int] = {}

    def __call__(self, statement: str, params: dict | None = None) -> list[dict]:
        self.ran[statement] = self.ran.get(statement, 0) + 1
        return sorting.run(self.conn, statement, params)

    def queries(self) -> list[dict]:
        """`[{"name", "cypher", "times"}]` in the order each first ran."""
        return [{"name": _NAMES.get(s, "query"), "cypher": s, "times": n} for s, n in self.ran.items()]


def _reader(conn) -> Reader:
    return conn if isinstance(conn, Reader) else Reader(conn)


def _epoch(text) -> float | None:
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _as_datetime(now) -> datetime:
    if now is None:
        now = utcnow()
    if isinstance(now, str):
        now = datetime.strptime(now, "%Y-%m-%dT%H:%M:%SZ")
    return now if now.tzinfo else now.replace(tzinfo=timezone.utc)


def deadline_line(deadline: str | None, now) -> dict:
    """`{"at", "hours_left", "line"}`: the demo's deadline and the hours left to it from `now`
    (negative when it has passed); `at` and `hours_left` are None when there is no deadline."""
    if not deadline:
        return {"at": None, "hours_left": None, "line": "No deadline is set for this demo."}
    due = _epoch(deadline)
    if due is None:
        return {"at": deadline, "hours_left": None, "line": f"Deadline {deadline} (not a time I can read)."}
    hours = round((due - _as_datetime(now).timestamp()) / 3600, 1)
    line = (f"Deadline {deadline}: {hours:g} hours left." if hours >= 0
            else f"Deadline {deadline}: passed {-hours:g} hours ago.")
    return {"at": deadline, "hours_left": hours, "line": line}


# ---- the graph -----------------------------------------------------------------------------

def _reach(reader: Reader, query: str, roots, extra=()) -> dict[str, dict]:
    """Spread one link at a time from the roots with a one-link query (`$frontier`), like the
    sorting's `_spread`, and also along `extra` (from, to) pairs a draft would add. Returns
    {id: {"title", "parent"}} for everything reached, each through the parent it was first found by."""
    out: dict[str, list[str]] = {}
    for a, b in extra:
        out.setdefault(a, []).append(b)
    found: dict[str, dict] = {}
    seen = set(roots)
    frontier = sorted(seen)
    while frontier:
        new: dict[str, dict] = {}
        for r in sorting.run(reader, query, {"frontier": frontier}):
            if r["id"] not in seen and r["id"] not in new:
                new[r["id"]] = {"title": r["title"], "parent": r["parent"]}
        for a in frontier:
            for b in sorted(out.get(a, ())):
                if b not in seen and b not in new:
                    new[b] = {"title": None, "parent": a}
        seen.update(new)
        found.update(new)
        frontier = sorted(new)
    return found


class _Graph:
    """The graph facts one answer needs, read once: the idea, its current demo, its steps, which
    parts are live and what each step has under it."""

    def __init__(self, conn, idea: str | None = None):
        self.reader = _reader(conn)
        self.titles: dict[str, str] = {}
        self.idea = self._idea(idea)
        self.versions = [r["id"] for r in self.reader(IDEA_VERSIONS, {"i": self.idea["id"]})]
        rows = self.reader(demo.CURRENT_DEMOS, {"i": self.idea["id"]})
        demo_id = demo.pick_current(rows)
        if demo_id is None:
            raise DemoStateError(f"idea {self.idea['id']} has no demo: no demo steps have been signed for it")
        self.demo = self.reader(DEMO_FACTS, {"d": demo_id})[0]
        self.steps = self._steps(demo_id)
        self.live = self._live()

    def _idea(self, idea):
        ideas = self.reader(IDEAS)
        if idea is not None:
            for i in ideas:
                if i["id"] == idea:
                    return i
            raise DemoStateError(f"there is no idea {idea} in this copy")
        if not ideas:
            raise DemoStateError("this copy has no idea yet")
        if len(ideas) > 1:
            raise DemoStateError("this copy has more than one idea (" + ", ".join(i["id"] for i in ideas)
                                 + "): give --idea ID")
        return ideas[0]

    def _steps(self, demo_id: str) -> list[dict]:
        by_id: dict[str, dict] = {}
        for r in self.reader(DEMO_STEPS, {"d": demo_id}):
            s = by_id.setdefault(r["id"], {"id": r["id"], "text": r["text"], "parts": []})
            if r["part"] is not None:
                s["parts"].append({"id": r["part"], "title": r["part_title"]})
                self.titles[r["part"]] = r["part_title"]
        try:
            order = [i for i in json.loads(self.demo["ord"] or "[]") if i in by_id]
        except (TypeError, ValueError):
            order = []
        order += sorted(i for i in by_id if i not in order)
        return [{**by_id[i], "number": n} for n, i in enumerate(order, 1)]

    def _live(self, cut=(), adds=()) -> dict[str, str]:
        """{part id: title} of every part live under a current version of the idea (as the sorting
        finds them), less what `cut` would drop, plus parts `adds` would make."""
        live: dict[str, str] = {}
        for v in self.versions:
            if cut:
                found, _ = sorting._spread(self.reader, LIVE_STEP_CUT, {"v": v, "cut": sorted(cut)}, [v])
            else:
                found, _ = sorting.live_under(self.reader, v)
            live.update({c: f["title"] for c, f in found.items()})
        live.update({a: a for a in adds})
        self.titles.update({c: t for c, t in live.items() if t})
        return live

    def title(self, part: str) -> str:
        if part not in self.titles:
            for r in self.reader(PART_TITLES, {"ids": [part]}):
                self.titles[r["id"]] = r["title"]
        return self.titles.get(part) or part

    def part(self, part: str) -> dict:
        return {"id": part, "title": self.title(part)}

    def under(self, step: dict) -> list[dict]:
        """Everything under a step, exactly: its parts; the parts nested under them (PART_OF
        pointing in, any depth); the parts they need (NEEDS outward, any depth); and the parts
        nested under those. Never up to a version. Each is {"id", "title", "how"}."""
        parts = [p["id"] for p in step["parts"]]
        nested, _ = sorting._spread(self.reader, NESTED_STEP, {}, parts)
        base = set(parts) | set(nested)
        needed = {c: f for c, f in _reach(self.reader, NEEDS_OUT, sorted(base)).items() if c not in base}
        below, _ = sorting._spread(self.reader, NESTED_STEP, {}, sorted(needed))
        rows = [(p, "part", self.title(p)) for p in parts]
        for how, found in (("nested under a part", nested), ("needed", needed),
                           ("nested under a needed part", below)):
            for c, f in sorted(found.items()):
                if c in {r[0] for r in rows}:
                    continue
                if f["title"]:
                    self.titles[c] = f["title"]
                rows.append((c, how, self.title(c)))
        return [{"id": i, "title": t, "how": h} for i, h, t in rows]

    def breaks(self, step: dict, live: dict[str, str], extra_needs=()) -> list[dict]:
        """Why the step is broken against this set of live parts, or []: one of its parts is not
        live, or one of its parts needs (any depth) a part that is not live. Each reason is
        `{"part", "needed", "via"}` (ids; `needed` None when the part itself is not live; `via`
        the parts between)."""
        parts = [p["id"] for p in step["parts"]]
        reasons = [{"part": p, "needed": None, "via": []} for p in parts if p not in live]
        found = _reach(self.reader, NEEDS_OUT, parts, extra_needs)
        for y in sorted(found):
            if y in live:
                continue
            chain, cur = [], found[y]["parent"]
            while cur in found:
                chain.append(cur)
                cur = found[cur]["parent"]
            if any(c not in live for c in chain):
                continue  # an earlier part on the way is already the first one not live
            reasons.append({"part": cur, "needed": y, "via": chain[::-1]})
            if found[y]["title"]:
                self.titles[y] = found[y]["title"]
        return sorted(reasons, key=lambda r: (r["part"], r["needed"] or ""))

    def cut_of(self, part: str, cut=None) -> dict:
        """Which part was cut to take `part` out, and by which signed version: the part itself or
        the nearest part it is nested under that a version drops (or, for a draft, that `cut` names)."""
        up, _ = sorting._spread(self.reader, UP_STEP, {}, [part])
        chain = self._by_distance(part, up)
        if cut is not None:
            hit = next((c for c in chain if c in cut), None)
            return {"cut_part": self.part(hit) if hit else None, "nested": bool(hit and hit != part),
                    "version": None}
        rows = self.reader(DROPPED_BY, {"ids": chain})
        for c in chain:
            mine = [r for r in rows if r["part"] == c]
            if mine:
                first = min(mine, key=lambda r: (r["at"] or "", r["version"]))
                return {"cut_part": self.part(c), "nested": c != part,
                        "version": {"id": first["version"], "signer": first["signer"], "at": first["at"]}}
        return {"cut_part": None, "nested": False, "version": None}

    def _by_distance(self, part: str, up: dict) -> list[str]:
        def depth(c):
            n = 0
            while c in up:
                c, n = up[c]["parent"], n + 1
            return n
        return [part] + sorted(up, key=lambda c: (depth(c), c))

    def reason_text(self, r: dict, cut_info: dict) -> dict:
        culprit = r["needed"] or r["part"]
        out = {"part": self.part(r["part"]), "needed": self.part(r["needed"]) if r["needed"] else None,
               "via": [self.part(v) for v in r["via"]], **cut_info}
        out["culprit"] = self.part(culprit)
        return out


# ---- the change log ------------------------------------------------------------------------

def _order(rec: dict) -> tuple:
    return rec["copy"], rec["seq"]


class _Log:
    """What the accepted records say that the reads need, read once from the log's entries."""

    def __init__(self, entries: list[dict]):
        self.runs: dict[str, dict] = {}  # run id -> the record that wrote it
        self.serves: list[tuple[str, str, dict]] = []  # (work, part, record)
        self.changed: list[tuple[str, str, dict]] = []  # (work, file, record)
        self.took: dict[str, tuple[tuple, str]] = {}  # work -> (record order, agent) of the first TOOK
        self.versions: list[tuple[dict, changes.Statement]] = []
        for e in entries:
            if e["kind"] not in labels._TAKEN:
                continue
            rec = e["record"]
            act = rec["action"]
            match act.get("action"):
                case "add_link":
                    link, a, b = act["link"], act["from_id"], act["to_id"]
                    if link == "SERVES":
                        self.serves.append((a, b, rec))
                    elif link == "CHANGED":
                        self.changed.append((a, b, rec))
                    elif link == "TOOK":
                        if b not in self.took or (_order(rec), a) < self.took[b]:
                            self.took[b] = (_order(rec), a)
                case "change_of_mind":
                    try:
                        self.versions.append((rec, changes.parse_statement(act["statement"])))
                    except changes.ChangeError:
                        continue
                case "person_statement":
                    try:
                        st = demo.parse_statement(act["statement"])
                    except changes.ChangeError:
                        continue
                    if isinstance(st, demo.DemoRun):
                        self.runs.setdefault(st.run, rec)

    def agent_of(self, work: str, rec: dict) -> str:
        return self.took[work][1] if work in self.took else rec["helper"]


def _changes_since(graph: _Graph, log: _Log, run_rec: dict, under: set[str], titles) -> tuple[list[dict], set[str]]:
    """The items of the change log that the run's record had not seen and that sit under the step:
    new work, a file a task touched for the first time, a signed change. Returns them with the ids
    of the works under the step (for the file times)."""
    works = {w for w, p, _ in log.serves if p in under}
    items: list[dict] = []
    first_new: dict[str, tuple] = {}
    for w, p, rec in log.serves:
        if p in under and not saw(run_rec, rec):
            if w not in first_new or _order(rec) < _order(first_new[w][1]):
                first_new[w] = (p, rec)
    for w, (p, rec) in sorted(first_new.items()):
        items.append({"kind": "new work", "source": LOG_SOURCE, "work": w, "part": graph.part(p),
                      "who": log.agent_of(w, rec), "at": rec["at"]})
    for w, f, rec in log.changed:
        if w in works and not saw(run_rec, rec):
            items.append({"kind": "new file", "source": LOG_SOURCE, "work": w, "file_id": f,
                          "who": log.agent_of(w, rec), "at": rec["at"]})
    for rec, st in log.versions:
        if saw(run_rec, rec):
            continue
        base = {"source": LOG_SOURCE, "version": st.version, "who": st.person, "at": rec["at"]}
        for g in sorted(st.goes):
            if g in under:
                items.append({"kind": "part dropped", **base, "part": graph.part(g)})
        for a in st.adds:
            if a.parent in under:
                items.append({"kind": "part added", **base, "part": {"id": a.id, "title": a.title},
                              "parent": graph.part(a.parent)})
        for n in st.needs:
            if n.part in under:
                items.append({"kind": "need added", **base, "part": graph.part(n.part),
                              "needed": graph.part(n.needs)})
    return sorted(items, key=lambda i: (i["at"], i["kind"], json.dumps(i, sort_keys=True))), works


def _file_times(graph: _Graph, log: _Log, works: set[str], flagged: set[str], run_at: str, project) -> tuple[list[dict], list[str]]:
    """Files recorded under the step (and not already named as a new file) whose modification time
    in the project folder is later than the run: (items, paths that are not on this laptop)."""
    ids = sorted({f for w, f, _ in log.changed if w in works} - flagged)
    if not ids:
        return [], []
    paths = {r["id"]: r["path"] for r in graph.reader(FILE_PATHS, {"ids": ids})}
    root = Path(project).resolve()
    run_epoch = _epoch(run_at)
    items, missing = [], []
    for f in ids:
        path = paths.get(f)
        if path is None:
            continue
        try:
            target = (root / path).resolve()
            target.relative_to(root)
            mtime = target.stat().st_mtime
        except (OSError, ValueError):
            missing.append(path)
            continue
        if run_epoch is not None and mtime > run_epoch:
            items.append({"kind": "file changed on this laptop", "source": FILE_TIME_SOURCE, "file": path,
                          "at": _iso(mtime)})
    return sorted(items, key=lambda i: (i["at"], i["file"])), sorted(missing)


# ---- the steps now -------------------------------------------------------------------------

def demo_state(conn, changes_path, idea: str | None = None, now=None, project=None) -> dict:
    """The answer to "can we demo right now?" for an idea's current demo (`docs/demo-check.md`).

    `conn` is a Relate connection (or a `Reader`), `changes_path` the copy's `changes.jsonl` (read
    after the graph, without opening the copy), `now` the clock (a datetime or a UTC time as text;
    the real time when None), `project` the repo's main working folder, or None to leave the file
    times out. Returns `{"idea", "demo", "deadline", "steps", "cannot_see", "queries",
    "other_sources", "project"}`; each step is `{"number", "id", "text", "parts", "state", "rank",
    "reasons", "run", "changes", "under", "files_missing"}` and the steps come broken ones first,
    then the rest in the demo's order."""
    graph = _Graph(conn, idea)
    reader = graph.reader
    step_ids = [s["id"] for s in graph.steps]
    newest: dict[str, dict] = {}
    for r in reader(RUNS, {"steps": step_ids}) if step_ids else []:
        if r["step"] not in newest or (r["at"] or "", r["id"]) > (newest[r["step"]]["at"] or "", newest[r["step"]]["id"]):
            newest[r["step"]] = r
    log = _Log(labels.read_log(changes_path))
    out = []
    for step in graph.steps:
        under = graph.under(step)
        ids = {u["id"] for u in under}
        answer = {"number": step["number"], "id": step["id"], "text": step["text"], "parts": step["parts"],
                  "reasons": [], "run": None, "changes": [], "under": under, "files_missing": []}
        broken = graph.breaks(step, graph.live)
        run = newest.get(step["id"])
        if run:
            answer["run"] = {"id": run["id"], "who": run["signer"], "at": run["at"]}
        if broken:
            answer["state"] = BROKEN
            answer["reasons"] = [graph.reason_text(r, graph.cut_of(r["needed"] or r["part"])) for r in broken]
        elif run is None:
            answer["state"] = NEVER_RUN
        else:
            run_rec = log.runs.get(run["id"])
            if run_rec is None:
                items, works = [{"kind": "no record", "source": LOG_SOURCE, "at": run["at"],
                                 "what": "the run's own record is not in this copy's change log, so what "
                                         "changed since cannot be told"}], set()
            else:
                items, works = _changes_since(graph, log, run_rec, ids, graph.titles)
                if project is not None:
                    flagged = {i["file_id"] for i in items if i["kind"] == "new file"}
                    times, answer["files_missing"] = _file_times(graph, log, works, flagged, run["at"], project)
                    items = sorted(items + times, key=lambda i: (i["at"], i["kind"]))
                paths = {r["id"]: r["path"] for r in reader(FILE_PATHS, {"ids": sorted(
                    {i["file_id"] for i in items if i["kind"] == "new file"})})} if any(
                        i["kind"] == "new file" for i in items) else {}
                for i in items:
                    if i["kind"] == "new file":
                        i["file"] = paths.get(i["file_id"], i["file_id"])
            answer["changes"] = items
            answer["state"] = RUN_AGAIN if items else WORKED
        answer["rank"] = 0 if answer["state"] == BROKEN else 1
        out.append(answer)
    out.sort(key=lambda a: (a["rank"], a["number"]))
    other = [f"{LOG_SOURCE} ({Path(changes_path).name}), in causal order: a record counts as new when the "
             "run's own record had not seen it"]
    if project is not None:
        other.append(f"file modification times in {project} ({FILE_TIME_SOURCE})")
    return {"idea": graph.idea, "demo": {"id": graph.demo["id"], "at": graph.demo["at"], "signer": graph.demo["signer"]},
            "deadline": deadline_line(graph.demo["deadline"], now), "steps": out,
            "cannot_see": list(CANNOT_SEE), "queries": reader.queries(), "other_sources": other,
            "project": str(project) if project is not None else None}


# ---- what a cut would break ----------------------------------------------------------------

def resolve_parts(graph: _Graph, wanted: list[str]) -> list[str]:
    """Part ids for ids or titles given: an id of a part live now, else the one live part with that
    title. `DemoStateError` for a name that is no live part, or a title that fits several."""
    out = []
    for w in wanted:
        if w in graph.live:
            out.append(w)
            continue
        hits = sorted(c for c, t in graph.live.items() if (t or "").casefold() == w.casefold())
        if not hits:
            raise DemoStateError(f"not a part of the current version: {w}")
        if len(hits) > 1:
            raise DemoStateError(f"{w!r} is the title of more than one part ({', '.join(hits)}): give the id")
        out.append(hits[0])
    return list(dict.fromkeys(out))


def cut_breaks(conn, idea: str | None = None, cut=(), adds=(), needs=()) -> dict:
    """Which current steps a draft that drops the parts `cut` (ids or titles) would break, and why.
    `adds` are ids of parts the draft adds (live), `needs` (part, needed part) pairs it adds. The
    draft is worked out from reads alone: the parts live after it are found with the sorting's live
    spread less the cut. A step already broken is `already_broken`, never broken by this cut.
    Returns `{"cut", "breaks", "already_broken", "unaffected", "queries"}`."""
    graph = _Graph(conn, idea)
    ids = resolve_parts(graph, list(cut))
    after = graph._live(cut=ids, adds=list(adds))
    extra = [tuple(n) for n in needs]
    breaks, already = [], []
    for step in graph.steps:
        brief = {"number": step["number"], "id": step["id"], "text": step["text"], "parts": step["parts"]}
        if graph.breaks(step, graph.live):
            already.append(brief)
            continue
        reasons = graph.breaks(step, after, extra)
        if reasons:
            breaks.append({**brief, "reasons": [
                graph.reason_text(r, graph.cut_of(r["needed"] or r["part"], cut=set(ids))) for r in reasons]})
    return {"cut": [graph.part(c) for c in ids], "breaks": breaks, "already_broken": already,
            "unaffected": len(graph.steps) - len(breaks) - len(already), "queries": graph.reader.queries()}
