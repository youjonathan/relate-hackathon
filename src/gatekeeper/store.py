"""The one writer of the Relate store: gathers facts, applies one action, dumps a snapshot."""

import json
import os
from dataclasses import dataclass
from typing import Literal

import relate

from .actions import (Action, AddItem, AddLink, AttachedLink, EditField, Facts,
                      InvalidAction, RemoveItem, RemoveLink, validate, validate_with_facts)
from .cypher import statement_for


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
                         for r in rows),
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
