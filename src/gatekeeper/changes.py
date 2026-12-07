"""The statement of a change of mind: the one exact text a person signs with a passkey.

`build_statement` makes the canonical text from plain arguments, `parse_statement` reads it
back and refuses anything else, and `check_facts` checks it against what a copy's graph holds
(`docs/changes.md`). Nothing here talks to Relate or checks a signature.
"""

import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Mapping

from . import passkeys
from .actions import InvalidAction, id_prefix
from .kinds import Kinds
from .schema import ITEM_ID, MAX_TEXT, is_value
from .slips import HELPER_NAME

WHAT = "change of mind"
MAX_ITEMS = 200  # the most choices a statement may name in each of stays, goes and adds
MAX_BASED_ON = 20  # the most research notes one change may cite

# the kinds and links a change of mind writes; a copy's kinds file must hold them all
NEEDED_KINDS = ("Idea", "Version", "Choice", "Person")
NEEDED_LINKS = (("OF", "Version", "Idea"), ("REPLACES", "Version", "Version"),
                ("PART_OF", "Choice", "Version"), ("PART_OF", "Choice", "Choice"),
                ("DROPS", "Version", "Choice"), ("SIGNED_BY", "Version", "Person"))

_BASE_KEYS = {"what", "person", "copy", "version", "idea", "sentence", "reason", "replaces",
              "stays", "goes", "adds"}
# keys a statement may also carry; each is written only when it holds something
_OPTIONAL_KEYS = {"idea_title", "product", "part_notes", "drop_reasons", "needs",
                  "based_on", "asks", "options", "picks", "rested_on", "asked_from"}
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
class PartNote:
    """A short description of one part of the new version (kept or new)."""
    part: str
    text: str


@dataclass(frozen=True)
class DropReason:
    """Why one part is dropped by the new version, and the team's words it came from ("" if
    none are given)."""
    part: str
    reason: str
    words: str


@dataclass(frozen=True)
class Need:
    """A new NEEDS link between two parts of the new version: `part` needs `needs`."""
    part: str
    needs: str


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
    product: str | None = None  # what the product is as of this version
    part_notes: tuple[PartNote, ...] = ()
    drop_reasons: tuple[DropReason, ...] = ()
    needs: tuple[Need, ...] = ()  # new NEEDS links, written with the change
    based_on: tuple[str, ...] = ()  # the research notes the change cites, each a BASED_ON link
    # open questions (`questions.py`): the questions it asks, the options it offers, the picks it
    # makes and the notes each pick rests on, as `questions.Ask`, `Offer`, `Pick` and `Rest`
    asks: tuple = ()
    options: tuple = ()
    picks: tuple = ()
    rested_on: tuple = ()
    asked_from: tuple = ()  # `questions.From`: the helper's raise a question was asked from


def _dict(st: Statement) -> dict:
    d = {"what": WHAT, "person": st.person, "copy": st.copy, "version": st.version,
         "idea": st.idea, "sentence": st.sentence, "reason": st.reason,
         "replaces": st.replaces, "stays": sorted(st.stays), "goes": sorted(st.goes),
         "adds": [f"{a.id}|{a.parent}|{a.title}" for a in st.adds]}
    if st.idea_title is not None:
        d["idea_title"] = st.idea_title
    if st.product is not None:
        d["product"] = st.product
    if st.part_notes:
        d["part_notes"] = [f"{n.part}|{n.text}" for n in sorted(st.part_notes, key=lambda n: n.part)]
    if st.drop_reasons:
        d["drop_reasons"] = [f"{r.part}|{r.reason}|{r.words}"
                             for r in sorted(st.drop_reasons, key=lambda r: r.part)]
    if st.needs:
        d["needs"] = sorted(f"{n.part}|{n.needs}" for n in st.needs)
    if st.based_on:
        d["based_on"] = sorted(st.based_on)
    _question_keys(st, d)
    return d


def _question_keys(st: Statement, d: dict) -> None:
    """Put the five question keys in `d`, each only when it holds something."""
    from . import questions
    for key, entries, text in (("asks", st.asks, questions.ask_text),
                               ("options", st.options, questions.offer_text),
                               ("picks", st.picks, questions.pick_text),
                               ("rested_on", st.rested_on, questions.rest_text),
                               ("asked_from", st.asked_from, questions.from_text)):
        if entries:
            d[key] = sorted(text(e) for e in entries)


def build_statement(person: str, copy: str, version: str, idea: str, sentence: str,
                    reason: str, replaces: str = "", stays=(), goes=(), adds=(),
                    idea_title: str | None = None, product: str | None = None,
                    part_notes=(), drop_reasons=(), needs=(), based_on=(), asks=(), options=(),
                    picks=(), rested_on=(), asked_from=()) -> str:
    """The canonical text of a change of mind. `adds` is a list of `(id, parent, title)`,
    `part_notes` a list of `(part id, text)` and `drop_reasons` a list of `(part id, reason,
    words)`, `needs` a list of `(part id, part id it needs)`. `stays`, `goes`, `part_notes`,
    `drop_reasons`, `needs` and `based_on` (a list of ResearchNote ids) are written sorted. `asks` is
    a list of `(question id, part id or "", title)`, `options` of `(option id, question id, title)`,
    `picks` of `(question id, option id, new part id, "evidence" or "best call")` and `rested_on` of
    `(question id, note id)` and `asked_from` of `(question id, raised id)` (`questions.py`), written sorted. Raises
    `ChangeError` if the arguments are not a well-formed statement."""
    for kind, parts in (("part note", [n[0] for n in part_notes]),
                        ("drop reason", [r[0] for r in drop_reasons]),
                        ("need", [p for n in needs for p in n])):
        for part in parts:  # the part id ends at the first bar, so a bar in it moves the text
            if not isinstance(part, str) or not ITEM_ID.fullmatch(part):
                raise ChangeError(f"the part id in a {kind} is not a valid item id: {part!r}")
    for _, why, _ in drop_reasons:
        if "|" in why:  # the words that follow are split off at the first two bars
            raise ChangeError("the reason for dropping a part holds no '|' (the team's words may)")
    st = Statement(person, copy, version, idea, idea_title, sentence, reason, replaces,
                   tuple(stays), tuple(goes), tuple(NewChoice(*a) for a in adds), product,
                   tuple(PartNote(*n) for n in part_notes),
                   tuple(DropReason(*r) for r in drop_reasons), tuple(Need(*n) for n in needs),
                   tuple(based_on), *_question_entries(asks, options, picks, rested_on, asked_from))
    text = passkeys.canonical_statement(_dict(st)).decode("utf-8")
    parse_statement(text)  # never build a text that no copy would read
    return text


def _question_entries(asks, options, picks, rested_on, asked_from=()) -> tuple:
    from . import questions
    return (tuple(questions.Ask(*a) for a in asks), tuple(questions.Offer(*o) for o in options),
            tuple(questions.Pick(*p) for p in picks), tuple(questions.Rest(*r) for r in rested_on),
            tuple(questions.From(*f) for f in asked_from))


def _text(value, what: str, limit: bool = True) -> str:
    if not isinstance(value, str):
        raise ChangeError(f"{what} must be text")
    if limit and not is_value(value):
        raise ChangeError(f"{what} is too long (at most {MAX_TEXT} characters) or not valid text")
    return value


def _plain(value, what: str) -> str:
    """Text for one of the three product fields: as `_text`, and no control characters."""
    _text(value, what)
    if any(unicodedata.category(ch) == "Cc" for ch in value):
        raise ChangeError(f"{what} holds a control character")
    return value


def _ids(value, what: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ChangeError(f"{what} must be a list of part ids")
    if len(value) > MAX_ITEMS:
        raise ChangeError(f"{what} names more than {MAX_ITEMS} parts")
    for v in value:
        if not ITEM_ID.fullmatch(v):
            raise ChangeError(f"{v!r} in {what} is not a valid id")
    if len(set(value)) != len(value):
        raise ChangeError(f"{what} names a part twice")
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
        raise ChangeError("the statement is not a change")
    if d.keys() - _OPTIONAL_KEYS != _BASE_KEYS:
        raise ChangeError("a change needs exactly: " + ", ".join(sorted(_BASE_KEYS))
                          + " (and idea_title for an idea's first version; product, part_notes, "
                          "drop_reasons, needs, based_on, asks, options, picks, rested_on and asked_from when given)")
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
        raise ChangeError("a change needs a sentence")
    if replaces and not reason.strip():
        raise ChangeError("a change needs a reason (only an idea's first version may "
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
        raise ChangeError("a part cannot be both kept and dropped")
    if not replaces and (stays or goes):
        raise ChangeError("an idea's first version replaces nothing, so no part is kept or dropped")
    adds_raw = d["adds"]
    if not isinstance(adds_raw, list) or len(adds_raw) > MAX_ITEMS:
        raise ChangeError(f"adds must be a list of at most {MAX_ITEMS} entries")
    adds: list[NewChoice] = []
    for entry in adds_raw:
        parts = entry.split("|", 2) if isinstance(entry, str) else []
        if len(parts) != 3 or not ITEM_ID.fullmatch(parts[0]) or not ITEM_ID.fullmatch(parts[1]):
            raise ChangeError("each add is <new part id>|<parent id>|<title>")
        if not parts[2].strip() or not is_value(parts[2]):
            raise ChangeError(f"the title of new part {parts[0]} is empty or too long")
        adds.append(NewChoice(*parts))
    ids = [a.id for a in adds]
    if len(set(ids)) != len(ids):
        raise ChangeError("adds names a new part twice")
    named = [version, idea, *stays, *goes, *ids, *([replaces] if replaces else [])]
    if len(set(named)) != len(named):
        raise ChangeError("the statement uses one id for two things")
    product = None
    if "product" in d:
        product = _plain(d["product"], "the product statement")
        if not product.strip():
            raise ChangeError("the product statement is empty")
    notes, drops = _part_notes(d.get("part_notes")), _drop_reasons(d.get("drop_reasons"))
    st = Statement(person, copy, version, idea, idea_title, sentence, reason, replaces,
                   stays, goes, tuple(adds), product, notes, drops, _needs(d.get("needs")),
                   _based_on(d.get("based_on")), *_parse_questions(d))
    _check_questions(st)
    for what, stored in (("part_notes", stored_part_notes(st)),
                         ("drop_reasons", stored_drop_reasons(st))):
        if stored is not None and not is_value(stored):
            raise ChangeError(f"the {what} together are too long to keep (at most {MAX_TEXT} "
                              "characters as saved)")
    return st


def _parse_questions(d: dict) -> tuple:
    from . import questions
    return questions.parse_keys(d)


def _check_questions(st: Statement) -> None:
    from . import questions
    questions.check_statement(st)


def _entries(raw, what: str) -> list[list[str]] | None:
    if raw is None:
        return None
    if (not isinstance(raw, list) or not raw or len(raw) > MAX_ITEMS
            or not all(isinstance(e, str) for e in raw)):
        raise ChangeError(f"{what} is a list of 1 to {MAX_ITEMS} entries, or left out")
    return raw


def _part_notes(raw) -> tuple[PartNote, ...]:
    out: list[PartNote] = []
    for entry in _entries(raw, "part_notes") or []:
        part, bar, text = entry.partition("|")
        if not bar or not ITEM_ID.fullmatch(part):
            raise ChangeError("each part note is <part id>|<text>")
        _plain(text, f"the note for part {part}")
        if not text.strip():
            raise ChangeError(f"the note for part {part} is empty")
        out.append(PartNote(part, text))
    if len({n.part for n in out}) != len(out):
        raise ChangeError("part_notes gives one part two notes")
    return tuple(out)


def _needs(raw) -> tuple[Need, ...]:
    entries = _entries(raw, "needs")
    if entries is None:
        return ()
    if entries != sorted(entries):
        raise ChangeError("needs is written sorted")
    out: list[Need] = []
    for entry in entries:
        part, bar, needed = entry.partition("|")
        if not bar or not ITEM_ID.fullmatch(part) or not ITEM_ID.fullmatch(needed):
            raise ChangeError("each need is <part id>|<part id it needs>")
        if part == needed:
            raise ChangeError(f"part {part} cannot need itself")
        out.append(Need(part, needed))
    if len(set(entries)) != len(entries):
        raise ChangeError("needs names a pair of parts twice")
    return tuple(out)


def _based_on(raw) -> tuple[str, ...]:
    if raw is None:
        return ()
    if (not isinstance(raw, list) or not raw or len(raw) > MAX_BASED_ON
            or not all(isinstance(e, str) for e in raw)):
        raise ChangeError(f"based_on is a list of 1 to {MAX_BASED_ON} research note ids, or left "
                          "out")
    for note in raw:
        if not ITEM_ID.fullmatch(note):
            raise ChangeError(f"based_on holds {note!r}, which is not a valid id")
    if raw != sorted(raw):
        raise ChangeError("based_on is written sorted")
    if len(set(raw)) != len(raw):
        raise ChangeError("based_on names a research note twice")
    return tuple(raw)


def _drop_reasons(raw) -> tuple[DropReason, ...]:
    out: list[DropReason] = []
    for entry in _entries(raw, "drop_reasons") or []:
        parts = entry.split("|", 2)
        if len(parts) != 3 or not ITEM_ID.fullmatch(parts[0]):
            raise ChangeError("each drop reason is <part id>|<reason>|<the team's words, or "
                              "nothing>")
        part, reason, words = parts
        _plain(reason, f"the reason for dropping part {part}")
        _plain(words, f"the words behind dropping part {part}")
        if not reason.strip():
            raise ChangeError(f"the reason for dropping part {part} is empty")
        out.append(DropReason(part, reason, words))
    if len({r.part for r in out}) != len(out):
        raise ChangeError("drop_reasons gives one part two reasons")
    return tuple(out)


def stored_part_notes(st: Statement) -> str | None:
    """The part notes as the Version item keeps them: a text holding a JSON list of `[part id,
    text]` pairs sorted by part id (the kinds file has no list type); None when there are none."""
    if not st.part_notes:
        return None
    return json.dumps([[n.part, n.text] for n in sorted(st.part_notes, key=lambda n: n.part)],
                      ensure_ascii=False, separators=(",", ":"))


def stored_drop_reasons(st: Statement) -> str | None:
    """The drop reasons as the Version item keeps them: a text holding a JSON list of `[part
    id, reason, words]` triples sorted by part id; None when there are none."""
    if not st.drop_reasons:
        return None
    return json.dumps([[r.part, r.reason, r.words]
                       for r in sorted(st.drop_reasons, key=lambda r: r.part)],
                      ensure_ascii=False, separators=(",", ":"))


def name_parts(refs: list[str], adds: list[tuple[str, str, str]]) -> list[str]:
    """Part ids for what a person typed: an id, or the title of a part added in the same draft
    (`adds` as `(id, parent, title)`). A title that two added parts share is refused."""
    out = []
    for ref in refs:
        found = [a[0] for a in adds if a[2] == ref]
        if len(found) > 1:
            raise ChangeError(f"{ref!r} is the title of more than one part added here; use an id")
        out.append(found[0] if found else ref)
    return out


def to_text(st: Statement) -> str:
    """The canonical text of a parsed statement."""
    return passkeys.canonical_statement(_dict(st)).decode("utf-8")


# what a passkey's assertion and credential id may add to a record: a size to allow for when
# a statement is checked before anyone has signed it (a real assertion is far smaller)
_ASSERTION_ALLOWANCE = {"authenticator_data": "x" * 400, "client_data_json": "x" * 2000,
                        "signature": "x" * 200}
_CREDENTIAL_ALLOWANCE = "x" * 1400
_SEEN_ALLOWANCE = 2000  # bytes for the record's `seen` and a large record number


def size_problem(statement_text: str, person: str, copy: str,
                 action_name: str = "change_of_mind") -> str | None:
    """Plain words if the record that would carry this statement could not be shared (more
    than one sync line), else None. Used before anyone signs: drafts and previews. A person's
    demo statement is carried by `person_statement` (`demo.size_problem`)."""
    from . import records
    action = {"action": action_name, "statement": statement_text,
              "assertion": dict(_ASSERTION_ALLOWANCE), "credential": _CREDENTIAL_ALLOWANCE}
    size = records.export_size(10 ** 9, copy, person, "2026-11-28T10:00:00Z", action) \
        + _SEEN_ALLOWANCE
    return records.too_big_reason(size)


def require_kinds(kinds: Kinds) -> None:
    """A change of mind is valid only on a copy whose kinds file has the `[signed]` table and
    the kinds and links the change writes."""
    if not kinds.signed_kinds:
        raise ChangeError("this copy's kinds file has no [signed] table, so it takes no "
                          "change")
    for k in NEEDED_KINDS:
        if k not in kinds.fields:
            raise ChangeError(f"this copy's kinds have no {k}, so it takes no change")
    for link, a, b in NEEDED_LINKS:
        if (a, b) not in kinds.links.get(link, frozenset()):
            raise ChangeError(f"this copy's kinds allow no {link} from {a} to {b}, so it "
                              "takes no change")


# the one line a copy gives when its kinds cannot take a change that cites research notes
BASED_ON_NO_KINDS = ("this copy's kinds have no ResearchNote, so it takes no change based on "
                     "research notes; take the newer kinds file")


def require_based_on(st: Statement, kinds: Kinds) -> None:
    """A statement that cites research notes is valid only on a copy whose kinds have ResearchNote
    and BASED_ON from Version to ResearchNote."""
    if st.based_on and ("ResearchNote" not in kinds.fields
                        or ("Version", "ResearchNote") not in kinds.links.get("BASED_ON", frozenset())):
        raise ChangeError(BASED_ON_NO_KINDS)


def require_fields(st: Statement, kinds: Kinds) -> None:
    """A statement that carries `product`, `part_notes` or `drop_reasons` is valid only on a
    copy whose kinds file lists each of them on Version, and one that carries `needs` only on a
    copy whose kinds allow NEEDS from Choice to Choice (`docs/kinds.md`); the first line is the
    one `cypher.statements_for_change` gives when it stores one."""
    for name, value in (("product", st.product), ("part_notes", st.part_notes),
                        ("drop_reasons", st.drop_reasons)):
        if value and name not in kinds.fields["Version"]:
            raise ChangeError(f"this copy's kinds have no {name} on a Version, so it "
                              "takes no change that carries one (docs/kinds.md)")
    if st.needs and ("Choice", "Choice") not in kinds.links.get("NEEDS", frozenset()):
        raise ChangeError("this copy's kinds allow no NEEDS from Choice to Choice, so it takes "
                          "no change that carries needs (docs/kinds.md)")
    require_based_on(st, kinds)
    require_questions(st, kinds)


def require_questions(st: Statement, kinds: Kinds) -> None:
    """A statement that asks, offers, picks or rests a pick on notes is valid only on a copy whose
    kinds have what each key writes (`questions.require_kinds`)."""
    from . import questions
    questions.require_kinds(st, kinds)


@dataclass(frozen=True)
class ChangeFacts:
    """What a copy's graph says about the items a statement names (`Store.change_facts`)."""

    kind_of: Mapping[str, str | None]  # every id the statement names -> its kind, None if free
    replaced_choices: frozenset[str]  # the choices PART_OF the replaced version
    replaced_idea: str | None  # the Idea the replaced version is OF
    idea_versions: int  # how many Versions are OF the idea
    # only worked out when the statement has part notes or drop reasons
    kept_parts: frozenset[str] = frozenset()  # live under the new version, from the replaced one
    dropped_parts: frozenset[str] = frozenset()  # dropped by the new version, nested ones too
    # the cited ids this copy does not hold as items but refused on arrival (a Refusal touching
    # the id): a person's change citing one is taken, and BASED_ON is written to the notes present
    refused_notes: frozenset[str] = frozenset()
    # only read when the statement has picks: each option named -> the question it is an option of
    option_of: Mapping[str, str] = field(default_factory=dict)


def ids_named(st: Statement) -> list[str]:
    """Every id a statement names, once each."""
    out = [st.version, st.idea, *st.stays, *st.goes, *(a.id for a in st.adds),
           *(a.parent for a in st.adds), *(p for n in st.needs for p in (n.part, n.needs)), *st.based_on]
    if st.replaces:
        out.append(st.replaces)
    if st.asks or st.options or st.picks or st.rested_on or st.asked_from:
        from . import questions
        out.extend(questions.ids_named(st))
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
            raise ChangeError(f"there is no part {cid} here")
    named = set(st.stays) | set(st.goes)
    if named != set(facts.replaced_choices):
        left_out = sorted(set(facts.replaced_choices) - named)
        extra = sorted(named - set(facts.replaced_choices))
        if left_out:
            raise ChangeError(f"part {left_out[0]} of version {st.replaces} is neither "
                              "kept nor dropped")
        raise ChangeError(f"part {extra[0]} is not a part of version {st.replaces}")
    allowed_parents = {st.version, *st.stays}
    for a in st.adds:
        _new_id("Choice", a.id, copy_name, "a new part's id")
        if kind_of.get(a.id) is not None:
            raise ChangeError(f"id {a.id} is already taken")
        if a.parent not in allowed_parents:
            raise ChangeError(f"the parent {a.parent} of new part {a.id} is not the new "
                              "version, a part that is kept or an earlier new part")
        allowed_parents.add(a.id)
    live = set(facts.kept_parts) | {a.id for a in st.adds}
    for n in st.part_notes:
        if n.part in facts.dropped_parts:
            raise ChangeError(f"part {n.part} is dropped by this change, so it takes a reason, "
                              "not a description")
        if n.part not in live:
            raise ChangeError(f"there is no part {n.part} in this version to describe")
    for r in st.drop_reasons:
        if r.part not in facts.dropped_parts:
            raise ChangeError(f"part {r.part} is not dropped by this change, so it takes no "
                              "reason for dropping")
    for n in st.needs:
        for part in (n.part, n.needs):
            if part in live:
                continue
            if kind_of.get(part) != "Choice":
                raise ChangeError(f"there is no part {part} here, so it cannot be in a need")
            raise ChangeError(f"part {part} is not in this version (it is dropped, or "
                              "was never part of it), so it cannot be in a need")
    for note in st.based_on:
        if kind_of.get(note) is None and note in facts.refused_notes:
            continue  # a helper's note this copy refused is not a reason to hold a person's change
        if kind_of.get(note) != "ResearchNote":
            raise ChangeError(f"{note} is not a research note here, so the change cannot be "
                              "based on it")
    _check_question_facts(st, facts, live)


def _check_question_facts(st: Statement, facts: ChangeFacts, live: set[str]) -> None:
    from . import questions
    questions.check_facts(st, facts, live)
