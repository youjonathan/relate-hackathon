"""The five typed write actions a helper can ask for, and their checks.

Checks here need only the schema (`validate`) or the schema plus facts the store
reports (`validate_with_facts`). Nothing here talks to Relate.
"""

import secrets
from dataclasses import dataclass
from typing import Literal

from .kinds import Kinds
from .schema import ITEM_ID, RESERVED_FIELDS, SHOP, SYSTEM_KINDS, is_value

Value = str | int | float | bool

# ids of items only the gatekeeper writes (see docs/refusals.md); a helper item with one of
# these could make a later refusal fail
SYSTEM_ID_PREFIXES = ("helper-", "slip-", "slipline-", "refusal-", "kind-", "field-",
                      "clash-", "clashvalue-")


class InvalidAction(ValueError):
    """An action that is not allowed; the message says what is wrong."""


@dataclass(frozen=True)
class AddItem:
    kind: str
    item_id: str
    fields: dict[str, Value]


@dataclass(frozen=True)
class EditField:
    item_id: str
    field: str
    value: Value
    last_seen: Value | None


@dataclass(frozen=True)
class AddLink:
    link: str
    from_id: str
    to_id: str


@dataclass(frozen=True)
class RemoveLink:
    link: str
    from_id: str
    to_id: str


@dataclass(frozen=True)
class RemoveItem:
    item_id: str


Action = AddItem | EditField | AddLink | RemoveLink | RemoveItem


@dataclass(frozen=True)
class AttachedLink:
    link: str
    direction: Literal["out", "in"]
    other_kind: str
    other_id: str


@dataclass(frozen=True)
class Facts:
    """What the store says about the items an action touches (never from a helper)."""

    target_kind: str | None = None
    target_created_by: str | None = None
    from_kind: str | None = None
    to_kind: str | None = None
    attached_links: tuple[AttachedLink, ...] = ()


def new_item_id(kind: str) -> str:
    return f"{kind.lower()}-{secrets.token_hex(4)}"


# ---- dict form -------------------------------------------------------------

_KEYS = {
    "add_item": ("kind", "item_id", "fields"),
    "edit_field": ("item_id", "field", "value", "last_seen"),
    "add_link": ("link", "from_id", "to_id"),
    "remove_link": ("link", "from_id", "to_id"),
    "remove_item": ("item_id",),
}


def to_dict(action: Action) -> dict:
    match action:
        case AddItem():
            return {"action": "add_item", "kind": action.kind,
                    "item_id": action.item_id, "fields": dict(action.fields)}
        case EditField():
            return {"action": "edit_field", "item_id": action.item_id,
                    "field": action.field, "value": action.value,
                    "last_seen": action.last_seen}
        case AddLink():
            return {"action": "add_link", "link": action.link,
                    "from_id": action.from_id, "to_id": action.to_id}
        case RemoveLink():
            return {"action": "remove_link", "link": action.link,
                    "from_id": action.from_id, "to_id": action.to_id}
        case RemoveItem():
            return {"action": "remove_item", "item_id": action.item_id}
    raise InvalidAction(f"not an action: {action!r}")


def _is_plain_value(v: object) -> bool:
    return isinstance(v, (str, int, float, bool))


def from_dict(d: object) -> Action:
    if not isinstance(d, dict):
        raise InvalidAction("an action must be a dict")
    name = d.get("action")
    if not isinstance(name, str) or name not in _KEYS:
        raise InvalidAction(f"unknown action {name!r}")
    expected = set(_KEYS[name]) | {"action"}
    missing = expected - d.keys()
    if missing:
        raise InvalidAction(f"{name}: missing key(s) {sorted(missing)}")
    extra = d.keys() - expected
    if extra:
        raise InvalidAction(f"{name}: unexpected key(s) {sorted(extra)}")

    def need_str(key: str) -> str:
        if not isinstance(d[key], str):
            raise InvalidAction(f"{name}: {key} must be a string")
        return d[key]

    def need_value(key: str, allow_none: bool = False) -> Value | None:
        v = d[key]
        if v is None and allow_none:
            return None
        if not _is_plain_value(v):
            raise InvalidAction(f"{name}: {key} must be a string, number or true/false")
        return v

    if name == "add_item":
        fields = d["fields"]
        if not isinstance(fields, dict):
            raise InvalidAction("add_item: fields must be a dict")
        for k, v in fields.items():
            if not isinstance(k, str) or not _is_plain_value(v):
                raise InvalidAction(f"add_item: bad field {k!r}")
        return AddItem(need_str("kind"), need_str("item_id"), dict(fields))
    if name == "edit_field":
        return EditField(need_str("item_id"), need_str("field"),
                         need_value("value"), need_value("last_seen", allow_none=True))
    if name == "add_link":
        return AddLink(need_str("link"), need_str("from_id"), need_str("to_id"))
    if name == "remove_link":
        return RemoveLink(need_str("link"), need_str("from_id"), need_str("to_id"))
    return RemoveItem(need_str("item_id"))


# ---- checks ----------------------------------------------------------------

def _check_id(item_id: str) -> None:
    if not isinstance(item_id, str) or not ITEM_ID.fullmatch(item_id):
        raise InvalidAction(f"{item_id!r} is not a valid item id")


def validate(action: Action, kinds: Kinds = SHOP) -> None:
    """Checks that need only the kinds."""
    match action:
        case AddItem():
            _check_id(action.item_id)
            if action.item_id.startswith(SYSTEM_ID_PREFIXES):
                raise InvalidAction(
                    f"ids starting {', '.join(SYSTEM_ID_PREFIXES)} belong to items only the "
                    "gatekeeper writes")
            if action.kind not in kinds.fields:
                raise InvalidAction(f"unknown kind {action.kind!r}")
            for name, value in action.fields.items():
                if name in RESERVED_FIELDS:
                    raise InvalidAction(f"field {name!r} is set only by the gatekeeper")
                if name not in kinds.fields[action.kind]:
                    raise InvalidAction(f"{action.kind} has no field {name!r}")
                if not is_value(value):
                    raise InvalidAction(f"bad value for field {name!r}")
        case EditField():
            _check_id(action.item_id)
            if action.field in RESERVED_FIELDS:
                raise InvalidAction(f"field {action.field!r} is set only by the gatekeeper")
            if not any(action.field in f for f in kinds.fields.values()):
                raise InvalidAction(f"no kind has a field {action.field!r}")
            if not is_value(action.value):
                raise InvalidAction("bad new value")
            if action.last_seen is not None and not is_value(action.last_seen):
                raise InvalidAction("bad last_seen value")
        case AddLink() | RemoveLink():
            _check_id(action.from_id)
            _check_id(action.to_id)
            if action.link not in kinds.links:
                raise InvalidAction(f"unknown link type {action.link!r}")
            if action.from_id == action.to_id:
                raise InvalidAction("a link cannot join an item to itself")
        case RemoveItem():
            _check_id(action.item_id)
        case _:
            raise InvalidAction(f"not an action: {action!r}")


def validate_with_facts(action: Action, facts: Facts, kinds: Kinds = SHOP) -> None:
    """Checks that need what the store says about the items touched."""
    if isinstance(action, AddItem) and action.kind in SYSTEM_KINDS:
        raise InvalidAction("system items are written only by the gatekeeper")
    if any(k in SYSTEM_KINDS for k in (facts.target_kind, facts.from_kind, facts.to_kind)):
        raise InvalidAction("system items are written only by the gatekeeper")
    match action:
        case AddItem():
            if facts.target_kind is not None:
                raise InvalidAction(f"id {action.item_id} is already taken")
        case EditField():
            if facts.target_kind is None:
                raise InvalidAction(f"no item {action.item_id}")
            if action.field not in kinds.fields.get(facts.target_kind, frozenset()):
                raise InvalidAction(f"{facts.target_kind} has no field {action.field!r}")
        case AddLink():
            if facts.from_kind is None:
                raise InvalidAction(f"no item {action.from_id}")
            if facts.to_kind is None:
                raise InvalidAction(f"no item {action.to_id}")
            if (facts.from_kind, facts.to_kind) not in kinds.links.get(action.link, frozenset()):
                raise InvalidAction(
                    f"{action.link} cannot join {facts.from_kind} to {facts.to_kind}")
        case RemoveLink():
            if facts.from_kind is None:
                raise InvalidAction(f"no item {action.from_id}")
            if facts.to_kind is None:
                raise InvalidAction(f"no item {action.to_id}")
            if (facts.from_kind, facts.to_kind) not in kinds.links.get(action.link, frozenset()):
                raise InvalidAction(
                    f"{action.link} cannot join {facts.from_kind} to {facts.to_kind}")
        case RemoveItem():
            if facts.target_kind is None:
                raise InvalidAction(f"no item {action.item_id}")
        case _:
            raise InvalidAction(f"not an action: {action!r}")
