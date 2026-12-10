"""What the research crew runs with when the `orchestrator_decides` switch is on (docs/crew.md, "When the orchestrator decides").

The orchestrator sets the minutes, the usage cap, the most rounds and the model itself and says what it chose; a person who
wants another value says so in Talk (`words`), and it is kept on this laptop only, because a crew run spends this laptop's
person's own Claude usage: `DIR/research/choices.json`, `{name: {"value", "by", "at"}}`, each holding for `LIFETIME_HOURS`.
The limits are the start route's own (`crewwrites.MINUTES`, `CAP_USD`, `ROUNDS`, `MODEL`).

This module imports nothing heavy at load; the functions import what they need."""

import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

SWITCH = "orchestrator_decides"
NAMES = ("minutes", "dollars", "rounds", "model")
LIFETIME_HOURS = 24
DEADLINE_MARGIN_MIN = 15   # the run ends this long before the event's deadline
MIN_MINUTES = 5            # the shortest a deadline makes a run
FILE = ("research", "choices.json")

_TIME = "%Y-%m-%dT%H:%M:%SZ"
_NUMBER = r"(\d+(?:\.\d+)?)"
_WORDS = (
    ("minutes", re.compile(r"research for " + _NUMBER + r" minutes?")),
    ("dollars", re.compile(r"research up to " + _NUMBER + r" dollars?")),
    ("rounds", re.compile(r"research for at most (\d+) rounds?")),
    ("model", re.compile(r"research with (\S+)")))

NOT_COPY = "This laptop has no copy folder to keep that in, so nothing was changed."  # stand-in words (picks page)


class ChoiceError(Exception):
    """A plain reason a choice cannot be kept."""


def is_on(copy_dir=None) -> bool:
    from . import switches
    return switches.is_on(SWITCH, copy_dir)


def _limits() -> dict:
    from . import crewwrites
    return {"minutes": crewwrites.MINUTES, "dollars": crewwrites.CAP_USD, "rounds": crewwrites.ROUNDS}


def _defaults() -> dict:
    from . import crew
    return {"minutes": crew.DEFAULT_MINUTES, "dollars": crew.DEFAULT_CAP_USD, "rounds": crew.DEFAULT_ROUNDS,
            "model": crew.DEFAULT_MODEL}


def _now(now) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    return now if now.tzinfo else now.replace(tzinfo=timezone.utc)


def _path(copy_dir) -> Path:
    return Path(copy_dir).joinpath(*FILE)


def _stamp(now: datetime) -> str:
    return now.astimezone(timezone.utc).strftime(_TIME)


def _parse(text):
    try:
        return datetime.strptime(text, _TIME).replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _kept(copy_dir) -> dict:
    try:
        found = json.loads(_path(copy_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _check(name, value):
    """The value for `name` checked against the route's limits: a number (whole for rounds) or the model text; ChoiceError
    with one plain line otherwise."""
    from . import crew, crewwrites
    if name == "model":
        if not isinstance(value, str) or (value != crew.DEFAULT_MODEL and not crewwrites.MODEL.fullmatch(value)):
            raise ChoiceError("The model must be sonnet, opus, haiku or a full model name that starts with claude-.")  # stand-in words (picks page)
        return value
    if name not in _limits():
        raise ChoiceError("Only the minutes, the dollars, the rounds and the model can be changed.")  # stand-in words (picks page)
    low, high = _limits()[name]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        raise ChoiceError(f"The {name} must be a number.")  # stand-in words (picks page)
    if name == "rounds" and value != int(value):
        raise ChoiceError("The rounds must be a whole number.")  # stand-in words (picks page)
    if not low <= value <= high:
        raise ChoiceError({"minutes": f"Research can run for {low:g} to {high:g} minutes.",  # stand-in words (picks page)
                           "dollars": f"Research can use {low:g} to {high:g} dollars.",  # stand-in words (picks page)
                           "rounds": f"Research can run {low:g} to {high:g} rounds."}[name])  # stand-in words (picks page)
    return int(value) if name == "rounds" else float(value)


def set(copy_dir, name, value, by, now) -> None:  # noqa: A001 (the brief's name)
    """Keep a person's change for `LIFETIME_HOURS` from `now`, on this laptop only, written atomically. `by` is who asked.
    ChoiceError, one plain line, with nothing kept when the name or value is not allowed, `by` is empty or the copy folder
    is not there."""
    value = _check(name, value)
    if not isinstance(by, str) or not by.strip() or re.search(r"[\x00-\x1f\x7f]", by) or len(by) > 100:
        raise ChoiceError("A change needs the name of the person who asked.")  # stand-in words (picks page)
    if not copy_dir or not Path(copy_dir).is_dir():
        raise ChoiceError(NOT_COPY)
    kept = _kept(copy_dir)
    kept[name] = {"value": value, "by": by.strip(), "at": _stamp(_now(now))}
    path = _path(copy_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(kept, indent=1) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        raise ChoiceError(f"The change could not be kept ({e.strerror or e}).") from None  # stand-in words (picks page)


def _in_force(copy_dir, now: datetime) -> dict:
    """{name: {"value", "by"}} for the kept changes younger than `LIFETIME_HOURS` that still pass the route's limits."""
    out = {}
    oldest = now - timedelta(hours=LIFETIME_HOURS)
    for name, row in _kept(copy_dir).items():
        if name not in NAMES or not isinstance(row, dict):
            continue
        at = _parse(row.get("at"))
        if at is None or at <= oldest or at > now + timedelta(minutes=5):
            continue
        value = row.get("value")
        try:
            if name in _limits():   # clamped, not dropped, when the limits moved
                low, high = _limits()[name]
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    continue
                value = min(max(value, low), high)
                value = int(round(value)) if name == "rounds" else float(value)
            else:
                value = _check("model", value)
        except ChoiceError:
            continue
        out[name] = {"value": value, "by": str(row.get("by") or "")}
    return out


def _deadline(copy_dir):
    """The signed event's deadline as an aware UTC time, or None (no event, no deadline, or the plan cannot be read)."""
    from . import demostate
    from .pagedata import PageData
    try:
        data = PageData(Path(copy_dir))
    except Exception:   # a folder with no plan to read has no deadline
        return None
    try:
        found = data._read(lambda: demostate.event_deadline(demostate.Reader(data.conn)))
    except Exception:
        return None
    finally:
        data.close()
    return _parse((found or {}).get("deadline"))


def _clock(moment: datetime, tz=None) -> str:
    local = moment.astimezone(tz) if tz else moment.astimezone()
    return local.strftime("%I:%M %p").lstrip("0")


def choose(copy_dir, now, deadline=None, tz=None) -> dict:
    """What the crew runs with: {"minutes", "dollars", "rounds", "model", "why": {name: one clause for what was changed or
    shortened}, "line"}. The defaults are the start form's old ones; the event's deadline shortens the minutes so the run ends
    `DEADLINE_MARGIN_MIN` before it (at least `MIN_MINUTES`); a person's change (`set`) wins over both. `deadline` is the
    event's deadline as an aware UTC time when the caller already read it (else read from the copy); `tz` the zone that words
    the deadline's clock time (default the laptop's)."""
    now = _now(now)
    choice = dict(_defaults())
    why = {}
    changes = _in_force(copy_dir, now)
    if deadline is None:
        deadline = _deadline(copy_dir)
    if deadline is not None and "minutes" not in changes:
        room = (deadline - now).total_seconds() / 60 - DEADLINE_MARGIN_MIN
        if room < choice["minutes"]:
            clock = _clock(deadline, tz)
            if room >= MIN_MINUTES:
                choice["minutes"] = float(int(room))
                why["minutes"] = f"{choice['minutes']:g} minutes, so it ends before the deadline at {clock}"  # stand-in words (picks page)
            else:
                choice["minutes"] = float(MIN_MINUTES)
                why["minutes"] = f"{MIN_MINUTES} minutes; the deadline at {clock} is close"  # stand-in words (picks page)
    for name, row in changes.items():
        choice[name] = row["value"]
        unit = {"minutes": "minutes", "dollars": "dollars", "rounds": "rounds", "model": "model"}[name]
        shown = row["value"] if name == "model" else f"{row['value']:g}"
        why[name] = f"{shown} {unit}, as {row['by']} asked in Talk"  # stand-in words (picks page)
    choice["why"] = why
    choice["line"] = line(choice)
    return choice


def line(choice) -> str:
    """The one line on the screen: the stop rules in plain words, then why for what was changed or shortened."""
    text = (f"It stops at whichever comes first: {choice['minutes']:g} minutes, {choice['dollars']:g} dollars of your Claude "  # stand-in words (picks page)
            f"usage, or {choice['rounds']} rounds (model: {choice['model']}).")  # stand-in words (picks page)
    reasons = [choice["why"][n] for n in NAMES if choice.get("why", {}).get(n)]
    return text + (" " + "; ".join(reasons) + "." if reasons else "")


def _ctx(ctx, *keys):
    """The first of `keys` the ctx (a dict or an object) holds, else None."""
    for key in keys:
        found = ctx.get(key) if isinstance(ctx, dict) else getattr(ctx, key, None)
        if found is not None:
            return found
    return None


def _done(name, value) -> str:
    if name == "minutes":
        return f"Done: research runs for {value:g} minutes at most."  # stand-in words (picks page)
    if name == "dollars":
        return f"Done: research uses {value:g} dollars at most."  # stand-in words (picks page)
    if name == "rounds":
        return f"Done: research runs for {value} rounds at most."  # stand-in words (picks page)
    return f"Done: research uses the {value} model."  # stand-in words (picks page)


def words(text, person, ctx):
    """The answer to a whole one-line message that changes the crew's rules ("research for 60 minutes", "research up to 20
    dollars", "research for at most 6 rounds", "research with opus"), else None. `ctx` (a dict or an object) holds the copy
    folder as `copy_dir` or `root`, and may hold `now` (else the current UTC time). The answer is built before anything is
    kept; a value outside the route's limits answers one plain line and keeps nothing."""
    from . import crewwrites
    if not isinstance(text, str) or "\n" in text.strip():
        return None
    said = " ".join(text.lower().split()).rstrip(".")
    for name, pattern in _WORDS:
        m = pattern.fullmatch(said)
        if m is None:
            continue
        raw = m.group(1)
        if name == "model":
            if not crewwrites.MODEL.fullmatch(raw):
                return None   # "research with care" is not a model
            value = raw
        else:
            value = float(raw) if name != "rounds" else int(raw)
        copy_dir, now = _ctx(ctx, "copy_dir", "root"), _ctx(ctx, "now")
        answer = _done(name, value)
        try:
            set(copy_dir, name, value, person, _now(now))
        except ChoiceError as e:
            return str(e)
        return answer
    return None
