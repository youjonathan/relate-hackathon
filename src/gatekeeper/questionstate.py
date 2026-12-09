"""Open questions, read from the graph (docs/questions.md, docs/page-data.md `GET /api/questions`): each question
with the change that asked it, its options, the evidence on each option, the helpers building each option and the
pick, if there is one.

Read-only, as `researchstate.py` is, and through the same kind of connection: any Relate connection (an embedded
read-only one, the page server's `ReadOnlyConnection`, or a `demostate.Reader`), and each read is named in `QUERIES`
with its Cypher, every one a single `MATCH` that Relate's read-only server takes. "Set aside" is read, never written:
an option is set aside when its question has a Pick and the option is not the one picked.
"""

import json
import re
import shlex
import sys
from pathlib import Path

from . import sorting, switches
from .demostate import Reader

QUESTIONS = (
    "MATCH (q:Question) OPTIONAL MATCH (v:Version)-[:ASKS]->(q) OPTIONAL MATCH (v)-[:SIGNED_BY]->(s:Person) "
    "OPTIONAL MATCH (v)-[:OF]->(i:Idea) OPTIONAL MATCH (q)-[:ASKED_UNDER]->(c:Choice) "
    "RETURN q.id AS id, q.title AS title, q.at AS at, v.id AS version, s.name AS asked_by, i.id AS idea, "
    "c.id AS part, c.title AS part_title ORDER BY id, version")

OPTIONS = (
    "MATCH (o:Option)-[:OPTION_OF]->(q:Question) OPTIONAL MATCH (v:Version)-[:OFFERS_OPTION]->(o) "
    "RETURN o.id AS id, o.title AS title, o.at AS at, q.id AS question, v.id AS offered_in ORDER BY id, offered_in")

EVIDENCE = (
    "MATCH (n:ResearchNote)-[r:SUPPORTS|CONTRADICTS|CONCERNS]->(o:Option) OPTIONAL MATCH (a)-[:NOTED]->(n) "
    "OPTIONAL MATCH (a)-[:WORKS_FOR]->(p:Person) "
    "RETURN n.id AS note, n.title AS title, n.summary AS summary, n.at AS at, type(r) AS stance, o.id AS option, "
    "coalesce(p.name, a.name) AS added_by ORDER BY option, note, stance, added_by")

REPLACED = (
    "MATCH (m:ResearchNote)-[:REPLACES]->(o:ResearchNote) RETURN o.id AS older, m.id AS newer ORDER BY older, newer")

PICKS = (
    "MATCH (p:Pick)-[:PICK_OF]->(q:Question) OPTIONAL MATCH (p)-[:PICKED]->(o:Option) "
    "OPTIONAL MATCH (p)-[:BECAME]->(c:Choice) OPTIONAL MATCH (v:Version)-[:PICKS]->(p) "
    "OPTIONAL MATCH (v)-[:SIGNED_BY]->(s:Person) "
    "RETURN p.id AS id, p.at AS at, p.rested AS rested, q.id AS question, o.id AS option, o.title AS option_title, "
    "c.id AS part, c.title AS part_title, v.id AS version, s.name AS by ORDER BY id, version")

RESTED_ON = (
    "MATCH (p:Pick)-[:RESTED_ON]->(n:ResearchNote) RETURN p.id AS pick, n.id AS note, n.title AS title "
    "ORDER BY pick, note")

WORK = (
    "MATCH (w:Work)-[:SERVES]->(o:Option) OPTIONAL MATCH (a:Agent)-[:TOOK]->(w) "
    "RETURN o.id AS option, w.id AS work, w.title AS title, w.at AS at, a.id AS agent, a.name AS agent_name, "
    "a.tool AS program ORDER BY option, at, work, agent")

WORK_FILES = (
    "MATCH (w:Work)-[:SERVES]->(:Option) MATCH (w)-[:CHANGED]->(f:File) "
    "RETURN w.id AS work, count(DISTINCT f) AS files ORDER BY work")

REPLACED_VERSIONS = (
    "MATCH (n:Version)-[:REPLACES]->(o:Version) RETURN o.id AS older, n.id AS newer ORDER BY older, newer")

HEARD_VERSIONS = (
    "MATCH (a:Agent)-[:HEARD]->(h:Heard)-[:OF]->(v:Version) WHERE v.id IN $versions "
    "RETURN a.id AS agent, v.id AS version, max(h.at) AS at ORDER BY agent, version")

RAISED = (
    "MATCH (r:Raised)-[:RAISES]->(s:SaidBack) OPTIONAL MATCH (s)-[:OF]->(v:Version) OPTIONAL MATCH (v)-[:OF]->(i:Idea) "
    "OPTIONAL MATCH (a:Agent)-[:SAID]->(s) OPTIONAL MATCH (r)-[:RAISED_ON]->(w:Work) "
    "OPTIONAL MATCH (w)-[:SERVES]->(c:Choice) OPTIONAL MATCH (q:Question)-[:ASKED_FROM]->(r) "
    "RETURN r.id AS id, s.line AS line, r.options AS options, r.at AS at, a.id AS agent, a.name AS agent_name, "
    "a.tool AS tool, v.id AS version, i.id AS idea, c.id AS part, c.title AS part_title, w.id AS work, "
    "q.id AS question, q.at AS question_at ORDER BY id, version, agent, work, part, question_at, question")

QUERIES = {"questions": QUESTIONS, "options": OPTIONS, "evidence": EVIDENCE, "replaced_notes": REPLACED,
           "picks": PICKS, "rested_on": RESTED_ON, "work": WORK, "work_files": WORK_FILES,
           "replaced_versions": REPLACED_VERSIONS, "heard_versions": HEARD_VERSIONS}
RAISED_QUERIES = {"raised": RAISED}

STANCE_WORDS = {"SUPPORTS": "supports", "CONTRADICTS": "contradicts", "CONCERNS": "is about"}


def _first_by_id(rows: list[dict]) -> dict[str, dict]:
    """One row for each id: the first (the reads order by id and then by the version)."""
    out: dict[str, dict] = {}
    for r in rows:
        out.setdefault(r["id"], r)
    return out


def _evidence(rows: list[dict], replaced: list[dict]) -> dict[str, list[dict]]:
    """Each option's notes, newest first. A note a newer note replaces is left out when the newer note is also
    on the option."""
    newer_of: dict[str, set[str]] = {}
    for r in replaced:
        newer_of.setdefault(r["older"], set()).add(r["newer"])
    on: dict[str, set[str]] = {}
    for r in rows:
        on.setdefault(r["option"], set()).add(r["note"])

    def superseded(option: str, note: str) -> bool:
        seen, todo = set(), [note]
        while todo:
            for n in newer_of.get(todo.pop(), ()):
                if n in seen:
                    continue
                if n in on[option]:
                    return True
                seen.add(n)
                todo.append(n)
        return False

    out: dict[str, list[dict]] = {}
    done: set[tuple] = set()
    for r in rows:
        key = (r["option"], r["note"], r["stance"])
        if key in done or superseded(r["option"], r["note"]):
            continue
        done.add(key)
        out.setdefault(r["option"], []).append(
            {"note": r["note"], "title": r["title"], "summary": r["summary"],
             "stance": STANCE_WORDS.get(r["stance"], str(r["stance"]).lower()), "added_by": r["added_by"],
             "at": r["at"], "about_people": False})
    for notes in out.values():
        notes.sort(key=lambda n: (n["at"] or "", n["note"]), reverse=True)
    return out


def _newest(picks: list[dict]) -> dict:
    return max(picks, key=lambda p: (p["at"] or "", p["id"]))


def claim_line(copy_dir, option_id: str, title) -> str:
    """The exact command a helper runs to take a task on an option: built like `hooks.claim_command`, with no
    `--session` (the claim then takes the newest session in the folder) and the title quoted by `hooks.quoted`, so
    the hook's claim-form guard accepts it. A `$`, a backtick or a backslash cannot stand inside a double-quoted
    word the guard passes, so each becomes a space."""
    from . import hooks
    src = Path(hooks.__file__).resolve().parents[1]
    task = hooks.quoted(re.sub(r"[$`\\]", " ", f"Build {title}"))
    return (f"PYTHONPATH={shlex.quote(str(src))} {shlex.quote(sys.executable)} -m {hooks.MODULE} claim "
            f"--copy {shlex.quote(str(copy_dir))} --option {shlex.quote(str(option_id))} {task}")


def _pick_dict(p: dict, rested: dict[str, list[dict]]) -> dict:
    return {"id": p["id"], "option": p["option"], "option_title": p["option_title"],
            "became": {"id": p["part"], "title": p["part_title"]}, "rested": p["rested"],
            "rested_on": rested.get(p["id"], []), "by": p["by"], "at": p["at"], "version": p["version"]}


def _from_version(version: str, newer_of: dict[str, set[str]]) -> set[str]:
    """The version and every version that replaces it, one after another."""
    seen, todo = {version}, [version]
    while todo:
        for n in newer_of.get(todo.pop(), ()):
            if n not in seen:
                seen.add(n)
                todo.append(n)
    return seen


def _titles(value) -> list[str]:
    """A raise's `options`: its JSON list of titles; anything else is no options."""
    try:
        found = json.loads(value) if isinstance(value, str) else []
    except ValueError:
        return []
    return [t for t in found if isinstance(t, str)] if isinstance(found, list) else []


def raised(conn, laptops: dict | None = None) -> list[dict]:
    """The helpers' raises (a helper's mark that a signed change clashes with its work), newest first: the line it
    said back, up to three ways the team could go, the helper, the version and idea, the part its work serves (null
    when it had none), its work (an id or null) and the question asked from it (the earliest, or null). One query;
    a copy whose kinds have no `Raised` has none, and Relate answers an unknown label with no rows, not an error.
    `laptops` is {agent id: the copy that added it}."""
    return raised_read(conn, laptops)[0]


def raised_read(conn, laptops: dict | None = None) -> tuple[list[dict], dict[str, dict]]:
    """`raised`'s answer and, for every question with an `ASKED_FROM` link (not only each raise's earliest), the
    `raised_from` it shows: {question id: {id, line, agent name}}."""
    laptops = laptops or {}
    found: dict[str, dict] = {}
    from_raise: dict[str, dict] = {}
    for r in sorting.run(conn, RAISED):
        found.setdefault(r["id"], r)
        if r["question"]:
            from_raise.setdefault(r["question"], {"id": r["id"], "line": r["line"], "agent": r["agent_name"]})
    out = [{"id": r["id"], "line": r["line"], "options": _titles(r["options"]), "at": r["at"],
            "agent": {"id": r["agent"], "name": r["agent_name"], "tool": r["tool"],
                      "laptop": laptops.get(r["agent"])},
            "version": r["version"], "idea": r["idea"],
            "part": {"id": r["part"], "title": r["part_title"]} if r["part"] else None,
            "work": r["work"], "question": r["question"]} for r in found.values()]
    return sorted(out, key=lambda r: (r["at"] or "", r["id"]), reverse=True), from_raise


def read(conn, idea: str | None = None, laptops: dict | None = None, copy_dir=None, with_raised: bool = True,
         raised_from: dict[str, dict] | None = None) -> dict:
    """The questions of the copy (those asked in a version of `idea` when it is given), as docs/page-data.md
    says. `laptops` is {agent id: the copy that added it}; a helper not in it has `laptop` null. `copy_dir` is the
    copy's folder: each option's `claim` line names it (null without it)."""
    laptops = laptops or {}
    questions = _first_by_id(sorting.run(conn, QUESTIONS))
    options: dict[str, list[dict]] = {}
    for r in sorting.run(conn, OPTIONS):
        if all(o["id"] != r["id"] for o in options.get(r["question"], [])):
            options.setdefault(r["question"], []).append(r)
    evidence = _evidence(sorting.run(conn, EVIDENCE), sorting.run(conn, REPLACED))
    picks_of: dict[str, list[dict]] = {}
    for r in _first_by_id(sorting.run(conn, PICKS)).values():
        picks_of.setdefault(r["question"], []).append(r)
    rested: dict[str, list[dict]] = {}
    for r in sorting.run(conn, RESTED_ON):
        rested.setdefault(r["pick"], []).append({"note": r["note"], "title": r["title"]})
    files = {r["work"]: r["files"] for r in sorting.run(conn, WORK_FILES)}
    works: dict[str, list[dict]] = {}
    for r in sorting.run(conn, WORK):
        works.setdefault(r["option"], []).append(r)
    newer_of: dict[str, set[str]] = {}
    for r in sorting.run(conn, REPLACED_VERSIONS):
        newer_of.setdefault(r["older"], set()).add(r["newer"])
    from_pick = {v: _from_version(v, newer_of)
                 for v in {_newest(p)["version"] for p in picks_of.values() if _newest(p)["version"]}}
    versions = sorted(set().union(*from_pick.values())) if from_pick else []
    heard = {(r["agent"], r["version"]): r["at"]
             for r in (sorting.run(conn, HEARD_VERSIONS, {"versions": versions}) if versions else [])}

    from_raise: dict[str, dict] = {}
    if with_raised:
        from_raise = raised_read(conn, laptops)[1] if raised_from is None else raised_from
    out = []
    for q in questions.values():
        if idea is not None and q["idea"] != idea:
            continue
        picks = picks_of.get(q["id"], [])
        pick = None
        all_picks = [_pick_dict(p, rested) for p in sorted(picks, key=lambda p: (p["at"] or "", p["id"]), reverse=True)]
        if picks:
            pick = _pick_dict(_newest(picks), rested)
        opts = []
        for o in sorted(options.get(q["id"], []), key=lambda o: (o["at"] or "", o["id"])):
            if pick is None:
                state = "open"
            else:
                state = "picked" if o["id"] == pick["option"] else "set aside"
            work = []
            for w in works.get(o["id"], []):
                times = [heard[(w["agent"], v)] for v in from_pick.get(pick["version"], ())
                         if (w["agent"], v) in heard and heard[(w["agent"], v)] is not None] if pick else []
                heard_at = min(times) if times else None
                work.append({"work": w["work"], "title": w["title"], "agent": w["agent"],
                             "agent_name": w["agent_name"], "program": w["program"],
                             "laptop": laptops.get(w["agent"]), "files": files.get(w["work"], 0),
                             "heard_pick": None if pick is None else heard_at is not None,
                             "heard_at": heard_at})
            opts.append({"id": o["id"], "title": o["title"], "at": o["at"], "offered_in": o["offered_in"],
                         "state": state, "evidence": evidence.get(o["id"], []), "work": work,
                         "claim": claim_line(copy_dir, o["id"], o["title"]) if copy_dir is not None else None})
        out.append({"id": q["id"], "title": q["title"], "at": q["at"], "asked_by": q["asked_by"],
                    "asked_in": q["version"], "idea": q["idea"],
                    "under": {"id": q["part"], "title": q["part_title"]} if q["part"] else None,
                    "state": "open" if pick is None else "picked", "options": opts, "pick": pick,
                    "picks": len(picks), "all_picks": all_picks,
                    **({"raised_from": from_raise.get(q["id"])} if with_raised else {})})
    open_ = sorted((q for q in out if q["pick"] is None), key=lambda q: (q["at"] or "", q["id"]), reverse=True)
    settled = sorted((q for q in out if q["pick"] is not None),
                     key=lambda q: (q["pick"]["at"] or "", q["pick"]["id"]), reverse=True)
    return {"questions": [*open_, *settled], "open": len(open_), "settled": len(settled),
            "queries": dict(QUERIES)}


def option_record(copy_dir, question_id: str, option_id: str) -> dict | None:
    """The branch record `<copy folder's parent>/options/<question id>/<option id>.json`, or None when there is none
    or it cannot be read."""
    try:
        found = json.loads((Path(copy_dir).resolve().parent / "options" / question_id / f"{option_id}.json")
                           .read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def page_read(data, idea: str | None) -> tuple[int, dict]:
    """`GET /api/questions[?idea=ID]`: the idea's questions with their options, evidence and helpers, with the
    switch, whether branches can be built here, the copy's folder and each option's branch and folder."""
    from . import questionbranches
    from .pagedata import PageDataError
    copy_dir = str(Path(data.root).resolve())
    on = switches.on("questions", copy_dir)
    try:
        rows: list[dict] | None = None
        from_raise: dict[str, dict] = {}
        if on and "Raised" in data.kinds.fields:  # a copy whose kinds have no Raised holds none
            rows, from_raise = data._read(lambda: raised_read(Reader(data.conn), data._laptops()))
        if "Question" in data.kinds.fields:
            state = data._read(lambda: read(Reader(data.conn), idea, data._laptops(), copy_dir, with_raised=on,
                                            raised_from=from_raise))
        else:  # a copy whose kinds have no Question holds none
            state = {"questions": [], "open": 0, "settled": 0, "queries": dict(QUERIES)}
        if on:
            state["raised"] = rows or []
            state["queries"] = {**state["queries"], **RAISED_QUERIES}
    except PageDataError as e:
        return 503, {"ok": False, "reason": f"the read-only server could not answer: {e}"}
    for q in state["questions"]:
        for o in q["options"]:
            rec = option_record(copy_dir, q["id"], o["id"])
            o["branch"] = rec.get("branch") if rec else None
            o["folder"] = rec.get("folder") if rec else None
    return 200, {"ok": True, "switched_on": on,
                 "can_build": bool(getattr(questionbranches, "BUILT", False) and getattr(data, "project", None) is not None),
                 "copy_dir": copy_dir, **state}


# ---- the command: `python -m gatekeeper.questions show` --------------------------------------------

USAGE = "usage: python -m gatekeeper.questions show DIR [--idea ID] [--json] [--show-query]"


def _lines(state: dict) -> list[str]:
    if not state["questions"]:
        return ["No question is asked."]
    out = [f"{state['open']} open, {state['settled']} settled"]
    for q in state["questions"]:
        under = f", about {q['under']['title']!r} ({q['under']['id']})" if q["under"] else ""
        out.append(f"{q['title']!r} ({q['id']}): {q['state']}, asked by {q['asked_by']} in {q['asked_in']}{under}")
        for o in q["options"]:
            out.append(f"  option {o['title']!r} ({o['id']}): {o['state']}")
            for n in o["evidence"]:
                by = f", added by {n['added_by']}" if n["added_by"] else ""
                out.append(f"    note {n['title']!r} ({n['note']}): {n['stance']}{by}")
            for w in o["work"]:
                heard = "" if w["heard_pick"] is None else ", heard the pick" if w["heard_pick"] else ", has not heard the pick"
                out.append(f"    helper {w['agent_name']} ({w['agent']}) on {w['title']!r}, {w['files']} "
                           f"{'file' if w['files'] == 1 else 'files'}{heard}")
        p = q["pick"]
        if p is not None:
            if p["rested"] == "evidence" and p["rested_on"]:
                rest = "Rested on: " + ", ".join(f"{n['title']!r} ({n['note']})" for n in p["rested_on"])
            elif p["rested"] == "evidence":
                rest = "Rested on notes this laptop does not hold"
            elif p["rested"] == "best call":
                rest = "Best call: nothing clear came back"
            else:
                rest = ""
            more = f" ({q['picks']} picks; this is the newest)" if q["picks"] > 1 else ""
            out.append(f"  Picked {p['option_title']!r} ({p['option']}) by {p['by']} at {p['at']}, "
                       f"joined the plan as {p['became']['title']!r} ({p['became']['id']}){more}")
            if rest:
                out.append(f"  {rest}")
    return out


def cli(argv: list[str]) -> int:
    """`questions show` (read-only): prints the questions as plain lines, or as JSON; returns the exit code."""
    import importlib
    cli_mod = importlib.import_module(".cli", __package__)  # by name: the gatekeeper's own modules reach this one and must not import `cli` (and so GitHub's code)
    CliError, _open_read_only = cli_mod.CliError, cli_mod._open_read_only
    from .copy import Copy, CopyError
    args = list(argv)
    idea, as_json, show_query, folder = None, False, False, None
    try:
        while args:
            a = args.pop(0)
            if a == "--idea":
                if not args:
                    raise CliError("--idea needs an idea id")
                idea = args.pop(0)
            elif a == "--json":
                as_json = True
            elif a == "--show-query":
                show_query = True
            elif a.startswith("-") or folder is not None:
                raise CliError(f"{a!r} is not understood; {USAGE}")
            else:
                folder = a
        if folder is None:
            raise CliError(USAGE)
        try:
            copy = Copy.open(folder)
        except CopyError as e:
            raise CliError(str(e)) from None
        if "Question" not in copy.kinds.fields:
            state = {"questions": [], "open": 0, "settled": 0, "queries": {}}
        else:
            import relate
            conn = _open_read_only(copy)
            try:
                state = read(Reader(conn), idea, copy_dir=Path(copy.root).resolve())
            except relate.Error as e:
                raise CliError(f"cannot read the graph of {copy.name} ({type(e).__name__}); "
                               "is something else using it?") from None
            finally:
                conn.close()
    except CliError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(state, indent=2, ensure_ascii=False))
        return 0
    print("\n".join(_lines(state)))
    if show_query:
        for name, text in state["queries"].items():
            print(f"{name}: {text}")
    return 0
