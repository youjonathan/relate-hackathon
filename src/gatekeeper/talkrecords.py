"""Talk turns (docs/kinds.md, "Talk turns"): one turn of the team's talk with the one agent, recorded in the
graph so it syncs to every laptop. A helper's record, written through the running gatekeeper as the laptop's
one helper identity (the way a research note is recorded with `--person`), never signed by the person.

A turn's `at` is the time the gatekeeper signs its record (a team copy sets every `at` itself), a few seconds
after the question was asked; `fields_of` still checks the asked time it is given.

A turn as a dict (`record_turn` takes it, `read_turns` gives it back):
    {"at": "2026-11-28T11:05:12Z", "by": "maya", "asked": "Who has not heard the change?", "answered": True,
     "sentences": [{"text": "theo-codex-1 has not heard version 2 yet.", "rests": [0]}],
     "rests_on": [{"kind": "Agent", "item": "agent-theo-codex1", "line": "theo-codex-1 has not heard ..."}],
     "drafted": "", "version": "version-maya-2"}

This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES` from here
(tests/test_fast_hooks.py). The graph is read only through a `PageData`'s own read-only connection."""

import json
import re
import secrets
from pathlib import Path

from . import actions, client, handout, hooks
from .schema import ITEM_ID, MAX_TEXT

KIND = "TalkTurn"
FIELDS = ("at", "by", "asked", "answered", "answer", "rests_on", "drafted", "version")
# what a turn's answer may rest on, in the order the slip lines follow
TARGETS = ("Version", "Choice", "Agent", "Work", "ScoringLine", "RequiredItem", "TalkTurn")

ASKED_MAX = 1000
SENTENCES_MAX = 4
SENTENCE_MAX = 300
RESTS_MAX = 6
LINE_MAX = 200
DRAFTED_MAX = 200
BY_MAX = 100

# the slip lines the laptop's helper needs to record a turn
SLIP_LINES = (
    f"add {KIND} ({', '.join(FIELDS)})",
    f"link Person ASKED {KIND}",
    *(f"link {KIND} RESTS_ON {target}" for target in TARGETS),
    *handout.SLIP_LINES)

NO_KINDS = "This copy's kinds have no talk turns yet; ./start offers the upgrade."
NO_SLIP = "This laptop's helper slip does not allow talk turns yet; ./start offers a newer one."
NOT_UP = "The gatekeeper is not running, so nothing was recorded."

_AT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_BAD_CHAR = re.compile(r"[\x00-\x09\x0b-\x1f\x7f]")


class TalkRecordError(Exception):
    """A plain reason a turn cannot be recorded."""


def turn_id(copy_name: str) -> str:
    """A new turn's id: `talkturn-<copy>-<16 random hex>`."""
    return f"{actions.id_prefix(KIND, copy_name)}{secrets.token_hex(8)}"


# ---- the turn and its text fields ------------------------------------------------------------

def _text(value, what: str, limit: int, required: bool = True) -> str:
    if not isinstance(value, str):
        raise TalkRecordError(f"the {what} is not text, so the turn was not recorded")
    cleaned = value.strip()
    if _BAD_CHAR.search(cleaned):
        raise TalkRecordError(f"the {what} holds a character that cannot be kept, so the turn was not recorded")
    if required and not cleaned:
        raise TalkRecordError(f"the {what} is empty, so the turn was not recorded")
    if len(cleaned) > limit:
        raise TalkRecordError(f"the {what} is {len(cleaned)} characters, longer than the {limit} allowed, "
                              "so the turn was not recorded")
    return cleaned


def _dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _shorten(text: str, excess: int) -> str:
    """`text` cut by at least `excess` characters (and at least one) at a word, ending in "…"."""
    keep = max(len(text) - max(excess, 1) - 1, 0)
    cut = text[:keep]
    if " " in text[:keep + 1]:
        head = text[:keep + 1].rsplit(" ", 1)[0].rstrip()
        if head:
            cut = head
    cut = cut.rstrip()
    return cut + "…" if len(cut) + 1 < len(text) else text


def _fit(texts: list[str], build) -> list[str]:
    """Shorten the longest of `texts` (never dropping or moving one) until `build(texts)` is no longer than
    the store's limit. The longest line is cut only down to the next longest, so lines of one length share
    the cut."""
    texts = list(texts)
    while (excess := len(build(texts)) - MAX_TEXT) > 0:
        order = sorted(range(len(texts)), key=lambda i: -len(texts[i]))
        for n, i in enumerate(order):
            gap = len(texts[i]) - (len(texts[order[n + 1]]) if n + 1 < len(order) else 0)
            shorter = _shorten(texts[i], min(excess, max(gap, 1)))
            if len(shorter) < len(texts[i]):
                texts[i] = shorter
                break
        else:
            raise TalkRecordError("the answer cannot be made short enough to keep, so the turn was not recorded")
    return texts


def fields_of(turn: dict) -> dict:
    """The record's text fields for a turn dict. Raises TalkRecordError, with a plain line, for a turn that
    breaks a cap. The `answer` and `rests_on` JSON are fitted into `schema.MAX_TEXT` by shortening the
    longest lines at a word, with "…"; no line is dropped or moved."""
    if not isinstance(turn, dict):
        raise TalkRecordError("the turn is not a set of fields, so it was not recorded")
    at = turn.get("at")
    if not isinstance(at, str) or not _AT.fullmatch(at):
        raise TalkRecordError("the time asked is not written YYYY-MM-DDTHH:MM:SSZ, so the turn was not recorded")
    by = _text(turn.get("by"), "name of who asked", BY_MAX)
    asked = _text(turn.get("asked"), "question", 10 ** 6)
    if len(asked) > ASKED_MAX:   # a pasted chat is kept in part: its first words, cut at a word
        asked = _shorten(asked, len(asked) - ASKED_MAX)
    answered = turn.get("answered")
    if not isinstance(answered, bool):
        raise TalkRecordError("the turn does not say whether the plan answered, so it was not recorded")
    rests = turn.get("rests_on")
    if not isinstance(rests, list):
        raise TalkRecordError("the lines the answer rests on are not a list, so the turn was not recorded")
    if len(rests) > RESTS_MAX:
        raise TalkRecordError(f"the answer rests on {len(rests)} lines, more than the {RESTS_MAX} allowed, "
                              "so the turn was not recorded")
    triples = []
    for r in rests:
        if not isinstance(r, dict):
            raise TalkRecordError("a line the answer rests on is not a set of fields, so the turn was not recorded")
        kind, item = r.get("kind", ""), r.get("item", "")
        if not isinstance(kind, str) or kind not in ("", *TARGETS):
            raise TalkRecordError(f"{kind!r} is not a kind an answer may rest on, so the turn was not recorded")
        if not isinstance(item, str) or (item and not ITEM_ID.fullmatch(item)):
            raise TalkRecordError(f"{item!r} is not the id of an item, so the turn was not recorded")
        triples.append([kind, item, _text(r.get("line"), "line the answer rests on", LINE_MAX)])
    sentences = turn.get("sentences")
    if not isinstance(sentences, list):
        raise TalkRecordError("the answer's sentences are not a list, so the turn was not recorded")
    if not answered and sentences:
        raise TalkRecordError("the plan did not answer, so there are no sentences, and the turn was not recorded")
    if answered and not 1 <= len(sentences) <= SENTENCES_MAX:
        raise TalkRecordError(f"an answer has 1 to {SENTENCES_MAX} sentences and this has {len(sentences)}, "
                              "so the turn was not recorded")
    texts, cites = [], []
    for s in sentences:
        if not isinstance(s, dict):
            raise TalkRecordError("a sentence is not a set of fields, so the turn was not recorded")
        texts.append(_text(s.get("text"), "sentence", SENTENCE_MAX))
        rest = s.get("rests")
        if (not isinstance(rest, list) or not rest
                or not all(isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(triples) for i in rest)):
            raise TalkRecordError("each sentence must name one or more of the lines the answer rests on, "
                                  "so the turn was not recorded")
        cites.append(rest)
    drafted = _text(turn.get("drafted", ""), "drafted change", DRAFTED_MAX, required=False)
    version = turn.get("version", "")
    if not isinstance(version, str) or (version and not ITEM_ID.fullmatch(version)):
        raise TalkRecordError("the version is not the id of an item, so the turn was not recorded")
    texts = _fit(texts, lambda t: _dumps([[x, c] for x, c in zip(t, cites)]))
    lines = _fit([t[2] for t in triples], lambda t: _dumps([[a[0], a[1], x] for a, x in zip(triples, t)]))
    for t, line in zip(triples, lines):
        t[2] = line
    return {"at": at, "by": by, "asked": asked, "answered": "yes" if answered else "no",
            "answer": _dumps([[x, c] for x, c in zip(texts, cites)]), "rests_on": _dumps(triples),
            "drafted": drafted, "version": version}


def _json_list(text):
    try:
        value = json.loads(text) if isinstance(text, str) else None
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def _str(value) -> str:
    return value if isinstance(value, str) else ""


def parse_fields(fields: dict) -> dict:
    """The turn dict for a record's text fields: the inverse of `fields_of`. A field that does not parse gives
    what does parse (an empty list, an empty string); it never raises."""
    fields = fields if isinstance(fields, dict) else {}
    rests = []
    for r in _json_list(fields.get("rests_on")):
        if isinstance(r, list) and len(r) == 3 and all(isinstance(x, str) for x in r):
            rests.append({"kind": r[0], "item": r[1], "line": r[2]})
    sentences = []
    for s in _json_list(fields.get("answer")):
        if isinstance(s, list) and len(s) == 2 and isinstance(s[0], str) and isinstance(s[1], list):
            sentences.append({"text": s[0], "rests": [i for i in s[1] if isinstance(i, int)
                                                      and not isinstance(i, bool) and 0 <= i < len(rests)]})
    return {"at": _str(fields.get("at")), "by": _str(fields.get("by")), "asked": _str(fields.get("asked")),
            "answered": fields.get("answered") == "yes", "sentences": sentences, "rests_on": rests,
            "drafted": _str(fields.get("drafted")), "version": _str(fields.get("version"))}


# ---- whether this copy and this laptop may record a turn --------------------------------------

def _kinds_allow(kinds) -> bool:
    return (KIND in kinds.fields and set(FIELDS) <= set(kinds.fields[KIND])
            and (("Person", KIND) in kinds.links.get("ASKED", ()))
            and all((KIND, t) in kinds.links.get("RESTS_ON", ()) for t in TARGETS))


def _slip_allows(slip, kinds) -> bool:
    if slip is None:
        return False
    from . import slips
    held = {g.line() for g in slip.grants}
    return all(slips.parse_grant(line, kinds).line() in held for line in SLIP_LINES)


def _helper_name(copy: Path) -> str | None:
    try:
        name = json.loads((copy / "state.json").read_text(encoding="utf-8")).get("helper")
    except (OSError, ValueError, AttributeError):
        return None
    return name if isinstance(name, str) else None


def may_record(copy_dir) -> tuple[bool, str]:
    """Whether this copy's kinds and the laptop's helper slip allow recording a talk turn: (True, "") or
    (False, the plain reason)."""
    from . import research
    copy = Path(copy_dir)
    kinds = research._kinds_in_force(copy)
    if not _kinds_allow(kinds):
        return False, NO_KINDS
    helper = _helper_name(copy)
    if helper is None:
        return False, NOT_UP
    from .copy import Copy, load_slipbook
    try:
        book, _ = load_slipbook(Copy.open(copy))
    except Exception:
        return False, NO_SLIP
    if not _slip_allows(book.current(helper), kinds):
        return False, NO_SLIP
    return True, ""


# ---- recording --------------------------------------------------------------------------------

class _Gate:
    """What `research._run` needs of a context: the copy's gate."""

    def __init__(self, copy: Path):
        self.gate = hooks.Gate(copy)


def record_turn(copy_dir, turn_id: str, turn: dict, person: str) -> list[str]:
    """Record a turn through the running gatekeeper as the laptop's helper: the TalkTurn item, `ASKED` from
    `person` when that Person is in the graph, and `RESTS_ON` to each line's item that is in the graph with
    that kind. Returns the plain lines to print; raises TalkRecordError with one plain line when nothing was
    recorded. Running it again with the same id finishes a half-recorded turn."""
    from . import research
    copy = Path(copy_dir)
    fields = fields_of(turn)
    if not isinstance(turn_id, str) or not ITEM_ID.fullmatch(turn_id):
        raise TalkRecordError("the turn's id is not a valid id, so the turn was not recorded")
    name = client.copy_name(copy)
    if name is None:
        raise TalkRecordError(f"{copy} is not a copy folder")
    if not turn_id.startswith(actions.id_prefix(KIND, name)):
        raise TalkRecordError(f"the turn's id does not start with {actions.id_prefix(KIND, name)}, so the turn "
                              "was not recorded")
    if not _kinds_allow(research._kinds_in_force(copy)):
        raise TalkRecordError(NO_KINDS)
    ctx = _Gate(copy)
    try:
        answer = ctx.gate.call({"op": "ping"})
    except hooks.Abandon:
        raise TalkRecordError("the gatekeeper was asked but did not answer in time; nothing was recorded") from None
    if ctx.gate.down or answer is None or not answer.get("ok"):
        raise TalkRecordError(NOT_UP)
    ok, why = may_record(copy)
    if not ok:
        raise TalkRecordError(why)
    parsed = parse_fields(fields)
    person = _text(person, "name of who asked", BY_MAX)
    person_id = hooks.named_id(copy, "Person", person)
    wanted = [i["item"] for i in parsed["rests_on"] if i["item"]]
    try:
        found = research.read_items(copy, [person_id, *wanted])
    except research.ResearchError as e:
        raise TalkRecordError(str(e)) from None
    asked_by = found.get(person_id, ("",))[0] == "Person"
    targets, seen = [], set()
    for i in parsed["rests_on"]:
        item = i["item"]
        in_graph = found.get(item, ("",))[0]
        if item and item != turn_id and item not in seen and in_graph == i["kind"] and in_graph in TARGETS:
            seen.add(item)
            targets.append((item, i["kind"]))
    # `at` is set by the gatekeeper from the time the record is signed (docs/kinds.md), so it is never sent
    sent = {k: v for k, v in fields.items() if k != "at"}
    steps = [("turn", {"action": "add_item", "kind": KIND, "item_id": turn_id, "fields": sent}),
             *([research._link_step("ASKED", person_id, turn_id)] if asked_by else []),
             *(research._link_step("RESTS_ON", turn_id, item) for item, _ in targets)]
    try:
        item_there, made, total = research._run(ctx, steps, True, "turn")
    except research.ResearchError as e:
        raise TalkRecordError(str(e)) from None
    shown = [*([f"  asked by {person} ({person_id})"] if asked_by else []),
             *(f"  rests on {kind} ({item})" for item, kind in targets)]
    if item_there and not made:
        raise TalkRecordError(f"A talk turn {turn_id} is already recorded; it stays as it was.")
    if item_there:
        return [f"Finished the talk turn {turn_id} that was only partly recorded: the {' and '.join(made)} "
                "link was missing and is made now", *shown]
    return [f"Recorded talk turn {turn_id} ({total} of {total} steps accepted)", *shown]


# ---- reading ----------------------------------------------------------------------------------

_TURNS = ("MATCH (t:TalkTurn) OPTIONAL MATCH (p:Person)-[:ASKED]->(t) "
          "RETURN t.id AS id, t.at AS at, t.by AS by, t.asked AS asked, t.answered AS answered, "
          "t.answer AS answer, t.rests_on AS rests_on, t.drafted AS drafted, t.version AS version, "
          "p.name AS asked_by ORDER BY t.at, t.id")


def read_turns(data, limit: int = 50) -> tuple[list[dict], str]:
    """(the newest `limit` talk turns in the graph, oldest first; a coverage line). Each turn is the turn dict
    with `id` and `asked_by` (the name of the Person linked by `ASKED`, or "" when there is none). Read through
    `data`'s own read-only connection (`PageData._read`), never a new one. A copy whose kinds have no TalkTurn
    gives no turns and a coverage line that says so."""
    from . import research
    if not _kinds_allow(research._kinds_in_force(Path(data.root))):
        return [], "this copy's kinds have no talk turns, so none were read"
    rows = data._read(lambda: data._rows(_TURNS))
    turns = []
    for row in rows:
        turn = parse_fields(row)
        turn["id"] = _str(row.get("id"))
        turn["asked_by"] = _str(row.get("asked_by"))
        turns.append(turn)
    turns.sort(key=lambda t: (t["at"], t["id"]))
    shown = turns[-limit:] if limit > 0 else []
    if len(shown) == len(turns):
        return shown, f"{len(turns)} talk turns read from the graph"
    return shown, f"the newest {len(shown)} of {len(turns)} talk turns read from the graph"
