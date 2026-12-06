"""Open questions in a signed change of mind: the four optional keys `asks`, `options`, `picks` and
`rested_on` (`docs/changes.md`), and the command `python -m gatekeeper.questions`.

A question is asked, given options and picked only inside a person's signed change, so every
helper hears each through the path a change already takes. This module reads and checks the four
keys' entries, works out a pick's id, checks the copy's kinds and graph, and gives the Cypher of
what one change writes (`cypher.statements_for_change` appends it). Nothing here talks to Relate
except through the statements it returns, and nothing checks a signature.

Every check reads only the statement and the items its signed `seen` makes wait for, so two copies
that pick or offer while apart end with the same graph. Two things are checked only when drafting
(`questiondraft`): offering an option to a question that already has a pick, and picking a question
that already has a pick.
"""

import hashlib
import sys
from dataclasses import dataclass

from . import changes
from .changes import ChangeError, MAX_ITEMS
from .kinds import Kinds
from .schema import ITEM_ID

MAX_TITLE = 200  # characters in the title of a question or an option
MIN_OPTIONS = 2  # options a question asked in a statement must have in the same statement
MAX_OPTIONS = 12  # options one question gets in one statement
MAX_NOTES = 20  # notes one evidence pick rests on
RESTED = ("evidence", "best call")
KEYS = ("asks", "options", "picks", "rested_on", "asked_from")


@dataclass(frozen=True)
class Ask:
    """A question this change asks: its new id, the part it is about ("" for the whole product)
    and its title."""
    id: str
    part: str
    title: str


@dataclass(frozen=True)
class Offer:
    """An option this change adds: its new id, its question and its title."""
    id: str
    question: str
    title: str


@dataclass(frozen=True)
class Pick:
    """A pick this change makes: the question, the option picked, the new part the option joins
    the plan as, and what the pick rested on (`evidence` or `best call`)."""
    question: str
    option: str
    part: str
    rested: str


@dataclass(frozen=True)
class Rest:
    """One research note a pick rests on."""
    question: str
    note: str


@dataclass(frozen=True)
class From:
    """The raise a question this change asks was asked from (a helper's `Raised` item)."""
    question: str
    raised: str


def ask_text(a: Ask) -> str:
    return f"{a.id}|{a.part}|{a.title}"


def offer_text(o: Offer) -> str:
    return f"{o.id}|{o.question}|{o.title}"


def pick_text(p: Pick) -> str:
    return f"{p.question}|{p.option}|{p.part}|{p.rested}"


def rest_text(r: Rest) -> str:
    return f"{r.question}|{r.note}"


def from_text(f: From) -> str:
    return f"{f.question}|{f.raised}"


def pick_item_id(copy: str, version: str, question: str) -> str:
    """The id of the Pick a change makes for a question: `pick-<copy>-` and the first 16 hex of the
    sha256 of `"<version id>|<question id>"`. Worked out, never chosen, so every copy makes the same."""
    return f"pick-{copy}-" + hashlib.sha256(f"{version}|{question}".encode("utf-8")).hexdigest()[:16]


def raised_item_id(copy_name: str, agent_id: str, version_id: str) -> str:
    """One raise per helper per version (it comes with the say-back): the id is worked out from both,
    as `hooks.said_item_id` does for the line."""
    joined = "\n".join((agent_id, version_id)).encode("utf-8", "surrogatepass")
    return f"raised-{copy_name}-{hashlib.sha256(joined).hexdigest()[:16]}"


def has_keys(st) -> bool:
    """Whether a statement carries any of the four keys."""
    return bool(st.asks or st.options or st.picks or st.rested_on or st.asked_from)


def asked_under(st) -> bool:
    """Whether a question in the statement is about a part (so the graph check needs the live parts)."""
    return any(a.part for a in st.asks)


def notes_named(st) -> tuple[str, ...]:
    """The helper-made items the keys point at, once each: the research notes the picks rest on and the
    raises the questions were asked from."""
    return tuple(dict.fromkeys([*(r.note for r in st.rested_on), *(f.raised for f in st.asked_from)]))


def ids_named(st) -> list[str]:
    """Every id the four keys name, once each."""
    out = [*(a.id for a in st.asks), *(a.part for a in st.asks if a.part),
           *(o.id for o in st.options), *(o.question for o in st.options),
           *(p.question for p in st.picks), *(p.option for p in st.picks), *(p.part for p in st.picks),
           *(r.note for r in st.rested_on), *(f.raised for f in st.asked_from)]
    return list(dict.fromkeys(out))


# ---- reading the entries ---------------------------------------------------------------------

def _list(raw, key: str) -> list[str] | None:
    """The entries of a key: None when the key is left out; a key that is present holds 1 to 200
    entries, written sorted and not twice."""
    if raw is None:
        return None
    if (not isinstance(raw, list) or not raw or len(raw) > MAX_ITEMS
            or not all(isinstance(e, str) for e in raw)):
        raise ChangeError(f"{key} is a list of 1 to {MAX_ITEMS} entries, or left out")
    if raw != sorted(raw):
        raise ChangeError(f"{key} is written sorted")
    if len(set(raw)) != len(raw):
        raise ChangeError(f"{key} lists an entry twice")
    return raw


def _id(value: str, key: str) -> str:
    if not ITEM_ID.fullmatch(value):
        raise ChangeError(f"{key} holds {value!r}, which is not a valid id")
    return value


def _title(value: str, what: str) -> str:
    changes._plain(value, what)
    if not value.strip():
        raise ChangeError(f"{what} is empty")
    if len(value) > MAX_TITLE:
        raise ChangeError(f"{what} is too long (at most {MAX_TITLE} characters)")
    return value


def parse_keys(d: dict) -> tuple[tuple[Ask, ...], tuple[Offer, ...], tuple[Pick, ...], tuple[Rest, ...],
                                 tuple[From, ...]]:
    """The five keys of a statement's object, each `()` when left out. Reads each entry alone;
    `check_statement` checks them against each other and the rest of the statement."""
    asks: list[Ask] = []
    for e in _list(d.get("asks"), "asks") or []:
        parts = e.split("|", 2)
        if len(parts) != 3:
            raise ChangeError("each ask is <question id>|<part id or nothing>|<title>")
        _id(parts[0], "asks")
        if parts[1]:
            _id(parts[1], "asks")
        asks.append(Ask(parts[0], parts[1], _title(parts[2], f"the title of question {parts[0]}")))
    options: list[Offer] = []
    for e in _list(d.get("options"), "options") or []:
        parts = e.split("|", 2)
        if len(parts) != 3:
            raise ChangeError("each option is <option id>|<question id>|<title>")
        _id(parts[0], "options")
        _id(parts[1], "options")
        options.append(Offer(parts[0], parts[1], _title(parts[2], f"the title of option {parts[0]}")))
    picks: list[Pick] = []
    for e in _list(d.get("picks"), "picks") or []:
        parts = e.split("|")
        if len(parts) != 4:
            raise ChangeError("each pick is <question id>|<option id>|<part id>|<evidence or best call>")
        for p in parts[:3]:
            _id(p, "picks")
        if parts[3] not in RESTED:
            raise ChangeError("a pick rested on 'evidence' or on 'best call', nothing else")
        picks.append(Pick(*parts))
    rested: list[Rest] = []
    for e in _list(d.get("rested_on"), "rested_on") or []:
        parts = e.split("|")
        if len(parts) != 2:
            raise ChangeError("each rested_on is <question id>|<research note id>")
        rested.append(Rest(_id(parts[0], "rested_on"), _id(parts[1], "rested_on")))
    froms: list[From] = []
    for e in _list(d.get("asked_from"), "asked_from") or []:
        parts = e.split("|")
        if len(parts) != 2:
            raise ChangeError("each asked_from is <question id>|<raised id>")
        froms.append(From(_id(parts[0], "asked_from"), _id(parts[1], "asked_from")))
    return tuple(asks), tuple(options), tuple(picks), tuple(rested), tuple(froms)


def _check_new_id(kind: str, item_id: str, copy: str) -> None:
    changes._new_id(kind, item_id, copy, f"a new {kind.lower()}'s id")


def check_statement(st) -> None:
    """The checks that need only the statement: ids new to this copy, no id for two things,
    options and picks fitting the questions, parts and notes they name. `ChangeError` says the
    first problem."""
    if not has_keys(st):
        return
    for a in st.asks:
        _check_new_id("Question", a.id, st.copy)
    for o in st.options:
        _check_new_id("Option", o.id, st.copy)
    named = [st.version, st.idea, *st.stays, *st.goes, *(c.id for c in st.adds),
             *([st.replaces] if st.replaces else []),
             *(a.id for a in st.asks), *(o.id for o in st.options)]
    if len(set(named)) != len(named):
        raise ChangeError("the statement uses one id for two things")
    asked = {a.id for a in st.asks}
    offered = {o.id for o in st.options}
    count: dict[str, int] = {}
    for o in st.options:
        count[o.question] = count.get(o.question, 0) + 1
    for q, n in count.items():
        if n > MAX_OPTIONS:
            raise ChangeError(f"question {q} gets {n} options in one change, at most {MAX_OPTIONS}")
    for a in st.asks:
        if count.get(a.id, 0) < MIN_OPTIONS:
            raise ChangeError(f"question {a.id} is asked with fewer than {MIN_OPTIONS} options in "
                              "the same change")
    new_parts = {c.id for c in st.adds}
    picked: set[str] = set()
    parts_used: set[str] = set()
    for p in st.picks:
        if p.question in asked:
            raise ChangeError(f"question {p.question} is asked in this change, so it cannot be "
                              "picked in it")
        if p.option in offered:
            raise ChangeError(f"option {p.option} is offered in this change, so it cannot be "
                              "picked in it")
        if p.part not in new_parts:
            raise ChangeError(f"the part {p.part} a pick makes is not a new part of this change")
        if p.question in picked:
            raise ChangeError(f"question {p.question} is picked twice in one change")
        if p.part in parts_used:
            raise ChangeError(f"part {p.part} is made for two picks")
        picked.add(p.question)
        parts_used.add(p.part)
    from_of: set[str] = set()
    for f in st.asked_from:
        if f.question not in asked:
            raise ChangeError(f"asked_from names question {f.question}, which this change does not ask")
        if f.question in from_of:
            raise ChangeError(f"question {f.question} is asked from two raises")
        from_of.add(f.question)
    notes: dict[str, int] = {}
    for r in st.rested_on:
        pick = next((p for p in st.picks if p.question == r.question), None)
        if pick is None:
            raise ChangeError(f"rested_on names question {r.question}, which this change does "
                              "not pick")
        if pick.rested != "evidence":
            raise ChangeError(f"the pick of question {r.question} was the team's best call, so it "
                              "rests on no notes")
        notes[r.question] = notes.get(r.question, 0) + 1
    for p in st.picks:
        n = notes.get(p.question, 0)
        if p.rested == "evidence" and n == 0:
            raise ChangeError(f"the pick of question {p.question} rested on evidence, so it names "
                              "at least one research note")
        if n > MAX_NOTES:
            raise ChangeError(f"the pick of question {p.question} rests on {n} notes, at most "
                              f"{MAX_NOTES}")


# ---- the copy's kinds ------------------------------------------------------------------------

def require_kinds(st, kinds: Kinds) -> None:
    """A statement that asks, offers, picks or rests a pick on notes is valid only on a copy whose
    kinds hold what each key writes; the line names the first thing missing, before anyone is asked
    to confirm."""
    if not has_keys(st):
        return
    need: list[tuple[bool, str, list[str], list[tuple[str, str, str]]]] = [
        (bool(st.asks), "asks one", ["Question"],
         [("ASKS", "Version", "Question")] + ([("ASKED_UNDER", "Question", "Choice")] if asked_under(st) else [])),
        (bool(st.options), "offers an option", ["Question", "Option"],
         [("OPTION_OF", "Option", "Question"), ("OFFERS_OPTION", "Version", "Option")]),
        (bool(st.picks), "picks", ["Question", "Option", "Pick"],
         [("PICKS", "Version", "Pick"), ("PICK_OF", "Pick", "Question"), ("PICKED", "Pick", "Option"),
          ("BECAME", "Pick", "Choice")]),
        (bool(st.rested_on), "rests a pick on notes", ["Question", "Option", "Pick", "ResearchNote"],
         [("RESTED_ON", "Pick", "ResearchNote")]),
        (bool(st.asked_from), "asks from a helper's raise", ["Question", "Raised"],
         [("ASKED_FROM", "Question", "Raised")]),
    ]
    for used, verb, kind_names, links in need:
        if not used:
            continue
        for k in kind_names:
            if k not in kinds.fields:
                raise ChangeError(f"this copy's kinds have no {k}, so it takes no change that "
                                  f"{verb}; take the newer kinds file")
        for link, a, b in links:
            if (a, b) not in kinds.links.get(link, frozenset()):
                raise ChangeError(f"this copy's kinds allow no {link} from {a} to {b}, so it takes "
                                  f"no change that {verb}; take the newer kinds file")


# ---- the copy's graph ------------------------------------------------------------------------

def check_facts(st, facts, live: set[str]) -> None:
    """Check the four keys against this copy's graph (`changes.ChangeFacts`; `live` is the parts
    live under the new version). Only items a signed `seen` makes wait are read, never a pick or an
    offer made meanwhile on another copy. `ChangeError` says the first problem."""
    if not has_keys(st):
        return
    kind_of = facts.kind_of
    asked = {a.id for a in st.asks}
    for a in st.asks:
        if kind_of.get(a.id) is not None:
            raise ChangeError(f"id {a.id} is already taken")
        if a.part and a.part not in live:
            if kind_of.get(a.part) != "Choice":
                raise ChangeError(f"there is no part {a.part} here for the question to be about")
            raise ChangeError(f"part {a.part} is not in this version (it is dropped, or was never "
                              "part of it), so a question cannot be about it")
    for o in st.options:
        if kind_of.get(o.id) is not None:
            raise ChangeError(f"id {o.id} is already taken")
        if o.question not in asked and kind_of.get(o.question) != "Question":
            raise ChangeError(f"there is no question {o.question} here to offer an option to")
    for p in st.picks:
        if kind_of.get(p.question) != "Question":
            raise ChangeError(f"there is no question {p.question} here to pick")
        if kind_of.get(p.option) != "Option" or facts.option_of.get(p.option) != p.question:
            raise ChangeError(f"{p.option} is not an option of question {p.question}")
    for r in st.rested_on:
        if kind_of.get(r.note) is None and r.note in facts.refused_notes:
            continue  # a helper's note this copy refused is not a reason to hold a person's pick
        if kind_of.get(r.note) != "ResearchNote":
            raise ChangeError(f"{r.note} is not a research note here, so a pick cannot rest on it")
    for f in st.asked_from:
        if kind_of.get(f.raised) is None and f.raised in facts.refused_notes:
            continue  # a helper's raise this copy refused is not a reason to hold a person's question
        if kind_of.get(f.raised) != "Raised":
            raise ChangeError(f"{f.raised} is not a raise here, so a question cannot be asked from it")


# ---- what one change writes ------------------------------------------------------------------

def statements_for(st, person: str, at: str, kinds: Kinds,
                   notes: set[str] | None = None) -> list[tuple[str, dict, int]]:
    """The statements that write a change's questions, options and picks, as
    `cypher.statements_for_change` gives them: `(statement, parameters, items and links it must
    create)`. Each Question and Option has `title` and `at` (the record's time), each Pick `at` and
    `rested`; RESTED_ON goes to the notes this copy holds (`notes`; all when None)."""
    from .cypher import _kind, _link  # cypher reads changes, which reads this module only late
    out: list[tuple[str, dict, int]] = []

    def item(k: str, item_id: str, fields: dict) -> None:
        out.append((f"CREATE (n:{_kind(k, kinds)} {{id: $id, created_by: $by}}) SET n += $fields",
                    {"id": item_id, "by": person, "fields": fields}, 1))

    def link(name: str, a: str, a_id: str, b: str, b_id: str) -> None:
        out.append((f"MATCH (a:{_kind(a, kinds)} {{id: $from_id}}), (b:{_kind(b, kinds)} {{id: $to_id}}) "
                    f"CREATE (a)-[r:{_link(name, kinds)}]->(b)",
                    {"from_id": a_id, "to_id": b_id}, 1))

    for a in sorted(st.asks, key=lambda a: a.id):
        item("Question", a.id, {"title": a.title, "at": at})
        link("ASKS", "Version", st.version, "Question", a.id)
        if a.part:
            link("ASKED_UNDER", "Question", a.id, "Choice", a.part)
    for o in sorted(st.options, key=lambda o: o.id):
        item("Option", o.id, {"title": o.title, "at": at})
        link("OPTION_OF", "Option", o.id, "Question", o.question)
        link("OFFERS_OPTION", "Version", st.version, "Option", o.id)
    for p in sorted(st.picks, key=lambda p: p.question):
        pid = pick_item_id(st.copy, st.version, p.question)
        item("Pick", pid, {"at": at, "rested": p.rested})
        link("PICKS", "Version", st.version, "Pick", pid)
        link("PICK_OF", "Pick", pid, "Question", p.question)
        link("PICKED", "Pick", pid, "Option", p.option)
        link("BECAME", "Pick", pid, "Choice", p.part)
        for r in sorted(r.note for r in st.rested_on if r.question == p.question):
            if notes is None or r in notes:
                link("RESTED_ON", "Pick", pid, "ResearchNote", r)
    for f in sorted(st.asked_from, key=lambda f: f.question):
        if notes is None or f.raised in notes:
            link("ASKED_FROM", "Question", f.question, "Raised", f.raised)
    return out


# ---- the command -----------------------------------------------------------------------------

USAGE = ("usage: python -m gatekeeper.questions "
         "{show,ask,offer,pick,build,branches} ... (run a subcommand with --help)")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(USAGE)
        return 0 if argv else 1
    sub, rest = argv[0], argv[1:]
    if sub == "show":
        from . import questionstate
        return questionstate.cli(rest)
    if sub in ("ask", "offer", "pick"):
        from . import questiondraft
        return questiondraft.cli(sub, rest)
    if sub in ("build", "branches"):
        from . import questionbranches
        return questionbranches.cli(sub, rest)
    print(f"error: {sub!r} is not a questions command; {USAGE}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
