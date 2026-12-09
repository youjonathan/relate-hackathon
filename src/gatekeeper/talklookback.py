"""Looking back through the whole stored chat (the talk box's `look_back` tool).

Each answer starts from the plan's lines and the last `turns_in_facts` turns. When the question points at
something in neither, the model may call the tool `look_back` (at most `lookback_max_calls` times in one
answer); `Lookback.search` runs it on the team's shared turns in the graph (never a turn kept on one laptop,
never a `says` turn) and the lines come back as more numbered facts of kind `TalkTurn`, at most
`lookback_max_turns` for each look-up, each at most `lookback_line_max` characters. `converse` is the request
loop: tools and the structured answer ride in the same Messages request, and the answer's schema is built
again for each request so that it can cite the new lines. What comes back is data, never instructions
(`talk.validate_answer` drops any offer that rests on such a line). Nothing here writes to the graph.
"""

import http.client
import json
import os
import re

from . import assistant, talk
from .assistant import SuggestionError

TOOL_NAME = "look_back"
MAX_CALLS = talk.TALK["lookback_max_calls"]
MAX_TURNS = talk.TALK["lookback_max_turns"]
LINE_MAX = talk.TALK["lookback_line_max"]
WORDS_MAX = 200
HHMM = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")
REFUSED_CALL = f"No more look-ups are allowed in one answer ({MAX_CALLS}). Answer from the facts you have."


def stem(word: str) -> str:
    """A word without its simple ending (send, sends, sending give `send`; reminders gives `reminder`)."""
    w = word.lower()
    for end, least in (("ing", 6), ("ed", 5), ("es", 5), ("s", 4)):
        if w.endswith(end) and len(w) >= least:
            w = w[:-len(end)]
            break
    return w[:-1] if w.endswith("e") and len(w) > 3 else w


def stems(text: str) -> set:
    return {stem(w) for w in re.findall(r"\w+", str(text)) if len(w) > 1}


def _who(by: str) -> str:
    return by[:1].upper() + by[1:]


def tool(parts: dict) -> dict:
    """The tool as the request lists it; `part` is one of the plan's part ids or an empty string."""
    text = {"type": "string"}
    return {"name": TOOL_NAME, "description": talk.TALK["lookback_tool"],
            "input_schema": {"type": "object", "properties": {
                "words": text, "person": text, "part": {"type": "string", "enum": [*sorted(parts), ""]},
                "from": text, "to": text},
                "required": ["words", "person", "part", "from", "to"], "additionalProperties": False}}


class Lookback:
    """The searchable chat: `turns` are the graph's turns (`talkrecords.read_turns`, all of them), `parts`
    `{id: title}` the live parts, `skip` the turn ids the facts already hold."""

    def __init__(self, turns, parts: dict, skip=()):
        skip = set(skip)
        self.parts = dict(parts)
        self.lines = []
        for t in turns:
            if t.get("kind", "asked") == "says" or t["id"] in skip:
                continue
            at, hhmm = t["at"], talk._hhmm(t["at"])
            link = set(t.get("mentions") or [])
            asked_by = t.get("asked_by") or t.get("by") or ""
            if t["asked"].strip():
                self.lines.append({"turn": t["id"], "at": at, "hhmm": hhmm, "text": t["asked"], "who": asked_by,
                                   "head": f"{_who(t['by'] or asked_by)} said at {hhmm}:", "link": link})
            if t.get("answered") and t.get("sentences"):
                words = " ".join(s["text"] for s in t["sentences"])
                self.lines.append({"turn": t["id"], "at": at, "hhmm": hhmm, "text": words, "who": asked_by,
                                   "head": f"All-Nighter answered at {hhmm}:", "link": link})

    def __bool__(self) -> bool:
        return bool(self.lines)

    def _args(self, args) -> dict:
        """The look-up's arguments, checked; ValueError with one plain line when they cannot be used."""
        if not isinstance(args, dict) or set(args) - {"words", "person", "part", "from", "to"}:
            raise ValueError("look_back takes words, person, part, from and to")
        out = {}
        for name in ("words", "person", "part", "from", "to"):
            v = args.get(name, "")
            if not isinstance(v, str):
                raise ValueError(f"{name} must be text")
            out[name] = v.strip()
        if len(out["words"]) > WORDS_MAX:
            raise ValueError(f"words are at most {WORDS_MAX} characters")
        if out["part"] and out["part"] not in self.parts:
            raise ValueError("part is not a part of the plan now")
        for name in ("from", "to"):
            if out[name] and not HHMM.fullmatch(out[name]):
                raise ValueError(f"{name} is a time of day as HH:MM")
        if not (stems(out["words"]) or out["part"]):
            raise ValueError("give words to look for, or a part")
        return out

    def search(self, args) -> list:
        """`[(turn id, line)]`: at most `lookback_max_turns` lines. A line matches when it holds a word of
        `words` (case-blind, simple endings) or, with `part`, when its turn mentions the part; `person` keeps
        the turns that person asked (their answers too), `from` and `to` the time of day (a start after the
        end wraps past midnight). Best first: words matched, then the part link, then newest."""
        a = self._args(args)
        want, part = stems(a["words"]), a["part"]
        person, start, end = a["person"].lower(), a["from"], a["to"]
        found = []
        for ln in self.lines:
            if person and ln["who"].lower() != person:
                continue
            if (start or end) and not self._in_time(ln["hhmm"], start, end):
                continue
            matched = len(want & stems(ln["text"]))
            linked = 1 if part and part in ln["link"] else 0
            if matched or linked:
                found.append((matched, linked, ln))
        found.sort(key=lambda m: (m[2]["at"], m[2]["turn"]), reverse=True)
        found.sort(key=lambda m: (-m[0], -m[1]))
        return [(ln["turn"], self._line(ln)) for _, _, ln in found[:MAX_TURNS]]

    @staticmethod
    def _in_time(hhmm: str, start: str, end: str) -> bool:
        if not hhmm:
            return False
        lo, hi = start or "00:00", end or "23:59"
        return lo <= hhmm <= hi if lo <= hi else hhmm >= lo or hhmm <= hi

    @staticmethod
    def _line(ln: dict) -> str:
        head = talk._fit(ln["head"], LINE_MAX // 2)
        room = LINE_MAX - len(head) - 3
        return f"{head} “{talk._fit(ln['text'], max(room, 1))}”"


# ---- the request loop -------------------------------------------------------------------------

def _message(request: dict) -> dict:
    """One Messages request with the person's key: the whole answer message, or SuggestionError (the Notes
    assistant's own lines for a failure)."""
    if not assistant._key():
        raise SuggestionError(assistant.NOT_CONNECTED)   # never a request with an empty key
    url = os.environ.get("RELATE_ANTHROPIC_URL") or assistant.ANTHROPIC_URL
    headers = {"x-api-key": assistant._key(), "anthropic-version": assistant.CONTRACT["anthropic_version"],
               "content-type": "application/json"}
    try:
        status, raw = assistant._post(url, headers, request)
    except (OSError, ValueError, http.client.HTTPException):
        raise SuggestionError("Anthropic could not be reached or did not answer in time. "
                              "Try again in a minute.") from None
    if status in (401, 403):
        raise SuggestionError("Anthropic did not accept the key this page server has.")
    if status in (429, 529):
        raise SuggestionError("Anthropic is busy or the key has used its limit. Try again in a minute.")
    if status != 200:
        raise SuggestionError(f"Anthropic could not answer (code {status}). Try again in a minute.")
    try:
        message = json.loads(raw.decode("utf-8"))
        message.get("stop_reason"), list(message.get("content", []))
    except (ValueError, AttributeError, TypeError):
        raise SuggestionError("Anthropic's answer could not be read.") from None
    return message


def _final(message: dict) -> dict:
    """The structured answer in a message that is not a tool call."""
    reason = message.get("stop_reason")
    if reason == "refusal":
        raise SuggestionError("The assistant declined to write a suggestion for this text.")
    if reason == "max_tokens":
        raise SuggestionError("The assistant ran out of room before it finished. Try a shorter text.")
    blocks = [b for b in message.get("content", []) if isinstance(b, dict) and b.get("type") == "text"]
    try:
        return json.loads(blocks[0]["text"])
    except (IndexError, KeyError, ValueError, TypeError):
        raise SuggestionError("The assistant's answer could not be read.") from None


def converse(asked: str, facts_: list, state, first, offers, lookback: Lookback):
    """`(raw answer, facts with the looked-back lines added, {ids of the looked-back lines})`.

    The first request is `talk.body` with the tool added; while the model calls `look_back`, the call is run
    (a call past `lookback_max_calls` or with arguments that cannot be used is answered with an error result
    and no search) and the next request carries the result and a schema that can cite the new lines. At most
    `lookback_max_calls` + 2 requests are made; a model that still asks for tools then is a failure."""
    req = talk.body(asked, facts_, state, first, offers)
    req["tools"] = [tool(lookback.parts)]
    all_facts, looked, calls = list(facts_), set(), 0
    for _ in range(MAX_CALLS + 2):
        message = _message(req)
        uses = [b for b in message.get("content", []) if isinstance(b, dict) and b.get("type") == "tool_use"]
        if message.get("stop_reason") != "tool_use" or not uses:
            return _final(message), all_facts, looked
        results = []
        for use in uses:
            calls += 1
            if calls > MAX_CALLS or use.get("name") != TOOL_NAME:
                results.append({"type": "tool_result", "tool_use_id": use.get("id"), "is_error": True,
                                "content": REFUSED_CALL if calls > MAX_CALLS else "There is no such tool."})
                continue
            try:
                hits = lookback.search(use.get("input"))
            except ValueError as e:
                results.append({"type": "tool_result", "tool_use_id": use.get("id"), "is_error": True,
                                "content": str(e)})
                continue
            lines = []
            for turn_id, line in hits:
                fid = f"f{len(all_facts) + 1}"
                all_facts.append({"id": fid, "kind": "TalkTurn", "item": turn_id, "line": line,
                                  "read": "GET /api/talk"})
                looked.add(fid)
                lines.append(f"{fid}: {talk._tagless(line)}")
            results.append({"type": "tool_result", "tool_use_id": use.get("id"),
                            "content": "\n".join(lines) or "No earlier turn matches."})
        req["messages"] = [*req["messages"], {"role": "assistant", "content": message["content"]},
                           {"role": "user", "content": results}]
        req["output_config"]["format"]["schema"] = talk.schema_for(all_facts, state, first, offers)
        if calls >= MAX_CALLS:
            req["tool_choice"] = {"type": "none"}
    raise SuggestionError("The assistant kept asking to look back.")
