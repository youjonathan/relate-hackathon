"""The queue: one list of everything a person must decide (docs/page-data.md `queue`, docs/app-writes.md).

Reading: `build` turns what the page already reads (`GET /api/research`'s notes, runs and scorecard, and the event
screen's answers list) into the person's items. An item is a call the team keeps for people: a judgment or mixed
scoring line that waits for an answer, a crew report's suggested change not yet opened, a crew report's drafted marks
not yet confirmed, a note kept on this laptop because it names people. Nothing here is written by a read.

Writing: the little a person's own answers need is kept per person on this laptop in `DIR/queue/<person>.json`
(never a record, never synced): when they last looked, which items were asked, which they dismissed or opened, and
which moments were already kept. `QueueWrites.seen` is the one write (`POST /api/queue/seen`).
"""

import hashlib
import json
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from . import alreadybuilt, hooks


STATE_DIR = "queue"
KEY_MAX = 300             # characters in a moment's key or an item id
LIST_MAX = 200            # the most keys kept for one list-kind moment
ASKED_MAX = 2000          # the most item ids kept as asked
MARK_MOMENTS = ("event", "report")   # moments that open once for each new event or report
LIST_MOMENTS = ("cut", "writeup")    # moments that open once for each draft or each event
SEEN_KEYS = {"seen", "dismiss", "opened", "moment", "key"}
HELPER_WAITING = False    # a later brief may set this for more kinds; an `ask` item always sets it

WHY_JUDGMENT = "Taste: whether it is {name} is the team's call"
WHY_MIXED = "Judgment: the AI listed the facts; whether it is {name} is the team's call"
WHY_SUGGESTION = "A change of plan is the team's"
WHY_CUT = "A change of plan is the team's, and a cut is a call about making it smaller"
WHY_MARKS = "What answers what is the team's say: the crew's judge only drafted these marks"
WHY_RAISED = "Whether the team asks is the team's call: a helper only marks the clash"
WHY_SAME_THING = "Whether two helpers' work is the same thing is the team's call"
NAME_MAX = 40             # characters of a library's or file's name in a card's title
SIDE_NAMES = 2            # the most names shown for one side of a "same thing" card
WHY_LOCAL = "It names people: shared only if you say so"
WHY_QUESTION = "Which option the team takes is the team’s call"
TITLE_ASK = "{who} wants to {phrase}: {what} ({action}, pattern “{match}”)"
WHY_ASK = ("A helper is waiting for this. “Always for this team” also allows every later {action} action that "
           "matches “{match}”.")
ASK_BUTTONS = (("once", "Allow once"), ("always", "Always for this team"), ("no", "No"))   # the rights doc's words
WAITING_ASKS = ("MATCH (k:Ask) WHERE NOT EXISTS { MATCH (:AskAnswer)-[:ANSWERS]->(k) } "
                "OPTIONAL MATCH (a:Agent)-[:ASKED]->(k) "
                "RETURN k.id AS id, k.action AS action, k.match AS match, k.what AS what, k.at AS at, "
                "a.id AS agent, a.name AS agent_name ORDER BY id")
# the current answers (every one nothing replaces), with the Ask each answers; the newest per Ask is kept and only an `always` covers: an Ask a later one covers (same class and pattern) is not waiting,
# because its helper's next try passes on that answer (unless a line resting on it was overturned: `hooks.CARRY_TURNED`)
COVERING_ANSWERS = ("MATCH (x:AskAnswer)-[:ANSWERS]->(k:Ask) WHERE NOT EXISTS { MATCH (:AskAnswer)-[:SUPERSEDES]->(x) } "
                    "RETURN k.id AS ask, x.id AS id, x.answer AS answer, x.at AS at, k.action AS action, k.match AS match")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ts(text) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _newer(a, b) -> bool:
    """True when time `a` is later than time `b` (both UTC text); false when either cannot be read."""
    x, y = _ts(a), _ts(b)
    return x is not None and y is not None and x > y


def empty_state() -> dict:
    return {"seen_at": None, "asked": [], "settled": {}, "acted": {"event": None, "report": None, "cut": [], "writeup": []}}


def _state_path(root, person: str) -> Path:
    return Path(root) / STATE_DIR / f"{person}.json"


def read_state(root, person: str | None) -> dict:
    """The person's kept answers, or the empty ones for no person, no file or a file that cannot be read."""
    state = empty_state()
    if person is None:
        return state
    try:
        found = json.loads(_state_path(root, person).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return state
    if not isinstance(found, dict):
        return state
    if isinstance(found.get("seen_at"), str):
        state["seen_at"] = found["seen_at"]
    if isinstance(found.get("asked"), list):
        state["asked"] = [x for x in found["asked"] if isinstance(x, str)][-ASKED_MAX:]
    if isinstance(found.get("settled"), dict):
        state["settled"] = {k: v for k, v in found["settled"].items() if isinstance(k, str) and v in ("dismissed", "opened")}
    acted = found.get("acted") if isinstance(found.get("acted"), dict) else {}
    for name in MARK_MOMENTS:
        if isinstance(acted.get(name), str):
            state["acted"][name] = acted[name]
    for name in LIST_MOMENTS:
        if isinstance(acted.get(name), list):
            state["acted"][name] = [x for x in acted[name] if isinstance(x, str)][-LIST_MAX:]
    return state


def write_state(root, person: str, state: dict) -> None:
    folder = Path(root) / STATE_DIR
    folder.mkdir(exist_ok=True)
    tmp = folder / f".{person}.{secrets.token_hex(4)}.tmp"
    try:
        tmp.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
        os.replace(tmp, _state_path(root, person))
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def _item(id_, kind, title, why, at, opens, parts=(), waiting=HELPER_WAITING) -> dict:
    return {"id": id_, "kind": kind, "title": title, "why": why, "at": at, "opens": opens,
            "parts": sorted(set(parts)), "helper_waiting": waiting}


def _judgment_items(research: dict, person: str | None = None) -> list[dict]:
    """A judgment or mixed line that waits for this person's view: they have no Judgment on it newer than its newest
    evidence (with no person, or a scorecard that lists no answers, the line's own `waiting`). Its id names the newest
    evidence note on the line, so new evidence asks again and nothing else does. The item carries the line itself
    (`line`: the contest's words, the crew's check or facts with proof, the evidence and this person's own answer). Talk
    never offers it (`talknext.next_thing` leaves it out); the Event screen's "Before the write-up" counts it."""
    sc = research.get("scorecard") or {}
    by_id = {n.get("id"): n for n in research.get("notes") or []}
    out = []
    for line in sc.get("lines") or []:
        if line.get("kind") not in ("judgment", "mixed"):
            continue
        evidence = [n for group in (line.get("evidence") or {}).values() for n in group if isinstance(n, dict)]
        dated = sorted(((by_id.get(n.get("id")) or {}).get("at") or "", n.get("id") or "") for n in evidence)
        at, newest = dated[-1] if dated else ("", "")
        mine = None
        if person and isinstance(line.get("answers"), list):
            mine = next((a for a in reversed(line["answers"]) if a.get("by") == person), None)
            if mine is not None and (mine.get("at") or "") > at:
                continue
        elif not line.get("waiting"):
            continue
        at = at or (line.get("card") or {}).get("at") or ""
        name = str(line.get("name") or "good").lower()
        why = (WHY_MIXED if line["kind"] == "mixed" else WHY_JUDGMENT).format(name=name)
        item = _item(f"judgment:{line['id']}:{newest}", "judgment", line.get("question") or f"Is this actually {name}?",
                     why, at, "#/event")
        item["line"] = {"id": line["id"], "name": line.get("name"), "points": line.get("points"), "words": line.get("words"),
                        "kind": line["kind"], "question": item["title"], "card": line.get("card"), "evidence": line.get("evidence") or {},
                        "check": line.get("check"), "facts": line.get("facts"), "judgment": mine or (None if isinstance(line.get("answers"), list) else line.get("judgment")),
                        "answers": line.get("answers") or [], "waiting": True}
        out.append(item)
    return out


def _newest_reports(research: dict) -> list[tuple[dict, dict]]:
    """(run, report) for each idea's newest report, newest first."""
    seen, out = set(), []
    for run in research.get("runs") or []:
        report = run.get("report")
        if report and run.get("idea") not in seen:
            seen.add(run.get("idea"))
            out.append((run, report))
    return sorted(out, key=lambda p: p[1].get("at") or "", reverse=True)


def _suggestion_items(research: dict) -> list[dict]:
    out = []
    for run, report in _newest_reports(research):
        for n, s in enumerate(report.get("suggestions") or []):
            goes = [g.get("id") for g in s.get("goes") or [] if g.get("id")]
            out.append(_item(f"suggestion:{report['id']}:{n}", "suggestion", s.get("sentence") or "A suggested change",
                             WHY_CUT if goes else WHY_SUGGESTION, report.get("at") or "",
                             f"#/talk/change/crew/{quote(report['id'], safe='')}/{n}", goes))
    return out


def _mark_items(research: dict, answers_of) -> list[dict]:
    """A report's drafted marks that still fit the idea's parts, steps, lines and items and are not in its current
    answers list. `answers_of(idea)` is the event screen's answer for the idea, or None when it cannot be read."""
    out = []
    for run, report in _newest_reports(research):
        marks = report.get("marks") or []
        if not marks:
            continue
        ans = answers_of(run.get("idea"))
        if not ans:
            continue
        ids = {k: {x.get("id") for x in ans.get(k) or []} for k in ("parts", "lines", "steps", "items")}
        signed = {tuple(m) for m in ((ans.get("answers") or {}).get("marks") or [])}
        left, parts = 0, []
        for m in marks:
            t, g = (m.get("thing") or {}).get("id"), (m.get("target") or {}).get("id")
            if not t or not g:
                continue
            if (t in ids["parts"] and g in ids["lines"]) or (t in ids["steps"] and g in ids["items"]):
                if (t, g) not in signed:
                    left += 1
                    if t in ids["parts"]:
                        parts.append(t)
        if left:
            n = f"{left} mark" if left == 1 else f"{left} marks"
            out.append(_item(f"marks:{report['id']}", "marks", f"Check the crew judge's {n}", WHY_MARKS, report.get("at") or "",
                             "#/event", parts))
    return out


def _local_items(research: dict) -> list[dict]:
    out = []
    for n in research.get("notes") or []:
        if n.get("local"):
            # Talk draws two actions of its own (share, keep it here); the item opens no screen
            item = _item(f"local-note:{n['id']}", "local-note", f"Share “{n.get('title') or n['id']}” with the team, or keep it here",
                         WHY_LOCAL, n.get("at") or "", "")
            item["note"] = n["id"]
            out.append(item)
    return out


def _question_items(questions: dict | None, copy_dir) -> list[dict]:
    """One item for each open question, only with the `questions` switch on (`questions` is `questionstate.read`'s
    answer, or None). Its id names the newest evidence note on any option, so new evidence asks again."""
    from . import switches
    if not questions or not switches.on("questions", copy_dir):
        return []
    out = []
    for q in questions.get("questions") or []:
        if q.get("pick") is not None:
            continue
        options = q.get("options") or []
        notes = {n["note"]: n for o in options for n in o.get("evidence") or []}
        newest = max(((n.get("at") or "", n["note"]) for n in notes.values()), default=("", ""))
        n_opt, n_note = len(options), len(notes)
        counts = (f"{n_opt} option" if n_opt == 1 else f"{n_opt} options") + (
            ", no notes yet" if not n_note else f", {n_note} note" if n_note == 1 else f", {n_note} notes")
        under = (q.get("under") or {}).get("id")
        out.append(_item(f"question:{q['id']}:{newest[1]}", "question", f"‘{q.get('title')}’ waits for a pick: {counts}",
                         WHY_QUESTION, max(q.get("at") or "", newest[0]), f"#/question/{quote(q['id'], safe='')}",
                         [under] if under else []))
    return out


def _raised_items(questions: dict | None, copy_dir) -> list[dict]:
    """One item for each raised clash nobody has asked a question from (`questions` is `questionstate.read`'s answer,
    its `raised` list), only with the `questions` switch on. Its id names the raise."""
    from . import switches
    if not questions or not switches.on("questions", copy_dir):
        return []
    out = []
    for r in questions.get("raised") or []:
        if r.get("question") is not None or not r.get("id"):
            continue
        part = (r.get("part") or {}).get("id")
        line = " ".join(str(r.get("line") or "").split())
        who = _name((r.get("agent") or {}).get("name")) or "A helper"
        out.append(_item(f"raised:{r['id']}", "raised", f"{who} says a change clashes with its work: ‘{line}’",
                         WHY_RAISED, r.get("at") or "", f"#/question/new?raised={quote(r['id'], safe='')}",
                         [part] if part else []))
    return out


def waiting_asks(data) -> list[dict]:
    """The Asks no person has answered yet (`rights.md`, "The ask flow"), only with the `carry_over` switch on and
    for a copy whose kinds have `Ask` and `AskAnswer`; `[]` otherwise. A used `once` is answered, and the hook's
    next ask for the same command is a new Ask, so it shows as a new item. An Ask a later team `always` for the same
    class and pattern covers (its helper's next try passes) is left out, unless a line resting on that answer was overturned."""
    from . import sorting, switches
    if not switches.on("carry_over", data.root) or not {"Ask", "AskAnswer"} <= set(data.kinds.fields):
        return []

    def read():
        waiting = sorting.run(data.conn, WAITING_ASKS)
        if not waiting:
            return []
        answers = sorting.run(data.conn, COVERING_ANSWERS)
        try:
            turned = sorting.run(data.conn, hooks.CARRY_TURNED) if answers else []
        except Exception:
            turned = []  # a copy whose kinds have no Overturn has no overturned line
        return waiting, answers, turned
    found = data._read(read)
    if not found:
        return []
    waiting, answers, turned = found
    newest: dict = {}  # only the newest answer to each Ask counts, as `rights.answers_for` has it (by time, then id)
    for x in answers:
        if x["ask"] not in newest or (x["at"] or "", x["id"]) > (newest[x["ask"]]["at"] or "", newest[x["ask"]]["id"]):
            newest[x["ask"]] = x
    answers = [x for x in newest.values() if x["answer"] == "always"]

    def covers(k, x):
        if x["ask"] == k["id"] or (x["action"], x["match"]) != (k["action"], k["match"]) or (x["at"] or "") < (k["at"] or ""):
            return False
        return not any(str(r["id"])[-16:] == hooks.sha16(r["agent"], r["type"], r["chose"], x["id"], r["over"] or "") for r in turned)
    return [k for k in waiting if not any(covers(k, x) for x in answers)]


def _ask_items(asks) -> list[dict]:
    """One item for each waiting Ask, with the class and the pattern said plainly (they are what "Always for this
    team" covers) and the command. Its id is `ask:<the Ask's id>`."""
    out = []
    for k in asks or []:
        action, match = str(k.get("action") or ""), str(k.get("match") or "")
        title = TITLE_ASK.format(who=_name(k.get("agent_name")) or "A helper", phrase=hooks.ACTION_PHRASE.get(action, action),
                                 action=action, match=match, what=" ".join(str(k.get("what") or "").split()))
        what = " ".join(str(k.get("what") or "").split())
        out.append({**_item(f"ask:{k['id']}", "ask", title, WHY_ASK.format(action=action, match=match), k.get("at") or "",
                            "#/talk", waiting=True), "ask": {"action": action, "match": match, "what": what}})
    return out


def _name(text) -> str:
    """A name a helper wrote, on one line without control characters, cut to NAME_MAX characters."""
    one = " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f]+", " ", str(text or "")).split())
    return one if len(one) <= NAME_MAX else one[:NAME_MAX - 1] + "…"


def _side_words(side: dict) -> str:
    """`Emma's helper added "sqlalchemy" and created "src/db.py" for Pins`."""
    who = f"{_name(hooks.person_name(side['person']))}'s helper" if side.get("person") else "A helper"
    things = sorted(side.get("things") or [], key=lambda t: t.get("kind") != "dependency")   # libraries first
    shown, more = things[:SIDE_NAMES], max(0, len(things) - SIDE_NAMES)
    groups: list[list] = []
    for t in shown:
        verb = "added" if t.get("kind") == "dependency" else "created"
        if groups and groups[-1][0] == verb:
            groups[-1][1].append(f'"{_name(t.get("name"))}"')
        else:
            groups.append([verb, [f'"{_name(t.get("name"))}"']])
    text = " and ".join(f"{verb} {' and '.join(names)}" for verb, names in groups)
    if more:
        text += f" and {more} more"
    titles = [_name(p) for p in side.get("parts") or [] if _name(p)]
    return f"{who} {text}" + (f" for {', '.join(titles)}" if titles else "")


def _same_thing_items(entries) -> list[dict]:
    """One card for each pair of helpers' work that added or created different things of one kind
    (`builtstate.same_kind`): is this the same thing? The person decides; no helper drops another's work."""
    out = []
    for e in entries or []:
        row = alreadybuilt.CATEGORIES.get(e.get("category"))
        a, b = e.get("a") or {}, e.get("b") or {}
        if not row or not a or not b:
            continue
        every = [*(a.get("things") or []), *(b.get("things") or [])]
        ending = (f"Both are {row['plural']}." if every and all(t.get("kind") == "dependency" for t in every)
                  else f"Both are about {row['person']}.")
        title = f"Is this the same thing? {_side_words(a)}, and {_side_words(b)}. {ending}"
        id_ = "same-thing:" + hashlib.sha256(str(e.get("key")).encode("utf-8")).hexdigest()[:16]
        out.append(_item(id_, "same-thing", title, WHY_SAME_THING, e.get("at") or "", "#/talk/change",
                         [*(a.get("part_ids") or []), *(b.get("part_ids") or [])]))
    return out


def build(research: dict, answers_of, state: dict, person: str | None = None, *, questions: dict | None = None,
          same_kind=None, copy_dir=None, asks=None) -> dict:
    """`GET /api/queue`: see docs/page-data.md. `research` is `PageData.research`'s answer, `answers_of` the event
    screen's answer for an idea (or None), `state` the person's kept answers (`read_state`), `questions` the answer of
    `questionstate.read` (None with the `questions` switch off), `same_kind` the pairs `builtstate.same_kind` reads
    (none unless the `built` switch is on), `copy_dir` the copy whose switches apply, `asks` the rows of
    `waiting_asks` (none unless the `carry_over` switch is on)."""
    every = [*_judgment_items(research, person), *_suggestion_items(research), *_mark_items(research, answers_of), *_local_items(research),
             *_question_items(questions, copy_dir), *_raised_items(questions, copy_dir), *_same_thing_items(same_kind), *_ask_items(asks)]
    items = sorted((i for i in every if i["id"] not in state["settled"]), key=lambda i: (i["at"] or "", i["id"]))
    current = {i["id"] for i in items}
    # new since the last look: made after it, or (a "same thing" card) never asked of this person before
    since = [i["id"] for i in items if state["seen_at"] and (_newer(i["at"], state["seen_at"])
                                                            or (i["kind"] == "same-thing" and i["id"] not in state["asked"]))]
    reports = _newest_reports(research)
    newest = max(reports, key=lambda p: p[1].get("at") or "")[1]["id"] if reports else None
    dismissed = {k for k, v in state["settled"].items() if v == "dismissed"}
    asked = set(state["asked"]) | current | set(state["settled"])
    return {"ok": True, "person": person, "items": items, "count": len(items),
            "waiting": any(i["helper_waiting"] for i in items), "seen_at": state["seen_at"], "since": since,
            "marks": {"event": (research.get("scorecard") or {}).get("event"), "report": newest},
            "acted": state["acted"],
            "counts": {"asked": len(asked), "answered": len(asked - current - dismissed), "dismissed": len(asked & dismissed)}}


class QueueWrites:
    """`POST /api/queue/seen`: the one route that writes the person's kept answers."""

    def __init__(self, root, person: str | None, read):
        self.root = Path(root)
        self.person = person
        self.read = read   # the queue's answer for the person: `PageData.queue`

    def seen(self, body: dict) -> tuple[int, dict]:
        """The body is any of: `{}` or `{"seen": true}` (they have looked now: the time and the items asked are kept),
        `{"dismiss": id}` (leave the item for good), `{"opened": id}` (they opened where it is answered), or
        `{"moment": name, "key": text}` (a moment, kept once: `event` and `report` keep the newest event or
        report id, `cut` and `writeup` add a draft or an event id). Answers 200 with the queue's new answer."""
        from .appwrites import WriteError   # here, not at the top: appwrites reads through pagedata, which imports this module
        if self.person is None:
            raise WriteError(422, "this page server was started without --person, so the queue does not know whose "
                                  "answers to keep; start the page server with --person NAME")
        unknown = sorted(set(body) - SEEN_KEYS)
        if unknown:
            raise WriteError(400, "the only fields are seen, dismiss, opened, moment and key; not " + ", ".join(unknown))
        state = read_state(self.root, self.person)
        now = self.read(self.person)
        current = {i["id"] for i in now["items"]}
        for name in ("dismiss", "opened"):
            if name in body:
                id_ = body[name]
                if not isinstance(id_, str) or len(id_) > KEY_MAX:
                    raise WriteError(400, f"{name} must be an item's id")
                if id_ not in current:
                    raise WriteError(404, "that item is not in the queue (it was answered or left already)")
                state["settled"][id_] = "dismissed" if name == "dismiss" else "opened"
        if "moment" in body:
            name, key = body["moment"], body.get("key")
            if name not in (*MARK_MOMENTS, *LIST_MOMENTS):
                raise WriteError(400, "moment must be event, report, cut or writeup")
            if not isinstance(key, str) or not key or len(key) > KEY_MAX:
                raise WriteError(400, "a moment needs a key: the event or report id, or the draft's id")
            if name in MARK_MOMENTS:
                state["acted"][name] = key
            elif key not in state["acted"][name]:
                state["acted"][name] = [*state["acted"][name], key][-LIST_MAX:]
        elif "key" in body:
            raise WriteError(400, "key goes with a moment")
        ask = [*state["asked"], *(i for i in current if i not in state["asked"])]
        state["asked"] = ask[-ASKED_MAX:]
        if body.get("seen", not ({"dismiss", "opened", "moment"} & set(body))):
            state["seen_at"] = _now()
        try:
            write_state(self.root, self.person, state)
        except OSError as e:
            raise WriteError(500, f"the queue's answers could not be kept ({e.strerror or e})") from None
        return 200, self.read(self.person)
