"""Can we demo right now? The reads (docs/demo-check.md): for each step of an idea's current demo,
its state, what changed under it since it was last run, and what a draft cut would break.

Read-only. The graph is read through any Relate connection (an embedded read-only one, or the
page server's `ReadOnlyConnection`) with named Cypher queries, one link at a time as `sorting.py`
does; the change log is read from the copy's `changes.jsonl` (`labels.read_log`), in causal order
(`records.saw`), so two copies holding the same records give the same answer. File modification
times are read only when a project folder is given. Every answer is a plain dict.
"""

import hashlib
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from . import changes, demo, demotests, event, labels, sorting
from .records import saw

BROKEN = "broken by a cut"
NEVER_RUN = "never run"
WORKED = "worked"
RUN_AGAIN = "run it again"
STATES = (BROKEN, RUN_AGAIN, NEVER_RUN, WORKED)
TEST_FAILED = "broken (test failed)"   # only with the demo tests on (docs/demo-check.md): rank 0, like BROKEN

# what no answer can see; the page, the command and docs/demo-check.md show these lines word for word
# stand-in words (picks page)
CANNOT_SEE = (
    "Edits to recorded files made on other laptops.",
    "Working folders of the project that this laptop's git does not list (for example a worktree on another laptop).",
    "Files no task recorded: no `claim`, OpenCode helpers on a laptop without the plugin, and Bash edits that neither Claude "
    "Code reported nor git showed changed during a Codex helper's call.",
    "Code a part depends on that is not recorded under it.",
    "A NEEDS link added through a helper's slip is never named as a change since the run (a need "
    "added by a change is). A helper's link does still count for \"broken by a cut\".",
    "Whether the demo really still works.",
    "A file's time can move for a checkout or a rebase, which errs towards \"run it again\".",
)
# what a test result cannot say; with the tests on the answer carries these lines word for word
TESTS_CANNOT_SEE = (
    "A test says what its command returned on that laptop's checkout at that commit, and no more: it is only as "
    "good as the test.",
    "A result from another laptop was run on that laptop's checkout, which this laptop cannot see.",
    "Uncommitted work, and work in a commit whose files no task recorded under the step, does not mark a step "
    "to test again.",
    "A program on a laptop that can reach that laptop's All-Nighter can record a result it did not get, as for "
    "every helper record.",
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

# the current event's deadline (docs/event-check.md): the Event no Event replaces (`event.CURRENT_EVENTS`,
# newest `at` on a fork), then its deadline and the page's own words for it
EVENT_DEADLINE = (
    "MATCH (e:Event {id: $e}) RETURN e.id AS id, e.name AS name, e.deadline AS deadline, "
    "e.deadline_words AS words")

TEST_RUNS = (
    "MATCH (t:TestRun)-[:OF]->(s:DemoStep) WHERE s.id IN $steps "
    "RETURN t.id AS id, s.id AS step, t.at AS at, t.result AS result, t.commit AS commit, t.dirty AS dirty, "
    "t.seconds AS seconds, t.exit_code AS exit_code, t.output AS output ORDER BY id")

PART_TITLES = "MATCH (c:Choice) WHERE c.id IN $ids RETURN c.id AS id, c.title AS title"

FILE_PATHS = "MATCH (f:File) WHERE f.id IN $ids RETURN f.id AS id, f.path AS path"

WORK_TITLES = "MATCH (w:Work) WHERE w.id IN $ids RETURN w.id AS id, w.title AS title"

AGENT_NAMES = "MATCH (a:Agent) WHERE a.id IN $ids RETURN a.id AS id, a.name AS name"

# said where a name is in neither the graph read nor the change log (never a bare id as if it were a name)
NOT_READ = "(name not read yet)"

# the sorting's LIVE_STEP with the choices a draft would drop left out as well
LIVE_STEP_CUT = (
    "MATCH (c:Choice)-[:PART_OF]->(p) WHERE p.id IN $frontier "
    "AND NOT EXISTS { MATCH (:Version {id: $v})-[:DROPS]->(c) } AND NOT c.id IN $cut "
    "RETURN DISTINCT c.id AS id, c.title AS title, p.id AS parent ORDER BY id, parent")

# the one-link reads that carry a `parent` column: a Reader asks each part once
ONE_LINK = (NESTED_STEP, NEEDS_OUT, UP_STEP)

READ_QUERIES = {
    "current_events": event.CURRENT_EVENTS, "event_deadline": EVENT_DEADLINE,
    "ideas": IDEAS, "idea_versions": IDEA_VERSIONS, "current_demos": demo.CURRENT_DEMOS,
    "demo_facts": DEMO_FACTS, "demo_steps": DEMO_STEPS, "runs": RUNS, "live_step": sorting.LIVE_STEP,
    "live_step_cut": LIVE_STEP_CUT, "nested_step": NESTED_STEP, "needs_out": NEEDS_OUT,
    "up_step": UP_STEP, "dropped_by": DROPPED_BY, "part_titles": PART_TITLES, "file_paths": FILE_PATHS,
    "work_titles": WORK_TITLES, "agent_names": AGENT_NAMES, "test_runs": TEST_RUNS,
}
_NAMES = {text: name for name, text in READ_QUERIES.items()}


class DemoStateError(ValueError):
    """A read that cannot be answered; the message says why in one plain line."""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Reader:
    """Runs statements on a connection and keeps each distinct one, with how often it ran, so a
    command can show the Cypher of every graph read it made. Callable, so the sorting's functions
    take it as their connection. One Reader is for one answer: a statement asked again with the same
    parameters is answered from what it read the first time, so a read runs once (the page server
    pays a round trip for each) and the state and a cut read from the same view of the graph."""

    def __init__(self, conn):
        self.conn = conn
        self.ran: dict[str, int] = {}
        self.reads = 0
        self._seen: dict[tuple, list[dict]] = {}
        self._nodes: dict[str, dict[str, list[dict]]] = {}

    def __call__(self, statement: str, params: dict | None = None) -> list[dict]:
        if statement in ONE_LINK and set(params or {}) == {"frontier"}:
            return self._links(statement, params["frontier"])
        key = (statement, json.dumps(params or {}, sort_keys=True, default=str))
        if key not in self._seen:
            self._run(statement, params)
            self._seen[key] = self._last
        return [dict(r) for r in self._seen[key]]

    def _run(self, statement: str, params: dict | None) -> None:
        self.ran[statement] = self.ran.get(statement, 0) + 1
        self.reads += 1
        self._last = sorting.run(self.conn, statement, params)

    def _links(self, statement: str, frontier: list[str]) -> list[dict]:
        """A one-link read on a frontier asks only about the parts it has not asked about yet; each
        part's links are read once, whichever step or spread asks."""
        known = self._nodes.setdefault(statement, {})
        missing = [f for f in frontier if f not in known]
        if missing:
            self._run(statement, {"frontier": missing})
            for f in missing:
                known[f] = []
            for r in self._last:
                known[r["parent"]].append(r)
        rows = {(r["id"], r["parent"]): r for f in frontier for r in known[f]}
        return [dict(rows[k]) for k in sorted(rows)]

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


def _span(minutes: float) -> str:
    """A length of time as people say it: under a minute, whole minutes under an hour, else hours."""
    if minutes < 1:
        return "less than a minute"
    m = round(minutes)
    if m < 60:
        return f"{m} minute" + ("" if m == 1 else "s")
    h = round(minutes / 60, 1)
    return f"{h:g} " + ("hour" if h == 1 else "hours")


def deadline_line(deadline: str | None, now, event: dict | None = None) -> dict:
    """`{"at", "hours_left", "minutes_left", "seconds_left", "passed", "span", "line", "source",
    "words"}`: the deadline and the time left to it from `now`. The deadline is the current event's
    when the copy has one (`event` is `{"deadline", "words"}` from `event_deadline`; `source` is
    "event" and `words` the page's own words, and the line says them: "Deadline Dec 11, 2026 @
    6:00pm PST (2026-12-12T02:00:00Z): 326.5 hours left."); only when no event is signed is it the
    demo's own `deadline` (`source` "demo"); with neither the line is "No deadline is set." and
    `source` and `words` are None. `seconds_left` is exact and negative once the
    deadline has passed; `passed` says whether it has (`seconds_left < 0`, so at the very second it
    is not yet passed); `span` is the length of time in words ("less than a minute", "5 minutes",
    "2.5 hours"), the same words whether it is left or ago, and `line` is the sentence made from them.
    The screen says `span` and `passed` as they are, so the command and the screen never differ.
    `hours_left` and `minutes_left` are rounded (to a tenth of an hour, to a minute), so they are 0
    for a while on either side of the deadline: use `passed` and `seconds_left` for which side it is
    on. All but `line`, `source` and `words` are None when there is no deadline or it cannot be read."""
    none = {"at": None, "hours_left": None, "minutes_left": None, "seconds_left": None, "passed": None,
            "span": None, "source": None, "words": None}
    source, words = None, None
    if event is not None:
        deadline, words, source = event.get("deadline"), event.get("words") or None, "event"
    elif deadline:
        source = "demo"
    if not deadline:
        return {**none, "line": "No deadline is set."}
    name = f"{words} ({deadline})" if words else deadline
    due = _epoch(deadline)
    if due is None:
        return {**none, "at": deadline, "source": source, "words": words,
                "line": f"Deadline {name} (not a time I can read)."}
    seconds = due - _as_datetime(now).timestamp()
    minutes = seconds / 60
    passed = seconds < 0
    span = _span(abs(minutes))
    line = f"Deadline {name}: passed {span} ago." if passed else f"Deadline {name}: {span} left."
    return {"at": deadline, "hours_left": round(minutes / 60, 1) or 0.0, "minutes_left": round(minutes),
            "seconds_left": round(seconds), "passed": passed, "span": span, "line": line,
            "source": source, "words": words}


def event_deadline(reader) -> dict | None:
    """The current event's `{"id", "name", "deadline", "words"}` (the deadline text is "" when the
    event has none), or None when the copy has no event. A copy whose graph has no Event gives None."""
    current = demo.pick_current(reader(event.CURRENT_EVENTS))
    if current is None:
        return None
    [row] = reader(EVENT_DEADLINE, {"e": current})
    return {"id": row["id"], "name": row["name"], "deadline": row["deadline"] or "",
            "words": row["words"] or ""}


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
            raise DemoStateError(f"idea {self.idea['id']} has no demo: no demo steps have been confirmed for it")
        self.demo = self.reader(DEMO_FACTS, {"d": demo_id})[0]
        self.steps = self._steps(demo_id)
        self._under: dict[str, list[dict]] = {}
        self._prefetched = False
        self._dropped: dict[tuple, dict] = {}
        self.top: set[str] = set()
        self.parent: dict[str, str] = {}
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
        finds them), less what `cut` would drop, plus parts `adds` would make. Without a cut it also
        notes which parts are parts of a version itself (`self.top`) and each part's parent."""
        live: dict[str, str] = {}
        top: set[str] = set()
        parent: dict[str, str] = {}
        for v in self.versions:
            if cut:
                found, _ = sorting._spread(self.reader, LIVE_STEP_CUT, {"v": v, "cut": sorted(cut)}, [v])
            else:
                found, _ = sorting.live_under(self.reader, v)
            live.update({c: f["title"] for c, f in found.items()})
            top.update(c for c, f in found.items() if f["parent"] == v)
            parent.update({c: f["parent"] for c, f in found.items()})
        live.update({a: a for a in adds})
        self.titles.update({c: t for c, t in live.items() if t})
        if not cut:
            self.top, self.parent = top, parent
        return live

    def title(self, part: str) -> str:
        if part not in self.titles:
            for r in self.reader(PART_TITLES, {"ids": [part]}):
                self.titles[r["id"]] = r["title"]
        return self.titles.get(part) or part

    def part(self, part: str) -> dict:
        return {"id": part, "title": self.title(part)}

    def under(self, step: dict) -> list[dict]:
        """Everything under a step, exactly: its parts, and every part reached from them by a link
        in, from a part to the parts nested under it (PART_OF pointing in, any depth), or out, from
        a part to the parts it needs (NEEDS, any depth), in any order and one link at a time. Never
        up to a version. Each is {"id", "title", "how"}: `part`, `nested under a part`, `needed` (through
        needs from a part, or from a part nested under one, of the step), `nested under a needed part`,
        or `needed by a part nested under a needed part` (a need the broken rule does not follow)."""
        if step["id"] not in self._under:
            if not self._prefetched:  # one spread from every step's parts: each part's links are read once
                self._prefetched = True
                every = {p["id"]: p for st in self.steps for p in st["parts"]}
                self._reach_under({"id": None, "parts": list(every.values())})
            self._under[step["id"]] = self._reach_under(step)
        return [{k: r[k] for k in ("id", "title", "how")} for r in self._under[step["id"]]]

    def _reach_under(self, step: dict) -> list[dict]:
        parts = [p["id"] for p in step["parts"]]
        rows = [{"id": p, "title": self.title(p), "how": "part", "parent": None} for p in parts]
        seen = set(parts)
        frontier = sorted(seen)
        how = {p: "part" for p in parts}
        while frontier:
            new: dict[str, dict] = {}
            for r in self.reader(NESTED_STEP, {"frontier": frontier}):
                if r["id"] not in seen and r["id"] not in new:
                    h = "nested under a part" if how[r["parent"]] in ("part", "nested under a part") \
                        else "nested under a needed part"
                    new[r["id"]] = {"id": r["id"], "title": r["title"], "how": h, "parent": r["parent"]}
            for r in self.reader(NEEDS_OUT, {"frontier": frontier}):
                if r["id"] not in seen and r["id"] not in new:
                    h = "needed" if how[r["parent"]] in ("part", "nested under a part", "needed") \
                        else "needed by a part nested under a needed part"
                    new[r["id"]] = {"id": r["id"], "title": r["title"], "how": h, "parent": r["parent"]}
            for c, f in new.items():
                how[c] = f["how"]
                if f["title"]:
                    self.titles[c] = f["title"]
                f["title"] = self.title(c)
            seen.update(new)
            rows += [new[c] for c in sorted(new)]
            frontier = sorted(new)
        return rows

    def breaks(self, step: dict, live: dict[str, str], extra_needs=()) -> list[dict]:
        """Why the step is broken against this set of live parts, or []: one of its parts, or a part
        nested under one at any depth, is not live, or one of those parts needs (any depth) a part
        that is not live. A part nested under a needed part is never a reason. Each reason is
        `{"part", "within", "needed", "via"}` (ids): `part` the step's own part, `within` the part
        nested under it that the reason is about (None when it is the step's own part), `needed` the
        part that is not live through a need (None when `part` or `within` itself is not live), `via`
        the parts between. A part is named once: not for what hangs under a part that is not live."""
        self.under(step)
        parts = [p["id"] for p in step["parts"]]
        nested_parent = {u["id"]: u["parent"] for u in self._under[step["id"]]
                         if u["how"] == "nested under a part"}

        def top_of(c):
            while c not in parts:
                c = nested_parent[c]
            return c

        def ancestors_live(c):
            while c in nested_parent:
                c = nested_parent[c]
                if c not in live:
                    return False
            return True

        reasons = [{"part": p, "within": None, "needed": None, "via": []} for p in parts if p not in live]
        for c in sorted(nested_parent):
            if c not in live and ancestors_live(c):
                reasons.append({"part": top_of(c), "within": c, "needed": None, "via": []})
        roots = parts + sorted(nested_parent)
        found = _reach(self.reader, NEEDS_OUT, roots, extra_needs)
        for y in sorted(found):
            if y in live:
                continue
            chain, cur = [], found[y]["parent"]
            while cur in found:
                chain.append(cur)
                cur = found[cur]["parent"]
            if any(c not in live for c in chain) or cur not in live or not ancestors_live(cur):
                continue  # an earlier part on the way is already the first one not live
            reasons.append({"part": top_of(cur), "within": cur if cur != top_of(cur) else None,
                            "needed": y, "via": chain[::-1]})
            if found[y]["title"]:
                self.titles[y] = found[y]["title"]
        return sorted(reasons, key=lambda r: (r["part"], r["within"] or "", r["needed"] or ""))

    def dropped_with(self, goes) -> dict[str, dict]:
        """The parts a version's `goes` takes out of the idea and where each stops being live:
        {part id: {"cut_part": id, "nested": bool}} for each part dropped and every part nested
        under one, at any depth (the sorting's dropped-under spread)."""
        key = tuple(sorted(goes))
        if key not in self._dropped:
            found, _ = sorting._spread(self.reader, NESTED_STEP, {}, list(key))
            out = {g: {"cut_part": g, "nested": False} for g in key}
            for c in sorted(found, key=lambda c: (self._depth(found, c), c)):
                if c not in out:
                    top = found[c]["parent"]
                    out[c] = {"cut_part": out[top]["cut_part"], "nested": True}
                if found[c]["title"]:
                    self.titles[c] = found[c]["title"]
            self._dropped[key] = out
        return self._dropped[key]

    @staticmethod
    def _depth(found: dict, c: str) -> int:
        n = 0
        while c in found:
            c, n = found[c]["parent"], n + 1
        return n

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
        culprit = r["needed"] or r["within"] or r["part"]
        out = {"part": self.part(r["part"]), "within": self.part(r["within"]) if r["within"] else None,
               "needed": self.part(r["needed"]) if r["needed"] else None,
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
        self.names: dict[str, str] = {}  # item id -> its name as the record that added it carries it
        self.tests: dict[str, dict] = {}  # test run id -> the record that added it
        self.test_links: dict[tuple[str, str], list[dict]] = {}  # (test run id, step id) -> records of its OF links
        for e in entries:
            if e["kind"] not in labels._TAKEN:
                continue
            rec = e["record"]
            act = rec["action"]
            match act.get("action"):
                case "add_item" | "add_if_absent":
                    self._name(act)
                    if act.get("kind") == demotests.KIND and act.get("item_id"):
                        self.tests.setdefault(act["item_id"], rec)
                case "add_link":
                    link, a, b = act["link"], act["from_id"], act["to_id"]
                    if link == "OF":
                        self.test_links.setdefault((a, b), []).append(rec)
                    elif link == "SERVES":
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

    def _name(self, act: dict) -> None:
        """A Work's title, an Agent's name or a File's path, from the record that added the item. A
        file made with `add_if_absent` has no id in the record: its id is the lowercase kind and the
        first 16 hex characters of the sha256 of its path (`actions.named_item_id`)."""
        field = {"Work": "title", "Agent": "name", "File": "path"}.get(act.get("kind"))
        value = (act.get("fields") or {}).get(field) if field else None
        if not isinstance(value, str) or not value:
            return
        item = act.get("item_id")
        if not item and act["kind"] == "File":
            item = "file-" + hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()[:16]
        if item:
            self.names.setdefault(item, value)

    def link_counts(self, test_id: str, step_id: str) -> bool:
        """Whether a TestRun counts as a result OF the step, for display: not when the log shows that
        every record that linked it came from another copy than the record that added it. When either
        record is not in this copy's log nothing shows the link to be foreign, so it counts."""
        add, links = self.tests.get(test_id), self.test_links.get((test_id, step_id))
        return add is None or not links or any(l["copy"] == add["copy"] for l in links)

    def is_own(self, test_id: str, step_id: str, copy_name: str) -> bool:
        """Whether this copy wrote both the record that added the TestRun and one that linked it OF the step."""
        add = self.tests.get(test_id)
        return (add is not None and add["copy"] == copy_name
                and any(l["copy"] == copy_name for l in self.test_links.get((test_id, step_id), [])))

    def agent_of(self, work: str) -> str | None:
        """The agent recorded as taking the work, or None: no TOOK link says who took it."""
        return self.took[work][1] if work in self.took else None


def _name_all(graph: _Graph, log: _Log, query: str, ids, key: str) -> dict[str, str | None]:
    """{id: name}: the name the graph read gives, else the one the change log's own record of the
    item carries (the graph read can be a moment behind the log), else None. One graph read for
    all the ids given, none when there are none."""
    ids = sorted({i for i in ids if i})
    out: dict[str, str | None] = {}
    if ids:
        for r in graph.reader(query, {"ids": ids}):
            if r.get(key):
                out[r["id"]] = r[key]
    return {i: out.get(i) or log.names.get(i) for i in ids}


def _version_changes(graph: _Graph, log: _Log, run_rec: dict, under: set[str]) -> list[dict]:
    """The signed changes (a Version) the record had not seen that drop a part under the step, add a
    part under its parts or add a need from a part under it."""
    items: list[dict] = []
    for rec, st in log.versions:
        if saw(run_rec, rec):
            continue
        base = {"source": LOG_SOURCE, "version": st.version, "who": st.person, "at": rec["at"]}
        dropped = graph.dropped_with(st.goes) if st.goes else {}
        for g in sorted(dropped):
            if g in under:
                items.append({"kind": "part dropped", **base, "part": graph.part(g),
                              "cut_part": graph.part(dropped[g]["cut_part"]), "nested": dropped[g]["nested"]})
        for a in st.adds:
            if a.parent in under:
                items.append({"kind": "part added", **base, "part": {"id": a.id, "title": a.title},
                              "parent": graph.part(a.parent)})
        for n in st.needs:
            if n.part in under:
                items.append({"kind": "need added", **base, "part": graph.part(n.part),
                              "needed": graph.part(n.needs)})
    return items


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
                      "who": log.agent_of(w), "recorded_through": rec["helper"], "at": rec["at"]})
    for w, f, rec in log.changed:
        if w in works and not saw(run_rec, rec):
            items.append({"kind": "new file", "source": LOG_SOURCE, "work": w, "file_id": f,
                          "who": log.agent_of(w), "recorded_through": rec["helper"], "at": rec["at"]})
    wanted = [i for i in items if i["kind"] in ("new work", "new file")]
    titles_of = _name_all(graph, log, WORK_TITLES, (i["work"] for i in wanted), "title")
    agents_of = _name_all(graph, log, AGENT_NAMES, (i["who"] for i in wanted), "name")
    for i in wanted:   # a name neither the graph nor the log has is None, never the id
        i["work_title"] = titles_of.get(i["work"])
        i["agent_name"] = agents_of.get(i["who"]) if i["who"] else None
    items += _version_changes(graph, log, run_rec, under)
    return sorted(items, key=lambda i: (i["at"], i["kind"], json.dumps(i, sort_keys=True))), works


def working_folders(project) -> list[Path]:
    """The project's main folder first, then every other working folder (git worktree) of its
    repo that this laptop lists, as `hooks.install` finds them. A File's path is relative to the
    working folder of the helper that touched it (`hooks.py`), so a path is looked for in each."""
    from . import hooks   # not at the top: the reads need nothing else from the hooks
    main = Path(project).resolve()
    return [main] + [f for f in hooks.worktrees(main) if f != main]


BORN_MARGIN = 5.0   # seconds: git writes a new worktree's files a moment after it makes the admin folder


def _worktree_born(folder: Path) -> float | None:
    """When git made a linked working folder (a worktree): the earliest of the creation time of its
    admin folder (`<main .git>/worktrees/<name>`, found from the `gitdir:` line of the folder's own
    `.git` file; where the system keeps a creation time, `st_birthtime`) and the modification times
    of the two files git writes there once, `gitdir` and `commondir`. (The admin folder's own
    modification time is not used: git moves it at every index write.) None for a folder whose
    `.git` is a folder (the main one), or when the admin folder cannot be found."""
    dot_git = folder / ".git"
    try:
        if not dot_git.is_file():
            return None
        first = dot_git.read_text(encoding="utf-8").strip().splitlines()[0]
        if not first.startswith("gitdir:"):
            return None
        admin = Path(first[len("gitdir:"):].strip())
        if not admin.is_absolute():
            admin = folder / admin
        admin = admin.resolve()
        times = []
        born = getattr(admin.stat(), "st_birthtime", None)
        if born is not None:
            times.append(born)
        for name in ("gitdir", "commondir"):
            try:
                times.append((admin / name).stat().st_mtime)
            except OSError:
                pass
        return min(times) if times else None
    except (OSError, ValueError, IndexError):
        return None


class _FileTimes:
    """One answer's look at the recorded files: each file id's path read once, each (working folder,
    path) looked up once however many steps record it, and each linked folder's birth read once.
    A file counts in the main folder (the first) when it is newer than the run, and in any other
    folder only when it is newer than both the run and the folder's own creation (plus a margin)."""

    def __init__(self, graph: _Graph, folders):
        self.graph, self.folders = graph, [Path(f) for f in folders]
        self.floor = {f: (None if i == 0 else _worktree_born(f)) for i, f in enumerate(self.folders)}
        self.paths: dict[str, str | None] = {}
        self.times: dict[tuple[Path, str], float | None] = {}
        self.lookups = 0   # stat calls made: one per folder and path, however many steps

    def path_of(self, ids) -> dict[str, str | None]:
        new = sorted(set(ids) - set(self.paths))
        if new:
            found = {r["id"]: r["path"] for r in self.graph.reader(FILE_PATHS, {"ids": new})}
            for i in new:
                self.paths[i] = found.get(i)
        return {i: self.paths[i] for i in ids}

    def mtime(self, root: Path, path: str) -> float | None:
        key = (root, path)
        if key not in self.times:
            self.lookups += 1
            try:
                target = (root / path).resolve()
                target.relative_to(root)
                self.times[key] = target.stat().st_mtime
            except (OSError, ValueError):
                self.times[key] = None
        return self.times[key]

    def newer(self, root: Path, mtime: float, run_epoch: float) -> bool:
        born = self.floor[root]
        return mtime > run_epoch and (born is None or mtime > born + BORN_MARGIN)


def _file_times(graph: _Graph, log: _Log, works: set[str], flagged: set[str], run_at: str, files: _FileTimes) -> tuple[list[dict], list[str]]:
    """Files recorded under the step (and not already named as a new file) whose modification time
    in any working folder of the project is later than the run (and, in a linked folder, than that
    folder's own creation): (items, paths that are in none of the folders). A file edited in two
    folders gives one item for each."""
    ids = sorted({f for w, f, _ in log.changed if w in works} - flagged)
    if not ids:
        return [], []
    paths = files.path_of(ids)
    run_epoch = _epoch(run_at)
    items, missing = [], []
    for f in ids:
        path = paths.get(f)
        if path is None:
            continue
        found = False
        for root in files.folders:
            mtime = files.mtime(root, path)
            if mtime is None:
                continue
            found = True
            if run_epoch is not None and files.newer(root, mtime, run_epoch):
                items.append({"kind": "file changed on this laptop", "source": FILE_TIME_SOURCE, "file": path,
                              "folder": str(root), "at": _iso(mtime), "run_at": run_at})
        if not found:
            missing.append(path)
    return sorted(items, key=lambda i: (i["at"], i["file"], i["folder"])), sorted(missing)


# ---- the demo tests ------------------------------------------------------------------------

_COMMIT = re.compile(r"\A[0-9a-fA-F]{4,64}\Z")
_TEST_COMMIT = re.compile(r"\A[0-9a-f]{4,64}\Z")
_TEST_EXIT = re.compile(r"\A-?[0-9]{1,4}\Z")
_TEST_SECONDS = re.compile(r"\A(?=[0-9.]{1,10}\Z)(?=.*[0-9])[0-9]*\.?[0-9]*\Z")
_TEST_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_TEST_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
TEST_AGAIN_KINDS = ("part dropped", "part added", "need added")   # the signed changes `_changes_since` reads
NO_TEST = "No test result yet."


def _hhmm(at) -> str:
    return at[11:16] if isinstance(at, str) and len(at) >= 16 and _epoch(at) is not None else "an unknown time"


def _test_fields(r: dict) -> dict | None:
    """A TestRun row read defensively (a record can hold any value in any field): None when it is not a
    result (`result` not text and one of the three words, or `at` not text), else its fields as text,
    each one that is not well formed read as empty (`docs/demo-check.md`, "Test results")."""
    def text(v):
        return v if isinstance(v, str) else None
    result, at = text(r.get("result")), text(r.get("at"))
    if result not in demotests.RESULTS or at is None or not isinstance(r.get("id"), str):
        return None
    commit, exit_code, seconds = text(r.get("commit")), text(r.get("exit_code")), text(r.get("seconds"))
    output = text(r.get("output")) or ""
    return {"result": result, "at": at,
            "commit": commit if commit is not None and _TEST_COMMIT.match(commit) else "",
            "dirty": r.get("dirty") == "yes",
            "seconds": seconds if seconds is not None and _TEST_SECONDS.match(seconds) else "",
            "exit_code": exit_code if exit_code is not None and _TEST_EXIT.match(exit_code) else "",
            "output": _TEST_CONTROL.sub("", _TEST_ANSI.sub("", output))}


def test_line(t: dict) -> str:
    """One plain sentence for a test result: "Test passed at 11:21 on commit 3f2a9c1 on jonathan's laptop."
    Times are UTC, as the other run times are said."""
    where = "outside git" if not t["commit"] else (f"on commit {t['short']}"
                                                   + (" with uncommitted changes" if t["dirty"] else ""))
    who = f"on {t['laptop']}'s laptop" if t["laptop"] else "on a laptop this copy cannot name"
    at = _hhmm(t["at"])
    if t["result"] == "timed out":
        after = f" after {t['seconds']} seconds" if t["seconds"] not in ("", None) else ""
        return f"Test timed out at {at}{after} {where} {who}."
    exit_code = f" (exit {t['exit_code']})" if t["result"] == "failed" and t["exit_code"] not in ("", None) else ""
    return f"Test {t['result']} at {at} {where} {who}{exit_code}."


def test_again_line(r: dict) -> str:
    """One reason to test again, as a line for people (the command and `./try` print it)."""
    kind = r["kind"]
    if kind == "work landed":
        return f"work landed in commit {r['commit_to'][:7]}: {', '.join(r['files'])}."
    if kind == "no record":
        return "the result's own record is not in this copy's change log, so what changed since cannot be told."
    by = f"(signed by {r['who']} at {_hhmm(r['at'])})"
    if kind == "part dropped":
        return f"version {r['version']} dropped {r['part']['title']} {by}."
    if kind == "part added":
        return f"version {r['version']} added {r['part']['title']} under {r['parent']['title']} {by}."
    return f"version {r['version']} added a need: {r['part']['title']} needs {r['needed']['title']} {by}."


def test_lines(s: dict) -> list[str]:
    """What the command and `./try` print under a step when the tests are on: its result line (or
    `No test result yet.`) and one `To test again:` line for each reason."""
    t = s.get("test")
    if t is None:
        return [NO_TEST]
    return [t["line"]] + [f"To test again: {test_again_line(r)}" for r in s.get("test_again") or []]


class _Git:
    """What a project's git says, each question asked once. Every answer is None, never an error,
    when there is no git, no such commit, or the folder is not a repository."""

    def __init__(self, project):
        self.project = str(project)
        self._seen: dict[tuple, str | None] = {}

    def _run(self, *args) -> str | None:
        key = args
        if key not in self._seen:
            try:
                done = subprocess.run(["git", "-C", self.project, *args], capture_output=True, text=True,
                                      timeout=15, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
                self._seen[key] = done.stdout if done.returncode == 0 else None
            except (OSError, subprocess.SubprocessError, ValueError):
                self._seen[key] = None
        return self._seen[key]

    def head(self) -> str | None:
        out = self._run("rev-parse", "--verify", "--quiet", "HEAD^{commit}")
        return out.strip() if out and out.strip() else None

    def head_time(self) -> str | None:
        out = self._run("show", "-s", "--format=%ct", "HEAD")
        try:
            return _iso(float(out.strip())) if out else None
        except ValueError:
            return None

    def full(self, commit: str) -> str | None:
        """The full id of a commit in this checkout's history, or None (unknown commit, no git)."""
        if not _COMMIT.match(commit or "") or self._run("cat-file", "-e", f"{commit}^{{commit}}") is None:
            return None
        out = self._run("rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}")
        return out.strip() if out and out.strip() else None

    def is_ancestor(self, a: str, b: str) -> bool:
        """True when commit `a` is in the history of `b` (both full ids); `a` is `b` itself too."""
        return self._run("merge-base", "--is-ancestor", a, b) is not None

    def changed(self, a: str, b: str) -> list[str]:
        out = self._run("diff", "--name-only", "-z", a, b)
        return sorted(p for p in (out or "").split("\0") if p)


class _Tests:
    """The test results of one answer: each step's TestRun rows, read once, shaped and compared."""

    def __init__(self, graph: _Graph, log: _Log, project):
        self.graph, self.log, self.project = graph, log, project
        self.git = _Git(project) if project is not None else None
        self.rows: dict[str, list[dict]] = {}
        ids = [s["id"] for s in graph.steps]
        for r in graph.reader(TEST_RUNS, {"steps": ids}) if ids else []:
            fields = _test_fields(r)
            if fields is not None and log.link_counts(r["id"], r["step"]):
                self.rows.setdefault(r["step"], []).append({"id": r["id"], "step": r["step"], **fields})
        self._paths: dict[str, str | None] = {}

    def newest(self, step_id: str, own: str | None = None) -> dict | None:
        """The newest result OF the step; with `own` (a copy name), only one this copy wrote and linked."""
        mine = [r for r in self.rows.get(step_id, []) if own is None or self.log.is_own(r["id"], step_id, own)]
        if not mine:
            return None
        r = max(mine, key=lambda r: (r["at"], r["id"]))
        rec = self.log.tests.get(r["id"])
        t = {"id": r["id"], "result": r["result"], "at": r["at"], "laptop": rec["copy"] if rec else None,
             "commit": r["commit"], "short": r["commit"][:7], "dirty": r["dirty"], "seconds": r["seconds"],
             "exit_code": r["exit_code"], "output": r["output"]}
        t["line"] = test_line(t)
        return t

    def _recorded_files(self, under: set[str]) -> dict[str, str]:
        """{path: file id} of the Files a Work under the step CHANGED, as recorded."""
        works = {w for w, p, _ in self.log.serves if p in under}
        ids = sorted({f for w, f, _ in self.log.changed if w in works})
        paths = _name_all(self.graph, self.log, FILE_PATHS, [i for i in ids if i not in self._paths], "path")
        self._paths.update(paths)
        return {self._paths[i]: i for i in ids if self._paths.get(i)}

    def again(self, t: dict, under: set[str]) -> list[dict]:
        """The reasons to test again since the result's own record."""
        rec = self.log.tests.get(t["id"])
        if rec is None:
            return [{"kind": "no record", "source": LOG_SOURCE, "at": t["at"],
                     "what": "the result's own record is not in this copy's change log, so what changed "
                             "since cannot be told"}]
        items = [i for i in _version_changes(self.graph, self.log, rec, under) if i["kind"] in TEST_AGAIN_KINDS]
        items.sort(key=lambda i: (i["at"], i["kind"], json.dumps(i, sort_keys=True)))
        landed = self._landed(t, under)
        return items + ([landed] if landed else [])

    def _landed(self, t: dict, under: set[str]) -> dict | None:
        if self.git is None or not t["commit"]:
            return None
        then, head = self.git.full(t["commit"]), self.git.head()
        if then is None or head is None or then == head or not self.git.is_ancestor(then, head):
            return None   # only a commit before HEAD in its history: a worktree or branch ahead gives no landed work
        recorded = self._recorded_files(under)
        files = [p for p in self.git.changed(then, head) if p in recorded]
        if not files:
            return None
        return {"kind": "work landed", "source": "this laptop's git history", "commit_from": t["commit"],
                "commit_to": head, "files": files, "at": self.git.head_time()}


def _tests_part(steps: list[dict]) -> dict:
    seen = [s["test"] for s in steps if s["test"] is not None]
    count = {r: sum(1 for t in seen if t["result"] == r) for r in demotests.RESULTS}
    return {"on": True,
            "line": f"{len(seen)} of {len(steps)} steps have a test result: {count['passed']} passed, "
                    f"{count['failed']} failed, {count['timed out']} timed out.",
            "to_test_again": sum(1 for s in steps if s["test_again"]),
            "cannot_see": list(TESTS_CANNOT_SEE)}


def runner_view(conn, changes_path, project, copy_name: str, idea: str | None = None) -> list[dict]:
    """What the laptop's runner needs to decide what to run again: for each current step in the demo's
    order `{"id", "number", "test", "test_again"}`, `test` the newest result THIS copy wrote (it
    wrote the record that added the TestRun and the one that linked it OF the step) or None, and `test_again` its reasons (with the project's git).
    Read-only."""
    graph = _Graph(conn, idea)
    log = _Log(labels.read_log(changes_path))
    tests = _Tests(graph, log, project)
    out = []
    for step in graph.steps:
        t = tests.newest(step["id"], copy_name)
        again = tests.again(t, {u["id"] for u in graph.under(step)}) if t else None
        out.append({"id": step["id"], "number": step["number"], "test": t, "test_again": again})
    return out


# ---- the steps now -------------------------------------------------------------------------

def demo_state(conn, changes_path, idea: str | None = None, now=None, project=None, tests: bool = False) -> dict:
    """The answer to "can we demo right now?" for an idea's current demo (`docs/demo-check.md`).

    `conn` is a Relate connection (or a `Reader`), `changes_path` the copy's `changes.jsonl` (read
    after the graph, without opening the copy), `now` the clock (a datetime or a UTC time as text;
    the real time when None), `project` the repo's main working folder, or None to leave the file
    times out (and the answer says this laptop's files were not compared). Returns `{"idea", "demo",
    "deadline", "steps", "files", "cannot_see", "queries", "reads", "other_sources", "project"}`; each
    step is `{"number", "id", "text", "parts", "state", "rank", "reasons", "run", "changes", "under",
    "files_missing", "worked_means"}` and the steps come broken ones first, then the rest in the
    demo's order. With `tests` (the switch `demo_tests`) each step also carries `test` and `test_again`,
    and the answer a `tests` part (docs/demo-check.md, "Test results"); without it nothing is added."""
    return _state(_Graph(conn, idea), changes_path, now, project, tests)


def _state(graph: _Graph, changes_path, now, project, tests: bool = False) -> dict:
    reader = graph.reader
    step_ids = [s["id"] for s in graph.steps]
    newest: dict[str, dict] = {}
    for r in reader(RUNS, {"steps": step_ids}) if step_ids else []:
        if r["step"] not in newest or (r["at"] or "", r["id"]) > (newest[r["step"]]["at"] or "", newest[r["step"]]["id"]):
            newest[r["step"]] = r
    log = _Log(labels.read_log(changes_path))
    folders = working_folders(project) if project is not None else []
    file_times = _FileTimes(graph, folders) if project is not None else None
    test_reads = _Tests(graph, log, project) if tests else None
    read = ("no new work and no file touched for the first time under this step, and, in the change log "
            "since the run, no change that drops a part under it, adds a part under its parts or "
            "adds a need from a part under it")
    worked_means = (f"{read}; and no recorded file under it newer than the run in the project's working "
                    f"folders on this laptop (in a linked working folder, newer than that folder's own "
                    f"creation too)" if project is not None else
                    f"{read} (this laptop's files were not compared)")
    out = []
    for step in graph.steps:
        under = graph.under(step)
        ids = {u["id"] for u in under}
        answer = {"number": step["number"], "id": step["id"], "text": step["text"], "parts": step["parts"],
                  "reasons": [], "run": None, "changes": [], "under": under, "files_missing": [],
                  "worked_means": worked_means}
        broken = graph.breaks(step, graph.live)
        run = newest.get(step["id"])
        if run:
            answer["run"] = {"id": run["id"], "who": run["signer"], "at": run["at"]}
        if broken:
            answer["state"] = BROKEN
            answer["reasons"] = [graph.reason_text(r, graph.cut_of(r["needed"] or r["within"] or r["part"]))
                                 for r in broken]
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
                    times, answer["files_missing"] = _file_times(graph, log, works, flagged, run["at"], file_times)
                    items = sorted(items + times, key=lambda i: (i["at"], i["kind"]))
                paths = _name_all(graph, log, FILE_PATHS, (i["file_id"] for i in items if i["kind"] == "new file"),
                                  "path")
                for i in items:
                    if i["kind"] == "new file":
                        i["file"] = paths.get(i["file_id"])
            answer["changes"] = items
            answer["state"] = RUN_AGAIN if items else WORKED
        if tests:
            t = test_reads.newest(step["id"])
            answer["test"] = t
            answer["test_again"] = test_reads.again(t, ids) if t else None
            if answer["state"] != BROKEN and t and t["result"] != "passed":
                answer["state"] = TEST_FAILED
        answer["rank"] = 0 if answer["state"] in (BROKEN, TEST_FAILED) else 1
        out.append(answer)
    out.sort(key=lambda a: (a["rank"], a["number"]))
    other = [f"{LOG_SOURCE} ({Path(changes_path).name}), in causal order: a record counts as new when the "
             "run's own record had not seen it"]
    if project is not None:
        other.append(f"file modification times in {', '.join(str(f) for f in folders)} ({FILE_TIME_SOURCE})")
        files = {"compared": True, "folders": [str(f) for f in folders],
                 "line": "This laptop's files were compared with the run times, in "
                         + (f"{folders[0]}." if len(folders) == 1 else
                            f"{len(folders)} working folders of the project: {', '.join(str(f) for f in folders)}.")}
    else:
        files = {"compared": False, "folders": [], "line": "This laptop's files were not compared: no project folder was given."}
    answer = {"idea": graph.idea, "demo": {"id": graph.demo["id"], "at": graph.demo["at"], "signer": graph.demo["signer"]},
              "deadline": deadline_line(graph.demo["deadline"], now, event_deadline(reader)), "steps": out, "files": files,
              "cannot_see": list(CANNOT_SEE), "queries": reader.queries(), "reads": reader.reads,
              "other_sources": other, "project": str(project) if project is not None else None}
    if tests:
        answer["tests"] = _tests_part(out)
    return answer


# ---- what a cut would break ----------------------------------------------------------------

def resolve_parts(graph: _Graph, wanted: list[str]) -> list[str]:
    """Part ids for ids or titles given: an id of a part of a current version, else the one live
    part with that title. `DemoStateError` for a name that is no live part, a title that fits
    several, or a part nested under another (a signed change drops a part of a version, so a cut
    names one too, as `sorting.what_if` does)."""
    out = []
    for w in wanted:
        if w in graph.live:
            hit = w
        else:
            hits = sorted(c for c, t in graph.live.items() if (t or "").casefold() == w.casefold())
            if not hits:
                raise DemoStateError(f"not a part of the current version: {w}")
            if len(hits) > 1:
                raise DemoStateError(f"{w!r} is the title of more than one part ({', '.join(hits)}): give the id")
            hit = hits[0]
        if hit not in graph.top:
            raise DemoStateError(f"{graph.title(hit)!r} is nested under {graph.title(graph.parent[hit])!r}: "
                                 f"cut {graph.title(graph.parent[hit])!r}, the part a change can drop")
        out.append(hit)
    return list(dict.fromkeys(out))


def cut_breaks(conn, idea: str | None = None, cut=(), adds=(), needs=()) -> dict:
    """Which current steps a draft that drops the parts `cut` (ids or titles of parts of a current
    version) would break, and which it would only send to "run it again", and why. `adds` are ids of
    parts the draft adds (live), `needs` (part, needed part) pairs it adds. The draft is worked out
    from reads alone: the parts live after it are found with the sorting's live spread less the cut.
    A step already broken is `already_broken`, never broken by this cut. Returns `{"cut", "breaks",
    "run_again", "already_broken", "unaffected", "versions", "queries", "reads"}` (`versions` are the
    ids of the current versions of the idea the cut was read against)."""
    return _cut(_Graph(conn, idea), cut, adds, needs)


def _cut(graph: _Graph, cut, adds, needs) -> dict:
    ids = resolve_parts(graph, list(cut))
    after = graph._live(cut=ids, adds=list(adds))
    extra = [tuple(n) for n in needs]
    breaks, again, already = [], [], []
    for step in graph.steps:
        brief = {"number": step["number"], "id": step["id"], "text": step["text"], "parts": step["parts"]}
        if graph.breaks(step, graph.live):
            already.append(brief)
            continue
        reasons = graph.breaks(step, after, extra)
        if reasons:
            breaks.append({**brief, "reasons": [
                graph.reason_text(r, graph.cut_of(r["needed"] or r["within"] or r["part"], cut=set(ids)))
                for r in reasons]})
            continue
        lost = [u for u in graph.under(step) if u["id"] in graph.live and u["id"] not in after]
        if lost:
            again.append({**brief, "dropped": [
                {"part": graph.part(u["id"]), "how": u["how"], **graph.cut_of(u["id"], cut=set(ids))}
                for u in lost]})
    return {"cut": [graph.part(c) for c in ids], "breaks": breaks, "run_again": again,
            "already_broken": already,
            "unaffected": len(graph.steps) - len(breaks) - len(again) - len(already),
            "versions": list(graph.versions), "queries": graph.reader.queries(), "reads": graph.reader.reads}


def demo_and_cut(conn, changes_path, idea: str | None = None, now=None, project=None, cut=(), adds=(),
                 needs=(), *, tests: bool = False) -> dict:
    """`demo_state` and, when `cut` names parts, `cut_breaks`, in one call: the setup reads (the
    idea, its versions, its demo, its steps, the live parts) run once for both. Returns
    `{"state", "cut"}` (`cut` is None without a cut); both carry the same `queries` and `reads`,
    those of the whole call."""
    graph = _Graph(conn, idea)
    state = _state(graph, changes_path, now, project, tests)
    result = _cut(graph, cut, adds, needs) if cut else None
    for answer in (state, result):
        if answer is not None:
            answer["queries"], answer["reads"] = graph.reader.queries(), graph.reader.reads
    return {"state": state, "cut": result}
