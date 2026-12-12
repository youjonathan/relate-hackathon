"""The typed write actions a helper can ask for, and their checks.

Checks here need only the schema (`validate`) or the schema plus facts the store
reports (`validate_with_facts`). Nothing here talks to Relate.
"""

import hashlib
import re
import secrets
from dataclasses import dataclass
from typing import Literal

from . import passkeys
from .kinds import Kinds
from .schema import (ITEM_ID, RESERVED_FIELDS, SHOP, SYSTEM_ID_PREFIXES, SYSTEM_KINDS,
                     is_value)

Value = str | int | float | bool

# the field the gatekeeper sets from the record's own time on add-only copies
AT_FIELD = "at"


class InvalidAction(ValueError):
    """An action that is not allowed; the message says what is wrong."""


@dataclass(frozen=True)
class AddItem:
    kind: str
    item_id: str
    fields: dict[str, Value]


@dataclass(frozen=True)
class AddIfAbsent:
    """Add an item of a kind with `named_by` unless an item with that id exists. The id is
    worked out from the named field (`named_item_id`), the same on every copy; `item_id` is
    empty only for an action read without kinds (a shape check)."""

    kind: str
    fields: dict[str, Value]
    item_id: str = ""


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


@dataclass(frozen=True)
class ChangeOfMind:
    """A person's signed change of mind: the exact statement text and either the passkey's
    assertion over it and the passkey's credential id, or the GitHub key's signature
    (`github_sig`, 64 bytes as unpadded base64url); exactly one of the two. It is granted by no
    slip line (`docs/changes.md`)."""

    statement: str
    assertion: dict | None = None
    credential: str | None = None
    github_sig: str | None = None


@dataclass(frozen=True)
class PersonStatement:
    """A person's signed statement (demo steps, a demo run, or any other statement `demo.parse_statement`
    reads): the exact statement text and
    the passkey's assertion and credential id, or the GitHub key's signature. It is granted by no
    slip line (`docs/demo.md`). Its person checks are a change of mind's."""

    statement: str
    assertion: dict | None = None
    credential: str | None = None
    github_sig: str | None = None


Action = (AddItem | AddIfAbsent | EditField | AddLink | RemoveLink | RemoveItem | ChangeOfMind
          | PersonStatement)

PERSON_NAMES = ("change_of_mind", "person_statement")
ASSERTION_KEYS = ("authenticator_data", "client_data_json", "signature")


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


_SUFFIX = re.compile(r"[a-z0-9]+")


def id_prefix(kind: str, copy_name: str) -> str:
    """What every id made by `copy_name` for an item of `kind` starts with. A kind name is
    letters and digits only (so the kind part has no hyphen) and a suffix has no hyphen, so
    the kind, the copy and the suffix can always be told apart: no two copies' ids overlap."""
    return f"{kind.lower()}-{copy_name}-"


def is_own_id(kind: str, copy_name: str, item_id: str) -> bool:
    """Whether `item_id` is one `copy_name` made for an item of `kind`: the prefix and then letters and digits only.
    A bare `startswith(id_prefix(...))` is wrong: copy `ana`'s prefix `agent-ana-` also starts `agent-ana-2-…`, an id
    of copy `ana-2`."""
    prefix = id_prefix(kind, copy_name)
    return item_id.startswith(prefix) and bool(_SUFFIX.fullmatch(item_id[len(prefix):]))


def new_item_id(kind: str, copy_name: str) -> str:
    """A new id: `<lowercase kind>-<copy name>-<8 random hex>`. Kind names hold at most 20
    characters and copy names at most 30, so it always fits the 64 characters of an id."""
    return f"{id_prefix(kind, copy_name)}{secrets.token_hex(4)}"


def named_item_id(kind: str, fields: dict, kinds: Kinds) -> str:
    """The id of the one item of a `named_by` kind with these fields: the lowercase kind and
    the first 16 hex characters of the sha256 of the named field's value."""
    by = kinds.named_by.get(kind)
    if by is None:
        raise InvalidAction(f"{kind} is not named by one of its fields")
    value = fields.get(by)
    if not isinstance(value, str) or not value:
        raise InvalidAction(f"{kind} is named by {by}, so {by} must be some text")
    digest = hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()[:16]
    return f"{kind.lower()}-{digest}"


# ---- dict form -------------------------------------------------------------

_KEYS = {
    "add_item": ("kind", "item_id", "fields"),
    "add_if_absent": ("kind", "fields"),
    "edit_field": ("item_id", "field", "value", "last_seen"),
    "add_link": ("link", "from_id", "to_id"),
    "remove_link": ("link", "from_id", "to_id"),
    "remove_item": ("item_id",),
    "change_of_mind": ("statement",),  # and the passkey pair or `github_sig`: `_PERSON_FORMS`
    "person_statement": ("statement",),
}
_PERSON_FORMS = {"passkey": ("assertion", "credential"), "github": ("github_sig",)}
GITHUB_SIG_BYTES = 64


def to_dict(action: Action) -> dict:
    match action:
        case AddItem():
            return {"action": "add_item", "kind": action.kind,
                    "item_id": action.item_id, "fields": dict(action.fields)}
        case AddIfAbsent():
            return {"action": "add_if_absent", "kind": action.kind,
                    "fields": dict(action.fields)}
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
        case ChangeOfMind():
            return {"action": "change_of_mind", **_person_proof(action)}
        case PersonStatement():
            return {"action": "person_statement", **_person_proof(action)}
    raise InvalidAction(f"not an action: {action!r}")


def _person_proof(action) -> dict:
    """The statement and the one form of proof a person's action carries."""
    if action.github_sig is not None:
        return {"statement": action.statement, "github_sig": action.github_sig}
    return {"statement": action.statement, "assertion": dict(action.assertion),
            "credential": action.credential}


def _one_proof(action) -> bool:
    """Whether a person's action carries exactly one form of proof, whole."""
    passkey = (action.assertion is not None, action.credential is not None)
    if action.github_sig is not None:
        return passkey == (False, False)
    return passkey == (True, True)


def _is_plain_value(v: object) -> bool:
    return isinstance(v, (str, int, float, bool))


def from_dict(d: object, kinds: Kinds | None = None) -> Action:
    """The action a dict says. With `kinds`, an `add_if_absent` also gets its id; without,
    this is a shape check only."""
    if not isinstance(d, dict):
        raise InvalidAction("an action must be a dict")
    name = d.get("action")
    if not isinstance(name, str) or name not in _KEYS:
        raise InvalidAction(f"unknown action {name!r}")
    expected = set(_KEYS[name]) | {"action"}
    if name in PERSON_NAMES:
        forms = [f for f, names in _PERSON_FORMS.items() if set(names) & d.keys()]
        if len(forms) > 1:
            raise InvalidAction(f"{name}: a person's record carries a passkey's assertion and "
                                "credential or a GitHub signature, never both")
        expected |= set(_PERSON_FORMS[forms[0] if forms else "passkey"])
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

    if name in ("add_item", "add_if_absent"):
        fields = d["fields"]
        if not isinstance(fields, dict):
            raise InvalidAction(f"{name}: fields must be a dict")
        for k, v in fields.items():
            if not isinstance(k, str) or not _is_plain_value(v):
                raise InvalidAction(f"{name}: bad field {k!r}")
        if name == "add_item":
            return AddItem(need_str("kind"), need_str("item_id"), dict(fields))
        kind = need_str("kind")
        item_id = named_item_id(kind, fields, kinds) if kinds is not None else ""
        return AddIfAbsent(kind, dict(fields), item_id)
    if name == "edit_field":
        return EditField(need_str("item_id"), need_str("field"),
                         need_value("value"), need_value("last_seen", allow_none=True))
    if name == "add_link":
        return AddLink(need_str("link"), need_str("from_id"), need_str("to_id"))
    if name == "remove_link":
        return RemoveLink(need_str("link"), need_str("from_id"), need_str("to_id"))
    if name in PERSON_NAMES:
        cls = ChangeOfMind if name == "change_of_mind" else PersonStatement
        if "github_sig" in d:
            sig = d["github_sig"]
            try:
                if not isinstance(sig, str) or len(passkeys.b64u_decode(sig)) != GITHUB_SIG_BYTES:
                    raise passkeys.PasskeyError("wrong size")
            except passkeys.PasskeyError:
                raise InvalidAction(f"{name}: github_sig must be 64 bytes as unpadded "
                                    "base64url") from None
            return cls(need_str("statement"), None, None, sig)
        assertion = d["assertion"]
        if (not isinstance(assertion, dict) or set(assertion) != set(ASSERTION_KEYS)
                or not all(isinstance(v, str) for v in assertion.values())):
            raise InvalidAction(f"{name}: assertion must hold exactly "
                                f"{', '.join(ASSERTION_KEYS)}, each as text")
        return cls(need_str("statement"), dict(assertion), need_str("credential"))
    return RemoveItem(need_str("item_id"))


# ---- checks ----------------------------------------------------------------

def _check_id(item_id: str) -> None:
    if not isinstance(item_id, str) or not ITEM_ID.fullmatch(item_id):
        raise InvalidAction(f"{item_id!r} is not a valid item id")


def _check_new_fields(action: AddItem | AddIfAbsent, kinds: Kinds) -> None:
    if action.kind not in kinds.fields:
        raise InvalidAction(f"unknown kind {action.kind!r}")
    for name, value in action.fields.items():
        if name in RESERVED_FIELDS:
            raise InvalidAction(f"field {name!r} is set only by All-Nighter")
        if name == AT_FIELD and kinds.add_only:
            raise InvalidAction(f"field {name!r} is set only by All-Nighter, from the "
                                "time the record is signed")
        if name not in kinds.fields[action.kind]:
            raise InvalidAction(f"{action.kind} has no field {name!r}")
        if not is_value(value):
            raise InvalidAction(f"bad value for field {name!r}")


def validate(action: Action, kinds: Kinds = SHOP, origin: str | None = None) -> None:
    """Checks that need only the kinds. `origin` is the copy the record is from (this copy
    for a request); on a copy whose kinds are add-only, a new item's id must carry it. Pass
    it wherever a record's copy is known."""
    if kinds.add_only and isinstance(action, (EditField, RemoveItem, RemoveLink)):
        raise InvalidAction(f"{kinds.name} records are only ever added")
    match action:
        case AddItem():
            _check_id(action.item_id)
            if action.item_id.startswith(SYSTEM_ID_PREFIXES):
                raise InvalidAction(
                    f"ids starting {', '.join(SYSTEM_ID_PREFIXES)} belong to items only "
                    "All-Nighter writes")
            _check_new_fields(action, kinds)
            if action.kind in kinds.named_by:
                raise InvalidAction(f"{action.kind} items are named by their "
                                    f"{kinds.named_by[action.kind]}; use add_if_absent")
            if kinds.add_only and origin is not None:
                prefix = id_prefix(action.kind, origin)
                suffix = action.item_id[len(prefix):]
                if not action.item_id.startswith(prefix) or not _SUFFIX.fullmatch(suffix):
                    raise InvalidAction(
                        f"a {action.kind} id made on {origin} is {prefix} and then letters "
                        "and digits only, so two copies never pick the same name")
        case AddIfAbsent():
            _check_new_fields(action, kinds)
            if action.kind not in kinds.named_by:
                raise InvalidAction(f"add_if_absent is only for kinds named by a field; "
                                    f"{action.kind} is not")
            if action.item_id.startswith(SYSTEM_ID_PREFIXES):
                raise InvalidAction(
                    f"ids starting {', '.join(SYSTEM_ID_PREFIXES)} belong to items only "
                    "All-Nighter writes")
            if action.item_id != named_item_id(action.kind, action.fields, kinds):
                raise InvalidAction("the item's id is not the one its "
                                    f"{kinds.named_by[action.kind]} gives")
        case EditField():
            _check_id(action.item_id)
            if action.field in RESERVED_FIELDS:
                raise InvalidAction(f"field {action.field!r} is set only by All-Nighter")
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
        case ChangeOfMind() | PersonStatement() if not _one_proof(action):
            raise InvalidAction("a person's record carries exactly one proof: a passkey's "
                                "assertion and credential, or a GitHub signature")
        case ChangeOfMind():
            from . import changes  # changes reads this module, so import late
            changes.require_kinds(kinds)
            st = changes.parse_statement(action.statement)
            if origin is not None and st.copy != origin:
                raise InvalidAction(f"the statement is for copy {st.copy}, but the record "
                                    f"is from {origin}")
        case PersonStatement():
            from . import demo  # demo reads changes, which reads this module, so import late
            st = demo.parse_statement(action.statement)
            demo.require_kinds(kinds, st)
            if origin is not None and st.copy != origin:
                raise InvalidAction(f"the statement is for copy {st.copy}, but the record "
                                    f"is from {origin}")
        case _:
            raise InvalidAction(f"not an action: {action!r}")


def validate_with_facts(action: Action, facts: Facts, kinds: Kinds = SHOP) -> None:
    """Checks that need what the store says about the items touched."""
    if isinstance(action, (AddItem, AddIfAbsent)) and action.kind in SYSTEM_KINDS:
        raise InvalidAction("system items are written only by All-Nighter")
    if any(k in SYSTEM_KINDS for k in (facts.target_kind, facts.from_kind, facts.to_kind)):
        raise InvalidAction("system items are written only by All-Nighter")
    match action:
        case ChangeOfMind():
            pass  # checked against the graph by `changes.check_facts`
        case PersonStatement():
            pass  # checked against the graph by `demo.check_facts`
        case AddItem():
            if facts.target_kind is not None:
                raise InvalidAction(f"id {action.item_id} is already taken")
        case AddIfAbsent():
            if facts.target_kind is not None and facts.target_kind != action.kind:
                raise InvalidAction(f"id {action.item_id} is already taken by a "
                                    f"{facts.target_kind}")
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
