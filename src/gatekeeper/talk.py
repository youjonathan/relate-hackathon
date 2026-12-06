"""The talk box's answer: one model call that answers a question from the plan's own lines.

`facts` turns the answers the page already gives (`PageData.changes`, `change`, `helpers`, `event`)
and the earlier talk turns into numbered plain lines. `ask` sends them, the product state and the
question to Claude on the person's own `ANTHROPIC_API_KEY` (never the relay), and `validate_answer`
keeps only an answer whose every sentence cites lines that exist. `to_turn` makes the dict that
`talkrecords` records. Nothing here writes to the graph, signs, or reads any other part of the plan.

The caps, the system prompt and the user-message template live in the `talk` section of
`assistant_contract.json`. The request and the failures are the Notes assistant's own
(`assistant._anthropic_answer`). No message made here contains the key.
"""

import re
import unicodedata

from . import assistant
from .assistant import SuggestionError, _strip
from .eventstate import EventStateError
from .pagedata import PageDataError

TALK = assistant.CONTRACT["talk"]
NO_KEY = "No assistant is connected: this page server has no ANTHROPIC_API_KEY."
NO_STATE = "There is no current version of the product, so no change can be drafted."
REFUSED = "The model would not answer this question."
TOO_LONG = "The answer was too long to use; ask a shorter question."
# the Notes assistant's own lines for a refusal and a cut-off answer (`assistant._anthropic_answer`), which
# say "suggestion" and "shorter text"
_REFUSED_BY_ASSISTANT = "The assistant declined to write a suggestion for this text."
_CUT_OFF_BY_ASSISTANT = "The assistant ran out of room before it finished."


class TalkError(Exception):
    """One plain line for the person; never holds a key or a header."""


# ---- the facts --------------------------------------------------------------------------------

def _fit(text, limit: int) -> str:
    """One line of at most `limit` characters: spaces squashed, control and half-emoji characters
    gone, "signed" never written, cut at a word with "…" when too long."""
    text = " ".join(str(text).split())
    text = "".join(c for c in text if unicodedata.category(c) not in ("Cc", "Cs"))
    text = re.sub(r"(?i)signed", "confirmed", text)
    if len(text) <= limit:
        return text
    cut = text[:limit - 1]
    space = cut.rfind(" ")
    if space > limit // 2:
        cut = cut[:space]
    return cut.rstrip(" ,;:.-") + "…"


def _when(at) -> str:
    m = re.fullmatch(r"(\d{4}-\d\d-\d\d)T(\d\d:\d\d):\d\dZ", at) if isinstance(at, str) else None
    return f"{m.group(1)} {m.group(2)} UTC" if m else str(at or "")


def _current(changes: list) -> list:
    """The current versions, newest first."""
    return sorted((v for v in changes if v["current"]), key=lambda v: v["at"], reverse=True)


def _numbers(changes: list) -> dict:
    """Each version's number: 1 for one that replaces nothing, else one more than the highest it replaces."""
    by_id = {v["id"]: v for v in changes}
    done: dict[str, int] = {}

    def number(vid: str, trail: tuple = ()) -> int:
        if vid in done:
            return done[vid]
        if vid not in by_id or vid in trail:
            return 0
        n = 1 + max([number(r, trail + (vid,)) for r in by_id[vid]["replaces"]] or [0])
        done[vid] = n
        return n
    return {v["id"]: number(v["id"]) for v in changes}


def facts(data, turns) -> list[dict]:
    """The plan as numbered lines: `[{"id": "f1", "kind", "item", "line", "read"}, ...]`.

    `data` is a `PageData`; `turns` are earlier talk turns as dicts (the turn dict plus `id`), oldest
    first. Lines are in plain words, each at most `fact_line_max` characters, at most `facts_max` of
    them. Reads only through `changes()`, `change()`, `helpers()` and `event()`."""
    out: list[dict] = []
    cap = TALK["fact_line_max"]

    def add(kind: str, item: str, line: str, read: str) -> None:
        out.append({"id": f"f{len(out) + 1}", "kind": kind, "item": item, "line": _fit(line, cap), "read": read})

    changes = data.changes()["changes"]
    num = _numbers(changes)
    now = _current(changes)
    for v in now:
        add("Version", v["id"],
            f'The plan now is version {num[v["id"]]} of the idea "{v["idea"] or "(unnamed)"}", made by '
            f'{v["signer"]} at {_when(v["at"])}: {v["sentence"]}', "GET /api/changes")
    if now and now[0]["product"]:
        add("Version", now[0]["id"], f'The product now: {now[0]["product"]}', "GET /api/changes")
    for v in sorted(changes, key=lambda v: v["at"]):
        reason = f' Reason: {v["reason"]}' if v["reason"] else ""
        add("Version", v["id"], f'Version {num[v["id"]]} was made by {v["signer"]} at {_when(v["at"])}: '
            f'{v["sentence"]}{reason}', "GET /api/changes")
    for n in (now[0]["part_notes"] if now else []):
        add("Choice", n["part"], f'Part in the plan now: {n["name"]}. {n["text"]}'.rstrip(". ") + ".",
            "GET /api/changes")
    for v in sorted(changes, key=lambda v: v["at"]):
        for d in v["drop_reasons"]:
            why = f' Reason: {d["reason"]}' if d["reason"] else ""
            add("Choice", d["part"], f'The part {d["name"]} was dropped by version {num[v["id"]]}.{why}',
                "GET /api/changes")

    if now:
        read = f'GET /api/changes/{now[0]["id"]}'
        shown = data.change(now[0]["id"])
        label = f'version {num[now[0]["id"]]}'
        means = {"stop": "stop", "warning": "a warning", "carry on": "carry on"}
        for h in shown.get("helpers", []):
            heard = (f'{h["name"]} heard {label} at {_when(h["heard_at"])}.' if h["heard"]
                     else f'{h["name"]} has not heard {label} yet.')
            mean = means.get(h["answer"])
            if mean:
                why = f' ({h["why_text"]})' if h["why_text"] else ""
                heard += f" For it the change means: {mean}{why}."
            add("Agent", h["id"], heard, read)
            if h.get("said"):
                add("Agent", h["id"], f'{h["name"]} said back: {h["said"]}', read)

    for h in data.helpers()["helpers"]:
        where = f'{h["tool"]}, on {h["laptop"]}' if h.get("laptop") else str(h["tool"])
        for w in h["works"]:
            add("Work", w["id"], f'{h["name"]} ({where}) took the task {w["title"]} at {_when(w["at"])}.',
                "GET /api/helpers")

    try:
        ev = data.event()
    except (EventStateError, PageDataError):
        ev = None
    if ev and ev.get("event"):
        read = "GET /api/event"
        add("", "", f'The event is {ev["event"]["name"]}.', read)
        if ev["clock"].get("line"):
            add("", "", ev["clock"]["line"], read)
        for ln in ev["lines"]:
            said = ("answered by " + ", ".join(a["title"] for a in ln["answered_by"])
                    if ln["answered_by"] else "nothing answers it yet")
            add("ScoringLine", ln["id"], f'Scoring line {ln["name"]}, {ln["points"]} points: {said}.', read)
        for it in ev["items"]:
            said = ("shown by " + ", ".join(s["title"] for s in it["shown_by"])
                    if it["shown_by"] else "nothing in the record shows it yet")
            add("RequiredItem", it["id"], f'Required item ({said}): {it["words"]}', read)

    for t in list(turns)[-TALK["turns_in_facts"]:]:
        answer = " ".join(s["text"] for s in t["sentences"]) if t["answered"] else "The plan did not say."
        add("TalkTurn", t["id"], f'{t["by"]} asked at {_when(t["at"])}: "{_fit(t["asked"], 60)}" '
            f'Answer: {answer}', "GET /api/talk")
    return out[:TALK["facts_max"]]


def state_for(data):
    """The product state of the current version (`assistant.build_state`), or None when there is no
    current version, or the product cannot go to the assistant (`assistant.check_state`)."""
    now = _current(data.changes()["changes"])
    if not now:
        return None
    try:
        state = assistant.build_state(data, now[0]["id"])
        assistant.check_state(state)
    except SuggestionError:
        return None
    return state


# ---- the request ------------------------------------------------------------------------------

def schema_for(facts_: list[dict], state) -> dict:
    """The answer's JSON schema: a sentence cites only fact ids that exist; `change` is the Notes
    assistant's schema for this product and is left out when there is no state."""
    cite = {"type": "string"}
    if facts_:
        cite["enum"] = [f["id"] for f in facts_]
    props = {"answered": {"type": "boolean"},
             "sentences": {"type": "array", "items": {
                 "type": "object", "properties": {"text": {"type": "string"},
                                                  "facts": {"type": "array", "items": cite}},
                 "required": ["text", "facts"], "additionalProperties": False}},
             "wants_change": {"type": "boolean"}}
    if state is not None:
        props["change"] = assistant.schema_for(state)
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _tagless(text: str) -> str:
    return text.replace("</asked>", "</ asked>").replace("<asked>", "< asked>")


def user_message(asked: str, facts_: list[dict], state) -> str:
    """The user message from the contract's template, in one pass so words that look like a
    placeholder are left alone."""
    values = {"facts": "\n".join(f'{f["id"]}: {_tagless(f["line"])}' for f in facts_) or "(no facts)",
              "state": assistant.state_text(state) if state is not None else NO_STATE,
              "asked": _tagless(asked)}
    return re.sub(r"\{\{(facts|state|asked)\}\}", lambda m: values[m.group(1)], TALK["user_template"])


def body(asked: str, facts_: list[dict], state) -> dict:
    """The request to Anthropic: the contract's model, prompt and limits, the facts, the product state
    (when there is one) and the question, and a schema built for these facts."""
    c = assistant.CONTRACT
    return {"model": c["model"], "max_tokens": TALK["max_tokens"], "system": TALK["system"],
            "messages": [{"role": "user", "content": user_message(asked, facts_, state)}],
            "output_config": {"format": {"type": "json_schema", "schema": schema_for(facts_, state)}}}


def ask(asked: str, facts_: list[dict], state) -> dict:
    """The model's answer, not yet validated. Raises TalkError (one plain line) for no own key, or any
    failure of the call. Only the person's own key: the relay does not carry this call."""
    key = assistant._key()
    if not key:
        raise TalkError(NO_KEY)
    try:
        return assistant._anthropic_answer(body(asked, facts_, state))
    except SuggestionError as e:
        line = str(e)
        if line == _REFUSED_BY_ASSISTANT:
            line = REFUSED
        elif line.startswith(_CUT_OFF_BY_ASSISTANT):
            line = TOO_LONG
    except Exception:  # never let a message that may hold the key out
        line = "The assistant could not answer. Try again in a minute."
    raise TalkError("Something went wrong while asking the assistant. Try again." if key in line else line)


# ---- the rules --------------------------------------------------------------------------------

def _bad(why: str) -> TalkError:
    return TalkError(f"The assistant's answer could not be used: {why}.")


def validate_answer(raw, facts_: list[dict], state, asked: str) -> dict:
    """The checked answer, or TalkError with one plain line naming the first problem.

    `{"answered": bool, "sentences": [{"text", "facts": [ids]}], "change": dict or None, "draft_problem": str}`.
    A wrong shape fails whole. `answered` false: the sentences are dropped and no change is drafted.
    `answered` true: 1 to `sentences_max` sentences of 1 to `sentence_max` characters, each citing 1 or more
    known fact ids, at most `cited_max` different facts in all. A change that the Notes assistant's rules
    refuse is not kept: the answer stands with `draft_problem` holding the plain line."""
    want = {"answered", "sentences", "wants_change"} | ({"change"} if state is not None else set())
    if not isinstance(raw, dict) or set(raw) != want:
        raise _bad("it does not have the fields of an answer")
    if not isinstance(raw["answered"], bool) or not isinstance(raw["wants_change"], bool):
        raise _bad("answered and wants_change must be true or false")
    if not isinstance(raw["sentences"], list):
        raise _bad("the sentences are not a list")
    if not raw["answered"]:
        return {"answered": False, "sentences": [], "change": None, "draft_problem": ""}
    if not 1 <= len(raw["sentences"]) <= TALK["sentences_max"]:
        raise _bad(f"an answer has 1 to {TALK['sentences_max']} sentences")
    known = {f["id"] for f in facts_}
    sentences, cited = [], []
    for i, s in enumerate(raw["sentences"], 1):
        if not isinstance(s, dict) or set(s) != {"text", "facts"}:
            raise _bad(f"sentence {i} does not have the fields text and facts")
        text = s["text"]
        if not isinstance(text, str):
            raise _bad(f"sentence {i} is not text")
        if any(unicodedata.category(c) == "Cc" and c != "\n" for c in text):
            raise _bad(f"sentence {i} holds a control character")
        text = _strip(text)
        if not text:
            raise _bad(f"sentence {i} is empty")
        if len(text) > TALK["sentence_max"]:
            raise _bad(f"sentence {i} is longer than {TALK['sentence_max']} characters")
        ids = s["facts"]
        if not isinstance(ids, list) or not ids:
            raise _bad(f"sentence {i} cites no line of the plan")
        for fid in ids:
            if not isinstance(fid, str) or fid not in known:
                raise _bad(f"sentence {i} cites a line that does not exist")
        ids = list(dict.fromkeys(ids))
        cited += [fid for fid in ids if fid not in cited]
        sentences.append({"text": text, "facts": ids})
    if len(cited) > TALK["cited_max"]:
        raise _bad(f"it rests on more than {TALK['cited_max']} lines of the plan")
    change, problem = None, ""
    if raw["wants_change"]:
        if state is None:
            problem = "There is no current version of the product, so no change can be drafted."
        else:
            try:
                kept = assistant.validate(raw["change"], state, asked)
                if kept["fits"]:
                    change = kept
                else:
                    problem = f"The words do not decide a change: {kept['why_not']}"
            except SuggestionError as e:
                problem = f"The drafted change could not be used: {e}."
    return {"answered": True, "sentences": sentences, "change": change, "draft_problem": problem}


# ---- the turn ---------------------------------------------------------------------------------

def to_turn(checked: dict, facts_: list[dict], asked: str, person: str, version: str, at: str) -> dict:
    """The turn as `talkrecords` records it: the cited facts become `rests_on` in the order first cited,
    and each sentence's `rests` are indexes into it. The fact's `read` is not part of a turn."""
    by_id = {f["id"]: f for f in facts_}
    order: list[str] = []
    for s in checked["sentences"]:
        order += [fid for fid in s["facts"] if fid not in order]
    return {"at": at, "by": person, "asked": _strip(asked), "answered": checked["answered"],
            "sentences": [{"text": s["text"], "rests": [order.index(fid) for fid in s["facts"]]}
                          for s in checked["sentences"]],
            "rests_on": [{"kind": by_id[fid]["kind"], "item": by_id[fid]["item"], "line": by_id[fid]["line"]}
                         for fid in order],
            "drafted": checked["change"]["sentence"] if checked["change"] else "",
            "version": version or ""}
