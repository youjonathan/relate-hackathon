"""The talk box's "one thing at a time" (docs/talk.md): of everything the team must decide, the one thing to show
first, what happened, who it is for, and a suggestion for it.

The program, never the model, picks what comes first. `next_thing` reads the queue's items (`PageData.queue`) and the
open questions with their notes (`questionstate.read`, through `PageData._questions_for_queue`), drops what this
person dismissed, puts the rest in a fixed order (a helper's waiting ask, then an open question with options, then a crew
suggestion, then drafted marks, then a kept note; the oldest waiting first in each kind) and returns the first with
the count of the rest. It writes nothing. `read_state` and `write_state` keep the person's own shown and dismissed
items, and when they last looked, in `DIR/talk/next/<person>.json`; the queue's own file is never touched.

"Since you last looked" is the news: `news` reads what happened since that time (a change made, a pick, a question
asked, a hand-off, a message, a said-back line, a claim), each as a numbered fact line in fixed words with its time,
and, for a line about a part, what that part's demo steps show (`demostate`, in fixed words) so a helper's word is
checked against the record before the team hears it. At most `news_shown` lines show as they are; with more, one call
through the person's own Claude Code or key writes a few sentences that cite them (`news_facts`, `news_body`, `validate_news`), and a
sentence that states a demo result no cited line says is refused. The decision itself is never news.

The model only writes the reason for a suggestion. `suggestion_facts` numbers the question, its options and its
notes; `ask` sends them to Claude through the person's own Claude Code or `ANTHROPIC_API_KEY` (never the relay); `validate` keeps an
answer only when its option is one of the question's and every sentence cites lines that exist. The caps, the system
prompt and the template are the `talk_next` section of `assistant_contract.json`. A suggestion never picks: a person
picks on the question's own page.
"""

import hashlib
import json
import os
import re
import secrets
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import assistant, claudecheck, designtalk, handout, queuestate
from .assistant import SuggestionError
from .talk import _fit

SECTION = assistant.CONTRACT["talk_next"]
STATE_DIR = ("talk", "next")
CACHE_DIR = "suggestions"
KEY_MAX = 300
TIME_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
LIST_MAX = 500
KIND_ORDER = {"ask": 0, "question": 1, "suggestion": 3, "marks": 4, "local-note": 5}   # an ask first: a helper is blocked on it
ASK_HIDDEN = timedelta(minutes=30)   # a tap or "Not yet" on an ask hides it this long (the helper stays blocked); a signed answer ends it sooner
NO_OPTIONS_LAST = 6          # an open question with no option yet waits behind every kind
STANCES = {"supports": "supports", "contradicts": "contradicts", "concerns": "is about", "is about": "is about"}
QUOTE_MAX = 120
NOTES_SHOWN = 6              # the notes listed under one option on the screen
REFUSED = "All-Nighter would not give a suggestion for this question."
TOO_LONG = "All-Nighter ran out of room before it finished."
COULD_NOT = "All-Nighter could not answer. Try again in a minute."
NO_KEY = ("Talk needs Claude Code on this laptop. Open Terminal, run claude once "
          "and sign in.")
_REFUSED_BY_ASSISTANT = "The assistant declined to write a suggestion for this text."
_CUT_OFF_BY_ASSISTANT = "The assistant ran out of room before it finished."


class TalkNextError(Exception):
    """One plain line for the person; never holds a key or a header."""


# ---- the person's own state ---------------------------------------------------------------------

def empty_state() -> dict:
    return {"shown": {}, "dismissed": {}, "looked_at": ""}


def _state_path(root, person: str) -> Path:
    return Path(root).joinpath(*STATE_DIR, f"{person}.json")


def read_state(root, person: str | None) -> dict:
    """What this person was shown and dismissed and when they last looked (`{"shown": {key: at}, "dismissed":
    {key: at}, "looked_at": UTC time or ""}`), the empty state for no person, no file or a file that cannot be read."""
    state = empty_state()
    if person is None:
        return state
    try:
        found = json.loads(_state_path(root, person).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return state
    if isinstance(found, dict):
        for name in state:
            if isinstance(found.get(name), dict):
                state[name] = {k: v for k, v in found[name].items() if isinstance(k, str) and len(k) <= KEY_MAX
                               and isinstance(v, str)}
        if isinstance(found.get("looked_at"), str) and TIME_RE.fullmatch(found["looked_at"]):
            state["looked_at"] = found["looked_at"]
    return state


def write_state(root, person: str, state: dict) -> None:
    folder = Path(root).joinpath(*STATE_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    trimmed = {name: dict(sorted(state[name].items(), key=lambda kv: kv[1])[-LIST_MAX:]) for name in ("shown", "dismissed")}
    trimmed["looked_at"] = state.get("looked_at") or ""
    tmp = folder / f".{person}.{secrets.token_hex(4)}.tmp"
    try:
        tmp.write_text(json.dumps(trimmed, sort_keys=True), encoding="utf-8")
        os.replace(tmp, _state_path(root, person))
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


# ---- the items, in the fixed order --------------------------------------------------------------

def _who(name) -> str:
    """A name written all in lower case is shown with a capital first letter (as the app's `personName`)."""
    name = str(name or "")
    return name[:1].upper() + name[1:] if name and name == name.lower() else name


def _note_view(n: dict) -> dict:
    return {"note": n["note"], "title": _fit(n.get("title") or n["note"], QUOTE_MAX),
            "summary": _fit(n.get("summary") or "", 200), "at": n.get("at") or "",
            "about_people": bool(n.get("about_people"))}


def _question_view(q: dict) -> dict:
    """The question for the screen: each option with the notes for it (`supports`) and against it (`contradicts`)."""
    options = []
    for o in q.get("options") or []:
        notes = o.get("evidence") or []
        options.append({"id": o["id"], "title": _fit(o.get("title") or o["id"], QUOTE_MAX),
                        "for": [_note_view(n) for n in notes if n.get("stance") == "supports"][:NOTES_SHOWN],
                        "against": [_note_view(n) for n in notes if n.get("stance") == "contradicts"][:NOTES_SHOWN]})
    return {"id": q["id"], "title": q.get("title") or "", "options": options}


def _question_of(item: dict, by_id: dict) -> dict | None:
    """The open question a queue item of kind `question` is made from (its id is `question:<id>:<newest note>`)."""
    if item.get("kind") != "question":
        return None
    for qid, q in by_id.items():
        if item["id"].startswith(f"question:{qid}:"):
            return q
    return None


def _hidden(item: dict, key: str, state: dict) -> bool:
    """Whether this person put the item away: for good, except an ask, which comes back after ASK_HIDDEN."""
    at = state["dismissed"].get(key)
    if at is None:
        return False
    if item["kind"] != "ask":
        return True
    try:
        then = datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    return datetime.now(timezone.utc) - then < ASK_HIDDEN


def item_key(item: dict, by_id: dict) -> str:
    """What a dismissal is keyed on: a question's own id (so new notes do not bring it back), else the item's id."""
    q = _question_of(item, by_id)
    return q["id"] if q else item["id"]


def _rank(item: dict, by_id: dict) -> tuple:
    q = _question_of(item, by_id)
    if q is not None:
        return (KIND_ORDER["question"] if q.get("options") else NO_OPTIONS_LAST, q.get("at") or item["at"] or "", item["id"])
    return (KIND_ORDER.get(item["kind"], NO_OPTIONS_LAST), item["at"] or "", item["id"])


def happened(changes: list, questions: list) -> str:
    """One line, in fixed words, from the newest of a change made, a pick and a question asked; "" when there is
    none. The time stays in UTC text (`2026-12-06T11:02:00Z`): the screen shows it as the person's own time of day,
    as the app does everywhere."""
    held = {q["pick"]["version"] for q in questions if q.get("pick") and q["pick"].get("version")}
    held |= {q["asked_in"] for q in questions if q.get("asked_in")}
    found = []
    for v in changes:
        if v["id"] not in held and v.get("at"):
            found.append((v["at"], 0, f"{_who(v['signer'])} made a change at {v['at']}: “{_fit(v['sentence'], QUOTE_MAX)}”"))
    for q in questions:
        title = _fit(q.get("title") or "", QUOTE_MAX)
        if q.get("at"):
            found.append((q["at"], 1, f"{_who(q.get('asked_by')) or 'Someone'} asked the team at {q['at']}: “{title}”"))
        p = q.get("pick")
        if p and p.get("at"):
            found.append((p["at"], 2, f"{_who(p.get('by')) or 'Someone'} picked “{_fit(p.get('option_title') or '', QUOTE_MAX)}” "
                                      f"for “{title}” at {p['at']}"))
    return max(found)[2] if found else ""


def people_of(root, laptops) -> list[str]:
    """The persons whose installed person slip names one of these copies, by name."""
    from .copy import Copy, CopyError, load_slipbook
    from .slips import SlipError
    wanted = {x for x in laptops if x}
    if not wanted:
        return []
    try:
        book, _errors = load_slipbook(Copy.open(str(root)))
        found = set()
        for name in book.helpers():
            slip = book.current(name)
            if slip is not None and slip.is_person and slip.copy in wanted:
                found.add(name)
    except (CopyError, SlipError, OSError):
        return []
    return sorted(found)


def people_for(data, parts) -> list[str]:
    """Who an item is for: the people of the laptops its parts are handed to (`handout.current`), else `[]`, which
    is everyone."""
    if not parts:
        return []
    held = handout.current(data)
    return people_of(data.root, {held[p]["laptop"] for p in parts if p in held})


def next_thing(data, person: str | None, state: dict) -> dict:
    """`{"item", "more", "happened", "for", "question", "items"}`: the first thing by the fixed order that this person has not
    dismissed (None when there is none), the count of the rest, what happened, the people it is for (`[]` for
    everyone), `question` (the first item's `questionstate.read` question, for its suggestion, or None) and `items`,
    every waiting item's `{"id", "key"}` in order. The item is the queue's own, with its
    `key` and, for a question, `question` (its options with the notes for and against each). `state` is
    `read_state`'s answer."""
    from .pagedata import PageDataError
    queue = data.queue(person)
    qread = data._questions_for_queue()
    questions = (qread or {}).get("questions") or []
    by_id = {q["id"]: q for q in questions if q.get("pick") is None}
    keyed = [(i, item_key(i, by_id)) for i in queue["items"] if i.get("kind") != "judgment"]   # a scoring line is answered on the Event screen, never in Talk
    waiting = sorted((p for p in keyed if not _hidden(p[0], p[1], state)), key=lambda p: _rank(p[0], by_id))
    try:
        said = happened(data.changes()["changes"], questions)
    except PageDataError:
        said = ""
    out = {"item": None, "more": max(len(waiting) - 1, 0), "happened": said, "for": [], "question": None,
           "items": [{"id": i["id"], "key": k} for i, k in waiting]}
    if waiting:
        first, key = waiting[0]
        out["item"] = {**first, "key": key}
        if first["kind"] == "ask":   # its three answers reach the chat as buttons the way a question's options do
            out["item"]["question"] = {"id": first["id"], "title": first["title"],
                                       "options": [{"id": i, "title": t, "for": [], "against": []} for i, t in queuestate.ASK_BUTTONS]}
        q = _question_of(first, by_id)
        if q is not None:
            out["item"]["question"] = _question_view(q)
            out["question"] = q
        out["for"] = people_for(data, first.get("parts") or [])
    return out


# ---- the suggestion -----------------------------------------------------------------------------

def suggestible(question: dict | None) -> bool:
    return bool(question) and len(question.get("options") or []) >= SECTION["options_min"]


def suggestion_facts(data_question: dict) -> list[dict]:
    """The numbered lines the model is given, `[{"id": "f1", "line"}]`: the question, each option, then each note
    with its stance on its option (newest notes first, at most `facts_max` lines in all). `data_question` is a
    `questionstate.read` question."""
    cap = SECTION["fact_line_max"]
    q = data_question
    lines = []
    under = (q.get("under") or {}).get("title")
    lines.append(f"The question{f' (about “{under}”)' if under else ''}: {q.get('title') or ''}")
    for o in q.get("options") or []:
        lines.append(f"Option {o['id']}: {o.get('title') or ''}")
    notes = []
    for o in q.get("options") or []:
        for n in o.get("evidence") or []:
            notes.append((n.get("at") or "", n["note"], o, n))
    for _at, _id, o, n in sorted(notes, key=lambda t: (t[0], t[1]), reverse=True):
        words = STANCES.get(n.get("stance"), "is about")
        summary = f" {n['summary']}" if n.get("summary") else ""
        lines.append(f"The note “{n.get('title') or n['note']}” {words} option {o['id']}.{summary}")
    return [{"id": f"f{i}", "line": _fit(line, cap)} for i, line in enumerate(lines[:SECTION["facts_max"]], 1)]


def cache_key(data_question: dict) -> str:
    """One suggestion for each question, its options and the notes seen on them."""
    options = sorted(o["id"] for o in data_question.get("options") or [])
    notes = sorted((o["id"], n["note"]) for o in data_question.get("options") or [] for n in o.get("evidence") or [])
    text = json.dumps({"question": data_question["id"], "options": options, "notes": notes}, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def schema_for(facts: list[dict], option_ids: list[str]) -> dict:
    cite = {"type": "string", "enum": [f["id"] for f in facts]}
    sentence = {"type": "object", "properties": {"text": {"type": "string"}, "rests": {"type": "array", "items": cite}},
                "required": ["text", "rests"], "additionalProperties": False}
    props = {"option": {"type": "string", "enum": [*option_ids, ""]}, "because": {"type": "array", "items": sentence}}
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def body(facts: list[dict], option_ids: list[str]) -> dict:
    """The request to Anthropic: the contract's model, prompt and limits, the numbered lines and a schema built for
    them."""
    shown = "\n".join(f"{f['id']}: {f['line']}" for f in facts)
    message = re.sub(r"\{\{facts\}\}", lambda m: shown, SECTION["user_template"])
    return {"model": assistant.CONTRACT["model"], "max_tokens": SECTION["max_tokens"], "system": SECTION["system"],
            "messages": [{"role": "user", "content": message}],
            "output_config": {"format": {"type": "json_schema", "schema": schema_for(facts, option_ids)}}}


def ask(facts: list[dict], option_ids: list[str]) -> dict:
    """The model's answer, not yet validated. Raises TalkNextError (one plain line) for no assistant (the person's own
    key or Claude Code here) or any failure of the call. The relay does not carry this call."""
    if not assistant.connected():
        raise TalkNextError(claudecheck.not_connected_words(NO_KEY))
    key = assistant._key()   # "" on the Claude Code path
    try:
        return assistant._anthropic_answer(body(facts, option_ids))
    except SuggestionError as e:
        line = str(e)
        if line == _REFUSED_BY_ASSISTANT:
            line = REFUSED
        elif line.startswith(_CUT_OFF_BY_ASSISTANT):
            line = TOO_LONG
    except Exception:  # never let a message that may hold the key out
        line = COULD_NOT
    raise TalkNextError(COULD_NOT if key and key in line else line)


def _bad(why: str) -> TalkNextError:
    return TalkNextError(f"The assistant's answer could not be used: {why}.")


def validate(raw, facts: list[dict], option_ids: list[str]) -> dict:
    """`{"option": id or "", "because": [{"text", "rests": [fact ids]}]}`, or TalkNextError with one plain line.
    A wrong shape fails whole. The option must be one of the question's or "" (no pick is shown, and `because` is
    dropped). Otherwise 1 to `sentences_max` sentences of 1 to `sentence_max` characters, no control character but
    a newline, each citing 1 or more lines that exist."""
    if not isinstance(raw, dict) or set(raw) != {"option", "because"}:
        raise _bad("it does not have the fields of a suggestion")
    option, because = raw["option"], raw["because"]
    if not isinstance(option, str) or (option and option not in option_ids):
        raise _bad("it names an option the question does not have")
    if not isinstance(because, list):
        raise _bad("the reasons are not a list")
    if option == "":
        return {"option": "", "because": []}
    if not 1 <= len(because) <= SECTION["sentences_max"]:
        raise _bad(f"a suggestion has 1 to {SECTION['sentences_max']} sentences")
    known = {f["id"] for f in facts}
    out = []
    for i, s in enumerate(because, 1):
        if not isinstance(s, dict) or set(s) != {"text", "rests"}:
            raise _bad(f"sentence {i} does not have the fields text and rests")
        text = s["text"]
        if not isinstance(text, str):
            raise _bad(f"sentence {i} is not text")
        if any(unicodedata.category(c) == "Cc" and c != "\n" for c in text):
            raise _bad(f"sentence {i} holds a control character")
        text = re.sub(r"(?i)signed", "confirmed", assistant._strip(text))
        if not text:
            raise _bad(f"sentence {i} is empty")
        if len(text) > SECTION["sentence_max"]:
            raise _bad(f"sentence {i} is longer than {SECTION['sentence_max']} characters")
        rests = s["rests"]
        if not isinstance(rests, list) or not rests:
            raise _bad(f"sentence {i} cites no line")
        if any(not isinstance(r, str) or r not in known for r in rests):
            raise _bad(f"sentence {i} cites a line that does not exist")
        out.append({"text": text, "rests": list(dict.fromkeys(rests))})
    return {"option": option, "because": out}


def shown_suggestion(saved: dict, question: dict, facts: list[dict]) -> dict:
    """The suggestion as the route serves it: the option's id and title, and each sentence with the lines it cites."""
    by_id = {f["id"]: f["line"] for f in facts}
    titles = {o["id"]: o.get("title") or o["id"] for o in question.get("options") or []}
    option = saved["option"]
    return {"state": "ready", "option": option, "option_title": titles.get(option, "") if option else "",
            "because": [{"text": s["text"], "rests": s["rests"], "lines": [by_id[r] for r in s["rests"] if r in by_id]}
                        for s in saved["because"]], "reason": ""}


# ---- the news: since this person last looked ----------------------------------------------------

CHECK_WORKED = "Its demo step worked at {at}."
CHECK_NOT_RUN = "Its demo step has not been run since its last change."
CHECK_NONE = "No demo step shows it yet."
CHECK_BROKEN = "Its demo step is broken by a cut."
CHECK_PARTS_MAX = 3          # the parts of one line that get their own demo check
NEWS_NO_KEY = NO_KEY
_DEMO_WORD = re.compile(r"(?i)\bdemo\b")
# the demo results a sentence can state, and the words of a check that say each
_DEMO_STATES = (
    (re.compile(r"(?i)\bworked\b"), "worked at"),
    (re.compile(r"(?i)\b(?:not|never)\s+(?:been\s+)?run\b"), "has not been run"),
    (re.compile(r"(?i)\bno demo step"), "No demo step"),
    (re.compile(r"(?i)\bbroken\b"), "broken by a cut"),
)


def _sorted_unique(ids) -> list[str]:
    return sorted({i for i in ids if isinstance(i, str) and i})


def demo_steps_by_part(data, project=None) -> dict | None:
    """`{part id: [{"state", "at"}]}`: for each part, the demo steps that show it in the current demo of every idea
    (`demostate.demo_state`, `state` one of its four states, `at` the newest run's time or ""). An idea with no demo
    adds nothing. None when the demo could not be read, so no line claims "no demo step shows it"."""
    from . import demostate
    from .pagedata import PageDataError

    def ask():
        reader = demostate.Reader(data.conn)
        out: dict[str, list] = {}
        for idea in reader(demostate.IDEAS):
            try:
                state = demostate.demo_state(reader, Path(data.root) / "changes.jsonl", idea["id"], project=project)
            except demostate.DemoStateError:
                continue
            for step in state["steps"]:
                for part in step["parts"]:
                    out.setdefault(part["id"], []).append({"state": step["state"], "at": (step.get("run") or {}).get("at") or ""})
        return out
    try:
        return data._read(ask)
    except (PageDataError, demostate.DemoStateError, OSError, ValueError):
        return None


def check_for(steps: list) -> str:
    """What the demo steps that show one part say, in fixed words: all worked (the oldest run's time), one broken by
    a cut, none shows it, else not run since the last change."""
    if not steps:
        return CHECK_NONE
    states = {s["state"] for s in steps}
    if "broken by a cut" in states:
        return CHECK_BROKEN
    if states == {"worked"}:
        return CHECK_WORKED.format(at=min(s["at"] for s in steps))
    return CHECK_NOT_RUN


def check_text(parts: list, by_part: dict | None) -> str:
    """The demo check of a line about these parts (`[(id, title)]`): "" for a line about no part or when the demo
    could not be read; the check itself for one part; for several, each part's check after its name in quotes."""
    if not parts or by_part is None:
        return ""
    if len(parts) == 1:
        return check_for(by_part.get(parts[0][0], []))
    return " ".join(f"“{_fit(t, QUOTE_MAX)}”: {check_for(by_part.get(i, []))}" for i, t in parts[:CHECK_PARTS_MAX])


def check_shown(parts: list, by_part: dict | None) -> bool:
    """Whether at least one of the parts `check_text` names (all of one part, else the first `CHECK_PARTS_MAX`) has a
    demo step that shows it (so the demo has something to open)."""
    return bool(parts and by_part is not None and any(by_part.get(i) for i, _ in parts[:CHECK_PARTS_MAX]))


# stand-in words (picks page)
PIN_MADE = "{who} pinned a note on {where}: {words}"
PIN_ON_STEP = "the picture of the step “{step}”"
PIN_ON_PICTURE = "a picture"
PIN_DONE = "{who} marked {author}'s pin done: {words}"
PIN_WONT = "{who} marked {author}'s pin as won't do: {words}"
PIN_STATE_LINES = {"done": PIN_DONE, "wont": PIN_WONT}

# the pins of the copy, read by the talk box's own small queries (no dependence on the pin screen's reads)
_PINS = "MATCH (p:Pin) RETURN p.id AS id, p.at AS at, p.by AS by, p.words AS words"
_PIN_PARTS = "MATCH (p:Pin)-[:ABOUT]->(c:Choice) RETURN p.id AS pin, c.id AS id, c.title AS title ORDER BY c.id"
_PIN_SENT = "MATCH (p:Pin)-[:SENT_TO]->(a:Agent) RETURN p.id AS pin, a.id AS agent"
_PIN_STATES = "MATCH (s:PinState)-[:OF]->(p:Pin) RETURN p.id AS pin, s.id AS id, s.at AS at, s.by AS by, s.state AS state"
_PIN_STEPS = "MATCH (p:Pin)-[:PINNED_ON]->(:Picture)-[:OF]->(d:DemoStep) RETURN p.id AS pin, d.title AS title"


def pins_read(data) -> list[dict]:
    """The copy's pins, oldest first, each `{"id", "at", "by", "words", "step", "parts": [(id, title)], "to": [agent id],
    "state", "state_id", "state_at", "state_by"}` (`state` is the newest PinState, `open` when none). Nothing unless the
    switch `pins` is on and the copy's kinds hold the pin kinds; a read that cannot be made gives no pins."""
    from . import pins, research, switches
    try:
        root = Path(data.root)
        if not switches.is_on("pins", root) or not pins._kinds_allow(research._kinds_in_force(root)):
            return []
        rows = data._read(lambda: data._rows(_PINS))
        parts, sent, states, steps = (data._read(lambda q=q: data._rows(q)) for q in (_PIN_PARTS, _PIN_SENT, _PIN_STATES, _PIN_STEPS))
        states = [s for s in states if s.get("at")]
        latest = pins.newest(states, pins.tied_seqs(data._log_entries()[0], states))   # one rule with the Design screen and the hook note
    except Exception:   # a copy whose graph has no pins gives none
        return []
    out = []
    for r in rows:
        if not r.get("id") or not r.get("at"):
            continue
        newest = latest.get(r["id"]) or {}
        step = next((s["title"] for s in steps if s["pin"] == r["id"] and s.get("title")), "")
        out.append({"id": r["id"], "at": r["at"], "by": r.get("by") or "", "words": r.get("words") or "", "step": step,
                    "parts": [(c["id"], c.get("title") or c["id"]) for c in parts if c["pin"] == r["id"]],
                    "to": sorted({a["agent"] for a in sent if a["pin"] == r["id"]}),
                    "state": newest.get("state") if newest.get("state") in ("open", "done", "wont") else "open",
                    "state_id": newest.get("id") or "", "state_at": newest.get("at") or "", "state_by": newest.get("by") or ""})
    out.sort(key=lambda p: (p["at"], p["id"]))
    return out


def pin_events(pins: list) -> list[dict]:
    """The news events of the pins (`pins_read`'s shape), oldest first: one for each pin made and one for each pin whose
    newest state is done or won't do (dated by that state), each with the pin's parts."""
    cap = SECTION["news_line_max"]
    out = []
    for p in pins:
        words = _fit(p["words"], QUOTE_MAX)
        where = PIN_ON_STEP.format(step=designtalk.step_title(p["step"])) if designtalk.step_title(p.get("step") or "") else PIN_ON_PICTURE
        out.append({"id": f"pin:{p['id']}", "kind": "Pin", "item": p["id"], "at": p["at"], "parts": list(p["parts"]),
                    "line": _fit(PIN_MADE.format(who=_who(p["by"]) or "Someone", where=where, words=words), cap)})
        line = PIN_STATE_LINES.get(p["state"])
        if line and p["state_at"]:
            out.append({"id": f"pinstate:{p['state_id'] or p['id']}", "kind": "Pin", "item": p["id"], "at": p["state_at"],
                        "parts": list(p["parts"]), "line": _fit(line.format(who=_who(p["state_by"]) or "Someone", author=_who(p["by"]) or "someone", words=words), cap)})
    out.sort(key=lambda e: (e["at"], e["id"]))
    return out


# stand-in words (picks page)
LIVE_FOUND = "Product: found the {kind} {name} ({source}). Not the right one? Name it in .all-nighter/product.toml in the project."  # stand-in words (picks page)
LIVE_MISSING = "Product: {name} can't run on this laptop: {missing}. The Product screen shows the drawing."  # stand-in words (picks page)
LIVE_NOW = "The Product screen now shows {name} running live ({shows}). The drawing is one tap away."  # stand-in words (picks page)
LIVE_KIND_WORDS = {"website": "website", "cli": "command-line tool", "phone-web": "phone app's web build",  # stand-in words (picks page)
                   "desktop-web": "desktop app's page"}  # stand-in words (picks page)
LIVE_OPEN_PRODUCT = "Open Product"  # stand-in words (picks page)
LIVE_ID = "productlive:"   # the ids of the lines below: `productlive:found:<time>`, `productlive:missing:<time>`, `productlive:live:<time>`
LIVE_WORD_MAX = 120


def _live_state(root) -> dict | None:
    """This laptop's `<copy>/live/state.json` (written by `productlive`), or None when it is missing or cannot be read."""
    from . import productlive
    try:
        found = json.loads((productlive.state_dir(root) / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def _live_text(value) -> str:
    return _fit(" ".join(value.split()), LIVE_WORD_MAX) if isinstance(value, str) else ""


def live_events(data) -> list[dict]:
    """The news events of the live Product frame, oldest first, from this laptop's own `live/state.json` (never from a
    record): what was found for the product at `found_at`, why it cannot run here when a tool is missing (same time), and
    when the frame began showing it running at `live_at`. Nothing unless the switches `product_live` and `product_drawn`
    are both on (and then nothing of `live/` is read before that); a missing or unreadable file gives none."""
    from . import productlive, switches
    try:
        root = Path(data.root)
        if not (switches.is_on(productlive.SWITCH, root) and switches.is_on("product_drawn", root)):
            return []
        state = _live_state(root)
    except Exception:
        return []
    if not state:
        return []
    out = []
    found, found_at, live_at = state.get("found"), state.get("found_at"), state.get("live_at")
    name = ""
    if isinstance(found, dict) and found:
        name = _live_text(found.get("name"))
        kind = LIVE_KIND_WORDS.get(found.get("kind"))
        if kind and name and _live_text(found.get("source")) and isinstance(found_at, str) and found_at:
            out.append({"id": f"{LIVE_ID}found:{found_at}", "kind": "ProductLive", "item": "", "at": found_at, "parts": [],
                        "line": LIVE_FOUND.format(kind=kind, name=name, source=_live_text(found.get("source")))})
        missing = _live_text(found.get("missing"))
        if missing and name and isinstance(found_at, str) and found_at:
            out.append({"id": f"{LIVE_ID}missing:{found_at}", "kind": "ProductLive", "item": "", "at": found_at, "parts": [],
                        "line": LIVE_MISSING.format(name=name, missing=missing)})
    shows = productlive.LINES.get(state.get("live_shows"))
    if name and shows and isinstance(live_at, str) and live_at:
        out.append({"id": f"{LIVE_ID}live:{live_at}", "kind": "ProductLive", "item": "", "at": live_at, "parts": [],
                    "line": LIVE_NOW.format(name=name, shows=shows.split(": ", 1)[-1])})
    return out


def unowned_pins(pins: list, helpers: list, live: set) -> dict:
    """`{part id: {"title", "pins": [{"id", "by", "words"}]}}`: the open pins that no helper's current task serves (none of its
    parts is served, as `pins.owners_of` reads it), by each part they are about, oldest first."""
    from . import pins as pinsmod
    out = {}
    for p in pins:
        ids = [i for i, _ in p["parts"]]
        if p["state"] != "open" or not ids or pinsmod.owners_of(helpers, live | set(ids), ids):
            continue
        for i, title in p["parts"]:
            out.setdefault(i, {"title": title, "pins": []})["pins"].append({"id": p["id"], "by": p["by"], "words": p["words"]})
    return out


def build_events(changes: list, questions: list, helpers: list, handouts: dict, messages: list, names: dict) -> list[dict]:
    """The events of the news, oldest first, each `{"id", "kind", "item", "line", "at", "parts": [(id, title)]}`:
    a change made, a question asked, a pick, a hand-off, a message (with whether it was heard or said back), a
    said-back line about a version and a claim. `kind` and `item` name the graph item the line is about. The
    talk box's own agent makes no claim or said-back line here. Nothing in it is the team's to decide."""
    held = {q["pick"]["version"] for q in questions if q.get("pick") and q["pick"].get("version")}
    held |= {q["asked_in"] for q in questions if q.get("asked_in")}
    cap = SECTION["news_line_max"]
    out = []
    full = {a["id"]: a.get("name") or a["id"] for a in helpers}   # the full name of every helper passed in; the lines choose which to show
    for m in messages:
        full.setdefault(m["agent"], m.get("agent_name") or m["agent"])

    def add(id_, kind, item, line, at, parts=(), who=()):
        """`line` is the words, or a function of the shown names (`{helper id: name}`) when the line names the helpers `who`."""
        if at:
            e = {"id": id_, "kind": kind, "item": item, "line": line if isinstance(line, str) else "", "at": at, "parts": list(parts)}
            if not isinstance(line, str):
                e["make"], e["who"] = line, {i: full[i] for i in who}
            out.append(e)
    for v in changes:
        if v["id"] not in held:
            add(f"change:{v['id']}", "Version", v["id"],
                f"{_who(v['signer'])} made a change at {v.get('at')}: “{_fit(v['sentence'], QUOTE_MAX)}”", v.get("at"))
    for q in questions:
        title = _fit(q.get("title") or "", QUOTE_MAX)
        add(f"question:{q['id']}", "Question", q["id"], f"{_who(q.get('asked_by')) or 'Someone'} asked the team at {q.get('at')}: “{title}”", q.get("at"))
        p = q.get("pick")
        if p:
            add(f"pick:{p['id']}", "Question", q["id"], f"{_who(p.get('by')) or 'Someone'} picked “{_fit(p.get('option_title') or '', QUOTE_MAX)}” "
                f"for “{title}” at {p.get('at')}", p.get("at"))
    for part, h in handouts.items():
        title = names.get(part) or part
        by = f"{_who(h['by'])} asked for it" if h.get("by") else "the program chose it"
        if h.get("laptop"):
            line = f"“{_fit(title, QUOTE_MAX)}” was handed to {h['laptop']}'s laptop at {h.get('at')} ({by})"
        else:
            line = f"“{_fit(title, QUOTE_MAX)}” was taken back from every laptop at {h.get('at')} ({by})"
        add(f"handout:{h['handout']}", "Choice", part, line, h.get("at"), [(part, title)])
    for m in messages:
        who = _who(m.get("by")) or "Someone"
        when = max(m.get("at") or "", (m.get("heard_at") or ""), (m.get("said_back") or {}).get("at") or "")
        end = (f" It said back at {m['said_back']['at']}: “{_fit(m['said_back']['line'], QUOTE_MAX)}”" if m.get("said_back")
               else f" It heard it at {m['heard_at']}." if m.get("heard_at") else " It has not heard it yet.")
        add(f"message:{m['id']}", "Agent", m["agent"],
            lambda nm, who=who, m=m, end=end: f"{who} sent {nm[m['agent']]} a message at {m.get('at')}: “{_fit(m['words'].strip().rstrip('.'), QUOTE_MAX)}”.{end}",
            when, who=[m["agent"]])
    for a in helpers:
        if a.get("tool") == "talk box":
            continue
        parts = [(c["id"], c.get("title") or c["id"]) for w in a.get("works") or [] for c in w.get("choices") or []]
        for w in a.get("works") or []:
            add(f"claim:{w['id']}", "Work", w["id"],
                lambda nm, a=a, w=w: f"{nm[a['id']]} started “{_fit(w.get('title') or w['id'], QUOTE_MAX)}” at {w.get('at')}", w.get("at"),
                [(c["id"], c.get("title") or c["id"]) for c in w.get("choices") or []], who=[a["id"]])
        for h in a.get("heard") or []:
            if h.get("said") and h.get("said_at"):
                add(f"said:{h.get('said_id') or a['id'] + ':' + h['version']}", "Version", h["version"],
                    lambda nm, a=a, h=h: f"{nm[a['id']]} said back at {h['said_at']}: “{_fit(h['said'], QUOTE_MAX)}”", h["said_at"],
                    list(dict.fromkeys(parts)), who=[a["id"]])
    name_lines(out)
    out.sort(key=lambda e: (e["at"], e["id"]))
    return out


def name_lines(events: list[dict]) -> None:
    """Write the words of every event that names a helper (those with `make`), in place: a helper reads as its name without
    the session id (`design.shown_names`, the Design screen's rule) unless another helper named by these same events would
    then read the same. One name for a helper in every line. Call it again on the events a read returns, so only the
    helpers on screen count."""
    from . import design
    full = {}
    for e in events:
        for i, n in (e.get("who") or {}).items():
            full.setdefault(i, n)
    shown = design.shown_names(full)
    for e in events:
        if e.get("make"):
            e["line"] = _fit(e["make"](shown), SECTION["news_line_max"])


STALE_NEWS = "An answer to {who}'s question “{asked}” rested on a line that has changed."
STALE_ASKED_MAX = 60


def stale_events(data, person: str | None, changes: list) -> list[dict]:
    """One event for each ready talk turn for `person` (named in its `for`, or for everyone) whose answer rested on
    a line that has changed (`talk.changed_since`), dated by the newest version, which is the change that changed
    it. Reads only."""
    from . import talk, talkrecords
    now = [v["at"] for v in changes if v.get("current") and v.get("at")]
    turns = [t for t in talkrecords.read_turns(data)[0]
             if t.get("rests_on") and (not t.get("for") or person in t["for"])]
    if not now or not turns:
        return []
    facts_now = talk.facts(data, [], talk.handout_context(data))
    out = []
    for t in turns:
        if talk.changed_since(t, facts_now):
            who = _who(t.get("asked_by")) or "Someone"
            out.append({"id": f"stale:{t['id']}", "kind": "TalkTurn", "item": t["id"], "at": max(now), "parts": [],
                        "line": STALE_NEWS.format(who=who, asked=_fit(t.get("asked") or "", STALE_ASKED_MAX))})
    return out


REPORT_LINES_MAX = 20        # the part-report lines the news shows (switch `part_reports`); the rest are counted in `reports_more`


def report_events(data) -> list[dict]:
    """The news events of the part reports (switch `part_reports`, read by the caller), each as `build_events` makes
    them, `kind` PartReport, `item` the report's id and `report` the same, `parts` the part it is about. Reads only."""
    from . import partreport
    out = []
    for r in partreport.every(data):
        if not r["at"]:
            continue
        e = {"id": f"report:{r['id']}", "kind": partreport.KIND, "item": r["id"], "line": _fit(partreport.line(r), SECTION["news_line_max"]),
             "at": r["at"], "parts": [(r["part"], r["title"] or r["part"])] if r.get("part") else [], "report": r["id"]}
        name = (r.get("helper") or "").strip()
        if name and partreport.names_helper(r):   # the helper's name is chosen with the news's other lines (a report with no Agent stands alone)
            key = r.get("agent") or e["id"]
            e["who"] = {key: name}
            e["make"] = lambda nm, r=r, key=key: partreport.line(r, nm[key])
        out.append(e)
    return out


def news(data, person: str | None, looked_at: str, project=None, skip=None) -> dict:
    """`{"lines": [{"id", "kind", "item", "line", "at", "check"}], "total": n}`: the events since `looked_at` (all of
    them when it is empty), oldest first, the newest `news_lines_max` of them, each with the demo check of the parts
    it is about. With `skip` (the chat's own read: the ids the person has already met) the OLDEST lines come, an event at
    exactly `looked_at` is still news unless it is in `skip`, and `"again"` maps each skipped event's id to its line as it
    reads now. No person, no news. Reads only; a read that cannot be made gives no news, never a wrong line.

    With the switch `part_reports` on, the part reports after `looked_at` (the same rules, `skip` included) come FIRST in
    `lines`, newest first, each `{"id": "report:<id>", "kind": "PartReport", "item": <id>, ..., "report": <id>}`, at most
    `REPORT_LINES_MAX` of them (with `skip` the reports and the other lines are drawn from ONE oldest-first pool, up to the first
    that would pass either cap, so every line drawn is older than every line left out; the drawn reports are then shown newest first); the answer then
    also has `"reports_more"`, how many it left out. They are never part of `total` (which counts only the other lines, so
    the summary of many and "and N more" are as they were) and the model is never given them. Off, the answer has no such key."""
    from . import switches, talkrecords
    from .pagedata import PART_NAMES, PageDataError
    if person is None:
        return {"lines": [], "total": 0}
    try:
        questions = ((data._questions_for_queue() or {}).get("questions")) or []
        changes = data.changes()["changes"]
        helpers = data.helpers()["helpers"]
        held = handout.current(data)
        messages = talkrecords.messages_sent(data)
        ids = _sorted_unique(held)
        names = {r["id"]: r["title"] for r in data._read(lambda: data._rows(PART_NAMES, {"ids": ids}))} if ids else {}
        stale = stale_events(data, person, changes)
        reports_on = switches.is_on("part_reports", data.root)
        reports = report_events(data) if reports_on else []
        pinned = pin_events(pins_read(data))
        if skip is not None:   # the docked chat's own read: its fixed-word lines never go to the model that writes a summary
            pinned += live_events(data)
    except PageDataError:
        return {"lines": [], "total": 0}
    events = build_events(changes, questions, helpers, held, messages, names) + stale + pinned
    events.sort(key=lambda e: (e["at"], e["id"]))
    reports.sort(key=lambda e: (e["at"], e["id"]))
    again = {e["id"]: e["line"] for e in events + reports if skip and e["id"] in skip}
    if skip is None:
        events = [e for e in events if e["at"] > (looked_at or "")]
        reports = [e for e in reports if e["at"] > (looked_at or "")]
    else:
        events = [e for e in events if e["at"] >= (looked_at or "") and e["id"] not in skip]
        reports = [e for e in reports if e["at"] >= (looked_at or "") and e["id"] not in skip]
    if skip is None:
        kept = events[-SECTION["news_lines_max"]:]
        kept_reports = reports[-REPORT_LINES_MAX:]
    else:   # ONE oldest-first pool, so everything drawn is older than everything left out and a read can never skip a line
        kept, kept_reports = [], []
        for e in sorted(events + reports, key=lambda e: (e["at"], e["id"])):
            into, cap = (kept_reports, REPORT_LINES_MAX) if e.get("report") else (kept, SECTION["news_lines_max"])
            if len(into) >= cap:
                break
            into.append(e)
    kept_reports.reverse()   # newest first
    shown = kept_reports + kept
    name_lines(shown)   # a helper keeps its session id only if another helper in THESE lines would read the same
    by_part = demo_steps_by_part(data, project) if any(e["parts"] for e in shown) else {}
    lines = [{"id": e["id"], "kind": e["kind"], "item": e["item"], "line": e["line"], "at": e["at"],
              "check": check_text(e["parts"], by_part), "shown": check_shown(e["parts"], by_part),
              **({"report": e["report"]} if e.get("report") else {})} for e in shown]
    out = {"lines": lines, "total": len(events), "again": again}
    if reports_on:
        out["reports_more"] = len(reports) - len(kept_reports)
    return out


def news_facts(lines: list[dict]) -> list[dict]:
    """The numbered lines the model is given, `[{"id": "n1", "line": text, "key": the line's own id}]`, oldest first;
    a line with a demo check ends with it."""
    return [{"id": f"n{i}", "key": l["id"], "line": l["line"] + (f" Check: {l['check']}" if l["check"] else "")}
            for i, l in enumerate(lines, 1)]


def news_cache_key(person: str, lines: list[dict]) -> str:
    """One summary for each person and each set of lines (the ids, the words and the checks)."""
    text = json.dumps({"person": person, "lines": [(l["id"], l["line"], l["check"]) for l in lines]}, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def news_body(facts: list[dict]) -> dict:
    cite = {"type": "string", "enum": [f["id"] for f in facts]}
    sentence = {"type": "object", "properties": {"text": {"type": "string"}, "rests": {"type": "array", "items": cite}},
                "required": ["text", "rests"], "additionalProperties": False}
    schema = {"type": "object", "properties": {"sentences": {"type": "array", "items": sentence}},
              "required": ["sentences"], "additionalProperties": False}
    shown = "\n".join(f"{f['id']}: {f['line']}" for f in facts)
    message = re.sub(r"\{\{lines\}\}", lambda m: shown, SECTION["news_user_template"])
    return {"model": assistant.CONTRACT["model"], "max_tokens": SECTION["news_max_tokens"], "system": SECTION["news_system"],
            "messages": [{"role": "user", "content": message}],
            "output_config": {"format": {"type": "json_schema", "schema": schema}}}


def ask_news(facts: list[dict]) -> dict:
    """The model's summary, not yet validated; the same rules as `ask` (Claude Code or own key, never the relay, one plain line on failure)."""
    if not assistant.connected():
        raise TalkNextError(claudecheck.not_connected_words(NEWS_NO_KEY))
    key = assistant._key()   # "" on the Claude Code path
    try:
        return assistant._anthropic_answer(news_body(facts))
    except SuggestionError as e:
        line = str(e)
        if line == _REFUSED_BY_ASSISTANT:
            line = REFUSED
        elif line.startswith(_CUT_OFF_BY_ASSISTANT):
            line = TOO_LONG
    except Exception:  # never let a message that may hold the key out
        line = COULD_NOT
    raise TalkNextError(COULD_NOT if key and key in line else line)


def validate_news(raw, facts: list[dict], lines: list[dict], kept: bool = False) -> dict:
    """`{"sentences": [{"text", "rests": [line ids]}]}`, or TalkNextError with one plain line. A wrong shape fails
    whole. 1 to `news_sentences_max` sentences of 1 to `news_sentence_max` characters, no control character but a
    newline, each citing 1 or more lines that exist (the answer's `n<k>` ids become the lines' own ids). A sentence
    that names a demo result (worked, not run, no demo step shows it, broken) or the demo at all must cite a line
    with a demo check, and every result it names must be in a cited check's words. A kept summary (`kept`) cites the
    lines' own ids and is checked by the same rules."""
    if not isinstance(raw, dict) or set(raw) != {"sentences"} or not isinstance(raw["sentences"], list):
        raise _bad("it does not have the fields of a summary")
    sentences = raw["sentences"]
    if not 1 <= len(sentences) <= SECTION["news_sentences_max"]:
        raise _bad(f"a summary has 1 to {SECTION['news_sentences_max']} sentences")
    own = {f["key"]: f["key"] for f in facts} if kept else {f["id"]: f["key"] for f in facts}
    checks = {l["id"]: l["check"] for l in lines}
    out = []
    for i, s in enumerate(sentences, 1):
        if not isinstance(s, dict) or set(s) != {"text", "rests"}:
            raise _bad(f"sentence {i} does not have the fields text and rests")
        text = s["text"]
        if not isinstance(text, str):
            raise _bad(f"sentence {i} is not text")
        if any(unicodedata.category(c) == "Cc" and c != "\n" for c in text):
            raise _bad(f"sentence {i} holds a control character")
        text = re.sub(r"(?i)signed", "confirmed", assistant._strip(text))
        if not text:
            raise _bad(f"sentence {i} is empty")
        if len(text) > SECTION["news_sentence_max"]:
            raise _bad(f"sentence {i} is longer than {SECTION['news_sentence_max']} characters")
        rests = s["rests"]
        if not isinstance(rests, list) or not rests:
            raise _bad(f"sentence {i} cites no line")
        if any(not isinstance(r, str) or r not in own for r in rests):
            raise _bad(f"sentence {i} cites a line that does not exist")
        ids = list(dict.fromkeys(own[r] for r in rests))
        named = [phrase for pattern, phrase in _DEMO_STATES if pattern.search(text)]
        if named or _DEMO_WORD.search(text):
            cited = " ".join(checks[x] for x in ids if checks.get(x))
            if not cited or any(phrase not in cited for phrase in named):
                raise _bad(f"sentence {i} states a demo result that no line it cites says")
        out.append({"text": text, "rests": ids})
    return {"sentences": out}


def shown_news(saved: dict, lines: list[dict]) -> dict:
    """The summary as the route serves it: each sentence with the lines it cites (each with its demo check)."""
    by_id = {l["id"]: {"line": l["line"], "check": l["check"]} for l in lines}
    return {"state": "ready", "sentences": [{"text": s["text"], "rests": s["rests"], "lines": [by_id[r] for r in s["rests"] if r in by_id]}
                                            for s in saved["sentences"]], "reason": ""}
