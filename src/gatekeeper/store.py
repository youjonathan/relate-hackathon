"""The one writer of the Relate store: gathers facts, applies one action, dumps a snapshot."""

import dataclasses
import hashlib
import json
import os
import re
from dataclasses import dataclass
from typing import Literal

import relate

from .actions import (Action, AddIfAbsent, AddItem, AddLink, AttachedLink, ChangeOfMind,
                      EditField, Facts, InvalidAction, PersonStatement, RemoveItem, RemoveLink,
                      named_item_id, validate, validate_with_facts)
from .changes import (ChangeError, ChangeFacts, Statement, check_facts, ids_named, require_based_on,
                      require_questions)
from .cypher import (statement_for, statements_for_answers, statements_for_change,
                     statements_for_ending, statements_for_judgment, statements_for_listing,
                     statements_for_overturn,
                     statements_for_demo_run, statements_for_demo_steps, statements_for_event)
from . import demo, event, questions
from .demo import DemoFacts, DemoRun, StepFact
from .kinds import Kinds
from . import clashes, permissions, records
from .schema import (IDENTIFIER, INT_MAX, INT_MIN, ITEM_ID, SHOP, SYSTEM_KINDS, SYSTEM_LINKS,
                     is_value)
from .slips import HELPER_NAME

REFUSAL_STEPS = ("slip", "invalid")


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True)


def same_snapshot(a: dict, b: dict) -> bool:
    """Equal by canonical JSON, so `true` and `1` (or `1` and `1.0`) are different."""
    return _canonical(a) == _canonical(b)


@dataclass(frozen=True)
class ApplyResult:
    outcome: Literal["applied", "stale", "invalid"]
    detail: str
    current_value: str | int | float | bool | None = None


@dataclass(frozen=True)
class RefusalItem:
    """One refused request, ready to be written into the graph as a Refusal item."""

    refusal_id: str
    helper: str
    slip_version: int | None
    missing: tuple[str, ...]
    headline: str
    reason: str
    step: str  # "slip" or "invalid"
    origin_copy: str
    origin_seq: int
    action_json: str  # the refused action as canonical JSON text
    target_id: str | None
    at: str


class DuplicateRefusal(ValueError):
    """A Refusal with that id is already in the graph; nothing was written."""


@dataclass(frozen=True)
class ClashItem:
    """One clash, ready to be written into the graph: the field and the two sides.

    Each side is `(copy, seq, helper, value)`: the latest record its copy wrote for the field.
    The id comes from the clash's base (`clash_id_for`), so both copies name it the same.
    Sides are kept sorted by copy, so the same clash given in either order is the same item.
    """

    clash_id: str
    item_id: str
    field: str
    sides: tuple[tuple[str, int, str, str | int | float | bool],
                 tuple[str, int, str, str | int | float | bool]]

    def __post_init__(self):
        if len(self.sides) != 2:
            raise ValueError("a clash has exactly two sides")
        object.__setattr__(self, "sides", tuple(sorted(
            (tuple(s) for s in self.sides), key=lambda s: (s[0], s[1]))))


class DuplicateClash(ValueError):
    """A Clash with that id is already in the graph; nothing was written."""


class ClashError(ValueError):
    """A settlement that does not fit the Clash it names; nothing was written."""


# ---- fixed ids for system items --------------------------------------------

def _fit(prefix: str, rest: str, hash_basis: str | None = None) -> str:
    """`<prefix>-<rest>` if `rest` is short and clean enough to never look like a shortened
    id; otherwise a shortened, hashed form.

    The shortened form is always 64 characters: what fits of `rest` (lowercased, bad
    characters turned into hyphens, padded with hyphens), a hyphen, then 16 hex characters
    of the sha256 of the full original text. The plain form is used only when `rest` is no
    longer than the part the shortened form keeps, so a plain id is always shorter than any
    shortened one and two different texts never give the same id.
    """
    plain = f"{prefix}-{rest}"
    room = 64 - len(prefix) - 1 - 1 - 16
    if ITEM_ID.fullmatch(plain) and len(rest) <= room:
        return plain
    digest = hashlib.sha256((hash_basis or plain).encode("utf-8", "surrogatepass")).hexdigest()[:16]
    clean = re.sub(r"[^a-z0-9-]", "-", rest.lower())
    return f"{prefix}-{clean[:room].ljust(room, '-')}-{digest}"


def helper_item_id(name: str) -> str:
    return _fit("helper", name)


def slip_item_id(helper: str, version: int) -> str:
    return _fit("slip", f"{helper}-v{version}")


def slipline_item_id(helper: str, version: int, line: str) -> str:
    h = hashlib.sha256(line.encode("utf-8", "surrogatepass")).hexdigest()[:12]
    return _fit("slipline", f"{helper}-v{version}-{h}")


def kind_item_id(name: str) -> str:
    return _fit("kind", name.lower())


def field_item_id(kind: str, field: str) -> str:
    return _fit("field", f"{kind.lower()}-{field}")


def refusal_id_for(origin_copy: str, origin_seq: int) -> str:
    return _fit("refusal", f"{origin_copy}-{origin_seq}")


CLOSED_NOTE = "closed: the item was removed"


def clash_id_for(item_id: str, field: str, base: list) -> str:
    """`clash-` and 16 hex of the sha256 of the canonical JSON of `[item_id, field, base]`:
    `base` is the base vector, a list of `[copy, seq]` pairs (for each copy, the newest write
    of the field that both sides had seen), sorted by copy."""
    digest = hashlib.sha256(_canonical_bytes(
        [item_id, field, sorted([c, n] for c, n in base)])).hexdigest()[:16]
    return f"clash-{digest}"


def clash_value_id_for(clash_id: str, copy: str) -> str:
    """One ClashValue per side of a clash, named by the clash and the side's copy, so the id
    stays the same when the side moves to a newer record."""
    return _fit("clashvalue", f"{clash_id}-{copy}")


def _canonical_bytes(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8", "surrogatepass")


# The one question "why was this refused?": the refusal, its helper, the slip version, the
# slip lines it lacked and the item it touched (null when there is none).
WHY_REFUSED = (
    "MATCH (r:Refusal {id: $id})-[:BY]->(h:Helper) "
    "OPTIONAL MATCH (r)-[:UNDER]->(s:Slip) "
    "OPTIONAL MATCH (r)-[:NEEDED]->(l:SlipLine) "
    "OPTIONAL MATCH (r)-[:TOUCHED]->(t) "
    "RETURN r.headline AS headline, r.reason AS reason, r.step AS step, "
    "h.name AS helper, s.version AS slip_version, "
    "collect(DISTINCT l.text) AS missing_lines, "
    "t.id AS touched_id, "
    "CASE WHEN t IS NULL THEN null ELSE labels(t)[0] END AS touched_kind"
)


class Store:
    """One Relate directory store opened for writing (the single writer).

    A Relate connection belongs to the thread that opened it: create, use and close a
    Store on one thread only.
    """

    def __init__(self, conn, kinds: Kinds = SHOP):
        self._conn = conn
        self.kinds = kinds
        self.kinds_history = [kinds.sha256]  # sha256 of every kinds in force on this store, first first

    @classmethod
    def open(cls, path: str | os.PathLike, kinds: Kinds = SHOP, *, index: bool = True) -> "Store":
        """Open the graph at `path`. It makes the indexes unless `index` is False (a look at a
        graph that must not be changed)."""
        os.makedirs(path, exist_ok=True)
        store = cls(relate.connect(str(path)), kinds)
        try:
            if index:
                store.ensure_index()  # every start and every rebuild opens the graph this way
        except BaseException:
            store._conn.close()
            raise
        return store

    def set_kinds(self, kinds: Kinds) -> None:
        """From now on this store checks and writes by `kinds`, a newer file that only adds
        (`kindsupgrade.step` has checked that): the indexes for any new kind are made, and the
        permission layer is not touched (the caller remakes it, `project_permissions`)."""
        self.kinds = kinds
        self.kinds_history.append(kinds.sha256)
        self.ensure_index()

    # ---- the index on item names -------------------------------------------

    def index_kinds(self) -> list[str]:
        """The kinds that get an index on `id`: the copy's own kinds, then the gatekeeper's."""
        return [*self.kinds.fields, *(k for k in SYSTEM_KINDS if k not in self.kinds.fields)]

    @staticmethod
    def _index_name(kind: str) -> str:
        return f"item_id_{kind}"

    def ensure_index(self) -> None:
        """Make an index on `id` for every kind, if it is not there (it is kept for the life
        of the graph folder, and filled from the items already there). Relate 1.3.0 uses an
        index only when the query names the label, so `find_item` asks each kind in turn."""
        for kind in self.index_kinds():
            if not IDENTIFIER.match(kind):
                raise ValueError(f"bad kind name {kind!r}")
            self._conn.execute(f"CREATE INDEX `{self._index_name(kind)}` IF NOT EXISTS "
                               f"FOR (n:`{kind}`) ON (n.id)")

    def index_names(self) -> list[str]:
        """The names of the item-name indexes the graph holds (sorted), for a check."""
        rows = self._conn.execute("SHOW INDEXES").fetchall()
        return sorted(r["name"] for r in rows if str(r["name"]).startswith("item_id_"))

    @property
    def connection(self):
        """The open Relate connection (for read-only questions such as the sorting)."""
        return self._conn

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---- reading -----------------------------------------------------------

    def _kind_and_creator(self, item_id: str) -> tuple[str | None, str | None]:
        rows = self._find_rows(item_id)
        if not rows:
            return None, None
        return rows[0]["labels"][0], rows[0]["created_by"]

    def _find_rows(self, item_id: str, indexed: bool = True) -> list:
        """Rows (`labels`, `created_by`) for the items with this id, by the index on each kind's
        `id`. `indexed=False` asks as the code did before the index (a look at every item); it
        is for the timing in `docs/sync.md` only."""
        if not indexed:
            return self._conn.execute(
                "MATCH (n {id: $id}) RETURN labels(n) AS labels, n.created_by AS created_by",
                {"id": item_id}).fetchall()
        query = " UNION ALL ".join(
            f"MATCH (n:`{k}` {{id: $id}}) RETURN labels(n) AS labels, n.created_by AS created_by"
            for k in self.index_kinds())
        return self._conn.execute(query, {"id": item_id}).fetchall()

    def _kind(self, item_id: str) -> str | None:
        return self._kind_and_creator(item_id)[0]

    def facts_for(self, action: Action) -> Facts:
        """What the store says about the items an action touches.

        `attached_links` leaves out history links: any link of a system type, or whose
        other end is a system kind. A Refusal's TOUCHED link to an item is history; it must
        not make the item impossible to remove, since no slip can grant unlinking a system
        link. Removing the item (DETACH DELETE) drops that link, and the Refusal keeps the
        item's id in its `target_id` field.
        """
        match action:
            case AddItem() | AddIfAbsent() | EditField() | RemoveItem():
                kind, creator = self._kind_and_creator(action.item_id)
                attached: tuple[AttachedLink, ...] = ()
                if isinstance(action, RemoveItem) and kind is not None:
                    rows = self._conn.execute(
                        f"MATCH (n:`{kind}` {{id: $id}})-[r]-(m) RETURN type(r) AS type, "
                        "CASE WHEN startNode(r) = n THEN 'out' ELSE 'in' END AS direction, "
                        "labels(m) AS labels, m.id AS other_id",
                        {"id": action.item_id}).fetchall()
                    attached = tuple(sorted(
                        (AttachedLink(r["type"], r["direction"], r["labels"][0], r["other_id"])
                         for r in rows
                         if r["type"] not in SYSTEM_LINKS
                         and r["labels"][0] not in SYSTEM_KINDS),
                        key=lambda a: (a.link, a.direction, a.other_id)))
                return Facts(target_kind=kind, target_created_by=creator,
                             attached_links=attached)
            case AddLink() | RemoveLink():
                return Facts(from_kind=self._kind(action.from_id),
                             to_kind=self._kind(action.to_id))
            case ChangeOfMind():
                return Facts()  # a change reads the graph through `change_facts`
            case PersonStatement():
                return Facts()  # a demo statement reads it through `demo_facts`
        raise InvalidAction(f"not an action: {action!r}")

    def top_choices(self, version_id: str) -> list[str]:
        """The ids of the choices that are PART_OF a version itself, sorted."""
        return sorted(r["id"] for r in self._conn.execute(
            "MATCH (c:Choice)-[:PART_OF]->(:Version {id: $v}) RETURN c.id AS id",
            {"v": version_id}).fetchall())

    def change_facts(self, st: Statement) -> ChangeFacts:
        """What the graph says about the items a statement names, for `changes.check_facts`."""
        ids = ids_named(st)
        kind_of: dict[str, str | None] = {i: None for i in ids}
        for r in self._conn.execute(
                "MATCH (n) WHERE n.id IN $ids RETURN n.id AS id, labels(n) AS labels",
                {"ids": ids}).fetchall():
            kind_of[r["id"]] = r["labels"][0]
        choices: frozenset[str] = frozenset()
        idea = None
        if st.replaces:
            choices = frozenset(r["id"] for r in self._conn.execute(
                "MATCH (c:Choice)-[:PART_OF]->(:Version {id: $v}) RETURN c.id AS id",
                {"v": st.replaces}).fetchall())
            rows = self._conn.execute(
                "MATCH (:Version {id: $v})-[:OF]->(i:Idea) RETURN i.id AS id",
                {"v": st.replaces}).fetchall()
            idea = rows[0]["id"] if len(rows) == 1 else None
        versions = self._conn.execute(
            "MATCH (v:Version)-[:OF]->(:Idea {id: $i}) RETURN count(v) AS c",
            {"i": st.idea}).fetchall()[0]["c"]
        kept: frozenset[str] = frozenset()
        dropped: frozenset[str] = frozenset()
        if st.replaces and (st.part_notes or st.drop_reasons or st.needs or questions.asked_under(st)):
            kept = frozenset(self._nested(st.stays)) - set(st.goes)
            dropped = frozenset(self._nested(st.goes)) - kept
        refused: frozenset[str] = frozenset()
        absent = [n for n in (*st.based_on, *questions.notes_named(st)) if kind_of.get(n) is None]
        if absent:  # a cited note this copy does not hold, but refused when it arrived
            refused = frozenset(r["id"] for r in self._conn.execute(
                "MATCH (r:Refusal) WHERE r.target_id IN $ids RETURN DISTINCT r.target_id AS id",
                {"ids": absent}).fetchall())
        return ChangeFacts(kind_of, choices, idea, versions, kept, dropped, refused,
                           self._option_questions(st))

    def _option_questions(self, st: Statement) -> dict[str, str]:
        """For each option a statement's picks name, the question it is an option of (read only
        when the statement has picks)."""
        if not st.picks:
            return {}
        return {r["id"]: r["question"] for r in self._conn.execute(
            "MATCH (o:Option)-[:OPTION_OF]->(q:Question) WHERE o.id IN $ids "
            "RETURN o.id AS id, q.id AS question", {"ids": [p.option for p in st.picks]}).fetchall()}

    def event_facts(self, st: event.Statement) -> event.EventFacts:
        """What the graph says about the items an event or answers statement names, for
        `event.check_facts`."""
        from . import sorting  # the live parts are the sorting's own question
        conn = self._conn
        ids = event.ids_named(st)
        kind_of: dict[str, str | None] = {i: None for i in ids}
        for r in conn.execute("MATCH (n) WHERE n.id IN $ids RETURN n.id AS id, labels(n) AS labels",
                              {"ids": ids}).fetchall():
            kind_of[r["id"]] = r["labels"][0]
        if isinstance(st, event.EventStatement):
            lines: dict[str, event.LineFact] = {}
            for e in st.lines:
                if kind_of[e.id] != "ScoringLine":
                    continue
                r = conn.execute(
                    "MATCH (l:ScoringLine {id: $i}) RETURN l.source AS source, l.points AS points, "
                    "l.name AS name, l.words AS words", {"i": e.id}).fetchall()[0]
                listed = bool(conn.execute(
                    "MATCH (:ScoringLine {id: $i})-[:LISTED_IN]->(x:Event) RETURN x.id AS id",
                    {"i": e.id}).fetchall())
                lines[e.id] = event.LineFact(r["source"], r["points"], r["name"], r["words"],
                                             listed)
            items: dict[str, event.ItemFact] = {}
            for e in st.items:
                if kind_of[e.id] != "RequiredItem":
                    continue
                r = conn.execute(
                    "MATCH (l:RequiredItem {id: $i}) RETURN l.source AS source, l.words AS words",
                    {"i": e.id}).fetchall()[0]
                listed = bool(conn.execute(
                    "MATCH (:RequiredItem {id: $i})-[:LISTED_IN]->(x:Event) RETURN x.id AS id",
                    {"i": e.id}).fetchall())
                items[e.id] = event.ItemFact(r["source"], r["words"], listed)
            return event.EventFacts(kind_of, lines=lines, items=items)
        if isinstance(st, event.EndingStatement):
            rows = conn.execute("MATCH (a:Agent {id: $a})-[:LISTED_BY]->(p:Person) RETURN p.name AS by",
                                {"a": st.agent}).fetchall() if "LISTED_BY" in self.kinds.links else []
            ended = bool(conn.execute("MATCH (a:Agent {id: $a})-[:ENDED_BY]->(:Person) RETURN a.id AS id",
                                      {"a": st.agent}).fetchall()) if "ENDED_BY" in self.kinds.links else False
            return event.EventFacts(kind_of, listed_by=rows[0]["by"] if rows else None, ended=ended)
        if isinstance(st, event.ListingStatement):
            taken = bool(conn.execute(f"MATCH (a:Agent {{name: $n}}) {self._not_ended('a')}RETURN a.id AS id", {"n": st.name}).fetchall())
            live: set[str] = set()
            if kind_of.get(st.part) == "Choice":
                for v in sorting.current_versions(conn):
                    live |= set(sorting.live_under(conn, v["id"])[0])
            return event.EventFacts(kind_of, live_parts=frozenset(live), name_taken=taken)
        if isinstance(st, event.OverturnStatement):
            refused = frozenset()
            if kind_of.get(st.target) is None:  # a target this copy does not hold, but refused when it arrived
                refused = frozenset(r["id"] for r in conn.execute(
                    "MATCH (r:Refusal) WHERE r.target_id = $id RETURN DISTINCT r.target_id AS id",
                    {"id": st.target}).fetchall())
            return event.EventFacts(kind_of, refused=refused)
        if isinstance(st, event.JudgmentStatement):
            in_current = bool(conn.execute(
                "MATCH (:ScoringLine {id: $l})-[:LISTED_IN]->(:Event) RETURN 1 AS x",
                {"l": st.line}).fetchall())
            replaced = None
            if st.replaces:
                rows = conn.execute(
                    "MATCH (:Judgment {id: $j})-[:JUDGES]->(l:ScoringLine) RETURN l.id AS id",
                    {"j": st.replaces}).fetchall()
                replaced = rows[0]["id"] if len(rows) == 1 else None
            card = None
            if st.card:
                rows = conn.execute(
                    "MATCH (:Card {id: $c})-[:ASKS_ABOUT]->(l:ScoringLine) RETURN l.id AS id",
                    {"c": st.card}).fetchall()
                card = rows[0]["id"] if len(rows) == 1 else None
            absent = [n for n in (*st.evidence, *([st.card] if st.card else []))
                      if kind_of.get(n) is None]
            refused: frozenset[str] = frozenset()
            if absent:  # a named note or card this copy does not hold, but refused when it arrived
                refused = frozenset(r["id"] for r in conn.execute(
                    "MATCH (r:Refusal) WHERE r.target_id IN $ids RETURN DISTINCT r.target_id AS id",
                    {"ids": absent}).fetchall())
            return event.EventFacts(kind_of, line_in_current=in_current, replaced_line=replaced,
                                    card_line=card, refused=refused)
        idea = None
        if st.replaces:
            rows = conn.execute(
                "MATCH (:Answers {id: $a})-[:ANSWERS_IDEA]->(i:Idea) RETURN i.id AS id",
                {"a": st.replaces}).fetchall()
            idea = rows[0]["id"] if len(rows) == 1 else None
        live: set[str] = set()
        if any(kind_of[t] == "Choice" for t, _ in st.marks):
            for r in conn.execute(
                    "MATCH (v:Version)-[:OF]->(:Idea {id: $i}) RETURN v.id AS id",
                    {"i": st.idea}).fetchall():
                live |= set(sorting.live_under(conn, r["id"])[0])
        steps = [t for t, _ in st.marks if kind_of[t] == "DemoStep"]
        step_ideas: dict[str, set[str]] = {}
        for r in conn.execute(
                "MATCH (s:DemoStep)-[:STEP_OF]->(:Demo)-[:OF]->(i:Idea) WHERE s.id IN $ids "
                "RETURN s.id AS step, i.id AS idea", {"ids": steps}).fetchall():
            step_ideas.setdefault(r["step"], set()).add(r["idea"])
        listed_ids = frozenset(r["id"] for r in conn.execute(
            "MATCH (x)-[:LISTED_IN]->(:Event {id: $e}) WHERE x.id IN $ids RETURN x.id AS id",
            {"e": st.event, "ids": [g for _, g in st.marks]}).fetchall())
        return event.EventFacts(
            kind_of, replaced_idea=idea, live_parts=frozenset(live),
            step_ideas={k: frozenset(v) for k, v in step_ideas.items()}, in_event=listed_ids)

    def demo_facts(self, st: demo.Statement) -> DemoFacts:
        """What the graph says about the items a demo statement names, for `demo.check_facts`.
        An event or answers statement is read by `event_facts`, which this hands it to."""
        if demo._is_event_kind(st):
            return self.event_facts(st)
        from . import sorting  # the live parts are the sorting's own question
        conn = self._conn
        ids = demo.ids_named(st)
        kind_of: dict[str, str | None] = {i: None for i in ids}
        for r in conn.execute("MATCH (n) WHERE n.id IN $ids RETURN n.id AS id, labels(n) AS labels",
                              {"ids": ids}).fetchall():
            kind_of[r["id"]] = r["labels"][0]
        if isinstance(st, DemoRun):
            return DemoFacts(kind_of)
        idea = None
        if st.replaces:
            rows = conn.execute("MATCH (:Demo {id: $d})-[:OF]->(i:Idea) RETURN i.id AS id",
                                {"d": st.replaces}).fetchall()
            idea = rows[0]["id"] if len(rows) == 1 else None
        live: set[str] = set()
        if any(kind_of[e.id] is None for e in st.steps):
            for r in conn.execute(
                    "MATCH (v:Version)-[:OF]->(:Idea {id: $i}) RETURN v.id AS id",
                    {"i": st.idea}).fetchall():
                live |= set(sorting.live_under(conn, r["id"])[0])
        steps: dict[str, StepFact] = {}
        for e in st.steps:
            if kind_of[e.id] != "DemoStep":
                continue
            title = conn.execute("MATCH (s:DemoStep {id: $s}) RETURN s.title AS t",
                                 {"s": e.id}).fetchall()[0]["t"]
            parts = frozenset(r["id"] for r in conn.execute(
                "MATCH (:DemoStep {id: $s})-[:SHOWS]->(c:Choice) RETURN c.id AS id",
                {"s": e.id}).fetchall())
            ideas = frozenset(r["id"] for r in conn.execute(
                "MATCH (:DemoStep {id: $s})-[:STEP_OF]->(:Demo)-[:OF]->(i:Idea) RETURN i.id AS id",
                {"s": e.id}).fetchall())
            steps[e.id] = StepFact(title, parts, ideas)
        return DemoFacts(kind_of, idea, frozenset(live), steps)

    def _nested(self, roots) -> list[str]:
        """The choices given and every choice nested under one of them (PART_OF a choice), one
        link at a time."""
        found = list(dict.fromkeys(roots))
        frontier = list(found)
        while frontier:
            rows = self._conn.execute(
                "MATCH (c:Choice)-[:PART_OF]->(p:Choice) WHERE p.id IN $frontier "
                "RETURN DISTINCT c.id AS id", {"frontier": frontier}).fetchall()
            frontier = [r["id"] for r in rows if r["id"] not in found]
            found += frontier
        return found

    def snapshot(self) -> dict:
        """A canonical, sorted, JSON-safe dump of the whole graph.

        Every node (a node with no `id` is kept, marked `"no_id": true`), all its labels
        sorted, every property, and every link with its properties. A link with no
        properties is `[from_id, type, to_id]`; one with properties has them as a fourth
        element. Compare snapshots with `same_snapshot`, never with `==` on loose values.
        """
        items = []
        for r in self._conn.execute(
                "MATCH (n) RETURN labels(n) AS labels, properties(n) AS props").fetchall():
            props = dict(r["props"])
            item = {"labels": sorted(r["labels"]), "id": props.pop("id", None),
                    "fields": dict(sorted(props.items()))}
            if item["id"] is None:
                item["no_id"] = True
            items.append(item)
        items.sort(key=lambda i: (_canonical(i["id"]), _canonical(i)))
        links = []
        for r in self._conn.execute(
                "MATCH (a)-[r]->(b) RETURN a.id AS f, type(r) AS t, b.id AS to, "
                "properties(r) AS props").fetchall():
            link = [r["f"], r["t"], r["to"]]
            if r["props"]:
                link.append(dict(sorted(r["props"].items())))
            links.append(link)
        links.sort(key=_canonical)
        return {"items": items, "links": links}

    # ---- writing -----------------------------------------------------------

    def apply(self, action: Action, helper: str, facts: Facts | None = None,
              at: str | None = None, origin: str | None = None, local: bool = False) -> ApplyResult:
        """Apply one action as one statement in one transaction; never a partial write.

        `at` and `origin` are the record's own time and copy: an add-only copy sets an item's
        `at` field from the first and checks the new item's id against the second. `local` is a new
        request on this copy: only then is a helper name already held by an Agent refused. An
        `add_if_absent` for an item already there writes nothing and is `applied`."""
        try:
            self._refuse_for_listed(action, local)
            actual = self.facts_for(action)
        except InvalidAction as e:
            return ApplyResult("invalid", str(e))
        if facts is not None and facts != actual:
            return ApplyResult("invalid", "the facts passed in are out of date; nothing written")
        facts = actual
        try:
            validate(action, self.kinds, origin)
            validate_with_facts(action, facts, self.kinds)
            if isinstance(action, AddIfAbsent) and facts.target_kind is not None:
                return ApplyResult("applied", f"{action.item_id} was already there")
            statement, params = statement_for(action, helper, facts, self.kinds, at, origin)
        except InvalidAction as e:
            return ApplyResult("invalid", str(e))

        conn = self._conn
        conn.autocommit = False
        try:
            cur = conn.execute(statement, params)
            rows = cur.fetchall()
            stats = cur.stats
            result = self._judge(action, rows, stats)
            if result.outcome == "applied":
                conn.commit()
            else:
                conn.rollback()
            if result.outcome == "stale":
                result = ApplyResult("stale", result.detail, self._current_value(action))
            return result
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.autocommit = True

    def _not_ended(self, var: str) -> str:
        """A WHERE clause that leaves out a listing that has ended (its name may be listed again); empty on a copy
        whose kinds have no ENDED_BY (`docs/listed-helpers.md`)."""
        if "ENDED_BY" not in self.kinds.links:
            return ""
        return f"WHERE NOT EXISTS {{ MATCH ({var})-[:ENDED_BY]->(:Person) }} "

    def _refuse_for_listed(self, action: Action, local: bool = False) -> None:
        """A listed helper (a person's signed listing: an Agent with a LISTED_BY link) has no hooks and no
        key, so no helper may write a link that starts at it or at its listed Work, and no helper may make
        an Agent with a listed helper's kind of id (`docs/listed-helpers.md`). A new request on this copy
        cannot make an Agent with the name of a listed helper (two hook sessions may share a name: they are told apart by id); a record from another copy is never
        refused for a name, so the copies agree."""
        if isinstance(action, (AddItem, AddIfAbsent)) and action.kind == "Agent":
            if action.item_id.rsplit("-", 1)[-1].startswith(event.LISTED_ID_MARK):
                raise InvalidAction("an id that begins agent-<copy>-listed is a listed helper's: only a person's "
                                    "signed listing makes one, so no helper can add it")
            name = action.fields.get("name")
            if local and isinstance(name, str) and self._kind(action.item_id) is None and self._conn.execute(
                    f"MATCH (a:Agent {{name: $n}})-[:LISTED_BY]->(:Person) {self._not_ended('a')}RETURN a.id AS id", {"n": name}).fetchall():
                raise InvalidAction(f"a helper named {name} is already here, so that name cannot be used: "
                                    "choose another name")
        # every link a helper writes starting at a listed Agent or at its listed Work is refused: only the person's
        # `list-helper` statement writes them (`docs/listed-helpers.md`)
        if isinstance(action, AddLink) and "LISTED_BY" in self.kinds.links:
            rows = self._conn.execute(
                "MATCH (a:Agent {id: $id})-[:LISTED_BY]->(:Person) RETURN a.id AS id", {"id": action.from_id}).fetchall()
            rows = rows or self._conn.execute(
                "MATCH (a:Agent)-[:LISTED_BY]->(:Person) MATCH (a)-[:TOOK]->(w:Work {id: $id}) RETURN w.id AS id",
                {"id": action.from_id}).fetchall()
            if rows:
                raise InvalidAction(f"{action.from_id} belongs to a helper a person listed: it has no hooks and cannot hear, "
                                    f"so only the person's listing writes links from it ({action.link} is refused)")

    def apply_change(self, st: Statement, at: str, origin: str) -> ApplyResult:
        """Check a change of mind against the graph, then write all of it in one transaction:
        the Version (with the Idea when `idea_title` is given), its links, the new choices,
        the Person and SIGNED_BY. All or nothing. The statement's signature is checked by the
        caller, never here."""
        try:
            require_based_on(st, self.kinds)  # before the graph is asked, so the line names the kinds
            require_questions(st, self.kinds)
            facts = self.change_facts(st)
            check_facts(st, facts, origin)
            person_id = named_item_id("Person", {"name": st.person}, self.kinds)
            if self._kind(person_id) not in (None, "Person"):
                raise ChangeError(f"id {person_id} is already taken by something else")
            steps = statements_for_change(st, st.person, person_id, at, self.kinds,
                                          notes={n for n in (*st.based_on, *questions.notes_named(st))
                                                 if facts.kind_of.get(n) in ("ResearchNote", "Raised")})
        except InvalidAction as e:
            return ApplyResult("invalid", str(e))
        if (failed := self._write_batch(steps, "the change")) is not None:
            return failed
        what = f"signed version {st.version}" + (f" of idea {st.idea}" if st.idea_title else "")
        return ApplyResult("applied", f"{st.person} {what}")

    def apply_person_statement(self, st: demo.Statement, at: str, origin: str, arrived: bool = False) -> ApplyResult:
        """Check a person's statement (demo steps, a demo run, an event or answers) against the graph, then write all of
        it in one transaction, as `apply_change` does for a change. The statement's signature is
        checked by the caller, never here. `arrived` is a record from another copy or one replayed: a
        listing is then never refused because another helper holds its name (`docs/listed-helpers.md`)."""
        try:
            facts = self.demo_facts(st)
            if arrived and isinstance(st, event.ListingStatement):
                facts = dataclasses.replace(facts, name_taken=False)
            demo.check_facts(st, facts, origin)
            person_id = named_item_id("Person", {"name": st.person}, self.kinds)
            if self._kind(person_id) not in (None, "Person"):
                raise ChangeError(f"id {person_id} is already taken by something else")
            if isinstance(st, event.EventStatement):
                steps = statements_for_event(
                    st, {e.id for e in st.lines if facts.kind_of[e.id] is None},
                    {e.id for e in st.items if facts.kind_of[e.id] is None}, person_id, at,
                    self.kinds)
            elif isinstance(st, event.ListingStatement):
                steps = statements_for_listing(st, person_id, at, self.kinds)
            elif isinstance(st, event.EndingStatement):
                steps = statements_for_ending(st, person_id, at, self.kinds)
            elif isinstance(st, event.OverturnStatement):
                steps = statements_for_overturn(st, person_id, at, self.kinds,
                                                absent=facts.kind_of.get(st.target) is None)
            elif isinstance(st, event.JudgmentStatement):
                steps = statements_for_judgment(
                    st, person_id, at, self.kinds,
                    absent=frozenset(n for n in (*st.evidence, st.card) if n and facts.kind_of.get(n) is None))
            elif isinstance(st, event.AnswersStatement):
                steps = statements_for_answers(
                    st, {t: facts.kind_of[t] for t, _ in st.marks},
                    {g: facts.kind_of[g] for _, g in st.marks}, person_id, at, self.kinds)
            elif isinstance(st, DemoRun):
                steps = statements_for_demo_run(st, person_id, at, self.kinds)
            else:
                new = {e.id for e in st.steps if facts.kind_of[e.id] is None}
                steps = statements_for_demo_steps(st, new, person_id, at, self.kinds)
        except InvalidAction as e:
            return ApplyResult("invalid", str(e))
        if (failed := self._write_batch(steps, "the statement")) is not None:
            return failed
        if isinstance(st, event.EventStatement):
            return ApplyResult("applied", f"{st.person} signed the event {st.event}")
        if isinstance(st, event.EndingStatement):
            return ApplyResult("applied", f"{st.person} ended the listing of {st.agent}")
        if isinstance(st, event.ListingStatement):
            return ApplyResult("applied", f"{st.person} listed the helper {st.name} ({st.program}) with the task {st.title!r}")
        if isinstance(st, event.OverturnStatement):
            return ApplyResult("applied", f"{st.person} signed the overturn {st.overturn} of {st.target}")
        if isinstance(st, event.JudgmentStatement):
            return ApplyResult("applied", f"{st.person} signed the judgment {st.judgment} on "
                                          f"scoring line {st.line}")
        if isinstance(st, event.AnswersStatement):
            return ApplyResult("applied", f"{st.person} signed the answers {st.answers} of idea "
                                          f"{st.idea} for event {st.event}")
        if isinstance(st, DemoRun):
            return ApplyResult("applied", f"{st.person} ran step {st.step}: it worked")
        return ApplyResult("applied", f"{st.person} signed the demo steps {st.demo} of idea "
                                      f"{st.idea}")

    def _write_batch(self, steps, what: str) -> ApplyResult | None:
        """Run a statement's writes in one transaction, all or nothing; an `invalid` result if
        one could not be written, else None."""
        conn = self._conn
        conn.autocommit = False
        try:
            for statement, params, made in steps:
                cur = conn.execute(statement, params)
                cur.fetchall()
                stats = cur.stats
                if made and stats["nodes_created"] + stats["relationships_created"] != made:
                    raise InvalidAction(f"a link or item of {what} could not be written")
            conn.commit()
        except InvalidAction as e:
            conn.rollback()
            return ApplyResult("invalid", str(e))
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.autocommit = True
        return None

    def apply_refusal(self, item: RefusalItem) -> None:
        """Write one refusal and what it points at, in one transaction; raise on any error.

        The Helper, Slip and SlipLine items are MERGEd (shared between refusals); the
        Refusal is CREATEd. A Refusal id that already exists raises DuplicateRefusal with
        nothing written. Only fixed labels appear in the statements; every value is a
        parameter.
        """
        self._check_refusal(item)
        helper_id = helper_item_id(item.helper)
        slip_id = (slip_item_id(item.helper, item.slip_version)
                   if item.slip_version is not None else None)
        missing = list(dict.fromkeys(item.missing))
        conn = self._conn
        conn.autocommit = False
        try:
            if self._kind(item.refusal_id) is not None:  # any kind: ids are one namespace
                raise DuplicateRefusal(f"refusal {item.refusal_id} already exists")
            wanted = [(helper_id, "Helper")]
            if slip_id is not None:
                wanted.append((slip_id, "Slip"))
                wanted += [(slipline_item_id(item.helper, item.slip_version, line), "SlipLine")
                           for line in missing]
            for item_id, kind in wanted:
                if self._kind(item_id) not in (None, kind):
                    raise ValueError(f"id {item_id} is already used by another kind of item")
            conn.execute("MERGE (h:Helper {id: $id}) SET h.name = $name",
                         {"id": helper_id, "name": item.helper})
            if slip_id is not None:
                conn.execute(
                    "MATCH (h:Helper {id: $h}) MERGE (s:Slip {id: $id}) "
                    "SET s.helper = $helper, s.version = $version MERGE (h)-[:HAS_SLIP]->(s)",
                    {"h": helper_id, "id": slip_id, "helper": item.helper,
                     "version": item.slip_version})
                for line in missing:
                    line_id = slipline_item_id(item.helper, item.slip_version, line)
                    props = permissions.safe_line_props(line, self.kinds)
                    conn.execute(
                        "MATCH (s:Slip {id: $s}) MERGE (l:SlipLine {id: $id}) "
                        "SET l += $props MERGE (s)-[:LACKS]->(l)",
                        {"s": slip_id, "id": line_id, "props": props})
                    permissions.link_line(conn, line_id, props)
            fields = {"headline": item.headline, "reason": item.reason, "step": item.step,
                      "origin_copy": item.origin_copy, "origin_seq": item.origin_seq,
                      "action": item.action_json, "at": item.at}
            if item.slip_version is not None:
                fields["slip_version"] = item.slip_version
            if item.target_id is not None:
                fields["target_id"] = item.target_id
            conn.execute("CREATE (r:Refusal {id: $id}) SET r += $fields",
                         {"id": item.refusal_id, "fields": fields})
            conn.execute("MATCH (r:Refusal {id: $r}), (h:Helper {id: $h}) "
                         "CREATE (r)-[:BY]->(h)", {"r": item.refusal_id, "h": helper_id})
            if slip_id is not None:
                conn.execute("MATCH (r:Refusal {id: $r}), (s:Slip {id: $s}) "
                             "CREATE (r)-[:UNDER]->(s)", {"r": item.refusal_id, "s": slip_id})
                for line in missing:
                    conn.execute(
                        "MATCH (r:Refusal {id: $r}), (l:SlipLine {id: $l}) "
                        "CREATE (r)-[:NEEDED]->(l)",
                        {"r": item.refusal_id, "l": slipline_item_id(
                            item.helper, item.slip_version, line)})
            if item.target_id is not None:
                conn.execute(
                    "MATCH (r:Refusal {id: $r}), (t {id: $t}) "
                    "WHERE labels(t)[0] IN $kinds CREATE (r)-[:TOUCHED]->(t)",
                    {"r": item.refusal_id, "t": item.target_id, "kinds": sorted(self.kinds.fields)})
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.autocommit = True

    @staticmethod
    def _check_refusal(item: RefusalItem) -> None:
        if not ITEM_ID.fullmatch(item.refusal_id):
            raise ValueError(f"{item.refusal_id!r} is not a valid refusal id")
        if item.step not in REFUSAL_STEPS:
            raise ValueError(f"refusal step must be one of {REFUSAL_STEPS}")
        for v in (item.origin_seq, item.slip_version):
            if v is not None and (isinstance(v, bool) or not isinstance(v, int)
                                  or not INT_MIN <= v <= INT_MAX):
                raise ValueError("refusal numbers must be signed 64-bit whole numbers")
        if item.slip_version is None and item.missing:
            raise ValueError("missing lines need a slip version")

    def why_refused(self, refusal_id: str) -> dict | None:
        """Run WHY_REFUSED; the answer as a dict (missing_lines sorted), or None."""
        rows = self._conn.execute(WHY_REFUSED, {"id": refusal_id}).fetchall()
        if not rows:
            return None
        out = dict(rows[0].data() if hasattr(rows[0], "data") else rows[0])
        out["missing_lines"] = sorted(out["missing_lines"])
        return out

    def apply_clash(self, item: ClashItem) -> None:
        """Write one clash in one transaction; raise on any error, nothing written.

        CREATEs the Clash (waiting) and a ClashValue per side, MERGEs each Helper, links
        `OFFERS`, `WRITTEN_BY` and `ON` (when the item exists and is a helper kind). The
        item's own field is not changed. A Clash id that already exists raises
        DuplicateClash.
        """
        conn = self._conn
        conn.autocommit = False
        try:
            self._write_clash(item)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.autocommit = True

    def _write_clash(self, item: ClashItem) -> None:
        """The writes of `apply_clash`, inside the caller's transaction."""
        self._check_clash(item)
        clash_id, conn = item.clash_id, self._conn
        if self._kind(clash_id) == "Clash":
            raise DuplicateClash(f"clash {clash_id} already exists")
        if self._kind(clash_id) is not None:
            raise ValueError(f"id {clash_id} is already used by another kind of item")
        conn.execute("CREATE (c:Clash {id: $id, item_id: $item, field: $field, "
                     "status: 'waiting'})",
                     {"id": clash_id, "item": item.item_id, "field": item.field})
        for copy, seq, helper, value in item.sides:
            value_id = clash_value_id_for(clash_id, copy)
            if self._kind(value_id) is not None:
                raise ValueError(f"id {value_id} is already used")
            conn.execute(
                "CREATE (v:ClashValue {id: $id, value: $value, copy: $copy, "
                "seq: $seq, helper: $helper})",
                {"id": value_id, "value": value, "copy": copy, "seq": seq,
                 "helper": helper})
            self._link_writer(value_id, helper)
            conn.execute("MATCH (c:Clash {id: $c}), (v:ClashValue {id: $v}) "
                         "CREATE (c)-[:OFFERS]->(v)", {"c": clash_id, "v": value_id})
        conn.execute(
            "MATCH (c:Clash {id: $c}), (i {id: $i}) WHERE labels(i)[0] IN $kinds "
            "CREATE (c)-[:ON]->(i)",
            {"c": clash_id, "i": item.item_id, "kinds": sorted(self.kinds.fields)})

    def _link_writer(self, value_id: str, helper: str) -> None:
        """Point a ClashValue's WRITTEN_BY at `helper` (made if new), dropping any older one.
        Runs inside the caller's transaction."""
        conn = self._conn
        helper_id = helper_item_id(helper)
        if self._kind(helper_id) not in (None, "Helper"):
            raise ValueError(f"id {helper_id} is already used by another kind of item")
        conn.execute("MERGE (h:Helper {id: $id}) SET h.name = $name",
                     {"id": helper_id, "name": helper})
        conn.execute("MATCH (v:ClashValue {id: $v})-[r:WRITTEN_BY]->() DELETE r", {"v": value_id})
        conn.execute("MATCH (v:ClashValue {id: $v}), (h:Helper {id: $h}) "
                     "CREATE (v)-[:WRITTEN_BY]->(h)", {"v": value_id, "h": helper_id})

    def _set_side(self, clash_id: str, copy: str, seq: int, helper: str, value) -> None:
        """Move one side of a Clash to a newer record. Runs inside the caller's transaction;
        raises ClashError if the Clash has no side for that copy."""
        value_id = clash_value_id_for(clash_id, copy)
        found = self._conn.execute(
            "MATCH (:Clash {id: $c})-[:OFFERS]->(v:ClashValue {id: $v}) RETURN v.id AS id",
            {"c": clash_id, "v": value_id}).fetchall()
        if not found:
            raise ClashError(f"clash {clash_id} has no side for copy {copy}")
        self._conn.execute(
            "MATCH (v:ClashValue {id: $v}) SET v.value = $value, v.seq = $seq, v.helper = $helper",
            {"v": value_id, "value": value, "seq": seq, "helper": helper})
        self._link_writer(value_id, helper)

    def apply_clash_update(self, clash_id: str, side: tuple, dissolve: bool = False) -> None:
        """A newer record from one side's copy: the Clash (which must be waiting) keeps that
        side's `(copy, seq, helper, value)` as the latest. The item's own field is not
        changed. With `dissolve` the newer value is the other side's value, so there is
        nothing left to settle: the Clash and its two ClashValues are deleted instead.
        Raises ClashError, nothing written."""
        copy, seq, helper, value = side
        if not isinstance(copy, str) or not HELPER_NAME.fullmatch(copy):
            raise ClashError("bad copy name in a clash side")
        if not isinstance(helper, str) or not HELPER_NAME.fullmatch(helper):
            raise ClashError("bad helper name in a clash side")
        if isinstance(seq, bool) or not isinstance(seq, int) or not 1 <= seq <= INT_MAX:
            raise ClashError("a clash side's seq must be a whole number, 1 or more")
        if not is_value(value):
            raise ClashError("a clash side's value must be a string, number or true/false")
        conn = self._conn
        conn.autocommit = False
        try:
            clash = conn.execute("MATCH (c:Clash {id: $id}) RETURN c.status AS status",
                                 {"id": clash_id}).fetchall()
            if not clash:
                raise ClashError(f"no clash {clash_id}")
            if clash[0]["status"] != "waiting":
                raise ClashError(f"clash {clash_id} is already settled")
            if dissolve:
                self._set_side(clash_id, copy, seq, helper, value)  # checks the side exists
                conn.execute("MATCH (:Clash {id: $c})-[:OFFERS]->(v:ClashValue) DETACH DELETE v",
                             {"c": clash_id})
                conn.execute("MATCH (c:Clash {id: $c}) DETACH DELETE c", {"c": clash_id})
            else:
                self._set_side(clash_id, copy, seq, helper, value)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.autocommit = True

    @staticmethod
    def _check_clash(item: ClashItem) -> None:
        if not ITEM_ID.fullmatch(item.clash_id):
            raise ValueError(f"{item.clash_id!r} is not a valid clash id")
        if not ITEM_ID.fullmatch(item.item_id):
            raise ValueError(f"{item.item_id!r} is not a valid item id")
        if not isinstance(item.field, str) or not IDENTIFIER.fullmatch(item.field):
            raise ValueError("a clash needs a field name")
        for copy, seq, helper, value in item.sides:
            if not isinstance(copy, str) or not HELPER_NAME.fullmatch(copy):
                raise ValueError("bad copy name in a clash side")
            if not isinstance(helper, str) or not HELPER_NAME.fullmatch(helper):
                raise ValueError("bad helper name in a clash side")
            if isinstance(seq, bool) or not isinstance(seq, int) or not 1 <= seq <= INT_MAX:
                raise ValueError("a clash side's seq must be a whole number, 1 or more")
            if not is_value(value):
                raise ValueError("a clash side's value must be a string, number or true/false")
        a, b = item.sides
        if a[0] == b[0]:
            raise ValueError("the two sides of a clash must come from different copies")
        if _canonical(a[3]) == _canonical(b[3]):
            raise ValueError("both sides hold the same value; that is not a clash")

    def apply_settlement(self, action: dict, settled_by_key_id: str, settle_copy: str,
                         settle_seq: int, settled_at: str, helpers: dict | None = None) -> bool:
        """Settle a waiting Clash in one transaction; raise ClashError, nothing written.

        A clash this copy never made (its own latest write agreed with the sender's, so it saw
        nothing to clash with, while the settling copy saw two different values) is made from
        the settlement itself and settled in the same transaction, if the clash id is the one
        the settlement's base gives and both records it names are known here (`helpers`).

        `action` is the settle_clash action of a settlement record: it names both sides of the
        clash as the settling copy saw them (`winner_*`, `loser_*`). Both ClashValues are SET
        to exactly those sides (copy, seq, value; the helper comes from the ClashValue if its
        seq already matches, else from `helpers`, a map of `(copy, seq)` to helper name, and
        a record that is in neither is an error), so two copies that read different records
        meanwhile still end with the same Clash. If the item exists its field is SET to the
        winner's value (a direct set, not a compare-and-set); if it was removed, nothing is
        set and the Clash is still marked settled. Then the Clash is marked settled and `WON`
        points at the winning ClashValue. A Clash already settled by this very settlement
        (same copy and seq) is left alone; by any other it is an error. Returns whether the
        item's field was set. Nothing in here reads a clock or a random number, so two copies
        given the same records end identical.
        """
        if not isinstance(action, dict) or action.get("action") != "settle_clash":
            raise ClashError("not a settlement: the action is not settle_clash")
        try:
            records.check_settlement(action)
        except records.RecordError as e:
            raise ClashError(f"not a settlement: {e}") from None
        if not isinstance(settled_by_key_id, str) or not settled_by_key_id:
            raise ClashError("the settlement needs the owner key id")
        if not isinstance(settle_copy, str) or not HELPER_NAME.fullmatch(settle_copy):
            raise ClashError("bad settlement copy name")
        if (isinstance(settle_seq, bool) or not isinstance(settle_seq, int)
                or not 1 <= settle_seq <= INT_MAX):
            raise ClashError("the settlement seq must be a whole number, 1 or more")
        if not isinstance(settled_at, str) or not records._AT.fullmatch(settled_at):
            raise ClashError("settled_at must be a UTC time like 2026-11-26T12:00:00Z")
        helpers = helpers or {}
        conn = self._conn
        conn.autocommit = False
        try:
            clash = conn.execute(
                "MATCH (c:Clash {id: $id}) RETURN c.status AS status, c.item_id AS item_id, "
                "c.field AS field, c.settle_copy AS sc, c.settle_seq AS ss",
                {"id": action["clash_id"]}).fetchall()
            if not clash:
                self._write_missing_clash(action, helpers)
                clash = [{"status": "waiting", "item_id": action["item_id"],
                          "field": action["field"], "sc": None, "ss": None}]
            if clash[0]["status"] != "waiting":
                if (clash[0]["sc"], clash[0]["ss"]) == (settle_copy, settle_seq):
                    conn.rollback()
                    return False  # the same settlement again: nothing to do
                raise ClashError(f"clash {action['clash_id']} is already settled")
            if (clash[0]["item_id"], clash[0]["field"]) != (action["item_id"], action["field"]):
                raise ClashError("the settlement names a different item or field than the clash")
            kind = self._kind(action["item_id"])
            exists = kind in self.kinds.fields
            if exists and action["field"] not in self.kinds.fields[kind]:
                raise ClashError(f"{kind} has no field {action['field']}")
            sides = []
            for role in ("winner", "loser"):
                copy, seq = action[f"{role}_copy"], action[f"{role}_seq"]
                value = action["value"] if role == "winner" else action["loser_value"]
                value_id = clash_value_id_for(action["clash_id"], copy)
                row = conn.execute(
                    "MATCH (:Clash {id: $c})-[:OFFERS]->(v:ClashValue {id: $v}) "
                    "RETURN v.seq AS seq, v.helper AS helper, v.value AS value",
                    {"c": action["clash_id"], "v": value_id}).fetchall()
                if not row:
                    raise ClashError(f"the {role} is not one of the clash's two copies")
                if row[0]["seq"] == seq:
                    if _canonical(row[0]["value"]) != _canonical(value):
                        raise ClashError(f"the settled {role} value is not what record "
                                         f"{seq} from {copy} wrote")
                    helper = row[0]["helper"]
                elif (copy, seq) in helpers:
                    helper = helpers[(copy, seq)]
                else:
                    raise ClashError(f"record {seq} from {copy} is not known here")
                sides.append((role, value_id, copy, seq, helper, value))
            if exists:
                conn.execute(f"MATCH (n {{id: $id}}) SET n.`{action['field']}` = $value",
                             {"id": action["item_id"], "value": action["value"]})
            for role, value_id, copy, seq, helper, value in sides:
                self._set_side(action["clash_id"], copy, seq, helper, value)
            conn.execute(
                "MATCH (c:Clash {id: $id}) SET c.status = 'settled', c.settled_value = $value, "
                "c.winner_copy = $wc, c.winner_seq = $ws, c.settled_by = $by, "
                "c.settle_copy = $sc, c.settle_seq = $ss, c.settled_at = $at",
                {"id": action["clash_id"], "value": action["value"],
                 "wc": action["winner_copy"], "ws": action["winner_seq"],
                 "by": settled_by_key_id, "sc": settle_copy, "ss": settle_seq,
                 "at": settled_at})
            conn.execute("MATCH (c:Clash {id: $c}), (v:ClashValue {id: $v}) "
                         "CREATE (c)-[:WON]->(v)",
                         {"c": action["clash_id"],
                          "v": clash_value_id_for(action["clash_id"], action["winner_copy"])})
            conn.commit()
            return exists
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.autocommit = True

    def close_clashes_on(self, item_id: str) -> None:
        """The item was removed: every waiting clash on it is closed, marked settled with no
        winner and a note saying why (a closed clash freezes nothing and a later settlement of
        it is refused). Both copies do this when the removal record is applied."""
        self._conn.execute(
            "MATCH (c:Clash {item_id: $id}) WHERE c.status = 'waiting' "
            "SET c.status = 'settled', c.note = $note",
            {"id": item_id, "note": CLOSED_NOTE})

    def _write_missing_clash(self, action: dict, helpers: dict) -> None:
        """Inside the settlement's transaction: make the clash a settlement names but this copy
        lacks, from the two sides the settlement states. Raises ClashError."""
        want = clash_id_for(action["item_id"], action["field"], action["base"])
        if want != action["clash_id"]:
            raise ClashError(f"no clash {action['clash_id']}")
        sides = []
        for role in ("winner", "loser"):
            copy, seq = action[f"{role}_copy"], action[f"{role}_seq"]
            if (copy, seq) not in helpers:
                raise ClashError(f"no clash {action['clash_id']} here, and record {seq} "
                                 f"from {copy} is not known here")
            value = action["value"] if role == "winner" else action["loser_value"]
            sides.append((copy, seq, helpers[(copy, seq)], value))
        try:
            self._write_clash(ClashItem(action["clash_id"], action["item_id"], action["field"],
                                        tuple(sides)))
        except ValueError as e:
            raise ClashError(f"the clash {action['clash_id']} cannot be made here ({e})") from None

    def explain_clash(self, clash_id: str) -> dict | None:
        """`clashes.EXPLAIN_CLASH` for one clash, as a plain dict, or None."""
        return clashes.read_explain_clash(self._conn, clash_id)

    def clashes(self, waiting_only: bool = True) -> list[dict]:
        """`clashes.LIST_CLASHES`: the clashes (only the waiting ones by default)."""
        return clashes.read_clashes(self._conn, waiting_only)

    def what_may_change(self, helper: str) -> dict:
        """`permissions.WHAT_MAY_CHANGE` for one helper, as a plain dict."""
        return permissions.read_what_may_change(self._conn, helper)

    def who_may_change(self, item_id: str) -> dict:
        """`permissions.WHO_MAY_CHANGE` for one item, as a plain dict."""
        return permissions.read_who_may_change(self._conn, item_id, self.kinds)

    def project_permissions(self, views) -> None:
        """Remake the permission layer from slip views (`permissions.project_permissions`)."""
        permissions.project_permissions(self._conn, views, self.kinds)

    def _current_value(self, action: EditField):
        rows = self._conn.execute(
            f"MATCH (n {{id: $id}}) RETURN n.`{action.field}` AS v", {"id": action.item_id}
        ).fetchall()
        return rows[0]["v"] if rows else None

    @staticmethod
    def _judge(action: Action, rows, stats) -> ApplyResult:
        match action:
            case AddItem() | AddIfAbsent():
                if stats["nodes_created"] != 1:
                    return ApplyResult("invalid", "the item was not created")
                return ApplyResult("applied", f"added {action.item_id}")
            case EditField():
                if not rows or rows[0]["c"] != 1:
                    return ApplyResult(
                        "stale", f"{action.field} on {action.item_id} changed since you read it")
                return ApplyResult("applied", f"set {action.field} on {action.item_id}")
            case AddLink():
                if stats["relationships_created"] == 0:
                    return ApplyResult(
                        "invalid",
                        f"{action.from_id} is already linked to {action.to_id} by {action.link}")
                return ApplyResult("applied", f"linked {action.from_id} to {action.to_id}")
            case RemoveLink():
                if stats["relationships_deleted"] != 1:
                    return ApplyResult("invalid", "no such link")
                return ApplyResult("applied", f"removed the link {action.link}")
            case RemoveItem():
                if stats["nodes_deleted"] != 1:
                    return ApplyResult("invalid", "the item was not removed")
                return ApplyResult("applied", f"removed {action.item_id}")
        return ApplyResult("invalid", "not an action")
