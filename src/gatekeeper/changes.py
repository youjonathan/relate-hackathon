"""The statement of a change of mind: the one exact text a person signs with a passkey.

`build_statement` makes the canonical text from plain arguments, `parse_statement` reads it
back and refuses anything else, and `check_facts` checks it against what a copy's graph holds
(`docs/changes.md`). Nothing here talks to Relate or checks a signature.
"""

import json
import re
from dataclasses import dataclass
from typing import Mapping

from . import passkeys
from .actions import InvalidAction, id_prefix
from .kinds import Kinds
from .schema import ITEM_ID, MAX_TEXT, is_value
from .slips import HELPER_NAME

WHAT = "change of mind"
MAX_ITEMS = 200  # the most choices a statement may name in each of stays, goes and adds

# the kinds and links a change of mind writes; a copy's kinds file must hold them all
NEEDED_KINDS = ("Idea", "Version", "Choice", "Person")
NEEDED_LINKS = (("OF", "Version", "Idea"), ("REPLACES", "Version", "Version"),
                ("PART_OF", "Choice", "Version"), ("PART_OF", "Choice", "Choice"),
                ("DROPS", "Version", "Choice"), ("SIGNED_BY", "Version", "Person"))

_BASE_KEYS = {"what", "person", "copy", "version", "idea", "sentence", "reason", "replaces",
              "stays", "goes", "adds"}
_SUFFIX = re.compile(r"[a-z0-9]+")


class ChangeError(InvalidAction):
    """A statement that is not a change of mind, or does not fit a copy's graph; the message
    says what is wrong."""


@dataclass(frozen=True)
class NewChoice:
    id: str
    parent: str
    title: str


@dataclass(frozen=True)
class Statement:
    person: str
    copy: str
    version: str
    idea: str
    idea_title: str | None  # set only for an idea's first version, which adds the Idea
    sentence: str
    reason: str
    replaces: str  # the replaced version's id, or "" for an idea's first version
    stays: tuple[str, ...]
    goes: tuple[str, ...]
    adds: tuple[NewChoice, ...]


def _dict(st: Statement) -> dict:
    d = {"what": WHAT, "person": st.person, "copy": st.copy, "version": st.version,
         "idea": st.idea, "sentence": st.sentence, "reason": st.reason,
         "replaces": st.replaces, "stays": sorted(st.stays), "goes": sorted(st.goes),
         "adds": [f"{a.id}|{a.parent}|{a.title}" for a in st.adds]}
    if st.idea_title is not None:
        d["idea_title"] = st.idea_title
    return d


def build_statement(person: str, copy: str, version: str, idea: str, sentence: str,
                    reason: str, replaces: str = "", stays=(), goes=(), adds=(),
                    idea_title: str | None = None) -> str:
    """The canonical text of a change of mind. `adds` is a list of `(id, parent, title)`.
    `stays` and `goes` are written sorted. Raises `ChangeError` if the arguments are not a
    well-formed statement."""
    st = Statement(person, copy, version, idea, idea_title, sentence, reason, replaces,
                   tuple(stays), tuple(goes), tuple(NewChoice(*a) for a in adds))
    text = passkeys.canonical_statement(_dict(st)).decode("utf-8")
    parse_statement(text)  # never build a text that no copy would read
    return text


def _text(value, what: str, limit: bool = True) -> str:
    if not isinstance(value, str):
        raise ChangeError(f"{what} must be text")
    if limit and not is_value(value):
        raise ChangeError(f"{what} is too long (at most {MAX_TEXT} characters) or not valid text")
    return value


def _ids(value, what: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ChangeError(f"{what} must be a list of choice ids")
    if len(value) > MAX_ITEMS:
        raise ChangeError(f"{what} names more than {MAX_ITEMS} choices")
    for v in value:
        if not ITEM_ID.fullmatch(v):
            raise ChangeError(f"{v!r} in {what} is not a valid id")
    if len(set(value)) != len(value):
        raise ChangeError(f"{what} names a choice twice")
    return tuple(value)


def parse_statement(text) -> Statement:
    """Read a statement's text; anything that is not exactly a change of mind in canonical
    form raises `ChangeError`."""
    if not isinstance(text, str):
        raise ChangeError("a statement is text")
    try:
        data = text.encode("utf-8")
    except UnicodeEncodeError:
        raise ChangeError("the statement is not valid Unicode text") from None
    if not passkeys.is_canonical(data):
        raise ChangeError("the statement is not in canonical form")
    d = json.loads(text)
    if not isinstance(d, dict):
        raise ChangeError("a statement is an object")
    if d.get("what") != WHAT:
        raise ChangeError(f"the statement is not a {WHAT}")
    if d.keys() - {"idea_title"} != _BASE_KEYS:
        raise ChangeError("a change of mind needs exactly: " + ", ".join(sorted(_BASE_KEYS))
                          + " (and idea_title for an idea's first version)")
    person, copy = _text(d["person"], "person"), _text(d["copy"], "copy")
    if not HELPER_NAME.fullmatch(person):
        raise ChangeError("the person's name is not a valid name")
    if not HELPER_NAME.fullmatch(copy):
        raise ChangeError("the copy's name is not a valid name")
    version, idea = _text(d["version"], "version"), _text(d["idea"], "idea")
    replaces = _text(d["replaces"], "replaces")
    for what, v in (("version", version), ("idea", idea)):
        if not ITEM_ID.fullmatch(v):
            raise ChangeError(f"the {what} id {v!r} is not a valid id")
    if replaces and not ITEM_ID.fullmatch(replaces):
        raise ChangeError(f"the replaced version id {replaces!r} is not a valid id")
    sentence, reason = _text(d["sentence"], "the sentence"), _text(d["reason"], "the reason")
    if not sentence.strip():
        raise ChangeError("a change of mind needs a sentence")
    if replaces and not reason.strip():
        raise ChangeError("a change of mind needs a reason (only an idea's first version may "
                          "have none)")
    idea_title = None
    if "idea_title" in d:
        idea_title = _text(d["idea_title"], "idea_title")
        if replaces:
            raise ChangeError("idea_title belongs to an idea's first version, which replaces "
                              "nothing")
        if not idea_title.strip():
            raise ChangeError("idea_title is empty")
    stays, goes = _ids(d["stays"], "stays"), _ids(d["goes"], "goes")
    if set(stays) & set(goes):
        raise ChangeError("a choice is in both stays and goes")
    if not replaces and (stays or goes):
        raise ChangeError("an idea's first version replaces nothing, so no choice stays or goes")
    adds_raw = d["adds"]
    if not isinstance(adds_raw, list) or len(adds_raw) > MAX_ITEMS:
        raise ChangeError(f"adds must be a list of at most {MAX_ITEMS} entries")
    adds: list[NewChoice] = []
    for entry in adds_raw:
        parts = entry.split("|", 2) if isinstance(entry, str) else []
        if len(parts) != 3 or not ITEM_ID.fullmatch(parts[0]) or not ITEM_ID.fullmatch(parts[1]):
            raise ChangeError("each add is <new choice id>|<parent id>|<title>")
        if not parts[2].strip() or not is_value(parts[2]):
            raise ChangeError(f"the title of new choice {parts[0]} is empty or too long")
        adds.append(NewChoice(*parts))
    ids = [a.id for a in adds]
    if len(set(ids)) != len(ids):
        raise ChangeError("adds names a new choice twice")
    named = [version, idea, *stays, *goes, *ids, *([replaces] if replaces else [])]
    if len(set(named)) != len(named):
        raise ChangeError("the statement uses one id for two things")
    return Statement(person, copy, version, idea, idea_title, sentence, reason, replaces,
                     stays, goes, tuple(adds))


def to_text(st: Statement) -> str:
    """The canonical text of a parsed statement."""
    return passkeys.canonical_statement(_dict(st)).decode("utf-8")


# what a passkey's assertion and credential id may add to a record: a size to allow for when
# a statement is checked before anyone has signed it (a real assertion is far smaller)
_ASSERTION_ALLOWANCE = {"authenticator_data": "x" * 400, "client_data_json": "x" * 2000,
                        "signature": "x" * 200}
_CREDENTIAL_ALLOWANCE = "x" * 1400
_SEEN_ALLOWANCE = 2000  # bytes for the record's `seen` and a large record number


def size_problem(statement_text: str, person: str, copy: str) -> str | None:
    """Plain words if the record that would carry this statement could not be shared (more
    than one sync line), else None. Used before anyone signs: drafts and previews."""
    from . import records
    action = {"action": "change_of_mind", "statement": statement_text,
              "assertion": dict(_ASSERTION_ALLOWANCE), "credential": _CREDENTIAL_ALLOWANCE}
    size = records.export_size(10 ** 9, copy, person, "2026-11-28T10:00:00Z", action) \
        + _SEEN_ALLOWANCE
    return records.too_big_reason(size)


def require_kinds(kinds: Kinds) -> None:
    """A change of mind is valid only on a copy whose kinds file has the `[signed]` table and
    the kinds and links the change writes."""
    if not kinds.signed_kinds:
        raise ChangeError("this copy's kinds file has no [signed] table, so it takes no "
                          "change of mind")
    for k in NEEDED_KINDS:
        if k not in kinds.fields:
            raise ChangeError(f"this copy's kinds have no {k}, so it takes no change of mind")
    for link, a, b in NEEDED_LINKS:
        if (a, b) not in kinds.links.get(link, frozenset()):
            raise ChangeError(f"this copy's kinds allow no {link} from {a} to {b}, so it "
                              "takes no change of mind")


@dataclass(frozen=True)
class ChangeFacts:
    """What a copy's graph says about the items a statement names (`Store.change_facts`)."""

    kind_of: Mapping[str, str | None]  # every id the statement names -> its kind, None if free
    replaced_choices: frozenset[str]  # the choices PART_OF the replaced version
    replaced_idea: str | None  # the Idea the replaced version is OF
    idea_versions: int  # how many Versions are OF the idea


def ids_named(st: Statement) -> list[str]:
    """Every id a statement names, once each."""
    out = [st.version, st.idea, *st.stays, *st.goes, *(a.id for a in st.adds),
           *(a.parent for a in st.adds)]
    if st.replaces:
        out.append(st.replaces)
    return list(dict.fromkeys(out))


def _new_id(kind: str, item_id: str, copy: str, what: str) -> None:
    prefix = id_prefix(kind, copy)
    if not item_id.startswith(prefix) or not _SUFFIX.fullmatch(item_id[len(prefix):]):
        raise ChangeError(f"{what} {item_id} must be {prefix} and then letters and digits "
                          "only, so two copies never pick the same name")


def check_facts(st: Statement, facts: ChangeFacts, copy_name: str) -> None:
    """Check a statement against this copy's graph; `ChangeError` says the first problem."""
    kind_of = facts.kind_of
    if st.copy != copy_name:
        raise ChangeError(f"the statement is for copy {st.copy}, not {copy_name}")
    _new_id("Version", st.version, copy_name, "the new version's id")
    if kind_of.get(st.version) is not None:
        raise ChangeError(f"id {st.version} is already taken")
    if st.idea_title is not None:
        _new_id("Idea", st.idea, copy_name, "the new idea's id")
        if kind_of.get(st.idea) is not None:
            raise ChangeError(f"id {st.idea} is already taken")
    else:
        if kind_of.get(st.idea) != "Idea":
            raise ChangeError(f"there is no idea {st.idea} here")
    if st.replaces:
        if kind_of.get(st.replaces) != "Version":
            raise ChangeError(f"there is no version {st.replaces} here to replace")
        if facts.replaced_idea != st.idea:
            raise ChangeError(f"version {st.replaces} is not a version of idea {st.idea}")
    elif facts.idea_versions:
        raise ChangeError(f"idea {st.idea} already has a version, so a new one must replace "
                          "one")
    for cid in (*st.stays, *st.goes):
        if kind_of.get(cid) != "Choice":
            raise ChangeError(f"there is no choice {cid} here")
    named = set(st.stays) | set(st.goes)
    if named != set(facts.replaced_choices):
        left_out = sorted(set(facts.replaced_choices) - named)
        extra = sorted(named - set(facts.replaced_choices))
        if left_out:
            raise ChangeError(f"choice {left_out[0]} of version {st.replaces} is in neither "
                              "stays nor goes")
        raise ChangeError(f"choice {extra[0]} is not a choice of version {st.replaces}")
    allowed_parents = {st.version, *st.stays}
    for a in st.adds:
        _new_id("Choice", a.id, copy_name, "a new choice's id")
        if kind_of.get(a.id) is not None:
            raise ChangeError(f"id {a.id} is already taken")
        if a.parent not in allowed_parents:
            raise ChangeError(f"the parent {a.parent} of new choice {a.id} is not the new "
                              "version, a choice that stays or an earlier new choice")
        allowed_parents.add(a.id)
