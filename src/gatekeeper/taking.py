"""Taking work: which laptops are taking work now, so each runner hands out the plan's open parts among them
(docs/kinds.md, "Taking work").

A laptop says it is taking work with a `Taking` item (`at`, `until`, `helpers`, `free`) and a `TAKES` link from its own Agent (the talk box's),
written through the running gatekeeper by the laptop's helper, the way `handout.record` writes a Handout. A running runner
writes one when it starts and a fresh one every `EVERY_SECONDS`, each saying "until now plus `FOR_SECONDS`" (the caller keeps
it no later than the run's stop time); when it stops it writes one whose `until` is now, which ends it. `helpers` is how many
helpers the run may run at once and `free` how many of those slots are free now (both digits as text); another laptop leaves this
one out while `free` is 0, or, for a record that has no `free`, while the parts its Agents hold number at least `helpers`. A laptop
counts as taking work while its newest `Taking`'s `until` is later than now, so a crashed runner stops counting once its last
`until` passes. Records only add, so the newest per laptop (by `at`, which the gatekeeper sets; of two with the same `at` the
earlier `until` wins, as an ending record's `until` is its writing time; then the larger item id) is the one that counts.
No sign-in, token, key or path is ever in a `Taking`.

This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES` from here
(tests/test_fast_hooks.py). Everything else is imported inside the functions that need it."""

import re
import secrets
from datetime import datetime, timezone
from pathlib import Path

KIND = "Taking"
FIELDS = ("at", "until", "helpers", "free")
LINK = "TAKES"

# the slip lines the laptop's helper needs to record that it is taking work
SLIP_LINES = (
    f"add {KIND} ({', '.join(FIELDS)})",
    f"link Agent {LINK} {KIND}")

EVERY_SECONDS = 300  # a running runner refreshes at most this often
FOR_SECONDS = 900    # each refresh says "taking work until now + 15 minutes" (the caller caps it at the run's stop time)

NO_KINDS = "This copy's kinds have no taking-work records yet; ./start offers the upgrade."  # stand-in words (picks page)
NO_SLIP = "This laptop's helper slip does not allow taking work yet; ./start offers a newer one."  # stand-in words (picks page)
NOT_UP = "The gatekeeper is not running, so nothing was recorded."  # stand-in words (picks page)
BAD_UNTIL = "The time must be UTC text like 2026-12-08T17:00:00Z, so nothing was recorded."  # stand-in words (picks page)
BAD_HELPERS = "The number of helpers must be digits, so nothing was recorded."  # stand-in words (picks page)
BAD_FREE = "The number of free helper slots must be digits, so nothing was recorded."  # stand-in words (picks page)

_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")

NEWEST = ("MATCH (a:Agent)-[:TAKES]->(t:Taking) RETURN a.id AS agent, t.id AS id, t.at AS at, t.until AS until, "
          "t.helpers AS helpers, t.free AS free")


class TakingError(Exception):
    """A plain reason taking work cannot be recorded."""


def _parse(value):
    """A timezone-aware UTC datetime from `2026-12-08T17:00:00Z` text, or None."""
    if not isinstance(value, str) or not _TIME.fullmatch(value):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _kinds_allow(kinds) -> bool:
    return (KIND in kinds.fields and set(FIELDS) <= set(kinds.fields[KIND])
            and (("Agent", KIND) in kinds.links.get(LINK, ())))


def may_record(copy_dir) -> tuple[bool, str]:
    """Whether this copy's kinds and the laptop's helper slip allow recording that the laptop is taking work: (True, "")
    or (False, the plain reason)."""
    from . import research, slips, talkrecords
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
    slip = book.current(helper)
    if slip is None:
        return False, NO_SLIP
    held = {g.line() for g in slip.grants}
    try:
        if all(slips.parse_grant(line, kinds).line() in held for line in SLIP_LINES):
            return True, ""
    except ValueError:
        pass
    return False, NO_SLIP


def _digits(value):
    """The digits text of a whole number or of digits as text, or None."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        value = str(value)
    return value if isinstance(value, str) and re.fullmatch(r"\d{1,3}", value) else None


def record(copy_dir, until: str, helpers, free) -> str:
    """Record that this laptop is taking work until `until` (UTC text like `2026-12-08T17:00:00Z`; a time already past
    ends it) with `helpers` helpers at once and `free` of those slots free now (each a whole number, or its digits as text): a `Taking` item and its `TAKES` link from the laptop's own Agent, through the running gatekeeper as the
    laptop's helper. Returns the item's id; raises TakingError, one plain line, with nothing recorded when `up` is not
    running, the kinds have no Taking, the slip lacks the lines, `until` is not that form or `helpers` or `free` is not digits."""
    from . import actions, client, decided, hooks, research, talkrecords
    copy = Path(copy_dir)
    if _parse(until) is None:
        raise TakingError(BAD_UNTIL)
    helpers, free = _digits(helpers), _digits(free)
    if helpers is None:
        raise TakingError(BAD_HELPERS)
    if free is None:
        raise TakingError(BAD_FREE)
    name = client.copy_name(copy)
    if name is None:
        raise TakingError(f"{copy} is not a copy folder")
    if not _kinds_allow(research._kinds_in_force(copy)):
        raise TakingError(NO_KINDS)
    ctx = talkrecords._Gate(copy)
    try:
        answer = ctx.gate.call({"op": "ping"})
    except hooks.Abandon:
        raise TakingError("the gatekeeper was asked but did not answer in time; nothing was recorded") from None  # stand-in words (picks page)
    if ctx.gate.down or answer is None or not answer.get("ok"):
        raise TakingError(NOT_UP)
    ok, reason = may_record(copy)
    if not ok:
        raise TakingError(reason)
    try:
        agent = decided.talkbox_agent(copy)
    except decided.DecidedError as e:
        raise TakingError(str(e)) from None
    tid = f"{actions.id_prefix(KIND, name)}{secrets.token_hex(8)}"
    steps = [("taking", {"action": "add_item", "kind": KIND, "item_id": tid, "fields": {"until": until, "helpers": helpers, "free": free}}),
             research._link_step(LINK, agent, tid)]
    try:
        research._run(ctx, steps, True, "taking record")
    except research.ResearchError as e:
        raise TakingError(str(e)) from None
    return tid


def _count(value) -> int | None:
    """A helper count from the digits text, or None."""
    return int(value) if isinstance(value, str) and re.fullmatch(r"\d{1,3}", value) else None


def _is_newer(a: dict, b: dict) -> bool:
    """Whether record `a` of one laptop beats `b`: the later `at`; at the same `at` the earlier `until` (an ending record's
    `until` is its writing time); then the larger item id."""
    if a["at"] != b["at"]:
        return a["at"] > b["at"]
    if a["until"] != b["until"]:
        return a["until"] < b["until"]
    return a["id"] > b["id"]


def newest(data) -> list[dict]:
    """The newest `Taking` of each laptop, `[{"copy", "until", "at", "helpers", "free"}]` in the order of copy name (`_is_newer`
    says which is newest; `helpers` and `free` are ints, or None for a record that has none). The laptop is the copy that made the
    Agent (`decided.laptop_of`). A copy whose kinds have no `Taking` gives []. Reads only."""
    if not _kinds_allow(data.kinds):
        return []
    from . import decided

    def ask():
        best: dict[str, dict] = {}
        for r in data._rows(NEWEST):
            copy = decided.laptop_of(r["agent"])
            if copy is None:
                continue
            row = {"id": r["id"], "at": r["at"] if isinstance(r["at"], str) else "",
                   "until": r["until"] if isinstance(r["until"], str) else "", "helpers": _count(r.get("helpers")),
                   "free": _count(r.get("free"))}
            if copy not in best or _is_newer(row, best[copy]):
                best[copy] = row
        return [{"copy": c, "until": best[c]["until"], "at": best[c]["at"], "helpers": best[c]["helpers"],
                 "free": best[c]["free"]}
                for c in sorted(best)]
    return data._read(ask)


def live(rows, now: datetime) -> list[str]:
    """The sorted copy names whose newest row's `until` is later than `now` (a timezone-aware UTC time); a row with a bad
    `until` does not count."""
    out = set()
    for row in rows:
        until = _parse(row.get("until"))
        if until is not None and until > now:
            out.add(row["copy"])
    return sorted(out)
