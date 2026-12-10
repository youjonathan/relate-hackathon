"""The team's plan, read for the run: which parts exist, which can start, which are taken."""
from __future__ import annotations

import json
from pathlib import Path

from gatekeeper import rights, sessions, sorting
from gatekeeper.copy import Copy, CopyError
from gatekeeper.pagedata import PageDataError, ReadOnlyConnection
from gatekeeper.overnight.layout import OvernightError, read_json, write_json

# Read-only questions `sorting` does not have. Each starts with MATCH, as the read-only server needs.
IDEAS = "MATCH (i:Idea) RETURN i.id AS id, i.title AS title ORDER BY id"

IDEA_VERSIONS = (
    "MATCH (v:Version)-[:OF]->(:Idea {id: $i}) OPTIONAL MATCH (v)-[:SIGNED_BY]->(s:Person) "
    "RETURN v.id AS id, v.sentence AS sentence, v.at AS at, s.name AS signer, v.part_notes AS part_notes, "
    f"{sorting._CURRENT % 'v'} AS current ORDER BY id")

# every part nested under one of the given items, drops ignored (the idea's parts, live or not)
IDEA_PART_STEP = (
    "MATCH (c:Choice)-[:PART_OF]->(p) WHERE p.id IN $frontier "
    "RETURN DISTINCT c.id AS id, c.title AS title, p.id AS parent ORDER BY id, parent")

NESTED = (
    "MATCH (c:Choice)-[:PART_OF]->(p:Choice) WHERE c.id IN $ids AND p.id IN $ids "
    "RETURN c.id AS child, p.id AS parent ORDER BY child, parent")

NEEDS_ALL = (
    "MATCH (x:Choice)-[:NEEDS]->(y:Choice) RETURN x.id AS id, y.id AS needs, y.title AS title ORDER BY id, needs")

PART_TITLES = "MATCH (c:Choice) RETURN c.id AS id, c.title AS title ORDER BY id"

PLAN_QUERIES = {"ideas": IDEAS, "idea_versions": IDEA_VERSIONS, "idea_part_step": IDEA_PART_STEP,
                "nested": NESTED, "needs_all": NEEDS_ALL, "part_titles": PART_TITLES}


def _open(copy_dir):
    try:
        copy = Copy.open(copy_dir)
        return copy, ReadOnlyConnection(copy.graph_dir)
    except (CopyError, PageDataError) as e:
        raise OvernightError(str(e)) from None


def _idea_of(conn, idea: str | None) -> str:
    """The idea as `demo` takes it: the one given, else the copy's only idea."""
    ideas = [r["id"] for r in sorting.run(conn, IDEAS)]
    if idea is not None:
        if idea not in ideas:
            raise OvernightError(f"there is no idea {idea} in this copy")
        return idea
    if not ideas:
        raise OvernightError("this copy has no idea yet")
    if len(ideas) > 1:
        raise OvernightError(f"this copy has {len(ideas)} ideas; give --idea ID")
    return ideas[0]


def _notes(rows: list[dict]) -> dict[str, str]:
    """Each part's signed note: from the newest version that has one for it (current versions first)."""
    out: dict[str, str] = {}
    for r in sorted(rows, key=lambda r: (bool(r["current"]), r["at"] or "", r["id"]), reverse=True):
        try:
            listed = json.loads(r["part_notes"]) if isinstance(r["part_notes"], str) else []
        except ValueError:
            listed = []
        for e in listed if isinstance(listed, list) else []:
            if isinstance(e, list) and len(e) == 2 and all(isinstance(x, str) for x in e):
                out.setdefault(e[0], e[1])
    return out


def _needs_reach(edges: dict[str, list[str]], start: str) -> list[str]:
    """Every part `start` needs, through NEEDS at any depth (start itself left out), nearest first."""
    seen, order, frontier = {start}, [], [start]
    while frontier:
        new = []
        for p in frontier:
            for n in edges.get(p, []):
                if n not in seen:
                    seen.add(n)
                    order.append(n)
                    new.append(n)
        frontier = new
    return order


def _taken(conn, copy_name: str) -> dict[str, dict]:
    """part id -> the session still running whose latest task serves it (an ended session never counts)."""
    out: dict[str, dict] = {}
    for s in sessions.read_sessions(conn, copy_name)["sessions"]:
        if s["ended"] or not s["task"]:
            continue
        for p in s["task"]["serves"]:
            out.setdefault(p["id"], {"session": s["session"], "agent": s["agent"], "program": s["program"]})
    return out


def _read(copy_dir: Path, idea: str | None) -> tuple[dict, set[str]]:
    """The plan, and the ids live under any current version (the plan itself has no parts in a fork)."""
    copy, conn = _open(copy_dir)
    try:
        idea_id = _idea_of(conn, idea)
        vrows = sorting.run(conn, IDEA_VERSIONS, {"i": idea_id})
        current = [r for r in vrows if r["current"]]
        versions = [{"id": r["id"], "sentence": r["sentence"], "signer": r["signer"], "at": r["at"]}
                    for r in current]
        live: dict[str, dict] = {}
        for v in current:
            for cid, f in sorting.live_under(conn, v["id"])[0].items():
                live.setdefault(cid, {"title": f["title"], "parent": None if f["parent"] == v["id"] else f["parent"]})
        everything, _ = sorting._spread(conn, IDEA_PART_STEP, {}, [r["id"] for r in vrows])
        titles = {r["id"]: r["title"] for r in sorting.run(conn, PART_TITLES)}
        not_live = [{"id": c, "title": f["title"]} for c, f in sorted(everything.items()) if c not in live]
        fork = len(current) >= 2
        parts: list[dict] = []
        if live and not fork:
            ids = sorted(live)
            has_child = {r["parent"] for r in sorting.run(conn, NESTED, {"ids": ids})}
            edges: dict[str, list[str]] = {}
            for r in sorting.run(conn, NEEDS_ALL):
                edges.setdefault(r["id"], []).append(r["needs"])
            notes = _notes(vrows)
            taken = _taken(conn, copy.name)
            for cid in ids:
                parts.append({
                    "id": cid, "title": live[cid]["title"], "note": notes.get(cid, ""),
                    "parent": live[cid]["parent"], "leaf": cid not in has_child,
                    "needs": list(edges.get(cid, [])),
                    "blocked_by": [{"id": n, "title": titles.get(n, n)}
                                   for n in _needs_reach(edges, cid) if n not in live],
                    "taken_by": taken.get(cid)})
        return ({"idea": idea_id, "versions": versions, "fork": fork, "parts": parts, "not_live": not_live},
                set(live))
    except (PageDataError, ValueError) as e:  # a read that fails is one plain line
        raise OvernightError(str(e)) from None
    finally:
        conn.close()


def read_plan(copy_dir: Path, idea: str | None = None) -> dict:
    """The plan of the copy at `copy_dir`, read-only (no lock, while `up` runs). `idea` defaults to the
    one idea there is. Returns {"idea", "versions": [{"id","sentence","signer","at"}], "fork": bool,
    "parts": [{"id","title","note","parent","leaf": bool,"needs": [ids],"blocked_by": [{"id","title"}],
    "taken_by": null|{"session","agent","program"}}], "not_live": [{"id","title"}]}. A fork is two
    current versions of the idea.

    A fork has no parts: the run starts nothing until a person picks a version. A part's `note` is its
    signed note from the newest version that has one ("" if none); `parent` is the nearest part it is
    nested under (null for a top part); `blocked_by` follows NEEDS at any depth to parts that are not
    live; `taken_by.agent` is the Agent's id."""
    return _read(copy_dir, idea)[0]


def _word(text: str) -> str:
    return " ".join(str(text).split()).casefold()


def pick(plan: dict, wanted: list[str]) -> tuple[list[dict], list[str]]:
    """The parts of `plan` matched by id or by exact title (any case), in the order wanted, and one
    plain error line for each wanted entry that matched nothing (or matched twice, or is a dropped part).
    A picked parent part stays one part; the same part wanted twice is picked once."""
    picked: list[dict] = []
    errors: list[str] = []
    for w in wanted:
        by_id = [p for p in plan["parts"] if p["id"] == w]
        found = by_id or [p for p in plan["parts"] if _word(p["title"]) == _word(w)]
        if len(found) > 1:
            ids = ", ".join(p["id"] for p in found)
            errors.append(f"'{w}' matches {len(found)} parts; give one of their ids ({ids})")
        elif not found:
            gone = [n for n in plan["not_live"] if n["id"] == w or _word(n["title"]) == _word(w)]
            errors.append(f"{w} is not in the current plan" if gone else f"no part matches '{w}'")
        elif found[0] not in picked:
            picked.append(found[0])
    return picked, errors


def _names(titles: list[str]) -> str:
    return titles[0] if len(titles) == 1 else ", ".join(titles[:-1]) + " and " + titles[-1]


def why_not(plan: dict, part: dict, tonight: dict, picked: list[dict] | None = None) -> str | None:
    """One plain line saying why a picked part cannot start now, or None when it can. `tonight` is as
    for `next_parts`; it may also carry "picked": set of ids picked tonight. Which parts are picked
    tonight comes from `tonight["picked"]`, else from `picked`; with neither, a needed live part
    counts as picked (the part waits for it)."""
    pid = part["id"]
    for key, line in (("running", "running: a helper already works on it tonight"),
                      ("merged", "merged: it is already done tonight"),
                      ("finished", "finished: its helper is done and waits to be merged"),
                      ("skipped", "skipped: it was left out earlier tonight")):
        if pid in tonight.get(key, ()):
            return line
    taken = part.get("taken_by")
    if taken and taken["session"] not in tonight.get("sessions", ()) \
            and taken["session"] not in tonight.get("stale_sessions", ()):
        return "taken: a session that is still running works on it"
    if part["blocked_by"]:
        gone = [b["title"] for b in part["blocked_by"]]
        return f"blocked: it needs {_names(gone)}, " + ("which is" if len(gone) == 1 else "which are") \
            + " no longer in the plan"
    live = {p["id"]: p for p in plan["parts"]}
    if "picked" in tonight:
        tonight_ids = set(tonight["picked"])
    elif picked is not None:
        tonight_ids = {p["id"] for p in picked}
    else:
        tonight_ids = None
    for n in part["needs"]:
        if n not in live or n in tonight.get("merged", ()):
            continue
        title = live[n]["title"]
        if n in tonight.get("skipped", ()):
            return f"needs {title}, which was skipped tonight"
        if tonight_ids is None or n in tonight_ids:
            return f"waits for {title} to be merged tonight"
        return f"needs {title}, which is not in tonight's parts"
    return None


def next_parts(plan: dict, picked: list[dict], tonight: dict) -> list[dict]:
    """The picked parts that can start now, in order. `tonight` is {"running": set, "finished": set,
    "merged": set, "skipped": set} of part ids, and may carry "sessions": set of the run's own session
    ids (a missing key is empty), and "stale_sessions": set of session ids of helpers from earlier runs
    that are gone without an Ended record (a part taken by one of them is not taken). Blocked and taken
    parts are left out. Agrees with `why_not`."""
    return [p for p in picked if why_not(plan, p, tonight, picked) is None]


def still_live(copy_dir: Path, part_id: str, idea: str | None = None) -> bool:
    """True while the part is still live in the plan (read again just before a helper starts). In a fork
    a part live under any current version is still live (the fork itself keeps the run from starting
    anything; this answers only whether the part was dropped)."""
    return part_id in _read(copy_dir, idea)[1]


RIGHTS_FILE = "rights.json"  # in the run's folder: the Rights the run last read, for the summary's cards


def save_rights(run_root: Path, force: dict) -> None:
    """Keep the Rights the run read in its folder, where the summary reads them; a folder that cannot be written adds nothing."""
    try:
        write_json(Path(run_root) / RIGHTS_FILE, force)
    except OSError:
        pass


def saved_rights(run_root: Path, copy_dir: Path) -> dict:
    """The Rights the run saved when it read them (`save_rights`); today's record in the copy when the run saved none or the file is unreadable."""
    saved = read_json(Path(run_root) / RIGHTS_FILE)
    if saved and isinstance(saved.get("lines"), dict) and isinstance(saved.get("classes"), dict):
        return saved
    return read_rights(copy_dir)


def read_rights(copy_dir: Path) -> dict:
    """The team's Rights in force (`rights.in_force`) in the copy at `copy_dir`, read-only. The starter's
    when the copy cannot be read."""
    try:
        copy, conn = _open(copy_dir)
    except Exception:  # a copy that cannot be opened has the starter's
        return rights.starter_in_force()
    try:
        return rights.in_force(conn)
    except Exception:
        return rights.starter_in_force()
    finally:
        conn.close()
