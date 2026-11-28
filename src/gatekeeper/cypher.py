"""Turns one checked action into exactly one parameterized Cypher statement.

Names (kinds, fields, link types) are checked against the schema and put into the
statement in backticks; every value goes in the parameters, never in the text.
Nothing here talks to Relate.
"""

from . import actions
from .actions import (AT_FIELD, Action, AddIfAbsent, AddItem, AddLink, EditField, Facts, InvalidAction,
                      RemoveItem, RemoveLink)
from .kinds import Kinds
from .schema import IDENTIFIER, SHOP


def _kind(name: str | None, kinds: Kinds) -> str:
    if name is None or name not in kinds.fields or not IDENTIFIER.match(name):
        raise InvalidAction(f"unknown kind {name!r}")
    return f"`{name}`"


def _field(name: str, kinds: Kinds) -> str:
    if not IDENTIFIER.match(name) or not any(name in f for f in kinds.fields.values()):
        raise InvalidAction(f"unknown field {name!r}")
    return f"`{name}`"


def _link(name: str, kinds: Kinds) -> str:
    if name not in kinds.links or not IDENTIFIER.match(name):
        raise InvalidAction(f"unknown link type {name!r}")
    return f"`{name}`"


def _fields_with_time(action: AddItem | AddIfAbsent, kinds: Kinds, at: str | None) -> dict:
    """The new item's fields. On an add-only copy a field named `at` is the record's own
    time, never the request's."""
    fields = dict(action.fields)
    if kinds.add_only and AT_FIELD in kinds.fields[action.kind]:
        if at is None:
            raise InvalidAction("the record's time is needed to set the item's time")
        fields[AT_FIELD] = at
    return fields


def statement_for(action: Action, helper: str, facts: Facts, kinds: Kinds = SHOP,
                  at: str | None = None, origin: str | None = None) -> tuple[str, dict]:
    """Return (statement, parameters) for the action; raise InvalidAction if it is not allowed.

    `at` and `origin` are the record's own time and copy (see `actions.validate`)."""
    actions.validate(action, kinds, origin)
    actions.validate_with_facts(action, facts, kinds)
    match action:
        case AddItem():
            kind = _kind(action.kind, kinds)
            return (
                f"CREATE (n:{kind} {{id: $id, created_by: $created_by}}) SET n += $fields",
                {"id": action.item_id, "created_by": helper,
                 "fields": _fields_with_time(action, kinds, at)},
            )
        case AddIfAbsent():
            if facts.target_kind is not None:
                raise InvalidAction(f"{action.item_id} is already there; nothing to write")
            kind = _kind(action.kind, kinds)
            return (
                f"CREATE (n:{kind} {{id: $id}}) SET n += $fields",
                {"id": action.item_id, "fields": _fields_with_time(action, kinds, at)},
            )
        case EditField():
            kind, field = _kind(facts.target_kind, kinds), _field(action.field, kinds)
            params = {"id": action.item_id, "value": action.value}
            if action.last_seen is None:
                where = f"n.{field} IS NULL"
            else:
                where = f"n.{field} = $last_seen"
                params["last_seen"] = action.last_seen
            return (
                f"MATCH (n:{kind} {{id: $id}}) WHERE {where} "
                f"SET n.{field} = $value RETURN count(n) AS c",
                params,
            )
        case AddLink():
            a, b = _kind(facts.from_kind, kinds), _kind(facts.to_kind, kinds)
            link = _link(action.link, kinds)
            return (
                f"MATCH (a:{a} {{id: $from_id}}), (b:{b} {{id: $to_id}}) "
                f"MERGE (a)-[r:{link}]->(b)",
                {"from_id": action.from_id, "to_id": action.to_id},
            )
        case RemoveLink():
            a, b = _kind(facts.from_kind, kinds), _kind(facts.to_kind, kinds)
            link = _link(action.link, kinds)
            return (
                f"MATCH (a:{a} {{id: $from_id}})-[r:{link}]->(b:{b} {{id: $to_id}}) DELETE r",
                {"from_id": action.from_id, "to_id": action.to_id},
            )
        case RemoveItem():
            kind = _kind(facts.target_kind, kinds)
            return (f"MATCH (n:{kind} {{id: $id}}) DETACH DELETE n", {"id": action.item_id})
    raise InvalidAction(f"not an action: {action!r}")
