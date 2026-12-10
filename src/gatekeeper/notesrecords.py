"""Notes edits (docs/notes.md, docs/kinds.md, "Notes edits"): one write of the Notes page by the assistant, from what the
team said in Talk, recorded in the graph so it syncs to every laptop. A helper's record, written through the running
gatekeeper as the laptop's one helper identity with the talk box's Agent (the way a Decided line from code is), never
signed by a person.

An edit as a dict (`record_edit` takes it, `read_edits` gives it back):
    {"by": "jonathan", "who": ["People who copy several things on a phone."], "undecided": ["How long a copy is kept."],
     "said": "Wrote who it is for and one open question.", "from": "a pasted chat, 9 lines"}
`who` and `undecided` are each the WHOLE section after the edit (not a change): at most 8 lines of 1 to 200 characters. The
state of Notes is the newest edit (by `at`, then id). `at` is the time the gatekeeper signs the record. `read_edits` also
gives each edit's `id` and `turn` (the Talk turn it was written from, or "").

This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES` from here
(tests/test_fast_hooks.py). The graph is read only through a `PageData`'s own read-only connection."""

import json
import re
import secrets
from pathlib import Path

from . import saidback
from .name import DISPLAY_NAME
from .schema import ITEM_ID, MAX_TEXT

KIND = "NotesEdit"
FIELDS = ("at", "by", "who", "undecided", "said", "from")
WROTE = "WROTE_NOTES"
FROM_LINK = "NOTES_FROM"
SECTIONS = ("who", "undecided")

LINES_MAX = 8
LINE_MAX = 200
SAID_MAX = 300
BY_MAX = 100
FROM_MAX = 200     # the record's cap; the writer cuts what it builds to FROM_CUT
FROM_CUT = 140

# the slip lines the laptop's helper needs to record an edit
SLIP_LINES = (
    f"add {KIND} ({', '.join(FIELDS)})",
    f"link Agent {WROTE} {KIND}",
    f"link {KIND} {FROM_LINK} TalkTurn")

NO_KINDS = "This copy's kinds have no Notes edits yet; ./start offers the upgrade."  # stand-in words (picks page)
NO_SLIP = "This laptop's helper slip does not allow Notes edits yet; ./start offers a newer one."  # stand-in words (picks page)
NOT_UP = f"{DISPLAY_NAME} is not running, so nothing was recorded."  # stand-in words (picks page)

_BAD = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class NotesRecordError(Exception):
    """A plain reason an edit cannot be recorded."""


def edit_id(copy_name: str) -> str:
    """A new edit's id: `notesedit-<copy>-<16 random hex>`."""
    from . import actions
    return f"{actions.id_prefix(KIND, copy_name)}{secrets.token_hex(8)}"


# ---- the fields ---------------------------------------------------------------------------------

def _line(value, what: str, limit: int) -> str:
    if not isinstance(value, str):
        raise NotesRecordError(f"the {what} is not text, so the edit was not recorded")
    if _BAD.search(value):
        raise NotesRecordError(f"the {what} holds a character that cannot be kept, so the edit was not recorded")
    cleaned = saidback.clean(value)
    if not cleaned:
        raise NotesRecordError(f"the {what} is empty, so the edit was not recorded")
    if len(cleaned) > limit:
        raise NotesRecordError(f"the {what} is {len(cleaned)} characters, longer than the {limit} allowed, "
                               "so the edit was not recorded")
    return cleaned


def clean_lines(value, what: str) -> list[str]:
    """A section's lines through the one cleaner, each checked: a list of at most LINES_MAX lines, each 1 to LINE_MAX
    characters with no control character, none repeated. Raises NotesRecordError with one plain line."""
    if not isinstance(value, list):
        raise NotesRecordError(f"the {what} section is not a list, so the edit was not recorded")
    if len(value) > LINES_MAX:
        raise NotesRecordError(f"the {what} section has {len(value)} lines, more than the {LINES_MAX} allowed, "
                               "so the edit was not recorded")
    out = [_line(v, f"{what} line", LINE_MAX) for v in value]
    if len(set(out)) != len(out):
        raise NotesRecordError(f"the {what} section repeats a line, so the edit was not recorded")
    return out


def _dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def fields_of(edit: dict) -> dict:
    """The record's text fields (all but `at`, which the gatekeeper sets) for an edit dict. Raises NotesRecordError with a
    plain line for an edit that breaks a cap."""
    if not isinstance(edit, dict):
        raise NotesRecordError("the edit is not a set of fields, so it was not recorded")
    by = edit.get("by", "")
    by = _line(by, "name of who it was written from", BY_MAX) if by else ""
    fields = {"by": by, "who": _dumps(clean_lines(edit.get("who"), "who it is for")),
              "undecided": _dumps(clean_lines(edit.get("undecided"), "not decided yet")),
              "said": _line(edit.get("said"), "sentence about the change", SAID_MAX),
              "from": _line(edit.get("from"), "note of what it was written from", FROM_MAX)}
    for name in ("who", "undecided"):
        if len(fields[name]) > MAX_TEXT:
            raise NotesRecordError(f"the {name} section is too long to keep, so the edit was not recorded")
    return fields


def from_words(asked: str) -> str:
    """What an edit was written from, built by code: "a pasted chat, N lines" for a long or many-lined question, else the
    question on one line cut to FROM_CUT characters."""
    text = (asked or "").strip()
    if "\n" in text or len(text) > FROM_CUT:
        n = len([l for l in text.splitlines() if l.strip()]) or 1
        return f"a pasted chat, {n} line{'' if n == 1 else 's'}"  # stand-in words (picks page)
    text = saidback.clean(text)
    return text if len(text) <= FROM_CUT else text[:FROM_CUT - 1].rstrip() + "…"


def parse_lines(text) -> list[str]:
    """The lines a section's JSON text holds; anything that does not parse gives what does (an empty list), never raises."""
    try:
        value = json.loads(text) if isinstance(text, str) else None
    except ValueError:
        return []
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


# ---- whether this copy and this laptop may record an edit ---------------------------------------

def _kinds_allow(kinds) -> bool:
    return (KIND in kinds.fields and set(FIELDS) <= set(kinds.fields[KIND])
            and ("Agent", KIND) in kinds.links.get(WROTE, ())
            and (KIND, "TalkTurn") in kinds.links.get(FROM_LINK, ()))


def may_record(copy_dir) -> tuple[bool, str]:
    """Whether this copy's kinds and the laptop's helper slip allow recording a Notes edit: (True, "") or (False, the plain
    reason). `NO_KINDS` and `NO_SLIP` are the two reasons that mean "this copy cannot hold edits"."""
    from . import research, talkrecords
    copy = Path(copy_dir)
    kinds = research._kinds_in_force(copy)
    if not _kinds_allow(kinds):
        return False, NO_KINDS
    helper = talkrecords._helper_name(copy)
    if helper is None:
        return False, NOT_UP
    from .copy import Copy, load_slipbook
    try:
        book, _ = load_slipbook(Copy.open(copy))
    except Exception:
        return False, NO_SLIP
    if not talkrecords._slip_allows(book.current(helper), kinds, SLIP_LINES):
        return False, NO_SLIP
    return True, ""


# ---- recording ----------------------------------------------------------------------------------

def record_edit(copy_dir, edit: dict, person: str = "", turn_id: str | None = None) -> str:
    """Record an edit through the running gatekeeper as the laptop's helper: the NotesEdit item, `WROTE_NOTES` from the talk
    box's Agent (added once) and, when `turn_id` names a TalkTurn that is in the graph, `NOTES_FROM` it. `person` is the
    person whose words it was written from (the edit's `by`, unless the dict has one). Returns the new edit's id; raises
    NotesRecordError with one plain line, recording nothing, when it cannot be."""
    from . import client, decided, hooks, research, talkrecords
    copy = Path(copy_dir)
    fields = fields_of({**edit, "by": edit.get("by") or person or ""})
    if turn_id is not None and (not isinstance(turn_id, str) or not ITEM_ID.fullmatch(turn_id)):
        raise NotesRecordError("the turn's id is not a valid id, so the edit was not recorded")
    name = client.copy_name(copy)
    if name is None:
        raise NotesRecordError(f"{copy} is not a copy folder")
    if not _kinds_allow(research._kinds_in_force(copy)):
        raise NotesRecordError(NO_KINDS)
    ctx = talkrecords._Gate(copy)
    try:
        answer = ctx.gate.call({"op": "ping"})
    except hooks.Abandon:
        raise NotesRecordError(f"{DISPLAY_NAME} was asked but did not answer in time; nothing was recorded") from None  # stand-in words (picks page)
    if ctx.gate.down or answer is None or not answer.get("ok"):
        raise NotesRecordError(NOT_UP)
    ok, why = may_record(copy)
    if not ok:
        raise NotesRecordError(why)
    try:
        agent = decided.talkbox_agent(copy)
    except decided.DecidedError as e:
        raise NotesRecordError(str(e)) from None
    linked = False
    if turn_id:
        try:
            linked = research.read_items(copy, [turn_id]).get(turn_id, ("",))[0] == "TalkTurn"
        except research.ResearchError as e:
            raise NotesRecordError(str(e)) from None
    eid = edit_id(name)
    steps = [("edit", {"action": "add_item", "kind": KIND, "item_id": eid, "fields": fields}),
             research._link_step(WROTE, agent, eid),
             *([research._link_step(FROM_LINK, eid, turn_id)] if linked else [])]
    try:
        research._run(ctx, steps, True, "edit")
    except research.ResearchError as e:
        raise NotesRecordError(str(e)) from None
    return eid


# ---- reading ------------------------------------------------------------------------------------

_EDITS = ("MATCH (e:NotesEdit) OPTIONAL MATCH (e)-[:NOTES_FROM]->(t:TalkTurn) "
          "RETURN e.id AS id, e.at AS at, e.by AS by, e.who AS who, e.undecided AS undecided, e.said AS said, "
          "e.from AS from, t.id AS turn ORDER BY e.at, e.id, t.id")


def _str(value) -> str:
    return value if isinstance(value, str) else ""


def read_edits(data) -> list[dict]:
    """Every Notes edit in the graph, oldest first (by `at`, then id), each `{"id", "at", "by", "who", "undecided", "said",
    "from", "turn"}` (`who` and `undecided` as lists of lines, `turn` the id of the Talk turn it was written from or ""). Read
    through `data`'s own read-only connection. A copy whose kinds have no NotesEdit gives `[]`."""
    from . import research
    if not _kinds_allow(research._kinds_in_force(Path(data.root))):
        return []
    out: dict[str, dict] = {}
    for r in data._read(lambda: data._rows(_EDITS)):
        eid = _str(r.get("id"))
        edit = out.get(eid)
        if edit is None:
            out[eid] = edit = {"id": eid, "at": _str(r.get("at")), "by": _str(r.get("by")),
                               "who": parse_lines(r.get("who")), "undecided": parse_lines(r.get("undecided")),
                               "said": _str(r.get("said")), "from": _str(r.get("from")), "turn": ""}
        edit["turn"] = max(edit["turn"], _str(r.get("turn")))
    return sorted(out.values(), key=lambda e: (e["at"], e["id"]))
