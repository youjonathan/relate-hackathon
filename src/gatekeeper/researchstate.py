"""The research notes, read from the graph (docs/research.md, "Reading the notes"): each note with who
added it, what it supports, contradicts or is about, which signed changes cite it and the two flags
(a part it supports was dropped, a newer note replaces it).

Read-only, as `eventstate.py` is, and through the same `Reader`: any Relate connection (an embedded
read-only one, or the page server's `ReadOnlyConnection`), the same plain-dict answers for the
command, `./try` and the page, and each read is named in `QUERIES` with its Cypher. Every read starts
with `MATCH`. A copy whose kinds have no ResearchNote answers `kinds: false` and an empty list and
runs no read.

A part counts as dropped when it is not live under any current version of its idea, as the sorting
means it (`sorting.live_choices`, which uses `sorting.LIVE_STEP`).
"""

import json
import re
from pathlib import Path

from . import demo, event, eventstate, eventtext, hooks, sorting
from .demostate import Reader

STANCES = ("supports", "contradicts", "concerns")
KIND_ORDER = ("ScoringLine", "Choice", "Version", "Idea")

NOTES = (
    "MATCH (n:ResearchNote) OPTIONAL MATCH (a)-[:NOTED]->(n) OPTIONAL MATCH (a)-[:WORKS_FOR]->(p:Person) "
    "RETURN n.id AS id, n.title AS title, n.summary AS summary, n.address AS address, n.sha256 AS sha256, "
    "n.read AS read, n.at AS at, a.id AS adder, labels(a)[0] AS adder_kind, a.name AS adder_name, "
    "a.tool AS tool, p.name AS person ORDER BY id, adder")

LINKS = (
    "MATCH (n:ResearchNote)-[r:SUPPORTS|CONTRADICTS|CONCERNS]->(t) "
    "RETURN n.id AS note, type(r) AS stance, t.id AS id, labels(t)[0] AS kind, "
    "coalesce(t.name, t.title, t.sentence, t.id) AS name ORDER BY note, stance, id")

CITED_BY = (
    "MATCH (v:Version)-[:BASED_ON]->(n:ResearchNote) OPTIONAL MATCH (v)-[:SIGNED_BY]->(s:Person) "
    "RETURN n.id AS note, v.id AS version, s.name AS signer, v.at AS at, v.sentence AS sentence "
    "ORDER BY note, at, version")

REPLACED = (
    "MATCH (m:ResearchNote)-[:REPLACES]->(o:ResearchNote) "
    "RETURN o.id AS older, m.id AS newer, m.title AS title, m.read AS read, m.at AS at "
    "ORDER BY older, at, newer")

# who cut a part that is not live: the part or the part it is nested under that a version drops,
# nearest first
CUT_OF = (
    "MATCH q = (c:Choice)-[:PART_OF*0..]->(d:Choice) WHERE c.id IN $ids "
    "MATCH (v:Version)-[:DROPS]->(d) OPTIONAL MATCH (v)-[:SIGNED_BY]->(s:Person) "
    "RETURN c.id AS part, d.id AS cut_part, d.title AS cut_title, length(q) AS distance, "
    "v.id AS version, v.at AS at, s.name AS signer ORDER BY part, distance, at, version")

# the crew's runs (docs/crew.md): each with its idea, the version researched and who started it
RUNS = (
    "MATCH (r:ResearchRun) OPTIONAL MATCH (r)-[:RUN_OF]->(i:Idea) OPTIONAL MATCH (r)-[:RUN_OF]->(v:Version) "
    "OPTIONAL MATCH (r)-[:STARTED_BY]->(p:Person) "
    "RETURN r.id AS id, r.at AS at, r.rules AS rules, r.jobs AS jobs, i.id AS idea, v.id AS version, "
    "p.name AS started_by ORDER BY at DESC, id")

RUN_NOTES = (
    "MATCH (n:ResearchNote)-[:FOUND_IN]->(r:ResearchRun) RETURN r.id AS run, n.id AS note ORDER BY run, note")

REPORTS = (
    "MATCH (x:ResearchReport)-[:REPORTS_ON]->(r:ResearchRun) "
    "RETURN x.id AS id, x.at AS at, x.stopped_by AS stopped_by, x.text AS text, x.suggestions AS suggestions, "
    "x.marks AS marks, r.id AS run ORDER BY run, at, id")

# the shelf's reads (private, as the scorecard's are, so `web/queries.json` is unchanged): the reports with the talk turn each was asked in, their
# prose, who follows up and compares what, the quotes and the readings
_SHELF_REPORTS = (
    "MATCH (x:ResearchReport) OPTIONAL MATCH (x)-[:ASKED_IN]->(t:TalkTurn) "
    "RETURN x.id AS id, x.at AS at, x.text AS text, t.id AS turn, t.by AS asked_by, t.asked AS asked_words ORDER BY at DESC, id")
_SHELF_WRITINGS = (
    "MATCH (w:ReportWriting)-[:WRITES_UP]->(x:ResearchReport) "
    "RETURN x.id AS report, w.id AS id, w.at AS at, w.title AS title, w.short AS short ORDER BY report, at, id")
_SHELF_SECTIONS = (
    "MATCH (s:ReportSection)-[:PART_OF]->(w:ReportWriting) "
    "RETURN w.id AS writing, s.id AS id, s.order AS ord, s.heading AS heading, s.text AS text ORDER BY writing, id")
_SHELF_FOLLOWS = "MATCH (x:ResearchReport)-[:FOLLOWS_UP]->(p:ResearchReport) RETURN x.id AS id, p.id AS parent ORDER BY id, parent"
_SHELF_COMPARES = "MATCH (x:ResearchReport)-[:COMPARES]->(p:ResearchReport) RETURN x.id AS id, p.id AS target ORDER BY id, target"
_SHELF_QUOTES = (
    "MATCH (q:Quote)-[:QUOTES]->(s:ReportSection) OPTIONAL MATCH (q)-[:QUOTED_IN]->(t:TalkTurn) "
    "RETURN q.id AS id, q.by AS by, q.text AS text, q.start AS start, q.end AS end, q.words AS words, q.at AS at, "
    "s.id AS section, t.id AS turn ORDER BY at, id")
_SHELF_READINGS = (
    "MATCH (r:Reading)-[:READS]->(x:ResearchReport) "
    "RETURN r.id AS id, r.by AS by, r.at AS at, r.until AS until, x.id AS report ORDER BY at, id")

# the names of what a report points at: parts, demo steps, scoring lines and required items
PARTS = "MATCH (c:Choice) WHERE c.id IN $ids RETURN c.id AS id, labels(c)[0] AS kind, c.title AS name"
STEPS = "MATCH (s:DemoStep) WHERE s.id IN $ids RETURN s.id AS id, labels(s)[0] AS kind, s.title AS name"
LINES = "MATCH (l:ScoringLine) WHERE l.id IN $ids RETURN l.id AS id, labels(l)[0] AS kind, l.name AS name"
ITEMS = "MATCH (i:RequiredItem) WHERE i.id IN $ids RETURN i.id AS id, labels(i)[0] AS kind, i.words AS name"

# the scorecard's reads, private so that `web/queries.json` (the web page's copy of the module-level Cypher) is unchanged: the tags of the current
# event's lines, the helpers' Checks and Cards, and the people's Judgments
_LINE_TAGS = (
    "MATCH (k:LineKinds)-[:TAGS]->(e:Event {id: $e}) RETURN k.line_kinds AS text, k.at AS at ORDER BY at DESC")

_CHECKS = (
    "MATCH (c:Check)-[:CHECKS]->(l:ScoringLine) OPTIONAL MATCH (c)-[:CHECKED_IN]->(:ResearchRun)-[:STARTED_BY]->(p:Person) "
    "RETURN c.id AS id, l.id AS line, c.given AS given, c.found AS found, c.proof AS proof, c.at AS at, "
    "p.name AS by ORDER BY line, at DESC, id DESC")

_CARDS = (
    "MATCH (c:Card)-[:ASKS_ABOUT]->(l:ScoringLine) "
    "RETURN c.id AS id, l.id AS line, c.question AS question, c.at AS at ORDER BY line, at DESC, id DESC")

_JUDGMENTS = (
    "MATCH (j:Judgment)-[:JUDGES]->(l:ScoringLine) OPTIONAL MATCH (j)-[:RECORDED_BY]->(p:Person) "
    "RETURN j.id AS id, l.id AS line, j.answer AS answer, j.words AS words, j.at AS at, p.name AS by "
    "ORDER BY line, at DESC, id DESC")

_SUPERSEDED = "MATCH (:Judgment)-[:SUPERSEDES]->(o:Judgment) RETURN o.id AS id ORDER BY id"

_WEIGHED = (
    "MATCH (j:Judgment)-[:WEIGHED]->(n:ResearchNote) RETURN j.id AS judgment, n.id AS note, n.title AS title "
    "ORDER BY judgment, note")

# name and Cypher of each read, in the order the command, `./try` and the page print them; the
# sorting's own question for which parts are live comes before the scorecard's reads
QUERIES = [
    {"name": "the notes, with who added each", "cypher": NOTES},
    {"name": "what each note supports, contradicts or is about", "cypher": LINKS},
    {"name": "the changes that cite a note", "cypher": CITED_BY},
    {"name": "which note replaces which", "cypher": REPLACED},
    {"name": "who dropped a part a note links to", "cypher": CUT_OF},
    {"name": "the crew's runs", "cypher": RUNS},
    {"name": "the notes each run found", "cypher": RUN_NOTES},
    {"name": "the crew's reports", "cypher": REPORTS},
    {"name": "the shelf's reports, with the talk turn each was asked in", "cypher": _SHELF_REPORTS},
    {"name": "the prose of each report", "cypher": _SHELF_WRITINGS},
    {"name": "the sections of each report's prose", "cypher": _SHELF_SECTIONS},
    {"name": "which report follows up which", "cypher": _SHELF_FOLLOWS},
    {"name": "which report compares which", "cypher": _SHELF_COMPARES},
    {"name": "the passages people quoted", "cypher": _SHELF_QUOTES},
    {"name": "who has had a report open", "cypher": _SHELF_READINGS},
    {"name": "the current versions of every idea", "cypher": sorting.CURRENT_VERSIONS},
    {"name": "the parts live under a version, one link at a time", "cypher": sorting.LIVE_STEP},
    {"name": "how the event's scoring lines are tagged", "cypher": _LINE_TAGS},
    {"name": "what the AI checked, with its proof", "cypher": _CHECKS},
    {"name": "the questions the AI asked", "cypher": _CARDS},
    {"name": "the people's answers to those questions", "cypher": _JUDGMENTS},
    {"name": "which answers a newer answer replaces", "cypher": _SUPERSEDED},
    {"name": "the notes each answer weighed", "cypher": _WEIGHED},
]


def kinds_have_notes(kinds) -> bool:
    """True when the kinds file has ResearchNote, NOTED, the three stances, REPLACES between notes
    and BASED_ON from a Version: everything the reads below ask about."""
    links = kinds.links
    return ("ResearchNote" in kinds.fields
            and ("Agent", "ResearchNote") in links.get("NOTED", ())
            and all(("ResearchNote", "Choice") in links.get(s, ()) for s in ("SUPPORTS", "CONTRADICTS", "CONCERNS"))
            and ("ResearchNote", "ResearchNote") in links.get("REPLACES", ())
            and ("Version", "ResearchNote") in links.get("BASED_ON", ()))


def page_saved(root, sha) -> bool:
    """True when `sources/<sha>.txt` is in the copy folder and is the page that hash names."""
    if not re.fullmatch(r"[0-9a-f]{64}", sha or ""):
        return False
    try:
        text = (Path(root) / "sources" / f"{sha}.txt").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False
    return eventtext.sha256_text(text) == sha


def _added_by(r: dict) -> dict | None:
    if r["adder"] is None:
        return None
    if r["adder_kind"] == "Person":
        return {"kind": "person", "id": r["adder"], "name": r["adder_name"], "tool": None, "person": None}
    return {"kind": "helper", "id": r["adder"], "name": r["adder_name"], "tool": r["tool"], "person": r["person"]}


def _dropped_words(name: str, cut: dict | None, part: str) -> str:
    if cut is None:
        return f"{name}, which this note supports, is no longer part of the idea."
    who = f" by {hooks.person_name(cut['signer'])}" if cut["signer"] else ""
    nested = "" if cut["cut_part"] == part else f" with {cut['cut_title'] or cut['cut_part']}"
    return f"{name}, which this note supports, was dropped{nested}{who}."


def flag_words(flag: dict) -> str:
    """A flag's words with its time put back, in UTC as the record holds it, for the command and `./try`
    (the screens put the time in as the person's own time of day)."""
    if not flag.get("at"):
        return flag["words"]
    return f"{flag['words'][:-1]} at {flag['at']}." if flag["words"].endswith(".") else f"{flag['words']} at {flag['at']}"


def read_notes(conn, kinds) -> dict:
    """`{"kinds": bool, "notes": [...]}`: the notes newest `at` first, each as `GET /api/research`
    gives it, without `saved` (the page and the command add it from the laptop's `sources/` folder).
    `conn` is a Relate connection or a `Reader`."""
    if not kinds_have_notes(kinds):
        return {"kinds": False, "notes": []}
    reader = conn if isinstance(conn, Reader) else Reader(conn)
    rows: dict[str, dict] = {}
    for r in reader(NOTES):
        rows.setdefault(r["id"], r)  # a note two adders name keeps the first
    links: dict[str, list[dict]] = {}
    for r in reader(LINKS):
        links.setdefault(r["note"], []).append(
            {"id": r["id"], "kind": r["kind"], "name": r["name"], "stance": r["stance"].lower(), "dropped": False})
    parts = sorted({link["id"] for ls in links.values() for link in ls if link["kind"] == "Choice"})
    cuts: dict[str, list[dict]] = {}
    if parts:
        live = {c["id"] for c in sorting.live_choices(reader)}
        gone = [p for p in parts if p not in live]
        for link in (link for ls in links.values() for link in ls if link["kind"] == "Choice"):
            link["dropped"] = link["id"] in gone
        for c in reader(CUT_OF, {"ids": gone}) if gone else []:
            cuts.setdefault(c["part"], []).append(c)
    cited: dict[str, list[dict]] = {}
    for r in reader(CITED_BY):
        cited.setdefault(r["note"], []).append(
            {"version": r["version"], "signer": r["signer"], "at": r["at"], "sentence": r["sentence"]})
    older_of: dict[str, str] = {}
    newer_of: dict[str, dict] = {}
    for r in reader(REPLACED):  # oldest note's replacers, so the last row of a note is its newest replacer
        older_of.setdefault(r["newer"], r["older"])
        newer_of[r["older"]] = {"id": r["newer"], "title": r["title"], "read": r["read"]}
    notes = []
    for n in rows.values():
        mine = sorted(links.get(n["id"], []), key=lambda link: (
            STANCES.index(link["stance"]), KIND_ORDER.index(link["kind"]) if link["kind"] in KIND_ORDER else 9,
            link["id"]))
        flags = []   # each flag: its kind, its words without any time, and `at`, the time the words refer to (UTC, or None)
        for link in mine:
            if link["dropped"] and link["stance"] == "supports":
                found = cuts.get(link["id"], [])
                cut = min(found, key=lambda c: (c["distance"], c["at"] or "", c["version"])) if found else None
                flags.append({"kind": "part-dropped", "words": _dropped_words(link["name"], cut, link["id"]),
                              "at": cut["at"] if cut and cut["at"] else None})
        newer = newer_of.get(n["id"])
        if newer:
            flags.append({"kind": "source-replaced",
                          "words": f'Read again on {newer["read"]}: replaced by "{newer["title"]}".',
                          "at": None})
        notes.append({"id": n["id"], "title": n["title"], "summary": n["summary"], "address": n["address"],
                      "sha256": n["sha256"], "read": n["read"], "at": n["at"], "added_by": _added_by(n),
                      "links": mine, "cited_by": cited.get(n["id"], []), "replaces": older_of.get(n["id"]),
                      "replaced_by": newer, "flags": flags})
    notes.sort(key=lambda n: (n["at"] or "", n["id"]), reverse=True)
    return {"kinds": True, "notes": notes}


def kinds_have_runs(kinds) -> bool:
    """True when the kinds file has the crew's run and report kinds and their links."""
    links = kinds.links
    return ("ResearchRun" in kinds.fields and "ResearchReport" in kinds.fields
            and ("ResearchRun", "Idea") in links.get("RUN_OF", ())
            and ("ResearchRun", "Version") in links.get("RUN_OF", ())
            and ("ResearchRun", "Person") in links.get("STARTED_BY", ())
            and ("ResearchNote", "ResearchRun") in links.get("FOUND_IN", ())
            and ("ResearchReport", "ResearchRun") in links.get("REPORTS_ON", ()))


def _json_list(text) -> list:
    try:
        found = json.loads(text) if isinstance(text, str) else []
    except ValueError:
        return []
    return found if isinstance(found, list) else []


def _json_dict(text) -> dict:
    try:
        found = json.loads(text) if isinstance(text, str) else {}
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _ids(value) -> list[str]:
    return [x for x in value if isinstance(x, str)] if isinstance(value, list) else []


JOB_TOPICS = {   # what each crew job looks into, in the words a person reads (stand-in words (picks page))
    "rules": "the event's rules and its judges",  # stand-in words (picks page)
    "field": "the other entries and the ideas nobody took",  # stand-in words (picks page)
    "problem": "what people say about the problem",  # stand-in words (picks page)
    "review-1": "the strongest case against the idea",  # stand-in words (picks page)
    "review-2": "a second, separate case against the idea",  # stand-in words (picks page)
    "judge": "how the scoring lines would go",  # stand-in words (picks page)
}


def job_topic(name) -> str:
    """What the crew job `name` looks into, never its internal name."""
    return JOB_TOPICS.get(name, "the idea")  # stand-in words (picks page)


def read_runs(conn, kinds, notes: list[dict]) -> list[dict]:
    """The crew's runs newest first, as the stored record gives them, without what only this laptop knows
    (`running`, `here`, `cost_usd`, `round` and the jobs' live states: `pagedata` adds those from the
    laptop's state file). Each run: id, at, idea (id), version (id), started_by (name), rules, jobs (name
    and checklist items, nothing done), notes (how many notes are FOUND_IN it) and report (or None, with
    its suggestions' parts and notes as `{id, title}` and its marks' things and targets as `{id, kind, name}`).
    `notes` is `read_notes`'s list, for the titles. A copy whose kinds have no crew kinds answers []."""
    if not kinds_have_runs(kinds):
        return []
    reader = conn if isinstance(conn, Reader) else Reader(conn)
    found: dict[str, int] = {}
    for r in reader(RUN_NOTES):
        found[r["run"]] = found.get(r["run"], 0) + 1
    reports: dict[str, dict] = {}
    for r in reader(REPORTS):   # a run's newest report
        reports[r["run"]] = r
    titles = {n["id"]: n["title"] for n in notes}
    sug_of = {run: [s for s in _json_list(r["suggestions"]) if isinstance(s, dict)] for run, r in reports.items()}
    mark_of = {run: [m for m in _json_list(r["marks"]) if isinstance(m, dict)] for run, r in reports.items()}
    part_ids = sorted({i for ss in sug_of.values() for s in ss for i in _ids(s.get("goes"))})
    mark_ids = sorted({m[k] for ms in mark_of.values() for m in ms for k in ("thing", "target") if isinstance(m.get(k), str)})
    parts = {r["id"]: r["name"] for r in reader(PARTS, {"ids": part_ids})} if part_ids else {}
    things: dict[str, dict] = {}
    if mark_ids:
        for statement in (PARTS, STEPS, LINES, ITEMS):
            for r in reader(statement, {"ids": mark_ids}):
                things.setdefault(r["id"], {"id": r["id"], "kind": r["kind"], "name": r["name"]})

    def thing(id_):
        return things.get(id_) or {"id": id_, "kind": None, "name": id_}

    out = []
    for r in reader(RUNS):
        rules = _json_dict(r["rules"])
        jobs = [{"name": j["job"], "topic": job_topic(j["job"]), "status": None, "checklist": [{"item": str(i), "done": False} for i in _ids(j.get("checklist"))]}
                for j in _json_list(r["jobs"]) if isinstance(j, dict) and isinstance(j.get("job"), str)]
        report = reports.get(r["id"])
        if report is not None:
            report = {"id": report["id"], "at": report["at"], "stopped_by": report["stopped_by"], "text": report["text"],
                      "suggestions": [{"sentence": s.get("sentence", ""), "reason": s.get("reason", ""),
                                       "goes": [{"id": i, "title": parts.get(i) or i} for i in _ids(s.get("goes"))],
                                       "based_on": [{"id": i, "title": titles.get(i) or i} for i in _ids(s.get("based_on"))]}
                                      for s in sug_of[r["id"]]],
                      "marks": [{"thing": thing(m["thing"]), "target": thing(m["target"]), "why": m.get("why", "")}
                                for m in mark_of[r["id"]] if isinstance(m.get("thing"), str) and isinstance(m.get("target"), str)]}
        out.append({"id": r["id"], "at": r["at"], "idea": r["idea"], "version": r["version"], "started_by": r["started_by"],
                    "rules": {"minutes": rules.get("minutes"), "cap_usd": rules.get("cap_usd"), "rounds": rules.get("rounds"),
                              "saturation": rules.get("saturation_rounds"), "model": rules.get("model")},
                    "jobs": jobs, "notes": found.get(r["id"], 0), "report": report})
    return out


def based_on(notes: list[dict], version_id: str) -> list[dict]:
    """The notes a signed change cites, as the change's page shows them."""
    return [{"id": n["id"], "title": n["title"], "summary": n["summary"], "address": n["address"],
             "read": n["read"], "flags": n["flags"]}
            for n in notes if any(c["version"] == version_id for c in n["cited_by"])]


def linked_by_helpers(notes: list[dict], version_id: str) -> list[dict]:
    """The notes linked to a version with SUPPORTS, CONTRADICTS or CONCERNS (a helper's claim)."""
    out = []
    for n in notes:
        for link in n["links"]:
            if link["kind"] == "Version" and link["id"] == version_id:
                out.append({"id": n["id"], "title": n["title"],
                            "added_by": (n["added_by"] or {}).get("name"), "stance": link["stance"]})
    return out


# the words `./try` and the command use for what a note links to
LINK_WORDS = {"Choice": "part", "ScoringLine": "scoring line", "Version": "change", "Idea": "idea"}


def note_lines(n: dict) -> list[str]:
    """One note as plain lines, for the command and `./try`."""
    out = [f'"{n["title"]}" ({n["id"]})', f"  {n['summary']}"]
    src = [n["address"]] if n["address"] else []
    src.append(f"read {n['read']}")
    if n["sha256"]:
        src.append(f"fingerprint {n['sha256'][:12]}")
        src.append("page saved on this laptop" if n.get("saved") else "page not on this laptop")
    out.append("  source: " + ", ".join(src))
    a = n["added_by"]
    if a is None:
        out.append("  added by: nobody the record names")
    elif a["kind"] == "person":
        out.append(f"  added by: {a['name']} (a person)")
    else:
        out.append(f"  added by: {a['name']}" + (f", {a['person']}'s helper" if a["person"] else ""))
    for link in n["links"]:
        out.append(f"  {link['stance']} {LINK_WORDS.get(link['kind'], link['kind'])} \"{link['name']}\""
                   + (" [dropped]" if link["dropped"] else ""))
    if not n["links"]:
        out.append("  linked to nothing yet")
    for c in n["cited_by"]:
        out.append(f"  cited by {c['signer'] or 'someone'} at {c['at']}: \"{c['sentence']}\" ({c['version']})")
    if n["replaces"]:
        out.append(f"  replaces: {n['replaces']}")
    if n["replaced_by"]:
        out.append(f"  replaced by: \"{n['replaced_by']['title']}\" ({n['replaced_by']['id']}), "
                   f"read {n['replaced_by']['read']}")
    out += [f"  flag: {flag_words(f)}" for f in n["flags"]]
    return out


# ---- the scorecard (docs/research.md, "The scorecard") ----------------------------------------------

TAGS = ("checkable", "judgment", "mixed")
CREW_FIELD = "crew field"    # the Agent name of the crew's `field` job: its notes are the rival entries
CREW_JUDGE = "crew judge"    # the Agent name of the crew's `judge` job: its notes on a mixed line are the facts it lists


def kinds_have_tags(kinds) -> bool:
    return "LineKinds" in kinds.fields and ("LineKinds", "Event") in kinds.links.get("TAGS", ())


def kinds_have_checks(kinds) -> bool:
    return ("Check" in kinds.fields and ("Check", "ScoringLine") in kinds.links.get("CHECKS", ())
            and ("Check", "ResearchRun") in kinds.links.get("CHECKED_IN", ()))


def kinds_have_cards(kinds) -> bool:
    return "Card" in kinds.fields and ("Card", "ScoringLine") in kinds.links.get("ASKS_ABOUT", ())


def kinds_have_judgments(kinds) -> bool:
    links = kinds.links
    return ("Judgment" in kinds.fields and ("Judgment", "ScoringLine") in links.get("JUDGES", ())
            and ("Judgment", "ResearchNote") in links.get("WEIGHED", ())
            and ("Judgment", "Judgment") in links.get("SUPERSEDES", ())
            and ("Judgment", "Person") in links.get("RECORDED_BY", ()))


def current_event_id(reader) -> str | None:
    """The id of the current Event (`demo.pick_current` over `event.CURRENT_EVENTS`), or None."""
    return demo.pick_current(reader(event.CURRENT_EVENTS))


def read_line_kinds(reader, kinds, event_id) -> dict:
    """`{line id: tag}` of an event's scoring lines, from its LineKinds item through `TAGS`; empty when the
    copy's kinds have no tags or the event has none. A tag that is not one of the three is left out. With
    `kinds` None the read is simply tried (the crew's reader holds no kinds), and a copy that cannot answer
    it has no tags."""
    if event_id is None or (kinds is not None and not kinds_have_tags(kinds)):
        return {}
    try:
        rows = list(reader(_LINE_TAGS, {"e": event_id}))
    except Exception:   # a copy whose kinds have no LineKinds cannot answer the read
        if kinds is not None:
            raise
        return {}
    for r in rows:
        try:
            pairs = json.loads(r["text"]) if isinstance(r["text"], str) else []
        except ValueError:
            continue
        return {p[0]: p[1] for p in pairs if isinstance(p, list) and len(p) == 2 and p[1] in TAGS}
    return {}


def _given(text, points=None):
    """A Check's `given` as a whole number from 0 to the line's points, or None when it is anything
    else: a helper wrote it, so no number is trusted ("99" on a 20-point line, "abc", "3.5", "-1")."""
    if not isinstance(text, str) or not text.isascii() or not text.isdigit():
        return None
    n = int(text)
    return n if isinstance(points, int) and not isinstance(points, bool) and n <= points else None


def _note_ref(n: dict, with_summary: bool = True) -> dict:
    out = {"id": n["id"], "title": n["title"]}
    if with_summary:
        out["summary"] = n["summary"]
    return out


def _is_rival(n: dict) -> bool:
    a = n["added_by"] or {}
    return a.get("name") == CREW_FIELD and a.get("tool") == "crew"


def _is_facts(n: dict) -> bool:
    a = n["added_by"] or {}
    return a.get("name") == CREW_JUDGE and a.get("tool") == "crew"


def read_scorecard(conn, kinds, notes: list[dict]) -> dict:
    """`GET /api/research`'s `scorecard` (docs/research.md): for each scoring line of the current event, its tag
    (`kind`; a line nobody tagged counts as `judgment`, `tagged` false), the newest Check (checkable lines
    only), the facts the AI listed (mixed lines only), the person's current Judgment, whether the line is
    waiting for an answer, the question to ask and the evidence. A judgment line carries no number: no
    `check`, no `facts`. `total` only when every line is checkable and has a Check. `notes` is
    `read_notes`'s list (the notes in the graph). A copy with no event answers no lines."""
    out = {"event": None, "lines": [], "total": None}
    if not ("Event" in kinds.fields and "ScoringLine" in kinds.fields):
        return out
    reader = conn if isinstance(conn, Reader) else Reader(conn)
    event_id = current_event_id(reader)
    if event_id is None:
        return out
    ev = eventstate.read_event(reader, event_id)
    tags = read_line_kinds(reader, kinds, event_id)
    ids = {ln["id"] for ln in ev["lines"]}
    checks: dict[str, dict] = {}
    if kinds_have_checks(kinds):
        for r in reader(_CHECKS):   # newest first: a line keeps its first row
            if r["line"] in ids:
                checks.setdefault(r["line"], r)
    cards: dict[str, dict] = {}
    if kinds_have_cards(kinds):
        for r in reader(_CARDS):
            if r["line"] in ids:
                cards.setdefault(r["line"], r)
    current: dict[str, dict] = {}
    each: dict[str, dict[str, dict]] = {}   # line -> person -> that person's newest Judgment that no newer one replaces
    if kinds_have_judgments(kinds):
        replaced = {r["id"] for r in reader(_SUPERSEDED)}
        weighed: dict[str, list[dict]] = {}
        for r in reader(_WEIGHED):
            weighed.setdefault(r["judgment"], []).append({"id": r["note"], "title": r["title"]})
        for r in reader(_JUDGMENTS):
            if r["line"] in ids and r["id"] not in replaced:
                current.setdefault(r["line"], {"id": r["id"], "answer": r["answer"], "words": r["words"], "by": r["by"],
                                               "at": r["at"], "evidence": weighed.get(r["id"], [])})
                each.setdefault(r["line"], {}).setdefault(r["by"] or "", {"id": r["id"], "answer": r["answer"], "words": r["words"],
                                                                         "by": r["by"], "at": r["at"]})
    on_line: dict[str, list[dict]] = {}   # the notes in the graph that link to each line, newest first
    for n in notes:
        for link in n["links"]:
            if link["kind"] == "ScoringLine" and link["id"] in ids:
                on_line.setdefault(link["id"], []).append((n, link["stance"]))
    lines = []
    for ln in ev["lines"]:
        tag = tags.get(ln["id"])
        kind = tag or "judgment"
        mine = on_line.get(ln["id"], [])
        evidence = {"for": [], "against": [], "about": [], "rivals": []}
        for n, stance in mine:
            group = "rivals" if _is_rival(n) else {"supports": "for", "contradicts": "against", "concerns": "about"}[stance]
            if not any(x["id"] == n["id"] for x in evidence[group]):
                evidence[group].append(_note_ref(n))
        card = cards.get(ln["id"])
        name = str(ln["name"] or "").lower()
        line = {"id": ln["id"], "name": ln["name"], "points": ln["points"], "words": ln["words"], "kind": kind,
                "tagged": tag is not None, "check": None, "facts": None, "card": None, "judgment": None,
                "answers": [], "waiting": False, "question": card["question"] if card and card["question"] else f"Is this actually {name}?",
                "evidence": evidence}
        if kind == "checkable":
            c = checks.get(ln["id"])
            if c:
                given = _given(c["given"], ln["points"])
                line["check"] = {"id": c["id"], "given": given, "unreadable": given is None, "found": c["found"],
                                 "proof": c["proof"], "by": CREW_JUDGE, "person": c["by"], "at": c["at"]}
        else:
            if card:
                line["card"] = {"id": card["id"], "question": card["question"], "at": card["at"]}
            j = current.get(ln["id"])
            line["judgment"] = j
            line["answers"] = sorted(each.get(ln["id"], {}).values(), key=lambda a: (a["at"] or "", a["id"]))   # each person's own, oldest first
            newest = max([n["at"] or "" for n, _ in mine], default="")   # a newer Card alone does not reopen a line
            line["waiting"] = j is None or not ((j["at"] or "") > newest)
            if kind == "mixed":
                made = [n for n, _ in mine if _is_facts(n)]
                if made:
                    n = made[0]
                    line["facts"] = {"note": n["id"], "title": n["title"], "summary": n["summary"],
                                     "by": (n["added_by"] or {}).get("name"),
                                     "person": (n["added_by"] or {}).get("person"), "at": n["at"]}
        lines.append(line)
    total = None
    if lines and all(l["kind"] == "checkable" and l["check"] and l["check"]["given"] is not None
                     and isinstance(l["points"], int) for l in lines):
        total = {"given": sum(l["check"]["given"] for l in lines), "points": sum(l["points"] for l in lines)}
    return {"event": event_id, "lines": lines, "total": total}


def scorecard_lines(card: dict) -> list[str]:
    """The scorecard as plain lines, for the command and `./try`: each line with its tag; a checkable line
    "<given> of <points>, found: ... (proof: ...)" or "not checked"; a judgment or mixed line the person's
    answer and words or "waiting for a person's answer". Never a score for a judgment line."""
    if not card["lines"]:
        return ["no scoring lines (no event is confirmed yet)"]
    out = []
    for ln in card["lines"]:
        tag = ln["kind"] + ("" if ln["tagged"] else ", not tagged")
        out.append(f"{ln['name']} [{tag}]")
        if ln["kind"] == "checkable":
            c = ln["check"]
            if c and c["given"] is not None:
                out.append(f"  {c['given']} of {ln['points']}, found: {c['found']} (proof: {c['proof']})")
            elif c:
                out.append("  a check that could not be read (no score is shown)")
            else:
                out.append("  not checked")
            continue
        if ln["kind"] == "mixed":
            f = ln["facts"]
            out.append(f"  facts the AI listed: {f['summary']}" if f else "  the AI has listed no facts yet")
        j = ln["judgment"]
        if j and not ln["waiting"]:
            out.append(f"  {hooks.person_name(j['by']) if j['by'] else 'a person'} answered {j['answer']}: {j['words']}")
        else:
            out.append("  waiting for a person's answer" + (f" (last answer: {j['answer']}, before newer notes)" if j else ""))
            out.append(f"  question: {ln['question']}")
    if card["total"]:
        out.append(f"Total: {card['total']['given']} of {card['total']['points']}")
    return out


MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


def old_title(at) -> str:
    """The title of a report with no `ReportWriting`: `Research of 9 December`, the day and month of its `at` (UTC)."""
    try:
        day, month = int(str(at)[8:10]), int(str(at)[5:7])
        if not 1 <= month <= 12 or not 1 <= day <= 31:
            raise ValueError
    except (ValueError, TypeError):
        return "Research"
    return f"Research of {day} {MONTHS[month - 1]}"  # stand-in words (picks page)


def kinds_have_shelf(kinds) -> bool:
    """True when the kinds file has the shelf's records and links (docs/research-shelf.md)."""
    links = kinds.links
    return (all(k in kinds.fields for k in ("ResearchReport", "ReportWriting", "ReportSection", "Quote", "Reading", "TalkTurn"))
            and all(pair in links.get(link, ()) for link, pair in (
                ("WRITES_UP", ("ReportWriting", "ResearchReport")), ("PART_OF", ("ReportSection", "ReportWriting")),
                ("QUOTES", ("Quote", "ReportSection")), ("QUOTED_IN", ("Quote", "TalkTurn")), ("READS", ("Reading", "ResearchReport")),
                ("FOLLOWS_UP", ("ResearchReport", "ResearchReport")), ("COMPARES", ("ResearchReport", "ResearchReport")),
                ("ASKED_IN", ("ResearchReport", "TalkTurn")))))


def person_colour(name) -> int:
    """The index 0 to 7 of a person's colour: FNV-1a over the lowercased, trimmed name's UTF-8 bytes, mod 8; the same
    number `App.personColour(name)` (`app/people.js`) works out in the browser."""
    h = 0x811c9dc5
    for b in str(name if name is not None else "").strip().lower().encode("utf-8"):
        h = ((h ^ b) * 0x01000193) & 0xffffffff
    return h % 8


def _digits_int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def read_shelf(conn, kinds, notes: list[dict], runs: list[dict], now: str | None = None) -> dict:
    """The research shelf (docs/research-shelf.md): `{"reports": [...], "people": [...], "notes_uncited": [note ids]}`, each report as the contract's
    `{id, title, at, asked_by, asked_words, follows_up, compares, short, sections, sources, quotes, readers}`.
    Reports are newest first, each follow-up right after its parent (the follow-ups of one report newest first).
    `notes` is `read_notes`'s list and `runs` is `read_runs`'s. A report with no `ReportWriting` shows its
    `text` as the short version, no sections, and a title made from its date. A copy whose kinds have no
    `ReportWriting` answers `{"reports": [], "people": []}`. `readers` has one entry for each person who has read the
    report: their newest `Reading`'s time `at`, and `open` while its `until` is later than `now` (UTC text, default the
    clock). `sources` number the notes the footnote marks of the short version and then the sections name, in order of first
    mark. `notes_uncited` lists the notes no report's prose cites (the screen shows such a note itself)."""
    if not kinds_have_shelf(kinds):
        return {"reports": [], "people": [], "notes_uncited": []}
    from datetime import datetime, timezone
    now = now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    reader = conn if isinstance(conn, Reader) else Reader(conn)
    heads = reader(_SHELF_REPORTS)
    writing_of: dict[str, dict] = {}
    for r in reader(_SHELF_WRITINGS):   # a report's newest writing
        writing_of[r["report"]] = r
    by_writing: dict[str, list[dict]] = {}
    for r in reader(_SHELF_SECTIONS):
        by_writing.setdefault(r["writing"], []).append(r)
    follows = {r["id"]: r["parent"] for r in reader(_SHELF_FOLLOWS)}
    compares: dict[str, list[str]] = {}
    for r in reader(_SHELF_COMPARES):
        compares.setdefault(r["id"], []).append(r["target"])
    section_report = {s["id"]: rep for rep, w in writing_of.items() for s in by_writing.get(w["id"], [])}
    quotes_of: dict[str, list[dict]] = {}
    for r in reader(_SHELF_QUOTES):
        rep = section_report.get(r["section"])
        if rep is not None:
            quotes_of.setdefault(rep, []).append({
                "id": r["id"], "by": r["by"] or "", "section": r["section"], "start": _digits_int(r["start"]),
                "end": _digits_int(r["end"]), "text": r["text"] or "", "words": r["words"] or "", "at": r["at"] or "",
                "turn": r["turn"] or ""})
    newest_reading: dict[tuple[str, str], dict] = {}
    for r in reader(_SHELF_READINGS):   # the rows come oldest first
        newest_reading[(r["report"], r["by"])] = r
    titles: dict[str, str] = {}
    built: dict[str, dict] = {}
    note_by_id = {n["id"]: n for n in notes}
    for h in heads:
        w = writing_of.get(h["id"])
        titles[h["id"]] = (w["title"] if w and w["title"] else None) or old_title(h["at"])
    for h in heads:
        w = writing_of.get(h["id"])
        secs = sorted(by_writing.get(w["id"], []) if w else [], key=lambda x: (_digits_int(x["ord"]), x["id"]))
        sections = [{"id": x["id"], "heading": x["heading"] or "", "text": x["text"] or "", "order": _digits_int(x["ord"])} for x in secs]
        sources: list[dict] = []
        seen: dict[str, int] = {}
        short = (w["short"] if w and w["short"] is not None else h["text"]) or ""
        for text in [short] + [sec["text"] for sec in sections]:   # numbered in reading order: the short version first
            for m in re.finditer(r"\[\^([^\]\s]+)\]", text):
                if m.group(1) not in seen:
                    seen[m.group(1)] = len(seen) + 1
                    n = note_by_id.get(m.group(1)) or {}
                    sources.append({"n": seen[m.group(1)], "note_id": m.group(1), "title": n.get("title") or m.group(1),
                                    "address": n.get("address") or ""})
        quotes = sorted(quotes_of.get(h["id"], []), key=lambda q: (q["at"], q["id"]))
        readers = [{"by": by, "open": (r["until"] or "") > now, "at": r["at"] or ""}
                   for (rep, by), r in sorted(newest_reading.items()) if rep == h["id"]]
        parent = follows.get(h["id"])
        follow = None
        if parent is not None:
            q = next((q for q in sorted(quotes_of.get(parent, []), key=lambda q: (q["at"], q["id"]), reverse=True)
                      if h["turn"] and q["turn"] == h["turn"]), None)
            follow = {"id": parent, "title": titles.get(parent) or parent, "quote": q["text"] if q else "", "words": q["words"] if q else ""}
        built[h["id"]] = {"id": h["id"], "title": titles[h["id"]], "at": h["at"] or "", "asked_by": h["asked_by"] or "",
                          "asked_words": h["asked_words"] or "", "follows_up": follow, "compares": sorted(compares.get(h["id"], [])),
                          "short": short, "sections": sections,
                          "sources": sources, "quotes": quotes, "readers": readers}
    children: dict[str, list[str]] = {}
    roots = []
    for h in heads:   # newest first already
        parent = follows.get(h["id"])
        if parent in built and parent != h["id"]:
            children.setdefault(parent, []).append(h["id"])
        else:
            roots.append(h["id"])
    order: list[str] = []

    def place(rid: str) -> None:
        if rid in order:
            return
        order.append(rid)
        for c in children.get(rid, []):
            place(c)
    for rid in roots:
        place(rid)
    for h in heads:   # a follow-up loop with no root still shows
        place(h["id"])
    reports = [built[i] for i in order]
    names = sorted({r["asked_by"] for r in reports if r["asked_by"]} | {q["by"] for r in reports for q in r["quotes"] if q["by"]}
                   | {x["by"] for r in reports for x in r["readers"] if x["by"]})
    cited = {s["note_id"] for r in reports for s in r["sources"]}
    return {"reports": reports, "people": [{"name": n, "colour": person_colour(n)} for n in names],
            "notes_uncited": sorted(n["id"] for n in notes if n["id"] not in cited)}
