"""The page's data layer: read-only answers about one copy folder (docs/page-data.md).

Everything is read through Relate's live read-only server (`relate serve --mcp stdio
--read-only=live`), started as a child process for the copy's `graph/` and closed with the
data layer. The store is never opened for writing and no file is written. The change log is
read only. Every answer says how much it covers.
"""

import asyncio
import json
import os
import shutil
import threading
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from . import changes as changes_mod
from . import event, hooks
from . import labels as labels_mod
from . import alreadybuilt, builtstate, endings, demostate, eventstate, queuestate, researchstate, saidback, switches
from . import sorting
from .copy import CopyError, kinds_in_force
from .records import RecordError, parse_entry, saw
from .kinds import loads as load_kinds
from .kinds import shop as shop_kinds

NAME_FIELDS = ("title", "sentence", "name", "path")
START_WAIT = 30  # seconds to wait for the read-only server to answer
QUERY_WAIT = 60
LAST_GOOD_KEPT = 64  # answers kept for the routes that sort (one for each route and arguments)
LAST_GOOD_ROUTES = {"change": "/api/changes/{}", "graph": "/api/graph?version={}"}  # the route each key names

_CURRENT = "NOT EXISTS { MATCH (:Version)-[:REPLACES]->(v) }"

CHANGES = (
    "MATCH (v:Version) OPTIONAL MATCH (v)-[:SIGNED_BY]->(s:Person) OPTIONAL MATCH (v)-[:OF]->(i:Idea) "
    "OPTIONAL MATCH (v)-[:REPLACES]->(o:Version) "
    "RETURN v.id AS id, v.sentence AS sentence, v.reason AS reason, v.at AS at, s.name AS signer, "
    "v.product AS product, v.part_notes AS part_notes, v.drop_reasons AS drop_reasons, "
    f"i.id AS idea_id, i.title AS idea, collect(o.id) AS replaces, {_CURRENT} AS current ORDER BY id")

PART_NAMES = "MATCH (c:Choice) WHERE c.id IN $ids RETURN c.id AS id, c.title AS title"

AGENTS = (
    f"MATCH (a:Agent) WHERE {sorting.NOT_CREW} OPTIONAL MATCH (a)-[:WORKS_FOR]->(p:Person) "
    "RETURN a.id AS id, a.name AS name, a.tool AS tool, p.name AS person ORDER BY id")

WORK_TIMES = f"MATCH (a:Agent)-[:TOOK]->(w:Work) WHERE {sorting.NOT_CREW} RETURN a.id AS agent, w.id AS work, w.at AS at ORDER BY agent, work"

HEARD_TIMES = f"MATCH (a:Agent)-[:HEARD]->(h:Heard) WHERE {sorting.NOT_CREW} RETURN a.id AS agent, h.at AS at ORDER BY agent"

SAID_BACK = (
    f"MATCH (a:Agent)-[:SAID]->(s:SaidBack)-[:OF]->(v:Version) WHERE {sorting.NOT_CREW} "
    "RETURN a.id AS agent, v.id AS version, s.id AS said, s.line AS line, s.at AS at ORDER BY agent, version, at")

SAID_ABOUT_OVERTURN = (
    "MATCH (s:SaidBack)-[:OF]->(o:Overturn) RETURN o.id AS id, s.line AS line ORDER BY s.at, s.id")

OVERTURNS = (
    "MATCH (o:Overturn)-[:OVERTURNS]->(t) OPTIONAL MATCH (o)-[:RECORDED_BY]->(p:Person) "
    "RETURN o.id AS id, o.words AS words, o.at AS at, t.id AS target, p.name AS by ORDER BY at, id")

LISTED = (
    "MATCH (a:Agent)-[:LISTED_BY]->(p:Person) RETURN a.id AS agent, p.name AS by ORDER BY agent")

ENDED = endings.ENDED

ROOMS = (
    "MATCH (a:Agent)-[:READ_ROOM]->(r:Room) RETURN a.id AS agent, r.tool AS tool, r.reading AS reading, "
    "r.left AS left, r.at AS at ORDER BY r.at DESC, r.id DESC")

GRAPH_ITEMS = (
    "MATCH (n) WHERE any(l IN labels(n) WHERE l IN $kinds) "
    "RETURN n.id AS id, labels(n) AS labels, properties(n) AS props ORDER BY id")

GRAPH_LINKS = (
    "MATCH (a)-[r]->(b) WHERE type(r) IN $links "
    "AND any(l IN labels(a) WHERE l IN $kinds) AND any(l IN labels(b) WHERE l IN $kinds) "
    "RETURN a.id AS from_id, type(r) AS link, b.id AS to_id ORDER BY from_id, link, to_id")

READ_QUERIES = {"changes": CHANGES, "agents": AGENTS, "work_times": WORK_TIMES,
                "heard_times": HEARD_TIMES, "said_back": SAID_BACK, "overturns": OVERTURNS, "listed": LISTED, "ended": ENDED, "graph_items": GRAPH_ITEMS, "graph_links": GRAPH_LINKS}


# what the page never draws: a helper's own words are shown to people only, as items of the copy
NOT_DRAWN_KINDS = ("SaidBack",)
NOT_DRAWN_LINKS = ("SAID",)
# the room readings (switch `room`) are read by `rooms()` and Talk, never drawn as loose dots on the Graph
# and so are the taking-work records (switch `runner_next`) and the run changes (switch `orchestrator_decides`): which laptops take work and what a person changed tonight are for the runners, not a picture
ROOM_KINDS = ("Room", "Taking", "RunChange")
ROOM_LINKS = ("READ_ROOM", "TAKES", "CHANGES_RUN")
# pins (switch `pins`) are shown on their own screens and as a count on a part, never as loose dots on the Graph;
# nor are the product drawings (switch `product_drawn`), which the Product screen draws from `GET /api/product/drawing`,
# nor the design rounds (switch `pins_options`), which Talk and the compare view draw from `GET /api/design`
PIN_KINDS = ("Picture", "Pin", "PinReply", "PinState", "ProductDrawing", "DesignRound", "DesignVersion", "DesignAdvice", "DesignPick")
PIN_LINKS = ("PINNED_ON", "REPLIED", "DRAWS", "DRAWN_ON", "ROUND_ON", "ROUND_FOR", "ROUND_AFTER", "VERSION_OF", "SHOWN_AS",
             "MADE_VERSION", "ADVICE_OF", "ADVISED", "PICK_IN")
# the Graph screen draws questions from `GET /api/questions` (its overlay, switch on only), so `graph()` leaves them out:
# every link that touches one of these kinds goes with it (a link is read only between two drawn kinds)
QUESTION_KINDS = ("Question", "Option", "Pick", "Raised")
QUESTION_LINKS = ("ASKS", "ASKED_UNDER", "OPTION_OF", "OFFERS_OPTION", "PICKS", "PICK_OF", "PICKED", "BECAME", "RESTED_ON",
                  "RAISES", "RAISED_ON", "ASKED_FROM")


def clean_said(line) -> str | None:
    """A helper's line as the page shows it: odd characters become spaces, runs of white space
    collapse, and more than 200 characters are cut to 200 ending in an ellipsis. Anything that
    is not text, or is empty once cleaned, is None."""
    if not isinstance(line, str):
        return None
    return saidback.shown(line)



def cannot_hear(tool, listed=False) -> bool:
    """A helper that cannot hear: its program has no hooks (not in `hooks.PROGRAMS`) or a person listed it
    (`docs/listed-helpers.md`). A helper with no program keeps the usual waiting. A caller counts it only when the
    helper has not heard: a helper with a Heard record for the version has heard, whatever its program."""
    return bool(listed) or (bool(tool) and tool not in hooks.PROGRAMS)


def cannot_hear_words(n: int) -> str:
    return f"{n} cannot hear" if n else ""


class PageDataError(Exception):
    """The data layer could not start or the read-only server stopped answering."""


class NotFound(Exception):
    """The id asked about is not in the copy's graph."""


def relate_program() -> str:
    """The `relate` program: RELATE_PROGRAM, else the repo's `.tools/relate`, else one on the PATH."""
    given = os.environ.get("RELATE_PROGRAM")
    local = Path(__file__).resolve().parents[2] / ".tools" / ("relate.exe" if os.name == "nt" else "relate")
    found = given or (str(local) if local.exists() else shutil.which("relate"))
    if not found:
        raise PageDataError("the relate program is not installed (see CLAUDE.md, Install)")
    return found


class _Row:
    def __init__(self, data: dict):
        self._data = data

    def data(self) -> dict:
        return self._data


class _Cursor:
    def __init__(self, rows: list[dict]):
        self._rows = rows

    def fetchall(self) -> list[_Row]:
        return [_Row(r) for r in self._rows]


class ReadOnlyConnection:
    """A connection that sends read queries to a live read-only Relate server.

    `execute(statement, params)` returns a cursor whose `fetchall()` gives rows with
    `.data()`, so the functions in `sorting.py` run over it unchanged. It can only read: the
    server refuses anything but MATCH. `close()` ends the child process.
    """

    def __init__(self, graph_dir: str | os.PathLike):
        self._graph = Path(graph_dir)
        if not self._graph.is_dir():
            raise PageDataError(f"{self._graph} is not a folder (no graph to read)")
        self._program = relate_program()
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._error: BaseException | None = None
        self._session = None
        self._stop: asyncio.Event | None = None
        self._closed = False
        self.broken = False  # the server died or stopped answering; the next request restarts it
        self._thread = threading.Thread(target=self._run, name="relate-read-only", daemon=True)
        self._thread.start()
        if not self._ready.wait(START_WAIT) or self._error is not None:
            self.close()
            raise PageDataError(f"the read-only server did not start for {self._graph}"
                                + (f": {self._error}" if self._error else ""))

    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._serve())

    async def _serve(self) -> None:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        self._stop = asyncio.Event()
        params = StdioServerParameters(
            command=self._program,
            args=["serve", "--mcp", "stdio", "--database", str(self._graph), "--read-only=live"],
            env=dict(os.environ, DO_NOT_TRACK="1"))
        try:
            with open(os.devnull, "w") as quiet:
                async with stdio_client(params, errlog=quiet) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        self._session = session
                        self._ready.set()
                        await self._stop.wait()
        except BaseException as e:  # reported to the caller that started or asked
            self._error = e
        finally:
            self._session = None
            self._ready.set()

    async def _call(self, statement: str, params: dict) -> list[dict]:
        if self._session is None:
            self.broken = True
            raise PageDataError("the read-only server is not running")
        try:
            res = await self._session.call_tool("read_cypher", {"statement": statement, "parameters": params})
            text = "".join(getattr(x, "text", "") for x in res.content)
            if res.is_error:
                refused = True
            else:
                refused = False
                return json.loads(text)["rows"]
        except Exception as e:  # Relate died, the pipe closed, or the answer was not JSON
            self.broken = True
            raise PageDataError(f"the read-only server stopped answering ({type(e).__name__}: {str(e)[:100]})") from None
        if refused:
            raise PageDataError(f"the read-only server refused a query: {text[:200]}")

    def execute(self, statement: str, params: dict | None = None) -> _Cursor:
        if self._closed:
            raise PageDataError("the data layer is closed")
        future = asyncio.run_coroutine_threadsafe(self._call(statement, params or {}), self._loop)
        try:
            return _Cursor(future.result(timeout=QUERY_WAIT))
        except TimeoutError:
            future.cancel()
            self.broken = True
            raise PageDataError("the read-only server did not answer in time") from None

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.broken = True
        if self._stop is not None:
            self._loop.call_soon_threadsafe(self._stop.set)
        self._thread.join(timeout=15)
        if not self._loop.is_running():
            self._loop.close()


def _newest(a: str | None, b: str | None) -> str | None:
    return max((x for x in (a, b) if x), default=None)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _saved_list(text, width: int) -> list[list[str]]:
    """What a Version keeps in `part_notes` or `drop_reasons`: a JSON list of lists of text; an
    empty list when the field is absent or is not that."""
    if not isinstance(text, str):
        return []
    try:
        got = json.loads(text)
    except ValueError:
        return []
    if not isinstance(got, list) or not all(
            isinstance(e, list) and len(e) == width and all(isinstance(x, str) for x in e)
            for e in got):
        return []
    return got


ANSWER_LINKS = ("NEEDS", "CHANGED", "SERVES", "TOOK", "HEARD", "OF")


class _LogFacts:
    """The links, the first record of each item and the records that rewrite things, read once from the taken
    entries of the change log, each with its laptop, its number and what that record had seen. The graph holds
    no time for a need, a file change or a piece of work; the log orders every record exactly, by what each
    laptop had seen, never by a clock."""

    def __init__(self, entries: list[dict]):
        self.links: list[tuple] = []     # (link, from_id, to_id, copy, seq)
        self.items: dict[str, tuple] = {}  # item id -> (copy, seq, seen) of its first add_item record
        self.rewrites: list[tuple] = []  # (copy, seq): a signed change, or a removed item or link
        for e in entries:
            if e.get("kind") not in ("own", "received"):
                continue
            r = e["record"]
            act = r["action"]
            name = act.get("action")
            if name == "add_link":
                self.links.append((act["link"], act["from_id"], act["to_id"], r["copy"], r["seq"]))
            elif name == "change_of_mind":   # a confirmed change writes its needs as NEEDS links, with the change's own record
                self.rewrites.append((r["copy"], r["seq"]))
                try:
                    for n in changes_mod.parse_statement(act["statement"]).needs:
                        self.links.append(("NEEDS", n.part, n.needs, r["copy"], r["seq"]))
                except changes_mod.ChangeError:
                    pass
            elif name == "add_item" and act.get("item_id") and act["item_id"] not in self.items:
                self.items[act["item_id"]] = (r["copy"], r["seq"], r.get("seen") or {})
            elif name == "remove_item" or (name == "remove_link" and act.get("link") in ANSWER_LINKS):
                self.rewrites.append((r["copy"], r["seq"]))

    def hearing(self, agent: str, version: str):
        """The record that added the Heard item of this helper for this version: (copy, seq, seen), or None."""
        ids = {t for ln, f, t, _, _ in self.links if ln == "HEARD" and f == agent}
        for ln, f, t, _, _ in self.links:
            if ln == "OF" and f in ids and t == version and f in self.items:
                return self.items[f]
        return None


def _before(copy, seq, hearing) -> bool:
    """Whether a record was on the hearing laptop when it heard: its own earlier record, or one it had seen."""
    h_copy, h_seq, h_seen = hearing
    return seq < h_seq if copy == h_copy else seq <= h_seen.get(copy, 0)


def _same_as_heard(facts: _LogFacts, agent: str, version: str, answer, why: list) -> bool:
    """Whether the helper's answer now, with the words it gives, is what the helper was told when it heard
    `version`, from the log alone. No signed change and no removal after the hearing (any of them could
    change anything). Then records are only ever added, so an answer can only grow more serious (carry on,
    warning, stop): a helper that already had a piece of work serving a part then and now carries on has
    carried on; one that now warns is the same when one reason it warns for was already there; one that now
    stops is the same when every reason it stops for was already there (the line names them all)."""
    hearing = facts.hearing(agent, version)
    if hearing is None or any(not _before(c, q, hearing) for c, q in facts.rewrites):
        return False
    old = [(ln, f, t) for ln, f, t, c, q in facts.links if _before(c, q, hearing)]
    own = {t for ln, f, t in old if ln == "TOOK" and f == agent}
    serves = {(f, t) for ln, f, t in old if ln == "SERVES" and f in own}
    if answer is None:   # no work serves a part now, so none did then: its words were the same
        return True
    if not serves:
        return False
    if answer == "carry on":
        return True

    def reason_held(w: dict) -> bool:
        if w.get("way") == "dropped choice":
            return (any(t == w.get("choice") for _, t in serves))
        if w.get("way") == "needs":
            if not any(t == w.get("choice") for _, t in serves):
                return False
            seen, todo = {w.get("choice")}, [w.get("choice")]
            while todo:
                x = todo.pop()
                for ln, f, t in old:
                    if ln == "NEEDS" and f == x and t not in seen:
                        seen.add(t)
                        todo.append(t)
            return w.get("needed") in seen
        if w.get("way") == "shared file":
            mine = {t for ln, f, t in old if ln == "CHANGED" and f in {x for x, _ in serves}}
            for d in w.get("dropped", []):   # `work` there is a title; the pieces of work are those serving the dropped part
                theirs = {f for ln, f, t in old if ln == "SERVES" and t == d.get("choice")}
                if any(ln == "CHANGED" and f in theirs and t in mine for ln, f, t in old):
                    return True
        return False
    return all(reason_held(w) for w in why) if answer == "stop" else any(reason_held(w) for w in why)


def _laptops_of(taken: list[dict], version_id: str, at: str | None) -> tuple[list[dict], str]:
    """Each laptop whose records the change log holds, and whether it had the version: the
    signing laptop at the version's own time, any other at the time of its first record
    (lowest `seq`) whose `seen` covers the signing record, else null. Signer first, then by
    time, nulls last, then by name. Also the coverage words."""
    signing = []
    for rec in taken:
        act = rec["action"]
        if act.get("action") != "change_of_mind":
            continue
        try:
            st = changes_mod.parse_statement(act["statement"])
        except changes_mod.ChangeError:
            continue
        if st.version == version_id:
            signing.append(rec)
    names = sorted({rec["copy"] for rec in taken})
    words = f"{_plural(len(names), 'laptop')} found in {_plural(len(taken), 'log record')} read"
    if not signing:
        return [], f"no laptops listed: the change log has no record of this change ({words})"
    sign = min(signing, key=lambda r: (r["copy"], r["seq"]))
    out = []
    for name in names:
        if name == sign["copy"]:
            out.append({"copy": name, "signed_here": True, "has_it_at": at})
            continue
        heard = [r for r in taken if r["copy"] == name and saw(r, sign)]
        first = min(heard, key=lambda r: r["seq"]) if heard else None
        out.append({"copy": name, "signed_here": False, "has_it_at": first["at"] if first else None})
    out.sort(key=lambda l: (not l["signed_here"], l["has_it_at"] is None, l["has_it_at"] or "", l["copy"]))
    return out, words


def _plural(n: int, word: str) -> str:
    if n == 1:
        return f"{n} {word}"
    return f"{n} {word[:-1]}ies" if word.endswith("y") else f"{n} {word}s"


def _display(props: dict, id_: str) -> str:
    for field in NAME_FIELDS:
        if props.get(field):
            return sorting.short(str(props[field]))
    return sorting.short(id_)


def log_entries_of(root: Path) -> tuple[list[dict], int]:
    """Every entry of the copy folder's changes.jsonl the gatekeeper accepts (`records.parse_entry`), and how
    many lines it would call malformed.

    Lines are split on newline only. A last line without its newline is ignored here
    (the gatekeeper itself refuses to start on one); the file is never written."""
    try:
        raw = (root / "changes.jsonl").read_bytes().decode("utf-8")
    except FileNotFoundError:
        return [], 0
    except (OSError, UnicodeDecodeError):
        raise PageDataError(f"{root}/changes.jsonl cannot be read") from None
    lines = raw.split("\n")[:-1]
    entries, bad = [], 0
    for line in lines:
        try:
            entries.append(parse_entry(line + "\n"))
        except RecordError:
            bad += 1
    return entries, bad


def laptops_in(entries: list[dict]) -> dict[str, str]:
    """{Agent id: the copy whose change-log record added it}, from the log's first such record
    among the records this copy took (its own and the received ones, never a refused one); a listed
    helper's is the copy its listing names (`docs/listed-helpers.md`). The Team page's answer
    (`PageData._laptops`) and the hand-off hook's (`handoutheard`) are both this."""
    found: dict[str, str] = {}
    for e in entries:
        if e.get("kind") not in ("own", "received"):
            continue
        rec = e.get("record")
        act = rec.get("action") if isinstance(rec, dict) else None
        if isinstance(act, dict) and act.get("action") == "person_statement":
            try:
                st = event.parse(act.get("statement"))
            except Exception:
                continue
            if isinstance(st, event.ListingStatement):
                found.setdefault(st.agent, st.copy)
            continue
        if (isinstance(act, dict) and act.get("action") == "add_item" and act.get("kind") == "Agent"
                and isinstance(act.get("item_id"), str) and isinstance(rec.get("copy"), str)):
            found.setdefault(act["item_id"], rec["copy"])
    return found


class PageData:
    """The read-only answers for one copy folder. Open it, ask, then `close()`."""

    def __init__(self, copy_dir: str | os.PathLike):
        self.root = Path(copy_dir)
        try:
            data = tomllib.loads((self.root / "copy.toml").read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
            raise PageDataError(f"{self.root} is not a copy folder (no readable copy.toml)") from None
        self.name = data.get("name")
        if not isinstance(self.name, str):
            raise PageDataError(f"{self.root}/copy.toml has no name")
        try:
            self.kinds, _ = kinds_in_force(self.root, None, load_kinds_file(self.root / "kinds.toml"))
        except (OSError, ValueError, CopyError) as e:
            raise PageDataError(f"{self.root}/kinds.toml cannot be read: {e}") from None
        self.conn = ReadOnlyConnection(self.root / "graph")
        self._graph_id = self._graph_identity()
        self._closed = False
        self._last_good: dict[tuple, dict] = {}

    def _graph_identity(self) -> tuple[int, int]:
        try:
            st = os.stat(self.root / "graph")
        except OSError:
            raise PageDataError(f"{self.root}/graph is missing") from None
        return st.st_dev, st.st_ino

    def _restart(self) -> None:
        """Start a new read-only server on the copy's graph folder as it is now."""
        self.conn.close()
        self._graph_id = self._graph_identity()
        self.conn = ReadOnlyConnection(self.root / "graph")

    def _read(self, ask):
        """Run one answer. A graph folder that was replaced (a rebuild) or a read-only server
        that died is restarted, once, before or during the request."""
        if self._closed:
            raise PageDataError("the data layer is closed")
        if self._graph_identity() != self._graph_id or self.conn.broken:
            self._restart()
        try:
            return ask()
        except PageDataError:
            if not self.conn.broken:
                raise
            self._restart()
            return ask()

    def event(self, idea: str | None = None, person: str | None = None, project=None) -> dict:
        """`GET /api/event`: the home screen's questions (`eventstate.event_state`, one call): how many
        hours are left, which scoring lines something answers and which required items a demo step
        shows, with the Cypher read. The idea is picked as `GET /api/demo` picks it. Raises
        `eventstate.EventStateError` (with its page code) for an idea that is not here or several
        ideas and none asked for, and `PageDataError` when the change log cannot be read."""
        def ask():
            try:
                state = eventstate.event_state(demostate.Reader(self.conn), self.root / "changes.jsonl",
                                               idea, project=project,
                                               tests=switches.is_on("demo_tests", self.root))
            except eventstate.EventStateError:
                raise
            except demostate.DemoStateError as e:
                raise eventstate.EventStateError(str(e)) from None
            except (OSError, ValueError) as e:
                raise PageDataError(f"the change log cannot be read: {e}") from None
            if state["event"]:  # `saved`: this laptop holds the page (`sources/` is never synced)
                for src in state["event"]["sources"]:
                    src["saved"] = self._source_saved(src["sha256"])
            reader = demostate.Reader(self.conn)
            tags = researchstate.read_line_kinds(reader, self.kinds, state["event"]["id"]) if state["event"] else {}
            return {"ok": True, "idea": state["idea"], "person": person, **{
                k: v for k, v in state.items() if k != "idea"}, **({"line_kinds": tags} if tags else {})}
        return self._read(ask)

    def _source_saved(self, sha: str) -> bool:
        """True when `sources/<sha>.txt` is in this copy folder and is the page that hash names."""
        return researchstate.page_saved(self.root, sha)

    def research(self, person: str | None = None) -> dict:
        """`GET /api/research`: the research notes (`researchstate.read_notes`, docs/research.md), each
        with `saved` (this laptop holds the page, as for the event's sources), `kinds`, `command` (the
        note command for this copy, with placeholders) and `queries`; and the crew (docs/crew.md):
        `crew` (whether a run can start here, with the defaults) and `runs` (the stored runs with this
        laptop's own state file over each one it started); and `shelf` (the reports as prose, `researchstate.read_shelf`,
        docs/research-shelf.md). `person` is the page server's `--person`. A
        copy whose kinds have no ResearchNote answers `kinds: false`, an empty list and no run."""
        def ask():
            from . import crewwrites
            from . import research as research_mod
            reader = demostate.Reader(self.conn)
            state = researchstate.read_notes(reader, self.kinds)
            for n in state["notes"]:
                n["saved"] = self._source_saved(n["sha256"])
            runs = crewwrites.runs_view(self.root, researchstate.read_runs(reader, self.kinds, state["notes"]))
            scorecard = researchstate.read_scorecard(reader, self.kinds, state["notes"]) if state["kinds"] else {
                "event": None, "lines": [], "total": None}
            notes = sorted([*state["notes"], *(research_mod.local_notes(self.root) if state["kinds"] else [])],
                           key=lambda n: (n["at"] or "", n["id"]), reverse=True)
            return {"kinds": state["kinds"], "command": research_mod.note_command(self.root),
                    "notes": notes, "queries": [dict(q) for q in researchstate.QUERIES],
                    "crew": crewwrites.crew_state(self.root, self.kinds, reader, person, runs), "runs": runs,
                    "scorecard": scorecard,
                    "shelf": researchstate.read_shelf(reader, self.kinds, state["notes"], runs)}
        return self._read(ask)

    def queue(self, person: str | None = None) -> dict:
        """`GET /api/queue`: everything a person must decide, built from what `research` and `event` already read
        (`queuestate.build`, docs/page-data.md), with the person's own answers kept on this laptop. Reads nothing
        more than those two answers and the person's file; writes nothing."""
        def answers_of(idea):
            try:
                return self.event(idea, person)
            except (eventstate.EventStateError, PageDataError, NotFound):
                return None
        same_kind = []
        if alreadybuilt.switched_on(self.root):
            same_kind = self._read(lambda: builtstate.same_kind(self.conn))
        return queuestate.build(self.research(person), answers_of, queuestate.read_state(self.root, person), person,
                                questions=self._questions_for_queue(), same_kind=same_kind, copy_dir=self.root,
                                asks=queuestate.waiting_asks(self))

    def rooms(self) -> list[dict]:
        """`GET /api/room`: the newest `Room` reading of each laptop and tool, as `{"copy", "tool", "reading", "left",
        "at"}` (docs/room.md): the laptop is the copy that made the Agent (`decided.laptop_of`), `left` a number or
        None. A copy whose kinds have no `Room` gives []. Reads only; never writes."""
        if "Room" not in self.kinds.fields:
            return []
        from . import decided as decided_mod

        def ask():
            newest: dict[tuple[str, str], dict] = {}
            for r in self._rows(ROOMS):
                copy = decided_mod.laptop_of(r["agent"])
                if copy is None or r["tool"] is None or (copy, r["tool"]) in newest:
                    continue
                left = r["left"]
                newest[(copy, r["tool"])] = {"copy": copy, "tool": r["tool"], "reading": r["reading"],
                                             "left": int(left) if isinstance(left, str) and left.isdigit() else None,
                                             "at": r["at"]}
            return sorted(newest.values(), key=lambda x: (x["copy"], x["tool"]))
        return self._read(ask)

    def _questions_for_queue(self) -> dict | None:
        """The questions read the queue's question items are made from; None with the `questions` switch off."""
        from . import questionstate, switches
        if not switches.on("questions", self.root) or "Question" not in self.kinds.fields:
            return None
        def read():
            reader = demostate.Reader(self.conn)
            if "Raised" not in self.kinds.fields:   # a copy whose kinds have no Raised holds none
                return {**questionstate.read(reader, with_raised=False), "raised": []}
            rows, from_raise = questionstate.raised_read(reader)   # the queue's cards name no laptop
            return {**questionstate.read(reader, raised_from=from_raise), "raised": rows}
        return self._read(read)

    def close(self) -> None:
        self._closed = True
        self.conn.close()

    def __enter__(self) -> "PageData":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _rows(self, statement: str, params: dict | None = None) -> list[dict]:
        return sorting.run(self.conn, statement, params)

    # ---- the copies and their sync status (from changes.jsonl, read only) ----

    def _log_entries(self) -> tuple[list[dict], int]:
        """Every entry of changes.jsonl the gatekeeper accepts (`log_entries_of`), and how many lines it would
        call malformed."""
        return log_entries_of(self.root)

    def copies(self) -> dict:
        entries, bad = self._log_entries()
        own = [e for e in entries if e.get("kind") == "own"]
        own_at = None
        for e in own:
            own_at = _newest(own_at, e["record"].get("at"))
        others: dict[str, dict] = {}
        for e in entries:
            if e.get("kind") == "own":
                continue
            rec = e["record"]
            name = rec.get("copy")
            if not isinstance(name, str):
                continue
            o = others.setdefault(name, {"copy": name, "highest_seq": 0, "records": 0,
                                         "newest_record_at": None, "last_received_at": None})
            o["records"] += 1
            if isinstance(rec.get("seq"), int):
                o["highest_seq"] = max(o["highest_seq"], rec["seq"])
            o["newest_record_at"] = _newest(o["newest_record_at"], rec.get("at"))
            o["last_received_at"] = _newest(o["last_received_at"], e.get("at"))
        replay_of = self._replay_of(bool(own), set(others))
        if replay_of:
            others.pop(self.name, None)   # a viewer is never one of the other laptops
        listed = [others[k] for k in sorted(others)]
        skipped = f"; {_plural(bad, 'unreadable line')} skipped" if bad else ""
        return {
            "copy": self.name, "replay_of": replay_of, "kinds": self.kinds.name, "served_at": _utc_now(),
            "own_records": len(own), "own_newest_at": own_at,
            "others": listed,
            "coverage": f"all {_plural(len(entries), 'log entry')} in changes.jsonl: {_plural(len(own), 'own record')}, "
                        f"records read from {_plural(len(listed), 'other copy')}{skipped}"}

    def _replay_of(self, has_own: bool, received_from: set[str]) -> str | None:
        """The laptop this copy replays when it is a played session's copy (a viewer), else None. A played copy is named
        `<laptop>-replay` (`session.replay_name`) and its folder sits in the play folder (the session marker beside it, or beside
        the real folder when it is served through a symlink); one moved
        out of its play folder is still known by what a viewer holds: no record of its own and the replayed laptop's records as
        received ones."""
        suffix = "-replay"
        if not self.name.endswith(suffix) or len(self.name) <= len(suffix):
            return None
        base = self.name[:-len(suffix)]
        marker = ".relate-session-root"   # beside the copy's real folder too: a copy served through a symlink sits in the link's folder
        if (self.root.parent / marker).is_file() or (self.root.resolve().parent / marker).is_file() or (not has_own and base in received_from):
            return base
        return None

    def _viewer_laptop(self, name: str) -> str:
        """A record's or helper's laptop; the played copy stands for the laptop it replays."""
        if name != self.name:
            return name
        entries = self._log_entries()[0]
        own = any(e.get("kind") == "own" for e in entries)
        received = {e["record"].get("copy") for e in entries if e.get("kind") != "own"}
        return self._replay_of(own, received) or name

    # ---- changes of mind ----

    def _versions(self) -> list[dict]:
        rows = self._rows(CHANGES)
        forked = {}
        for r in rows:
            if r["current"] and r["idea_id"] is not None:
                forked[r["idea_id"]] = forked.get(r["idea_id"], 0) + 1
        extras = self._product_fields(rows)
        out = []
        for r in rows:
            out.append({"id": r["id"], "sentence": r["sentence"], "reason": r["reason"],
                        "signer": r["signer"], "at": r["at"], "replaces": sorted(r["replaces"]),
                        "current": bool(r["current"]), "idea": r["idea"], "idea_id": r["idea_id"],
                        "idea_forked": r["idea_id"] is not None and forked.get(r["idea_id"], 0) > 1,
                        **extras[r["id"]]})
        out.sort(key=lambda v: (v["at"] or "", v["id"]), reverse=True)
        # the change log's order is the true order: two changes in one second sort by it; a version the
        # log holds no change record of goes below every version it does, in (at, id) order, newest first
        place = self._log_places(self._log_entries()[0])
        out.sort(key=lambda v: place.get(v["id"], -1), reverse=True)  # stable: the (at, id) order stays among the unplaced
        return out

    @staticmethod
    def _log_places(entries: list[dict]) -> dict[str, int]:
        """Each version a taken change record of the log signs, with the record's place in the log."""
        place: dict[str, int] = {}
        for i, e in enumerate(entries):
            if e.get("kind") not in ("own", "received"):
                continue
            act = e["record"].get("action")
            if not isinstance(act, dict) or act.get("action") != "change_of_mind":
                continue
            try:
                place.setdefault(changes_mod.parse_statement(act["statement"]).version, i)
            except changes_mod.ChangeError:
                continue
        return place

    def _product_fields(self, rows: list[dict]) -> dict[str, dict]:
        """For each version row: `product` (text or None), `part_notes` (part id, part name,
        text) and `drop_reasons` (part id, part name, reason, words), as the signed change saved
        them; empty when the version has none."""
        decoded: dict[str, tuple[list, list]] = {}
        ids: set[str] = set()
        for r in rows:
            notes = _saved_list(r["part_notes"], 2)
            drops = _saved_list(r["drop_reasons"], 3)
            decoded[r["id"]] = (notes, drops)
            ids |= {e[0] for e in notes + drops}
        names = {c["id"]: c["title"] for c in self._rows(PART_NAMES, {"ids": sorted(ids)})} if ids else {}
        out = {}
        for r in rows:
            notes, drops = decoded[r["id"]]
            out[r["id"]] = {
                "product": r["product"],
                "part_notes": [{"part": p, "name": names.get(p), "text": t} for p, t in notes],
                "drop_reasons": [{"part": p, "name": names.get(p), "reason": why, "words": w}
                                 for p, why, w in drops]}
        return out

    def changes(self) -> dict:
        return self._read(self._changes)

    def _changes(self) -> dict:
        versions = self._versions()
        current = sum(1 for v in versions if v["current"])
        forks = sorted({v["idea_id"] for v in versions if v["idea_forked"] and v["current"] and v["idea_id"]})
        fork_note = f"; {_plural(len(forks), 'idea')} with more than one current version" if forks else ""
        return {"changes": versions, "forked_ideas": forks,
                "coverage": f"all {_plural(len(versions), 'version')}, newest first ({current} current{fork_note})"}

    def _or_last_good(self, key: tuple, ask) -> dict:
        """The answer for a route that sorts. When the store changed under the sorting on every try
        (`sorting.SortingChanged`), the last answer this route gave for the same arguments goes
        out again; with none, the error goes on (docs/page-data.md, "Reading while the store changes")."""
        try:
            found = ask()
        except sorting.SortingChanged:
            if key in self._last_good:
                print(f"{LAST_GOOD_ROUTES[key[0]].format(key[1])} served the last good answer: "
                      f"the store kept changing while sorting {key[1]}", flush=True)
                return self._last_good[key]
            raise
        self._last_good.pop(key, None)
        self._last_good[key] = found
        while len(self._last_good) > LAST_GOOD_KEPT:
            del self._last_good[next(iter(self._last_good))]
        return found

    def change(self, version_id: str, last_good: bool = True) -> dict:
        """One change's page. `last_good` False is for a reader that must never answer from an earlier reading
        (Talk): `sorting.SortingChanged` then reaches it."""
        ask = lambda: self._read(lambda: self._change(version_id))
        return self._or_last_good(("change", version_id), ask) if last_good else ask()

    def _change(self, version_id: str) -> dict:
        entries = self._log_entries()[0]  # the log is read once for this answer
        found = self._change_sorted(version_id, entries)
        mine = [r for r in self._rows(CHANGES) if r["id"] == version_id]
        found.update(self._product_fields(mine)[version_id] if mine else {})
        viewer = self._viewer_laptop(self.name) != self.name   # a played copy's own name is no laptop of the change
        taken = [e["record"] for e in entries if e.get("kind") in ("own", "received") and not (viewer and e["record"].get("copy") == self.name)]
        found["laptops"], laptops_note = _laptops_of(taken, version_id, mine[0]["at"] if mine else None)
        built_note = self._add_built(found, entries, version_id)
        notes = researchstate.read_notes(demostate.Reader(self.conn), self.kinds)["notes"]
        found["based_on"] = researchstate.based_on(notes, version_id)
        found["linked_by_helpers"] = researchstate.linked_by_helpers(notes, version_id)
        if entries:  # an empty log has nothing to cover
            found["coverage"] += f"; {laptops_note}; {built_note}"
        return found

    @staticmethod
    def _add_built(found: dict, entries: list[dict], version_id: str) -> str:
        """Give each helper `built` (the works it took under the version's idea, each with its
        label) and `built_before_heard`; return the coverage words."""
        try:
            got = labels_mod.labels_of(entries, version_id)
        except labels_mod.LabelError:
            got = None
        for h in found["helpers"]:
            titles = {w["id"]: w["title"] for w in h["works"]}
            h["built"] = [{"work": w.work, "title": titles.get(w.work, w.work), "label": w.label}
                          for w in (got.labels if got else ()) if w.agent == h["id"]]
            h["built_before_heard"] = sum(1 for b in h["built"] if b["label"] == labels_mod.BEFORE_HEARD)
        if got is None:
            return "no pieces of work labelled: the change log has no record of this change"
        return f"{got.coverage()} labelled"

    def _change_sorted(self, version_id: str, entries: list[dict]) -> dict:
        try:
            res = sorting.sort_version(self.conn, version_id)
        except ValueError as e:
            if "is replaced" in str(e):
                return self._replaced(version_id)
            raise NotFound(f"no change with the id {version_id!r}") from None
        out_of = endings.out_of(entries, version_id, self._endings(entries))
        res = endings.leave_out(res, out_of)  # a listing that ended before this change was signed is out of its counts
        res = endings.leave_out(res, endings.finished_out(res, self._finished()))  # so is a finished sub-helper that has not heard it
        helpers = [self._helper_answer(a) for a in res["agents"]]
        said, overturned, listed = self._said_back(), self._overturned(), self._listed()
        cannot = sum(1 for h in helpers if not h.get("heard") and cannot_hear(h["tool"], h["id"] in listed))
        for h in helpers:
            h["said"], h["said_at"], h["said_id"] = said.get((h["id"], version_id), (None, None, None))
            h["said_overturned"] = overturned.get(h["said_id"])
        c = res["coverage"]
        return {
            "found": True, "current": True, "version": res["version"], "fork": res["fork"],
            "current_versions": res["current_versions"],
            "dropped": [{"id": d["id"], "title": d["title"]} for d in res["dropped"]],
            "helpers": helpers, "opening": self._openings(res, entries),
            "coverage": f"{c['sorted']} of {c['with_work']} helpers with work sorted; "
                        f"{c['heard']} of {c['with_work']} have heard {version_id}"
                        + (f"; {cannot_hear_words(cannot)}" if cannot else ""),
            "counts": {**c, "cannot_hear": cannot}}

    def _openings(self, res: dict, entries: list[dict]) -> dict[str, str | None]:
        """{Agent id: the first line that helper hears for this version} for every helper, with the hooks'
        own code (`hooks.version_entry`, `hooks.fill_entry`, `hooks.opening_text`), so a hook and the page
        say the same words. A helper that has heard is not told again for that version, so its line is None
        (a screen shows only when it heard) unless the change log shows the line is what it heard
        (`_same_as_heard`)."""
        from . import hooks, questionhooks
        vid = res["version"]["id"]
        below = sorting.dropped_under(self.conn, vid)
        hear = {r["agent"]: r for r in sorting.heard(self.conn, vid)}
        raw = {a["id"]: a for a in res["agents"]}
        facts = _LogFacts(entries)
        out: dict[str, str | None] = {}
        for a in self._rows(AGENTS):
            h = hear.get(a["id"])
            entry = hooks.fill_entry(hooks.version_entry(res["version"], bool(h and h["heard"])), res, below, a["id"])
            me = raw.get(a["id"])
            out[a["id"]] = None if entry["heard"] and not _same_as_heard(
                facts, a["id"], vid, entry["answer"], me["why"] if me else []) else (
                questionhooks.first_sentence(self.conn, a["id"], [vid], self.root) or hooks.opening_text(entry))
        return out

    def _replaced(self, version_id: str) -> dict:
        return {"found": True, "current": False, "version_id": version_id, "helpers": [],
                "message": f"{version_id} is replaced, so it is not sorted; ask about a current version",
                "coverage": "0 of 0 helpers sorted: the version is replaced"}

    @staticmethod
    def _helper_answer(a: dict) -> dict:
        return {"id": a["id"], "name": a["name"], "tool": a["tool"], "answer": a["answer"],
                "why": a["why"], "why_text": _why_text(a["why"]), "works": a["works"],
                "heard": a["heard"], "heard_at": a["heard_at"], "path": a["path"],
                "path_missing": a["path_missing"]}

    def decided(self, since: str | None = None) -> dict:
        """`GET /api/decided[?since=ISO]`: the listeners build's read (`gatekeeper.decided.show`, its JSON
        as it is) with each item's `overturned`."""
        from . import decided as decided_mod
        try:
            out = decided_mod.show(self.root, since)
        except decided_mod.DecidedError as e:
            raise eventstate.EventStateError(str(e), 400) from None
        overturned = self._read(self._overturned)
        for item in out.get("decided", []):
            item["overturned"] = overturned.get(item["id"])
        return out

    def _overturned(self) -> dict[str, dict]:
        """{target id: {"id", "words", "by", "at"}} for the newest Overturn of each Decided or SaidBack
        item (with `said_back`, the helper's one line about it, when it recorded one: docs/hooks.md, "An overturn");
        empty when the copy's kinds have no Overturn or no OVERTURNS link."""
        if "Overturn" not in self.kinds.fields or "OVERTURNS" not in self.kinds.links:
            return {}
        out: dict[str, dict] = {}
        for r in self._rows(OVERTURNS):  # oldest first, so the newest overturn of a target wins
            out[r["target"]] = {"id": r["id"], "words": r["words"], "by": r["by"],
                                "at": r["at"] if isinstance(r["at"], str) else None}
        if ("SaidBack", "Overturn") in self.kinds.links.get("OF", ()):
            said = {r["id"]: clean_said(r["line"]) for r in self._rows(SAID_ABOUT_OVERTURN)}  # the newest line of an overturn wins
            for item in out.values():
                if said.get(item["id"]):
                    item["said_back"] = said[item["id"]]
        return out

    def _listed(self) -> dict[str, str]:
        """{Agent id: the name of the Person who listed it} for the helpers a person listed because their
        program has no hooks; empty when the copy's kinds have no LISTED_BY link (an older copy)."""
        if "LISTED_BY" not in self.kinds.links:
            return {}
        return {r["agent"]: r["by"] for r in self._rows(LISTED)}

    def _endings(self, entries: list[dict] | None = None) -> dict[str, dict]:
        """{Agent id: {"by", "at", "rec"}} for each listing a person ended (`endings.endings`); empty when the copy's
        kinds have no ENDED_BY link (an older copy)."""
        if endings.LINK not in self.kinds.links:
            return {}
        return endings.endings(self._log_entries()[0] if entries is None else entries,
                               {r["agent"]: r["by"] for r in self._rows(ENDED)})

    def _finished(self) -> dict[str, str | None]:
        """{Agent id: the time of its latest end} for each finished sub-helper (`endings.finished_in`); empty when the copy's
        kinds lack the ENDED or REGISTERED link or the Ended item (an older copy): then nobody is finished."""
        if not ("ENDED" in self.kinds.links and "REGISTERED" in self.kinds.links and "Ended" in self.kinds.fields):
            return {}
        return endings.finished_in(self.conn)

    def _said_back(self) -> dict[tuple[str, str], tuple[str, str | None, str]]:
        """{(Agent id, Version id): (cleaned line, its time, its SaidBack id)} for the lines helpers
        recorded; empty when the copy's kinds have no SaidBack or no SAID link (a copy whose kinds
        file lacks them)."""
        if not all(k in self.kinds.fields for k in NOT_DRAWN_KINDS) or not all(
                k in self.kinds.links for k in NOT_DRAWN_LINKS):
            return {}
        out: dict[tuple[str, str], tuple[str, str | None, str]] = {}
        for r in self._rows(SAID_BACK):  # oldest first, so the newest line of a pair wins
            line = clean_said(r["line"])
            if line is not None:
                out[(r["agent"], r["version"])] = (line, r["at"] if isinstance(r["at"], str) else None, r["said"])
        return out

    # ---- helpers ----

    def helpers(self) -> dict:
        return self._read(self._helpers)

    def _helpers(self) -> dict:
        agents = self._rows(AGENTS)
        works: dict[str, dict[str, dict]] = {}
        for r in sorting.run(self.conn, sorting.WORKS):
            if r["work"] is None:
                continue
            w = works.setdefault(r["agent"], {}).setdefault(
                r["work"], {"id": r["work"], "title": r["work_title"], "at": None, "choices": []})
            if r["choice"] is not None:
                w["choices"].append({"id": r["choice"], "title": r["choice_title"]})
        seen: dict[str, str | None] = {}
        for r in self._rows(WORK_TIMES):
            if r["work"] in works.get(r["agent"], {}):  # a work written since the first query shows next read
                works[r["agent"]][r["work"]]["at"] = r["at"]
            seen[r["agent"]] = _newest(seen.get(r["agent"]), r["at"])
        for r in self._rows(HEARD_TIMES):
            seen[r["agent"]] = _newest(seen.get(r["agent"]), r["at"])
        laptops = self._laptops()
        current = [v["id"] for v in sorting.current_versions(self.conn)]
        heard = {v: {r["agent"]: r for r in sorting.heard(self.conn, v)} for v in current}
        said, overturned, listed = self._said_back(), self._overturned(), self._listed()
        entries = self._log_entries()[0]
        ended = self._endings(entries)
        out_of = {v: endings.out_of(entries, v, ended) for v in current}
        finished = self._finished()
        out = []
        for a in agents:
            info = ended.get(a["id"])
            out.append({
                "id": a["id"], "name": a["name"], "tool": a["tool"],
                "person": a["person"] or listed.get(a["id"]),  # a listed helper's owner is the person who listed it
                "laptop": laptops.get(a["id"]),
                "listed_by": listed.get(a["id"]),
                "ended": {"by": info["by"], "at": info["at"], "out_of": [v for v in current if a["id"] in out_of[v]]} if info else None,
                # a finished sub-helper is out of each current version it has not heard
                "finished": {"at": finished[a["id"]], "out_of": [v for v in current if not (heard[v].get(a["id"]) or {}).get("heard")]}
                if a["id"] in finished else None,
                "works": list(works.get(a["id"], {}).values()),
                "heard": [{"version": v, "heard": bool(h and h["heard"]), "at": h["at"] if h and h["heard"] else None,
                           "said": said.get((a["id"], v), (None, None, None))[0],
                           "said_at": said.get((a["id"], v), (None, None, None))[1],
                           "said_id": said.get((a["id"], v), (None, None, None))[2],
                           "said_overturned": overturned.get(said.get((a["id"], v), (None, None, None))[2])}
                          for v in current for h in [heard[v].get(a["id"])]],
                "last_seen": seen.get(a["id"])})
        # a listing that ended before a version was signed is out of that version's counts
        pool = [[h for h in out if not (h["ended"] and v in h["ended"]["out_of"]) and not (h["finished"] and v in h["finished"]["out_of"])]
                for v in current]
        counts = ", ".join(
            f"{sum(1 for h in pool[i] if h['heard'][i]['heard'])} of {len(pool[i])} have heard {v}"
            for i, v in enumerate(current))
        cannot = sum(1 for h in out if not any(x["heard"] for x in h["heard"]) and cannot_hear(h["tool"], h["listed_by"] is not None)
                     and not (h["ended"] and current and all(v in h["ended"]["out_of"] for v in current))
                     and not (h["finished"] and current and all(v in h["finished"]["out_of"] for v in current)))
        if cannot:
            counts += f"; {cannot_hear_words(cannot)}"
        # last seen counts the work taken and the changes heard; a sub-helper's resume mark (a Heard with no OF) counts too
        return {"helpers": out,
                "last_seen_note": "Last seen covers only work taken and changes heard; the files a hook "
                                  "records as changed and other steps are not counted, so a helper may be working without showing it here.",
                "coverage": f"{len(out)} of {len(out)} helpers" + (f"; {counts}" if counts else "")}

    def _laptops(self) -> dict[str, str]:
        """{Agent id: the copy that made it}, `laptops_in` over this copy's log."""
        return {agent: self._viewer_laptop(copy) for agent, copy in laptops_in(self._log_entries()[0]).items()}

    def _parts(self, version_id: str) -> dict[str, str]:
        replaces = next((v["replaces"] for v in self._versions() if v["id"] == version_id), [])
        return _parts_of(self.conn, version_id, replaces)

    # ---- the graph ----

    def graph(self, version_id: str | None = None) -> dict:
        return self._or_last_good(("graph", version_id), lambda: self._read(lambda: self._graph(version_id)))

    def _option_answer(self, agent: dict) -> str | None:
        return _option_answer_of(self.conn, agent, self.root)

    def _graph(self, version_id: str | None) -> dict:
        kinds = sorted(k for k in self.kinds.fields if k not in NOT_DRAWN_KINDS + ROOM_KINDS + PIN_KINDS + QUESTION_KINDS)
        links = sorted(k for k in self.kinds.links if k not in NOT_DRAWN_LINKS + ROOM_LINKS + PIN_LINKS + QUESTION_LINKS)
        item_rows = self._rows(GRAPH_ITEMS, {"kinds": kinds})
        link_rows = self._rows(GRAPH_LINKS, {"links": links, "kinds": kinds})
        # the crew's and the talk box's Agents are no helpers (docs/crew.md): the Graph leaves them out, with every link to them
        item_rows = [r for r in item_rows
                     if not ("Agent" in r["labels"] and (r["props"] or {}).get("tool") in sorting.NON_HELPER_TOOLS)]
        known = {r["id"] for r in item_rows}
        items = [{"id": r["id"], "kind": next(l for l in r["labels"] if l in self.kinds.fields),
                  "name": _display(r["props"], r["id"])} for r in item_rows]
        edges = [{"from": r["from_id"], "to": r["to_id"], "link": r["link"]}
                 for r in link_rows if r["from_id"] in known and r["to_id"] in known]
        # a Heard of nothing is a resumed sub-helper's mark (`hooks.resume_item_id`), not something heard: no lone dot
        of = {e["from"] for e in edges if e["link"] == "OF"}
        marks = {i["id"] for i in items if i["kind"] == "Heard" and i["id"] not in of}
        if marks:
            items = [i for i in items if i["id"] not in marks]
            edges = [e for e in edges if e["from"] not in marks and e["to"] not in marks]
        out = {"items": items, "links": edges, "version": version_id, "paths": [], "parts": {},
               "coverage": f"all {_plural(len(items), 'item')} and {_plural(len(edges), 'link')} "
                           f"of the {self.kinds.name} kinds"}
        if version_id is None:
            return out
        try:
            res = sorting.sort_version(self.conn, version_id)
        except ValueError as e:
            if "is replaced" in str(e):
                out["message"] = f"{version_id} is replaced, so no light runs from it"
                out["parts"] = self._parts(version_id)
                out["coverage"] += "; no paths: the version is replaced"
                return out
            raise NotFound(f"no change with the id {version_id!r}") from None
        out["parts"] = self._parts(version_id)
        entries = self._log_entries()[0]   # the log is read once for this answer
        gone = endings.out_of(entries, version_id, self._endings(entries))
        if gone:  # a listing that ended before this change was signed has no part in it: no helper, no task of its own
            out["items"] = [i for i in out["items"] if i["id"] not in gone]
            out["links"] = [e for e in out["links"] if e["from"] not in gone and e["to"] not in gone]
            out["coverage"] = (f"all {_plural(len(out['items']), 'item')} and {_plural(len(out['links']), 'link')} "
                               f"of the {self.kinds.name} kinds; {_plural(len(gone), 'ended listing')} left out")
        res = endings.leave_out(res, gone)
        done = endings.finished_out(res, self._finished())  # a finished sub-helper that has not heard it has no light: left out too
        if done:
            over = {e["to"] for e in out["links"] if e["link"] == "ENDED" and e["from"] in done}  # their end records go with them: no lone dot
            out["items"] = [i for i in out["items"] if i["id"] not in done and i["id"] not in over]
            out["links"] = [e for e in out["links"] if e["from"] not in done and e["to"] not in done and e["to"] not in over]
            out["coverage"] = (f"all {_plural(len(out['items']), 'item')} and {_plural(len(out['links']), 'link')} "
                               f"of the {self.kinds.name} kinds; " + (f"{_plural(len(gone), 'ended listing')} and " if gone else "")
                               + f"{_plural(len(done), 'finished sub-helper')} left out")
            res = endings.leave_out(res, done)
        for a in res["agents"]:
            out["paths"].append({"helper": a["id"], "name": a["name"], "answer": self._option_answer(a),
                                 "lit": bool(a["heard"]), "heard_at": a["heard_at"], "path": a["path"]})
        lit = sum(1 for p in out["paths"] if p["lit"])
        out["coverage"] += (f"; {len(out['paths'])} of {len(out['paths'])} helpers with a path, "
                            f"{lit} lit and {len(out['paths']) - lit} dark")
        return out


def _option_answer_of(conn, agent: dict, copy_dir) -> str | None:
    """The answer of a helper that has heard and whose tasks serve options, which the sorting (it reads
    parts only) leaves out: `stop` when a task's option was set aside, else `carry on`; when the sorting
    has an answer too (a task on a part), the more serious of the two (`sorting.SERIOUS`). With the
    `questions` switch off, or for any other helper, the sorting's own answer (`questionhooks`)."""
    from . import questionhooks
    if not agent["heard"] or not questionhooks.on(copy_dir):
        return agent["answer"]
    options = questionhooks.facts(conn, agent["id"], []).get("options", [])
    if not options:
        return agent["answer"]
    mine = "stop" if any(o["state"] == "set aside" for o in options) else "carry on"
    if agent["answer"] is None or sorting.SERIOUS[mine] > sorting.SERIOUS[agent["answer"]]:
        return mine
    return agent["answer"]


def _parts_of(conn, version_id: str, replaces: list[str]) -> dict[str, str]:
    """Each choice that is kept, new or dropped by the version (docs/page-data.md)."""
    now = set(sorting.live_under(conn, version_id)[0])
    before: set[str] = set()
    for r in replaces:
        before |= set(sorting.live_under(conn, r)[0])
    gone = set(sorting.dropped_under(conn, version_id)) & before
    parts = {c: ("kept" if c in before else "new") for c in now}
    parts.update({c: "dropped" for c in (before - now) | (gone - now)})
    return parts


def load_kinds_file(path: Path):
    """The copy's kinds file; the shop's kinds when the copy has none (made before kinds files)."""
    if not path.exists():
        return shop_kinds()
    try:
        return load_kinds(path.read_bytes(), str(path))
    except Exception as e:
        raise ValueError(str(e)) from None


def _why_text(why: list[dict]) -> str:
    parts = []
    for w in why:
        if w["way"] == "dropped choice":
            parts.append(f'its work serves "{sorting.short(w["choice_title"])}", which is no longer live')
        elif w["way"] == "shared file":
            names = ", ".join(f'"{sorting.short(d["title"])}"' for d in w["dropped"][:3])
            parts.append(f'its work changed {sorting.short(w["file"])}, which work for {names} also changed')
        else:
            parts.append(f'"{sorting.short(w["choice_title"])}" needs "{sorting.short(w["needed_title"])}", '
                         "which is no longer live")
    return "; ".join(dict.fromkeys(parts))
