"""Open questions, drafting: `ask`, `offer` and `pick` (docs/questions.md, docs/app-writes.md). Each builds an unsigned
change of mind on the current version of an idea, keeps every top-level part of it, checks it exactly as
`POST /api/drafts` does and saves it as `DIR/drafts/<version id>.json`, where a person confirms it with
`/api/drafts/<id>/challenge` and `/sign` (or the desktop app), unchanged.

Two checks are made only here, never on arrival, because two laptops may do them at the same moment (docs/changes.md):
offering an option to a question that already has a pick, and picking a question that already has a pick. A switched-off
laptop refuses everything here with one line.
"""

import json
import sys
from pathlib import Path

from . import actions, changes, sorting, switches
from .changes import ChangeError
from .store import Store

OFF = "questions are switched off on this laptop: switches.json"
BODY_KEYS = {"ask", "offer", "pick", "sentence", "reason", "idea"}
SPEC_KEYS = {"ask": {"title", "under", "options", "from_raised"}, "offer": {"question", "options"},
             "pick": {"question", "option", "as", "under", "rested_on", "best_call"}}

CURRENT = (
    "MATCH (v:Version)-[:OF]->(i:Idea) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(v) } "
    "RETURN v.id AS version, i.id AS idea ORDER BY idea, version")
QUESTION_IDEA = (
    "MATCH (v:Version)-[:ASKS]->(:Question {id: $q}) MATCH (v)-[:OF]->(i:Idea) RETURN DISTINCT i.id AS idea ORDER BY idea")
QUESTION = (
    "MATCH (q:Question {id: $q}) OPTIONAL MATCH (q)-[:ASKED_UNDER]->(c:Choice) "
    "RETURN q.title AS title, c.id AS part ORDER BY part")
RAISE = (
    "MATCH (r:Raised {id: $r}) OPTIONAL MATCH (q:Question)-[:ASKED_FROM]->(r) "
    "RETURN r.id AS id, q.id AS question, q.title AS title ORDER BY question")
QUESTION_OPTIONS = (
    "MATCH (o:Option)-[:OPTION_OF]->(:Question {id: $q}) RETURN o.id AS id, o.title AS title ORDER BY id")
QUESTION_PICKS = (
    "MATCH (p:Pick)-[:PICK_OF]->(:Question {id: $q}) OPTIONAL MATCH (p)-[:PICKED]->(o:Option) "
    "RETURN p.id AS id, o.title AS option ORDER BY id")


class Asked(ChangeError):
    """A question was asked from that raise already (the page answers 409, not 422)."""


def _rows(conn, statement: str, params: dict | None = None) -> list[dict]:
    return sorting.run(conn, statement, params or {})


def _raise(conn, raised: str) -> None:
    """The drafting-only check for asking from a raise: it is here, and no question was asked from it."""
    rows = _rows(conn, RAISE, {"r": raised})
    if not rows:
        raise ChangeError(f"there is no raise {raised} here to ask a question from")
    if rows[0]["question"]:
        raise Asked(f"the question {_quoted(rows[0]['title'])} was asked from that raise already")


def _quoted(title) -> str:
    return "'" + str(title) + "'"


def _text(value, what: str, default: str | None = None) -> str:
    if value is None and default is not None:
        return default
    if not isinstance(value, str):
        raise ChangeError(f"{what} must be text")
    return value


def _titles(value, what: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ChangeError(f"{what} must be a list of text")
    return value


def _question(conn, question: str) -> dict:
    """The question's title, its part and its state in this copy's graph; ChangeError when it is not here."""
    rows = _rows(conn, QUESTION, {"q": question})
    if not rows:
        raise ChangeError(f"there is no question {question} here")
    return {"id": question, "title": rows[0]["title"], "part": rows[0]["part"],
            "options": {r["id"]: r["title"] for r in _rows(conn, QUESTION_OPTIONS, {"q": question})},
            "picks": _rows(conn, QUESTION_PICKS, {"q": question})}


def _unpicked(q: dict) -> None:
    """The drafting-only check: a question that has a pick takes no option and no second pick."""
    if q["picks"]:
        raise ChangeError(f"the question {_quoted(q['title'])} was picked already ({_quoted(q['picks'][0]['option'])}); "
                          "a settled question is not opened again, ask a new question instead")


def _current(conn, idea: str, question: str = "") -> tuple[str, str]:
    """The idea and its one current version. With no idea given, the question's idea, else the one idea there is.
    An idea and a question that belongs to another idea are refused."""
    if question:
        found = [r["idea"] for r in _rows(conn, QUESTION_IDEA, {"q": question})]
        if idea and found and idea not in found:
            raise ChangeError(f"the question {question} belongs to the idea {found[0]}, not to the idea {idea}")
        if not idea:
            idea = found[0] if found else ""
    rows = _rows(conn, CURRENT)
    if idea:
        rows = [r for r in rows if r["idea"] == idea]
        if not rows:
            raise ChangeError(f"the idea {idea} has no current version here, so there is nothing to ask a question on")
    elif not rows:
        raise ChangeError("there is no plan yet: make the first change, then ask the question")
    ideas = sorted({r["idea"] for r in rows})
    if len(ideas) > 1:
        raise ChangeError("there is more than one idea here; say which one the question is for")
    if len(rows) > 1:
        raise ChangeError(f"the idea {ideas[0]} has {len(rows)} current versions (a fork): settle which one is "
                          "the plan before asking or picking")
    return ideas[0], rows[0]["version"]


def draft(conn, copy, person: str, spec: dict) -> tuple[str, str]:
    """Build and check one unsigned statement; returns `(version id, text)`. `spec` has exactly one of `ask`, `offer`
    and `pick`, with `sentence`, `reason` and `idea`. `ChangeError` says the first problem in plain words. `conn` is
    anything `Store` and `sorting.run` read through."""
    changes.require_kinds(copy.kinds)
    kind = next(k for k in ("ask", "offer", "pick") if k in spec)
    body = spec[kind]
    reason = _text(spec.get("reason"), "the reason", "")
    if not reason.strip():
        raise ChangeError("give the reason for the change")
    name = copy.name
    store = Store(conn, copy.kinds)
    asks, options, picks, rested_on, adds, asked_from = [], [], [], [], [], []
    if kind == "ask":
        title = _text(body.get("title"), "the question's title")
        titles = _titles(body.get("options", []), "options")
        under = _text(body.get("under"), "the part", "")
        raised = _text(body.get("from_raised"), "from_raised", "")
        if body.get("from_raised") is not None and not raised:
            raise ChangeError("from_raised must name a raise")
        if raised:
            _raise(conn, raised)
        if not title.strip():
            raise ChangeError("give the question a title")
        if not 2 <= len(titles) <= 12:
            raise ChangeError(f"a question needs 2 to 12 options; this one has {len(titles)}")
        idea, replaces = _current(conn, _text(spec.get("idea"), "the idea", ""))
        qid = actions.new_item_id("Question", name)
        asks = [(qid, under, title)]
        asked_from = [(qid, raised)] if raised else []
        options = [(actions.new_item_id("Option", name), qid, t) for t in titles]
        sentence = _text(spec.get("sentence"), "the sentence", f"Open question: {title}")
    elif kind == "offer":
        question = _text(body.get("question"), "the question")
        titles = _titles(body.get("options", []), "options")
        if not titles:
            raise ChangeError("give at least one option to offer")
        q = _question(conn, question)
        _unpicked(q)
        if len(q["options"]) + len(titles) > 12:
            raise ChangeError(f"the question {_quoted(q['title'])} has {len(q['options'])} options; at most 12")
        idea, replaces = _current(conn, _text(spec.get("idea"), "the idea", ""), question)
        options = [(actions.new_item_id("Option", name), question, t) for t in titles]
        sentence = _text(spec.get("sentence"), "the sentence", f"More options for: {q['title']}")
    else:
        question = _text(body.get("question"), "the question")
        option = _text(body.get("option"), "the option")
        notes = list(dict.fromkeys(_titles(body.get("rested_on", []), "rested_on")))
        best = body.get("best_call", False)
        if not isinstance(best, bool):
            raise ChangeError("best_call must be true or false")
        if bool(notes) == best:
            raise ChangeError("say what the pick rests on: one or more research notes, or that it is the team's "
                              "best call, not both and not neither")
        q = _question(conn, question)
        _unpicked(q)
        if option not in q["options"]:
            raise ChangeError(f"{option} is not an option of the question {_quoted(q['title'])}")
        idea, replaces = _current(conn, _text(spec.get("idea"), "the idea", ""), question)
        stays = store.top_choices(replaces)
        as_title = _text(body.get("as"), "the new part's title", q["options"][option])
        under = body.get("under")
        if under is None:
            under = q["part"] if q["part"] in stays else ""
        parent = _text(under, "the part", "") or None
        part = actions.new_item_id("Choice", name)
        adds = [(part, parent, as_title)]   # no parent: the new version, named below
        picks = [(question, option, part, "best call" if best else "evidence")]
        rested_on = [(question, n) for n in notes]
        sentence = _text(spec.get("sentence"), "the sentence", f"{q['options'][option]}: picked for {q['title']}")
    version = actions.new_item_id("Version", name)
    stays = store.top_choices(replaces)
    adds = [(a, p or version, t) for a, p, t in adds]
    text = changes.build_statement(person, name, version, idea, sentence, reason, replaces, stays, (), adds,
                                   asks=asks, options=options, picks=picks, rested_on=rested_on,
                                   asked_from=asked_from)
    st = changes.parse_statement(text)
    changes.require_fields(st, copy.kinds)
    changes.check_facts(st, store.change_facts(st), name)
    if (big := changes.size_problem(text, person, name)) is not None:
        raise ChangeError(big)
    return version, text


def _save(root, version: str, text: str) -> Path:
    """`DIR/drafts/<version>.json`, as `POST /api/drafts` saves a change draft."""
    folder = Path(root) / "drafts"
    folder.mkdir(exist_ok=True)
    path = folder / f"{version}.json"
    with open(path, "x", encoding="utf-8") as f:
        f.write(json.dumps({"statement": text}, indent=2) + "\n")
    return path


def page_draft(writes, body: dict) -> tuple[int, dict]:
    """`POST /api/questions/drafts`: saves one unsigned question statement (ask, offer or pick) as a draft. 409 when
    the switch is off, 422 with the plain reason for anything the checks refuse."""
    from .appwrites import WriteError, _Plain
    from .pagedata import PageDataError
    if not switches.on("questions", writes.root):
        raise WriteError(409, OFF)
    person = writes._need_person()
    if not isinstance(body, dict):
        raise WriteError(422, "the body must be an object")
    unknown = sorted(set(body) - BODY_KEYS)
    if unknown:
        raise WriteError(422, f"unknown field {unknown[0]!r}; the fields are " + ", ".join(sorted(BODY_KEYS)))
    kinds = [k for k in ("ask", "offer", "pick") if k in body]
    if len(kinds) != 1:
        raise WriteError(422, "give exactly one of ask, offer and pick")
    inner = body[kinds[0]]
    if not isinstance(inner, dict):
        raise WriteError(422, f"{kinds[0]} must be an object")
    extra = sorted(set(inner) - SPEC_KEYS[kinds[0]])
    if extra:
        raise WriteError(422, f"unknown field {extra[0]!r} in {kinds[0]}; the fields are "
                              + ", ".join(sorted(SPEC_KEYS[kinds[0]])))
    try:
        version, text = writes.data._read(lambda: draft(_Plain(writes.data.conn), writes.copy, person, body))
    except Asked as e:
        raise WriteError(409, str(e)) from None
    except ChangeError as e:
        raise WriteError(422, str(e)) from None
    except PageDataError as e:
        raise WriteError(503, f"the read-only server could not answer: {e}") from None
    try:
        _save(writes.root, version, text)
    except FileExistsError:
        raise WriteError(409, "that draft already exists; try again") from None
    except OSError:
        raise WriteError(500, "the draft could not be written to the drafts folder") from None
    return 201, {"ok": True, "id": version, "statement": text}


# ---- the commands: `python -m gatekeeper.questions ask|offer|pick` ----------------------------------

def _parser(sub: str):
    import argparse
    import importlib
    CliError = importlib.import_module(".cli", __package__).CliError  # by name, as in questionstate.cli

    class Parser(argparse.ArgumentParser):
        def error(self, message):
            raise CliError(message)

    p = Parser(prog=f"python -m gatekeeper.questions {sub}", add_help=True)
    p.add_argument("dir")
    p.add_argument("--person", required=True)
    p.add_argument("--sentence")
    p.add_argument("--reason", required=True)
    p.add_argument("--idea")
    if sub == "ask":
        p.add_argument("--title", required=True)
        p.add_argument("--option", action="append", default=[])
        p.add_argument("--under")
        p.add_argument("--from-raised")
    elif sub == "offer":
        p.add_argument("--question", required=True)
        p.add_argument("--option", action="append", default=[])
    else:
        p.add_argument("--question", required=True)
        p.add_argument("--option", required=True)
        p.add_argument("--as", dest="as_title")
        p.add_argument("--under")
        p.add_argument("--rested-on", action="append", default=[])
        p.add_argument("--best-call", action="store_true")
    return p


def cli(sub: str, argv: list[str]) -> int:
    """`questions ask|offer|pick`: writes the unsigned draft and prints it; returns the exit code."""
    import importlib
    CliError = importlib.import_module(".cli", __package__).CliError  # by name, as in questionstate.cli
    from .slips import HELPER_NAME
    from .copy import Copy, CopyError
    try:
        args = _parser(sub).parse_args(argv)
        if not switches.on("questions", args.dir):
            raise CliError(OFF)
        if not HELPER_NAME.fullmatch(args.person):
            raise CliError(f"bad person name {args.person!r}")
        spec = {"reason": args.reason}
        if args.sentence is not None:
            spec["sentence"] = args.sentence
        if args.idea:
            spec["idea"] = args.idea
        if sub == "ask":
            spec["ask"] = {"title": args.title, "options": args.option, **({"under": args.under} if args.under else {}),
                          **({"from_raised": args.from_raised} if args.from_raised else {})}
        elif sub == "offer":
            spec["offer"] = {"question": args.question, "options": args.option}
        else:
            spec["pick"] = {"question": args.question, "option": args.option, "rested_on": args.rested_on,
                            "best_call": args.best_call,
                            **({"as": args.as_title} if args.as_title else {}),
                            **({"under": args.under} if args.under is not None else {})}
        import relate
        try:
            copy = Copy.open(args.dir)
        except CopyError as e:
            raise CliError(str(e)) from None
        try:
            conn = relate.connect(str(copy.graph_dir), read_only=True)
        except Exception as e:
            raise CliError(f"cannot read the graph of {copy.name} ({type(e).__name__}); "
                           "is something else using it?") from None
        try:
            version, text = draft(conn, copy, args.person, spec)
        except ChangeError as e:
            raise CliError(str(e)) from None
        except relate.Error as e:
            raise CliError(f"cannot read the graph of {copy.name} ({type(e).__name__})") from None
        finally:
            conn.close()
        path = _save(copy.root, version, text)
    except CliError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"draft written to {path} (a person confirms it in the app; nothing is confirmed here)")
    print("the exact text a person confirms:")
    print(text)
    return 0
