"""Design rounds (docs/pins.md, switch `pins_options`): a pin that asks for options starts a round, the helper whose task
serves the pin's part makes three or four clearly different versions as real changes to the team's own code, and a person
picks one or mixes them in words. This module holds the records and the reads: the kind and link names, the limits, the slip
lines, the writes and what the page reads back. A round, a version, the helper's advice and a person's pick are helpers'
records, written through the running gatekeeper as the laptop's one helper identity, the way `pins.record_pin` writes a Pin;
never a person's signature. Every value is kept as text (`count` and `n` as digits, `files` as the JSON text of a list).

A round's state is read, never written: `waiting` (no advice yet), `ready` (advice in, no pick), `picked` (a pick; the newest
by `at`, then id, is in force), and `unowned` is `waiting` with no helper to own it.

This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES` from here
(tests/test_fast_hooks.py). Everything else is imported inside the functions that need it."""

import functools
import json
import re
import secrets
from pathlib import Path

from . import pins

ROUND, VERSION, ADVICE, PICK = "DesignRound", "DesignVersion", "DesignAdvice", "DesignPick"
ROUND_FIELDS = ("at", "by", "count")
VERSION_FIELDS = ("at", "by", "n", "title", "branch", "base", "commit", "files")
ADVICE_FIELDS = ("at", "by", "n", "why")
PICK_FIELDS = ("at", "by", "n", "words", "message")

SWITCH = "pins_options"
SOURCE = "design-version"
COUNT_DEFAULT, COUNT_MIN, COUNT_MAX = 4, 3, 4
TITLE_MAX = 120
BRANCH_MAX = 200
WHY_MAX = 300
WORDS_MAX = pins.WORDS_MAX
FILES_MAX = 50
FILE_MAX = 300
STATES = ("waiting", "unowned", "ready", "picked")
OPTION_WORDS = ("show me options", "options", "show options", "give me options")
LOOK_WORDS = ("look", "looks", "ugly", "design", "layout", "colour", "color", "spacing", "font", "style", "cramped",
              "cluttered", "align", "prettier")

_GIT_ID = re.compile(r"[0-9a-f]{40}")
_BRANCH = re.compile(r"[A-Za-z0-9._/-]+")
_ASKED = re.compile(r"(?<!\w)(?:" + "|".join(r"\s+".join(map(re.escape, p.split())) for p in OPTION_WORDS) + r")(?!\w)",
                    re.IGNORECASE)

# the slip lines the laptop's helper needs to record design rounds, their versions, the advice and the picks
SLIP_LINES = (
    f"add {ROUND} ({', '.join(ROUND_FIELDS)})",
    f"add {VERSION} ({', '.join(VERSION_FIELDS)})",
    f"add {ADVICE} ({', '.join(ADVICE_FIELDS)})",
    f"add {PICK} ({', '.join(PICK_FIELDS)})",
    f"link {ROUND} ROUND_ON Pin",
    f"link {ROUND} ROUND_FOR Agent",
    f"link {ROUND} ROUND_AFTER {VERSION}",
    f"link {VERSION} VERSION_OF {ROUND}",
    f"link {VERSION} SHOWN_AS Picture",
    f"link Agent MADE_VERSION {VERSION}",
    f"link {ADVICE} ADVICE_OF {ROUND}",
    f"link Agent ADVISED {ADVICE}",
    f"link {PICK} PICK_IN {ROUND}")

_FIELDS = {ROUND: ROUND_FIELDS, VERSION: VERSION_FIELDS, ADVICE: ADVICE_FIELDS, PICK: PICK_FIELDS}
_LINKS = {"ROUND_ON": {(ROUND, "Pin")}, "ROUND_FOR": {(ROUND, "Agent")}, "ROUND_AFTER": {(ROUND, VERSION)},
          "VERSION_OF": {(VERSION, ROUND)}, "SHOWN_AS": {(VERSION, "Picture")}, "MADE_VERSION": {("Agent", VERSION)},
          "ADVICE_OF": {(ADVICE, ROUND)}, "ADVISED": {("Agent", ADVICE)}, "PICK_IN": {(PICK, ROUND)}}

NO_KINDS = "This copy's kinds have no design options yet; ./start offers the upgrade."  # stand-in words (picks page)
NO_SLIP = "This laptop's helper slip does not allow design options yet; ./start offers a newer one."  # stand-in words (picks page)
NOT_UP = pins.NOT_UP


class DesignError(Exception):
    """A plain one-line reason a design record cannot be made; nothing was recorded."""


# ---- ids --------------------------------------------------------------------------------------

def _new_id(kind: str, copy_name: str) -> str:
    from . import actions
    return f"{actions.id_prefix(kind, copy_name)}{secrets.token_hex(8)}"


def round_id(copy_name: str) -> str:
    """A new round's id: `designround-<copy>-<16 random hex>`."""
    return _new_id(ROUND, copy_name)


def version_id(copy_name: str) -> str:
    """A new version's id: `designversion-<copy>-<16 random hex>`."""
    return _new_id(VERSION, copy_name)


def advice_id(copy_name: str) -> str:
    """A new advice's id: `designadvice-<copy>-<16 random hex>`."""
    return _new_id(ADVICE, copy_name)


def pick_id(copy_name: str) -> str:
    """A new pick's id: `designpick-<copy>-<16 random hex>`."""
    return _new_id(PICK, copy_name)


# ---- the switch, what the kinds and the slip allow, what a pin asks ------------------------------

def switched_on(copy_dir) -> bool:
    """Whether design options are on: `pins` and `pins_options` both on."""
    from . import switches
    return switches.is_on("pins", copy_dir) and switches.is_on(SWITCH, copy_dir)


def _kinds_allow(kinds) -> bool:
    return (all(k in kinds.fields and set(f) <= set(kinds.fields[k]) for k, f in _FIELDS.items())
            and all(pair in kinds.links.get(link, ()) for link, pairs in _LINKS.items() for pair in pairs))


def may_record(copy_dir) -> tuple[bool, str]:
    """Whether this copy's kinds and the laptop's helper slip allow recording design rounds: (True, "") or (False, the
    plain reason)."""
    from . import research, talkrecords
    from .copy import Copy, load_slipbook
    copy = Path(copy_dir)
    kinds = research._kinds_in_force(copy)
    if not _kinds_allow(kinds):
        return False, NO_KINDS
    helper = talkrecords._helper_name(copy)
    if helper is None:
        return False, NOT_UP
    try:
        book, _ = load_slipbook(Copy.open(copy))
    except Exception:
        return False, NO_SLIP
    if not talkrecords._slip_allows(book.current(helper), kinds, SLIP_LINES):
        return False, NO_SLIP
    return True, ""


def wants_options(words, asked) -> bool:
    """Whether a pin asks for options: `asked` is True, or `words` holds one of `OPTION_WORDS` as whole words (any case)."""
    if asked is True:
        return True
    return isinstance(words, str) and _ASKED.search(words) is not None


# ---- checks on what is given -------------------------------------------------------------------

def _plain(fn):
    """Make a `PinsError` from the shared checks a `DesignError`, the same line."""
    @functools.wraps(fn)
    def run(*args, **kw):
        try:
            return fn(*args, **kw)
        except pins.PinsError as e:
            raise DesignError(str(e)) from None
    return run


def _whole_n(value, what: str, low: int = 1, high: int = 999_999) -> int:
    if isinstance(value, str) and re.fullmatch(r"\d{1,9}", value):
        value = int(value)
    if not isinstance(value, int) or isinstance(value, bool) or value < low or value > high:
        raise DesignError(f"the {what} is not a whole number from {low} to {high}, so nothing was recorded")
    return value


def _git_id(value, what: str) -> str:
    if not isinstance(value, str) or not _GIT_ID.fullmatch(value):
        raise DesignError(f"the {what} is not a 40-character git id, so nothing was recorded")
    return value


def _files(value) -> str:
    """The changed paths as the JSON text of a list: a list of text, or the JSON text of one."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise DesignError("the changed files are not a list, so nothing was recorded") from None
    if not isinstance(value, (list, tuple)):
        raise DesignError("the changed files are not a list, so nothing was recorded")
    if len(value) > FILES_MAX:
        raise DesignError(f"the changed files number {len(value)}, more than the {FILES_MAX} allowed, so nothing was recorded")
    paths = []
    for path in value:
        if not isinstance(path, str) or not path.strip():
            raise DesignError("a changed file's path is not text, so nothing was recorded")
        if len(path) > FILE_MAX or pins._BAD_CHAR.search(path):
            raise DesignError(f"a changed file's path is longer than {FILE_MAX} characters or holds a character that cannot be "
                              "kept, so nothing was recorded")
        paths.append(path)
    return json.dumps(paths, ensure_ascii=False, separators=(",", ":"))


def _ask(copy: Path, statement: str, params: dict) -> list[dict]:
    """Rows of one read-only question about the copy's graph (the way `research.read_items` reads)."""
    from . import research, sorting
    from .pagedata import PageDataError, ReadOnlyConnection
    try:
        conn = ReadOnlyConnection(copy / "graph")
    except PageDataError as e:
        raise DesignError(f"the graph could not be read ({e}), so nothing was recorded") from None
    try:
        return sorting.run(conn, statement, params)
    finally:
        conn.close()


_NAMES = {"Agent": "an AI helper in the plan", "Pin": "a pin", "Picture": "a picture", ROUND: "a design round",
          VERSION: "a design version", "Message": "a message"}


def _kinds_of(copy: Path, wanted: list[tuple[str, str]]) -> None:
    """Check that every `(id, kind)` in `wanted` is an item of that kind in the graph. Raises DesignError."""
    from . import research
    try:
        found = research.read_items(copy, [item for item, _ in wanted])
    except research.ResearchError as e:
        raise DesignError(str(e)) from None
    for item, kind in wanted:
        if found.get(item, ("",))[0] != kind:
            raise DesignError(f"{item} is not {_NAMES.get(kind, 'a ' + kind)}, so nothing was recorded")


def _ready(copy: Path):
    """The copy's name and the gate, after the checks every write makes: a copy folder, the kinds, `up` answering and
    the slip. Raises DesignError."""
    from . import client, hooks, research, talkrecords
    name = client.copy_name(copy)
    if name is None:
        raise DesignError(f"{copy} is not a copy folder")
    if not _kinds_allow(research._kinds_in_force(copy)):
        raise DesignError(NO_KINDS)
    ctx = talkrecords._Gate(copy)
    try:
        answer = ctx.gate.call({"op": "ping"})
    except hooks.Abandon:
        raise DesignError("All-Nighter was asked but did not answer in time; nothing was recorded") from None  # stand-in words (picks page)
    if ctx.gate.down or answer is None or not answer.get("ok"):
        raise DesignError(NOT_UP)
    ok, why = may_record(copy)
    if not ok:
        raise DesignError(why)
    return name, ctx


def _write(copy: Path, ctx, steps, label: str) -> None:
    from . import research
    try:
        research._run(ctx, steps, True, label)
    except research.ResearchError as e:
        raise DesignError(str(e)) from None


def _link(link, a, b):
    from . import research
    return research._link_step(link, a, b)


# ---- recording ---------------------------------------------------------------------------------

@_plain
def start_round(copy_dir, *, pin, by, owner=None, after=None, count=COUNT_DEFAULT) -> str:
    """Record a design round for a pin: a `DesignRound` item `ROUND_ON` the pin, `ROUND_FOR` the owner helper when `owner`
    is given and `ROUND_AFTER` the version the pin was pinned on when `after` is. `by` is the person who pinned, `count` the
    versions asked (`COUNT_MIN` to `COUNT_MAX`). A pin starts one round. Returns the round's id; raises DesignError, one plain
    line, with nothing recorded."""
    copy = Path(copy_dir)
    pin = pins._id(pin, "pin")
    owner = pins._id(owner, "helper") if owner else None
    after = pins._id(after, "version") if after else None
    fields = {"by": pins._text(by, "name of who pinned it", pins.BY_MAX),
              "count": str(_whole_n(count, "number of versions asked", COUNT_MIN, COUNT_MAX))}
    name, ctx = _ready(copy)
    _kinds_of(copy, [(pin, "Pin"), *([(owner, "Agent")] if owner else []), *([(after, VERSION)] if after else [])])
    if _ask(copy, "MATCH (r:DesignRound)-[:ROUND_ON]->(n:Pin {id: $id}) RETURN r.id AS id", {"id": pin}):
        raise DesignError("that pin already started a design round, so nothing was recorded")
    rid = round_id(name)
    steps = [("round", {"action": "add_item", "kind": ROUND, "item_id": rid, "fields": fields}),
             _link("ROUND_ON", rid, pin), *([_link("ROUND_FOR", rid, owner)] if owner else []),
             *([_link("ROUND_AFTER", rid, after)] if after else [])]
    _write(copy, ctx, steps, "design round")
    return rid


@_plain
def record_version(copy_dir, *, round, agent, n, title, branch, base, commit, files, picture=None) -> str:
    """Record one version of a round, made by the helper `agent`: a `DesignVersion` item `VERSION_OF` the round and
    `MADE_VERSION` from the agent, `SHOWN_AS` the picture when `picture` is given (a Picture of source `design-version`).
    `n` is the version's number (1 up, one version per number in a round), `title` 1 to `TITLE_MAX` characters, `branch` the
    scratch branch's name, `base` and `commit` 40-hex git ids and `files` the changed paths (a list, or its JSON text; at most
    `FILES_MAX`, each at most `FILE_MAX` characters). Returns the version's id; raises DesignError, one plain line, with
    nothing recorded."""
    copy = Path(copy_dir)
    round = pins._id(round, "round")
    agent = pins._id(agent, "helper")
    picture = pins._id(picture, "picture") if picture else None
    number = _whole_n(n, "version's number")
    if not isinstance(branch, str) or not branch or len(branch) > BRANCH_MAX or not _BRANCH.fullmatch(branch):
        raise DesignError(f"the branch's name is empty, longer than {BRANCH_MAX} characters or holds a character a branch name "
                          "does not, so nothing was recorded")
    fields = {"by": agent, "n": str(number), "title": pins._text(title, "title", TITLE_MAX), "branch": branch,
              "base": _git_id(base, "base"), "commit": _git_id(commit, "commit"), "files": _files(files)}
    name, ctx = _ready(copy)
    _kinds_of(copy, [(round, ROUND), (agent, "Agent"), *([(picture, "Picture")] if picture else [])])
    if picture:
        found = _ask(copy, "MATCH (p:Picture {id: $id}) RETURN p.source AS source", {"id": picture})
        if not found or found[0]["source"] != SOURCE:
            raise DesignError(f"{picture} is not a picture of a design version, so nothing was recorded")
    taken = _ask(copy, "MATCH (v:DesignVersion)-[:VERSION_OF]->(r:DesignRound {id: $id}) RETURN v.n AS n", {"id": round})
    if str(number) in {t["n"] for t in taken}:
        raise DesignError(f"version {number} of that round is already recorded, so nothing was recorded")
    vid = version_id(name)
    steps = [("version", {"action": "add_item", "kind": VERSION, "item_id": vid, "fields": fields}),
             _link("VERSION_OF", vid, round), _link("MADE_VERSION", agent, vid),
             *([_link("SHOWN_AS", vid, picture)] if picture else [])]
    _write(copy, ctx, steps, "design version")
    return vid


@_plain
def record_advice(copy_dir, *, round, agent, n, why) -> str:
    """Record the maker's advice for a round: a `DesignAdvice` item `ADVICE_OF` the round and `ADVISED` from the agent. `n` is
    the version it picks (one the round has) and `why` one line, 1 to `WHY_MAX` characters. Returns the advice's id; raises
    DesignError, one plain line, with nothing recorded."""
    copy = Path(copy_dir)
    round, agent = pins._id(round, "round"), pins._id(agent, "helper")
    number = _whole_n(n, "version picked")
    fields = {"by": agent, "n": str(number), "why": pins._text(why, "line of why", WHY_MAX)}
    if "\n" in fields["why"]:
        raise DesignError("the line of why is more than one line, so nothing was recorded")
    name, ctx = _ready(copy)
    _kinds_of(copy, [(round, ROUND), (agent, "Agent")])
    have = _ask(copy, "MATCH (v:DesignVersion)-[:VERSION_OF]->(r:DesignRound {id: $id}) RETURN v.n AS n", {"id": round})
    if str(number) not in {h["n"] for h in have}:
        raise DesignError(f"version {number} is not one of that round's versions, so nothing was recorded")
    aid = advice_id(name)
    steps = [("advice", {"action": "add_item", "kind": ADVICE, "item_id": aid, "fields": fields}),
             _link("ADVICE_OF", aid, round), _link("ADVISED", agent, aid)]
    _write(copy, ctx, steps, "design advice")
    return aid


@_plain
def record_pick(copy_dir, *, round, by, n=None, words="", message="") -> str:
    """Record a person's pick in a round: a `DesignPick` item `PICK_IN` the round. `n` is the version picked (one the round
    has) or None for a mix in words; `words` the person's words (empty for a plain pick, else 1 to `WORDS_MAX` characters);
    at least one of the two. `message` is the id of the Talk message that carried the brief, or empty. The newest pick is in
    force. Returns the pick's id; raises DesignError, one plain line, with nothing recorded."""
    copy = Path(copy_dir)
    round = pins._id(round, "round")
    number = None if n is None or n == "" else _whole_n(n, "version picked")
    text = pins._text(words if words is not None else "", "words", WORDS_MAX, required=False)
    if number is None and not text:
        raise DesignError("a pick names a version or gives words, and this has neither, so nothing was recorded")
    message = pins._id(message, "message") if message else ""
    fields = {"by": pins._text(by, "name of who picked", pins.BY_MAX), "n": "" if number is None else str(number),
              "words": text, "message": message}
    name, ctx = _ready(copy)
    _kinds_of(copy, [(round, ROUND), *([(message, "Message")] if message else [])])
    if number is not None:
        have = _ask(copy, "MATCH (v:DesignVersion)-[:VERSION_OF]->(r:DesignRound {id: $id}) RETURN v.n AS n", {"id": round})
        if str(number) not in {h["n"] for h in have}:
            raise DesignError(f"version {number} is not one of that round's versions, so nothing was recorded")
    pid = pick_id(name)
    steps = [("pick", {"action": "add_item", "kind": PICK, "item_id": pid, "fields": fields}), _link("PICK_IN", pid, round)]
    _write(copy, ctx, steps, "design pick")
    return pid


# ---- a pin starts a round ----------------------------------------------------------------------

_VERSION_OWNER = ("MATCH (v:DesignVersion {id: $id})-[:VERSION_OF]->(r:DesignRound)-[:ROUND_FOR]->(a:Agent) "
                  f"WHERE {{crew}} RETURN a.id AS owner")


def asks(copy_dir, body, picture_source) -> bool:
    """Whether a pin starts a design round: design options are on, and an explicit `options` (true or false) decides alone;
    with `options` absent a pin on a version's picture always starts one and any other pin starts one when its words ask."""
    if not switched_on(copy_dir):
        return False
    body = body if isinstance(body, dict) else {}
    options = body.get("options")
    if isinstance(options, bool):
        return options
    return picture_source == SOURCE or wants_options(body.get("words"), None)


def owner_for(data, picture_source, version_id, sent) -> str | None:
    """The helper that owns the round a pin starts: for a pin on a version's picture the helper that owned that version's round
    while it is still a helper in the plan, else the first of `sent` (the helpers the pin goes to), else None."""
    if picture_source == SOURCE and version_id:
        from . import sorting
        rows = data._read(lambda: data._rows(_VERSION_OWNER.replace("{crew}", sorting.NOT_CREW), {"id": version_id}))
        if rows:
            return rows[0]["owner"]
    return sent[0] if sent else None


def on_pin(copy_dir, data, person, pin_id, body, answer, picture_source="", version_id="") -> None:
    """Called by `pinwrites.make_pin` after a pin is recorded. `picture_source` and `version_id` (the version the picture
    shows, or empty) come from the picture's own read made before the pin was recorded. When the pin asks for a round
    (`asks`), records one: the owner is `owner_for` (which `make_pin` already added to the pin's helpers), `after` is the
    version. Sets `answer["round"]` to the round's id. A refusal sets `answer["round_error"]` to its line; the pin itself
    always stands."""
    if not asks(copy_dir, body, picture_source):
        return
    try:
        version = version_id if picture_source == SOURCE and version_id else None
        owner = owner_for(data, picture_source, version, answer.get("to") or [])
        answer["round"] = start_round(copy_dir, pin=pin_id, by=person, owner=owner, after=version)
    except DesignError as e:
        answer["round_error"] = str(e)
    except Exception:
        answer["round_error"] = "the design round could not be started, so nothing was recorded"  # stand-in words (picks page)


# ---- reading -----------------------------------------------------------------------------------

_PICTURES = ("MATCH (p:Picture) OPTIONAL MATCH (p)-[:OF]->(s:DemoStep) RETURN p.id AS id, p.hash AS hash, p.ext AS ext, "
             "p.width AS width, p.height AS height, p.source AS source, s.id AS step, s.title AS step_title ORDER BY p.id")
_ROUNDS = ("MATCH (r:DesignRound)-[:ROUND_ON]->(n:Pin)-[:PINNED_ON]->(p:Picture) RETURN r.id AS id, r.at AS at, r.by AS by, "
           "r.count AS count, n.id AS pin, n.n AS pin_n, n.words AS words, n.x AS x, n.y AS y, n.w AS w, n.h AS h, "
           "p.id AS picture ORDER BY r.id")
_ROUND_PARTS = ("MATCH (r:DesignRound)-[:ROUND_ON]->(n:Pin)-[:ABOUT]->(c:Choice) RETURN r.id AS owner, c.id AS part, "
                "c.title AS title ORDER BY c.id")
_OWNERS = ("MATCH (r:DesignRound)-[:ROUND_FOR]->(a:Agent) RETURN r.id AS round, a.id AS id, a.name AS name ORDER BY a.id")
_AFTER = "MATCH (r:DesignRound)-[:ROUND_AFTER]->(v:DesignVersion) RETURN r.id AS round, v.id AS version ORDER BY v.id"
_VERSIONS = ("MATCH (v:DesignVersion)-[:VERSION_OF]->(r:DesignRound) OPTIONAL MATCH (v)-[:SHOWN_AS]->(p:Picture) "
             "RETURN v.id AS id, r.id AS round, v.at AS at, v.by AS by, v.n AS n, v.title AS title, v.branch AS branch, "
             "v.base AS base, v.commit AS commit, v.files AS files, p.id AS picture ORDER BY v.id")
_ADVICE = ("MATCH (a:DesignAdvice)-[:ADVICE_OF]->(r:DesignRound) RETURN a.id AS id, r.id AS round, a.at AS at, a.by AS by, "
           "a.n AS n, a.why AS why ORDER BY a.id")
_PICKS = ("MATCH (k:DesignPick)-[:PICK_IN]->(r:DesignRound) RETURN k.id AS id, r.id AS round, k.at AS at, k.by AS by, "
          "k.n AS n, k.words AS words, k.message AS message ORDER BY k.id")


def _s(value) -> str:
    return value if isinstance(value, str) else ""


_SESSION_ID = re.compile(r"^(.*\S) [0-9a-f]{8}$")


def _labels(data, ids) -> dict:
    """`{helper id: name to show}` for the helpers `ids` names (the ones one read puts on the screen): a hook session's name
    is its folder and the first 8 characters of its session id (`hooks.agent_name`); the id is left off, and kept only when
    two of those helpers would then read the same (as the helpers screen shows the laptop only when two helpers share a name)."""
    return shown_names({h["id"]: _s(h.get("name")) or h["id"] for h in data.helpers()["helpers"] if h["id"] in ids})


def shown_names(names: dict) -> dict:
    """`{helper id: name to show}` for `{helper id: full name}`: the session id a hook session's name ends in is left off,
    and kept only where two of the helpers in `names` would then read the same. The one rule the Design screen and the
    Talk dock's news share."""
    bare = {i: (_SESSION_ID.match(n).group(1) if _SESSION_ID.match(n) else n) for i, n in names.items()}
    counts: dict[str, int] = {}
    for b in bare.values():
        counts[b] = counts.get(b, 0) + 1
    return {i: (bare[i] if counts[bare[i]] == 1 else n) for i, n in names.items()}


def _shown(data, rounds, owners) -> None:
    """Put `_labels` on the names of `rounds`' owners and of the `owners` map, in place, counting only the helpers they name."""
    ids = {r["owner"]["id"] for r in rounds if r.get("owner")} | {r["advice"]["by"] for r in rounds if r.get("advice")}
    ids |= {o["id"] for row in owners.values() for o in row}
    labels = _labels(data, ids)
    for r in rounds:
        if r.get("owner") and r["owner"]["id"] in labels:
            r["owner"]["name"] = labels[r["owner"]["id"]]
        if r.get("advice") and r["advice"].get("by") in labels:
            r["advice"]["who"] = labels[r["advice"]["by"]]
    for row in owners.values():
        for o in row:
            o["name"] = labels.get(o["id"], o["name"])


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _newest(rows) -> dict:
    """{round id: its newest row}: the newest `at`, then the id."""
    out: dict = {}
    for r in rows:
        if r["round"] not in out or (_s(r.get("at")), r["id"]) > (_s(out[r["round"]].get("at")), out[r["round"]]["id"]):
            out[r["round"]] = r
    return out


def _list(text) -> list[str]:
    try:
        found = json.loads(text) if isinstance(text, str) else []
    except ValueError:
        return []
    return [p for p in found if isinstance(p, str)] if isinstance(found, list) else []


def _rounds(copy: Path, data) -> list[dict]:
    from . import pinstate, research
    if not _kinds_allow(research._kinds_in_force(copy)):
        return []

    def ask():
        run = data._rows
        return {"pictures": run(_PICTURES), "rounds": run(_ROUNDS), "round_parts": run(_ROUND_PARTS), "owners": run(_OWNERS), "after": run(_AFTER),
                "versions": run(_VERSIONS), "advice": run(_ADVICE),
                "picks": run(_PICKS)}   # last: a version, advice or pick seen here has its round in the reads before it
    r = data._read(ask)

    def picture(p, here: bool) -> dict:
        h, ext = _s(p.get("hash")), _s(p.get("ext"))
        out = {"id": p["id"], "hash": h, "ext": ext, "url": f"/api/pictures/{h}.{ext}",
               "width": pinstate._num(p.get("width"), True), "height": pinstate._num(p.get("height"), True)}
        if here:
            out["here"] = pinstate._file_exists(copy, h, ext)
        return out

    pics = {p["id"]: p for p in r["pictures"]}
    parts = pinstate._parts(r["round_parts"])
    owners = {o["round"]: {"id": o["id"], "name": _s(o.get("name")) or o["id"]} for o in r["owners"]}
    after = {a["round"]: a["version"] for a in r["after"]}
    versions: dict[str, list] = {}
    for v in r["versions"]:
        p = pics.get(v.get("picture"))
        versions.setdefault(v["round"], []).append(
            {"id": v["id"], "n": _int(v.get("n")), "title": _s(v.get("title")), "branch": _s(v.get("branch")),
             "base": _s(v.get("base")), "commit": _s(v.get("commit")), "files": _list(v.get("files")), "at": _s(v.get("at")),
             "by": _s(v.get("by")), "picture": picture(p, True) if p else None})
    advice, picks = _newest(r["advice"]), _newest(r["picks"])

    out = []
    for x in r["rounds"]:
        rid = x["id"]
        p = pics.get(x["picture"])
        pinned = None
        if p:
            pinned = {**picture(p, False), "step": _s(p.get("step")), "step_title": _s(p.get("step_title")),
                      "source": _s(p.get("source"))}
        mine = sorted(versions.get(rid, []), key=lambda v: (v["n"] if v["n"] is not None else 0, v["id"]))
        a, k = advice.get(rid), picks.get(rid)
        owner = owners.get(rid)
        state = "picked" if k else "ready" if a and mine else "waiting" if owner else "unowned"
        out.append({"id": rid, "at": _s(x.get("at")), "by": _s(x.get("by")), "count": _int(x.get("count")), "state": state,
                    "pin": {"id": x["pin"], "n": _int(x.get("pin_n")), "words": _s(x.get("words")), "picture": x["picture"],
                            "x": pinstate._num(x.get("x")), "y": pinstate._num(x.get("y")), "w": pinstate._num(x.get("w")),
                            "h": pinstate._num(x.get("h"))},
                    "picture": pinned, "parts": parts.get(rid, []), "owner": owner, "after": after.get(rid, ""),
                    "versions": mine,
                    "advice": {"n": _int(a.get("n")), "why": _s(a.get("why")), "by": _s(a.get("by")), "at": _s(a.get("at"))} if a else None,
                    "pick": {"id": k["id"], "n": _int(k.get("n")), "words": _s(k.get("words")), "by": _s(k.get("by")),
                             "at": _s(k.get("at")), "message": _s(k.get("message"))} if k else None})
    out.sort(key=lambda x: (x["at"], x["id"]), reverse=True)
    return out


def read(copy_dir, data, person) -> dict:
    """`GET /api/design`: `{"switched_on", "can_record", "why", "rounds": [ROUND, ...], "owners": {part id: [{id, name}]}}`,
    newest round first (the round's shape is in docs/pins.md). `data` is the page server's `PageData`. A copy whose kinds have no design rounds yet answers
    with none."""
    copy = Path(copy_dir)
    can, why = may_record(copy)
    rounds, owners = _rounds(copy, data), _owners(data)
    _shown(data, rounds, owners)
    return {"switched_on": switched_on(copy), "can_record": can, "why": why, "rounds": rounds, "owners": owners}


def _owners(data) -> dict:
    """`{part id: [{"id", "name"}, ...]}`: for each live part of the plan, the helpers whose current task serves it
    (`pins.owners_of`); a part no helper serves is left out."""
    from . import handout
    helpers = data.helpers()["helpers"]
    live = handout._plan(data)
    names = {h["id"]: _s(h.get("name")) or h["id"] for h in helpers}
    out = {}
    for part in sorted(live):
        ids = pins.owners_of(helpers, live, [part])
        if ids:
            out[part] = [{"id": i, "name": names.get(i, i)} for i in ids]
    return out


def read_round(copy_dir, data, person, round_id) -> dict | None:
    """One round as `read` gives it, or None when there is no such round."""
    rounds = [r for r in _rounds(Path(copy_dir), data) if r["id"] == round_id]
    _shown(data, rounds, {})
    return rounds[0] if rounds else None
