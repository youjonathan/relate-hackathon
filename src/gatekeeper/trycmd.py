"""`./try`: play the saved example session into a fresh copy and print the sorting of its
current version, or of a "what if" draft (docs/sorting.md, docs/replay.md).

    ./try
    ./try --pace 20
    ./try whatif
    ./try whatif --drop NAME ... --sentence TEXT

`KEEP=1` keeps the fresh copy. Exit 0 on success, 1 with one plain line on a bad argument.
"""

import os
import re
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import relate

from . import demostate, endings, eventstate, hooks, researchstate, saidback, session, sorting
from .name import DISPLAY_NAME
from .pagedata import ENDED, LISTED, cannot_hear, load_kinds_file
from .records import RecordError, parse_entry
from .sorting import short
from .team_example import PEOPLE

EXAMPLE = Path(__file__).resolve().parents[2] / "demo" / "sessions" / "example"


class BadArgument(Exception):
    pass


_VERSION_ID = re.compile(r"version-[a-z][a-z0-9-]*-([a-z0-9]+)")


def _label(version_id: str) -> str:
    """A version as a plain name: `version-maya-2` (made on Maya's copy) is "version 2"."""
    m = _VERSION_ID.fullmatch(version_id)
    return f"version {m.group(1)}" if m else version_id.replace("-", " ")


def _name(item: dict) -> str:
    """An item as a plain name: its kind and its name, cut short."""
    kind, name = item["kind"], short(item["name"])
    if kind == "Version":
        return "draft" if item["id"] == sorting.DRAFT_ID else _label(item["id"])
    if kind == "Agent":
        return name
    if kind == "File":
        return f"file {name}"
    return f'{"part" if kind == "Choice" else kind.lower()} "{name}"'


def _light(path: dict) -> str:
    """A path as one line: each link drawn in its real direction."""
    items = path["items"]
    parts = [_name(items[0])]
    for i, link in enumerate(path["links"]):
        name = link["link"]
        forward = link["from"] == items[i]["id"] and link["to"] == items[i + 1]["id"]
        parts.append(f"-{name}->" if forward else f"<-{name}-")
        parts.append(_name(items[i + 1]))
    return " ".join(parts)


def _person(name: str) -> str:
    return PEOPLE.get(name, name)


def _vname(version_id: str) -> str:
    return "this draft" if version_id == sorting.DRAFT_ID else _label(version_id)


def _by(fate: dict) -> str:
    if fate["kind"] == "dropped":
        return f"dropped by {_vname(fate['version'])}"
    if fate["kind"] == "left out":
        return f"left out of {_vname(fate['version'])}"
    return "not part of any version"


def _why(a: dict) -> str:
    ways, files = [], {}
    for w in a["why"]:
        if w["way"] == "dropped choice":
            ways.append(f'its work serves "{short(w["choice_title"])}", {_by(w["fate"])}')
        elif w["way"] == "shared file":
            files.setdefault(w["file"], []).extend(
                f'"{short(d["title"])}" ({_by(d["fate"])})' for d in w["dropped"])
        else:
            more = f" (through {w['through']} other part{'s' if w['through'] > 1 else ''})" if w["through"] else ""
            ways.append(f'"{short(w["choice_title"])}" needs "{short(w["needed_title"])}"{more}, {_by(w["fate"])}')
    for file, titles in files.items():
        titles = list(dict.fromkeys(titles))
        shown = " and ".join(titles) if len(titles) <= 3 else ", ".join(titles[:3]) + f" and {len(titles) - 3} more"
        ways.append(f"its work changed {short(file)}, which work for the dropped {shown} also changed")
    return "; ".join(dict.fromkeys(ways))


PROGRAM_NAMES = {"opencode": "OpenCode"}  # the screens' words for the programs that have no hooks

LATE_SECONDS = 30  # heard this long or longer after the version was signed counts as late


def _seconds_after(signed: str | None, heard: str | None) -> float | None:
    """Seconds from the version's signed time to a hearing (both as saved, UTC), or None if either is missing."""
    if not signed or not heard:
        return None
    return (datetime.strptime(heard, session._AT) - datetime.strptime(signed, session._AT)).total_seconds()


def _late_lines(a: dict, gap: float) -> str:
    whole = int(gap)
    span = f"{whole // 60} min" + (f" {whole % 60} s" if whole % 60 else "") if whole >= 60 else f"{whole} s"
    return f"  {a['name']}: heard at {a['heard_at'][11:19]}, {span} after the change"


SAID_BACK = (
    "MATCH (a:Agent)-[:SAID]->(s:SaidBack)-[:OF]->(:Version {id: $v}) "
    "RETURN a.name AS agent, s.at AS at, s.line AS line ORDER BY at, agent")


def _said_back(conn, version_id: str) -> list[dict]:
    """The lines helpers said back about a version; none for a copy whose kinds have no SaidBack
    (the query finds nothing). Any other error is the caller's."""
    return sorting.run(conn, SAID_BACK, {"v": version_id})


def _heard(a: dict, label: str) -> str:
    return f"heard {label} at {a['heard_at']}" if a["heard"] else f"has not heard {label}"


_PARAMS = {"$a": "the idea's current answers list", "$i": "the idea's id", "$d": "the demo's id", "$steps": "the ids of the demo's steps", "$live": "the ids of the live parts", "$frontier": "the parts just found",
           "$ids": "the parts asked about", "$versions": "the versions back from the current ones"}


def _query(text: str, version_id: str, after: str = "") -> list[str]:
    given = ([f"$v = {version_id!r}"] if "$v" in text else []) + [
        f"{n} = {what}" for n, what in _PARAMS.items() if re.search(re.escape(n) + r"\b", text)]
    note = " (with " + ", ".join(given) + ")" if given else ""
    return [f"  The query{note}:"] + [f"    {line}" for line in _clauses(text)] + ([f"  {after}"] if after else [])


def _clauses(text: str) -> list[str]:
    """The query split into one line per top-level clause (never inside braces or brackets)."""
    lines, depth = [], 0
    for m in re.finditer(r"\S+", text):
        word = m.group()
        top = depth == 0 and word in ("MATCH", "WHERE", "RETURN", "ORDER", "OPTIONAL", "WITH")
        if top and not (lines and lines[-1].endswith("OPTIONAL")):
            lines.append(word)
        else:
            lines[-1:] = [f"{lines[-1]} {word}"] if lines else [word]
        depth += sum(word.count(c) for c in "{[(") - sum(word.count(c) for c in "}])")
    return lines


def _listed_ids(conn) -> frozenset:
    """The ids of the helpers a person listed (`docs/listed-helpers.md`); none on a copy whose kinds lack `LISTED_BY`."""
    try:
        return frozenset(r["agent"] for r in conn.execute(LISTED).fetchall())
    except Exception:
        return frozenset()


def _leave_out_ended(conn, res: dict, changes_path, signed: bool = True) -> dict:
    """The sorting without the helpers whose listing ended before this change was signed (`endings.py`); a draft
    (`signed` false) is after every ending. A copy whose kinds lack `ENDED_BY`, or a log that cannot be read, leaves
    everyone in."""
    try:
        by = {r["agent"]: r["by"] for r in conn.execute(ENDED).fetchall()}
    except Exception:
        return res
    if not by or changes_path is None:
        return res
    entries = []
    try:
        for line in Path(changes_path).read_bytes().decode("utf-8").split("\n")[:-1]:
            try:
                entries.append(parse_entry(line + "\n"))
            except RecordError:
                pass
    except (OSError, UnicodeDecodeError):
        return res
    return endings.leave_out(res, endings.out_of(entries, res["version"]["id"] if signed else None,
                                                 endings.endings(entries, by)))


def report(res: dict, said: list[dict] | None = None, listed=frozenset()) -> list[str]:
    v = res["version"]
    label = "the draft" if res.get("draft") else _label(v["id"])
    out = []
    if res.get("fork"):
        cur = "; ".join(f'{_label(c["id"])} (made by {_person(c["signer"])}: "{short(c["sentence"], 60)}")'
                        for c in res["current_versions"])
        out += [f"FORK: this idea has {len(res['current_versions'])} current versions, and no version replaces "
                f"them: {cur}.", "A person must pick one. The sorting below is for "
                f"{_vname(v['id'])}; a part counts as live if it is live under any current version.", ""]
    if res.get("draft"):
        out.append(f'The draft (a what-if) replaces the current version. Sentence: "{v["sentence"]}"')
    else:
        out.append(f'{label.capitalize()} (the current version of {v["idea"]}), made by {_person(v["signer"])}: '
                   f'"{v["sentence"]}"')
    dropped = [short(c["title"]) for c in res["dropped"]]
    out.append("It drops: " + (", ".join(dropped) if dropped else "nothing") + ".")
    agents = res["agents"]
    blocks = [
        ("STOP", "stop", [sorting.LIVE_STEP, sorting.STOPS]),
        ("WARNING", "warning", [sorting.FILES_OF_NON_LIVE, sorting.FILES_OF_LIVE, sorting.NEEDS_STEP]),
        ("CARRY ON", "carry on", [sorting.CARRY_ON])]
    for title, answer, queries in blocks:
        mine = [a for a in agents if a["answer"] == answer]
        out += ["", f"{title}: {len(mine)} of {len(agents)} helpers"]
        for a in mine:
            works = ", ".join(f'"{short(w["title"])}"' for w in a["works"])
            line = f"  {a['name']} (work: {works})"
            if answer != "carry on":
                line += f": {_why(a)}"
            out.append(line)
            out.append(f"    {_light(a['path'])}" if a["path"] else "    (no path found)")
        if not mine:
            out.append("  nobody")
        for query in queries:
            runs = {sorting.NEEDS_STEP: res["needs_runs"], sorting.LIVE_STEP: res["live_runs"]}.get(query)
            after = (f"It asks one link at a time and ran {runs} time{'' if runs == 1 else 's'}, each time on the "
                     "parts just found, until nothing new turned up." if runs is not None else "")
            out += _query(query, v["id"], after)
    unsorted = [a for a in agents if not a["answer"]]
    if unsorted:
        out += ["", "NOT SORTED (their work serves no part at all): " + ", ".join(a["name"] for a in unsorted)]
    bare = [a for a in agents if not a["heard"] and cannot_hear(a["tool"], a["id"] in listed)]
    late = [a for a in agents if not a["heard"] and not cannot_hear(a["tool"], a["id"] in listed)]
    out += ["", f"NOT HEARD {label}: {len(late)} of {len(agents)} helpers"]
    for a in late:
        out.append(f"  {a['name']}")
    if not late:
        out.append("  nobody")
    out += _query(sorting.HEARD, v["id"])
    if bare:   # a helper whose program has no hooks (or that a person listed) never hears: it is not waiting
        out += ["", f"CANNOT HEAR {label}: {len(bare)} of {len(agents)} helpers"]
        for a in bare:
            if a["tool"] in hooks.PROGRAMS:   # listed, but its program has hooks: the listing is why it cannot hear
                out.append(f"  {a['name']}: It is listed, so {DISPLAY_NAME} cannot tell it about changes.")
            else:
                out.append(f"  {a['name']}: {DISPLAY_NAME} has no hooks for {PROGRAM_NAMES.get(a['tool'], a['tool'])}, so it cannot hear.")
    gaps = [(a, _seconds_after(v.get("at"), a["heard_at"])) for a in agents if a["heard"]]
    slow = [(a, g) for a, g in gaps if g is not None and g >= LATE_SECONDS]
    out += ["", f"HEARD LATE {label}: {len(slow)} of {len(agents)} helpers"]
    out += [_late_lines(a, g) for a, g in slow] or ["  nobody"]
    out += _query(sorting.HEARD, v["id"])
    if said is not None:
        out += ["", f"SAID BACK {label}: {len(said)} of {len(agents)} helpers"]
        out += [f'  {r["agent"]}: said at {str(r["at"])[11:19]}: "{saidback.shown(r["line"]) or ""}"' for r in said] or ["  nobody"]
        out += _query(SAID_BACK, v["id"])
    c = res["coverage"]
    out += ["", f"{c['sorted']} of {c['with_work']} helpers with work sorted; "
                f"{c['heard']} of {c['with_work']} have heard {label}"
                + (f"; {len(bare)} cannot hear" if bare else "")]
    return out


# The clock the demo is read against: the example's own scripted time, a little after its last record,
# so the hours left to the deadline are the same on every run.
DEMO_NOW = "2026-11-28T11:30:00Z"


def demo_section(conn, changes_path) -> list[str]:
    """DEMO: "can we demo right now?" for the saved example's demo (docs/demo-check.md): the deadline,
    each step with its state and why, and the queries that read the steps and their runs. A copy
    with no demo (an older saved session) prints one line saying so."""
    from .cli import _change_line, _reason_line
    try:
        state = demostate.demo_state(conn, changes_path, now=DEMO_NOW)
    except demostate.DemoStateError as e:
        return ["", f"DEMO: none ({e})"]
    d = state["demo"]
    steps = state["steps"]
    out = ["", f"DEMO ({state['idea']['title']}): can we demo right now? Read at {DEMO_NOW[11:19]}, "
               f"the example's clock; the demo was confirmed by {d['signer']} at {d['at'][11:19]}.",
           f"  {state['deadline']['line']}"]
    for s in steps:
        out.append(f"  {s['number']}. {s['text']}  [{s['state']}]")
        out.append("     parts: " + ", ".join(p["title"] for p in s["parts"]))
        if s["state"] == demostate.BROKEN:
            out += [f"     broken: {_reason_line(r)}" for r in s["reasons"]]
        elif s["run"]:
            out.append(f"     last run: {s['run']['who']} at {s['run']['at'][11:19]}"
                       + (f", and {s['worked_means']}" if s["state"] == demostate.WORKED else ""))
        out += [f"     changed since the run: {_change_line(c)}" for c in s["changes"]]
    counts = {name: sum(1 for s in steps if s["state"] == name) for name in demostate.STATES}
    out.append("  " + ", ".join(f"{n} {name}" for name, n in counts.items() if n)
               + f" (of {len(steps)} steps; broken ones come first)")
    asked = {q["name"]: q for q in state["queries"]}
    for name, after in (("demo_steps", ""), ("runs", "What changed under a step since its run is read from the "
                       "change log, not the graph.")):
        out += _query(asked[name]["cypher"], "", after)
    out.append(f"  The other graph reads (the parts live now, and what is nested under or needed by each step's "
               f"parts) ask one link at a time like the sorting does; {state['reads']} graph reads in all.")
    return out


def event_section(conn, changes_path) -> list[str]:
    """EVENT: the example's event (docs/event-check.md): where its rules came from, each scoring line
    with what answers it, each required item with the steps that show it, and the queries that read
    the lines and the items. A copy with no event (an older saved session) prints one line saying so."""
    try:
        state = eventstate.event_state(conn, changes_path, now=DEMO_NOW)
    except demostate.DemoStateError as e:
        return ["", f"EVENT: none ({e})"]
    ev = state["event"]
    if ev is None:
        return ["", "EVENT: none (no event is confirmed)"]
    sources = ", ".join(f"{s['address']} (read {s['read']})" for s in ev["sources"])
    out = ["", f"EVENT ({ev['name']}): what answers each scoring line, and what shows each required item. "
               f"Confirmed by {ev['signed_by']} at {ev['at'][11:19]}; its rules came from {sources}.",
           f"  {state['clock']['line']}", f"  Scoring lines ({len(state['lines'])}):"]
    for ln in state["lines"]:
        by = ", ".join(p["title"] for p in ln["answered_by"])
        out.append(f"    {ln['points']} points, {ln['name']}: " + (by or eventstate.NOTHING_ANSWERS))
        out += [f"      does not count: {n['title']}: {n['why']}" for n in ln["not_counting"]]
    out.append(f"  Required items ({len(state['items'])}):")
    for it in state["items"]:
        by = ", ".join(f"step {s['title']!r} [{s['state'] or 'no demo state'}]" for s in it["shown_by"])
        out.append(f"    {it['words']}: " + (by or eventstate.NOTHING_SHOWS))
        out += [f"      does not count: step {n['title']!r}: {n['why']}" for n in it["not_counting"]]
    asked = {q["cypher"]: q for q in state["queries"]}
    for cypher in (eventstate.LINE_WALK, eventstate.ITEM_WALK):
        if cypher in asked:   # an event with no answers list never ran the two walks
            out += _query(cypher, "")
    out.append("  A mark says what the person who made it thinks answers a line or shows an item; nothing here judges whether it does.")
    return out


def research_section(conn, changes_path) -> list[str]:
    """RESEARCH: the example's research notes (docs/research.md, "Reading the notes"): each note with
    its source, who added it, what it links to, the changes citing it and the flags, then the queries
    that read them. A copy with no notes prints one line saying so."""
    kinds = load_kinds_file(EXAMPLE / "kinds.toml")
    if not researchstate.kinds_have_notes(kinds):
        return ["", "RESEARCH: none (this copy's kinds have no research notes)"]
    reader = demostate.Reader(conn)
    notes = researchstate.read_notes(reader, kinds)["notes"]
    card = researchstate.read_scorecard(reader, kinds, notes)
    score = (["  How would we score right now? A line the AI may check shows what it found and its proof; a line the team "
              "judges shows the team's answer, never a score:"] + ["    " + l for l in researchstate.scorecard_lines(card)]
             if card["lines"] else [])
    if not notes:
        return ["", "RESEARCH: none (no research notes)", *score]
    out = ["", f"RESEARCH ({len(notes)} {'note' if len(notes) == 1 else 'notes'}, newest first): what the team read, "
               "what it backs and who cites it.", *score]
    for n in notes:
        n["saved"] = researchstate.page_saved(Path(changes_path).parent, n["sha256"])
        out += ["  " + line for line in researchstate.note_lines(n)]
    for q in researchstate.QUERIES:
        out += _query(q["cypher"], "")
    out.append("  A note is a helper's or a person's claim; only a confirmed change that cites it makes the plan rest on it.")
    return out


def _parse(argv: list[str]) -> tuple[bool, list[str], str | None, str]:
    """(whatif, drops, sentence, pace); raises BadArgument."""
    pace = "instant"
    rest: list[str] = []
    i = 0
    while i < len(argv):
        if argv[i] == "--pace":
            if i + 1 >= len(argv):
                raise BadArgument("--pace needs a pace, such as 20 or \"20x until 11:01:30, 1x\"")
            pace = argv[i + 1]
            i += 2
        else:
            rest.append(argv[i])
            i += 1
    try:
        session.parse_pace(pace)
    except session.SessionError as e:
        raise BadArgument(str(e)) from None
    argv = rest
    if not argv:
        return False, [], None, pace
    if argv[0] != "whatif":
        raise BadArgument(f"unknown argument {argv[0]!r}; use ./try [--pace SPEC] or ./try whatif "
                          "[--drop NAME ...] [--sentence TEXT]")
    drops: list[str] = []
    sentence = None
    i = 1
    while i < len(argv):
        arg = argv[i]
        if arg == "--sentence":
            if i + 1 >= len(argv):
                raise BadArgument("--sentence needs a sentence")
            sentence = argv[i + 1]
            i += 2
        elif arg == "--drop":
            i += 1
            start = len(drops)
            while i < len(argv) and not argv[i].startswith("--"):
                drops.append(argv[i])
                i += 1
            if len(drops) == start:
                raise BadArgument("--drop needs at least one part name")
        else:
            raise BadArgument(f"unknown argument {arg!r}")
    if drops and sentence is None:
        raise BadArgument("--drop needs --sentence TEXT")
    return True, drops, sentence, pace


def _resolve(names: list[str], choices: list[dict]) -> list[str]:
    ids = []
    for name in names:
        key = name.strip().lower()
        found = [c for c in choices if key in (c["id"].lower(), (c["title"] or "").lower())]
        if not found and key.isdigit() and 1 <= int(key) <= len(choices):
            found = [choices[int(key) - 1]]
        if not found:
            raise BadArgument(f"no part named {name!r} in the current version")
        ids.append(found[0]["id"])
    return list(dict.fromkeys(ids))


def _play_example(root: Path, pace: str) -> Path:
    """Play the saved example into a fresh copy under `root`; its graph folder (the copy's change log
    is beside it)."""
    live = pace != "instant"
    summary = session.play(EXAMPLE, root, pace=pace, out=(lambda line: print(line, flush=True)) if live else None)
    if not summary.ok:
        raise ValueError("the saved example did not play cleanly: " + " ".join(summary.lines()))
    if live:
        print("\n".join(summary.lines()) + "\n", flush=True)
    return summary.path / "graph"


def run(argv: list[str], ask=input) -> list[str]:
    whatif, drops, sentence, pace = _parse(argv)
    root = Path(tempfile.mkdtemp(prefix="try-"))
    try:
        graph = _play_example(root, pace)
        conn = relate.connect(str(graph), read_only=True)
        try:
            return _answer(conn, whatif, drops, sentence, ask, graph.parent / "changes.jsonl")
        finally:
            conn.close()
    except session.SessionError as e:
        raise ValueError(str(e)) from None
    finally:
        if os.environ.get("KEEP") == "1":
            print(f"kept: {root}", file=sys.stderr)
        else:
            shutil.rmtree(root, ignore_errors=True)


def _answer(conn, whatif: bool, drops: list[str], sentence: str | None, ask, changes_path=None) -> list[str]:
    current = sorting.current_versions(conn)
    if len(current) != 1:
        raise BadArgument("the example has no single current version")
    vid = current[0]["id"]
    if not whatif:
        lines = report(_leave_out_ended(conn, sorting.sort_version(conn, vid), changes_path), _said_back(conn, vid), _listed_ids(conn))
        return lines + demo_section(conn, changes_path) + event_section(conn, changes_path) \
            + research_section(conn, changes_path) if changes_path else lines
    choices = sorting.live_choices(conn)
    if sentence is None:
        lines = [f"Parts of {_label(vid)}:"] + [f"  {n}. {c['title']}" for n, c in enumerate(choices, 1)]
        print("\n".join(lines))
        raw = ask("Which are dropped? (names or numbers, separated by commas): ")
        drops = [p for p in raw.split(",") if p.strip()]
        sentence = ask("The draft sentence: ").strip()
        if not sentence:
            raise BadArgument("the draft needs a sentence")
    res = sorting.what_if(conn, vid, sentence, _resolve(drops, choices))
    return report(_leave_out_ended(conn, res, changes_path, signed=False), listed=_listed_ids(conn)) + ["", "Nothing was saved: the draft was added in a batch of changes and thrown away; "
                              "the store is exactly as it was."]


def main(argv: list[str] | None = None) -> int:
    try:
        lines = run(sys.argv[1:] if argv is None else argv)
    except (BadArgument, ValueError) as e:
        print(str(e))
        return 1
    except EOFError:
        print("no answer given")
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
