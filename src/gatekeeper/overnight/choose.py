"""What All-Nighter chooses for a run on this laptop when the `orchestrator_decides` switch is on (docs/overnight.md)."""

from datetime import datetime

SWITCH = "orchestrator_decides"
KEEP_DEFAULT = 10
NO_READING_HOURS = 6.0
LAND_BEFORE_MIN = 60
NO_EVENT_STOP = "08:00"


def is_on(copy_dir=None) -> bool:
    from .. import switches
    return switches.is_on(SWITCH, copy_dir)


def stop_time(deadline, now, tz=None) -> tuple[datetime, str]:
    """(the stop time, aware UTC; the why clause). `deadline` is the event's deadline as UTC text or None; `now` aware UTC; `tz` the local zone (None: the system's)."""
    raise NotImplementedError


def spending(readings, keep=KEEP_DEFAULT) -> tuple[dict, str]:
    """`readings` {tool: {"room", "left"} or None} for the tools that run tonight on this laptop. The cap is {"kind": "room", "keep": keep, "hours": NO_READING_HOURS, "tools": {tool: {"left": int or None}}}."""
    raise NotImplementedError


def helpers_at_once(slot_helpers, readings) -> tuple[int, str]:
    raise NotImplementedError


def codex_choice(installed, signed_in) -> tuple[bool, str]:
    raise NotImplementedError


def decide(kit, now, changes=None, environ=None, claude_cmd="claude", codex_cmd="codex") -> dict:
    """What All-Nighter chooses for a run on this laptop: {"takes_next": True, "until": UTC stamp text, "cap": the cap, "test": command or None, "helpers": int, "codex": bool, "why": {"until", "cap", "test", "helpers", "codex": one plain clause each}, "changed": {setting: the RunChange row that set it}}. `changes` is runchange.for_laptop(...) for this laptop."""
    raise NotImplementedError


def line(choice, now, tz=None, parts=None) -> str:
    """The one line that says what was chosen and why, e.g. 'Building Groundwork and Texts until 5:00 PM (the deadline is 6:00 PM), on 3 helpers, leaving each of you a tenth of your usage; tests: `pytest`.' `parts` the titles of the parts it starts on, when known."""
    raise NotImplementedError
