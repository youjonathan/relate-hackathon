"""What All-Nighter chooses for a run on this laptop when the `orchestrator_decides` switch is on (docs/overnight.md)."""

import os
import re
import subprocess
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

SWITCH = "orchestrator_decides"
KEEP_DEFAULT = 10
NO_READING_HOURS = 6.0
LAND_BEFORE_MIN = 60
NO_EVENT_STOP = "08:00"
TOO_CLOSE_MIN = 15      # a stop time is at least this far from now
HOUR_BAND_MIN = 75      # a deadline further than this stops LAND_BEFORE_MIN before it
CLOSE_LAND_MIN = 15     # a nearer deadline stops this long before it
MAX_HOURS = 24
SHORT_LINE = 300
CODEX_CHECK_SECONDS = 10
DEFAULT_HELPERS = 2
LOW_LEFT = 30           # the best usage left under this percent: one helper at a time


def is_on(copy_dir=None) -> bool:
    from .. import switches
    return switches.is_on(SWITCH, copy_dir)


def _zone(tz):
    if isinstance(tz, str):
        return ZoneInfo(tz)
    return tz


def _local(when: datetime, tz) -> datetime:
    return when.astimezone(_zone(tz))


def _stamp(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clock(when: datetime, now: datetime, tz=None) -> str:
    """A time in words in the local zone: `6:00 PM`, `tomorrow 8:00 AM`, `Friday 6:00 PM`."""
    here, today = _local(when, tz), _local(now, tz)
    text = f"{here.hour % 12 or 12}:{here.minute:02d} {'AM' if here.hour < 12 else 'PM'}"
    days = (here.date() - today.date()).days
    if days == 0:
        return text
    return f"tomorrow {text}" if days == 1 else f"{here.strftime('%A')} {text}"


def _at_local(day, clock: time, tz) -> datetime:
    naive = datetime.combine(day, clock)
    return naive.astimezone(timezone.utc) if tz is None else naive.replace(tzinfo=_zone(tz)).astimezone(timezone.utc)


def stop_time(deadline, now, tz=None) -> tuple[datetime, str]:
    """(the stop time, aware UTC; the why clause). `deadline` is the event's deadline as UTC text or None; `now` aware UTC; `tz` the local zone (None: the system's)."""
    from .layout import parse_utc
    due = None
    if deadline:
        try:
            due = parse_utc(deadline)
        except (ValueError, TypeError):
            due = None
    ahead = None if due is None else due - now
    if ahead is not None and timedelta(minutes=HOUR_BAND_MIN) < ahead <= timedelta(hours=MAX_HOURS):
        stop = due - timedelta(minutes=LAND_BEFORE_MIN)
        return stop, f"the deadline is {_clock(due, now, tz)}, so it stops an hour before to land and check the work"  # stand-in words (picks page)
    if ahead is not None and timedelta(minutes=TOO_CLOSE_MIN) < ahead <= timedelta(minutes=HOUR_BAND_MIN):
        stop = due - timedelta(minutes=CLOSE_LAND_MIN)
        return stop, f"the deadline is {_clock(due, now, tz)}, under an hour away, so it stops 15 minutes before it"  # stand-in words (picks page)
    hour, minute = (int(x) for x in NO_EVENT_STOP.split(":"))
    day = _local(now, tz).date()
    stop = _at_local(day, time(hour, minute), tz)
    while stop < now + timedelta(minutes=TOO_CLOSE_MIN):
        day += timedelta(days=1)
        stop = _at_local(day, time(hour, minute), tz)
    stop = min(stop, now + timedelta(hours=MAX_HOURS))
    words = _clock(stop, now, tz)
    if due is None:
        reason = "there is no event deadline tonight"  # stand-in words (picks page)
    elif ahead <= timedelta(0):
        reason = f"the deadline, {_clock(due, now, tz)}, has passed"  # stand-in words (picks page)
    elif ahead <= timedelta(minutes=TOO_CLOSE_MIN):
        reason = f"the deadline is {_clock(due, now, tz)}, less than 15 minutes away"  # stand-in words (picks page)
    else:
        reason = f"the deadline is {_clock(due, now, tz)}, more than a day away"  # stand-in words (picks page)
    return stop, f"{reason}, so it stops at {words}"  # stand-in words (picks page)


def _tool_name(tool: str) -> str:
    return tool.capitalize()


def _left_of(reading):
    left = reading.get("left") if isinstance(reading, dict) else None
    return int(left) if isinstance(left, (int, float)) and not isinstance(left, bool) else None


def _keep_words(keep: int) -> str:
    return "a tenth" if keep == 10 else "half" if keep == 50 else f"{keep}%"  # stand-in words (picks page)


def spending(readings, keep=KEEP_DEFAULT) -> tuple[dict, str]:
    """`readings` {tool: {"room", "left"} or None} for the tools that run tonight on this laptop. The cap is {"kind": "room", "keep": keep, "hours": NO_READING_HOURS, "tools": {tool: {"left": int or None}}}."""
    tools = {tool: {"left": _left_of(reading)} for tool, reading in readings.items()}
    cap = {"kind": "room", "keep": keep, "hours": NO_READING_HOURS, "tools": tools}
    why = f"leaving each account {_keep_words(keep)} of its usage free"  # stand-in words (picks page)
    for tool, one in tools.items():
        if one["left"] is None:
            why += f", and {_tool_name(tool)} gives no usage reading here, so its helpers stop after {NO_READING_HOURS:g} helper-hours"  # stand-in words (picks page)
    return cap, why


def helpers_at_once(slot_helpers, readings) -> tuple[int, str]:
    lefts = [(left, tool) for tool, r in readings.items() if (left := _left_of(r)) is not None]
    if lefts:
        best, tool = max(lefts)
        if best < LOW_LEFT:
            return min(slot_helpers, 1), f"{_tool_name(tool)} has {best}% of its usage left, so one helper at a time"  # stand-in words (picks page)
    return slot_helpers, f"this laptop allows {slot_helpers} at once"  # stand-in words (picks page)


def codex_choice(installed, signed_in) -> tuple[bool, str]:
    if not installed:
        return False, "Codex is not installed here"  # stand-in words (picks page)
    if not signed_in:
        return False, "Codex is installed here but not signed in"  # stand-in words (picks page)
    return True, "Codex is installed and signed in here"  # stand-in words (picks page)


def _transcripts(project, environ) -> list[str]:
    """This project's Claude Code transcript folders, found the way `always_on` finds them (folder paths only)."""
    if not project:
        return []
    base = Path(environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser() / "projects"
    import glob
    name = re.sub(r"[^A-Za-z0-9]", "-", str(project))
    return [str(p) for p in sorted(base.glob(glob.escape(name) + "*")) if p.is_dir()]


def _event_deadline(copy):
    """The event's deadline text from the copy, read-only through the reader the event screen uses; None for no event or a copy that cannot be read."""
    from .. import demo, demostate, event, eventstate
    from ..pagedata import PageData
    try:
        data = PageData(copy)
    except Exception:
        return None
    try:
        def ask():
            reader = demostate.Reader(data.conn)
            current = demo.pick_current(reader(event.CURRENT_EVENTS))
            return eventstate.read_event(reader, current)["deadline"] if current else None
        return data._read(ask)
    except Exception:
        return None
    finally:
        data.close()


def _works(argv, environ) -> bool:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=CODEX_CHECK_SECONDS, env=dict(environ), shell=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def decide(kit, now, changes=None, environ=None, claude_cmd="claude", codex_cmd="codex") -> dict:
    """What All-Nighter chooses for a run on this laptop: {"takes_next": True, "until": UTC stamp text, "cap": the cap, "test": command or None, "helpers": int, "codex": bool, "why": {"until", "cap", "test", "helpers", "codex": one plain clause each}, "changed": {setting: the RunChange row that set it}}. `changes` is runchange.for_laptop(...) for this laptop."""
    from .. import room
    from . import slots, testcmd
    environ = os.environ if environ is None else environ
    changes = changes or {}
    changed: dict[str, dict] = {}

    def asked(setting):
        row = changes.get(setting)
        if row is not None:
            changed[setting] = row
        return row

    def by(row):
        return f"as {row.get('by') or 'a person'} asked in Talk"  # stand-in words (picks page)

    until, why_until = stop_time(_event_deadline(kit.copy), now)
    row = asked("until")
    if row is not None:
        from ..runchange import _parse
        wanted = _parse(row.get("value"))
        if wanted is not None:
            low, high = now + timedelta(minutes=1), now + timedelta(hours=MAX_HOURS)
            until = min(max(wanted, low), high)
            held = " (held to within a day from now)" if wanted > high else " (a minute from now, as that time is past)" if wanted < low else ""  # stand-in words (picks page)
            why_until = f"{by(row)}, so it stops at {_clock(until, now)}{held}"  # stand-in words (picks page)

    installed = _works([codex_cmd, "--version"], environ)
    signed_in = installed and _works([codex_cmd, "login", "status"], environ)
    codex, why_codex = codex_choice(installed, signed_in)
    row = asked("codex")
    if row is not None and row.get("value") == "off":
        codex, why_codex = False, f"{by(row)}, no Codex tonight"  # stand-in words (picks page)
    elif row is not None and row.get("value") == "on":
        why_codex = f"{by(row)}, Codex is on" if codex else f"{by(row)} for Codex, but it cannot be used: {why_codex}"  # stand-in words (picks page)

    now_readings = [room.read_claude(room.status_file(kit.copy), _transcripts(kit.project, environ), now)]
    if codex:
        now_readings.append(room.read_codex(environ.get("CODEX_HOME") or str(Path.home() / ".codex"), now))
    readings = {r["tool"]: {"room": r["reading"], "left": r["left"]} for r in room.coarse(now_readings)}
    for tool in ("claude", "codex") if codex else ("claude",):
        readings.setdefault(tool, None)

    keep = KEEP_DEFAULT
    row = asked("keep")
    if row is not None:
        keep = int(row["value"])
    cap, why_cap = spending(readings, keep)
    if row is not None:
        why_cap = f"{by(row)}, {why_cap}"

    slot_helpers = slots.read_settings(kit.home)["helpers"] if slots.is_on(kit.copy) else DEFAULT_HELPERS
    helpers, why_helpers = helpers_at_once(slot_helpers, readings)
    row = asked("helpers")
    if row is not None:
        wanted = int(row["value"])
        helpers = min(wanted, slot_helpers)
        if wanted > slot_helpers:
            why_helpers = f"{by(row)} for {wanted}, but this laptop allows only {slot_helpers} at once"  # stand-in words (picks page)
        else:
            why_helpers = f"{by(row)}, {helpers} at once"  # stand-in words (picks page)

    try:
        test, clause = testcmd.find(kit.project)
    except Exception as e:
        test, clause = None, f"the project could not be searched for a test command ({type(e).__name__})"  # stand-in words (picks page)
    why_test = f"tests run with `{test}`, {clause}" if test else clause  # stand-in words (picks page)
    row = asked("test")
    if row is not None:
        test = row.get("value") or None
        why_test = f"{by(row)}, tests run with `{test}`" if test else f"{by(row)}, there is no test command"  # stand-in words (picks page)

    choice = {"takes_next": True, "until": _stamp(until), "cap": cap, "test": test, "helpers": helpers, "codex": codex,
              "why": {"until": why_until, "cap": why_cap, "test": why_test, "helpers": why_helpers, "codex": why_codex},
              "changed": changed}
    choice["line"] = line(choice, now)
    return choice


def _names(titles) -> str:
    titles = list(titles)
    return titles[0] if len(titles) == 1 else ", ".join(titles[:-1]) + " and " + titles[-1]


def line(choice, now, tz=None, parts=None) -> str:
    """The one line that says what was chosen and why, e.g. 'Building Groundwork and Texts until 5:00 PM (the deadline is 6:00 PM), on 3 helpers, leaving each of you a tenth of your usage; tests: `pytest`.' `parts` the titles of the parts it starts on, when known."""
    from .layout import parse_utc
    until = _clock(parse_utc(choice["until"]), now, tz)
    lead = (choice.get("why") or {}).get("until", "").split(", so ")[0]
    keep = (choice.get("cap") or {}).get("keep", KEEP_DEFAULT)
    n = choice["helpers"]
    on = f"on {n} helper{'' if n == 1 else 's'}" + (" with Codex too" if choice.get("codex") else "")  # stand-in words (picks page)
    spend = ("not keeping any of your usage free" if keep == 0  # stand-in words (picks page)
             else f"leaving each of you {_keep_words(keep)} of your usage")  # stand-in words (picks page)
    test = choice.get("test")

    def build(what, why, command):
        gist = f"Building {what} until {until}" + (f" ({why})" if why else "")  # stand-in words (picks page)
        tail = f"tests: `{command}`." if command else "no test command was found, so nothing merges and each branch waits for a person by name."  # stand-in words (picks page)
        return f"{gist}, {on}, {spend}; {tail}"

    what = _names(parts) if parts else "the plan's next ready parts"  # stand-in words (picks page)
    text = build(what, lead, test)
    if len(text) > SHORT_LINE:
        text = build(what, "", test)
    if len(text) > SHORT_LINE and parts and len(parts) > 1:
        what = f"{len(parts)} parts"  # stand-in words (picks page)
        text = build(what, "", test)
    if len(text) > SHORT_LINE and test:
        room_left = SHORT_LINE - len(build(what, "", "x")) + 1
        text = build(what, "", test[:max(room_left - 1, 1)].rstrip() + "…")
    return text if len(text) <= SHORT_LINE else text[:SHORT_LINE - 1] + "…"
