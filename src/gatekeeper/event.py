"""The statements a person signs for the team's event: the event itself (its deadline, its
scoring lines with their points, its required submission items, each in the page's own words), and
the marks saying which part answers which scoring line and which demo step shows which required
item (`docs/event.md`), a person's own judgment on one scoring line (`docs/judgment.md`) and a
person's overturn of a helper's logged line (`docs/decided.md`, "Overturn") and a person's listing of
a helper whose program has no hooks (`docs/listed-helpers.md`).

Like the demo's statements (`demo.py`), each is one exact text signed with a passkey, carried by the
record action `person_statement`. `build_event` and `build_answers` make the canonical text,
`parse_event` and `parse_answers` read one back (`demo.parse_statement` chooses by `what`), and
`check_facts` checks it against what a copy's graph holds. Nothing here talks to Relate or checks a
signature. Whether a line's words are on the page is checked when the draft is made, against the
paste the laptop saved; the statement keeps the sha256 of that paste.
"""

import hashlib
import json
import re
import secrets
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Mapping

from . import eventtext, hooks, passkeys
from .changes import _new_id
from .demo import DemoError, _id, _text
from .kinds import Kinds
from .schema import MAX_TEXT, is_value
from .slips import HELPER_NAME

WHAT_EVENT = "event"
WHAT_ANSWERS = "answers"
WHAT_JUDGMENT = "judgment"
WHAT_OVERTURN = "overturn"
WHAT_LISTING = "list-helper"
WHAT_ENDING = "end-listing"
ENDING_ID_MARK = "ending-"  # the draft of an ending is `ending-<the listed Agent's id>`
LINE_KIND_VALUES = ("checkable", "judgment", "mixed")
ANSWER_VALUES = ("yes", "no", "unsure")
MAX_EVIDENCE = 20
WORDS_MAX = 2000
OVERTURN_WORDS_MAX = 300
LISTED_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")  # one word: a hook's own Agent name always holds a space
LISTED_PROGRAM = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
LISTED_PROGRAM_MAX = 30
LISTED_TITLE_MAX = 200
LISTED_ID_MARK = "listed"  # a listed Agent's id is agent-<copy>-listed<letters and digits>: a hook's is 16 hex digits
PROGRAM_LABELS = {"claude-code": "Claude Code", "codex": "Codex"}
OVERTURN_TARGETS = {"decided-": "Decided", "saidback-": "SaidBack"}  # an overturn's target id starts with its kind
MAX_SOURCES = 5
MAX_MARKS = 100
ADDRESS_MAX = 500
DEADLINE_WORDS_MAX = 200

NEEDED_KINDS = ("Event", "ScoringLine", "RequiredItem", "Answers", "Mark", "Idea", "Choice",
                "Person", "Demo", "DemoStep")
NEEDED_LINKS = (
    ("SUPERSEDES", "Event", "Event"), ("SUPERSEDES", "Answers", "Answers"),
    ("RECORDED_BY", "Event", "Person"), ("RECORDED_BY", "Answers", "Person"),
    ("LISTED_IN", "ScoringLine", "Event"), ("LISTED_IN", "RequiredItem", "Event"),
    ("ANSWERS_IDEA", "Answers", "Idea"), ("ANSWERS_EVENT", "Answers", "Event"),
    ("MARK_IN", "Mark", "Answers"),
    ("MARK_THING", "Mark", "Choice"), ("MARK_THING", "Mark", "DemoStep"),
    ("MARK_TARGET", "Mark", "ScoringLine"), ("MARK_TARGET", "Mark", "RequiredItem"),
    ("STEP_OF", "DemoStep", "Demo"), ("OF", "Demo", "Idea"),
)
NEEDED_FIELDS = {
    "Event": ("at", "name", "deadline", "deadline_words", "sources", "line_order", "item_order"),
    "ScoringLine": ("name", "points", "words", "source"),
    "RequiredItem": ("words", "source"),
    "Answers": ("at",),
    "Mark": ("at",),
}
SIGNED_KINDS = ("Event", "ScoringLine", "RequiredItem", "Answers", "Mark")

# what an event that carries `line_kinds` needs besides the event's own (a field cannot be added to an
# existing kind by a kinds upgrade, so the tags are a kind of their own, linked to the Event)
LINE_KINDS_KINDS = ("LineKinds",)
LINE_KINDS_LINKS = (("TAGS", "LineKinds", "Event"),)
LINE_KINDS_FIELDS = {"LineKinds": ("at", "line_kinds")}
# what a judgment needs (a Card is only needed when it answers one)
JUDGMENT_KINDS = ("Judgment", "ScoringLine", "Event", "Person", "ResearchNote")
JUDGMENT_LINKS = (
    ("SUPERSEDES", "Judgment", "Judgment"), ("RECORDED_BY", "Judgment", "Person"),
    ("JUDGES", "Judgment", "ScoringLine"), ("WEIGHED", "Judgment", "ResearchNote"),
    ("LISTED_IN", "ScoringLine", "Event"))
JUDGMENT_FIELDS = {"Judgment": ("at", "answer", "words"), "Event": ("at",)}
CARD_KINDS = ("Card",)
CARD_LINKS = (("ANSWERS", "Judgment", "Card"), ("ASKS_ABOUT", "Card", "ScoringLine"))
CARD_FIELDS = {"Card": ("at", "question")}

# what an overturn needs (the target's kind is added by what its id says it is)
OVERTURN_KINDS = ("Overturn", "Person")
OVERTURN_FIELDS = {"Overturn": ("at", "words")}

_EVENT_KEYS = {"what", "person", "copy", "event", "replaces", "name", "deadline",
               "deadline_words", "sources", "lines", "items"}
_ANSWERS_KEYS = {"what", "person", "copy", "answers", "idea", "event", "replaces", "marks"}
_JUDGMENT_KEYS = {"what", "person", "copy", "judgment", "line", "answer", "words", "evidence",
                  "replaces"}
_OVERTURN_KEYS = {"what", "person", "copy", "overturn", "target", "words"}
_LISTING_KEYS = {"what", "person", "copy", "agent", "name", "program", "work", "title", "part"}
_ENDING_KEYS = {"what", "person", "copy", "agent"}
# what a listing needs: the Agent and its Work as a helper's claim writes them, the part, the person
LISTING_KINDS = ("Agent", "Work", "Choice", "Person")
LISTING_FIELDS = {"Agent": ("name", "tool"), "Work": ("title", "at")}
LISTING_LINKS = (("TOOK", "Agent", "Work"), ("SERVES", "Work", "Choice"), ("LISTED_BY", "Agent", "Person"))
# what an ending needs: the listed Agent, the Person and the new link
ENDING_KINDS = ("Agent", "Person")
ENDING_LINKS = (("LISTED_BY", "Agent", "Person"), ("ENDED_BY", "Agent", "Person"))
_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
_DATE = re.compile(r"\d{4}-\d\d-\d\d")
_KEY = re.compile(r"[a-z0-9]{1,20}")
_SHA = re.compile(r"[0-9a-f]{64}")
_POINTS = re.compile(r"[1-9]\d{0,3}")


@dataclass(frozen=True)
class SourceEntry:
    """A page the event was read from: a key the lines name it by, the date it was read, the
    sha256 of the pasted page and its address."""
    key: str
    date: str
    sha256: str
    address: str


@dataclass(frozen=True)
class LineEntry:
    """A scoring line: its id, the source it was read from, its points, its name and the whole
    sentence as on the page."""
    id: str
    source: str
    points: str
    name: str
    words: str


@dataclass(frozen=True)
class ItemEntry:
    """A required submission item: its id, its source and its words as on the page."""
    id: str
    source: str
    words: str


@dataclass(frozen=True)
class EventStatement:
    person: str
    copy: str
    event: str  # the new Event's id
    replaces: str  # the Event this one replaces, or ""
    name: str
    deadline: str  # a UTC time as text, or ""
    deadline_words: str  # the page's own words for it, or ""
    sources: tuple[SourceEntry, ...]
    lines: tuple[LineEntry, ...]  # in the order shown
    items: tuple[ItemEntry, ...]  # in the order shown
    line_kinds: tuple[tuple[str, str], ...] = ()  # (line id, tag), sorted by id; () = none given

    what = WHAT_EVENT

    @property
    def item_id(self) -> str:
        return self.event

    @property
    def touches(self) -> str | None:
        """The item a refused statement is pointed at: the Event it meant to replace."""
        return self.replaces or None


@dataclass(frozen=True)
class AnswersStatement:
    person: str
    copy: str
    answers: str  # the new Answers list's id
    idea: str
    event: str
    replaces: str  # the Answers this one replaces, or ""
    marks: tuple[tuple[str, str], ...]  # (thing id, target id), in the order given

    what = WHAT_ANSWERS

    @property
    def item_id(self) -> str:
        return self.answers

    @property
    def touches(self) -> str | None:
        return self.replaces or self.event


@dataclass(frozen=True)
class JudgmentStatement:
    person: str
    copy: str
    judgment: str  # the new Judgment's id
    line: str  # the ScoringLine it is about
    answer: str  # yes, no or unsure
    words: str  # the person's own words
    evidence: tuple[str, ...]  # ResearchNote ids, sorted
    replaces: str  # the Judgment this one replaces, or ""
    card: str | None = None  # the Card this answers, when it answers one

    what = WHAT_JUDGMENT

    @property
    def item_id(self) -> str:
        return self.judgment

    @property
    def touches(self) -> str | None:
        return self.replaces or self.line


@dataclass(frozen=True)
class OverturnStatement:
    person: str
    copy: str
    overturn: str  # the new Overturn's id
    target: str  # the Decided or SaidBack item it overturns
    words: str  # what the person wants instead

    what = WHAT_OVERTURN

    @property
    def item_id(self) -> str:
        return self.overturn

    @property
    def touches(self) -> str | None:
        return None  # a refused overturn is never pointed at its target: that would make the target look refused

    @property
    def replaces(self) -> str:
        return ""

    @property
    def target_kind(self) -> str:
        return target_kind_of(self.target)


@dataclass(frozen=True)
class ListingStatement:
    person: str
    copy: str
    agent: str  # the new Agent's id
    name: str  # the Agent's name
    program: str  # the Agent's `tool`
    work: str  # the new Work's id
    title: str  # the Work's title
    part: str  # the Choice the Work serves

    what = WHAT_LISTING

    @property
    def item_id(self) -> str:
        return self.agent

    @property
    def touches(self) -> str | None:
        return None

    @property
    def replaces(self) -> str:
        return ""


@dataclass(frozen=True)
class EndingStatement:
    person: str
    copy: str
    agent: str  # the listed Agent whose listing ends

    what = WHAT_ENDING

    @property
    def item_id(self) -> str:
        return ENDING_ID_MARK + self.agent

    @property
    def touches(self) -> str | None:
        return None

    @property
    def replaces(self) -> str:
        return ""


Statement = EventStatement | AnswersStatement | JudgmentStatement | OverturnStatement | ListingStatement | EndingStatement


def target_kind_of(target: str) -> str:
    """The kind an overturn's target id says it is (`decided-...` or `saidback-...`)."""
    for prefix, kind in OVERTURN_TARGETS.items():
        if target.startswith(prefix):
            return kind
    raise DemoError("an overturn's target is a Decided or SaidBack item (its id starts with decided- or saidback-)")


def sources_text(st: EventStatement) -> str:
    """The sources as the Event keeps them: a text holding a JSON list of the entries (the kinds
    file has no list type)."""
    return json.dumps([f"{s.key}|{s.date}|{s.sha256}|{s.address}" for s in st.sources],
                      separators=(",", ":"))


def line_order_text(st: EventStatement) -> str:
    return json.dumps([e.id for e in st.lines], separators=(",", ":"))


def item_order_text(st: EventStatement) -> str:
    return json.dumps([e.id for e in st.items], separators=(",", ":"))


def line_kinds_text(st: EventStatement) -> str:
    """The tags as the LineKinds item keeps them: a text holding a JSON list of [line id, tag]."""
    return json.dumps([[i, k] for i, k in st.line_kinds], separators=(",", ":"))


def line_kinds_id(event: str) -> str:
    """The id of the LineKinds item of one Event: from the event's id, so every copy derives the
    same one."""
    return f"linekinds-{hashlib.sha256(event.encode('utf-8')).hexdigest()[:32]}"


def mark_id(answers: str, thing: str, target: str) -> str:
    """The id of one mark: the same on every copy, from what the mark says, so two copies holding
    the same records hold the same graph."""
    digest = hashlib.sha256(f"{answers}\n{thing}\n{target}".encode("utf-8")).hexdigest()
    return f"mark-{digest[:32]}"


def _dict(st: Statement) -> dict:
    if isinstance(st, EndingStatement):
        return {"what": WHAT_ENDING, "person": st.person, "copy": st.copy, "agent": st.agent}
    if isinstance(st, ListingStatement):
        return {"what": WHAT_LISTING, "person": st.person, "copy": st.copy, "agent": st.agent,
                "name": st.name, "program": st.program, "work": st.work, "title": st.title,
                "part": st.part}
    if isinstance(st, OverturnStatement):
        return {"what": WHAT_OVERTURN, "person": st.person, "copy": st.copy,
                "overturn": st.overturn, "target": st.target, "words": st.words}
    if isinstance(st, JudgmentStatement):
        d = {"what": WHAT_JUDGMENT, "person": st.person, "copy": st.copy,
             "judgment": st.judgment, "line": st.line, "answer": st.answer, "words": st.words,
             "evidence": list(st.evidence), "replaces": st.replaces}
        if st.card is not None:
            d["card"] = st.card
        return d
    if isinstance(st, AnswersStatement):
        return {"what": WHAT_ANSWERS, "person": st.person, "copy": st.copy,
                "answers": st.answers, "idea": st.idea, "event": st.event,
                "replaces": st.replaces, "marks": [f"{t}|{g}" for t, g in st.marks]}
    d = {"what": WHAT_EVENT, "person": st.person, "copy": st.copy, "event": st.event,
         "replaces": st.replaces, "name": st.name, "deadline": st.deadline,
         "deadline_words": st.deadline_words,
         "sources": [f"{s.key}|{s.date}|{s.sha256}|{s.address}" for s in st.sources],
         "lines": [f"{e.id}|{e.source}|{e.points}|{e.name}|{e.words}" for e in st.lines],
         "items": [f"{e.id}|{e.source}|{e.words}" for e in st.items]}
    if st.line_kinds:  # a statement without tags is byte for byte as it always was
        d["line_kinds"] = [f"{i}|{k}" for i, k in st.line_kinds]
    return d


def to_text(st: Statement) -> str:
    """The canonical text of a parsed statement."""
    return passkeys.canonical_statement(_dict(st)).decode("utf-8")


def _built(st: Statement) -> str:
    text = to_text(st)
    parse(text)  # never build a text that no copy would read
    return text


def build_event(person: str, copy: str, event: str, name: str, sources, lines, items,
                replaces: str = "", deadline: str = "", deadline_words: str = "",
                line_kinds=None) -> str:
    """The canonical text of an event. `sources` is a list of `(key, date, sha256, address)`,
    `lines` of `(id, source key, points, name, words)` and `items` of `(id, source key, words)`,
    each in the order shown (not sorted). Raises `DemoError` if the arguments are not a
    well-formed statement. `line_kinds` is `{line id: tag}` (or pairs), sorted here; none, or an empty
    one, leaves the key out."""
    try:
        pairs = tuple(sorted((i, k) for i, k in dict(line_kinds or {}).items()))
    except (TypeError, ValueError):
        raise DemoError("line_kinds is a line id and a tag for each line tagged") from None
    try:
        st = EventStatement(
            person, copy, event, replaces, name, deadline, deadline_words,
            tuple(SourceEntry(*s) for s in sources), tuple(LineEntry(*l) for l in lines),
            tuple(ItemEntry(*i) for i in items), pairs)
    except TypeError:
        raise DemoError("a source, line or item has the wrong number of parts") from None
    return _built(st)


def build_answers(person: str, copy: str, answers: str, idea: str, event: str, marks,
                  replaces: str = "") -> str:
    """The canonical text of an answers list. `marks` is a list of `(thing id, target id)`."""
    try:
        pairs = tuple((t, g) for t, g in marks)
    except (TypeError, ValueError):
        raise DemoError("a mark is a pair of ids") from None
    return _built(AnswersStatement(person, copy, answers, idea, event, replaces, pairs))


def build_judgment(person: str, copy: str, judgment: str, line: str, answer: str, words: str,
                   evidence=(), replaces: str = "", card: str | None = None) -> str:
    """The canonical text of a judgment. `evidence` is any list of ResearchNote ids (sorted here)."""
    try:
        notes = tuple(sorted(evidence))
    except TypeError:
        raise DemoError("evidence is a list of note ids") from None
    return _built(JudgmentStatement(person, copy, judgment, line, answer, words, notes, replaces,
                                    card))


def build_overturn(person: str, copy: str, overturn: str, target: str, words: str) -> str:
    """The canonical text of an overturn: a person's words on one Decided or SaidBack item."""
    return _built(OverturnStatement(person, copy, overturn, target, words))


def build_listing(person: str, copy: str, agent: str, name: str, program: str, work: str,
                  title: str, part: str) -> str:
    """The canonical text of a listing: a person lists a helper whose program has no hooks, with its
    one task and the part that task serves."""
    return _built(ListingStatement(person, copy, agent, name, program, work, title, part))


def build_ending(person: str, copy: str, agent: str) -> str:
    """The canonical text of an ending: the person who listed a helper says the listing is over."""
    return _built(EndingStatement(person, copy, agent))


def new_agent_id(copy: str) -> str:
    """A new listed Agent's id: `agent-<copy>-listed<8 hex>`."""
    return f"agent-{copy}-{LISTED_ID_MARK}{secrets.token_hex(4)}"


def _oneline(value, what: str, limit: int = MAX_TEXT, blank_ok: bool = False) -> str:
    """Text for one line: valid text up to `limit` characters, no control or line-break
    character, and not blank unless `blank_ok`."""
    _text(value, what)
    if len(value) > limit:
        raise DemoError(f"{what} is too long (at most {limit} characters)")
    if not value.strip() and not (blank_ok and value == ""):
        raise DemoError(f"{what} is empty")
    if any(unicodedata.category(ch) in ("Cc", "Zl", "Zp") for ch in value):
        raise DemoError(f"{what} holds a control character or a line break")
    return value


def _utc(value: str, what: str) -> None:
    try:
        if not _TIME.fullmatch(value):
            raise ValueError
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise DemoError(f"{what} is a UTC time like 2026-12-12T02:00:00Z, or left empty") from None


def _list(d: dict, key: str, low: int, high: int) -> list:
    raw = d[key]
    if not isinstance(raw, list) or not low <= len(raw) <= high \
            or not all(isinstance(e, str) for e in raw):
        raise DemoError(f"{key} is a list of {low} to {high} entries, each text")
    return raw


def parse(text) -> Statement:
    """Read the text of one of this module's statements (chosen by `what`); anything else raises
    `DemoError`."""
    d = _loaded(text)
    what = d.get("what")
    if what == WHAT_EVENT:
        return _parse_event(d)
    if what == WHAT_ANSWERS:
        return _parse_answers(d)
    if what == WHAT_JUDGMENT:
        return _parse_judgment(d)
    if what == WHAT_OVERTURN:
        return _parse_overturn(d)
    if what == WHAT_LISTING:
        return _parse_listing(d)
    if what == WHAT_ENDING:
        return _parse_ending(d)
    raise DemoError("the statement is not an event, an answers list, a judgment, an overturn, a listing or an ending of a listing")


def parse_event(text) -> EventStatement:
    st = parse(text)
    if not isinstance(st, EventStatement):
        raise DemoError("the statement is not an event")
    return st


def parse_answers(text) -> AnswersStatement:
    st = parse(text)
    if not isinstance(st, AnswersStatement):
        raise DemoError("the statement is not an answers list")
    return st


def parse_judgment(text) -> JudgmentStatement:
    st = parse(text)
    if not isinstance(st, JudgmentStatement):
        raise DemoError("the statement is not a judgment")
    return st


def parse_overturn(text) -> OverturnStatement:
    st = parse(text)
    if not isinstance(st, OverturnStatement):
        raise DemoError("the statement is not an overturn")
    return st


def parse_listing(text) -> ListingStatement:
    st = parse(text)
    if not isinstance(st, ListingStatement):
        raise DemoError("the statement is not a listing")
    return st


def parse_ending(text) -> EndingStatement:
    st = parse(text)
    if not isinstance(st, EndingStatement):
        raise DemoError("the statement is not the ending of a listing")
    return st


def _loaded(text) -> dict:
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
    return d


def _who(d: dict) -> tuple[str, str]:
    person, copy = _text(d["person"], "person"), _text(d["copy"], "copy")
    if not HELPER_NAME.fullmatch(person):
        raise DemoError("the person's name is not a valid name")
    if not HELPER_NAME.fullmatch(copy):
        raise DemoError("the copy's name is not a valid name")
    return person, copy


def _parse_event(d: dict) -> EventStatement:
    if d.keys() != _EVENT_KEYS and d.keys() != _EVENT_KEYS | {"line_kinds"}:
        raise DemoError(f"an {WHAT_EVENT} statement needs exactly: "
                        + ", ".join(sorted(_EVENT_KEYS)) + ", and optionally line_kinds")
    person, copy = _who(d)
    event = _id(d["event"], "event id")
    replaces = _text(d["replaces"], "replaces")
    if replaces:
        _id(replaces, "replaced event id")
    name = d["name"]
    if not isinstance(name, str) or not eventtext.name_ok(name):
        raise DemoError(f"the event's name is one line of 1 to {eventtext.NAME_MAX} characters "
                        "with no bar")
    deadline = _text(d["deadline"], "deadline")
    words = _text(d["deadline_words"], "deadline_words")
    if deadline:
        _utc(deadline, "the deadline")
    if words:
        _oneline(words, "the deadline's words", DEADLINE_WORDS_MAX)
    if bool(deadline) != bool(words):
        raise DemoError("the deadline and its words are both given or both left empty")
    sources = []
    for entry in _list(d, "sources", 1, MAX_SOURCES):
        parts = entry.split("|", 3)
        if len(parts) != 4:
            raise DemoError("each source is <key>|<date read>|<sha256 of the page>|<address>")
        key, date, sha, address = parts
        if not _KEY.fullmatch(key):
            raise DemoError("a source key is 1 to 20 lowercase letters or digits")
        try:
            if not _DATE.fullmatch(date):
                raise ValueError
            datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            raise DemoError(f"the date read of source {key} is like 2026-12-03") from None
        if not _SHA.fullmatch(sha):
            raise DemoError(f"the sha256 of source {key} is 64 lowercase hex characters")
        _oneline(address, f"the address of source {key}", ADDRESS_MAX, blank_ok=True)
        sources.append(SourceEntry(key, date, sha, address))
    keys = [s.key for s in sources]
    if len(set(keys)) != len(keys):
        raise DemoError("a source key is used twice")
    lines = []
    for entry in _list(d, "lines", 0, eventtext.LINES_MAX):
        parts = entry.split("|", 4)
        if len(parts) != 5:
            raise DemoError("each line is <line id>|<source key>|<points>|<name>|<words>")
        line_id, source, points, lname, lwords = parts
        _id(line_id, "line id")
        if source not in keys:
            raise DemoError(f"line {line_id} names a source key that is not one of this "
                            "statement's")
        if not eventtext.name_ok(lname):
            raise DemoError(f"the name of line {line_id} is one line of 1 to "
                            f"{eventtext.NAME_MAX} characters with no bar")
        _oneline(lwords, f"the words of line {line_id}", eventtext.WORDS_MAX)
        if eventtext.normal(lname) not in eventtext.normal(lwords):
            raise DemoError(f"the name of line {line_id} is not in its words")
        if not _POINTS.fullmatch(points) or not 1 <= int(points) <= 1000:
            raise DemoError(f"the points of line {line_id} are a whole number from 1 to 1000")
        if int(points) not in eventtext.points_in(lwords):
            raise DemoError(f"the points of line {line_id} are not a number in its words")
        lines.append(LineEntry(line_id, source, points, lname, lwords))
    items = []
    for entry in _list(d, "items", 0, eventtext.ITEMS_MAX):
        parts = entry.split("|", 2)
        if len(parts) != 3:
            raise DemoError("each item is <item id>|<source key>|<words>")
        item_id, source, iwords = parts
        _id(item_id, "item id")
        if source not in keys:
            raise DemoError(f"item {item_id} names a source key that is not one of this "
                            "statement's")
        _oneline(iwords, f"the words of item {item_id}", eventtext.WORDS_MAX)
        items.append(ItemEntry(item_id, source, iwords))
    named = [event, *([replaces] if replaces else []), *(e.id for e in lines),
             *(e.id for e in items)]
    if len(set(named)) != len(named):
        raise DemoError("the statement uses one id for two things")
    tags = []
    if "line_kinds" in d:
        line_ids = [e.id for e in lines]
        for entry in _list(d, "line_kinds", 1, eventtext.LINES_MAX):
            line_id, bar, tag = entry.partition("|")
            if not bar or tag not in LINE_KIND_VALUES:
                raise DemoError("each line_kinds entry is <line id>|checkable, judgment or mixed")
            if line_id not in line_ids:
                raise DemoError(f"line_kinds names {line_id}, which is not one of this "
                                "statement's lines")
            tags.append((line_id, tag))
        if [i for i, _ in tags] != sorted(set(i for i, _ in tags)):
            raise DemoError("line_kinds is sorted by line id with at most one entry for a line")
    st = EventStatement(person, copy, event, replaces, name, deadline, words, tuple(sources),
                        tuple(lines), tuple(items), tuple(tags))
    for what, value in (("the sources", sources_text(st)), ("the line ids", line_order_text(st)),
                        ("the item ids", item_order_text(st)),
                        ("the line kinds", line_kinds_text(st))):
        if not is_value(value):
            raise DemoError(f"{what} together are too long to keep (at most {MAX_TEXT} "
                            "characters as saved)")
    return st


def _parse_answers(d: dict) -> AnswersStatement:
    if d.keys() != _ANSWERS_KEYS:
        raise DemoError(f"an {WHAT_ANSWERS} statement needs exactly: "
                        + ", ".join(sorted(_ANSWERS_KEYS)))
    person, copy = _who(d)
    answers, idea = _id(d["answers"], "answers id"), _id(d["idea"], "idea id")
    event = _id(d["event"], "event id")
    replaces = _text(d["replaces"], "replaces")
    if replaces:
        _id(replaces, "replaced answers id")
    marks = []
    for entry in _list(d, "marks", 0, MAX_MARKS):
        thing, bar, target = entry.partition("|")
        if not bar or "|" in target:
            raise DemoError("each mark is <thing id>|<target id>")
        marks.append((_id(thing, "mark thing id"), _id(target, "mark target id")))
    if len(set(marks)) != len(marks):
        raise DemoError("a mark is listed twice")
    named = [answers, idea, event, *([replaces] if replaces else [])]
    if len(set(named)) != len(named):
        raise DemoError("the statement uses one id for two things")
    return AnswersStatement(person, copy, answers, idea, event, replaces, tuple(marks))


def _parse_judgment(d: dict) -> JudgmentStatement:
    if d.keys() != _JUDGMENT_KEYS and d.keys() != _JUDGMENT_KEYS | {"card"}:
        raise DemoError(f"a {WHAT_JUDGMENT} statement needs exactly: "
                        + ", ".join(sorted(_JUDGMENT_KEYS)) + ", and optionally card")
    person, copy = _who(d)
    judgment, line = _id(d["judgment"], "judgment id"), _id(d["line"], "line id")
    answer = _text(d["answer"], "answer")
    if answer not in ANSWER_VALUES:
        raise DemoError("the answer is yes, no or unsure")
    words = _oneline(d["words"], "the person's words", WORDS_MAX)
    evidence = _list(d, "evidence", 0, MAX_EVIDENCE)
    for note in evidence:
        _id(note, "evidence note id")
    if evidence != sorted(set(evidence)):
        raise DemoError("evidence is sorted by note id, each note once")
    replaces = _text(d["replaces"], "replaces")
    if replaces:
        _id(replaces, "replaced judgment id")
    card = None
    if "card" in d:
        card = _id(d["card"], "card id")
    named = [judgment, line, *evidence, *([replaces] if replaces else []),
             *([card] if card else [])]
    if len(set(named)) != len(named):
        raise DemoError("the statement uses one id for two things")
    return JudgmentStatement(person, copy, judgment, line, answer, words, tuple(evidence),
                             replaces, card)


def _parse_overturn(d: dict) -> OverturnStatement:
    if d.keys() != _OVERTURN_KEYS:
        raise DemoError(f"an {WHAT_OVERTURN} statement needs exactly: " + ", ".join(sorted(_OVERTURN_KEYS)))
    person, copy = _who(d)
    overturn, target = _id(d["overturn"], "overturn id"), _id(d["target"], "target id")
    target_kind_of(target)
    words = _oneline(d["words"], "the person's words", OVERTURN_WORDS_MAX)
    return OverturnStatement(person, copy, overturn, target, words)


def _parse_listing(d: dict) -> ListingStatement:
    if d.keys() != _LISTING_KEYS:
        raise DemoError(f"a {WHAT_LISTING} statement needs exactly: " + ", ".join(sorted(_LISTING_KEYS)))
    person, copy = _who(d)
    agent, work, part = _id(d["agent"], "agent id"), _id(d["work"], "work id"), _id(d["part"], "part id")
    name = _text(d["name"], "the helper's name")
    if not LISTED_NAME.fullmatch(name):
        raise DemoError("a listed helper's name is one word of 1 to 40 lowercase letters, digits and hyphens")
    program = _text(d["program"], "the helper's program")
    if len(program) > LISTED_PROGRAM_MAX or not LISTED_PROGRAM.fullmatch(program):
        raise DemoError(f"a program is lowercase letters and digits with single hyphens, at most {LISTED_PROGRAM_MAX} characters")
    title = _oneline(d["title"], "the task's title", LISTED_TITLE_MAX)
    if len({agent, work, part}) != 3:
        raise DemoError("the statement uses one id for two things")
    return ListingStatement(person, copy, agent, name, program, work, title, part)


def _parse_ending(d: dict) -> EndingStatement:
    if d.keys() != _ENDING_KEYS:
        raise DemoError(f"an {WHAT_ENDING} statement needs exactly: " + ", ".join(sorted(_ENDING_KEYS)))
    person, copy = _who(d)
    return EndingStatement(person, copy, _id(d["agent"], "agent id"))


def _noun(st: Statement) -> str:
    if isinstance(st, EndingStatement):
        return "the ending of a listing"
    if isinstance(st, ListingStatement):
        return "a listed helper"
    if isinstance(st, OverturnStatement):
        return "an overturn"
    if isinstance(st, JudgmentStatement):
        return "a judgment"
    return "an event" if isinstance(st, EventStatement) else "an answers list"


def require_kinds(kinds: Kinds, st: Statement) -> None:
    """One of this module's statements is valid only on a copy whose kinds file has the `[signed]`
    table, the kinds and links both write, their fields, and lists each as signed. A copy made
    before the event's kinds existed is refused here, in one plain line, before anyone is asked for
    a passkey; it must be made again to take them (`docs/kinds.md`)."""
    what = _noun(st)
    signed = SIGNED_KINDS
    needed_kinds, needed_links, needed_fields = NEEDED_KINDS, NEEDED_LINKS, dict(NEEDED_FIELDS)
    if isinstance(st, EndingStatement):
        needed_kinds, needed_links, needed_fields = ENDING_KINDS, ENDING_LINKS, {}
        signed = ("Person",)
    elif isinstance(st, ListingStatement):
        needed_kinds, needed_links, needed_fields = LISTING_KINDS, LISTING_LINKS, LISTING_FIELDS
        signed = ("Person",)
    elif isinstance(st, OverturnStatement):
        target_kind = st.target_kind
        needed_kinds = OVERTURN_KINDS + (target_kind,)
        needed_links = (("RECORDED_BY", "Overturn", "Person"), ("OVERTURNS", "Overturn", target_kind))
        needed_fields = OVERTURN_FIELDS
        signed = ("Overturn",)
        if target_kind not in kinds.fields and kinds.signed_kinds and "Overturn" in kinds.fields:
            raise DemoError(f"this copy has no {target_kind} kind (the helpers' choice log arrives with the "
                            f"listeners build), so it cannot take an overturn of a {target_kind} line")
    elif isinstance(st, JudgmentStatement):
        needed_kinds, needed_links, needed_fields = JUDGMENT_KINDS, JUDGMENT_LINKS, JUDGMENT_FIELDS
        signed = ("Judgment",)
        if st.card is not None:
            needed_kinds = needed_kinds + CARD_KINDS
            needed_links = needed_links + CARD_LINKS
            needed_fields = {**needed_fields, **CARD_FIELDS}
    elif isinstance(st, EventStatement) and st.line_kinds:
        needed_kinds = needed_kinds + LINE_KINDS_KINDS
        needed_links = needed_links + LINE_KINDS_LINKS
        needed_fields = {**needed_fields, **LINE_KINDS_FIELDS}
        signed = SIGNED_KINDS + LINE_KINDS_KINDS
    if not kinds.signed_kinds:
        raise DemoError(f"this copy's kinds file has no [signed] table, so it cannot take {what}")
    for k in needed_kinds:
        if k not in kinds.fields:
            raise DemoError(f"this copy's kinds have no {k}, so it cannot take {what}; make the "
                            "copy again with the team's current kinds file (docs/kinds.md)")
        for field in needed_fields.get(k, ()):
            if field not in kinds.fields[k]:
                raise DemoError(f"this copy's kinds have no {field} on a {k}, so it cannot take "
                                f"{what}; make the copy again with the team's current kinds "
                                "file (docs/kinds.md)")
    for k in signed:
        if k not in kinds.signed_kinds:
            raise DemoError(f"this copy's kinds do not list {k} as signed, so it cannot take "
                            f"{what}")
    for link, a, b in needed_links:
        if (a, b) not in kinds.links.get(link, frozenset()):
            raise DemoError(f"this copy's kinds allow no {link} from {a} to {b}, so it cannot "
                            f"take {what}; make the copy again with the team's current kinds "
                            "file (docs/kinds.md)")
        if (a in signed or b in signed) and (link, a, b) not in kinds.signed_links:
            raise DemoError(f"this copy's kinds do not list {link} from {a} to {b} as signed, "
                            f"so it cannot take {what}")


@dataclass(frozen=True)
class LineFact:
    """What the graph says about an existing ScoringLine named in a statement."""
    source: str | None
    points: str | None
    name: str | None
    words: str | None
    listed: bool  # it is LISTED_IN some Event


@dataclass(frozen=True)
class ItemFact:
    source: str | None
    words: str | None
    listed: bool


@dataclass(frozen=True)
class EventFacts:
    """What a copy's graph says about the items an event or answers statement names
    (`Store.event_facts`)."""

    kind_of: Mapping[str, str | None]  # every id the statement names -> its kind, None if free
    # an event
    lines: Mapping[str, LineFact] | None = None  # each existing ScoringLine named
    items: Mapping[str, ItemFact] | None = None  # each existing RequiredItem named
    # an answers list
    replaced_idea: str | None = None  # the Idea the replaced Answers is for
    live_parts: frozenset[str] = frozenset()  # Choices live under some Version of the idea
    step_ideas: Mapping[str, frozenset[str]] | None = None  # a DemoStep -> ideas of its Demos
    in_event: frozenset[str] = frozenset()  # ScoringLines and RequiredItems LISTED_IN the event
    # a judgment
    line_in_current: bool = False  # the line is LISTED_IN some Event (any version)
    replaced_line: str | None = None  # the ScoringLine the replaced Judgment JUDGES
    card_line: str | None = None  # the ScoringLine the named Card ASKS_ABOUT
    # the named notes and Card this copy does not hold as items but refused on arrival (a Refusal
    # touching the id): a person's judgment naming one is taken, and WEIGHED / ANSWERS are written
    # only to what is present
    refused: frozenset[str] = frozenset()
    # a listing: some Agent already holds the listed name (a listing that has ended holds none)
    name_taken: bool = False
    # an ending: the name of the Person who listed the Agent (None: it is no listed helper) and whether it ended
    listed_by: str | None = None
    ended: bool = False
    # an overturn: the target's kind in the graph is in `kind_of`; a target this copy refused on
    # arrival is in `refused`


CURRENT_EVENTS = (
    "MATCH (e:Event) WHERE NOT EXISTS { MATCH (:Event)-[:SUPERSEDES]->(e) } "
    "RETURN e.id AS id, e.at AS at")
CURRENT_ANSWERS = (
    "MATCH (a:Answers)-[:ANSWERS_IDEA]->(:Idea {id: $i}) "
    "WHERE NOT EXISTS { MATCH (:Answers)-[:SUPERSEDES]->(a) } RETURN a.id AS id, a.at AS at")


def current_event(conn) -> str | None:
    """The id of the team's current Event, or None when it has none: the Event no Event replaces.
    Events can fork (two copies each replaced the same Event while apart), so when several are
    left the one with the newest `at` wins, a tie going to the larger id (as
    `demo.current_demo`). Every copy holding the same records picks the same one."""
    from .demo import pick_current
    return pick_current(conn.execute(CURRENT_EVENTS).fetchall())


def current_answers(conn, idea: str) -> str | None:
    """The id of an idea's current Answers list, by the same rule."""
    from .demo import pick_current
    return pick_current(conn.execute(CURRENT_ANSWERS, {"i": idea}).fetchall())


def ids_named(st: Statement) -> list[str]:
    """Every id a statement names, once each."""
    if isinstance(st, ListingStatement):
        return [st.agent, st.work, st.part]
    if isinstance(st, EndingStatement):
        return [st.agent]
    if isinstance(st, OverturnStatement):
        return [st.overturn, st.target]
    if isinstance(st, JudgmentStatement):
        out = [st.judgment, st.line, *st.evidence, *([st.card] if st.card else [])]
    elif isinstance(st, AnswersStatement):
        out = [st.answers, st.idea, st.event, *(t for m in st.marks for t in m)]
    else:
        out = [st.event, *(e.id for e in st.lines), *(e.id for e in st.items)]
    if st.replaces:
        out.append(st.replaces)
    return list(dict.fromkeys(out))


def check_facts(st: Statement, facts: EventFacts, copy_name: str) -> None:
    """Check a statement against this copy's graph; `DemoError` says the first problem."""
    kind_of = facts.kind_of
    if st.copy != copy_name:
        raise DemoError(f"the statement is for copy {st.copy}, not {copy_name}")
    if isinstance(st, AnswersStatement):
        return _check_answers(st, facts, copy_name)
    if isinstance(st, JudgmentStatement):
        return _check_judgment(st, facts, copy_name)
    if isinstance(st, OverturnStatement):
        return _check_overturn(st, facts, copy_name)
    if isinstance(st, ListingStatement):
        return _check_listing(st, facts, copy_name)
    if isinstance(st, EndingStatement):
        return _check_ending(st, facts)
    _new_id("Event", st.event, copy_name, "the new event's id")
    if kind_of.get(st.event) is not None:
        raise DemoError(f"id {st.event} is already taken")
    if st.replaces and kind_of.get(st.replaces) != "Event":
        raise DemoError(f"there is no event {st.replaces} here to replace")
    lines, items = facts.lines or {}, facts.items or {}
    for e in st.lines:
        kind = kind_of.get(e.id)
        if kind is None:
            _new_id("Line", e.id, copy_name, "a new line's id")
        elif kind == "ScoringLine":
            known = lines.get(e.id)
            if known is None or not known.listed or (known.source, known.points, known.name,
                                                     known.words) != (e.source, e.points, e.name,
                                                                      e.words):
                raise DemoError(f"line {e.id} already exists with another source, points, name "
                                "or words, or in no event; a line already made is listed "
                                "unchanged, or given a new id")
        else:
            raise DemoError(f"id {e.id} is already taken")
    for e in st.items:
        kind = kind_of.get(e.id)
        if kind is None:
            _new_id("Item", e.id, copy_name, "a new item's id")
        elif kind == "RequiredItem":
            known = items.get(e.id)
            if known is None or not known.listed or (known.source, known.words) != (e.source,
                                                                                    e.words):
                raise DemoError(f"item {e.id} already exists with another source or other "
                                "words, or in no event; an item already made is listed "
                                "unchanged, or given a new id")
        else:
            raise DemoError(f"id {e.id} is already taken")


def _check_answers(st: AnswersStatement, facts: EventFacts, copy_name: str) -> None:
    kind_of = facts.kind_of
    _new_id("Answers", st.answers, copy_name, "the new answers list's id")
    if kind_of.get(st.answers) is not None:
        raise DemoError(f"id {st.answers} is already taken")
    if kind_of.get(st.idea) != "Idea":
        raise DemoError(f"there is no idea {st.idea} here")
    if kind_of.get(st.event) != "Event":
        raise DemoError(f"there is no event {st.event} here")
    if st.replaces:
        if kind_of.get(st.replaces) != "Answers":
            raise DemoError(f"there is no answers list {st.replaces} here to replace")
        if facts.replaced_idea != st.idea:
            raise DemoError(f"answers list {st.replaces} is not for idea {st.idea}")
    step_ideas = facts.step_ideas or {}
    for thing, target in st.marks:
        what = kind_of.get(thing)
        if what == "Choice":
            if thing not in facts.live_parts:
                raise DemoError(f"part {thing} is not live under any version of idea "
                                f"{st.idea}, so it cannot answer a scoring line")
            if kind_of.get(target) != "ScoringLine":
                raise DemoError(f"part {thing} can answer a scoring line, and {target} is not one")
        elif what == "DemoStep":
            if st.idea not in step_ideas.get(thing, frozenset()):
                raise DemoError(f"demo step {thing} is not a step of a demo of idea {st.idea}")
            if kind_of.get(target) != "RequiredItem":
                raise DemoError(f"demo step {thing} can show a required item, and {target} is "
                                "not one")
        else:
            raise DemoError(f"{thing} is not a part or a demo step here")
        if target not in facts.in_event:
            raise DemoError(f"{target} is not listed in event {st.event}")


def _check_judgment(st: JudgmentStatement, facts: EventFacts, copy_name: str) -> None:
    kind_of = facts.kind_of
    _new_id("Judgment", st.judgment, copy_name, "the new judgment's id")
    if kind_of.get(st.judgment) is not None:
        raise DemoError(f"id {st.judgment} is already taken")
    if kind_of.get(st.line) != "ScoringLine":
        raise DemoError(f"there is no scoring line {st.line} here")
    if not facts.line_in_current:
        raise DemoError(f"scoring line {st.line} is not listed in any event")
    for note in st.evidence:
        if kind_of.get(note) is None and note in facts.refused:
            continue  # a helper's note this copy refused is not a reason to hold a person's judgment
        if kind_of.get(note) != "ResearchNote":
            raise DemoError(f"there is no research note {note} here")
    if st.replaces:
        if kind_of.get(st.replaces) != "Judgment":
            raise DemoError(f"there is no judgment {st.replaces} here to replace")
        if facts.replaced_line != st.line:
            raise DemoError(f"judgment {st.replaces} is not about scoring line {st.line}")
    if st.card is not None and not (kind_of.get(st.card) is None and st.card in facts.refused):
        if kind_of.get(st.card) != "Card":
            raise DemoError(f"there is no card {st.card} here")
        if facts.card_line != st.line:
            raise DemoError(f"card {st.card} is not about scoring line {st.line}")


def _check_overturn(st: OverturnStatement, facts: EventFacts, copy_name: str) -> None:
    kind_of = facts.kind_of
    _new_id("Overturn", st.overturn, copy_name, "the new overturn's id")
    if kind_of.get(st.overturn) is not None:
        raise DemoError(f"id {st.overturn} is already taken")
    if kind_of.get(st.target) is None and st.target in facts.refused:
        return  # a helper's line this copy refused is not a reason to hold a person's overturn
    if kind_of.get(st.target) != st.target_kind:
        raise DemoError(f"there is no {st.target_kind} item {st.target} here")


def program_refusal(program: str) -> str | None:
    """Why a person cannot list a helper of this program, or None: a program with hooks hears for
    itself, and the research crew's helpers are not listed by a person."""
    from . import sorting
    # OpenCode has hooks but a person may still list an OpenCode helper: one on a laptop without the plugin cannot hear, and a
    # listing signed before the plugin existed (the saved example's OpenCode listing) is checked again when it is replayed or arrives
    if program in hooks.PROGRAMS and program != hooks.OPENCODE_TOOL:
        label = PROGRAM_LABELS.get(program, program)
        return (f"{label} has hooks, so a person cannot list a {label} helper: set up hooks for it "
                "instead (./start and ./join install them) and it hears for itself")
    if program == sorting.CREW_TOOL:
        return f"{program} is the name of the research crew's helpers, so a person cannot list a helper of that program"
    return None


def _check_listing(st: ListingStatement, facts: EventFacts, copy_name: str) -> None:
    kind_of = facts.kind_of
    why = program_refusal(st.program)
    if why:
        raise DemoError(why)
    _new_id("Agent", st.agent, copy_name, "the listed helper's id")
    if not st.agent[len(f"agent-{copy_name}-"):].startswith(LISTED_ID_MARK):
        raise DemoError(f"a listed helper's id is agent-{copy_name}-{LISTED_ID_MARK} and then letters and digits, "
                        "a form no hook session can make")
    if kind_of.get(st.agent) is not None:
        raise DemoError(f"id {st.agent} is already taken")
    if facts.name_taken:
        raise DemoError(f"a helper named {st.name} is already here, so that name cannot be listed: choose another name",
                        code="name-taken")
    _new_id("Work", st.work, copy_name, "the task's id")
    if kind_of.get(st.work) is not None:
        raise DemoError(f"id {st.work} is already taken")
    if kind_of.get(st.part) != "Choice":
        raise DemoError(f"there is no part {st.part} here")
    if st.part not in facts.live_parts:
        raise DemoError(f"part {st.part} is not in the current version, so a task cannot be listed under it")


def _check_ending(st: EndingStatement, facts: EventFacts) -> None:
    """Only the person who listed a helper ends its listing, and only once."""
    if facts.kind_of.get(st.agent) != "Agent" or facts.listed_by is None:
        raise DemoError("There is no listed helper with this name.")
    if facts.ended:
        raise DemoError("This listing has already ended.")
    if st.person != facts.listed_by:
        by = hooks.person_name(facts.listed_by)
        raise DemoError(f"This listing was made by {by}, so only {by} can end it.")
