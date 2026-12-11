"""Talk turns and messages (docs/kinds.md, "Talk turns", "Messages"): one turn of the team's talk with the one
agent, and a person's message to one named agent, recorded in the graph so they sync to every laptop. A
helper's record, written through the running gatekeeper as the laptop's one helper identity (the way a
research note is recorded with `--person`), never signed by the person.

A turn's `at` is the time the gatekeeper signs its record (a team copy sets every `at` itself), a few seconds
after the question was asked; `fields_of` still checks the asked time it is given.

A turn as a dict (`record_turn` takes it, `read_turns` gives it back):
    {"at": "2026-11-28T11:05:12Z", "by": "jonathan", "asked": "Who has not heard the change?", "answered": True,
     "sentences": [{"text": "matthew-codex-1 has not heard version 2 yet.", "rests": [0]}],
     "rests_on": [{"kind": "Agent", "item": "agent-matthew-codex1", "line": "matthew-codex-1 has not heard ..."}],
     "drafted": "", "version": "version-jonathan-2", "kind": "asked", "for": [], "mentions": []}
`kind` is `asked`, `says` or `reply`; `for` is the names of the people a turn is for (`[]` for everyone) and
`mentions` the ids of the parts it mentions; both come from links and are given by `read_turns` only.

This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES` from here
(tests/test_fast_hooks.py). The graph is read only through a `PageData`'s own read-only connection."""

import json
import re
import secrets
from datetime import datetime
from pathlib import Path

from . import actions, client, handout, hooks
from .name import DISPLAY_NAME
from .schema import ITEM_ID, MAX_TEXT

KIND = "TalkTurn"
FIELDS = ("at", "by", "asked", "answered", "answer", "rests_on", "drafted", "version", "kind")
# `asked`: a person asked and the talk box answered; `says`: the talk box spoke first (`asked` and `by` may be
# empty); `reply`: a person's reply to a turn (`asked` holds their words, no answer); `helper`: an AI helper's question
# to the team (`asked` holds its words, `by` its name, no answer; the Talk list leaves it out for now)
KINDS = ("asked", "says", "reply", "helper")
MESSAGE = "Message"
MESSAGE_FIELDS = ("at", "by", "words")
WORDS_MAX = 500
# what a turn's answer may rest on, in the order the slip lines follow; a report (docs/research-shelf.md) comes last and has its
# own slip line in `research.SHELF_SLIP_LINES`, so a copy made before the shelf still records turns
BASE_TARGETS = ("Version", "Choice", "Agent", "Work", "ScoringLine", "RequiredItem", "TalkTurn")
TARGETS = (*BASE_TARGETS, "ResearchReport")

ASKED_MAX = 1000
SENTENCES_MAX = 4
SENTENCE_MAX = 300
RESTS_MAX = 6
LINE_MAX = 200
DRAFTED_MAX = 200
BY_MAX = 100

# the slip lines the laptop's helper needs to record a message
MESSAGE_LINES = (
    f"add {MESSAGE} ({', '.join(MESSAGE_FIELDS)})",
    f"link {MESSAGE} SENT_TO Agent",
    f"link {MESSAGE} ASKED_IN {KIND}",
    f"link Heard OF {MESSAGE}",
    f"link SaidBack OF {MESSAGE}")

# the slip lines for the two links from a turn to what it led to (a change; a line the talk box decided)
LINK_LINES = (
    f"link {KIND} LED_TO Version",
    f"link Decided DECIDED_IN {KIND}")
ASKED_TEAM_LINE = f"link Agent ASKED_TEAM {KIND}"
NEWER_LINES = (*LINK_LINES, ASKED_TEAM_LINE)
NO_ASK_KINDS = "This copy's kinds have no AI helper questions to the team yet; ./start offers the upgrade."
NO_ASK_SLIP = "This laptop's helper slip does not allow AI helper questions to the team yet; ./start offers a newer one."
NO_LINK_KINDS = "This copy's kinds have no links from a talk turn to what it led to yet; ./start offers the upgrade."
NO_LINK_SLIP = "This laptop's helper slip does not allow those links yet; ./start offers a newer one."

# the slip lines the laptop's helper needs to record a turn
SLIP_LINES = (
    f"add {KIND} ({', '.join(FIELDS)})",
    f"link Person ASKED {KIND}",
    *(f"link {KIND} RESTS_ON {target}" for target in BASE_TARGETS),
    *handout.SLIP_LINES,
    *MESSAGE_LINES,
    f"link {KIND} FOR Person",
    f"link {KIND} MENTIONS Choice",
    *NEWER_LINES)

NO_KINDS = "This copy's kinds have no talk turns yet; ./start offers the upgrade."
NO_SLIP = "This laptop's helper slip does not allow talk turns yet; ./start offers a newer one."
NOT_UP = f"{DISPLAY_NAME} is not running, so nothing was recorded."  # stand-in words (picks page)
NO_MESSAGE_KINDS = "This copy's kinds have no messages yet; ./start offers the upgrade."
NO_MESSAGE_SLIP = "This laptop's helper slip does not allow messages yet; ./start offers a newer one."

_AT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_BAD_CHAR = re.compile(r"[\x00-\x09\x0b-\x1f\x7f]")


class TalkRecordError(Exception):
    """A plain reason a turn cannot be recorded."""


def turn_id(copy_name: str) -> str:
    """A new turn's id: `talkturn-<copy>-<16 random hex>`."""
    return f"{actions.id_prefix(KIND, copy_name)}{secrets.token_hex(8)}"


def message_id(copy_name: str) -> str:
    """A new message's id: `message-<copy>-<16 random hex>`."""
    return f"{actions.id_prefix(MESSAGE, copy_name)}{secrets.token_hex(8)}"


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


def fields_of(turn: dict, kind: str | None = None) -> dict:
    """The record's text fields for a turn dict. Raises TalkRecordError, with a plain line, for a turn that
    breaks a cap. The `answer` and `rests_on` JSON are fitted into `schema.MAX_TEXT` by shortening the
    longest lines at a word, with "…"; no line is dropped or moved. `kind` (else the turn's own, else `asked`)
    is `asked`, `says`, `reply` or `helper`: only a `says` turn may have empty words and no asker, a `reply`
    carries no answer and a `helper` turn (an AI helper's question) has its name in `by` and no answer."""
    if not isinstance(turn, dict):
        raise TalkRecordError("the turn is not a set of fields, so it was not recorded")
    turn_kind = turn.get("kind", "asked") if kind is None else kind
    if not isinstance(turn_kind, str) or turn_kind not in KINDS:
        raise TalkRecordError(f"{turn_kind!r} is not a kind of turn ({', '.join(KINDS)}), so the turn was not recorded")
    at = turn.get("at")
    if not isinstance(at, str) or not _AT.fullmatch(at):
        raise TalkRecordError("the time asked is not written YYYY-MM-DDTHH:MM:SSZ, so the turn was not recorded")
    by = _text(turn.get("by", ""), "name of who asked", BY_MAX, required=turn_kind not in ("says", "helper"))
    asked = _text(turn.get("asked", ""), "question", 10 ** 6, required=turn_kind != "says")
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
    if turn_kind in ("reply", "helper") and (answered or sentences):
        raise TalkRecordError(f"a {turn_kind} carries no answer, so the turn was not recorded")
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
            "drafted": drafted, "version": version, "kind": turn_kind}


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
            "drafted": _str(fields.get("drafted")), "version": _str(fields.get("version")),
            "kind": fields.get("kind") if fields.get("kind") in KINDS else "asked", "for": [], "mentions": []}


# ---- whether this copy and this laptop may record a turn --------------------------------------

def _kinds_allow(kinds) -> bool:
    return (KIND in kinds.fields and set(FIELDS) <= set(kinds.fields[KIND])
            and (("Person", KIND) in kinds.links.get("ASKED", ()))
            and ((KIND, "Person") in kinds.links.get("FOR", ()))
            and ((KIND, "Choice") in kinds.links.get("MENTIONS", ()))
            and all((KIND, t) in kinds.links.get("RESTS_ON", ()) for t in BASE_TARGETS))


def _message_kinds_allow(kinds) -> bool:
    return (MESSAGE in kinds.fields and set(MESSAGE_FIELDS) <= set(kinds.fields[MESSAGE])
            and ((MESSAGE, "Agent") in kinds.links.get("SENT_TO", ()))
            and ((MESSAGE, KIND) in kinds.links.get("ASKED_IN", ()))
            and (("Heard", MESSAGE) in kinds.links.get("OF", ()))
            and (("SaidBack", MESSAGE) in kinds.links.get("OF", ())))


def _slip_allows(slip, kinds, lines=None) -> bool:
    """Whether the slip holds every one of `lines` (default `SLIP_LINES` without `NEWER_LINES`, which only
    `may_link` and `may_ask_team` ask for). False, never an error, when the
    slip is missing or a line names a kind or link the kinds in force lack."""
    if slip is None:
        return False
    from . import slips
    held = {g.line() for g in slip.grants}
    try:
        return all(slips.parse_grant(line, kinds).line() in held for line in (SLIP_LINES[:-len(NEWER_LINES)] if lines is None else lines))
    except (slips.SlipError, ValueError):
        return False


REPORT_REST_LINE = f"link {KIND} RESTS_ON ResearchReport"


def rests_on_reports(copy_dir) -> bool:
    """Whether a turn may rest on a report here: the copy's kinds have that link and the helper slip in force holds its line
    (`research.SHELF_SLIP_LINES`). A copy with the shelf's kinds but an older helper slip says no, so a turn is never half
    recorded on it. False, never an error, when the copy cannot be read."""
    from . import research, slips
    from .copy import Copy, load_slipbook
    copy = Path(copy_dir)
    try:
        kinds = research._kinds_in_force(copy)
        if (KIND, "ResearchReport") not in kinds.links.get("RESTS_ON", ()):
            return False
        helper = _helper_name(copy)
        book, _ = load_slipbook(Copy.open(copy))
        slip = book.current(helper) if helper else None
        return slip is not None and slips.parse_grant(REPORT_REST_LINE, kinds).line() in {g.line() for g in slip.grants}
    except Exception:
        return False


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


def _live_parts(copy: Path, ids) -> list[str]:
    """The ids in `ids` that are parts in the plan now (live under a current version), without repeats, in the
    order given."""
    ids = list(dict.fromkeys(ids))
    if not ids:
        return []
    from .pagedata import PageData, PageDataError
    try:
        data = PageData(copy)
    except PageDataError as e:
        raise TalkRecordError(f"the plan could not be read ({e}), so the turn was not recorded") from None
    try:
        try:
            live = handout._plan(data)
        except PageDataError as e:
            raise TalkRecordError(f"the plan could not be read ({e}), so the turn was not recorded") from None
    finally:
        data.close()
    return [i for i in ids if i in live]


def record_turn(copy_dir, turn_id: str, turn: dict, person: str, kind: str = "asked", for_people=None,
                mentions=None) -> list[str]:
    """Record a turn through the running gatekeeper as the laptop's helper: the TalkTurn item, `ASKED` from
    `person` when that Person is in the graph, `FOR` each person in `for_people` (a list of names, each a Person
    in the graph; none or empty means everyone), `MENTIONS` each part in `mentions` (a list of Choice ids; one
    that is not a live part is left out) and `RESTS_ON` to each line's item that is in the graph with that
    kind. `kind` is `asked`, `says` or `reply`; a `says` turn may have no `person` and no words, and a `reply`
    may pass the turn it answers as a `RESTS_ON` TalkTurn. Returns the plain lines to print; raises TalkRecordError with one plain line when nothing was
    recorded. Running it again with the same id finishes a half-recorded turn."""
    from . import research
    copy = Path(copy_dir)
    fields = fields_of(turn, kind)
    if for_people is None:
        for_people = []
    if (not isinstance(for_people, (list, tuple)) or not all(isinstance(n, str) for n in for_people)
            or not isinstance(mentions or [], (list, tuple)) or not all(isinstance(m, str) for m in mentions or [])):
        raise TalkRecordError("who the turn is for and the parts it mentions must be lists of text, so the turn "
                              "was not recorded")
    if not isinstance(turn_id, str) or not ITEM_ID.fullmatch(turn_id):
        raise TalkRecordError("the turn's id is not a valid id, so the turn was not recorded")
    name = client.copy_name(copy)
    if name is None:
        raise TalkRecordError(f"{copy} is not a copy folder")
    if not actions.is_own_id(KIND, name, turn_id):
        raise TalkRecordError(f"the turn's id does not start with {actions.id_prefix(KIND, name)}, so the turn "
                              "was not recorded")
    if not _kinds_allow(research._kinds_in_force(copy)):
        raise TalkRecordError(NO_KINDS)
    ctx = _Gate(copy)
    try:
        answer = ctx.gate.call({"op": "ping"})
    except hooks.Abandon:
        raise TalkRecordError(f"{DISPLAY_NAME} was asked but did not answer in time; nothing was recorded") from None  # stand-in words (picks page)
    if ctx.gate.down or answer is None or not answer.get("ok"):
        raise TalkRecordError(NOT_UP)
    ok, why = may_record(copy)
    if not ok:
        raise TalkRecordError(why)
    parsed = parse_fields(fields)
    person = _text(person, "name of who asked", BY_MAX, required=fields["kind"] != "says")
    person_id = hooks.named_id(copy, "Person", person) if person else ""
    wanted = [i["item"] for i in parsed["rests_on"] if i["item"]]
    for_names = []
    for n in for_people:
        n = _text(n, "name of who the turn is for", BY_MAX)
        if n not in for_names:
            for_names.append(n)
    for_ids = {n: hooks.named_id(copy, "Person", n) for n in for_names}
    try:
        found = research.read_items(copy, [*([person_id] if person_id else []), *for_ids.values(), *wanted])
    except research.ResearchError as e:
        raise TalkRecordError(str(e)) from None
    for n, i in for_ids.items():
        if found.get(i, ("",))[0] != "Person":
            raise TalkRecordError(f"{n} is not a person in the plan, so the turn was not recorded")
    asked_by = bool(person_id) and found.get(person_id, ("",))[0] == "Person"
    parts = _live_parts(copy, mentions or [])
    rests_on_ok = TARGETS if rests_on_reports(copy) else BASE_TARGETS   # a report only when the helper slip has the line
    targets, seen = [], set()
    for i in parsed["rests_on"]:
        item = i["item"]
        in_graph = found.get(item, ("",))[0]
        if item and item != turn_id and item not in seen and in_graph == i["kind"] and in_graph in rests_on_ok:
            seen.add(item)
            targets.append((item, i["kind"]))
    # `at` is set by the gatekeeper from the time the record is signed (docs/kinds.md), so it is never sent
    sent = {k: v for k, v in fields.items() if k != "at"}
    steps = [("turn", {"action": "add_item", "kind": KIND, "item_id": turn_id, "fields": sent}),
             *([research._link_step("ASKED", person_id, turn_id)] if asked_by else []),
             *(research._link_step("FOR", turn_id, for_ids[n]) for n in for_names),
             *(research._link_step("MENTIONS", turn_id, part) for part in parts),
             *(research._link_step("RESTS_ON", turn_id, item) for item, _ in targets)]
    try:
        item_there, made, total = research._run(ctx, steps, True, "turn")
    except research.ResearchError as e:
        raise TalkRecordError(str(e)) from None
    shown = [*([f"  asked by {person} ({person_id})"] if asked_by else []),
             *(f"  for {n} ({for_ids[n]})" for n in for_names),
             *(f"  mentions {part}" for part in parts),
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
          "t.kind AS kind, p.name AS asked_by ORDER BY t.at, t.id")
_FOR = "MATCH (t:TalkTurn)-[:FOR]->(p:Person) RETURN t.id AS turn, p.name AS name ORDER BY p.name"
_MENTIONS = "MATCH (t:TalkTurn)-[:MENTIONS]->(c:Choice) RETURN t.id AS turn, c.id AS part ORDER BY c.id"
LED_TO_QUERY = "MATCH (t:TalkTurn)-[:LED_TO]->(v:Version) RETURN t.id AS turn, v.id AS version ORDER BY v.id"
DECIDED_IN_QUERY = "MATCH (d:Decided)-[:DECIDED_IN]->(t:TalkTurn) RETURN d.id AS decided, t.id AS turn ORDER BY d.id"


def read_turns(data, limit: int = 50, helpers: bool = False) -> tuple[list[dict], str]:
    """(the newest `limit` talk turns in the graph, oldest first; a coverage line). Each turn is the turn dict
    with `id`, `asked_by` (the name of the Person linked by `ASKED`, or "" when there is none), `kind` (a
    missing one reads as `asked`), `for` (the names of the people it is for, sorted; `[]` for everyone) and
    `mentions` (the ids of the parts it mentions, sorted) and `became` (the ids of the versions it led to by `LED_TO`,
    sorted; `[]` when this copy's kinds lack the link). Read through
    `data`'s own read-only connection (`PageData._read`), never a new one. A copy whose kinds have no TalkTurn
    gives no turns and a coverage line that says so. A `helper` turn (an AI helper's question) is left out unless
    `helpers` is true."""
    from . import research
    if not _kinds_allow(research._kinds_in_force(Path(data.root))):
        return [], "this copy's kinds have no talk turns, so none were read"
    rows = data._read(lambda: data._rows(_TURNS))
    for_of, mentions_of = {}, {}
    for r in data._read(lambda: data._rows(_FOR)):
        for_of.setdefault(r["turn"], []).append(_str(r["name"]))
    for r in data._read(lambda: data._rows(_MENTIONS)):
        mentions_of.setdefault(r["turn"], []).append(_str(r["part"]))
    became_of = {}
    if _link_kinds_allow(research._kinds_in_force(Path(data.root))):
        for r in data._read(lambda: data._rows(LED_TO_QUERY)):
            became_of.setdefault(r["turn"], []).append(_str(r["version"]))
    turns = []
    for row in rows:
        turn = parse_fields(row)
        if turn["kind"] == "helper" and not helpers:
            continue
        turn["id"] = _str(row.get("id"))
        turn["asked_by"] = _str(row.get("asked_by"))
        turn["for"] = for_of.get(turn["id"], [])
        turn["mentions"] = mentions_of.get(turn["id"], [])
        turn["became"] = became_of.get(turn["id"], [])
        turns.append(turn)
    turns.sort(key=lambda t: (t["at"], t["id"]))
    shown = turns[-limit:] if limit > 0 else []
    if len(shown) == len(turns):
        return shown, f"{len(turns)} talk turns read from the graph"
    return shown, f"the newest {len(shown)} of {len(turns)} talk turns read from the graph"


# ---- messages ---------------------------------------------------------------------------------

def may_send(copy_dir) -> tuple[bool, str]:
    """Whether this copy's kinds and the laptop's helper slip allow recording a message: (True, "") or
    (False, the plain reason)."""
    from . import research
    copy = Path(copy_dir)
    kinds = research._kinds_in_force(copy)
    if not _message_kinds_allow(kinds):
        return False, NO_MESSAGE_KINDS
    helper = _helper_name(copy)
    if helper is None:
        return False, NOT_UP
    from .copy import Copy, load_slipbook
    try:
        book, _ = load_slipbook(Copy.open(copy))
    except Exception:
        return False, NO_MESSAGE_SLIP
    if not _slip_allows(book.current(helper), kinds, MESSAGE_LINES):
        return False, NO_MESSAGE_SLIP
    return True, ""


def record_message(copy_dir, agent_id: str, words: str, by: str, turn_id: str | None = None) -> str:
    """Record a person's message to one named agent through the running gatekeeper as the laptop's helper (the
    team's word, after the person's click, never a person's signature): the Message item, `SENT_TO` the agent
    and, when `turn_id` names a TalkTurn that is in the graph, `ASKED_IN` it. `words` is 1 to 500 characters;
    `by` is the person who clicked. Returns the message's id; raises TalkRecordError with one plain line when
    nothing was recorded."""
    from . import research
    copy = Path(copy_dir)
    if not isinstance(agent_id, str) or not ITEM_ID.fullmatch(agent_id):
        raise TalkRecordError("the agent's id is not a valid id, so the message was not recorded")
    if turn_id is not None and (not isinstance(turn_id, str) or not ITEM_ID.fullmatch(turn_id)):
        raise TalkRecordError("the turn's id is not a valid id, so the message was not recorded")
    try:
        words = _text(words, "words", WORDS_MAX)
        by = _text(by, "name of who sent it", BY_MAX)
    except TalkRecordError as e:
        raise TalkRecordError(str(e).replace("the turn was not recorded", "the message was not recorded")) from None
    name = client.copy_name(copy)
    if name is None:
        raise TalkRecordError(f"{copy} is not a copy folder")
    if not _message_kinds_allow(research._kinds_in_force(copy)):
        raise TalkRecordError(NO_MESSAGE_KINDS)
    ctx = _Gate(copy)
    try:
        answer = ctx.gate.call({"op": "ping"})
    except hooks.Abandon:
        raise TalkRecordError(f"{DISPLAY_NAME} was asked but did not answer in time; nothing was recorded") from None  # stand-in words (picks page)
    if ctx.gate.down or answer is None or not answer.get("ok"):
        raise TalkRecordError(NOT_UP)
    ok, why = may_send(copy)
    if not ok:
        raise TalkRecordError(why)
    try:
        found = research.read_items(copy, [agent_id, *([turn_id] if turn_id else [])])
    except research.ResearchError as e:
        raise TalkRecordError(str(e)) from None
    if found.get(agent_id, ("",))[0] != "Agent":
        raise TalkRecordError(f"{agent_id} is not an AI helper in the plan, so the message was not recorded")
    mid = message_id(name)
    steps = [("message", {"action": "add_item", "kind": MESSAGE, "item_id": mid,
                          "fields": {"by": by, "words": words}}),
             research._link_step("SENT_TO", mid, agent_id),
             *([research._link_step("ASKED_IN", mid, turn_id)]
               if turn_id and found.get(turn_id, ("",))[0] == KIND else [])]
    try:
        research._run(ctx, steps, True, "message")
    except research.ResearchError as e:
        raise TalkRecordError(str(e)) from None
    return mid


def record_heads_up(copy_dir, agent_id: str, words: str, message_id_: str, turn_id: str | None = None) -> str:
    """Record a message the program wrote (a heads-up, `talkheadsup.py`) under the fixed id `message_id_`
    (`message-<this copy>-...`): the Message item with `by` "" (no person sent it), `SENT_TO` the agent and, when
    `turn_id` names a TalkTurn that is in the graph, `ASKED_IN` it. Running it again with the same id adds
    nothing but a link that was missing (the turn may reach this laptop after the message was written). Returns the
    message's id; raises TalkRecordError with one plain line when nothing was recorded."""
    from . import research
    copy = Path(copy_dir)
    for value, what in ((agent_id, "agent's"), (message_id_, "message's"), *(((turn_id, "turn's"),) if turn_id else ())):
        if not isinstance(value, str) or not ITEM_ID.fullmatch(value):
            raise TalkRecordError(f"the {what} id is not a valid id, so the message was not recorded")
    try:
        words = _text(words, "words", WORDS_MAX)
    except TalkRecordError as e:
        raise TalkRecordError(str(e).replace("the turn was not recorded", "the message was not recorded")) from None
    name = client.copy_name(copy)
    if name is None:
        raise TalkRecordError(f"{copy} is not a copy folder")
    if not actions.is_own_id(MESSAGE, name, message_id_):
        raise TalkRecordError(f"the message's id does not start with {actions.id_prefix(MESSAGE, name)}, so the "
                              "message was not recorded")
    if not _message_kinds_allow(research._kinds_in_force(copy)):
        raise TalkRecordError(NO_MESSAGE_KINDS)
    ctx = _Gate(copy)
    try:
        answer = ctx.gate.call({"op": "ping"})
    except hooks.Abandon:
        raise TalkRecordError(f"{DISPLAY_NAME} was asked but did not answer in time; nothing was recorded") from None  # stand-in words (picks page)
    if ctx.gate.down or answer is None or not answer.get("ok"):
        raise TalkRecordError(NOT_UP)
    ok, why = may_send(copy)
    if not ok:
        raise TalkRecordError(why)
    try:
        found = research.read_items(copy, [agent_id, *([turn_id] if turn_id else [])])
    except research.ResearchError as e:
        raise TalkRecordError(str(e)) from None
    if found.get(agent_id, ("",))[0] != "Agent":
        raise TalkRecordError(f"{agent_id} is not an AI helper in the plan, so the message was not recorded")
    steps = [("message", {"action": "add_item", "kind": MESSAGE, "item_id": message_id_,
                          "fields": {"by": "", "words": words}}),
             research._link_step("SENT_TO", message_id_, agent_id),
             *([research._link_step("ASKED_IN", message_id_, turn_id)]
               if turn_id and found.get(turn_id, ("",))[0] == KIND else [])]
    try:
        research._run(ctx, steps, True, "message")
    except research.ResearchError as e:
        raise TalkRecordError(str(e)) from None
    return message_id_


# the messages sent to one agent that no Heard item of its own is OF: one query on any Relate connection
_UNHEARD = ("MATCH (m:Message)-[:SENT_TO]->(a:Agent {id: $a}) "
            "OPTIONAL MATCH (a)-[:HEARD]->(h:Heard)-[:OF]->(m) "
            "OPTIONAL MATCH (m)-[:ASKED_IN]->(t:TalkTurn) "
            "RETURN m.id AS id, m.at AS at, m.by AS by, m.words AS words, t.id AS turn, h.id AS heard "
            "ORDER BY m.at, m.id")


def messages_for(conn, agent_id) -> list:
    """The messages sent to that agent that it has not heard, oldest first, each
    `{"id", "at", "by", "words", "turn"}` (`turn` is "" when no TalkTurn is linked). Heard means the agent has
    a `HEARD` link to a `Heard` item that is `OF` the message. One query, on any Relate connection (`up`'s own
    or a read-only one); a connection whose kinds lack `Message` gives `[]`. Imports nothing heavy: a hook run
    calls it."""
    if not isinstance(agent_id, str) or not agent_id:
        return []
    try:   # the same two shapes as `sorting.run`, which is not imported here
        rows = (conn(_UNHEARD, {"a": agent_id}) if callable(conn)
                else [r.data() for r in conn.execute(_UNHEARD, {"a": agent_id}).fetchall()])
    except Exception:   # the kinds in force have no Message (the graph has no such label), so nothing was sent
        return []
    out, seen = [], set()
    for r in rows:
        if r.get("heard") is not None or r["id"] in seen:
            continue
        seen.add(r["id"])
        out.append({"id": _str(r["id"]), "at": _str(r.get("at")), "by": _str(r.get("by")),
                    "words": _str(r.get("words")), "turn": _str(r.get("turn"))})
    return out


_SENT = ("MATCH (m:Message)-[:SENT_TO]->(a:Agent) "
         "OPTIONAL MATCH (m)-[:ASKED_IN]->(t:TalkTurn) "
         "RETURN m.id AS id, m.at AS at, m.by AS by, m.words AS words, a.id AS agent, a.name AS agent_name, "
         "t.id AS turn ORDER BY m.at, m.id")
_HEARD_AT = ("MATCH (a:Agent)-[:HEARD]->(h:Heard)-[:OF]->(m:Message)-[:SENT_TO]->(a) "
             "RETURN m.id AS message, h.at AS at ORDER BY h.at, h.id")
_SAID_BACK = ("MATCH (a:Agent)-[:SAID]->(s:SaidBack)-[:OF]->(m:Message)-[:SENT_TO]->(a) "
              "RETURN m.id AS message, s.line AS line, s.at AS at ORDER BY s.at, s.id")


def messages_sent(data) -> list:
    """For the talk box, every Message oldest first, each `{"id", "at", "by", "words", "agent", "agent_name",
    "turn", "heard_at" (or None), "said_back" (`{"line", "at"}` or None)}`. `heard_at` is when the agent it
    was sent to first heard it; `said_back` the agent's first line about it. Read through `data`'s own
    read-only connection; a copy whose kinds have no Message gives `[]`."""
    from . import research
    if not _message_kinds_allow(research._kinds_in_force(Path(data.root))):
        return []
    rows = data._read(lambda: data._rows(_SENT))
    heard, said = {}, {}
    # each read is its own snapshot, and an agent hears a message before it says anything back, so the said-back
    # lines are read first: a line seen here always has its Heard in the later read (the other order could show a
    # line with no heard time when a write landed between the two reads)
    for r in data._read(lambda: data._rows(_SAID_BACK)):
        said.setdefault(r["message"], {"line": _str(r.get("line")), "at": _str(r.get("at"))})
    for r in data._read(lambda: data._rows(_HEARD_AT)):
        heard.setdefault(r["message"], _str(r.get("at")))
    return [{"id": _str(r["id"]), "at": _str(r.get("at")), "by": _str(r.get("by")), "words": _str(r.get("words")),
             "agent": _str(r.get("agent")), "agent_name": _str(r.get("agent_name")), "turn": _str(r.get("turn")),
             "heard_at": heard.get(r["id"]), "said_back": said.get(r["id"])} for r in rows]


_HELPER_ASKS = ("MATCH (a:Agent)-[:ASKED_TEAM]->(t:TalkTurn) "
                "RETURN t.id AS turn, a.id AS agent, a.name AS name ORDER BY t.id")


def helper_questions(data, limit: int = 200) -> list:
    """For the talk chat, the newest `limit` AI helpers' questions to the team, oldest first, each `{"id", "at",
    "asked", "agent", "agent_name", "answer", "later"}`; `answer` is the counted Message sent to that agent in that
    turn (the `messages_sent` shape) or None: the earliest by `at`, a tie going to the lower id, the same on every
    laptop once the records are swapped. `later` is every other answer sent to it in that turn, in the same order
    (each with `by`, who gave it), never dropped. Read through `data`'s own read-only connection; a copy whose kinds lack the
    turn, the message or the link gives `[]`."""
    from . import research
    kinds = research._kinds_in_force(Path(data.root))
    if not (_kinds_allow(kinds) and ("Agent", KIND) in kinds.links.get("ASKED_TEAM", ())):
        return []
    who = {r["turn"]: r for r in data._read(lambda: data._rows(_HELPER_ASKS))}
    turns = [t for t in read_turns(data, 10 ** 6, helpers=True)[0] if t["kind"] == "helper" and t["id"] in who]
    sent = {}
    for m in messages_sent(data):
        if m["turn"] and m["agent"] == _str(who.get(m["turn"], {}).get("agent")):
            sent.setdefault(m["turn"], []).append(m)
    for found in sent.values():   # the earlier signed answer counts, a tie goes to the lower id; the rest are later answers
        found.sort(key=lambda m: (m["at"] or "", m["id"]))
    return [{"id": t["id"], "at": t["at"], "asked": t["asked"], "agent": _str(who[t["id"]]["agent"]),
             "agent_name": _str(who[t["id"]].get("name")) or _str(who[t["id"]]["agent"]),
             "answer": sent[t["id"]][0] if t["id"] in sent else None, "later": sent.get(t["id"], [])[1:]}
            for t in turns[-limit:]]


# ---- the links from a turn to what it led to ----------------------------------------------------

def _link_kinds_allow(kinds) -> bool:
    return (KIND in kinds.fields and ("Decided" in kinds.fields)
            and ((KIND, "Version") in kinds.links.get("LED_TO", ()))
            and (("Decided", KIND) in kinds.links.get("DECIDED_IN", ())))


def may_link(copy_dir) -> tuple[bool, str]:
    """Whether this copy's kinds and the laptop's helper slip allow `LED_TO` and `DECIDED_IN`: (True, "") or
    (False, the plain reason)."""
    from . import research
    copy = Path(copy_dir)
    kinds = research._kinds_in_force(copy)
    if not _link_kinds_allow(kinds):
        return False, NO_LINK_KINDS
    helper = _helper_name(copy)
    if helper is None:
        return False, NOT_UP
    from .copy import Copy, load_slipbook
    try:
        book, _ = load_slipbook(Copy.open(copy))
    except Exception:
        return False, NO_LINK_SLIP
    if not _slip_allows(book.current(helper), kinds, LINK_LINES):
        return False, NO_LINK_SLIP
    return True, ""


def record_link(copy_dir, link: str, from_id: str, to_id: str) -> bool:
    """Write `LED_TO` (a turn to a Version) or `DECIDED_IN` (a Decided to a turn) through the running gatekeeper
    as the laptop's helper. Both items must be in the graph with the right kinds. Returns True when the link
    is there now (made, or already there). Raises TalkRecordError with one plain line when it could not be
    written; writing again adds nothing."""
    from . import research
    copy = Path(copy_dir)
    wants = {"LED_TO": (KIND, "Version"), "DECIDED_IN": ("Decided", KIND)}
    if link not in wants:
        raise TalkRecordError(f"{link} is not a link a talk turn writes")
    for value in (from_id, to_id):
        if not isinstance(value, str) or not ITEM_ID.fullmatch(value):
            raise TalkRecordError("an id is not a valid id, so the link was not recorded")
    ok, why = may_link(copy)
    if not ok:
        raise TalkRecordError(why)
    try:
        found = research.read_items(copy, [from_id, to_id])
    except research.ResearchError as e:
        raise TalkRecordError(str(e)) from None
    if found.get(from_id, ("",))[0] != wants[link][0] or found.get(to_id, ("",))[0] != wants[link][1]:
        return False
    try:
        research._run(_Gate(copy), [research._link_step(link, from_id, to_id)], False, "link")
    except research.ResearchError as e:
        raise TalkRecordError(str(e)) from None
    return True


# ---- an AI helper's question to the team --------------------------------------------------------

def may_ask_team(copy_dir) -> tuple[bool, str]:
    """Whether this copy's kinds and the laptop's helper slip allow an AI helper's question to the team: (True,
    "") or (False, the plain reason). `ASKED_TEAM` is a link of its own, never `ASKED`."""
    from . import research
    copy = Path(copy_dir)
    kinds = research._kinds_in_force(copy)
    if not (_kinds_allow(kinds) and ("Agent", KIND) in kinds.links.get("ASKED_TEAM", ())):
        return False, NO_ASK_KINDS
    helper = _helper_name(copy)
    if helper is None:
        return False, NOT_UP
    from .copy import Copy, load_slipbook
    try:
        book, _ = load_slipbook(Copy.open(copy))
    except Exception:
        return False, NO_ASK_SLIP
    slip = book.current(helper)
    if not (_slip_allows(slip, kinds) and _slip_allows(slip, kinds, (ASKED_TEAM_LINE,))):
        return False, NO_ASK_SLIP
    return True, ""


def record_helper_question(copy_dir, agent_id: str, words: str, session: str | None = None) -> str:
    """An AI helper asks the team: record a `TalkTurn` of kind `helper` (`asked` = the words, cleaned and cut as a
    person's question is; `by` = the agent's name; `at` now, UTC; no answer) and `ASKED_TEAM` from the Agent to
    it, through the running gatekeeper as the laptop's helper. Returns the new turn's id; raises TalkRecordError
    with one plain line, writing nothing, when the agent is not in the graph or the kinds or the slip lack the
    link. `session` is the caller's own label for the call and is not recorded. Answering is not done here."""
    from datetime import datetime, timezone
    from . import research
    copy = Path(copy_dir)
    if not isinstance(agent_id, str) or not ITEM_ID.fullmatch(agent_id):
        raise TalkRecordError("the agent's id is not a valid id, so the question was not recorded")
    name = client.copy_name(copy)
    if name is None:
        raise TalkRecordError(f"{copy} is not a copy folder")
    ok, why = may_ask_team(copy)
    if not ok:
        raise TalkRecordError(why)
    try:
        found = research.read_items(copy, [agent_id])
    except research.ResearchError as e:
        raise TalkRecordError(str(e)) from None
    if found.get(agent_id, ("",))[0] != "Agent":
        raise TalkRecordError(f"{agent_id} is not an AI helper in the plan, so the question was not recorded")
    turn = {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "by": found[agent_id][1][:BY_MAX],
            "asked": words, "answered": False, "sentences": [], "rests_on": [], "drafted": "", "version": ""}
    try:
        fields = fields_of(turn, "helper")
    except TalkRecordError as e:
        raise TalkRecordError(str(e).replace("the turn was not recorded", "the question was not recorded")) from None
    ctx = _Gate(copy)
    try:
        answer = ctx.gate.call({"op": "ping"})
    except hooks.Abandon:
        raise TalkRecordError(f"{DISPLAY_NAME} was asked but did not answer in time; nothing was recorded") from None  # stand-in words (picks page)
    if ctx.gate.down or answer is None or not answer.get("ok"):
        raise TalkRecordError(NOT_UP)
    tid = turn_id(name)
    sent = {k: v for k, v in fields.items() if k != "at"}
    steps = [("turn", {"action": "add_item", "kind": KIND, "item_id": tid, "fields": sent}),
             research._link_step("ASKED_TEAM", agent_id, tid)]
    try:
        research._run(ctx, steps, True, "question")
    except research.ResearchError as e:
        raise TalkRecordError(str(e)) from None
    return tid


# ---- the shelf's reports, as Talk reads them (docs/research-shelf.md, docs/talk.md "Research in Talk") ------------

_SHELF_LINKS = (("ASKED_IN", "ResearchReport", KIND), ("ASKED_IN", "ResearchRun", KIND),
                ("FOLLOWS_UP", "ResearchReport", "ResearchReport"), ("WRITES_UP", "ReportWriting", "ResearchReport"),
                ("REPORTS_ON", "ResearchReport", "ResearchRun"))
_REPORTS = ("MATCH (r:ResearchReport) OPTIONAL MATCH (w:ReportWriting)-[:WRITES_UP]->(r) "
            "RETURN r.id AS id, r.at AS at, r.text AS text, w.title AS title, w.short AS short ORDER BY r.at, r.id")
_REPORT_UNWRITTEN = ("MATCH (s:ReportSection {heading: $h})-[:PART_OF]->(:ReportWriting)-[:WRITES_UP]->(r:ResearchReport) "
                     "RETURN DISTINCT r.id AS report")
_REPORT_TURN = "MATCH (r:ResearchReport)-[:ASKED_IN]->(t:TalkTurn) RETURN r.id AS report, t.id AS turn ORDER BY r.id"
_REPORT_FOLLOWS = "MATCH (r:ResearchReport)-[:FOLLOWS_UP]->(p:ResearchReport) RETURN r.id AS report, p.id AS parent ORDER BY r.id"
_REPORT_RUN = "MATCH (r:ResearchReport)-[:REPORTS_ON]->(u:ResearchRun) RETURN r.id AS report, u.id AS run ORDER BY r.id"
_RUN_TURN = "MATCH (u:ResearchRun)-[:ASKED_IN]->(t:TalkTurn) RETURN u.id AS run, u.at AS at, t.id AS turn ORDER BY u.at, u.id"
_QUOTES = ("MATCH (q:Quote)-[:QUOTED_IN]->(t:TalkTurn) RETURN q.id AS id, q.by AS by, q.text AS text, q.words AS words, "
           "t.id AS turn ORDER BY q.id")


def shelf_kinds_allow(kinds) -> bool:
    """Whether this copy's kinds hold the shelf's reports and their links to a talk turn."""
    return (all(k in kinds.fields for k in ("ResearchReport", "ReportWriting", "ResearchRun", "Quote"))
            and all((a, b) in kinds.links.get(link, ()) for link, a, b in _SHELF_LINKS))


def _day_title(at: str) -> str:
    """`Research of 9 December`, the title of a report written before the shelf (docs/research-shelf.md)."""
    try:
        d = datetime.strptime(at or "", "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return "Research"
    return f"Research of {d.day} {d.strftime('%B')}"


def read_research(data) -> dict:
    """What Talk reads of the shelf: `{"reports": [{"id", "at", "title", "short", "turn", "follows_up", "run", "unwritten"}], "runs":
    [{"id", "at", "turn", "report"}]}`, oldest first. `turn` is the talk turn the report or run was `ASKED_IN` ("" when it
    was started from the crew button), `follows_up` the report it `FOLLOWS_UP` ("" when none), `report` the run's report
    ("" while it runs). Only runs asked in a turn are listed. A copy whose kinds lack the shelf gives the same shape, empty."""
    from . import research
    empty = {"reports": [], "runs": []}
    if not shelf_kinds_allow(research._kinds_in_force(Path(data.root))):
        return empty
    rows = lambda q: data._read(lambda: data._rows(q))   # noqa: E731
    turn_of = {r["report"]: _str(r["turn"]) for r in rows(_REPORT_TURN)}
    parent_of = {r["report"]: _str(r["parent"]) for r in rows(_REPORT_FOLLOWS)}
    report_of = {}
    for r in rows(_REPORT_RUN):
        report_of.setdefault(r["run"], r["report"])
    unwritten = {r["report"] for r in data._read(lambda: data._rows(_REPORT_UNWRITTEN, {"h": research.UNWRITTEN_HEADING}))}
    reports = []
    for r in rows(_REPORTS):
        reports.append({"id": r["id"], "at": _str(r["at"]), "title": _str(r["title"]) or _day_title(_str(r["at"])),
                        "short": _str(r["short"]) or _str(r["text"]), "turn": turn_of.get(r["id"], ""),
                        "follows_up": parent_of.get(r["id"], ""), "run": next((u for u, rep in report_of.items() if rep == r["id"]), ""),
                        "unwritten": r["id"] in unwritten})
    runs = [{"id": r["run"], "at": _str(r["at"]), "turn": _str(r["turn"]), "report": report_of.get(r["run"], "")}
            for r in rows(_RUN_TURN)]
    return {"reports": reports, "runs": runs}


def read_quotes(data) -> dict:
    """`{turn id: {"id", "by", "text", "words"}}`: the passage a person quoted into each talk turn (the first, when
    several); empty for a copy whose kinds lack `Quote`."""
    from . import research
    kinds = research._kinds_in_force(Path(data.root))
    if "Quote" not in kinds.fields or ("Quote", KIND) not in kinds.links.get("QUOTED_IN", ()):
        return {}
    out = {}
    for r in data._read(lambda: data._rows(_QUOTES)):
        out.setdefault(r["turn"], {"id": r["id"], "by": _str(r["by"]), "text": _str(r["text"]), "words": _str(r["words"])})
    return out
