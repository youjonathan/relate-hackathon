"""The one writer of the Relate store: gathers facts, applies one action, dumps a snapshot."""

import hashlib
import json
import os
import re
from dataclasses import dataclass
from typing import Literal

import relate

from .actions import (Action, AddItem, AddLink, AttachedLink, EditField, Facts,
                      InvalidAction, RemoveItem, RemoveLink, validate, validate_with_facts)
from .cypher import statement_for
from . import permissions
from .schema import INT_MAX, INT_MIN, ITEM_ID, KINDS, SYSTEM_KINDS, SYSTEM_LINKS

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

    def __init__(self, conn):
        self._conn = conn

    @classmethod
    def open(cls, path: str | os.PathLike) -> "Store":
        os.makedirs(path, exist_ok=True)
        return cls(relate.connect(str(path)))

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---- reading -----------------------------------------------------------

    def _kind_and_creator(self, item_id: str) -> tuple[str | None, str | None]:
        rows = self._conn.execute(
            "MATCH (n {id: $id}) RETURN labels(n) AS labels, n.created_by AS created_by",
            {"id": item_id}).fetchall()
        if not rows:
            return None, None
        return rows[0]["labels"][0], rows[0]["created_by"]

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
            case AddItem() | EditField() | RemoveItem():
                kind, creator = self._kind_and_creator(action.item_id)
                attached: tuple[AttachedLink, ...] = ()
                if isinstance(action, RemoveItem) and kind is not None:
                    rows = self._conn.execute(
                        "MATCH (n {id: $id})-[r]-(m) RETURN type(r) AS type, "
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
        raise InvalidAction(f"not an action: {action!r}")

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

    def apply(self, action: Action, helper: str, facts: Facts | None = None) -> ApplyResult:
        """Apply one action as one statement in one transaction; never a partial write."""
        try:
            actual = self.facts_for(action)
        except InvalidAction as e:
            return ApplyResult("invalid", str(e))
        if facts is not None and facts != actual:
            return ApplyResult("invalid", "the facts passed in are out of date; nothing written")
        facts = actual
        try:
            validate(action)
            validate_with_facts(action, facts)
            statement, params = statement_for(action, helper, facts)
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
                    props = permissions.safe_line_props(line)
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
                    {"r": item.refusal_id, "t": item.target_id, "kinds": sorted(KINDS)})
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

    def what_may_change(self, helper: str) -> dict:
        """`permissions.WHAT_MAY_CHANGE` for one helper, as a plain dict."""
        return permissions.read_what_may_change(self._conn, helper)

    def who_may_change(self, item_id: str) -> dict:
        """`permissions.WHO_MAY_CHANGE` for one item, as a plain dict."""
        return permissions.read_who_may_change(self._conn, item_id)

    def project_permissions(self, views) -> None:
        """Remake the permission layer from slip views (`permissions.project_permissions`)."""
        permissions.project_permissions(self._conn, views)

    def _current_value(self, action: EditField):
        rows = self._conn.execute(
            f"MATCH (n {{id: $id}}) RETURN n.`{action.field}` AS v", {"id": action.item_id}
        ).fetchall()
        return rows[0]["v"] if rows else None

    @staticmethod
    def _judge(action: Action, rows, stats) -> ApplyResult:
        match action:
            case AddItem():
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
