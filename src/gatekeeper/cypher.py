"""Turns one checked action into parameterized Cypher statements (one for a single action, a list
for a change of mind or another person's statement).

Names (kinds, fields, link types) are checked against the schema and put into the
statement in backticks; every value goes in the parameters, never in the text.
Nothing here talks to Relate.
"""

from . import actions
from .actions import (AT_FIELD, Action, AddIfAbsent, AddItem, AddLink, EditField, Facts,
                       InvalidAction, RemoveItem, RemoveLink)
from .changes import BASED_ON_NO_KINDS, Statement, stored_drop_reasons, stored_part_notes
from . import event as event_mod
from . import questions
from .demo import DemoRun, DemoSteps, order_text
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


def statements_for_change(st: Statement, person: str, person_id: str, at: str,
                          kinds: Kinds, notes: set[str] | None = None) -> list[tuple[str, dict, int]]:
    """The statements that write one change of mind, in order, each as `(statement,
    parameters, items and links it must create)`. The caller runs them in one transaction.
    Names go in backticks after the kinds file's own check; every value is a parameter. `notes` are
    the cited research notes this copy holds (all of them when None); BASED_ON is written to those
    only, since a note this copy refused is not there to link."""
    kind = {k: _kind(k, kinds) for k in ("Idea", "Version", "Choice", "Person")}
    out: list[tuple[str, dict, int]] = []

    def item(k: str, item_id: str, fields: dict) -> None:
        out.append((f"CREATE (n:{kind[k]} {{id: $id, created_by: $by}}) SET n += $fields",
                    {"id": item_id, "by": person, "fields": fields}, 1))

    def link(name: str, a: str, a_id: str, b: str, b_id: str) -> None:
        out.append((f"MATCH (a:{kind[a]} {{id: $from_id}}), (b:{kind[b]} {{id: $to_id}}) "
                    f"CREATE (a)-[r:{_link(name, kinds)}]->(b)",
                    {"from_id": a_id, "to_id": b_id}, 1))

    if st.idea_title is not None:
        item("Idea", st.idea, {"title": st.idea_title})
    fields = {"sentence": st.sentence, "reason": st.reason, "at": at}
    for name, value in (("product", st.product), ("part_notes", stored_part_notes(st)),
                        ("drop_reasons", stored_drop_reasons(st))):
        if value is not None:
            if name not in kinds.fields["Version"]:
                raise InvalidAction(f"this copy's kinds have no {name} on a Version, so it "
                                    "takes no change that carries one (docs/kinds.md)")
            fields[name] = value
    item("Version", st.version, fields)
    link("OF", "Version", st.version, "Idea", st.idea)
    if st.replaces:
        link("REPLACES", "Version", st.version, "Version", st.replaces)
    for cid in sorted(st.stays):
        link("PART_OF", "Choice", cid, "Version", st.version)
    for cid in sorted(st.goes):
        link("DROPS", "Version", st.version, "Choice", cid)
    kinds_of = {st.version: "Version", **{c: "Choice" for c in st.stays},
                **{a.id: "Choice" for a in st.adds}}
    for a in st.adds:
        item("Choice", a.id, {"title": a.title})
        link("PART_OF", "Choice", a.id, kinds_of[a.parent], a.parent)
    if st.needs and ("Choice", "Choice") not in kinds.links.get("NEEDS", frozenset()):
        raise InvalidAction("this copy's kinds allow no NEEDS from Choice to Choice, so it takes "
                            "no change that carries needs (docs/kinds.md)")
    for n in sorted(st.needs, key=lambda n: (n.part, n.needs)):
        # MERGE, not CREATE: a pair that is a NEEDS link already is accepted and adds nothing, so
        # the order two copies' records arrive in cannot change their graphs
        out.append((f"MATCH (a:{kind['Choice']} {{id: $from_id}}), (b:{kind['Choice']} {{id: $to_id}}) "
                    f"MERGE (a)-[r:{_link('NEEDS', kinds)}]->(b)",
                    {"from_id": n.part, "to_id": n.needs}, 0))
    if st.based_on:
        if "ResearchNote" not in kinds.fields or ("Version", "ResearchNote") not in kinds.links.get(
                "BASED_ON", frozenset()):
            raise InvalidAction(BASED_ON_NO_KINDS)
        note_kind = _kind("ResearchNote", kinds)
        for note in sorted(st.based_on):
            if notes is not None and note not in notes:
                continue
            out.append((f"MATCH (a:{kind['Version']} {{id: $from_id}}), (b:{note_kind} {{id: $to_id}}) "
                        f"CREATE (a)-[r:{_link('BASED_ON', kinds)}]->(b)",
                        {"from_id": st.version, "to_id": note}, 1))
    out.extend(questions.statements_for(st, person, at, kinds, notes))
    out.append((f"MERGE (p:{kind['Person']} {{id: $id}}) SET p.name = $name",
                {"id": person_id, "name": person}, 0))
    link("SIGNED_BY", "Version", st.version, "Person", person_id)
    return out


def statements_for_demo_steps(st: DemoSteps, new_steps: set[str], person_id: str, at: str,
                              kinds: Kinds) -> list[tuple[str, dict, int]]:
    """The statements that write one demo's steps, as `statements_for_change` gives them: the
    Demo, its links, each new DemoStep with a SHOWS link to each part it shows, a STEP_OF link from
    every listed step (new and reused) to the Demo, the Person and SIGNED_BY. `new_steps` are the
    listed steps that do not exist yet; a reused one is only linked."""
    kind = {k: _kind(k, kinds) for k in ("Idea", "Demo", "DemoStep", "Choice", "Person")}
    out: list[tuple[str, dict, int]] = []

    def item(k: str, item_id: str, fields: dict) -> None:
        out.append((f"CREATE (n:{kind[k]} {{id: $id, created_by: $by}}) SET n += $fields",
                    {"id": item_id, "by": st.person, "fields": fields}, 1))

    def link(name: str, a: str, a_id: str, b: str, b_id: str) -> None:
        out.append((f"MATCH (a:{kind[a]} {{id: $from_id}}), (b:{kind[b]} {{id: $to_id}}) "
                    f"CREATE (a)-[r:{_link(name, kinds)}]->(b)",
                    {"from_id": a_id, "to_id": b_id}, 1))

    item("Demo", st.demo, {"at": at, "deadline": st.deadline, "order": order_text(st)})
    link("OF", "Demo", st.demo, "Idea", st.idea)
    if st.replaces:
        link("REPLACES", "Demo", st.demo, "Demo", st.replaces)
    for e in st.steps:
        if e.id in new_steps:
            item("DemoStep", e.id, {"title": e.text})
            for part in e.parts:
                link("SHOWS", "DemoStep", e.id, "Choice", part)
        link("STEP_OF", "DemoStep", e.id, "Demo", st.demo)
    out.append((f"MERGE (p:{kind['Person']} {{id: $id}}) SET p.name = $name",
                {"id": person_id, "name": st.person}, 0))
    link("SIGNED_BY", "Demo", st.demo, "Person", person_id)
    return out


def statements_for_demo_run(st: DemoRun, person_id: str, at: str,
                            kinds: Kinds) -> list[tuple[str, dict, int]]:
    """The statements that write one run: the Run, `OF` the step, the Person and SIGNED_BY."""
    kind = {k: _kind(k, kinds) for k in ("DemoStep", "Run", "Person")}
    return [
        (f"CREATE (n:{kind['Run']} {{id: $id, created_by: $by}}) SET n += $fields",
         {"id": st.run, "by": st.person, "fields": {"at": at}}, 1),
        (f"MATCH (a:{kind['Run']} {{id: $from_id}}), (b:{kind['DemoStep']} {{id: $to_id}}) "
         f"CREATE (a)-[r:{_link('OF', kinds)}]->(b)", {"from_id": st.run, "to_id": st.step}, 1),
        (f"MERGE (p:{kind['Person']} {{id: $id}}) SET p.name = $name",
         {"id": person_id, "name": st.person}, 0),
        (f"MATCH (a:{kind['Run']} {{id: $from_id}}), (b:{kind['Person']} {{id: $to_id}}) "
         f"CREATE (a)-[r:{_link('SIGNED_BY', kinds)}]->(b)",
         {"from_id": st.run, "to_id": person_id}, 1),
    ]


def _writer(kinds: Kinds, names: tuple[str, ...], person: str, out: list):
    """The two helpers every statement's writer uses: `item(kind, id, fields)` and
    `link(name, kind, id, kind, id)`, which append to `out`."""
    kind = {k: _kind(k, kinds) for k in names}

    def item(k: str, item_id: str, fields: dict) -> None:
        out.append((f"CREATE (n:{kind[k]} {{id: $id, created_by: $by}}) SET n += $fields",
                    {"id": item_id, "by": person, "fields": fields}, 1))

    def link(name: str, a: str, a_id: str, b: str, b_id: str) -> None:
        out.append((f"MATCH (a:{kind[a]} {{id: $from_id}}), (b:{kind[b]} {{id: $to_id}}) "
                    f"CREATE (a)-[r:{_link(name, kinds)}]->(b)",
                    {"from_id": a_id, "to_id": b_id}, 1))
    return kind, item, link


def statements_for_event(st: "event_mod.EventStatement", new_lines: set[str],
                         new_items: set[str], person_id: str, at: str,
                         kinds: Kinds) -> list[tuple[str, dict, int]]:
    """The statements that write one event, as `statements_for_change` gives them: the Event, each
    new ScoringLine and RequiredItem, a LISTED_IN link from every listed line and item (new and
    reused) to the Event, SUPERSEDES the replaced Event, the Person and RECORDED_BY. `new_lines`
    and `new_items` are the listed ones that do not exist yet; a reused one is only linked."""
    out: list[tuple[str, dict, int]] = []
    kind, item, link = _writer(
        kinds, ("Event", "ScoringLine", "RequiredItem", "Person", "LineKinds") if st.line_kinds
        else ("Event", "ScoringLine", "RequiredItem", "Person"), st.person, out)
    item("Event", st.event, {
        "at": at, "name": st.name, "deadline": st.deadline, "deadline_words": st.deadline_words,
        "sources": event_mod.sources_text(st), "line_order": event_mod.line_order_text(st),
        "item_order": event_mod.item_order_text(st)})
    if st.replaces:
        link("SUPERSEDES", "Event", st.event, "Event", st.replaces)
    for e in st.lines:
        if e.id in new_lines:
            item("ScoringLine", e.id, {"name": e.name, "points": e.points, "words": e.words,
                                       "source": e.source})
        link("LISTED_IN", "ScoringLine", e.id, "Event", st.event)
    for e in st.items:
        if e.id in new_items:
            item("RequiredItem", e.id, {"words": e.words, "source": e.source})
        link("LISTED_IN", "RequiredItem", e.id, "Event", st.event)
    out.append((f"MERGE (p:{kind['Person']} {{id: $id}}) SET p.name = $name",
                {"id": person_id, "name": st.person}, 0))
    link("RECORDED_BY", "Event", st.event, "Person", person_id)
    if st.line_kinds:
        tags = event_mod.line_kinds_id(st.event)
        item("LineKinds", tags, {"at": at, "line_kinds": event_mod.line_kinds_text(st)})
        link("TAGS", "LineKinds", tags, "Event", st.event)
    return out


def statements_for_answers(st: "event_mod.AnswersStatement", things: dict[str, str],
                           targets: dict[str, str], person_id: str, at: str,
                           kinds: Kinds) -> list[tuple[str, dict, int]]:
    """The statements that write one answers list: the Answers, ANSWERS_IDEA and ANSWERS_EVENT,
    SUPERSEDES the replaced list, one Mark per mark (an id every copy derives the same way) linked
    MARK_IN the list, MARK_THING to its part or step and MARK_TARGET to its line or item, the
    Person and RECORDED_BY. `things` and `targets` give the kind of each id a mark names."""
    out: list[tuple[str, dict, int]] = []
    kind, item, link = _writer(
        kinds, ("Idea", "Event", "Answers", "Mark", "Person", "Choice", "DemoStep",
                "ScoringLine", "RequiredItem"), st.person, out)
    item("Answers", st.answers, {"at": at})
    link("ANSWERS_IDEA", "Answers", st.answers, "Idea", st.idea)
    link("ANSWERS_EVENT", "Answers", st.answers, "Event", st.event)
    if st.replaces:
        link("SUPERSEDES", "Answers", st.answers, "Answers", st.replaces)
    for thing, target in st.marks:
        mark = event_mod.mark_id(st.answers, thing, target)
        item("Mark", mark, {"at": at})
        link("MARK_IN", "Mark", mark, "Answers", st.answers)
        link("MARK_THING", "Mark", mark, things[thing], thing)
        link("MARK_TARGET", "Mark", mark, targets[target], target)
    out.append((f"MERGE (p:{kind['Person']} {{id: $id}}) SET p.name = $name",
                {"id": person_id, "name": st.person}, 0))
    link("RECORDED_BY", "Answers", st.answers, "Person", person_id)
    return out


def statements_for_overturn(st: "event_mod.OverturnStatement", person_id: str, at: str,
                            kinds: Kinds, absent: bool = False) -> list[tuple[str, dict, int]]:
    """The statements that write one overturn: the Overturn, OVERTURNS its target, the Person and
    RECORDED_BY. `absent` is a target this copy refused on arrival: the overturn never waits on it,
    and no link is written to what is not there."""
    out: list[tuple[str, dict, int]] = []
    target = st.target_kind
    kind, item, link = _writer(kinds, ("Overturn", "Person") + (() if absent else (target,)),
                               st.person, out)
    item("Overturn", st.overturn, {"at": at, "words": st.words})
    if not absent:
        link("OVERTURNS", "Overturn", st.overturn, target, st.target)
    out.append((f"MERGE (p:{kind['Person']} {{id: $id}}) SET p.name = $name",
                {"id": person_id, "name": st.person}, 0))
    link("RECORDED_BY", "Overturn", st.overturn, "Person", person_id)
    return out


def statements_for_listing(st: "event_mod.ListingStatement", person_id: str, at: str,
                           kinds: Kinds) -> list[tuple[str, dict, int]]:
    """The statements that write one listing: the Agent (name and program), its Work, TOOK, SERVES the
    part, the Person and LISTED_BY."""
    out: list[tuple[str, dict, int]] = []
    kind, item, link = _writer(kinds, ("Agent", "Work", "Choice", "Person"), st.person, out)
    item("Agent", st.agent, {"name": st.name, "tool": st.program})
    item("Work", st.work, {"title": st.title, "at": at})
    link("TOOK", "Agent", st.agent, "Work", st.work)
    link("SERVES", "Work", st.work, "Choice", st.part)
    out.append((f"MERGE (p:{kind['Person']} {{id: $id}}) SET p.name = $name",
                {"id": person_id, "name": st.person}, 0))
    link("LISTED_BY", "Agent", st.agent, "Person", person_id)
    return out


def statements_for_ending(st: "event_mod.EndingStatement", person_id: str, at: str,
                          kinds: Kinds) -> list[tuple[str, dict, int]]:
    """The statements that write the ending of a listing: the Person and the signed link ENDED_BY from the
    listed Agent to that Person. Nothing is written as from the helper."""
    out: list[tuple[str, dict, int]] = []
    kind, item, link = _writer(kinds, ("Agent", "Person"), st.person, out)
    out.append((f"MERGE (p:{kind['Person']} {{id: $id}}) SET p.name = $name",
                {"id": person_id, "name": st.person}, 0))
    link("ENDED_BY", "Agent", st.agent, "Person", person_id)
    return out


def statements_for_judgment(st: "event_mod.JudgmentStatement", person_id: str, at: str,
                            kinds: Kinds, absent: frozenset[str] = frozenset()
                            ) -> list[tuple[str, dict, int]]:
    """The statements that write one judgment: the Judgment, JUDGES the scoring line, WEIGHED each
    note of its evidence, ANSWERS the card it answers, SUPERSEDES the replaced judgment, the
    Person and RECORDED_BY. `absent` are the named notes and card this copy refused on arrival: a
    judgment never waits on them, and no link is written to what is not there."""
    out: list[tuple[str, dict, int]] = []
    names = ("Judgment", "ScoringLine", "ResearchNote", "Person") \
        + (("Card",) if st.card and st.card not in absent else ())
    kind, item, link = _writer(kinds, names, st.person, out)
    item("Judgment", st.judgment, {"at": at, "answer": st.answer, "words": st.words})
    link("JUDGES", "Judgment", st.judgment, "ScoringLine", st.line)
    for note in st.evidence:
        if note not in absent:
            link("WEIGHED", "Judgment", st.judgment, "ResearchNote", note)
    if st.card and st.card not in absent:
        link("ANSWERS", "Judgment", st.judgment, "Card", st.card)
    if st.replaces:
        link("SUPERSEDES", "Judgment", st.judgment, "Judgment", st.replaces)
    out.append((f"MERGE (p:{kind['Person']} {{id: $id}}) SET p.name = $name",
                {"id": person_id, "name": st.person}, 0))
    link("RECORDED_BY", "Judgment", st.judgment, "Person", person_id)
    return out
