"""The two statements a person signs for the team's demo check: the steps of a demo, and "I ran
this step and it worked" (`docs/demo.md`).

Like a change of mind (`changes.py`), each is one exact text signed with a passkey, carried by the
record action `person_statement`. `build_steps` and `build_run` make the canonical text,
`parse_statement` reads either back and refuses anything else, and `check_facts` checks it against
what a copy's graph holds. Nothing here talks to Relate or checks a signature.
"""

import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Mapping

from . import passkeys
from .changes import ChangeError, _new_id
from .kinds import Kinds
from .schema import ITEM_ID, MAX_TEXT, is_value
from .slips import HELPER_NAME

WHAT_STEPS = "demo steps"
WHAT_RUN = "demo run"
RESULT = "worked"  # the one thing a run says
MAX_STEPS = 30  # the most steps in one demo
MAX_PARTS = 10  # the most parts one step shows

# what each statement writes; a copy's kinds file must hold them all (and list the kinds and links
# as signed, so no slip can grant them)
NEEDED_KINDS = {
    WHAT_STEPS: ("Idea", "Choice", "Person", "Demo", "DemoStep"),
    WHAT_RUN: ("Person", "Demo", "DemoStep", "Run"),
}
NEEDED_LINKS = {
    WHAT_STEPS: (("OF", "Demo", "Idea"), ("REPLACES", "Demo", "Demo"),
                 ("STEP_OF", "DemoStep", "Demo"), ("SHOWS", "DemoStep", "Choice"),
                 ("SIGNED_BY", "Demo", "Person")),
    WHAT_RUN: (("OF", "Run", "DemoStep"), ("SIGNED_BY", "Run", "Person"),
               ("STEP_OF", "DemoStep", "Demo")),
}
NEEDED_FIELDS = {"Demo": ("at", "deadline", "order"), "DemoStep": ("title",), "Run": ("at",)}

_STEPS_KEYS = {"what", "person", "copy", "demo", "idea", "replaces", "deadline", "steps"}
_RUN_KEYS = {"what", "person", "copy", "run", "step", "result"}
_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


class DemoError(ChangeError):
    """A statement that is not a demo statement, or does not fit a copy's graph; the message
    says what is wrong. (A `ChangeError`, so every place that turns one into a plain refusal
    does the same for this.) `code` is a short reason a screen can word its own way (`"name-taken"`), else None."""

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class StepEntry:
    """One step as the statement lists it: its id, the parts it shows and what a person does."""
    id: str
    parts: tuple[str, ...]
    text: str


@dataclass(frozen=True)
class DemoSteps:
    person: str
    copy: str
    demo: str  # the new Demo's id
    idea: str
    replaces: str  # the Demo this one replaces, or "" for the idea's first
    deadline: str  # a UTC time as text, or ""
    steps: tuple[StepEntry, ...]  # in the order shown

    what = WHAT_STEPS

    @property
    def item_id(self) -> str:
        return self.demo

    @property
    def touches(self) -> str | None:
        """The item a refused statement is pointed at: the Demo it meant to replace."""
        return self.replaces or None


@dataclass(frozen=True)
class DemoRun:
    person: str
    copy: str
    run: str  # the new Run's id
    step: str
    result: str

    what = WHAT_RUN

    @property
    def item_id(self) -> str:
        return self.run

    @property
    def touches(self) -> str | None:
        return self.step


Statement = DemoSteps | DemoRun  # the demo's two; `event.py` holds the event's two (`parse_statement`
# reads all four, and every check below hands an event or answers statement to `event.py`)


def what_of(st) -> str:
    """The `what` of any of the four statements a person signs with the `person_statement`
    action."""
    return st.what


def _is_rights_kind(st) -> bool:
    """A rights or ask answer statement (`rights.py` reads and checks those)."""
    return getattr(st, "what", None) in ("rights", "ask answer")


def _is_event_kind(st) -> bool:
    return not isinstance(st, (DemoSteps, DemoRun)) and not _is_rights_kind(st)


def order_text(st: DemoSteps) -> str:
    """The order as the Demo keeps it: a text holding a JSON list of step ids (the kinds file has
    no list type)."""
    return json.dumps([e.id for e in st.steps], separators=(",", ":"))


def _dict(st: Statement) -> dict:
    if isinstance(st, DemoRun):
        return {"what": WHAT_RUN, "person": st.person, "copy": st.copy, "run": st.run,
                "step": st.step, "result": st.result}
    return {"what": WHAT_STEPS, "person": st.person, "copy": st.copy, "demo": st.demo,
            "idea": st.idea, "replaces": st.replaces, "deadline": st.deadline,
            "steps": [f"{e.id}|{','.join(e.parts)}|{e.text}" for e in st.steps]}


def to_text(st: Statement) -> str:
    """The canonical text of a parsed statement."""
    return passkeys.canonical_statement(_dict(st)).decode("utf-8")


def build_steps(person: str, copy: str, demo: str, idea: str, steps, replaces: str = "",
                deadline: str = "") -> str:
    """The canonical text of a demo's steps. `steps` is a list of `(step id, part ids, text)` in
    the order shown (not sorted). Raises `DemoError` if the arguments are not a well-formed
    statement."""
    entries = []
    for step_id, parts, text in steps:
        if not isinstance(step_id, str) or not isinstance(text, str):
            raise DemoError("a step's id and words are text")
        entries.append(StepEntry(step_id, tuple(parts), text))
    return _built(DemoSteps(person, copy, demo, idea, replaces, deadline, tuple(entries)))


def build_run(person: str, copy: str, run: str, step: str, result: str = RESULT) -> str:
    """The canonical text of "I ran this step and it worked"."""
    return _built(DemoRun(person, copy, run, step, result))


def _built(st: Statement) -> str:
    for step in getattr(st, "steps", ()):
        if any(not isinstance(p, str) or not ITEM_ID.fullmatch(p) for p in step.parts):
            # a bar or a comma in a part id would move the text
            raise DemoError(f"a part id in step {step.id} is not a valid item id")
    text = to_text(st)
    parse_statement(text)  # never build a text that no copy would read
    return text


def _text(value, what: str) -> str:
    if not isinstance(value, str):
        raise DemoError(f"{what} must be text")
    if not is_value(value):
        raise DemoError(f"{what} is too long (at most {MAX_TEXT} characters) or not valid text")
    return value


def _line(value, what: str) -> str:
    """Text for one step: as `_text`, not blank, and no control characters (one line)."""
    _text(value, what)
    if not value.strip():
        raise DemoError(f"{what} is empty")
    if any(unicodedata.category(ch) == "Cc" for ch in value):
        raise DemoError(f"{what} holds a control character")
    return value


def _id(value, what: str) -> str:
    _text(value, what)
    if not ITEM_ID.fullmatch(value):
        raise DemoError(f"the {what} {value!r} is not a valid id")
    return value


def parse_statement(text) -> Statement:
    """Read a statement's text, one of the four a person signs with `person_statement` (`demo steps`,
    `demo run`, `event`, `answers`, `judgment`, `overturn`, `rights`, `ask answer`, `list-helper`, `end-listing`, chosen by `what`); anything that is not exactly one of them in
    canonical form raises `DemoError`."""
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
    if what in ("event", "answers", "judgment", "overturn", "list-helper", "end-listing"):
        from . import event  # event reads this module, so import late
        return event.parse(text)
    if what in ("rights", "ask answer"):
        from . import rights  # rights reads this module, so import late
        return rights.parse(text)
    if what not in (WHAT_STEPS, WHAT_RUN):
        raise DemoError("the statement is not demo steps, a demo run, an event, an answers list, a "
                        "judgment, an overturn, the team's rights, an answer to an ask, a listing or the ending of a listing")
    keys = _STEPS_KEYS if what == WHAT_STEPS else _RUN_KEYS
    if d.keys() != keys:
        raise DemoError(f"a {what} statement needs exactly: " + ", ".join(sorted(keys)))
    person, copy = _text(d["person"], "person"), _text(d["copy"], "copy")
    if not HELPER_NAME.fullmatch(person):
        raise DemoError("the person's name is not a valid name")
    if not HELPER_NAME.fullmatch(copy):
        raise DemoError("the copy's name is not a valid name")
    if what == WHAT_RUN:
        run, step = _id(d["run"], "run id"), _id(d["step"], "step id")
        if run == step:
            raise DemoError("the statement uses one id for two things")
        if _text(d["result"], "result") != RESULT:
            raise DemoError(f'a run says only "{RESULT}"')
        return DemoRun(person, copy, run, step, RESULT)
    demo, idea = _id(d["demo"], "demo id"), _id(d["idea"], "idea id")
    replaces = _text(d["replaces"], "replaces")
    if replaces:
        _id(replaces, "replaced demo id")
    deadline = _text(d["deadline"], "deadline")
    if deadline:
        try:
            if not _TIME.fullmatch(deadline):
                raise ValueError
            datetime.strptime(deadline, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            raise DemoError("the deadline is a UTC time like 2026-12-05T17:00:00Z, or left "
                            "empty") from None
    raw = d["steps"]
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_STEPS \
            or not all(isinstance(e, str) for e in raw):
        raise DemoError(f"steps is a list of 1 to {MAX_STEPS} entries")
    entries = []
    for entry in raw:
        step_id, bar, rest = entry.partition("|")
        parts_text, bar2, words = rest.partition("|")
        if not bar or not bar2:
            raise DemoError("each step is <step id>|<part ids joined by commas>|<what a person "
                            "does>")
        _id(step_id, "step id")
        parts = tuple(parts_text.split(","))
        if not 1 <= len(parts) <= MAX_PARTS or not all(ITEM_ID.fullmatch(p) for p in parts):
            raise DemoError(f"step {step_id} shows 1 to {MAX_PARTS} parts, each a valid id")
        if len(set(parts)) != len(parts):
            raise DemoError(f"step {step_id} names a part twice")
        entries.append(StepEntry(step_id, parts, _line(words, f"the words of step {step_id}")))
    ids = [e.id for e in entries]
    named = [demo, idea, *ids, *([replaces] if replaces else [])]
    if len(set(named)) != len(named):
        raise DemoError("the statement uses one id for two things")
    st = DemoSteps(person, copy, demo, idea, replaces, deadline, tuple(entries))
    if not is_value(order_text(st)):
        raise DemoError(f"the step ids together are too long to keep (at most {MAX_TEXT} "
                        "characters as saved)")
    return st


def size_problem(statement_text: str, person: str, copy: str) -> str | None:
    """Plain words if the record that would carry this statement could not be shared (more than
    one sync line), else None. Used before anyone signs."""
    from .changes import size_problem as changes_size
    return changes_size(statement_text, person, copy, "person_statement")


def require_kinds(kinds: Kinds, st: Statement) -> None:
    """A demo statement is valid only on a copy whose kinds file has the `[signed]` table, the
    kinds and links it writes, their fields, and lists each kind and link as signed. A copy made
    before the demo's kinds existed is refused here, in one plain line, before anyone is asked for
    a passkey; it must be made again to take them (`docs/kinds.md`)."""
    if _is_rights_kind(st):
        from . import rights
        return rights.require_kinds(kinds, st)
    if _is_event_kind(st):
        from . import event
        return event.require_kinds(kinds, st)
    what = "demo steps" if isinstance(st, DemoSteps) else "a demo run"
    if not kinds.signed_kinds:
        raise DemoError(f"this copy's kinds file has no [signed] table, so it cannot take {what}")
    key = WHAT_STEPS if isinstance(st, DemoSteps) else WHAT_RUN
    for k in NEEDED_KINDS[key]:
        if k not in kinds.fields:
            raise DemoError(f"this copy's kinds have no {k}, so it cannot take {what}; make the "
                            "copy again with the team's current kinds file (docs/kinds.md)")
        for field in NEEDED_FIELDS.get(k, ()):
            if field not in kinds.fields[k]:
                raise DemoError(f"this copy's kinds have no {field} on a {k}, so it cannot take "
                                f"{what}; make the copy again with the team's current kinds "
                                "file (docs/kinds.md)")
    for k in ("Demo", "DemoStep", "Run"):
        if k in NEEDED_KINDS[key] and k not in kinds.signed_kinds:
            raise DemoError(f"this copy's kinds do not list {k} as signed, so it cannot take {what}")
    for link, a, b in NEEDED_LINKS[key]:
        if (a, b) not in kinds.links.get(link, frozenset()):
            raise DemoError(f"this copy's kinds allow no {link} from {a} to {b}, so it cannot take "
                            f"{what}; make the copy again with the team's current kinds "
                            "file (docs/kinds.md)")
        if (link, a, b) not in kinds.signed_links:
            raise DemoError(f"this copy's kinds do not list {link} from {a} to {b} as signed, "
                            f"so it cannot take {what}")


@dataclass(frozen=True)
class StepFact:
    """What the graph says about an existing DemoStep named in a statement."""
    title: str | None
    parts: frozenset[str]  # the Choices it SHOWS
    ideas: frozenset[str]  # the ideas of the Demos it is STEP_OF


@dataclass(frozen=True)
class DemoFacts:
    """What a copy's graph says about the items a demo statement names (`Store.demo_facts`)."""

    kind_of: Mapping[str, str | None]  # every id the statement names -> its kind, None if free
    # a statement of steps only
    replaced_idea: str | None = None  # the Idea the replaced Demo is OF
    # the Choices live under some Version of the idea, current or not (a version never changes
    # after it arrives, so this only grows: arrival order cannot change the answer)
    live_parts: frozenset[str] = frozenset()
    steps: Mapping[str, StepFact] | None = None  # each existing DemoStep named


CURRENT_DEMOS = (
    "MATCH (d:Demo)-[:OF]->(:Idea {id: $i}) "
    "WHERE NOT EXISTS { MATCH (:Demo)-[:REPLACES]->(d) } RETURN d.id AS id, d.at AS at")


def pick_current(rows) -> str | None:
    """The id among the rows (each with `id` and `at`, the answer of `CURRENT_DEMOS`) that is the
    idea's current demo: the newest `at`, a tie going to the larger id (compared as text); None
    when there are no rows. The one rule `current_demo` and the reads share."""
    rows = list(rows)
    if not rows:
        return None
    return max(rows, key=lambda r: (r["at"] or "", r["id"]))["id"]


def current_demo(conn, idea: str) -> str | None:
    """The id of the idea's current Demo, or None when it has none: the Demo that no Demo
    replaces. Demos can fork (two copies each replaced the same Demo while apart), so when
    several are left the one with the newest `at` wins, ties broken by the larger id. Every copy
    holding the same records picks the same one (`docs/demo.md`). `conn` is a Relate connection."""
    return pick_current(conn.execute(CURRENT_DEMOS, {"i": idea}).fetchall())


def ids_named(st: Statement) -> list[str]:
    """Every id a statement names, once each."""
    if _is_rights_kind(st):
        from . import rights
        return rights.ids_named(st)
    if _is_event_kind(st):
        from . import event
        return event.ids_named(st)
    if isinstance(st, DemoRun):
        return [st.run, st.step]
    out = [st.demo, st.idea, *(e.id for e in st.steps), *(p for e in st.steps for p in e.parts)]
    if st.replaces:
        out.append(st.replaces)
    return list(dict.fromkeys(out))


def check_facts(st: Statement, facts: DemoFacts, copy_name: str) -> None:
    """Check a statement against this copy's graph; `DemoError` says the first problem."""
    if _is_rights_kind(st):
        from . import rights
        return rights.check_facts(st, facts, copy_name)
    if _is_event_kind(st):
        from . import event
        return event.check_facts(st, facts, copy_name)
    kind_of = facts.kind_of
    if st.copy != copy_name:
        raise DemoError(f"the statement is for copy {st.copy}, not {copy_name}")
    if isinstance(st, DemoRun):
        _new_id("Run", st.run, copy_name, "the new run's id")
        if kind_of.get(st.run) is not None:
            raise DemoError(f"id {st.run} is already taken")
        if kind_of.get(st.step) != "DemoStep":
            raise DemoError(f"there is no demo step {st.step} here")
        return
    _new_id("Demo", st.demo, copy_name, "the new demo's id")
    if kind_of.get(st.demo) is not None:
        raise DemoError(f"id {st.demo} is already taken")
    if kind_of.get(st.idea) != "Idea":
        raise DemoError(f"there is no idea {st.idea} here")
    if st.replaces:
        if kind_of.get(st.replaces) != "Demo":
            raise DemoError(f"there is no demo {st.replaces} here to replace")
        if facts.replaced_idea != st.idea:
            raise DemoError(f"demo {st.replaces} is not a demo of idea {st.idea}")
    existing = facts.steps or {}
    for e in st.steps:
        kind = kind_of.get(e.id)
        if kind is None:
            _new_id("DemoStep", e.id, copy_name, "a new step's id")
            for part in e.parts:
                if kind_of.get(part) != "Choice":
                    raise DemoError(f"there is no part {part} here for step {e.id} to show")
                if part not in facts.live_parts:
                    raise DemoError(f"part {part} is not live under any version of idea "
                                    f"{st.idea}, so new step {e.id} cannot show it")
        elif kind == "DemoStep":
            known = existing.get(e.id)
            if known is None or known.title != e.text or known.parts != frozenset(e.parts):
                raise DemoError(f"step {e.id} already exists with other words or other parts; "
                                "a step already made is listed unchanged, or given a new id")
            if st.idea not in known.ideas:
                raise DemoError(f"step {e.id} belongs to a demo of another idea")
        else:
            raise DemoError(f"id {e.id} is already taken")
