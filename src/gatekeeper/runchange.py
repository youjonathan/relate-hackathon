"""Run changes: a person's change to one setting of tonight's run, said in Talk and kept as the team's record
(docs/kinds.md, "Run changes"). Behind the `orchestrator_decides` switch.

A change is a `RunChange` item (`at`, `setting`, `value`, `laptop`, `by`, `why`) and a `CHANGES_RUN` link from the laptop's
own Agent (the talk box's), written through the running gatekeeper by the laptop's helper, the way `taking.record` writes a
Taking. `at` is set by the gatekeeper. `value` is text and is checked strictly per setting (`check_value`). `laptop` is ""
for every laptop, else a copy name the plan knows. `by` is the person who asked: a run change always comes from a person.
A change counts for `LIFETIME_HOURS` after its `at` (`in_force`); per setting and laptop the newest `at` wins, then the
larger item id. `for_laptop` picks, for one laptop, the row of each setting that rules it. No sign-in, token, key or path is
ever in a `RunChange`.

This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES` from here
(tests/test_fast_hooks.py). Everything else is imported inside the functions that need it."""

import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

KIND = "RunChange"
FIELDS = ("at", "setting", "value", "laptop", "by", "why")
LINK = "CHANGES_RUN"

# the slip lines the laptop's helper needs to record a run change
SLIP_LINES = (
    f"add {KIND} ({', '.join(FIELDS)})",
    f"link Agent {LINK} {KIND}")

SETTINGS = ("until", "keep", "helpers", "codex", "test")
LIFETIME_HOURS = 24
CLOCK_SLACK_MINUTES = 5   # a change dated further ahead than this does not count yet (another laptop's clock)
BY_MAX = 100
WHY_MAX = 300
TEST_MAX = 500

NO_KINDS = "This copy's kinds have no run changes yet; ./start offers the upgrade."  # stand-in words (picks page)
NO_SLIP = "This laptop's helper slip does not allow run changes yet; ./start offers a newer one."  # stand-in words (picks page)
NOT_UP = "All-Nighter is not running, so nothing was recorded."  # stand-in words (picks page)
BAD_SETTING = "The setting must be until, keep, helpers, codex or test, so nothing was recorded."  # stand-in words (picks page)
BAD_UNTIL = "The stop time must be UTC text like 2026-12-11T14:00:00Z, so nothing was recorded."  # stand-in words (picks page)
BAD_KEEP = "What to keep free must be a whole percent from 0 to 90, so nothing was recorded."  # stand-in words (picks page)
BAD_HELPERS = "The number of helpers must be a whole number from 1 to 4, so nothing was recorded."  # stand-in words (picks page)
BAD_CODEX = "Codex must be on or off, so nothing was recorded."  # stand-in words (picks page)
BAD_TEST = "The test command must be text of at most 500 characters with no control characters, so nothing was recorded."  # stand-in words (picks page)
NO_ONE = "A run change needs the name of the person who asked, so nothing was recorded."  # stand-in words (picks page)

_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_BAD_CHAR = re.compile("[\x00-\x1f\x7f-\x9f\u200e\u200f\u2028-\u202e\u2066-\u2069]")   # control, C1, line/paragraph and bidirectional marks

ROWS = ("MATCH (a:Agent)-[:CHANGES_RUN]->(c:RunChange) RETURN a.id AS agent, c.id AS id, c.at AS at, "
        "c.setting AS setting, c.value AS value, c.laptop AS laptop, c.by AS by, c.why AS why")


class RunChangeError(Exception):
    """A plain reason a run change cannot be recorded."""


def _parse(value):
    """A timezone-aware UTC datetime from `2026-12-11T14:00:00Z` text, or None."""
    if not isinstance(value, str) or not _TIME.fullmatch(value):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def check_value(setting, value) -> str:
    """The value for `setting`, checked strictly (no trimming or rewriting): returned as given, or RunChangeError with one
    plain line."""
    if setting not in SETTINGS:
        raise RunChangeError(BAD_SETTING)
    if not isinstance(value, str):
        raise RunChangeError({"until": BAD_UNTIL, "keep": BAD_KEEP, "helpers": BAD_HELPERS,
                              "codex": BAD_CODEX, "test": BAD_TEST}[setting])
    if setting == "until":
        if _parse(value) is None:
            raise RunChangeError(BAD_UNTIL)
    elif setting == "keep":
        if not re.fullmatch(r"0|[1-9]\d?", value) or int(value) > 90:
            raise RunChangeError(BAD_KEEP)
    elif setting == "helpers":
        if value not in ("1", "2", "3", "4"):
            raise RunChangeError(BAD_HELPERS)
    elif setting == "codex":
        if value not in ("on", "off"):
            raise RunChangeError(BAD_CODEX)
    elif len(value) > TEST_MAX or _BAD_CHAR.search(value):
        raise RunChangeError(BAD_TEST)
    return value


def _line(value, what: str, limit: int, required: bool) -> str:
    if not isinstance(value, str):
        raise RunChangeError(f"the {what} is not text, so nothing was recorded")
    cleaned = value.strip()
    if _BAD_CHAR.search(cleaned):
        raise RunChangeError(f"the {what} holds a character that cannot be kept, so nothing was recorded")
    if required and not cleaned:
        raise RunChangeError(NO_ONE if what == "name of who asked" else f"the {what} is empty, so nothing was recorded")
    if len(cleaned) > limit:
        raise RunChangeError(f"the {what} is {len(cleaned)} characters, longer than the {limit} allowed, so nothing was recorded")
    return cleaned


def _kinds_allow(kinds) -> bool:
    return (KIND in kinds.fields and set(FIELDS) <= set(kinds.fields[KIND])
            and (("Agent", KIND) in kinds.links.get(LINK, ())))


def may_record(copy_dir) -> tuple[bool, str]:
    """Whether this copy's kinds and the laptop's helper slip allow recording a run change: (True, "") or (False, the plain
    reason)."""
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


def record(copy_dir, setting, value, laptop="", by="", why="") -> str:
    """Record a run change through the running gatekeeper as the laptop's helper: a `RunChange` item and its `CHANGES_RUN`
    link from the laptop's own Agent (the talk box's). `laptop` is "" for every laptop, else a copy name the plan knows; `by`
    is the person who asked (required); `why` is one plain line. Returns the item's id (`runchange-<copy>-<16 hex>`); raises
    RunChangeError, one plain line, with nothing recorded when the setting or value is not allowed, `by` or `why` is not
    fit, the laptop is not known, `up` is not running, the kinds have no RunChange or the slip lacks the lines."""
    from . import actions, client, decided, hooks, research, talkrecords
    from .pagedata import PageData, PageDataError
    copy = Path(copy_dir)
    value = check_value(setting, value)
    if not isinstance(laptop, str):
        raise RunChangeError("the laptop must be text, so nothing was recorded")
    by = _line(by, "name of who asked", BY_MAX, True)
    why = _line(why, "reason", WHY_MAX, False)
    name = client.copy_name(copy)
    if name is None:
        raise RunChangeError(f"{copy} is not a copy folder")
    if not _kinds_allow(research._kinds_in_force(copy)):
        raise RunChangeError(NO_KINDS)
    ctx = talkrecords._Gate(copy)
    try:
        answer = ctx.gate.call({"op": "ping"})
    except hooks.Abandon:
        raise RunChangeError("All-Nighter was asked but did not answer in time; nothing was recorded") from None  # stand-in words (picks page)
    if ctx.gate.down or answer is None or not answer.get("ok"):
        raise RunChangeError(NOT_UP)
    ok, reason = may_record(copy)
    if not ok:
        raise RunChangeError(reason)
    if laptop:
        try:
            data = PageData(copy)
            try:
                known = data.copies()
            finally:
                data.close()
        except PageDataError as e:
            raise RunChangeError(f"the plan could not be read ({e}), so nothing was recorded") from None
        names = {known.get("copy"), *(o.get("copy") for o in known.get("others", []))}
        if laptop not in names:
            raise RunChangeError(f"{laptop} is not a copy name the plan knows, so nothing was recorded.")  # stand-in words (picks page)
    try:
        agent = decided.talkbox_agent(copy)
    except decided.DecidedError as e:
        raise RunChangeError(str(e)) from None
    rid = f"{actions.id_prefix(KIND, name)}{secrets.token_hex(8)}"
    steps = [("runchange", {"action": "add_item", "kind": KIND, "item_id": rid,
                            "fields": {"setting": setting, "value": value, "laptop": laptop, "by": by, "why": why}}),
             research._link_step(LINK, agent, rid)]
    try:
        research._run(ctx, steps, True, "run change")
    except research.ResearchError as e:
        raise RunChangeError(str(e)) from None
    return rid


def _s(value) -> str:
    return value if isinstance(value, str) else ""


def read(data) -> list[dict]:
    """Every RunChange of the plan, `[{"id", "setting", "value", "laptop", "by", "why", "at", "agent"}]` in item id order. A
    copy whose kinds have no `RunChange` gives []. Reads only."""
    if not _kinds_allow(data.kinds):
        return []

    def ask():
        return [{"id": _s(r["id"]), "setting": _s(r.get("setting")), "value": _s(r.get("value")),
                 "laptop": _s(r.get("laptop")), "by": _s(r.get("by")), "why": _s(r.get("why")),
                 "at": _s(r.get("at")), "agent": _s(r.get("agent"))}
                for r in sorted(data._rows(ROWS), key=lambda r: _s(r["id"]))]
    return data._read(ask)


def _newer(a: dict, b: dict) -> bool:
    """Whether row `a` beats row `b`: the later `at`, then the larger id."""
    return (a["at"], a["id"]) > (b["at"], b["id"])


def written_by(row: dict, copy_name: str) -> bool:
    """Whether `row` is a change this copy wrote: the row is for this laptop, its own id is one this copy made (an add-only
    copy checks an item's id against the writing copy when the record arrives) and the Agent that links it is this copy's.
    The link itself is not checked on arrival, so the Agent alone proves nothing."""
    from . import actions
    return (bool(copy_name) and row.get("laptop") == copy_name and actions.is_own_id("RunChange", copy_name, str(row.get("id") or ""))
            and actions.is_own_id("Agent", copy_name, str(row.get("agent") or "")))


def in_force(rows, now: datetime, copy_name: str | None = None) -> dict:
    """{(setting, laptop): row} for the rows whose `at` is within `LIFETIME_HOURS` before `now` and not more than
    `CLOCK_SLACK_MINUTES` after it (a timezone-aware UTC time): per (setting, laptop) the newest `at` wins, then the larger
    id. A row with a bad `at`, a setting not in `SETTINGS`, or a value that fails `check_value` does not count. With
    `copy_name` a `test` row counts only when that copy wrote it (`written_by`), so another copy's row never hides it. Pure."""
    oldest, newest = now - timedelta(hours=LIFETIME_HOURS), now + timedelta(minutes=CLOCK_SLACK_MINUTES)
    best: dict[tuple, dict] = {}
    for row in rows:
        at = _parse(row.get("at"))
        if at is None or at <= oldest or at > newest or row.get("setting") not in SETTINGS:
            continue
        try:
            check_value(row["setting"], row.get("value"))
        except RunChangeError:
            continue
        if copy_name and row["setting"] == "test" and not written_by(row, copy_name):
            continue
        key = (row["setting"], row.get("laptop") or "")
        if key not in best or _newer(row, best[key]):
            best[key] = row
    return best


def for_laptop(forced: dict, copy_name: str) -> dict:
    """{setting: row} for one laptop from `in_force`'s answer: for each setting the laptop's own row if any, else the row for
    every laptop (laptop ""); when both exist the newer `at` wins (then the larger id), so a later change for every laptop
    overrides an earlier one for this laptop. The `test` setting is code that runs here, so only a row this copy wrote for
    itself counts (`written_by`), never a row for every laptop or one another copy wrote. Pure."""
    out = {}
    for setting in SETTINGS:
        if setting == "test":
            own = forced.get((setting, copy_name))
            if own is not None and written_by(own, copy_name):
                out[setting] = own
            continue
        own, every = forced.get((setting, copy_name)), forced.get((setting, ""))
        if own is not None and every is not None:
            out[setting] = own if _newer(own, every) else every
        elif own is not None or every is not None:
            out[setting] = own if own is not None else every
    return out
