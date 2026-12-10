"""Which listed helpers are out of the counts of a change (`docs/listed-helpers.md`, "Ending a listing").

A listed helper sends no signal, so only the person who listed it can say it is gone: a signed `end-listing`
statement writes `ENDED_BY` from the Agent to that Person. From the ending on, the helper is out of the counts
of every change signed after it: Python, the JavaScript mirror, `./try` and every screen read this one rule.
A finished sub-helper (`finished_in`) is out of the counts of a version it has not heard, whatever the order.
Order is the change log's, never a clock: a change is "after" the ending when the change's own record saw the
ending's record (`records.saw`), as `pagedata` orders hearing. Earlier changes keep their history."""

from . import changes as changes_mod
from . import event
from . import labels as labels_mod
from . import sorting
from .records import RecordError, saw

LINK = "ENDED_BY"
ENDED = (
    "MATCH (a:Agent)-[:ENDED_BY]->(p:Person) RETURN a.id AS agent, p.name AS by ORDER BY agent")


FINISHED = (
    "MATCH (a:Agent)-[:ENDED]->(e:Ended) WHERE NOT EXISTS { MATCH (a)-[:REGISTERED]->(:Session) } "
    "RETURN a.id AS agent, max(e.at) AS at ORDER BY agent")


ACTIVE = (   # the times an Agent was active: the work it took and the changes it heard (what `last_seen` is built from); a sub-helper's resume mark (a Heard with no OF) counts too
    "MATCH (a:Agent)-[:TOOK]->(w:Work) RETURN a.id AS agent, w.at AS at",
    "MATCH (a:Agent)-[:HEARD]->(h:Heard) RETURN a.id AS agent, h.at AS at")


def records_of(entries: list[dict]) -> dict[str, dict]:
    """{Agent id: the first change-log record (own or received) that ends its listing}, by copy name and number."""
    found: dict[str, dict] = {}
    for e in entries:
        if e.get("kind") not in ("own", "received"):
            continue
        rec = e["record"]
        act = rec.get("action")
        if not isinstance(act, dict) or act.get("action") != "person_statement":
            continue
        try:
            st = event.parse(act.get("statement"))
        except Exception:
            continue
        if isinstance(st, event.EndingStatement):
            old = found.get(st.agent)
            if old is None or (rec["copy"], rec["seq"]) < (old["copy"], old["seq"]):
                found[st.agent] = rec
    return found


def endings(entries: list[dict], by: dict[str, str]) -> dict[str, dict]:
    """{Agent id: {"by": the person's name, "at": the time of the ending's record or None, "rec": that record or None}}
    for each helper the graph says ended (`by`: Agent id -> Person name)."""
    recs = records_of(entries)
    return {a: {"by": who, "at": recs[a].get("at") if a in recs else None, "rec": recs.get(a)} for a, who in by.items()}


def signing_record(entries: list[dict], version_id: str) -> dict | None:
    """The first record (lowest copy name, then number) that signed this version, or None."""
    best = None
    for e in entries:
        if e.get("kind") not in ("own", "received"):
            continue
        rec = e["record"]
        act = rec.get("action")
        if not isinstance(act, dict) or act.get("action") != "change_of_mind":
            continue
        try:
            st = changes_mod.parse_statement(act["statement"])
        except changes_mod.ChangeError:
            continue
        if st.version == version_id and (best is None or (rec["copy"], rec["seq"]) < (best["copy"], best["seq"])):
            best = rec
    return best


def out_of(entries: list[dict], version_id: str | None, ended: dict[str, dict]) -> frozenset[str]:
    """The ended helpers that are out of this version's counts: the version's signing record saw the ending's.
    A version asked about with no id (a draft that is not signed yet) is after every ending. An ending or a
    signing the log does not hold cannot be ordered, so the helper stays in."""
    if not ended:
        return frozenset()
    if version_id is None:
        return frozenset(a for a, info in ended.items() if info["rec"] is not None)
    sign = signing_record(entries, version_id)
    if sign is None:
        return frozenset()
    sign = {**sign, "seen": sign.get("seen") or {}}
    return frozenset(a for a, info in ended.items() if info["rec"] is not None and saw(sign, info["rec"]))


def finished_in(conn) -> dict[str, str | None]:
    """{Agent id: the time of its latest end} for each finished sub-helper: an Agent with an ENDED link and no
    REGISTERED link (a main session's end always comes with its Session item), and whose latest end is not before its
    latest activity (a sub-helper resumed after its end is running again, so not finished until it ends again; the same second counts as
    not before, since a sub-helper's last step and its end often share a second). An end with no
    time cannot be compared: finished only when the Agent has no dated activity at all. A copy whose kinds lack either link
    has none."""
    try:
        ends = {r["agent"]: r["at"] if isinstance(r["at"], str) else None for r in sorting.run(conn, FINISHED)}
    except Exception:
        return {}
    if not ends:
        return {}
    last: dict[str, str] = {}   # the latest dated activity of each Agent (an activity record with no time says nothing about order)
    for query in ACTIVE:
        try:
            rows = sorting.run(conn, query)
        except Exception:  # a copy without Work or Heard has no such activity to compare
            continue
        for r in rows:
            if isinstance(r["at"], str) and r["at"]:
                last[r["agent"]] = max(last.get(r["agent"], ""), r["at"])
    return {a: at for a, at in ends.items() if a not in last or (at is not None and at >= last[a])}


def finished_out(res: dict, finished, signed: bool = True) -> frozenset[str]:
    """The finished sub-helpers that are out of this sorting's counts: the ones that have not heard the version
    (a draft: nobody has heard it, so every finished one). One that heard it stays in, as heard."""
    return frozenset(a["id"] for a in res["agents"] if a["id"] in finished and not (signed and a["heard"]))


def leave_out(res: dict, out: frozenset[str]) -> dict:
    """The sorting `res` without the helpers in `out`, its coverage counted again."""
    if not out:
        return res
    agents = [a for a in res["agents"] if a["id"] not in out]
    coverage = {"with_work": len(agents), "sorted": sum(1 for a in agents if a["answer"]),
                "heard": sum(1 for a in agents if a["heard"])}
    return {**res, "agents": agents, "coverage": coverage}


def leave_out_ended(conn, res: dict, changes_path, signed: bool = True) -> dict:
    """The sorting `res` without the helpers whose listing ended before this change was signed; a draft (`signed`
    false) is after every ending. The one rule `./try`, the New change preview and `change-draft` all use. A copy whose
    kinds lack `ENDED_BY`, or a log that cannot be read, leaves the listings in. A finished sub-helper that has not
    heard the change is left out too (`finished_out`), whatever the log says."""
    res = leave_out(res, finished_out(res, finished_in(conn), signed))
    try:
        by = {r["agent"]: r["by"] for r in conn.execute(ENDED).fetchall()}
    except Exception:
        return res
    if not by or changes_path is None:
        return res
    try:
        entries = labels_mod.read_log(changes_path)
    except (OSError, UnicodeDecodeError, RecordError):
        return res
    return leave_out(res, out_of(entries, res["version"]["id"] if signed else None, endings(entries, by)))
