"""The usage cap: what Claude and Codex report, and helper-hours."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from .layout import RunPaths

MIN_REPORTED_PERCENT = 75   # Claude Code reports its week only past this percent


def parse_cap(text: str) -> dict:
    """`80%` gives {"kind": "percent", "value": 80}; `6h` gives {"kind": "hours", "value": 6}.
    Raises OvernightError with one plain line for anything else."""
    raise NotImplementedError("filled in by the usage piece")


def claude_readings(stream: Path) -> list[dict]:
    """The week readings in a Claude helper's stream (its `rate_limit_event` lines), each
    {"at","kind","value"}."""
    raise NotImplementedError("filled in by the usage piece")


def codex_limit_hit(stream: Path) -> bool:
    """True when a Codex helper's stream shows a usage-limit error."""
    raise NotImplementedError("filled in by the usage piece")


def helper_hours(records: list[dict], now: datetime) -> float:
    """Helper-hours so far across `records` (helper records; running ones count up to `now`)."""
    raise NotImplementedError("filled in by the usage piece")


def check(run: RunPaths, settings: dict, records: list[dict], now: datetime) -> dict:
    """Returns {"over": bool, "line": str, "reading": dict|None}: whether the cap is reached, one plain
    line saying how it stands, and the latest reading used."""
    raise NotImplementedError("filled in by the usage piece")
