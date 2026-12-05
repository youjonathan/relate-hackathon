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

from . import eventtext, hooks, sorting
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

# the names of what a report points at: parts, demo steps, scoring lines and required items
PARTS = "MATCH (c:Choice) WHERE c.id IN $ids RETURN c.id AS id, labels(c)[0] AS kind, c.title AS name"
STEPS = "MATCH (s:DemoStep) WHERE s.id IN $ids RETURN s.id AS id, labels(s)[0] AS kind, s.title AS name"
LINES = "MATCH (l:ScoringLine) WHERE l.id IN $ids RETURN l.id AS id, labels(l)[0] AS kind, l.name AS name"
ITEMS = "MATCH (i:RequiredItem) WHERE i.id IN $ids RETURN i.id AS id, labels(i)[0] AS kind, i.words AS name"

# name and Cypher of each read, in the order the command, `./try` and the page print them; the last
# two are the sorting's own question for which parts are live
QUERIES = [
    {"name": "the notes, with who added each", "cypher": NOTES},
    {"name": "what each note supports, contradicts or is about", "cypher": LINKS},
    {"name": "the signed changes that cite a note", "cypher": CITED_BY},
    {"name": "which note replaces which", "cypher": REPLACED},
    {"name": "who dropped a part a note links to", "cypher": CUT_OF},
    {"name": "the crew's runs", "cypher": RUNS},
    {"name": "the notes each run found", "cypher": RUN_NOTES},
    {"name": "the crew's reports", "cypher": REPORTS},
    {"name": "the current versions of every idea", "cypher": sorting.CURRENT_VERSIONS},
    {"name": "the parts live under a version, one link at a time", "cypher": sorting.LIVE_STEP},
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
        jobs = [{"name": j["job"], "status": None, "checklist": [{"item": str(i), "done": False} for i in _ids(j.get("checklist"))]}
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
