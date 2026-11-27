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
from . import clashes, permissions, records
from .schema import (IDENTIFIER, INT_MAX, INT_MIN, ITEM_ID, KINDS, SYSTEM_KINDS, SYSTEM_LINKS,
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
    """One clash, ready to be written into the graph: the field and the two values.

    Each side is `(copy, seq, helper, value)`: the record that set the value. Sides are
    kept sorted by `(copy, seq)`, so the same clash given in either order is the same item.
    """

    item_id: str
    field: str
    sides: tuple[tuple[str, int, str, str | int | float | bool],
                 tuple[str, int, str, str | int | float | bool]]

    def __post_init__(self):
        if len(self.sides) != 2:
            raise ValueError("a clash has exactly two sides")
        object.__setattr__(self, "sides", tuple(sorted(
            (tuple(s) for s in self.sides), key=lambda s: (s[0], s[1]))))

    @property
    def clash_id(self) -> str:
        return clash_id_for(*((s[0], s[1]) for s in self.sides))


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


def clash_id_for(a: tuple[str, int], b: tuple[str, int]) -> str:
    """`clash-` and 16 hex of the sha256 of the two (copy, seq) pairs, sorted; either order."""
    pairs = sorted([[a[0], a[1]], [b[0], b[1]]])
    digest = hashlib.sha256(_canonical_bytes(pairs)).hexdigest()[:16]
    return f"clash-{digest}"


def clash_value_id_for(copy: str, seq: int) -> str:
    return _fit("clashvalue", f"{copy}-{seq}")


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

    def apply_clash(self, item: ClashItem) -> None:
        """Write one clash in one transaction; raise on any error, nothing written.

        CREATEs the Clash (waiting) and a ClashValue per side, MERGEs each Helper, links
        `OFFERS`, `WRITTEN_BY` and `ON` (when the item exists and is a helper kind). The
        item's own field is not changed. A Clash id that already exists raises
        DuplicateClash. A ClashValue that already exists (the same record in an earlier
        clash) is reused if it is identical, else this raises.
        """
        self._check_clash(item)
        clash_id = item.clash_id
        conn = self._conn
        conn.autocommit = False
        try:
            if self._kind(clash_id) == "Clash":
                raise DuplicateClash(f"clash {clash_id} already exists")
            if self._kind(clash_id) is not None:
                raise ValueError(f"id {clash_id} is already used by another kind of item")
            conn.execute("CREATE (c:Clash {id: $id, item_id: $item, field: $field, "
                         "status: 'waiting'})",
                         {"id": clash_id, "item": item.item_id, "field": item.field})
            for copy, seq, helper, value in item.sides:
                value_id = clash_value_id_for(copy, seq)
                helper_id = helper_item_id(helper)
                if self._kind(helper_id) not in (None, "Helper"):
                    raise ValueError(f"id {helper_id} is already used by another kind of item")
                conn.execute("MERGE (h:Helper {id: $id}) SET h.name = $name",
                             {"id": helper_id, "name": helper})
                existing = conn.execute(
                    "MATCH (v:ClashValue {id: $id}) RETURN v.copy AS copy, v.seq AS seq, "
                    "v.helper AS helper, v.value AS value", {"id": value_id}).fetchall()
                if existing:
                    same = (existing[0]["copy"], existing[0]["seq"], existing[0]["helper"],
                            _canonical(existing[0]["value"])) == (
                                copy, seq, helper, _canonical(value))
                    if not same:
                        raise ValueError(f"{value_id} already holds a different value")
                elif self._kind(value_id) is not None:
                    raise ValueError(f"id {value_id} is already used by another kind of item")
                else:
                    conn.execute(
                        "CREATE (v:ClashValue {id: $id, value: $value, copy: $copy, "
                        "seq: $seq, helper: $helper})",
                        {"id": value_id, "value": value, "copy": copy, "seq": seq,
                         "helper": helper})
                    conn.execute("MATCH (v:ClashValue {id: $v}), (h:Helper {id: $h}) "
                                 "CREATE (v)-[:WRITTEN_BY]->(h)", {"v": value_id, "h": helper_id})
                conn.execute("MATCH (c:Clash {id: $c}), (v:ClashValue {id: $v}) "
                             "CREATE (c)-[:OFFERS]->(v)", {"c": clash_id, "v": value_id})
            conn.execute(
                "MATCH (c:Clash {id: $c}), (i {id: $i}) WHERE labels(i)[0] IN $kinds "
                "CREATE (c)-[:ON]->(i)",
                {"c": clash_id, "i": item.item_id, "kinds": sorted(KINDS)})
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.autocommit = True

    @staticmethod
    def _check_clash(item: ClashItem) -> None:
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
        if (a[0], a[1]) == (b[0], b[1]):
            raise ValueError("the two sides of a clash must be different records")
        if _canonical(a[3]) == _canonical(b[3]):
            raise ValueError("both sides hold the same value; that is not a clash")

    def apply_settlement(self, action: dict, settled_by_key_id: str, settle_copy: str,
                         settle_seq: int, settled_at: str) -> None:
        """Settle a waiting Clash in one transaction; raise ClashError, nothing written.

        `action` is the settle_clash action of a settlement record. The Clash must exist and
        be waiting, the item must exist, and the chosen `(winner_copy, winner_seq)` must be
        one of the Clash's two values, equal to `action["value"]`. Then the item's field is
        SET to the value (a direct set, not a compare-and-set), the Clash is marked settled
        and `WON` points at the winning ClashValue. Nothing in here reads a clock or a
        random number, so two copies given the same records end identical.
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
        conn = self._conn
        conn.autocommit = False
        try:
            clash = conn.execute(
                "MATCH (c:Clash {id: $id}) RETURN c.status AS status, c.item_id AS item_id, "
                "c.field AS field", {"id": action["clash_id"]}).fetchall()
            if not clash:
                raise ClashError(f"no clash {action['clash_id']}")
            if clash[0]["status"] != "waiting":
                raise ClashError(f"clash {action['clash_id']} is already settled")
            if (clash[0]["item_id"], clash[0]["field"]) != (action["item_id"], action["field"]):
                raise ClashError("the settlement names a different item or field than the clash")
            kind = self._kind(action["item_id"])
            if kind not in KINDS:
                raise ClashError(f"item {action['item_id']} does not exist")
            if action["field"] not in KINDS[kind]:
                raise ClashError(f"{kind} has no field {action['field']}")
            winner = conn.execute(
                "MATCH (:Clash {id: $c})-[:OFFERS]->(v:ClashValue {copy: $copy, seq: $seq}) "
                "RETURN v.id AS id, v.value AS value",
                {"c": action["clash_id"], "copy": action["winner_copy"],
                 "seq": action["winner_seq"]}).fetchall()
            if not winner:
                raise ClashError("the winner is not one of the clash's two values")
            if _canonical(winner[0]["value"]) != _canonical(action["value"]):
                raise ClashError("the settled value is not the winner's value")
            conn.execute(f"MATCH (n {{id: $id}}) SET n.`{action['field']}` = $value",
                         {"id": action["item_id"], "value": action["value"]})
            conn.execute(
                "MATCH (c:Clash {id: $id}) SET c.status = 'settled', c.settled_value = $value, "
                "c.winner_copy = $wc, c.winner_seq = $ws, c.settled_by = $by, "
                "c.settle_copy = $sc, c.settle_seq = $ss, c.settled_at = $at",
                {"id": action["clash_id"], "value": action["value"],
                 "wc": action["winner_copy"], "ws": action["winner_seq"],
                 "by": settled_by_key_id, "sc": settle_copy, "ss": settle_seq,
                 "at": settled_at})
            conn.execute("MATCH (c:Clash {id: $c}), (v:ClashValue {id: $v}) "
                         "CREATE (c)-[:WON]->(v)", {"c": action["clash_id"], "v": winner[0]["id"]})
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.autocommit = True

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
