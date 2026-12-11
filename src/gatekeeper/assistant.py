"""The Notes assistant's server side: it turns what a team said into ONE suggested change.

The page server asks Claude (directly with the key in its environment, else through a relay) to
read the pasted words with the current signed product and suggest a change. The suggestion only
fills the change form in Talk: a person checks it and signs it with their passkey. Nothing here signs,
writes to the store or talks to the gatekeeper.

The model, the limits, the system prompt and the user-message template live in
`assistant_contract.json` (the relay keeps a byte-identical copy). The model is named only there.
`validate` holds the rules every suggestion must pass; it raises `SuggestionError` with one plain
line. No message made here contains the key or a request header.
"""

import http.client
import json
import os
import re
import secrets
import threading
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from . import eventtext, sorting, tls

RELAY_URL = ""  # the relay's address, empty until it is deployed; RELATE_RELAY_URL overrides it
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"  # RELATE_ANTHROPIC_URL overrides it (tests only)
TIMEOUT = 180  # seconds to wait for the model or the relay

CONTRACT_PATH = Path(__file__).resolve().parent / "assistant_contract.json"
CONTRACT = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
LIMITS = CONTRACT["limits"]
CAPS = CONTRACT["suggestion_limits"]
STATE_CAPS = CONTRACT["state_limits"]
WHITESPACE = frozenset(CONTRACT["whitespace"])  # one definition of whitespace, the relay reads the same


def _strip(text: str) -> str:
    """Strip the contract's whitespace (not Python's own, which differs from JavaScript's)."""
    start, end = 0, len(text)
    while start < end and text[start] in WHITESPACE:
        start += 1
    while end > start and text[end - 1] in WHITESPACE:
        end -= 1
    return text[start:end]


def _squash(text: str) -> str:
    """Runs of the contract's whitespace become one space; the ends are dropped."""
    return " ".join(w for w in re.split("[" + re.escape("".join(sorted(WHITESPACE))) + "]+", text) if w)


def _lower_ascii(text: str) -> str:
    """Lower-case A to Z only, so Python and JavaScript agree on every id."""
    return re.sub("[A-Z]", lambda m: m.group().lower(), text)


NOT_CONNECTED = ("The assistant needs Claude Code on this laptop. Open Terminal, run claude once and "
                 "sign in.")
BROKEN_STATE = "This product holds a broken character, so the assistant cannot read it."


class SuggestionError(Exception):
    """One plain line for the person; never holds a key or a header."""


# ---- where a suggestion comes from ------------------------------------------------------------

_HELD_KEY = ""   # the key a page server took out of its environment (`hold_key`)


def _key() -> str:
    return os.environ.get("ANTHROPIC_API_KEY", "").strip() or _HELD_KEY


def hold_key() -> None:
    """Take `ANTHROPIC_API_KEY` out of this process's environment and keep it here, so that no child this process
    starts (git, gh, ps, the crew's runner, a test run, Claude Code) can inherit it. `_key()` still answers."""
    global _HELD_KEY
    held = os.environ.pop("ANTHROPIC_API_KEY", "").strip()
    _HELD_KEY = held or _HELD_KEY


def relay_url() -> str:
    return (os.environ.get("RELATE_RELAY_URL") or RELAY_URL).strip()


def source() -> str:
    """"key" when the environment holds a key, else "claude" when the page server was started with --claude-code
    and Claude Code here is signed in, else "relay" when there is a relay address, else "none"."""
    from . import claudecode
    if _key():
        return "key"
    if claudecode.enabled() and claudecode.signed_in():
        return "claude"
    return "relay" if relay_url() else "none"


def connected() -> bool:
    """True when the model can be asked for Talk, its news suggestion and the event fill-in (not the relay)."""
    return source() in ("key", "claude")


def info() -> dict:
    """The answer of GET /api/assistant. With source "none" it also carries `step`: "install" when Claude Code is not on
    this laptop, "signin" when it is there but not signed in (the same split `claudecheck.not_connected_words` makes). With step "install" it also carries `install_line`, the
    line to paste in Terminal (`claudecheck.INSTALL_LINE`), so the app never spells it itself."""
    src = source()
    host = urlsplit(relay_url()).hostname if src == "relay" else None
    out = {"source": src, "model": CONTRACT["model"], "relay_host": host}
    if src == "none":
        from . import claudecheck, claudecode
        cmd = claudecode.command()
        out["step"] = "install" if cmd is None or claudecheck._found(cmd) is None else "signin"
        if out["step"] == "install":
            out["install_line"] = claudecheck.INSTALL_LINE
    return out


# ---- the product as the assistant sees it -----------------------------------------------------

def build_state(data, version_id: str) -> dict:
    """The product state of a current, signed version (`data` is a `PageData`).

    {"version", "idea", "product", "parts": [{"id", "name", "description", "under"}]}. The parts
    are every part live under the version; a main part has `under` None. A description and the
    product statement come from the version itself, else from the newest version it replaced."""
    def read():
        versions = {v["id"]: v for v in data._versions()}
        v = versions.get(version_id)
        if v is None or not v["current"]:
            raise SuggestionError("That is not a current version of the product, so there is "
                                  "nothing to suggest a change to.")
        chain, seen, queue = [], set(), [version_id]
        while queue:
            vid = queue.pop(0)
            if vid in seen or vid not in versions:
                continue
            seen.add(vid)
            chain.append(versions[vid])
            queue += sorted(versions[vid]["replaces"])
        product = next((c["product"] for c in chain if c["product"]), "")
        notes: dict[str, str] = {}
        for c in chain:
            for n in c["part_notes"]:
                notes.setdefault(n["part"], n["text"])
        live = sorting.live_under(data.conn, version_id)[0]
        parts = [{"id": cid, "name": f["title"], "description": notes.get(cid, ""),
                  "under": None if f["parent"] == version_id else f["parent"]}
                 for cid, f in live.items()]
        parts.sort(key=lambda p: (p["under"] is not None, p["id"]))
        return {"version": version_id, "idea": v["idea"] or "", "product": product, "parts": parts}
    return data._read(read)


def check_state(state: dict) -> None:
    """Refuse a product the assistant cannot take, with one plain line."""
    if not any(p["under"] is None for p in state["parts"]):
        raise SuggestionError("This product has no parts yet, so there is nothing to suggest "
                              "a change to.")
    if any(_broken(v) for _, v, _ in _state_fields(state)):
        raise SuggestionError(BROKEN_STATE)
    over = _state_field_over(state)
    if over:
        raise SuggestionError(f"{over} is too long for the assistant to read.")
    if len(state["parts"]) > LIMITS["parts_max"]:
        raise SuggestionError(f"This product has more than {LIMITS['parts_max']} parts, which is "
                              "too many for the assistant.")
    if len(state_text(state)) > LIMITS["product_max_chars"]:
        raise SuggestionError("This product is too long for the assistant to read.")


def _broken(text: str) -> bool:
    """True when the text holds a lone surrogate (half of an emoji), which cannot be sent."""
    return any("\ud800" <= c <= "\udfff" for c in text)


def _state_fields(state: dict) -> list:
    """(label, value, cap name) for every text in the state."""
    checks = [("The version id", state["version"], "id"), ("The idea", state["idea"], "idea"),
              ("The product", state["product"], "product")]
    for p in state["parts"]:
        checks += [("A part's id", p["id"], "id"), ("A part's name", p["name"], "name"),
                   ("A part's description", p["description"], "description")]
    return checks


def _state_field_over(state: dict) -> str:
    """The first state field longer than its cap in the contract, named in words, else ''."""
    for label, value, cap in _state_fields(state):
        if len(value) > STATE_CAPS[cap]:
            return label
    return ""


def state_text(state: dict) -> str:
    return json.dumps(state, indent=2, ensure_ascii=False)


# ---- the request ------------------------------------------------------------------------------

def schema_for(state: dict) -> dict:
    """The answer's JSON schema, built for this product: a part can only be one of its main part ids.
    Only what the API takes: no length limits, no oneOf, additionalProperties false on every object."""
    mains = [p["id"] for p in state["parts"] if p["under"] is None]
    text = {"type": "string"}

    def obj(props: dict) -> dict:
        return {"type": "object", "properties": props, "required": list(props),
                "additionalProperties": False}
    return obj({
        "fits": {"type": "boolean"},
        "why_not": text, "sentence": text, "reason": text, "product": text,
        "parts": {"type": "array", "items": obj({
            "part": {"type": "string", "enum": mains}, "keep": {"type": "boolean"},
            "drop_reason": text, "quote": text})},
        "new_parts": {"type": "array", "items": obj({
            "title": text, "description": text, "quote": text})}})


def user_message(state: dict, pasted: str) -> str:
    """The user message from the contract's template; one pass, so pasted words that look like a
    placeholder are left alone."""
    values = {"state": state_text(state), "pasted": pasted}
    return re.sub(r"\{\{(state|pasted)\}\}", lambda m: values[m.group(1)], CONTRACT["user_template"])


def anthropic_body(state: dict, pasted: str) -> dict:
    return {"model": CONTRACT["model"], "max_tokens": CONTRACT["max_tokens"],
            "system": CONTRACT["system"],
            "messages": [{"role": "user", "content": user_message(state, pasted)}],
            "output_config": {"format": {"type": "json_schema", "schema": schema_for(state)}}}


def _post(url: str, headers: dict, body: dict) -> tuple[int, bytes]:
    """(status, body bytes) of one POST; an HTTP error status is an answer, not an exception."""
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")  # UTF-8, not six bytes a character
    if len(data) > LIMITS["max_body_bytes"]:
        raise SuggestionError("This text and product are too long to send in one request.")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=tls.context()) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        try:
            return e.code, e.read()
        finally:
            e.close()


def _plain_line(text, limit: int = 300) -> str:
    text = " ".join(str(text).split())
    text = "".join(c for c in text if unicodedata.category(c) != "Cc")
    return text[:limit].rstrip()


def ask_anthropic(state: dict, pasted: str) -> dict:
    """The model's suggestion, not yet validated. Raises SuggestionError."""
    return _anthropic_answer(anthropic_body(state, pasted))


def _anthropic_answer(request: dict) -> dict:
    """The answer's JSON for one request body, not yet validated: from the person's own Claude Code when the
    source is "claude", else POSTed to Anthropic with the person's key."""
    from . import claudecode
    if source() == "claude" or (not _key() and claudecode.enabled()):
        return claudecode.ask(request)   # also when the sign-in check flipped after the choice: never an empty key
    if not _key():
        raise SuggestionError(NOT_CONNECTED)
    url = os.environ.get("RELATE_ANTHROPIC_URL") or ANTHROPIC_URL
    headers = {"x-api-key": _key(), "anthropic-version": CONTRACT["anthropic_version"],
               "content-type": "application/json"}
    try:
        status, raw = _post(url, headers, request)
    except (OSError, ValueError, http.client.HTTPException):
        raise SuggestionError("Anthropic could not be reached or did not answer in time. "
                              "Try again in a minute.") from None
    if status == 401 or status == 403:
        raise SuggestionError("Anthropic did not accept the key this page server has.")
    if status == 429 or status == 529:
        raise SuggestionError("Anthropic is busy or the key has used its limit. Try again in a minute.")
    if status != 200:
        raise SuggestionError(f"Anthropic could not answer (code {status}). Try again in a minute.")
    try:
        answer = json.loads(raw.decode("utf-8"))
        reason = answer.get("stop_reason")
        blocks = [b for b in answer.get("content", []) if isinstance(b, dict) and b.get("type") == "text"]
    except (ValueError, AttributeError, TypeError):
        raise SuggestionError("Anthropic's answer could not be read.") from None
    if reason == "refusal":
        raise SuggestionError("The assistant declined to write a suggestion for this text.")
    if reason == "max_tokens":
        raise SuggestionError("The assistant ran out of room before it finished. Try a shorter text.")
    try:
        suggestion = json.loads(blocks[0]["text"])
    except (IndexError, KeyError, ValueError, TypeError):
        raise SuggestionError("The assistant's answer could not be read.") from None
    return suggestion


def ask_relay(state: dict, pasted: str) -> dict:
    """The relay's suggestion, not yet validated. Raises SuggestionError."""
    url = relay_url().rstrip("/")
    if not url.endswith("/suggest"):
        url += "/suggest"
    try:
        status, raw = _post(url, {"content-type": "application/json"},
                            {"pasted": pasted, "state": state})
    except (OSError, ValueError, http.client.HTTPException):
        raise SuggestionError("The relay could not be reached or did not answer in time. "
                              "Try again in a minute.") from None
    try:
        answer = json.loads(raw.decode("utf-8"))
        if not isinstance(answer, dict):
            raise ValueError
    except ValueError:
        answer = None
    if status == 200 and answer is not None and answer.get("ok") is True:
        return answer.get("suggestion")
    reason = answer.get("reason") if answer is not None else None
    if isinstance(reason, str) and reason.strip():
        raise SuggestionError(_plain_line(reason))
    raise SuggestionError(f"The relay could not answer (code {status}). Try again in a minute.")


def suggest(state: dict, pasted: str) -> dict:
    """One validated suggestion for the pasted words, from the key, Claude Code or the relay. Raises SuggestionError."""
    src = source()
    if src == "none":
        raise SuggestionError(NOT_CONNECTED)
    raw = ask_relay(state, pasted) if src == "relay" else ask_anthropic(state, pasted)
    try:
        return validate(raw, state, pasted)
    except SuggestionError as e:
        raise SuggestionError(f"The assistant's answer could not be used: {e}") from None


# ---- the rules --------------------------------------------------------------------------------

def _has_control(value: str) -> bool:
    return any(unicodedata.category(c) == "Cc" and c != "\n" for c in value)


def _text(s: dict, name: str, cap: int, *, required: bool, where: str = "") -> str:
    value = s.get(name)
    label = f"{where}{name}".replace("_", " ")
    if not isinstance(value, str):
        raise SuggestionError(f"the {label} is missing or is not text")
    if _has_control(value):
        raise SuggestionError(f"the {label} holds a control character")
    value = _strip(value)
    if required and not value:
        raise SuggestionError(f"the {label} is empty")
    if len(value) > cap:
        raise SuggestionError(f"the {label} is longer than {cap} characters")
    return value


def _keys(obj, want: set, label: str) -> dict:
    if not isinstance(obj, dict):
        raise SuggestionError(f"{label} is not an object")
    if set(obj) != want:
        extra = sorted(set(obj) - want)
        missing = sorted(want - set(obj))
        raise SuggestionError(f"{label} has the wrong fields"
                              + (f" (extra: {', '.join(extra)})" if extra else "")
                              + (f" (missing: {', '.join(missing)})" if missing else ""))
    return obj


def validate(suggestion, state: dict, pasted: str) -> dict:
    """The cleaned suggestion, or SuggestionError with one plain line naming the first problem.

    A quote not found in the pasted words, or holding a control character, becomes ''. Nothing partial is returned."""
    if not isinstance(suggestion, dict):
        raise SuggestionError("the suggestion is not an object")
    if not isinstance(suggestion.get("fits"), bool):
        raise SuggestionError("fits is missing or is not true or false")
    if not suggestion["fits"]:  # the rest is ignored
        why = _text(suggestion, "why_not", CAPS["why_not"], required=True)
        return {"fits": False, "why_not": why, "sentence": "", "reason": "", "product": "",
                "parts": [], "new_parts": []}
    s = _keys(suggestion, {"fits", "why_not", "sentence", "reason", "product", "parts", "new_parts"},
              "the suggestion")
    why = _text(s, "why_not", CAPS["why_not"], required=False)
    sentence = _text(s, "sentence", CAPS["sentence"], required=True)
    reason = _text(s, "reason", CAPS["reason"], required=True)
    product = _text(s, "product", CAPS["product"], required=True)
    squashed = _squash(pasted)

    def quote_of(item: dict, where: str) -> str:
        q = item.get("quote")
        if not isinstance(q, str):
            raise SuggestionError(f"the {where}quote is missing or is not text")
        if _has_control(q):  # a quote never makes a suggestion fail: not found, so ''
            return ""
        q = _strip(q)  # too long: not found, so ''
        return q if q and _squash(q) in squashed else ""

    mains = {p["id"]: p for p in state["parts"] if p["under"] is None}
    by_lower: dict[str, list] = {}
    for mid in mains:
        by_lower.setdefault(_lower_ascii(mid), []).append(mid)
    if not isinstance(s["parts"], list):
        raise SuggestionError("parts is not a list")
    parts, seen = [], set()
    for i, raw in enumerate(s["parts"], 1):
        where = f"part {i}'s "
        item = _keys(raw, {"part", "keep", "drop_reason", "quote"}, f"part {i}")
        pid = item["part"]
        if isinstance(pid, str) and pid not in mains and len(by_lower.get(_lower_ascii(pid), [])) == 1:
            pid = by_lower[_lower_ascii(pid)][0]  # the same id in other capitals, when unambiguous
        if not isinstance(pid, str) or pid not in mains:
            raise SuggestionError(f"part {i} is not one of the product's main parts")
        if pid in seen:
            raise SuggestionError(f"the part {mains[pid]['name']!r} is listed more than once")
        seen.add(pid)
        if not isinstance(item["keep"], bool):
            raise SuggestionError(f"{where}keep is not true or false")
        drop = _text(item, "drop_reason", CAPS["drop_reason"], required=not item["keep"], where=where)
        if item["keep"] and drop:
            raise SuggestionError(f"the part {mains[pid]['name']!r} stays but has a reason for going")
        parts.append({"part": pid, "keep": item["keep"], "drop_reason": drop,
                      "quote": quote_of(item, where)})
    left = [m["name"] for pid, m in mains.items() if pid not in seen]
    if left:
        raise SuggestionError(f"the part {left[0]!r} is not listed; every main part must be")
    if not isinstance(s["new_parts"], list):
        raise SuggestionError("new_parts is not a list")
    if len(s["new_parts"]) > CAPS["new_parts_max"]:
        raise SuggestionError(f"more than {CAPS['new_parts_max']} new parts")
    taken = {_strip(p["name"]).lower() for p in state["parts"]}
    new = []
    for i, raw in enumerate(s["new_parts"], 1):
        where = f"new part {i}'s "
        item = _keys(raw, {"title", "description", "quote"}, f"new part {i}")
        title = _text(item, "title", CAPS["title"], required=True, where=where)
        if title.lower() in taken:
            raise SuggestionError(f"the new part {title!r} has the name of a part that exists "
                                  "or is added twice")
        taken.add(title.lower())
        new.append({"title": title,
                    "description": _text(item, "description", CAPS["description"], required=False, where=where),
                    "quote": quote_of(item, where)})
    if all(p["keep"] for p in parts) and not new and product == _strip(state["product"]):
        raise SuggestionError("it changes nothing: no part goes, none is added and the product "
                              "statement is the same")
    return {"fits": True, "why_not": why, "sentence": sentence, "reason": reason, "product": product,
            "parts": parts, "new_parts": new}


# ---- the event suggestion ---------------------------------------------------------------------
# One pasted hackathon page in; the event's name, the deadline's words, the scoring lines and the
# required items out, each only if it is a span of the paste (eventtext.found). Own key only: the relay
# does not carry this call. Nothing here is signed; a person checks every line before it is kept.

EVENT = CONTRACT["event"]
EVENT_AT_ONCE = 3  # event suggestions being written at the same time in this process
NEEDS_KEY = ("The event suggestion needs Claude Code on this laptop. Open Terminal, run claude once and "
             "sign in.")
_event_lock = threading.Lock()
_event_writing: set[str] = set()


class EventBusy(SuggestionError):
    """Three event suggestions are already being written (the page server answers 429)."""


def event_body(pasted: str) -> dict:
    """The request to Anthropic for one page: the contract's prompt and shape, the model the contract names."""
    message = re.sub(r"\{\{pasted\}\}", lambda m: pasted, EVENT["user_template"])
    return {"model": CONTRACT["model"], "max_tokens": CONTRACT["max_tokens"], "system": EVENT["system"],
            "messages": [{"role": "user", "content": message}],
            "output_config": {"format": {"type": "json_schema", "schema": EVENT["answer_shape"]}}}


def _words(value, cap: int):
    """(clean words, None) for text of one line within the cap, else (None, the reason)."""
    if not isinstance(value, str):
        return None, "it is not text"
    value = eventtext.normal(value)
    if not value:
        return None, "it is empty"
    if len(value) > cap:
        return None, f"it is longer than {cap} characters"
    return value, None


def validate_event(raw, pasted: str) -> dict:
    """What the model offered, cut down to what the paste itself says.

    {"name", "deadline": {"words", "utc"} or None, "scoring": [{"sentence", "name", "points"}],
    "items": [{"words"}], "left_out": [{"what", "words", "reason"}]}. A string that is not a span of the paste is
    left out and named, never repaired. A wrong shape raises SuggestionError."""
    if not isinstance(raw, dict) or set(raw) != set(EVENT["answer_shape"]["properties"]):
        raise SuggestionError("the answer does not have the event's fields")
    if not isinstance(raw["scoring"], list) or not isinstance(raw["items"], list):
        raise SuggestionError("scoring and items must be lists")
    if not isinstance(raw["name"], str) or not isinstance(raw["deadline_words"], str):
        raise SuggestionError("the name and the deadline's words must be text")
    left: list[dict] = []

    def out(what: str, words, reason: str) -> None:
        left.append({"what": what, "words": words if isinstance(words, str) else "", "reason": reason})

    name = ""
    if raw["name"].strip():
        w, why = _words(raw["name"], eventtext.NAME_MAX)
        if why is None and not eventtext.name_ok(raw["name"].strip()):
            why = "a name is one line with no | in it"
        if why is None and not eventtext.found(pasted, w):
            why = "it is not in the pasted page"
        name = w if why is None else ""
        if why:
            out("the event's name", raw["name"], why)
    deadline = None
    if raw["deadline_words"].strip():
        w, why = _words(raw["deadline_words"], eventtext.WORDS_MAX)
        if why is None and not eventtext.found(pasted, w):
            why = "it is not in the pasted page"
        if why is None:
            deadline = {"words": w, "utc": eventtext.deadline_utc(w)}
        else:
            out("the deadline", raw["deadline_words"], why)

    scoring, seen = [], set()
    for i, item in enumerate(raw["scoring"], 1):
        label = f"scoring line {i}"
        if not isinstance(item, dict) or set(item) != {"sentence", "name", "points"}:
            raise SuggestionError(f"{label} does not have the fields sentence, name and points")
        if len(scoring) >= eventtext.LINES_MAX:
            out(label, item["sentence"], f"more than {eventtext.LINES_MAX} scoring lines")
            continue
        sentence, why = _words(item["sentence"], eventtext.WORDS_MAX)
        if why is None and not eventtext.found(pasted, sentence):
            why = "the sentence is not in the pasted page"
        if why is None and sentence in seen:
            why = "the sentence is listed twice"
        points = item["points"]
        if why is None and not (isinstance(points, str) and re.fullmatch(r"0|[1-9][0-9]{0,5}", points)):
            why = "the points are not digits"
        if why is None and int(points) not in eventtext.points_in(sentence):
            why = "the points are not a number in its sentence"
        title = ""
        if why is None:
            title, why = _words(item["name"], eventtext.NAME_MAX)
            if why is None and not eventtext.name_ok(item["name"].strip()):
                why = "a name is one line with no | in it"
            if why is None and not eventtext.found(sentence, title):
                why = "the name is not inside its sentence"
            if why in ("it is not text", "it is empty") or (why or "").startswith("it is longer"):
                why = "the name: " + why
        if why:
            out(label, item["sentence"], why)
            continue
        seen.add(sentence)
        scoring.append({"sentence": sentence, "name": title, "points": points})

    items, seen_items = [], set()
    for i, item in enumerate(raw["items"], 1):
        label = f"required item {i}"
        if not isinstance(item, dict) or set(item) != {"words"}:
            raise SuggestionError(f"{label} does not have the field words")
        if len(items) >= eventtext.ITEMS_MAX:
            out(label, item["words"], f"more than {eventtext.ITEMS_MAX} required items")
            continue
        w, why = _words(eventtext.clean_item(item["words"]) if isinstance(item["words"], str) else item["words"],
                        eventtext.WORDS_MAX)
        if why is None and not eventtext.found(pasted, w):
            why = "it is not in the pasted page"
        if why is None and w in seen_items:
            why = "it is listed twice"
        if why:
            out(label, item["words"], why)
            continue
        seen_items.add(w)
        items.append({"words": w})
    return {"name": name, "deadline": deadline, "scoring": scoring, "items": items, "left_out": left}


def _save_event(folder: Path, record: dict) -> None:
    folder.mkdir(exist_ok=True)
    tmp = folder / f".{record['id']}.{secrets.token_hex(4)}.tmp"
    try:
        tmp.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, folder / f"{record['id']}.json")
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def event_running(sid: str) -> bool:
    """True while an event suggestion's call is running in this process."""
    with _event_lock:
        return sid in _event_writing


def begin_event(copy_dir, pasted: str, person: str = "") -> dict:
    """The checks and the first save of an event suggestion: returns the record, `status` "writing", and
    counts it among those being written until `finish_event` ends. Raises SuggestionError (one plain line)
    for no connection (no own key, no signed-in Claude Code), a paste that is empty, broken or over 60,000 characters, or EventBusy when three are
    already being written. Nothing is asked of the model here."""
    src = source()
    if src not in ("key", "claude"):
        raise SuggestionError(NEEDS_KEY)
    if not isinstance(pasted, str) or _broken(pasted):
        raise SuggestionError("The pasted text holds a broken character.")
    pasted = pasted.strip()
    if not pasted:
        raise SuggestionError("There is nothing pasted to read.")
    if len(pasted) > eventtext.PASTE_MAX:
        raise SuggestionError(f"The pasted page is longer than {eventtext.PASTE_MAX:,} characters.")
    folder = Path(copy_dir) / "suggestions"
    with _event_lock:
        if len(_event_writing) >= EVENT_AT_ONCE:
            raise EventBusy("Event suggestions are already being written; wait for one to finish and try again.")
        now = datetime.now(timezone.utc)
        sid = f"suggestion-{now:%Y%m%d%H%M%S}-{secrets.token_hex(4)}"
        record = {"id": sid, "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "person": person,
                  "kind": "event", "source": src, "pasted": pasted,
                  "pasted_sha256": eventtext.sha256_text(pasted), "status": "writing"}
        try:
            _save_event(folder, record)
        except OSError:
            raise SuggestionError("The suggestion could not be written to the suggestions folder.") from None
        _event_writing.add(sid)
    return record


def finish_event(copy_dir, record: dict) -> dict:
    """The model's call for a record `begin_event` made: asks, validates, saves the end state (`ready` with
    `suggestion`, or `failed` with `reason`) and returns it. Always ends the record's "being written"."""
    folder = Path(copy_dir) / "suggestions"
    sid, pasted = record["id"], record["pasted"]
    try:
        try:
            raw = _anthropic_answer(event_body(pasted))
            try:
                kept = validate_event(raw, pasted)
            except SuggestionError as e:
                raise SuggestionError(f"The assistant's answer could not be used: {e}.") from None
            done = {**record, "status": "ready", "suggestion": kept}
        except SuggestionError as e:
            done = {**record, "status": "failed", "reason": str(e)}
        except Exception as e:  # never leave it "writing"; the message may not be safe
            print(f"event suggestion {sid} failed: {type(e).__name__}", flush=True)
            done = {**record, "status": "failed",
                    "reason": "Something went wrong while writing the suggestion. Try again."}
        if _key() and _key() in json.dumps(done):
            done = {**record, "status": "failed",
                    "reason": "Something went wrong while writing the suggestion. Try again."}
        try:
            _save_event(folder, done)
        except OSError:
            raise SuggestionError("The suggestion could not be saved.") from None
        return done
    finally:
        with _event_lock:
            _event_writing.discard(sid)


def suggest_event(copy_dir, pasted: str, person: str = "") -> dict:
    """Read ONE pasted page and save what it says, in `copy_dir/suggestions/`; returns the saved record.

    Needs no idea, version or part. Runs through Claude Code or the person's own key, on the caller's thread (the page
    server uses `begin_event` and `finish_event` instead, the second on a thread of its own). Refused
    before anything is saved as `begin_event` says. Otherwise the record's `status` is `ready`
    (`suggestion` holds what validate_event kept) or `failed` (`reason`)."""
    return finish_event(copy_dir, begin_event(copy_dir, pasted, person))
