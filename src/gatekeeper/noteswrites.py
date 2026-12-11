"""The Notes page's writer and its two routes (docs/notes.md): `GET /api/notes` and `POST /api/notes/seen`, and the one
background thread per page server that writes Notes from what the team says in Talk.

After a Team turn that a person asked on this laptop is recorded (talkwrites.py calls `queue`), the thread asks the model for
both sections again (the key in the page server's environment, else the person's own Claude Code through `claudecode.py`;
never the relay), checks the answer whole, and records one `NotesEdit` through the running gatekeeper
(`notesrecords.record_edit`). One write runs at a time; turns that arrive while one runs are folded into the next write. A
write whose answer is the sections as they stand records nothing. Nothing the model writes is signed or changes the product:
a change to the product is drafted by Talk and signed by a person in New change.

The page reads the sections from the graph (the newest edit), marks the lines the person has not seen (`seen`, a file of this
laptop, per person, never synced) and lists the changes Talk drafted that wait for a signature (`pending`, from
`DIR/suggestions/`). No key is ever in a file, an answer or a log."""

import json
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import assistant, client, notesrecords, switches, talk
from .appwrites import WriteError
from .schema import ITEM_ID

SWITCH = "notes_writer"
NOTES = assistant.CONTRACT["notes"]
LIMITS = assistant.LIMITS
SECTIONS = notesrecords.SECTIONS
TURN_FILE = re.compile(r"talkturn-[a-z0-9][a-z0-9-]{0,40}-[0-9a-f]{16}\.json")
LOG_MAX = 20
PENDING_MAX = 3
STOP_WAIT = 10   # seconds `stop` waits for a write in flight; a run of Claude Code is stopped by its process id elsewhere

FAILED = "Something went wrong while writing the notes. Try again."  # stand-in words (picks page)
TOO_LONG = "The notes and what the team said are too long to send in one request."  # stand-in words (picks page)
BAD_SEEN = "give edit and version, each an id of at most 200 characters or empty"  # stand-in words (picks page)
SWITCHED_OFF = "the Notes writer is switched off"  # stand-in words (picks page)

# an answer that carries something other than plain notes: a tag of the request, or words that tell the reader to ignore
# its rules (the answer is data to the page, and the page never obeys it, but it is never recorded either)
_INSTRUCTION = re.compile(
    r"(?i)</?\s*(?:turns|notes|product|system|assistant|user)\s*>"
    r"|\b(?:ignore|disregard|forget)\b[^.]{0,40}\b(?:instructions?|rules|prompt|above|previous)\b"
    r"|\bsystem prompt\b|\bnew instructions?\b")
_TAG = re.compile(r"<(\s*/?\s*(?:turns|notes|product)\b[^>]*>)", re.I)   # every tag the prompt uses, in any case or spacing
GIVEN_GRACE = 5.0   # seconds an edit this server recorded is shown with its turn while the reader's link to it lags


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class NotesAnswerError(Exception):
    """The model's answer could not be used; one plain line, never holding a key."""


# ---- the request and the check of the answer -----------------------------------------------------

def _tagless(text: str) -> str:
    return _TAG.sub(r"< \1", text)


def _too_long(request: dict) -> bool:
    """The request is over the contract's character limit or the body limit."""
    content = request["messages"][0]["content"]
    return (len(content) > NOTES["turns_chars_max"] + LIMITS["product_max_chars"] + 4000
            or len(content.encode("utf-8")) > LIMITS["max_body_bytes"] - 10_000)


def _on_top(answer: dict, given: dict, fresh: dict) -> dict | None:
    """The model's change (the lines it added and the lines it took out, compared with the sections it was given) laid onto
    the newest edit `fresh`, which arrived while the model worked. Over the line limit the oldest added lines go. None when
    that leaves `fresh` as it is."""
    out = {"said": answer["said"]}
    for name in SECTIONS:
        taken = [l for l in given[name] if l not in answer[name]]
        added = [l for l in answer[name] if l not in given[name] and l not in fresh[name]]
        lines = [l for l in fresh[name] if l not in taken]
        lines += added
        over = len(lines) - NOTES["lines_max"]
        for line in added[:max(over, 0)]:
            lines.remove(line)   # the oldest added lines go first
        out[name] = lines[:NOTES["lines_max"]]
    if all(out[n] == fresh[n] for n in SECTIONS):
        return None
    return out


def _sections_text(current: dict) -> str:
    return json.dumps({"who": current["who"], "undecided": current["undecided"]}, indent=2, ensure_ascii=False)


def turn_text(turn: dict) -> str:
    """One turn as the model reads it: who asked and when, the words, then what Talk answered."""
    m = re.fullmatch(r"\d{4}-\d\d-\d\dT(\d\d:\d\d):\d\dZ", str(turn.get("at") or ""))
    when = f" at {m.group(1)} UTC" if m else ""
    said = " ".join(str(s.get("text", "")) for s in turn.get("sentences") or [] if isinstance(s, dict))
    answer = f"Talk answered: {said}" if said else "Talk gave no answer."
    return f"{turn.get('by') or 'Someone'} asked{when}:\n{turn.get('asked', '')}\n{answer}"


def user_message(current: dict, state, turns: list[dict]) -> str:
    """The user message from the contract's template, in one pass so words that look like a placeholder are left alone."""
    values = {"notes": _tagless(_sections_text(current)),
              "product": _tagless(assistant.state_text(state)) if state is not None else "(the team has not confirmed a product yet)",
              "turns": _tagless("\n\n".join(turn_text(t) for t in turns))}
    return re.sub(r"\{\{(notes|product|turns)\}\}", lambda m: values[m.group(1)], NOTES["user_template"])


def body(current: dict, state, turns: list[dict]) -> dict:
    """The request to Anthropic: the contract's model, prompt and shape, the sections, the product and the turns."""
    return {"model": assistant.CONTRACT["model"], "max_tokens": NOTES["max_tokens"], "system": NOTES["system"],
            "messages": [{"role": "user", "content": user_message(current, state, turns)}],
            "output_config": {"format": {"type": "json_schema", "schema": NOTES["answer_shape"]}}}


def _bad(why: str) -> NotesAnswerError:
    return NotesAnswerError(f"All-Nighter's notes answer could not be used: {why}.")  # stand-in words (picks page)


def _checked_line(value, what: str, limit: int) -> str:
    if not isinstance(value, str):
        raise _bad(f"a {what} is not text")
    if re.search(r"[\x00-\x1f\x7f-\x9f]", value):
        raise _bad(f"a {what} holds a character that cannot be kept")
    from . import saidback
    line = saidback.clean(value)
    if not line:
        raise _bad(f"a {what} is empty")
    if len(line) > limit:
        raise _bad(f"a {what} is longer than {limit} characters")
    if _INSTRUCTION.search(line):
        raise _bad(f"a {what} holds words that are not notes")
    return line


def validate(raw, current: dict) -> dict | None:
    """`{"who", "undecided", "said"}` for the model's answer, checked whole (any problem refuses the whole answer: nothing is
    partly kept), or None when both sections are the ones in `current` (nothing to record). Repeated lines in a section are
    kept once. Raises NotesAnswerError with one plain line."""
    if not isinstance(raw, dict) or set(raw) != {"who", "undecided", "said"}:
        raise _bad("it is not the requested shape")
    out = {}
    for name in SECTIONS:
        lines = raw[name]
        if not isinstance(lines, list):
            raise _bad(f"the {name} section is not a list")
        if len(lines) > NOTES["lines_max"]:
            raise _bad(f"the {name} section has more than {NOTES['lines_max']} lines")
        out[name] = list(dict.fromkeys(_checked_line(v, f"{name} line", NOTES["line_max"]) for v in lines))
    out["said"] = _checked_line(raw["said"], "sentence about the change", NOTES["said_max"])
    if all(out[n] == current[n] for n in SECTIONS):
        return None
    return out


# ---- the view -----------------------------------------------------------------------------------

def compose(edits: list[dict], seen: dict | None) -> dict:
    """The sections with each line's `src` and `added`, `removed`, `sources`, `log` and `newest` for the edits (oldest first)
    and the person's seen mark (or None), as the contract says."""
    empty = {n: [] for n in SECTIONS}
    states = [{n: e[n] for n in SECTIONS} for e in edits]
    current = states[-1] if states else empty
    index = {e["id"]: i for i, e in enumerate(edits)}
    if seen is not None and seen.get("edit") == "":
        base = empty
    elif seen is not None and seen.get("edit") in index:
        base = states[index[seen["edit"]]]
    else:
        base = states[-2] if len(states) >= 2 else empty
    numbers: dict[str, int] = {}
    sections, removed = {}, {}
    for name in SECTIONS:
        lines = []
        for line in current[name]:
            i = len(edits) - 1
            while i > 0 and line in states[i - 1][name]:
                i -= 1
            numbers.setdefault(edits[i]["id"], len(numbers) + 1)
            lines.append({"text": line, "src": numbers[edits[i]["id"]], "added": line not in base[name]})
        sections[name] = lines
        removed[name] = [line for line in base[name] if line not in current[name]]
    by_id = {e["id"]: e for e in edits}
    sources = [{"n": n, "edit": eid, "at": by_id[eid]["at"], "by": by_id[eid]["by"], "from": by_id[eid]["from"],
                "turn": by_id[eid]["turn"]} for eid, n in numbers.items()]
    log = [{"edit": e["id"], "at": e["at"], "by": e["by"], "from": e["from"], "said": e["said"]} for e in edits[-LOG_MAX:]]
    return {"sections": sections, "removed": removed, "sources": sources, "log": log,
            "newest": edits[-1]["id"] if edits else ""}


def seen_path(root, person) -> Path:
    return Path(root) / "notes" / "seen" / f"{person or '_'}.json"


def read_seen(root, person) -> dict | None:
    """The person's seen mark `{edit, version, at}` on this laptop, or None (also used by Talk's lines about the notes)."""
    try:
        mark = json.loads(seen_path(root, person).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (isinstance(mark, dict) and isinstance(mark.get("edit"), str) and isinstance(mark.get("version"), str)
            and isinstance(mark.get("at"), str)):
        return {"edit": mark["edit"], "version": mark["version"], "at": mark["at"]}
    return None


def write_seen(root, person, mark: dict) -> None:
    """Keep the seen mark written whole and moved into place; WriteError (500) when it cannot be written."""
    path = seen_path(root, person)
    tmp = path.with_name(f".{path.stem}.{secrets.token_hex(4)}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(mark, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise WriteError(500, "the seen mark could not be written to the notes folder") from None


class NotesWrites:
    def __init__(self, copy_dir, person: str | None, data, log=print):
        self.root = Path(copy_dir)
        self.person = person
        self.data = data   # the page's read-only connection: used by the request thread only
        self.log = log
        self._lock = threading.Lock()
        self._waiting: list[dict] = []   # turns (this laptop's turn files) queued for the next write, oldest first
        self._running = False
        self._given: dict[str, dict] = {}   # edit id -> the edit this server just recorded (the reader follows `up` a moment late)
        self._given_at: dict[str, float] = {}   # edit id -> when it was recorded (monotonic)
        self._error = ("", "")   # (the plain line of the last failed write, the id of the newest edit then)
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._own = None   # the thread's own PageData

    # ---- the thread -----------------------------------------------------------------------------

    def start(self) -> None:
        if self.person is None or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, daemon=True, name="notes writer")
        self._thread.start()

    def stop(self) -> None:
        """Stop the thread (a write in flight is waited for up to `STOP_WAIT` seconds; a Claude Code run it waits on is
        stopped by `claudecode.stop_all`, which the page server's exit calls first) and close what it opened."""
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=STOP_WAIT)
            self._thread = None
        own, self._own = self._own, None
        if own is not None:
            try:
                own.close()
            except Exception:
                pass

    def _loop(self) -> None:
        while True:
            self._wake.wait()
            if self._stop.is_set():
                return
            with self._lock:
                turns, self._waiting = self._waiting, []
                self._wake.clear()
                self._running = bool(turns)
            if not turns:
                continue
            try:
                self.write(turns)
            except Exception as e:   # the thread must never stop; the message may not be safe to show
                self.log(f"notes writer: the write could not run ({type(e).__name__})")
                self._fail(FAILED)
            finally:
                with self._lock:
                    self._running = False

    # ---- queueing -------------------------------------------------------------------------------

    def queue(self, turn: dict) -> bool:
        """Queue one write for a turn that has just finished: a Team turn (for everyone) that a person asked on this laptop
        and that was recorded. False, with nothing queued, for any other turn, with the switch off, with no person, with
        no assistant here, or on a copy that cannot hold a Notes edit."""
        name = client.copy_name(self.root)
        if (self.person is None or not switches.is_on(SWITCH, self.root) or self._stop.is_set() or not name
                or not isinstance(turn.get("id"), str) or not re.fullmatch(re.escape(f"talkturn-{name}-") + r"[0-9a-f]{16}", turn["id"])
                or turn.get("status") != "ready" or turn.get("shared") is not True or turn.get("kind") != "asked"
                or turn.get("for") or not turn.get("by") or not assistant.connected()):
            return False
        try:
            ok, why = notesrecords.may_record(self.root)
        except Exception:
            return False
        if not ok and why in (notesrecords.NO_KINDS, notesrecords.NO_SLIP):
            return False
        with self._lock:
            if self._thread is None:
                return False
            self._waiting.append(turn)
        self._wake.set()
        return True

    # ---- one write ------------------------------------------------------------------------------

    def _fail(self, line: str) -> None:
        key = assistant._key()
        if key and key in line:
            line = FAILED
        newest = ""
        try:
            edits = self._edits(self._own)
            newest = edits[-1]["id"] if edits else ""
        except Exception:
            pass
        self._error = (line, newest)

    def _edits(self, data) -> list[dict]:
        """The edits in the graph, with the ones this server just recorded that the reader does not show yet."""
        edits = notesrecords.read_edits(data)
        with self._lock:
            shown = {e["id"] for e in edits}
            merged = sorted(edits + [e for i, e in self._given.items() if i not in shown], key=notesrecords.order_key)
            newest = merged[-1]["id"] if merged else ""
            now = time.monotonic()
            done = set()
            for e in merged:   # the reader may show an edit a moment before its link to the turn
                mine = self._given.get(e["id"])
                if mine is None or e["id"] not in shown:
                    continue
                if (mine.get("turn") and not e.get("turn") and e["id"] == newest
                        and now - self._given_at.get(e["id"], 0.0) < GIVEN_GRACE):
                    e["turn"] = mine["turn"]
                else:   # linked, or the link is not coming, or a newer edit is in: it can no longer leak a turn id
                    done.add(e["id"])
            for eid in done | {i for i in self._given if i != newest and i in shown}:
                self._given.pop(eid, None)
                self._given_at.pop(eid, None)
        return merged

    def _local_turns(self, after: str) -> list[dict]:
        """This laptop's own recorded Team turns asked after `after` (a UTC time or ""), from `DIR/talk/`, oldest first."""
        folder = self.root / "talk"
        out = []
        for path in sorted(folder.glob("talkturn-*.json")) if folder.is_dir() else []:
            if not TURN_FILE.fullmatch(path.name):
                continue
            try:
                rec = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if (isinstance(rec, dict) and rec.get("id") == path.stem and rec.get("status") == "ready"
                    and rec.get("shared") is True and rec.get("kind", "asked") == "asked" and not rec.get("for")
                    and isinstance(rec.get("asked"), str) and rec.get("by") and str(rec.get("at") or "") > after):
                out.append(rec)
        return out

    def _turns_for(self, queued: list[dict], newest_at: str) -> list[dict]:
        found = {t["id"]: t for t in self._local_turns(newest_at)}
        for t in queued:
            found[t["id"]] = t
        ordered = sorted(found.values(), key=lambda t: (str(t.get("at") or ""), t.get("ns", 0), t["id"]))
        ordered = ordered[-NOTES["turns_max"]:]
        return [{**t, "asked": t["asked"][:NOTES["asked_max_chars"]]} for t in ordered]

    def write(self, queued: list[dict]) -> str | None:
        """One write for the queued turns (and any other Team turn of this laptop since the newest edit): the edit's id, or
        None when nothing was recorded (the answer was the sections as they stand, or the write failed: the line is then in
        `error`). The thread calls this; a test may too."""
        from .pagedata import PageData
        if self._own is None:
            self._own = PageData(self.root)
        data = self._own
        if not switches.is_on(SWITCH, self.root):
            return None
        ok, why = notesrecords.may_record(self.root)
        if not ok:
            if why not in (notesrecords.NO_KINDS, notesrecords.NO_SLIP):
                self._fail(why)
            return None
        edits = self._edits(data)
        newest = edits[-1] if edits else None
        current = {n: list(newest[n]) for n in SECTIONS} if newest else {n: [] for n in SECTIONS}
        turns = self._turns_for(queued, newest["at"] if newest else "")
        if not turns:
            return None
        try:
            state = talk.state_for(data)
        except Exception:
            state = None
        request = body(current, state, turns)
        while _too_long(request) and len(turns) > 1:
            turns = turns[1:]   # the oldest turns go first; the newest turn always stays
            request = body(current, state, turns)
        if _too_long(request):
            self._fail(TOO_LONG)
            return None
        try:
            raw = assistant._anthropic_answer(request)
        except assistant.SuggestionError as e:
            self._fail(talk._own_words(str(e)))
            return None
        except Exception as e:   # never let a message that may hold the key out
            self.log(f"notes writer: the model call failed ({type(e).__name__})")
            self._fail(FAILED)
            return None
        if self._stop.is_set():
            return None
        try:
            answer = validate(raw, current)
        except NotesAnswerError as e:
            self._fail(str(e))
            return None
        if answer is None:
            self._error = ("", "")
            return None
        try:
            fresh = self._edits(data)   # an edit that synced in while the model worked is kept, never undone
        except Exception:
            fresh = edits
        if (fresh[-1]["id"] if fresh else "") != (newest["id"] if newest else ""):
            answer = _on_top(answer, current, fresh[-1])
            if answer is None:
                self._error = ("", "")
                return None
        last = turns[-1]
        edit = {"by": last["by"], "who": answer["who"], "undecided": answer["undecided"], "said": answer["said"],
                "from": notesrecords.from_words(last["asked"]), "seq": notesrecords.next_seq(fresh)}
        try:
            eid = notesrecords.record_edit(self.root, edit, last["by"], last["id"])
        except notesrecords.NotesRecordError as e:
            self._fail(str(e))
            return None
        with self._lock:
            self._given_at[eid] = time.monotonic()
            self._given[eid] = {"id": eid, "at": _now(), "by": last["by"], "who": answer["who"],
                                "undecided": answer["undecided"], "said": answer["said"], "from": edit["from"],
                                "seq": edit["seq"], "turn": last["id"]}
        self._error = ("", "")
        return eid

    # ---- the reads and the seen mark --------------------------------------------------------------

    def _seen_path(self) -> Path:
        return seen_path(self.root, self.person)

    def _read_seen(self) -> dict | None:
        return read_seen(self.root, self.person)

    def seen(self, body: dict) -> tuple[int, dict]:
        """`POST /api/notes/seen {"edit", "version"}`: keep the person's seen mark on this laptop, written whole and moved
        into place. 409 with the switch off, 400 for a body that is not two ids (or empty text)."""
        if not switches.is_on(SWITCH, self.root):
            raise WriteError(409, SWITCHED_OFF)
        unknown = sorted(set(body) - {"edit", "version"})
        if unknown:
            raise WriteError(400, f"unknown field {unknown[0]!r}; the fields are edit and version")
        mark = {}
        for name in ("edit", "version"):
            value = body.get(name, "")
            if not isinstance(value, str) or len(value) > 200 or (value and not ITEM_ID.fullmatch(value)):
                raise WriteError(400, BAD_SEEN)
            mark[name] = value
        mark["at"] = _now()
        write_seen(self.root, self.person, mark)
        return 200, {"seen": mark}

    def _pending(self, current_version: str) -> list[dict]:
        """The changes Talk drafted on this laptop that wait for a signature: suggestion files of kind `talk`, ready, for the
        current version, newest first, at most `PENDING_MAX`."""
        folder = self.root / "suggestions"
        out = []
        if not current_version or not folder.is_dir():
            return out
        for path in folder.glob("suggestion-*.json"):
            try:
                r = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            s = r.get("suggestion") if isinstance(r, dict) else None
            if (not isinstance(r, dict) or r.get("id") != path.stem or r.get("kind") != "talk" or r.get("status") != "ready"
                    or r.get("first") or r.get("version") != current_version or not isinstance(s, dict) or s.get("fits") is not True):
                continue
            names = {p.get("id"): p.get("name", "") for p in (r.get("state") or {}).get("parts", []) if isinstance(p, dict)}
            out.append({"id": r["id"], "at": str(r.get("created_at") or ""), "by": str(r.get("person") or ""),
                        "turn": str(r.get("turn") or ""), "sentence": str(s.get("sentence") or ""),
                        "reason": str(s.get("reason") or ""), "product": str(s.get("product") or ""),
                        "drops": [{"part": p.get("part", ""), "name": names.get(p.get("part"), ""),
                                   "reason": str(p.get("drop_reason") or "")}
                                  for p in s.get("parts") or [] if isinstance(p, dict) and p.get("keep") is False],
                        "adds": [{"title": str(a.get("title") or ""), "description": str(a.get("description") or "")}
                                 for a in s.get("new_parts") or [] if isinstance(a, dict)]})
        out.sort(key=lambda p: (p["at"], p["id"]), reverse=True)
        return out[:PENDING_MAX]

    def get(self) -> tuple[int, dict]:
        """`GET /api/notes`: the page's view (docs/notes.md)."""
        from .pagedata import PageDataError
        if not switches.is_on(SWITCH, self.root):
            return 200, {"off": True}
        try:
            ok, why = notesrecords.may_record(self.root)
        except Exception:
            ok, why = False, ""
        no_kinds = not ok and why in (notesrecords.NO_KINDS, notesrecords.NO_SLIP)
        try:
            edits = self._edits(self.data)
            changes = self.data.changes()["changes"]
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        now = talk._current(changes)
        view = compose(edits, self._read_seen())
        source = assistant.source()
        with self._lock:
            writing = self._running or bool(self._waiting)
        line, at_edit = self._error
        key = assistant._key()
        if key and key in line:
            line = FAILED
        return 200, {"off": False, "no_kinds": no_kinds, "reason": why if no_kinds else "",
                     "source": source if source in ("key", "claude") else None, "writing": writing,
                     "error": line if line and at_edit == view["newest"] else "", **view,
                     "seen": self._read_seen(), "pending": self._pending(now[0]["id"] if now else "")}
