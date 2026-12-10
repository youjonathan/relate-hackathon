"""The team's rights and a person's answer to an ask (docs/rights.md): the two statements a person signs,
their checks, what each writes, and the reads the hooks use.

Like the event's statements (`event.py`), each is one exact text signed with a passkey or GitHub key,
carried by the record action `person_statement`. `build_rights` and `build_ask_answer` make the canonical
text, `parse` reads one back (`demo.parse_statement` chooses by `what`), `check_facts` checks it against
what a copy's graph holds, and `statements_for_rights` / `statements_for_ask_answer` are the writes.

`python -m gatekeeper.rights DIR [--agent ID] [--json] [--show-query]` reads the copy's graph through
Relate's read-only server: it takes no copy lock, so it works while `up` runs. The part the statements
need loads nothing of Relate; the read imports what it needs when it runs.
"""

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from . import passkeys
from .changes import _new_id
from .demo import DemoError, _id, _text
from .kinds import Kinds
from .schema import KIND_NAME_MAX, MAX_TEXT, is_value
from .slips import HELPER_NAME

WHAT_RIGHTS = "rights"
WHAT_ASK_ANSWER = "ask answer"
WHO_VALUES = ("person", "draft", "ai")
ANSWER_VALUES = ("once", "always", "no")
TEST_VALUES = ("", "remote-public", "other-repo", "outside-folder")
CLASS_KEYS = ("publish", "send", "spend", "delete")
WORDS_MAX = 200
MAX_PATTERNS = 30
REGEX_MAX = 300
STARTER_PATH = Path(__file__).resolve().parents[2] / "kinds" / "rights-starter.json"

RIGHTS_KINDS = ("Rights", "RightsLine", "RightsClass", "Person")
RIGHTS_LINKS = (("SUPERSEDES", "Rights", "Rights"), ("RECORDED_BY", "Rights", "Person"),
                ("LISTED_IN", "RightsLine", "Rights"), ("LISTED_IN", "RightsClass", "Rights"))
RIGHTS_FIELDS = {"Rights": ("at", "line_order", "class_order"),
                 "RightsLine": ("key", "who", "words", "kinds"),
                 "RightsClass": ("key", "who", "line", "bash", "tools")}
RIGHTS_SIGNED = ("Rights", "RightsLine", "RightsClass")
ANSWER_KINDS = ("AskAnswer", "Ask", "Person")
ANSWER_LINKS = (("SUPERSEDES", "AskAnswer", "AskAnswer"), ("RECORDED_BY", "AskAnswer", "Person"),
                ("ANSWERS", "AskAnswer", "Ask"))
ANSWER_FIELDS = {"AskAnswer": ("at", "answer", "words"), "Ask": ("action", "match", "what", "at")}
ANSWER_SIGNED = ("AskAnswer",)

_RIGHTS_KEYS = {"what", "person", "copy", "rights", "replaces", "lines", "classes", "bash", "tools"}
_ANSWER_KEYS = {"what", "person", "copy", "askanswer", "ask", "answer", "words", "replaces"}
_NAME = re.compile(r"[a-z0-9-]{1,40}")
_KIND = re.compile(r"[A-Za-z][A-Za-z0-9]*")


# ---- the starter copy -------------------------------------------------------------------------

_starter_cache: dict | None = None


def starter() -> dict:
    """The starter copy (`kinds/rights-starter.json`, read from the checkout the program runs from)."""
    global _starter_cache
    if _starter_cache is None:
        _starter_cache = json.loads(STARTER_PATH.read_text(encoding="utf-8"))
    return json.loads(json.dumps(_starter_cache))  # a copy: callers may change theirs


def line_keys() -> list[str]:
    return [ln["key"] for ln in starter()["lines"]]


# ---- the statements ---------------------------------------------------------------------------

@dataclass(frozen=True)
class LineEntry:
    key: str
    who: str
    kinds: tuple[str, ...]
    words: str


@dataclass(frozen=True)
class ClassEntry:
    key: str
    who: str
    line: str  # the key of the line that makes it a person's, or ""


@dataclass(frozen=True)
class BashEntry:
    cls: str
    name: str
    test: str
    regex: str


@dataclass(frozen=True)
class ToolEntry:
    cls: str
    name: str
    regex: str


@dataclass(frozen=True)
class RightsStatement:
    person: str
    copy: str
    rights: str  # the new Rights' id
    replaces: str  # the Rights this one replaces, or ""
    lines: tuple[LineEntry, ...]
    classes: tuple[ClassEntry, ...]
    bash: tuple[BashEntry, ...]
    tools: tuple[ToolEntry, ...]

    what = WHAT_RIGHTS

    @property
    def item_id(self) -> str:
        return self.rights

    @property
    def touches(self) -> str | None:
        return self.replaces or self.rights


@dataclass(frozen=True)
class AskAnswerStatement:
    person: str
    copy: str
    askanswer: str  # the new AskAnswer's id
    ask: str
    answer: str  # once, always or no
    words: str
    replaces: str  # the AskAnswer this one replaces, or ""

    what = WHAT_ASK_ANSWER

    @property
    def item_id(self) -> str:
        return self.askanswer

    @property
    def touches(self) -> str | None:
        return self.replaces or self.ask


Statement = RightsStatement | AskAnswerStatement


def is_statement(st) -> bool:
    return isinstance(st, (RightsStatement, AskAnswerStatement))


def _compact(value) -> str:
    return json.dumps(value, separators=(",", ":"))


def line_order_text(st: RightsStatement) -> str:
    return _compact([line_id(st.rights, e.key) for e in st.lines])


def class_order_text(st: RightsStatement) -> str:
    return _compact([class_id(st.rights, e.key) for e in st.classes])


def line_id(rights: str, key: str) -> str:
    """The id of one RightsLine: the same on every copy, from the Rights' id and the line's key."""
    return f"rightsline-{hashlib.sha256(f'{rights}|{key}'.encode('utf-8')).hexdigest()[:32]}"


def class_id(rights: str, key: str) -> str:
    return f"rightsclass-{hashlib.sha256(f'{rights}|{key}'.encode('utf-8')).hexdigest()[:32]}"


def kinds_text(e: LineEntry) -> str:
    return _compact(list(e.kinds))


def bash_text(st: RightsStatement, cls: str) -> str:
    return _compact([[p.name, p.test, p.regex] for p in st.bash if p.cls == cls])


def tools_text(st: RightsStatement, cls: str) -> str:
    return _compact([[p.name, p.regex] for p in st.tools if p.cls == cls])


def _dict(st: Statement) -> dict:
    if isinstance(st, AskAnswerStatement):
        return {"what": WHAT_ASK_ANSWER, "person": st.person, "copy": st.copy,
                "askanswer": st.askanswer, "ask": st.ask, "answer": st.answer, "words": st.words,
                "replaces": st.replaces}
    return {"what": WHAT_RIGHTS, "person": st.person, "copy": st.copy, "rights": st.rights,
            "replaces": st.replaces,
            "lines": [f"{e.key}|{e.who}|{','.join(e.kinds)}|{e.words}" for e in st.lines],
            "classes": [f"{e.key}|{e.who}|{e.line}" for e in st.classes],
            "bash": [f"{p.cls}|{p.name}|{p.test}|{p.regex}" for p in st.bash],
            "tools": [f"{p.cls}|{p.name}|{p.regex}" for p in st.tools]}


def to_text(st: Statement) -> str:
    """The canonical text of a parsed statement."""
    return passkeys.canonical_statement(_dict(st)).decode("utf-8")


def _built(st: Statement) -> str:
    text = to_text(st)
    parse(text)  # never build a text that no copy would read
    return text


def parts_of(base: Mapping) -> tuple[list, list, list, list]:
    """`(lines, classes, bash, tools)` in the form `build_rights` takes, from the starter copy's own
    shape (a list of lines and of classes) or from the in-force read's (a table of each)."""
    lines, classes = base["lines"], base["classes"]
    if isinstance(lines, dict):
        lines = [{"key": k, **v} for k, v in lines.items()]
    if isinstance(classes, dict):
        classes = [{"key": k, **v} for k, v in classes.items()]
    out_lines = [(ln["key"], ln["who"], list(ln["kinds"]), ln["words"]) for ln in lines]
    out_classes = [(c["key"], c["who"], c["line"]) for c in classes]
    bash, tools = [], []
    for c in classes:
        for p in c["bash"]:
            p = p if isinstance(p, (list, tuple)) else (p["name"], p["test"], p["regex"])
            bash.append((c["key"], p[0], p[1], p[2]))
        for p in c["tools"]:
            p = p if isinstance(p, (list, tuple)) else (p["name"], p["regex"])
            tools.append((c["key"], p[0], p[1]))
    return out_lines, out_classes, bash, tools


def build_rights(person: str, copy: str, rights: str, lines, classes, bash, tools,
                 replaces: str = "") -> str:
    """The canonical text of the team's rights. `lines` is a list of `(key, who, kinds, words)` in the
    starter's order, `classes` of `(key, who, line)`, `bash` of `(class key, name, test, regex)` and `tools`
    of `(class key, name, regex)`. Raises `DemoError` if the arguments are not a well-formed statement."""
    try:
        st = RightsStatement(
            person, copy, rights, replaces,
            tuple(LineEntry(k, w, tuple(kinds), words) for k, w, kinds, words in lines),
            tuple(ClassEntry(*c) for c in classes), tuple(BashEntry(*p) for p in bash),
            tuple(ToolEntry(*p) for p in tools))
    except (TypeError, ValueError):
        raise DemoError("a line, class or pattern has the wrong number of parts") from None
    return _built(st)


def build_from(person: str, copy: str, rights: str, base: Mapping | None = None, replaces: str = "",
               who: Mapping[str, str] | None = None) -> str:
    """A rights statement built from `base` (the starter copy, or the in-force read; the starter when
    None) with the person's changes: `who` maps a line or class key to its new `who`."""
    lines, classes, bash, tools = parts_of(base if base is not None else starter())
    who = dict(who or {})
    lines = [(k, who.get(k, w), kinds, words) for k, w, kinds, words in lines]
    classes = [(k, who.get(k, w), ln) for k, w, ln in classes]
    return build_rights(person, copy, rights, lines, classes, bash, tools, replaces)


def build_ask_answer(person: str, copy: str, askanswer: str, ask: str, answer: str, words: str = "",
                     replaces: str = "") -> str:
    """The canonical text of a person's answer to one ask."""
    return _built(AskAnswerStatement(person, copy, askanswer, ask, answer, words, replaces))


# ---- parse ------------------------------------------------------------------------------------

def _oneline(value, what: str, limit: int, blank_ok: bool = False) -> str:
    from .event import _oneline as one
    return one(value, what, limit, blank_ok)


def _list(d: dict, key: str, low: int, high: int) -> list:
    raw = d[key]
    if not isinstance(raw, list) or not low <= len(raw) <= high or not all(isinstance(e, str) for e in raw):
        raise DemoError(f"{key} is a list of {low} to {high} entries, each text")
    return raw


def parse(text) -> Statement:
    """Read a rights or ask answer statement's text; anything else raises `DemoError`."""
    if not isinstance(text, str):
        raise DemoError("a statement is text")
    try:
        data = text.encode("utf-8")
    except UnicodeEncodeError:
        raise DemoError("the statement is not valid Unicode text") from None
    if not passkeys.is_canonical(data):
        raise DemoError("the statement is not in canonical form")
    d = json.loads(text)
    if not isinstance(d, dict):
        raise DemoError("a statement is an object")
    what = d.get("what")
    if what == WHAT_RIGHTS:
        return _parse_rights(d)
    if what == WHAT_ASK_ANSWER:
        return _parse_answer(d)
    raise DemoError("the statement is not the team's rights or an answer to an ask")


def parse_rights(text) -> RightsStatement:
    st = parse(text)
    if not isinstance(st, RightsStatement):
        raise DemoError("the statement is not the team's rights")
    return st


def parse_ask_answer(text) -> AskAnswerStatement:
    st = parse(text)
    if not isinstance(st, AskAnswerStatement):
        raise DemoError("the statement is not an answer to an ask")
    return st


def _who(d: dict) -> tuple[str, str]:
    person, copy = _text(d["person"], "person"), _text(d["copy"], "copy")
    if not HELPER_NAME.fullmatch(person):
        raise DemoError("the person's name is not a valid name")
    if not HELPER_NAME.fullmatch(copy):
        raise DemoError("the copy's name is not a valid name")
    return person, copy


def _check_regex(regex: str, what: str) -> None:
    _text(regex, what)
    if not 1 <= len(regex) <= REGEX_MAX:
        raise DemoError(f"{what} is 1 to {REGEX_MAX} characters")
    try:
        compiled = re.compile(regex)
        empty = compiled.match("")
    except (re.error, RecursionError, OverflowError) as e:
        raise DemoError(f"{what} is not a valid pattern ({e})") from None
    if empty is not None:
        raise DemoError(f"{what} matches the empty text, so it would match every command")


def _parse_rights(d: dict) -> RightsStatement:
    if d.keys() != _RIGHTS_KEYS:
        raise DemoError(f"a {WHAT_RIGHTS} statement needs exactly: " + ", ".join(sorted(_RIGHTS_KEYS)))
    person, copy = _who(d)
    rights = _id(d["rights"], "rights id")
    replaces = _text(d["replaces"], "replaces")
    if replaces:
        _id(replaces, "replaced rights id")
    if replaces == rights:
        raise DemoError("the statement uses one id for two things")
    keys = line_keys()
    raw = _list(d, "lines", len(keys), len(keys))
    lines = []
    for want, entry in zip(keys, raw):
        parts = entry.split("|", 3)
        if len(parts) != 4:
            raise DemoError("each line is <key>|<who>|<kinds joined by commas>|<words>")
        key, who, kinds_part, words = parts
        if key != want:
            raise DemoError(f"the lines are the starter's {len(keys)}, in its order: expected {want}, "
                            f"found {key!r}")
        if who not in WHO_VALUES:
            raise DemoError(f"line {key}: who is person, draft or ai")
        kinds = tuple(kinds_part.split(",")) if kinds_part else ()
        for k in kinds:
            if not _KIND.fullmatch(k) or len(k) > KIND_NAME_MAX:
                raise DemoError(f"line {key} names {k!r}, which is not a kind name")
        if len(set(kinds)) != len(kinds):
            raise DemoError(f"line {key} names a kind twice")
        words = _oneline(words, f"the words of line {key}", WORDS_MAX)
        lines.append(LineEntry(key, who, kinds, words))
    raw = _list(d, "classes", len(CLASS_KEYS), len(CLASS_KEYS))
    classes = []
    for want, entry in zip(CLASS_KEYS, raw):
        parts = entry.split("|")
        if len(parts) != 3:
            raise DemoError("each class is <key>|<who>|<line key or empty>")
        key, who, line = parts
        if key != want:
            raise DemoError(f"the classes are publish, send, spend and delete, in that order: "
                            f"expected {want}, found {key!r}")
        if who not in WHO_VALUES:
            raise DemoError(f"class {key}: who is person, draft or ai")
        if line and line not in keys:
            raise DemoError(f"class {key} names line {line!r}, which is not one of the lines")
        classes.append(ClassEntry(key, who, line))
    bash = []
    for entry in _list(d, "bash", 0, MAX_PATTERNS):
        parts = entry.split("|", 3)
        if len(parts) != 4:
            raise DemoError("each bash pattern is <class key>|<name>|<test>|<regex>")
        cls, name, test, regex = parts
        if test not in TEST_VALUES:
            raise DemoError("a pattern's test is empty, remote-public, other-repo or outside-folder")
        bash.append(BashEntry(cls, name, test, regex))
    tools = []
    for entry in _list(d, "tools", 0, MAX_PATTERNS):
        parts = entry.split("|", 2)
        if len(parts) != 3:
            raise DemoError("each tool pattern is <class key>|<name>|<regex>")
        tools.append(ToolEntry(*parts))
    seen: set[tuple[str, str]] = set()
    for p in (*bash, *tools):
        if p.cls not in CLASS_KEYS:
            raise DemoError(f"a pattern names class {p.cls!r}, which is not publish, send, spend or delete")
        if not _NAME.fullmatch(p.name):
            raise DemoError(f"the pattern name {p.name!r} is 1 to 40 characters of a-z, 0-9 and -")
        if (p.cls, p.name) in seen:
            raise DemoError(f"the pattern name {p.name} is used twice in class {p.cls}")
        seen.add((p.cls, p.name))
        _check_regex(p.regex, f"the regex of {p.cls} pattern {p.name}")
    st = RightsStatement(person, copy, rights, replaces, tuple(lines), tuple(classes), tuple(bash),
                         tuple(tools))
    for c in CLASS_KEYS:
        if not is_value(bash_text(st, c)) or not is_value(tools_text(st, c)):
            raise DemoError(f"the patterns of class {c} are too long to keep (at most {MAX_TEXT} "
                            "characters as saved)")
    for e in st.lines:
        if not is_value(kinds_text(e)):
            raise DemoError(f"the kinds of line {e.key} are too long to keep")
    return st


def _parse_answer(d: dict) -> AskAnswerStatement:
    if d.keys() != _ANSWER_KEYS:
        raise DemoError(f"an {WHAT_ASK_ANSWER} statement needs exactly: " + ", ".join(sorted(_ANSWER_KEYS)))
    person, copy = _who(d)
    askanswer, ask = _id(d["askanswer"], "ask answer id"), _id(d["ask"], "ask id")
    answer = _text(d["answer"], "answer")
    if answer not in ANSWER_VALUES:
        raise DemoError("the answer is once, always or no")
    words = _oneline(d["words"], "the person's words", WORDS_MAX, blank_ok=True)
    replaces = _text(d["replaces"], "replaces")
    if replaces:
        _id(replaces, "replaced ask answer id")
    named = [askanswer, ask, *([replaces] if replaces else [])]
    if len(set(named)) != len(named):
        raise DemoError("the statement uses one id for two things")
    return AskAnswerStatement(person, copy, askanswer, ask, answer, words, replaces)


# ---- the copy's kinds -------------------------------------------------------------------------

def require_kinds(kinds: Kinds, st: Statement) -> None:
    """A rights or ask answer statement is valid only on a copy whose kinds have what it writes, list
    each as signed, and allow its links; one plain line otherwise, before anyone is asked for a passkey."""
    if isinstance(st, RightsStatement):
        what, needed, links, fields, signed = ("the team's rights", RIGHTS_KINDS, RIGHTS_LINKS,
                                               RIGHTS_FIELDS, RIGHTS_SIGNED)
        if "Rights" not in kinds.fields:
            raise DemoError("this copy's kinds have no Rights, so it cannot take the team's rights; "
                            "take the newer kinds file")
    else:
        what, needed, links, fields, signed = ("an answer to an ask", ANSWER_KINDS, ANSWER_LINKS,
                                               ANSWER_FIELDS, ANSWER_SIGNED)
        for k in ("AskAnswer", "Ask"):
            if k not in kinds.fields:
                raise DemoError("this copy's kinds have no AskAnswer, so it cannot take an answer to an "
                                "ask; take the newer kinds file")
    if not kinds.signed_kinds:
        raise DemoError(f"this copy's kinds file has no [signed] table, so it cannot take {what}")
    for k in needed:
        if k not in kinds.fields:
            raise DemoError(f"this copy's kinds have no {k}, so it cannot take {what}; take the newer "
                            "kinds file")
        for field in fields.get(k, ()):
            if field not in kinds.fields[k]:
                raise DemoError(f"this copy's kinds have no {field} on a {k}, so it cannot take "
                                f"{what}; take the newer kinds file")
    for k in signed:
        if k not in kinds.signed_kinds:
            raise DemoError(f"this copy's kinds do not list {k} as signed, so it cannot take {what}")
    for link, a, b in links:
        if (a, b) not in kinds.links.get(link, frozenset()):
            raise DemoError(f"this copy's kinds allow no {link} from {a} to {b}, so it cannot take "
                            f"{what}; take the newer kinds file")
        if (a in signed or b in signed) and (link, a, b) not in kinds.signed_links:
            raise DemoError(f"this copy's kinds do not list {link} from {a} to {b} as signed, so it "
                            f"cannot take {what}")


# ---- facts and checks -------------------------------------------------------------------------

@dataclass(frozen=True)
class RightsFacts:
    """What a copy says about the items a rights or ask answer statement names."""
    kind_of: Mapping[str, str | None]  # every id the statement names -> its kind, None if free
    known_kinds: frozenset[str] = frozenset()  # every kind in the copy's kinds
    signed_kinds: frozenset[str] = frozenset()  # the kinds under [signed]
    replaced_ask: str | None = None  # the Ask the replaced AskAnswer ANSWERS


def ids_named(st: Statement) -> list[str]:
    if isinstance(st, AskAnswerStatement):
        out = [st.askanswer, st.ask]
    else:
        out = [st.rights]
    if st.replaces:
        out.append(st.replaces)
    return list(dict.fromkeys(out))


def facts(store, st: Statement) -> RightsFacts:
    """Read the graph for `check_facts`; `store` is a `Store`."""
    conn = store.connection
    ids = ids_named(st)
    kind_of: dict[str, str | None] = {i: None for i in ids}
    for r in conn.execute("MATCH (n) WHERE n.id IN $ids RETURN n.id AS id, labels(n) AS labels",
                          {"ids": ids}).fetchall():
        kind_of[r["id"]] = r["labels"][0]
    replaced = None
    if isinstance(st, AskAnswerStatement) and st.replaces:
        rows = conn.execute("MATCH (:AskAnswer {id: $a})-[:ANSWERS]->(k:Ask) RETURN k.id AS id",
                            {"a": st.replaces}).fetchall()
        replaced = rows[0]["id"] if len(rows) == 1 else None
    return RightsFacts(kind_of, frozenset(store.kinds.fields), frozenset(store.kinds.signed_kinds),
                       replaced)


def check_facts(st: Statement, facts: RightsFacts, copy_name: str) -> None:
    """Check a statement against this copy's graph and kinds; `DemoError` says the first problem."""
    kind_of = facts.kind_of
    if st.copy != copy_name:
        raise DemoError(f"the statement is for copy {st.copy}, not {copy_name}")
    if isinstance(st, AskAnswerStatement):
        _new_id("AskAnswer", st.askanswer, copy_name, "the new ask answer's id")
        if kind_of.get(st.askanswer) is not None:
            raise DemoError(f"id {st.askanswer} is already taken")
        if kind_of.get(st.ask) != "Ask":
            raise DemoError(f"there is no ask {st.ask} here")
        if st.replaces:
            if kind_of.get(st.replaces) != "AskAnswer":
                raise DemoError(f"there is no ask answer {st.replaces} here to replace")
            if facts.replaced_ask != st.ask:
                raise DemoError(f"ask answer {st.replaces} is not an answer to ask {st.ask}")
        return
    _new_id("Rights", st.rights, copy_name, "the new rights' id")
    if kind_of.get(st.rights) is not None:
        raise DemoError(f"id {st.rights} is already taken")
    if st.replaces and kind_of.get(st.replaces) != "Rights":
        raise DemoError(f"there is no rights {st.replaces} here to replace")
    for e in st.lines:
        for k in e.kinds:
            if k not in facts.known_kinds:
                raise DemoError(f"the line {e.key} names {k}, which is not a kind of this copy")
            if is_fixed((k,), facts.signed_kinds) and e.who != "person":
                raise DemoError(f"the line {e.key} covers {k}, which only a person may write, so it "
                                f"cannot be set to {e.who}")


def is_fixed(kinds, signed_kinds) -> bool:
    """The floor (`check_facts` and the Rights screen share it): a line that names a kind under `[signed]` in
    the copy's kinds can only be `person`."""
    return any(k in signed_kinds for k in kinds)


def starter_problem(st: Statement) -> str | None:
    """Plain words if a rights statement drops a kind the starter copy gives a line, else None. Checked
    only where the statement is signed (not on arrival or replay: a newer starter would change what an
    older record means)."""
    if not isinstance(st, RightsStatement):
        return None
    by_key = {e.key: e for e in st.lines}
    for ln in starter()["lines"]:
        for k in ln["kinds"]:
            if k not in by_key[ln["key"]].kinds:
                return f"the line {ln['key']} must name {k}, as the starter does"
    return None


RIGHTS_NOT_IN_FORCE = "the team's rights changed since this was drafted, so this does not replace the rights in force. Draft it again"   # stand-in words (picks page)


def stale_problem(st: Statement, conn) -> str | None:
    """Plain words if a rights statement does not replace the Rights in force on this copy (`""` only
    when none is signed), else None. Checked only where the statement is signed, with the starter check
    (not on arrival or replay: two copies signing while apart is a fork `pick_current` settles)."""
    if not isinstance(st, RightsStatement):
        return None
    now = in_force(conn)
    current = now["id"] if now["source"] == "signed" else ""
    return None if st.replaces == current else RIGHTS_NOT_IN_FORCE


# ---- what each statement writes ---------------------------------------------------------------

def statements_for_rights(st: RightsStatement, person_id: str, at: str, kinds: Kinds):
    """The Rights, its 14 RightsLines and 4 RightsClasses (each LISTED_IN the Rights), SUPERSEDES the
    replaced Rights, the Person and RECORDED_BY."""
    from .cypher import _writer
    out: list[tuple[str, dict, int]] = []
    kind, item, link = _writer(kinds, ("Rights", "RightsLine", "RightsClass", "Person"), st.person, out)
    item("Rights", st.rights, {"at": at, "line_order": line_order_text(st),
                               "class_order": class_order_text(st)})
    if st.replaces:
        link("SUPERSEDES", "Rights", st.rights, "Rights", st.replaces)
    for e in st.lines:
        lid = line_id(st.rights, e.key)
        item("RightsLine", lid, {"key": e.key, "who": e.who, "words": e.words, "kinds": kinds_text(e)})
        link("LISTED_IN", "RightsLine", lid, "Rights", st.rights)
    for e in st.classes:
        cid = class_id(st.rights, e.key)
        item("RightsClass", cid, {"key": e.key, "who": e.who, "line": e.line,
                                  "bash": bash_text(st, e.key), "tools": tools_text(st, e.key)})
        link("LISTED_IN", "RightsClass", cid, "Rights", st.rights)
    out.append((f"MERGE (p:{kind['Person']} {{id: $id}}) SET p.name = $name",
                {"id": person_id, "name": st.person}, 0))
    link("RECORDED_BY", "Rights", st.rights, "Person", person_id)
    return out


def statements_for_ask_answer(st: AskAnswerStatement, person_id: str, at: str, kinds: Kinds):
    """The AskAnswer, ANSWERS the Ask, SUPERSEDES the replaced answer, the Person and RECORDED_BY."""
    from .cypher import _writer
    out: list[tuple[str, dict, int]] = []
    kind, item, link = _writer(kinds, ("AskAnswer", "Ask", "Person"), st.person, out)
    item("AskAnswer", st.askanswer, {"at": at, "answer": st.answer, "words": st.words})
    link("ANSWERS", "AskAnswer", st.askanswer, "Ask", st.ask)
    if st.replaces:
        link("SUPERSEDES", "AskAnswer", st.askanswer, "AskAnswer", st.replaces)
    out.append((f"MERGE (p:{kind['Person']} {{id: $id}}) SET p.name = $name",
                {"id": person_id, "name": st.person}, 0))
    link("RECORDED_BY", "AskAnswer", st.askanswer, "Person", person_id)
    return out


def apply(store, st: Statement, at: str, origin: str):
    """Check a rights or ask answer statement against the graph, then write all of it in one
    transaction (as `Store.apply_person_statement` does for the others). The signature is checked by
    the caller."""
    from .actions import InvalidAction, named_item_id
    from .changes import ChangeError
    from .store import ApplyResult
    try:
        check_facts(st, facts(store, st), origin)
        person_id = named_item_id("Person", {"name": st.person}, store.kinds)
        if store._kind(person_id) not in (None, "Person"):
            raise ChangeError(f"id {person_id} is already taken by something else")
        if isinstance(st, RightsStatement):
            steps = statements_for_rights(st, person_id, at, store.kinds)
        else:
            steps = statements_for_ask_answer(st, person_id, at, store.kinds)
    except InvalidAction as e:
        return ApplyResult("invalid", str(e))
    if (failed := store._write_batch(steps, "the statement")) is not None:
        return failed
    if isinstance(st, RightsStatement):
        return ApplyResult("applied", f"{st.person} signed the team's rights {st.rights}")
    return ApplyResult("applied", f"{st.person} answered ask {st.ask}: {st.answer}")


def describe(st: Statement) -> str:
    if isinstance(st, AskAnswerStatement):
        return f"{st.person} answers ask {st.ask} ({st.answer})"
    return f"{st.person} signs the team's rights"


# ---- the reads --------------------------------------------------------------------------------

CURRENT_RIGHTS = (
    "MATCH (r:Rights) WHERE NOT EXISTS { MATCH (:Rights)-[:SUPERSEDES]->(r) } "
    "RETURN r.id AS id, r.at AS at, r.line_order AS line_order, r.class_order AS class_order")
RIGHTS_LINES = (
    "MATCH (l:RightsLine)-[:LISTED_IN]->(:Rights {id: $r}) "
    "RETURN l.id AS id, l.key AS key, l.who AS who, l.words AS words, l.kinds AS kinds")
RIGHTS_CLASSES = (
    "MATCH (c:RightsClass)-[:LISTED_IN]->(:Rights {id: $r}) "
    "RETURN c.id AS id, c.key AS key, c.who AS who, c.line AS line, c.bash AS bash, c.tools AS tools")
CURRENT_ANSWERS = (
    "MATCH (x:AskAnswer)-[:ANSWERS]->(k:Ask) WHERE NOT EXISTS { MATCH (:AskAnswer)-[:SUPERSEDES]->(x) } "
    "OPTIONAL MATCH (a:Agent)-[:ASKED]->(k) "
    "RETURN k.id AS ask, k.action AS action, k.match AS match, a.id AS agent, x.id AS id, "
    "x.answer AS answer, x.words AS words, x.at AS at")

QUERIES = {
    "the Rights that no Rights replaces": CURRENT_RIGHTS,
    "the lines of one Rights": RIGHTS_LINES,
    "the classes of one Rights": RIGHTS_CLASSES,
    "every answer that no later answer replaces, with the Agent that asked": CURRENT_ANSWERS,
}


def starter_in_force() -> dict:
    """The starter copy in the shape `in_force` returns, marked `"source": "starter"`."""
    s = starter()
    return {"source": "starter", "id": "", "at": "",
            "lines": {ln["key"]: {"who": ln["who"], "words": ln["words"], "kinds": list(ln["kinds"])}
                      for ln in s["lines"]},
            "classes": {c["key"]: {"who": c["who"], "line": c["line"],
                                   "bash": [[p["name"], p["test"], p["regex"]] for p in c["bash"]],
                                   "tools": [[p["name"], p["regex"]] for p in c["tools"]]}
                        for c in s["classes"]}}


def _rows(conn, query: str, params: dict | None = None) -> list[dict]:
    from . import sorting
    return sorting.run(conn, query, params)


def _ordered(rows: list[dict], order_text: str) -> list[dict]:
    try:
        order = json.loads(order_text)
    except (TypeError, ValueError):
        order = []
    rank = {i: n for n, i in enumerate(order)}
    return sorted(rows, key=lambda r: (rank.get(r["id"], len(rank)), r["id"]))


def in_force(conn) -> dict:
    """The rights in force (docs/rights.md): the newest signed Rights that no Rights supersedes (the
    newest `at` when several are left, a tie going to the larger id), its lines and classes in the order
    shown; else the starter copy. A copy whose kinds have no Rights has the starter copy."""
    from .demo import pick_current
    try:
        rows = _rows(conn, CURRENT_RIGHTS)
    except Exception:
        rows = []  # the kinds have no Rights
    current = pick_current(rows)
    if current is None:
        return starter_in_force()
    head = next(r for r in rows if r["id"] == current)
    lines = _ordered(_rows(conn, RIGHTS_LINES, {"r": current}), head["line_order"])
    classes = _ordered(_rows(conn, RIGHTS_CLASSES, {"r": current}), head["class_order"])
    return {"source": "signed", "id": current, "at": head["at"] or "",
            "lines": {r["key"]: {"who": r["who"], "words": r["words"], "kinds": json.loads(r["kinds"])}
                      for r in lines},
            "classes": {r["key"]: {"who": r["who"], "line": r["line"], "bash": json.loads(r["bash"]),
                                   "tools": json.loads(r["tools"])} for r in classes}}


def page_read(conn, signed_kinds) -> dict:
    """What `GET /api/rights` gives: the rights in force (`in_force`), its 14 lines in the starter's order
    (each with `fixed`, the floor's own rule) and 4 classes, and `signed_by` (the person who signed the
    record in force; "" for the starter or when it cannot be read)."""
    rights = in_force(conn)
    order = line_keys()
    lines = [{"key": k, "who": rights["lines"][k]["who"], "words": rights["lines"][k]["words"],
              "kinds": rights["lines"][k]["kinds"], "fixed": is_fixed(rights["lines"][k]["kinds"], signed_kinds)}
             for k in order if k in rights["lines"]]
    classes = [{"key": k, "who": c["who"], "line": c["line"]} for k, c in rights["classes"].items()]
    by = ""
    if rights["source"] == "signed":
        try:
            rows = _rows(conn, "MATCH (:Rights {id: $r})-[:RECORDED_BY]->(p:Person) RETURN p.name AS name", {"r": rights["id"]})
            by = rows[0]["name"] if rows else ""
        except Exception:
            by = ""
    return {"source": rights["source"], "id": rights["id"], "at": rights["at"], "signed_by": by or "",
            "lines": lines, "classes": classes}


def answers_for(conn, agent_id: str) -> list[dict]:
    """The answers this Agent needs, as `{"ask", "id", "action", "match", "answer", "words", "at", "team"}` sorted by
    ask id: the latest answer to each of this Agent's own asks (the newest `at` when two copies each answered,
    a tie going to the larger id), plus every current `always` answer in the copy, whoever asked. `action` and
    `match` are copied from the Ask. `team` is true for an `always` (it covers that class and pattern for the
    whole team) and false for `once` and `no`, which stay with the asking Agent. An unknown Agent gets only the
    team's `always` answers; a copy whose kinds have no Ask gives `[]`."""
    try:
        rows = _rows(conn, CURRENT_ANSWERS)
    except Exception:
        return []
    best: dict[str, dict] = {}
    for r in rows:
        key = (r["at"] or "", r["id"])
        if r["ask"] not in best or key > (best[r["ask"]]["at"] or "", best[r["ask"]]["id"]):
            best[r["ask"]] = r
    kept = [k for k in sorted(best) if best[k]["answer"] == "always" or best[k]["agent"] == agent_id]
    return [{"ask": k, "id": best[k]["id"], "action": best[k]["action"] or "", "match": best[k]["match"] or "",
             "answer": best[k]["answer"], "words": best[k]["words"] or "", "at": best[k]["at"] or "",
             "team": best[k]["answer"] == "always"} for k in kept]


def op_answer(conn, agent_id: str) -> dict:
    """What the `rights` operation of `up` returns: the rights in force (its `id` is null for the
    starter copy) and this Agent's answers."""
    rights = in_force(conn)
    if rights["source"] == "starter":
        rights["id"] = None
    return {"ok": True, "rights": rights, "answers": answers_for(conn, agent_id)}


# ---- the command ------------------------------------------------------------------------------

class RightsError(Exception):
    """A plain reason the command cannot go on."""


class PlainParser(argparse.ArgumentParser):
    def error(self, message):
        raise RightsError(message)


def show(copy_dir, agent: str | None) -> dict:
    from .copy import Copy, CopyError
    from .pagedata import PageDataError, ReadOnlyConnection
    try:
        copy = Copy.open(copy_dir)
        conn = ReadOnlyConnection(copy.graph_dir)
    except (CopyError, PageDataError) as e:
        raise RightsError(str(e)) from None
    try:
        out = {"copy": copy.name, "rights": in_force(conn)}
        if agent is not None:
            out["agent"] = agent
            out["answers"] = answers_for(conn, agent)
        return out
    except PageDataError as e:
        raise RightsError(str(e)) from None
    finally:
        conn.close()


def main(argv=None) -> int:
    p = PlainParser(prog="python -m gatekeeper.rights",
                    description="Print the team's rights in force, and an Agent's answers (read-only).")
    p.add_argument("dir", help="the copy folder")
    p.add_argument("--agent", metavar="ID", help="also the latest answer to each of this Agent's asks")
    p.add_argument("--json", action="store_true", help="the same as JSON")
    p.add_argument("--show-query", action="store_true", help="also print the Cypher")
    try:
        args = p.parse_args(argv)
        data = show(args.dir, args.agent)
    except RightsError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({**data, "queries": QUERIES} if args.show_query else data, indent=2))
        return 0
    r = data["rights"]
    print(f"Rights in force in {data['copy']}: " + (f"signed ({r['id']}, {r['at']})" if r["source"] == "signed"
                                                     else "the starter copy (none signed)"))
    for key, ln in r["lines"].items():
        print(f"  line {key}: {ln['who']}" + (f" (kinds {', '.join(ln['kinds'])})" if ln["kinds"] else ""))
    for key, c in r["classes"].items():
        print(f"  class {key}: {c['who']} ({len(c['bash'])} shell patterns, {len(c['tools'])} tool patterns)")
    if "answers" in data:
        print(f"Answers to {data['agent']}'s asks: {len(data['answers'])}")
        for a in data["answers"]:
            print(f"  {a['ask']}: {a['answer']}" + (f" - {a['words']}" if a["words"] else "") + f" ({a['at']})")
    if args.show_query:
        print("Cypher of each graph read:")
        for what, text in QUERIES.items():
            print(f"-- {what}")
            print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
