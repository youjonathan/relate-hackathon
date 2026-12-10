"""What a helper hears about open questions (docs/hooks.md, "Open questions").

`hooks.py` calls this module from a few places and holds none of its logic: `facts` reads the graph
(in `view_on`, on any connection that `sorting.run` takes), and every other function builds words
from those facts alone. Words are said only in `tell` and `stop` modes (the callers), only when the
`questions` switch is on in the hook's own process (`switches.on`), and only about questions that
exist: a graph with no Question gives no facts, so the text is what it was before questions.

A hook run loads neither `pagedata` nor `sorting`, so this module imports neither; the queries here
are plain Cypher that Relate's read-only server takes (each starts with MATCH).

"Set aside" is read, never written: an option is set aside when its question has a Pick and the
option is not the one picked. A person's signed sentence travels word for word; every title is
quoted and cut the way a part's is (`hooks.quoted`)."""

import json
import shlex
import sys
import time
from pathlib import Path

from . import hooks, saidback, switches
from .name import DISPLAY_NAME

SWITCH = "questions"
OPTIONS_SHOWN = 6  # the most options named for one question
QUESTIONS_SHOWN = 6  # the most open questions named at a session's start
NOTES_SHOWN = 5  # the most notes a pick's line names

EXISTS = "MATCH (q:Question) RETURN q.id AS id LIMIT 1"
ASKED = ("MATCH (v:Version)-[:ASKS]->(q:Question) WHERE v.id IN $ids "
         "RETURN v.id AS version, q.id AS id, q.title AS title, q.at AS at ORDER BY at, id")
OPTIONS_OF = ("MATCH (o:Option)-[:OPTION_OF]->(q:Question) WHERE q.id IN $ids "
              "RETURN q.id AS question, o.id AS id, o.title AS title, o.at AS at ORDER BY at, id")
PICKS_OF_VERSIONS = ("MATCH (v:Version)-[:PICKS]->(p:Pick)-[:PICK_OF]->(q:Question) WHERE v.id IN $ids "
                     "RETURN p.id AS id, p.at AS at, p.rested AS rested, v.id AS version, v.sentence AS sentence, "
                     "q.id AS question, q.title AS question_title ORDER BY at, id")
PICKS_OF_QUESTIONS = ("MATCH (v:Version)-[:PICKS]->(p:Pick)-[:PICK_OF]->(q:Question) WHERE q.id IN $ids "
                      "RETURN p.id AS id, p.at AS at, p.rested AS rested, v.id AS version, v.sentence AS sentence, "
                      "q.id AS question, q.title AS question_title ORDER BY at, id")
PICKED = ("MATCH (p:Pick)-[:PICKED]->(o:Option) WHERE p.id IN $ids "
          "RETURN p.id AS pick, o.id AS option, o.title AS title")
BECAME = ("MATCH (p:Pick)-[:BECAME]->(c:Choice) WHERE p.id IN $ids "
          "RETURN p.id AS pick, c.id AS id, c.title AS title")
RESTED = ("MATCH (p:Pick)-[:RESTED_ON]->(n:ResearchNote) WHERE p.id IN $ids "
          "RETURN p.id AS pick, n.id AS id, n.title AS title ORDER BY id")
SIGNERS = ("MATCH (v:Version)-[:SIGNED_BY]->(s:Person) WHERE v.id IN $ids "
           "RETURN v.id AS version, s.name AS signer")
AGENT_OPTIONS = ("MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work)-[:SERVES]->(o:Option)-[:OPTION_OF]->(q:Question) "
                 "RETURN w.id AS work, w.title AS work_title, o.id AS option, o.title AS option_title, "
                 "q.id AS question, q.title AS question_title ORDER BY work")
OPTION = ("MATCH (o:Option {id: $id})-[:OPTION_OF]->(q:Question) "
          "RETURN o.title AS title, q.id AS question, q.title AS question_title")
VERSIONS_AT = "MATCH (v:Version) WHERE v.id IN $ids RETURN v.id AS id, v.at AS at ORDER BY at, id"
HEARD_OF = "MATCH (:Agent {id: $a})-[:HEARD]->(:Heard)-[:OF]->(v:Version) RETURN DISTINCT v.id AS id"
REPLACED_VERSIONS = "MATCH (n:Version)-[:REPLACES]->(o:Version) RETURN o.id AS older, n.id AS newer"
CURRENT_VERSIONS = "MATCH (v:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(v) } RETURN v.id AS id"
OPEN_QUESTIONS = ("MATCH (q:Question) WHERE NOT EXISTS { MATCH (:Pick)-[:PICK_OF]->(q) } "
                  "RETURN q.id AS id, q.title AS title, q.at AS at ORDER BY at, id")


def on(copy_dir) -> bool:
    """Whether the `questions` switch is on for this copy: the file's line, `RELATE_SWITCHES_ON` and the names
    `up` wrote in the copy folder for its run (`switches.is_on`). `copy_dir` None is for a text built with no copy."""
    return switches.on(SWITCH, copy_dir)


def _run(conn, statement: str, params: dict | None = None) -> list[dict]:
    """The rows of a statement on a Relate connection, or on a function(statement, params) -> rows
    (what `sorting.run` does, without loading `sorting`)."""
    if callable(conn):
        return conn(statement, params or {})
    return [r.data() for r in conn.execute(statement, params or {}).fetchall()]


# ---- reading the graph ----------------------------------------------------------------------

def _options_of(conn, question_ids) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {q: [] for q in question_ids}
    if question_ids:
        for r in _run(conn, OPTIONS_OF, {"ids": sorted(question_ids)}):
            out[r["question"]].append({"id": r["id"], "title": r["title"]})
    return out


def _picks(conn, statement: str, ids: list[str]) -> list[dict]:
    """Each pick the statement finds, with its option, the part it became, the notes it rests on and
    who made it (the signer of its version)."""
    if not ids:
        return []
    picks = {r["id"]: {**r, "option": None, "option_title": None, "part": None, "part_title": None,
                       "notes": [], "signer": None} for r in _run(conn, statement, {"ids": sorted(ids)})}
    if not picks:
        return []
    keys = {"ids": sorted(picks)}
    for r in _run(conn, PICKED, keys):
        picks[r["pick"]].update(option=r["option"], option_title=r["title"])
    for r in _run(conn, BECAME, keys):
        picks[r["pick"]].update(part=r["id"], part_title=r["title"])
    for r in _run(conn, RESTED, keys):
        picks[r["pick"]]["notes"].append({"id": r["id"], "title": r["title"]})
    signers = {r["version"]: r["signer"] for r in _run(conn, SIGNERS, {"ids": sorted({p["version"] for p in picks.values()})})}
    for p in picks.values():
        p["signer"] = signers.get(p["version"])
    return sorted(picks.values(), key=lambda p: (p["at"] or "", p["id"]))


def _newest(picks: list[dict]) -> dict | None:
    """The pick that decides a question: the newest by time, then id."""
    return max(picks, key=lambda p: (p["at"] or "", p["id"])) if picks else None


def _state(option_id: str, deciding: dict | None) -> str:
    if deciding is None:
        return "open"
    return "picked" if deciding["option"] == option_id else "set aside"


def _mine(row: dict, pick: dict | None) -> dict:
    """One of this Agent's Works on an option, against a pick (None: the question is open)."""
    out = {"work": row["work"], "work_title": row["work_title"], "option": row["option"],
           "option_title": row["option_title"], "question": row["question"],
           "question_title": row["question_title"], "state": _state(row["option"], pick),
           "by": None, "at": None, "version": None, "sentence": None, "part": None, "part_title": None,
           "picked_title": None}
    if pick is not None:
        out.update(by=pick["signer"], at=pick["at"], version=pick["version"], sentence=pick["sentence"],
                   part=pick["part"], part_title=pick["part_title"], picked_title=pick["option_title"])
    return out


def facts(conn, agent_id: str, version_ids) -> dict:
    """What a view needs to tell about questions, or `{}` when the copy has no Question item (one
    cheap query first). `versions` gives, for each current version id, `asks` (the questions it
    asks, each with its options), `picks` (the picks it makes: question, option, the part it became,
    `rested`, the notes, the options set aside) and `mine` (this Agent's Works on an option of a
    question it picks); `options` is this Agent's Works on options, each with its state and, once
    picked, the pick's signer, time, version and sentence; `open_questions` is each question with no
    pick and its options. When the pick that decides one of this Agent's options sits in a version
    that is no longer current, and the Agent has heard neither it nor a version that replaces it, that
    `mine` entry is put on the newest current version, so the Agent hears it once. Never writes."""
    if not _run(conn, EXISTS):
        return {}
    ids = sorted(version_ids)
    mine_rows = _run(conn, AGENT_OPTIONS, {"a": agent_id})
    asked = _run(conn, ASKED, {"ids": ids}) if ids else []
    made = _picks(conn, PICKS_OF_VERSIONS, ids)
    wanted = {r["question"] for r in mine_rows} | {r["id"] for r in asked} | {p["question"] for p in made}
    options = _options_of(conn, wanted)
    versions = {v: {"asks": [], "picks": [], "mine": []} for v in ids}
    for r in asked:
        versions[r["version"]]["asks"].append({"id": r["id"], "title": r["title"], "options": options[r["id"]]})
    for p in made:
        versions[p["version"]]["picks"].append({
            "question": p["question"], "question_title": p["question_title"], "option": p["option"],
            "option_title": p["option_title"], "part": p["part"], "part_title": p["part_title"],
            "rested": p["rested"], "notes": [n["title"] for n in p["notes"]],
            "set_aside": [o for o in options[p["question"]] if o["id"] != p["option"]]})
        versions[p["version"]]["mine"] += [_mine(r, p) for r in mine_rows if r["question"] == p["question"]]
    by_question: dict[str, list[dict]] = {}
    for p in _picks(conn, PICKS_OF_QUESTIONS, sorted({r["question"] for r in mine_rows})):
        by_question.setdefault(p["question"], []).append(p)
    _carry_replaced(conn, agent_id, ids, mine_rows, by_question, versions)
    rows = _run(conn, OPEN_QUESTIONS)
    shown = _options_of(conn, [r["id"] for r in rows])
    return {"versions": versions,
            "options": [_mine(r, _newest(by_question.get(r["question"], []))) for r in mine_rows],
            "open_questions": [{"id": r["id"], "title": r["title"], "options": shown[r["id"]]} for r in rows]}


def _carry_replaced(conn, agent_id: str, ids: list[str], mine_rows: list[dict], by_question: dict,
                    versions: dict) -> None:
    """Put this Agent's `mine` entry for a pick whose version has been replaced on the newest current
    version among the pick's version and the versions that replace it (the newest current version
    overall when none of them is current), unless the Agent has heard a version of that chain that is
    no longer current (the rule `questionstate` reads "heard the pick" by). When the Agent has heard
    a current version of the chain the entry stays on it: the hooks tell no heard version again, and
    the AI helpers screen shows what the Agent was told."""
    gone = {q: p for q, p in ((q, _newest(ps)) for q, ps in by_question.items()) if p and p["version"] not in versions}
    if not (ids and gone and any(r["question"] in gone for r in mine_rows)):
        return
    at = {r["id"]: r["at"] or "" for r in _run(conn, VERSIONS_AT, {"ids": sorted({*ids, *(p["version"] for p in gone.values())})})}
    newest_of = lambda some: max(some, key=lambda i: (at.get(i, ""), i))  # noqa: E731
    newer_of: dict[str, set[str]] = {}
    for r in _run(conn, REPLACED_VERSIONS):
        newer_of.setdefault(r["older"], set()).add(r["newer"])
    heard = {r["id"] for r in _run(conn, HEARD_OF, {"a": agent_id})}
    for r in mine_rows:
        p = gone.get(r["question"])
        if not p:
            continue
        chain = _from_version(p["version"], newer_of)
        current = chain & set(ids)
        if (chain & heard) - current:
            continue
        versions[newest_of(current or ids)]["mine"].append(_mine(r, p))


def _from_version(version: str, newer_of: dict[str, set[str]]) -> set[str]:
    """The version and every version that replaces it, one after another."""
    seen, todo = {version}, [version]
    while todo:
        for n in newer_of.get(todo.pop(), ()):
            if n not in seen:
                seen.add(n)
                todo.append(n)
    return seen


def option_info(conn, option_id: str) -> dict:
    """What `claim --option` and the gatekeeper's `option` operation need: whether an Option has this
    id, its question, and its state (`open`, `picked` or `set aside`) with, once picked, the signer's
    name and the part it became. Never writes."""
    rows = _run(conn, OPTION, {"id": option_id})
    if not rows:
        return {"found": False, "question": None, "question_title": None, "state": None, "part": None,
                "part_title": None, "option_title": None, "by": None}
    r = rows[0]
    pick = _newest(_picks(conn, PICKS_OF_QUESTIONS, [r["question"]]))
    return {"found": True, "question": r["question"], "question_title": r["question_title"],
            "option_title": r["title"], "state": _state(option_id, pick),
            "part": pick["part"] if pick and pick["option"] == option_id else None,
            "part_title": pick["part_title"] if pick and pick["option"] == option_id else None,
            "by": pick["signer"] if pick else None}


def read_option(copy_dir, option_id: str) -> dict:
    """`option_info` through Relate's read-only server (a running `up` that predates the operation)."""
    from .pagedata import ReadOnlyConnection
    conn = ReadOnlyConnection(Path(copy_dir) / "graph")
    try:
        return option_info(conn, option_id)
    finally:
        conn.close()


# ---- the words ------------------------------------------------------------------------------

def claim_option_command(copy_dir, session: str = "SESSION_ID") -> str:
    """The command that takes a task on an option, with the copy and the session filled in."""
    src = Path(__file__).resolve().parents[1]
    return (f"PYTHONPATH={shlex.quote(str(src))} {shlex.quote(sys.executable)} -m {hooks.MODULE} claim "
            f"--copy {shlex.quote(str(copy_dir))} --session {shlex.quote(session)} "
            "--option OPTION_ID \"task title\"")


def _option_names(options: list[dict]) -> str:
    names = [f"{hooks.quoted(o['title'])} ({hooks.plain(o['id'], 64)})" for o in options[:OPTIONS_SHOWN]]
    more = f" and {len(options) - OPTIONS_SHOWN} more" if len(options) > OPTIONS_SHOWN else ""
    return ", ".join(names) + more


def _titles(options: list[dict], key: str = "title") -> str:
    names = [hooks.quoted(o[key]) for o in options[:OPTIONS_SHOWN]]
    more = f" and {len(options) - OPTIONS_SHOWN} more" if len(options) > OPTIONS_SHOWN else ""
    return ", ".join(names) + more


def _command_sentence(copy_dir, session: str) -> str:
    return ("Work for one option is kept on its own branch, and its task is recorded with this command: "
            + claim_option_command(copy_dir, session))


def asks_lines(asks: list[dict], copy_dir=None, session: str = "SESSION_ID") -> list[str]:
    """One line for each question a version asks, then (when the command can be given) the line that
    names the command. (It never says "is recorded by running:", the words the stand-in helper reads a
    say-back command after.)"""
    lines = [f"This change asks a question that is not settled: {hooks.quoted(a['title'])} "
             f"({hooks.plain(a['id'], 64)}). Its options: {_option_names(a['options'])}." for a in asks]
    if lines and copy_dir is not None:
        lines.append(_command_sentence(copy_dir, session))
    return lines


def picks_lines(picks: list[dict], signer: str) -> list[str]:
    """One line for each question a version settles: who picked what, the part it joins the plan as,
    what is set aside and kept, and what the pick rests on."""
    lines = []
    for p in picks:
        part = (f", which joins the plan as the part {hooks.quoted(p['part_title'])} ({hooks.plain(p['part'], 64)})"
                if p.get("part") else "")
        line = (f"This change settles the question {hooks.quoted(p['question_title'])}: {signer} picked "
                f"{hooks.quoted(p['option_title'])}{part}.")
        if p["set_aside"]:
            line += f" Set aside and kept: {_titles(p['set_aside'])}."
        notes = p["notes"]
        if p["rested"] == "evidence" and notes:
            names = ", ".join(hooks.quoted(n) for n in notes[:NOTES_SHOWN])
            more = f" and {len(notes) - NOTES_SHOWN} more" if len(notes) > NOTES_SHOWN else ""
            line += f" The pick rests on: {names}{more}."
        elif p["rested"] == "evidence":
            line += " The pick rests on notes this laptop does not hold."
        else:
            line += " The pick was the team's best call: nothing clear came back."
        lines.append(line)
    return lines


def _when(by, at) -> str:
    who = hooks.person_name(by)
    local = hooks.local_time(at)
    return f"{who} at {local}" if local else who


def set_aside_sentence(m: dict) -> str:
    """The first sentence for a helper whose option was set aside. It ends with "Stop." on its own,
    so the stand-in helper and people read it the same way."""
    return (f"Your option {hooks.quoted(m['option_title'])} was set aside by {_when(m['by'], m['at'])}, "
            f"who picked {hooks.quoted(m['picked_title'])}. Leave your files and your branch as they are. Stop.")


def picked_sentence(m: dict) -> str:
    part = (f"It joins the plan as the part {hooks.quoted(m['part_title'])} ({hooks.plain(m['part'], 64)})."
            if m.get("part") else "It joins the plan.")
    return f"Your option {hooks.quoted(m['option_title'])} was picked by {_when(m['by'], m['at'])}. {part} Carry on."


def version_lines(entry: dict, copy_dir=None, session: str = "SESSION_ID", switch_copy=None) -> tuple[list[str], list[str]]:
    """What a version adds to what a helper hears: `(lead, extra)`. `lead` is the first sentence for
    each of this helper's options the version picks or sets aside; `extra` is the asks and picks lines
    that go after what the change drops. Both are empty when the switch is off or the version has no
    question in it. `copy_dir` None leaves out the command; `switch_copy` is the copy whose switches apply."""
    if not (entry.get("asks") or entry.get("picks") or entry.get("mine")) or not on(switch_copy):
        return [], []
    lead = [set_aside_sentence(m) if m["state"] == "set aside" else picked_sentence(m)
            for m in entry.get("mine", []) if m["state"] != "open"]
    lead = list(dict.fromkeys(lead))
    extra = asks_lines(entry.get("asks", []), copy_dir, session) + picks_lines(
        entry.get("picks", []), hooks.person_name(entry["signer"]))
    return lead, extra


def first_sentence(conn, agent_id: str, version_ids, switch_copy=None) -> str | None:
    """The picked or set-aside first sentence this helper hears first for the version shown (the one
    id in `version_ids`), or None (the switch is off, nothing is asked of the graph then; or no
    question touches the helper's options for that version). The facts are worked out over every
    current version, as a hook's view is, so the helper is told the same thing the hooks tell it."""
    if not on(switch_copy):
        return None
    shown = list(version_ids)
    if not _run(conn, EXISTS):
        return None
    current = [r["id"] for r in _run(conn, CURRENT_VERSIONS)]
    entries = facts(conn, agent_id, current).get("versions", {})
    for vid in shown:
        for m in entries.get(vid, {}).get("mine", []):
            if m["state"] != "open":
                return set_aside_sentence(m) if m["state"] == "set aside" else picked_sentence(m)
    return None


def task_for_intro(work: dict, options: list | None, switch_copy=None) -> tuple[dict | None, str | None]:
    """`(work, line)` for the session-start text of a task on an option: the line says whether the
    option is settled. With the switch off the task is left out, as a session with no task is."""
    if not on(switch_copy):
        return None, None
    return work, task_line(work, options, switch_copy)


def task_line(work: dict, options: list | None, switch_copy=None) -> str | None:
    """The session-start line for a current task on an option, or None (the switch is off, or the
    option is not in the view): the question is open, or the option was picked or set aside."""
    if not on(switch_copy):
        return None
    m = next((o for o in options or [] if o["work"] == work.get("id")), None)
    if m is None:
        return None
    head = (f"This session's current task is {hooks.quoted(work.get('title'))}, serving the option "
            f"{hooks.quoted(m['option_title'])} of the question {hooks.quoted(m['question_title'])}")
    if m["state"] == "picked":
        part = f" as the part {hooks.quoted(m['part_title'])} ({hooks.plain(m['part'], 64)})" if m.get("part") else ""
        return f"{head}, which was picked and joined the plan{part}."
    if m["state"] == "set aside":
        return (f"{head}, which was set aside by {hooks.person_name(m['by'])}; its files and its branch stay "
                "as they are.")
    return f"{head}, which is not settled; its work stays on its own branch."


def open_questions_line(open_questions: list | None, copy_dir, session: str = "SESSION_ID", switch_copy=None) -> str | None:
    """The session-start line naming every question that is not settled, or None."""
    if not open_questions or not on(switch_copy):
        return None
    shown = [f"{hooks.quoted(q['title'])} ({hooks.plain(q['id'], 64)}) with options {_option_names(q['options'])}"
             for q in open_questions[:QUESTIONS_SHOWN]]
    more = (f" (and {len(open_questions) - QUESTIONS_SHOWN} more)" if len(open_questions) > QUESTIONS_SHOWN else "")
    line = f"Open questions, not settled ({len(open_questions)}): {'; '.join(shown)}{more}."
    return f"{line} {_command_sentence(copy_dir, session)}" if copy_dir is not None else line


# ---- stopping a helper whose option was set aside ---------------------------------------------

def set_aside(view: dict | None, switch_copy=None) -> dict | None:
    """The option (one of the helper's Works) that makes `stop` mode refuse every tool call: any Work
    that serves a set-aside option, whatever task came after it. None when the switch is off."""
    if not on(switch_copy) or not view:
        return None
    return next((o for o in view.get("options") or [] if o["state"] == "set aside"), None)


def refusal(run, reason: str | None, stopped: dict | None) -> tuple[str | None, list[dict]]:
    """The reason `stop` mode gives a helper and the unheard versions that reason carries. `reason`
    is the dropped part's (None when no version stops the helper) and `stopped` the version that
    stops it. A helper whose option was set aside is given that reason first, then the dropped
    part's; every current version whose sentence is in the reason is carried."""
    aside = run.set_aside()
    carried = {e["id"]: e for e in ([stopped] if stopped else [])}
    if aside:
        reason = " ".join(x for x in (deny_reason(aside), reason) if x)
        versions = (run.view() or {"versions": {}})["versions"]
        found = versions.get(aside["version"]) or next(
            (e for e in versions.values() if any(m["work"] == aside["work"] and m["state"] == "set aside"
                                                 for m in e.get("mine", []))), None)
        carried = {e["id"]: e for e in (found, stopped) if e is not None}
    if not carried:
        return reason, []
    pending = run.pending(run.view() or {"versions": {}})
    return reason, [e for e in carried.values() if e in pending]


def deny_reason(m: dict | None) -> str | None:
    """The refusal for a set-aside option: it starts with the set-aside sentence and holds the
    signer's sentence word for word."""
    if m is None:
        return None
    signer = hooks.person_name(m["by"])
    return (f"{set_aside_sentence(m)} The pick was made by {_when(m['by'], m['at'])}. "
            f"Sentence from {signer}, word for word: \"{hooks.sentence_text(m['sentence'])}\"")


# ---- `claim --option` -------------------------------------------------------------------------

def check_option(gate, copy_dir, option_id: str, session: str) -> None:
    """Ask the running gatekeeper (`option`), else Relate's read-only server when it answers
    "unknown op", whether a task may be recorded on this option; raise `hooks.HooksError` with the
    plain reason when not, so nothing is recorded. With the switch off no task is recorded on an option."""
    if not on(copy_dir):
        raise hooks.HooksError("open questions are switched off here, so no task was recorded on an option")
    answer = gate.call({"op": "option", "id": option_id})
    if answer is not None and not answer.get("ok") and hooks.UNKNOWN_OP in str(answer.get("error")):
        hooks.restart_note()
        info = read_option(copy_dir, option_id)
    elif answer is not None and not answer.get("ok"):
        raise hooks.HooksError(f"{DISPLAY_NAME} could not look for the option: {answer.get('error')}")  # stand-in words (picks page)
    elif answer is None:
        return  # the gatekeeper went down: the task is noted, as a task on a part is
    else:
        info = answer
    if not info.get("found"):
        raise hooks.HooksError(f"no option has the id {option_id}; the task was not recorded")
    if info.get("state") == "set aside":
        raise hooks.HooksError(f"this option was set aside by {hooks.person_name(info.get('by'))}; no task was recorded")
    if info.get("state") == "picked":
        part = info.get("part")
        if part:
            raise hooks.HooksError(
                f"this option was picked and joined the plan as the part {hooks.quoted(info.get('part_title'))} "
                f"({part}); record a task for that part with: {hooks.claim_command(copy_dir, session).replace('PART_ID', part)}")
        raise hooks.HooksError("this option was picked and joined the plan; no task was recorded on it")


# ---- `say-back --clash` -----------------------------------------------------------------------
# A raise marks a line for a person to ask the team about; it changes nothing in the plan. The
# work is here; `hooks.say_back` calls `record_raise` once, after its three steps. Nothing here
# raises `hooks.HooksError` (this module and the `__main__` run of `hooks.py` hold two classes of
# it): `RaiseError` is turned into one by the caller.

OPTIONS_MAX = 3  # the most ways a raise names
OPTION_MAX = 80  # the most characters of one way
CLASH_SENTENCE = ('If this change clashes with this helper\'s work, run the same command with --clash and up to '
                  'three --option "a way the team could go" added: that marks it for a person to ask the team '
                  'and changes nothing in the plan.')

KIND_THERE = "MATCH (k:Kind {name: 'Raised'}) RETURN k.name AS name"
GRANTS = ("MATCH (h:Helper {name: $helper})-[:CURRENT_SLIP]->(:Slip)-[:ALLOWS]->(l:SlipLine) "
          "RETURN l.verb AS verb, l.kind AS kind, l.fields AS fields, l.link AS link, "
          "l.from_kind AS from_kind, l.to_kind AS to_kind")
SAID_LINE = "MATCH (s:SaidBack {id: $id}) RETURN s.line AS line"
RAISED_OPTIONS = "MATCH (r:Raised {id: $id}) RETURN r.options AS options"
RAISE_LINES = (("add Raised (options, at)", "RAISED"), ("link Raised RAISES SaidBack", "RAISES"),
               ("link Raised RAISED_ON Work", "RAISED_ON"))


class RaiseError(Exception):
    """The plain reason a clash cannot be raised; nothing was recorded for it."""


def clean_options(clash: bool, options, switch_copy=None) -> list[str]:
    """The ways a raise names, cleaned; raise `RaiseError` with one plain line when the flags
    cannot be taken (before anything is recorded). No flag at all gives `[]`."""
    options = list(options or [])
    if not clash and not options:
        return []
    if not on(switch_copy):
        raise RaiseError("--clash and --option are not available here, so no line was recorded")
    if not clash:
        raise RaiseError("--option goes with --clash, so no line was recorded")
    if len(options) > OPTIONS_MAX:
        raise RaiseError(f"a clash names at most {OPTIONS_MAX} ways, and {len(options)} were given, so no line was recorded")
    cleaned = [saidback.clean(o) for o in options]
    for text in cleaned:
        if not text:
            raise RaiseError("a way is empty, so no line was recorded")
        if len(text) > OPTION_MAX:
            raise RaiseError(f"the way {hooks.quoted(text)} is {len(text)} characters, longer than the {OPTION_MAX} allowed, "
                             "so no line was recorded")
    if len(set(cleaned)) < len(cleaned):
        raise RaiseError("two of the ways are the same, so no line was recorded")
    return cleaned


def _helper_name(copy_dir) -> str | None:
    try:
        name = json.loads((Path(copy_dir) / "state.json").read_text(encoding="utf-8")).get("helper")
    except (OSError, ValueError, AttributeError):
        return None
    return name if isinstance(name, str) and name else None


def missing_for_raise(copy_dir, work: bool = True) -> list[str]:
    """What this copy lacks before a clash can be raised: `[]` when it may. The copy's kinds are
    read from the graph (the kinds in force project a `Kind` item each); the helper's slip lines
    from its current slip there. Raises `RaiseError` when the graph cannot be read."""
    helper = _helper_name(copy_dir)
    if helper is None:
        raise RaiseError(f"{DISPLAY_NAME}'s state file does not name this laptop's helper, so no line was recorded")  # stand-in words (picks page)
    from .pagedata import ReadOnlyConnection
    try:
        conn = ReadOnlyConnection(Path(copy_dir) / "graph")
    except Exception as e:  # a copy's graph that cannot be opened for reading
        raise RaiseError(f"the copy's graph could not be read ({type(e).__name__}), so no line was recorded") from None
    try:
        kind = _run(conn, KIND_THERE)
        grants = _run(conn, GRANTS, {"helper": helper})
    finally:
        conn.close()
    if not kind:
        return ["the Raised kind and its RAISES and RAISED_ON links in the copy's kinds"]
    have = set()
    for g in grants:
        if g["verb"] == "add" and g["kind"] == "Raised" and {"options", "at"} <= set(g["fields"] or ()):
            have.add("add Raised (options, at)")
        elif g["verb"] == "link" and g["from_kind"] == "Raised" and g["link"] in ("RAISES", "RAISED_ON"):
            have.add(f"link Raised {g['link']} {g['to_kind']}")
    need = [line for line, _ in RAISE_LINES if work or "RAISED_ON" not in line]
    return [f"the slip line {line}" for line in need if line not in have]


def check_raise(copy_dir, work: bool) -> None:
    """Raise `RaiseError` naming what is missing when this copy or the helper's slip cannot take a raise."""
    lacking = missing_for_raise(copy_dir, work)
    if lacking:
        raise RaiseError("a clash cannot be raised here, so no line was recorded: this copy lacks " + "; ".join(lacking))


def may_raise(kinds, slip, switch_copy=None) -> bool:
    """Whether a helper may be told about `--clash`, from the copy's kinds and the helper's current slip, as
    `hooks.may_say_back` is: the `questions` switch is on, the kinds have `Raised` with `RAISES` to a SaidBack,
    and the slip grants `add Raised (options, at)` and `link Raised RAISES SaidBack`. `up` answers it as `raise`."""
    if not on(switch_copy) or slip is None or "Raised" not in kinds.fields or ("Raised", "SaidBack") not in kinds.links.get("RAISES", ()):
        return False
    adds = any(g.verb == "add" and g.kind == "Raised" and {"options", "at"} <= set(g.fields) for g in slip.grants)
    return adds and any(g.verb == "link" and (g.from_kind, g.link, g.to_kind) == ("Raised", "RAISES", "SaidBack")
                        for g in slip.grants)


def clash_sentence(view, switch_copy=None) -> str | None:
    """The one sentence a helper is told after the say-back command, or None: `view` is the read `up` answered, whose
    `raise` is true when the copy and slip take a raise (an `up` that gave no `raise` tells nothing)."""
    return CLASH_SENTENCE if on(switch_copy) and isinstance(view, dict) and view.get("raise") is True else None


def session_work(folder, session: str, st=None) -> str | None:
    """The id of the Work this session claimed last, as the hooks keep it (None when it has none).
    `st` is the session's open state when the caller holds it."""
    if st is not None:
        data = st.data
    else:
        name = f"{hooks.sha16(session)}.json"
        data = {}
        for state_dir in (hooks.STATE_DIR, hooks.CODEX_STATE_DIR, hooks.OPENCODE_STATE_DIR):
            try:
                data = json.loads((Path(folder) / state_dir / name).read_text(encoding="utf-8"))
                break
            except (OSError, ValueError):
                continue
    work = data.get("work") if isinstance(data, dict) else None
    return work.get("id") if isinstance(work, dict) and isinstance(work.get("id"), str) else None


def check_same_line(copy_dir, said_id: str, text: str, version: str) -> None:
    """Raise `RaiseError` when the line already recorded for this helper about `version` is not `text`: the raise
    would be marked on a line other than the one the helper just wrote, and the old line stays."""
    from .pagedata import ReadOnlyConnection
    conn = ReadOnlyConnection(Path(copy_dir) / "graph")
    try:
        found = _run(conn, SAID_LINE, {"id": said_id})
    finally:
        conn.close()
    if found and hooks.said_line(found[0]["line"]) != text:
        raise RaiseError(f"a different line is already recorded for this helper about {version}; one line for a "
                         "change, and it stays as it was, so no clash was recorded")


def _read_raise(copy_dir, raised_id: str) -> list | None:
    """The ways a recorded raise names, or None when no such raise is recorded."""
    from .pagedata import ReadOnlyConnection
    conn = ReadOnlyConnection(Path(copy_dir) / "graph")
    try:
        found = _run(conn, RAISED_OPTIONS, {"id": raised_id})
    finally:
        conn.close()
    if not found:
        return None
    try:
        return list(json.loads(found[0]["options"]))
    except (TypeError, ValueError):
        return []


def record_raise(gate, copy_dir, copy_name: str, agent_id: str, said_id: str, version: str, options: list[str],
                 work_id: str | None, down: str) -> list[str]:
    """The raise after the say-back's three steps: the Raised item, RAISES to the SaidBack and, with
    a task, RAISED_ON to its Work. Returns the lines to print; raises `RaiseError` when it cannot.
    Run again it makes what is missing; a different raise for the version is refused."""
    from .questions import raised_item_id
    rid = raised_item_id(copy_name, agent_id, version)
    ways = json.dumps(options, ensure_ascii=False)
    links = [("RAISES", said_id)] + ([("RAISED_ON", work_id)] if work_id else [])
    part = f"{DISPLAY_NAME} stopped answering part way, so the clash may be only partly recorded; nothing was noted. Run the command again to finish it"  # stand-in words (picks page)
    item_there, made = False, []
    # note=False, as the say-back's own steps: a stopped `up` leaves nothing queued in pending.jsonl
    outcome = gate.submit({"action": "add_item", "kind": "Raised", "item_id": rid, "fields": {"options": ways}}, note=False)
    if outcome is None:
        raise RaiseError(down)
    if outcome.get("outcome") == "accepted":
        pass
    elif "taken" in str(outcome.get("reason")):
        item_there = True
        if _read_raise(copy_dir, rid) != options:
            raise RaiseError(f"a different clash is already recorded for this helper about {version}; one clash for a "
                             "change, and it stays as it was")
    else:
        raise RaiseError(f"{DISPLAY_NAME} did not take the clash: {outcome.get('headline')}: {outcome.get('reason')}")  # stand-in words (picks page)
    for link, target in links:
        outcome = gate.submit({"action": "add_link", "link": link, "from_id": rid, "to_id": target}, note=False)
        if outcome is None:
            raise RaiseError(part)
        if outcome.get("outcome") == "accepted":
            made.append(link)
        elif not hooks.settled(outcome):
            raise RaiseError(f"{DISPLAY_NAME} did not take the clash: {outcome.get('headline')}: {outcome.get('reason')}")  # stand-in words (picks page)
    if item_there and not made:
        raise RaiseError(f"A clash for {version} is already recorded for this helper; it stays as it was.")
    if item_there:
        return [f"Finished the clash for {version} that was only partly recorded: the {' and '.join(made)} link "
                "was missing and is made now; the clash already there stays as it was"]
    shown = f" with {len(options)} way{'s' if len(options) != 1 else ''}: " + ", ".join(f"\"{hooks.plain(o, OPTION_MAX)}\"" for o in options) if options else ""
    return [f"Raised a clash for {version}{shown} ({1 + len(links)} of {1 + len(links)} steps accepted); "
            "it changes nothing in the plan and a person decides what to ask the team"]
