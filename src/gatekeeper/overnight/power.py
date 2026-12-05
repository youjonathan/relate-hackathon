"""Power and sleep: keeping the Mac awake, the heartbeat, and finding sleeps afterwards."""
from __future__ import annotations

from datetime import datetime

from .layout import RunPaths

BATTERY_LINE = "plugged in is safer overnight"
LID_LINE = "Closing the lid puts a Mac to sleep whatever caffeinate does."


def on_battery() -> bool | None:
    """True on battery power (the first line of `pmset -g batt`), False on mains, None when unknown."""
    raise NotImplementedError("filled in by the power piece")


def start_caffeinate(pid: int) -> int | None:
    """Starts `caffeinate -i -s -w <pid>` and returns its process id, None when it cannot start."""
    raise NotImplementedError("filled in by the power piece")


def heartbeat(run: RunPaths) -> None:
    """Appends one {"at","mono","boot"} line to the run's heartbeat.jsonl."""
    raise NotImplementedError("filled in by the power piece")


def boot_time() -> float | None:
    """The boot time (`kern.boottime`) as seconds since the epoch, None when unknown."""
    raise NotImplementedError("filled in by the power piece")


def sleep_report(run: RunPaths, now: datetime | None = None) -> dict:
    """Returns {"last_heartbeat", "gaps": [{"from","to","seconds","kind": "slept"|"stopped"|"restarted"}],
    "restarted": bool, "pmset": [str]} from the heartbeat file and `pmset -g log`."""
    raise NotImplementedError("filled in by the power piece")
